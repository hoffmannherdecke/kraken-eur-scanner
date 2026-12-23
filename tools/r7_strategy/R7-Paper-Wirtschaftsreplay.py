"""Generate paired A/P1/P2 replay observations and apply the existing R7 economic scorer.

Inputs: existing R7 export ZIP or R7_STRATEGY_ORIGINAL_SUPPLEMENT_V1 ZIP,
pinned R7 source root, versioned trial and,
when available, locally retained original decision quotes as JSON:
{"kind":"R7_ORIGINAL_DECISION_QUOTES_V1","series_id":"...",
 "candidates":{"<candidate_id>":[{"at_utc":"...","observed_at_utc":"...",
                                  "bid":1.0,"ask":1.01}, ...]}}
Quotes are supplied in original decision order and are never inferred from candles.
Default maturity is 120 min. The replay compares exit policies on the same initial
scout fill, models immediate acknowledgment of simulated receipts, and does not
simulate Stage2. It creates no real or production receipts.
"""
import argparse
import hashlib
import importlib
import json
import math
import collections
import inspect
import os
import runpy
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ARMS = ("A", "P1", "P2")
SENSITIVITIES = ("P1_EARLY", "P2_EARLY")
MINUTE = timedelta(minutes=1)
QUOTE_AGE_SECONDS = 60


def check_quotes(native, tape, start, horizon, pair):
    previous = start
    path = []
    end = start + horizon
    for quote in tape:
        at = native.clock(quote["at_utc"])
        if at <= previous:
            return path, "QUOTE_TIMESTAMPS_NOT_STRICTLY_INCREASING"
        if at - previous > MINUTE:
            return path, "QUOTE_COVERAGE_GAP_OVER_60_SECONDS"
        native.clock(quote["observed_at_utc"])
        native._quote(quote, at.isoformat(), at.isoformat(), pair, QUOTE_AGE_SECONDS)
        path.append((at, quote))
        if at >= end:
            return path, None
        previous = at
    return path, "MATURE_DECISION_QUOTE_PATH_MISSING"

def quote_quality(native, tape, start, horizon, pair, records=()):
    """Diagnostic only: never turns a gap into a replay-eligible observation.

    A missing quote is not evidence that a sweep never occurred. The existing
    journal proves only committed transitions, not every HOLD decision.
    """
    previous = start
    end = start + horizon
    counts = {"at_most_60s": 0, "over_60_to_65s": 0,
              "over_65_to_120s": 0, "over_120s": 0}
    gaps = []
    invalid = []
    covered_to = start
    for row in tape:
        try:
            at = native.clock(row["at_utc"])
            observed = native.clock(row["observed_at_utc"])
            # Never mistake a fresh observation for a continuous decision tape.
            native._quote(row, at.isoformat(), at.isoformat(), pair, QUOTE_AGE_SECONDS)
            if at <= previous:
                raise ValueError("non-increasing decision time")
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            invalid.append(type(exc).__name__)
            break
        seconds = (at - previous).total_seconds()
        band = ("at_most_60s" if seconds <= 60 else
                "over_60_to_65s" if seconds <= 65 else
                "over_65_to_120s" if seconds <= 120 else "over_120s")
        counts[band] += 1
        if seconds > 60:
            transitions = sorted({r["phase"] for _, r in records
                                  if r.get("phase") in ("PAPER_STOP_UPDATE", "PAPER_PARTIAL_EXIT", "PAPER_EXIT", "PAPER_STAGE2")
                                  and previous < native.clock(r["known_at_utc"]) < at})
            gaps.append({"from_utc": previous.isoformat(), "to_utc": at.isoformat(),
                         "seconds": seconds, "band": band,
                         "committed_transitions_inside_gap": transitions,
                         "decision_coverage": "MISSING_RECORDED_TRADE_QUOTE" if transitions
                         else "UNVERIFIED_NO_SWEEP_TIMELINE"})
        previous = at
        covered_to = at
        if at >= end:
            break
    return {"kind": "R7_DECISION_QUOTE_DIAGNOSTIC_V1", "counts": counts,
            "gaps": gaps, "invalid_quotes": invalid,
            "quote_decision_freshness_checked": True,
            "coverage_to_utc": covered_to.isoformat(),
            "horizon_reached": covered_to >= end,
            "storage_complete": "UNPROVEN_WITHOUT_SWEEP_TIMELINE",
            "writer_interruption": "UNPROVEN_WITHOUT_HOST_PROGRESS",
            "strict_replay_max_gap_seconds": QUOTE_AGE_SECONDS}


def early_cost_floor(native, state, quote, at, break_even_r):
    """Isolated counterfactual; never emits a production receipt or approval.

    Hard stop must have already been checked. Uses real observed Bid, current
    remaining cost, quantity and initial risk; stop may tighten only, below Bid.
    """
    if state["qty"] <= 0 or at <= state["last_transition_at"]:
        return False
    factor = (1-native.SLIPPAGE)*(1-native.FEE)
    risk = state["cost"]-state["qty"]*state.get("initial_stop", state["stop"])*factor
    net = state["qty"]*quote["bid"]*factor-state["cost"]
    floor = state["cost"]/(state["qty"]*factor)
    if risk <= 0 or net < break_even_r*risk or not state["stop"] < floor < quote["bid"]:
        return False
    state["stop"] = floor
    state["protection_sequence"] = state.get("protection_sequence", 0)+1
    state["last_transition_at"] = at
    return True

def structure_bid_mid_diagnostic(quote, lows):
    """Isolated comparison at a validated decision, not an exit-price override."""
    if not lows:
        raise ValueError("Missing witnessed structure lows")
    low = min(lows)
    bid, ask = quote["bid"], quote["ask"]
    if not 0 < bid <= ask:
        raise ValueError("Invalid witnessed Bid/Ask")
    mid = (bid + ask) / 2
    return {"bid_below_trade_low": bid < low,
            "mid_below_trade_low": mid < low,
            "bid_only_possible_spread_exit": bid < low <= mid}


def candle_evidence(native, index, start, at, size):
    closed = [(minute, row) for minute, (captured, row) in index.items()
              if start <= minute and minute + MINUTE <= at and captured <= at]
    if not closed:
        return None
    closed.sort(key=lambda item:item[0])
    tail = closed[-size:]
    if (len(tail) != size or at - tail[-1][0] - MINUTE > timedelta(minutes=native.CAPTURE_CADENCE_MINUTES+2)
            or any(b[0]-a[0] != MINUTE for a,b in zip(tail,tail[1:]))):
        return None
    return [row for _,row in tail]


def replay(native, api, fill, index, frames, profile, *, early_floor=False, historical_921=False):
    state = api["position"](fill, native)
    entry_at = state["last_transition_at"]
    prior = entry_at
    realized = fees = capital = 0.0
    stops = partials = 0
    partial_net = None
    minimum = peak = 0.0
    factor = (1-native.SLIPPAGE)*(1-native.FEE)
    horizon = frames[-1][0]
    entry_cost = state["cost"]
    fees += fill["data"]["paper_entry_fee_eur"]
    pair = fill["pair"]
    policy = {"candidate_id":fill["candidate_id"],**profile} if profile is not None else None
    regime = None
    reason = "HORIZON_MARK"
    structure_basis = None
    # One chronological pass over witness clocks, not a full historical scan
    # per decision. Truncate only the decision view, not the original archive.
    witnessed=sorted((captured,minute,bar) for minute,(captured,bar) in index.items() if minute>=entry_at)
    cursor=0
    known={}
    latest=None
    adaptive="_historical_921_control" in inspect.signature(native.strategic_protection).parameters
    for at, row in frames:
        while cursor<len(witnessed) and witnessed[cursor][0]<=at:
            captured,minute,bar=witnessed[cursor]
            if minute+MINUTE>captured:
                raise ValueError("future candle in replay witness")
            known[minute]=bar
            latest=max(latest,minute) if latest is not None else minute
            cursor+=1
        quote = native._quote(row,at.isoformat(),at.isoformat(),pair,QUOTE_AGE_SECONDS)
        capital += state["cost"] * (at-prior).total_seconds()/60
        prior = at
        marked = realized + state["qty"]*quote["bid"]*factor-state["cost"]
        minimum,peak = min(minimum,marked),max(peak,marked)
        receipt = native._trade_receipt(state,quote,at.isoformat())
        if receipt is None and policy is not None:
            size = max(policy["atr_period"],policy["momentum_period"])+1
            first_minute = entry_at.replace(second=0,microsecond=0)
            if first_minute < entry_at:
                first_minute += MINUTE
            if adaptive and not historical_921 and at<first_minute+size*MINUTE and hasattr(native,"strategic_net_cost_floor"):
                receipt=native.strategic_net_cost_floor(state,quote,at.isoformat(),policy)
            if at >= first_minute+size*MINUTE:
                requested=max(size,4321) if adaptive and not historical_921 else size
                tail=[]
                if latest is not None and 0<= (at-latest-MINUTE).total_seconds() <= (native.CAPTURE_CADENCE_MINUTES+2)*60:
                    for offset in range(requested):
                        bar=known.get(latest-offset*MINUTE)
                        if bar is None:
                            break
                        tail.append(bar)
                bars=list(reversed(tail)) if len(tail)>=size else None
                if bars is None:
                    # Allow ordinary witness latency during initial warm-up only.
                    if at < first_minute+(size+native.CAPTURE_CADENCE_MINUTES)*MINUTE:
                        continue
                    return None,"CAUSAL_CANDLE_WINDOW_MISSING"
                assembled = {"kind":"KRAKEN_CLOSED_1M_PATH_CAPTURE_V1","source":"KRAKEN_SPOT_EUR_PUBLIC",
                             "pair":pair,"no_future_backfill":True,"historical_late_backfill_excluded":True,
                             "source_snapshots_with_conflicts":False,"max_original_snapshot_lag_minutes":15,
                             "captured_at_utc":at.isoformat(),"closed_bars":bars}
                result = native.strategic_protection(state,quote,at.isoformat(),policy,assembled,
                    **({"_historical_921_control":historical_921} if adaptive else {}))
                if regime is None:
                    regime = result.get("evidence",{}).get("regime")
                receipt = result.get("receipt")
                if (receipt is not None and receipt["phase"] == "PAPER_EXIT"
                        and receipt["data"].get("paper_exit_reason") == "MOMENTUM_STRUCTURE_TIME_EXIT"):
                    mode = receipt["data"].get("market_phase_evidence", {}).get("structure_exit_mode")
                    mp = policy["momentum_period"]
                    support_bars = (bars[-mp-1:-1] if mode in ("CONFIRMED_MARKET_BREAK_NO_TIME_GATE","MULTIHORIZON_CONFIRMED_MARKET_BREAK")
                                    else bars[-mp:])
                    structure_basis = structure_bid_mid_diagnostic(
                        quote, [bar["low"] for bar in support_bars])
                    if mode in ("CONFIRMED_MARKET_BREAK_NO_TIME_GATE","MULTIHORIZON_CONFIRMED_MARKET_BREAK"):
                        structure_basis["structure_exit_mode"] = mode
        if receipt is None and early_floor and early_cost_floor(
                native, state, quote, at, policy["break_even_r"]):
            # This counterfactual stop is not a genuine committed event. It
            # changes only the isolated shadow position for the next quote.
            stops += 1
        if receipt is None:
            continue
        data = receipt["data"]
        state["last_transition_at"] = at
        if data.get("exit_policy_sha256"):
            state["protection_policy_sha256"] = data["exit_policy_sha256"]
        if receipt["phase"] == "PAPER_STOP_UPDATE":
            stops += 1
            state.update(stop=data["validated_stop_eur"],protection_sequence=data["protection_sequence"])
        elif receipt["phase"] == "PAPER_PARTIAL_EXIT":
            partials += 1
            partial_net = data["position_net_pnl_eur"]
            realized += partial_net
            fees += data["paper_exit_fee_eur"]
            state.update(qty=data["position_remaining_qty"],cost=data["position_remaining_cost_eur"],partial=receipt)
        elif receipt["phase"] == "PAPER_EXIT":
            realized += data["position_net_pnl_eur"]
            fees += data["paper_exit_fee_eur"]
            marked = realized
            state.update(qty=0,cost=0)
            reason = data["paper_exit_reason"]
            break
        else:
            raise ValueError("Unexpected transition in exit-policy replay")
    return {"net_eur":marked,"peak_net_eur":max(peak,marked),"minimum_net_eur":min(minimum,marked),
            "fees_eur":fees,"capital_eur_minutes":capital,"exit_reason":reason,
            "holding_minutes":(prior-entry_at).total_seconds()/60,
            "horizon_at_utc":horizon.isoformat(),"remaining_qty":state["qty"],
            "remaining_cost_eur":state["cost"],"last_stop_eur":state["stop"],
            "entry_cost_eur":entry_cost,"realized_net_eur":realized,"stop_updates":stops,
            "partial_count":partials,"partial_net_eur":partial_net,"first_regime":regime,
            "structure_price_diagnostic":structure_basis},None


def observations(native, api, grouped, all_bars, acked, tapes, trial, horizon, *, candle_conflicts=None,
                 previous_cases=(),adaptive_compare=False, baseline_native=None, candidate_blob=None):
    if adaptive_compare and (baseline_native is None or not candidate_blob):
        raise ValueError("Exact separate PR921 position module and candidate blob required for comparison")
    reference=baseline_native if adaptive_compare else native
    cases = []
    previous = {case["case_id"]: case for case in previous_cases}
    trial_digest = api["fingerprint"](trial)
    for cid, records in sorted(grouped.items()):
        entries = [(eid,row) for eid,row in records if row["phase"] == "PAPER_FILL" and row["result"] == "PAPER_FILLED"]
        if not entries:
            continue
        case = {"case_id":cid,"complete":False}
        cases.append(case)
        if len(entries) != 1 or entries[0][0] not in acked:
            case["exclusion"] = "UNCONFIRMED_OR_AMBIGUOUS_SCOUT_FILL"
            continue
        _,fill = entries[0]
        start = native.clock(fill["known_at_utc"])
        if any(row["phase"] == "PAPER_STAGE2" and native.clock(row["known_at_utc"]) <= start+horizon+MINUTE
               for _,row in records):
            case["exclusion"] = "STAGE2_CHANGED_ENTRY_BASIS"
            continue
        try:
            tape = tapes.get(cid, [])
            case["quote_quality"] = quote_quality(native,tape,start,horizon,fill["pair"],records)
            if not tape:
                case["exclusion"] = "COMPLETE_ORIGINAL_DECISION_QUOTE_TAPE_NOT_SUPPLIED"
                continue
            frames, error = check_quotes(native,tape,start,horizon,fill["pair"])
        except (ValueError,TypeError,KeyError,OverflowError):
            frames,error = [],"INVALID_OR_STALE_ORIGINAL_QUOTE"
        coverage_error = error
        if not frames or (coverage_error and coverage_error not in {
                "QUOTE_COVERAGE_GAP_OVER_60_SECONDS","MATURE_DECISION_QUOTE_PATH_MISSING"}):
            case["exclusion"] = coverage_error
            continue
        # A disputed candle cannot be used in a complete paired comparison.
        # Even if some terminating paths might not need it, do not infer an
        # outcome from alternate or missing price evidence.
        if any(start <= minute and minute+MINUTE <= frames[-1][0]
               for minute in (candle_conflicts or {}).get(fill["pair"], ())):
            case["exclusion"] = "CONFLICTING_ORIGINAL_CANDLES"
            continue
        arms = {}
        # The digest binds both decision quotes and causal candle evidence.
        indexes = all_bars[fill["pair"]]
        path_binding = api["fingerprint"]({"fill":fill,"quotes":[row for _,row in frames],
            "candles":[[minute.isoformat(),captured.isoformat(),row]
                       for minute,(captured,row) in sorted(indexes.items())
                       if minute >= start and captured <= frames[-1][0]]})
        # The previous report is supplied only after its exact bytes have
        # been verified by the existing report-generation cache. Reuse an
        # unchanged case, not an unchanged global journal or merely a timestamp.
        binding = api["fingerprint"]({"trial":trial_digest,"horizon":horizon.total_seconds(),
                                      "path":path_binding,"coverage_error":coverage_error,"adaptive_compare":adaptive_compare,
                                      **({"candidate_blob":candidate_blob,"baseline_blob":trial["native_position_module_git_blob"]} if adaptive_compare else {})})
        case["replay_input_sha256"] = binding
        old = previous.get(cid)
        if old is not None and old.get("replay_input_sha256") == binding:
            case.update({k:v for k,v in old.items() if k not in ("case_id","quote_quality","replay_input_sha256")})
            continue
        for name in ARMS:
            outcome,error = replay(reference,api,fill,indexes,frames,trial["exit_policies"].get(name))
            if error:
                case["exclusion"] = error
                break
            arms[name] = {**outcome,"quote_path_sha256":path_binding}
        else:
            if coverage_error and any(arm["exit_reason"] == "HORIZON_MARK" for arm in arms.values()):
                case["exclusion"] = coverage_error
                continue
            case["coverage"] = "COMPLETE_TO_ALL_TERMINALS" if coverage_error else "COMPLETE_TO_HORIZON"
            # Do not change the strict A/P1/P2 scorer contract. Sensitivities
            # share the exact same verified quote path and use a separate field.
            sensitivity = {}
            for name in SENSITIVITIES:
                base = name.split("_")[0]
                outcome, error = replay(reference,api,fill,indexes,frames,
                                        trial["exit_policies"][base],early_floor=True)
                if error:
                    sensitivity = {"status": "INCOMPLETE", "reason": error}
                    break
                sensitivity[name] = {**outcome,"quote_path_sha256":path_binding}
            if not sensitivity.get("status"):
                case["early_floor_sensitivity"] = sensitivity
            if adaptive_compare:
                paired={}
                for name,model in (("PR921",reference),("ADAPTIVE",native)):
                    outcome,error=replay(model,api,fill,indexes,frames,trial["exit_policies"]["P2"])
                    if error or (coverage_error and outcome["exit_reason"]=="HORIZON_MARK"):
                        paired={"status":"INCOMPLETE","reason":error or coverage_error}
                        break
                    paired[name]=outcome
                case["adaptive_exit_comparison"]=paired
            # Regime is descriptive, determined from the first shared eligible policy decision.
            case.update(complete=True,pair=fill["pair"],fill_at_utc=fill["known_at_utc"],
                        regime=arms["P1"]["first_regime"] or arms["P2"]["first_regime"] or "UNOBSERVED",
                        quote_path_sha256=path_binding,arms=arms)
    return {"kind":"R7_MATCHED_PAPER_OBSERVATIONS_V1","trial_sha256":trial_digest,
            "horizon_minutes":horizon.total_seconds()/60,
            "ack_model":"IMMEDIATE_FOR_COUNTERFACTUAL_RECEIPTS",
            "cohort":"UNCHANGED_SCOUT_ENTRY_WITHOUT_STAGE2",
            "exposure_scope":"PER_POSITION_NO_REINVESTMENT","cases":cases}

def sensitivity_report(matched, scorer):
    """Score paired shadow variants separately from the authorized A/P1/P2 schema."""
    complete = [case for case in matched["cases"] if case["complete"] is True
                and isinstance(case.get("early_floor_sensitivity"), dict)
                and all(name in case["early_floor_sensitivity"] for name in SENSITIVITIES)]
    comparisons = {}
    for name in SENSITIVITIES:
        baseline = name.split("_")[0]
        deltas = [row["early_floor_sensitivity"][name]["net_eur"] - row["arms"][baseline]["net_eur"]
                  for row in complete]
        givebacks = [max(0, row["early_floor_sensitivity"][name]["peak_net_eur"] -
                            row["early_floor_sensitivity"][name]["net_eur"]) -
                     max(0, row["arms"][baseline]["peak_net_eur"] - row["arms"][baseline]["net_eur"])
                     for row in complete]
        bindings = [row["early_floor_sensitivity"][name]["capital_eur_minutes"] -
                    row["arms"][baseline]["capital_eur_minutes"] for row in complete]
        comparisons[f"{name}_versus_{baseline}"] = {
            "paired_cases":len(complete),"net_delta_eur":scorer["summary"](deltas),
            "gain_giveback_delta_eur":scorer["summary"](givebacks),
            "capital_binding_delta_eur_minutes":scorer["summary"](bindings),
            "better":sum(x>1e-9 for x in deltas),
            "worse":sum(x < -1e-9 for x in deltas),
            "equal":sum(abs(x)<=1e-9 for x in deltas)}
    return {"kind":"R7_EARLY_COST_FLOOR_SENSITIVITY_V1",
            "status":"PAIRED_DIAGNOSTIC_ONLY" if complete else "INSUFFICIENT_COMPLETE_OBSERVATIONS",
            "productive_policy_changed":False,
            "comparisons":comparisons}


def structure_price_report(matched):
    """Count price-basis sensitivity on real witnessed native time exits only."""
    counts = {}
    complete = [case for case in matched["cases"] if case["complete"] is True]
    for name in ("P1", "P2"):
        exits = [row["arms"][name]["structure_price_diagnostic"] for row in complete
                 if row["arms"][name]["structure_price_diagnostic"] is not None]
        counts[name] = {"native_structure_exits":len(exits),
                        "possible_bid_only_spread_exits":sum(x["bid_only_possible_spread_exit"] for x in exits),
                        "mid_confirms_structure_break":sum(x["mid_below_trade_low"] for x in exits),
                        "dynamic_structure_exits":sum(x.get("structure_exit_mode") == "CONFIRMED_MARKET_BREAK_NO_TIME_GATE" for x in exits)}
    return {"kind":"R7_STRUCTURE_PRICE_BID_MID_DIAGNOSTIC_V1", "counts":counts,
            "productive_execution_bid_unchanged":True, "no_mid_proxy_trades_simulated":True}


def quality_report(matched):
    """Aggregate evidence quality without declaring undocumented writer downtime."""
    counts = {"at_most_60s":0,"over_60_to_65s":0,"over_65_to_120s":0,"over_120s":0}
    gap_case_ids = []
    trade_without_quote = []
    for case in matched["cases"]:
        quality = case.get("quote_quality")
        if not quality:
            continue
        for key in counts:
            counts[key] += quality["counts"][key]
        if quality["gaps"]:
            gap_case_ids.append(case["case_id"])
        if any(g["decision_coverage"]=="MISSING_RECORDED_TRADE_QUOTE" for g in quality["gaps"]):
            trade_without_quote.append(case["case_id"])
    return {"kind":"R7_DECISION_QUOTE_QUALITY_SUMMARY_V1", "counts":counts,
            "cases_with_gaps":gap_case_ids,
            "cases_with_transition_not_in_quote_tape":trade_without_quote,
            "storage_complete":"NOT_PROVEN_FROM_TAPE_ALONE",
            "writer_interruption":"REQUIRES_ORIGINAL_HOST_PROGRESS_EVIDENCE",
            "strict_pairwise_eligibility_unchanged":True}


def augment_original_archives(native, directories, grouped, bars, acked, tapes, *, series_id):
    """Use complete verified Mistral partitions without extracting originals.

    All membership/digest validation is performed by the existing archive
    owner's existing verified_original_inventory reader. No live writer,
    and no reconstruction of decisions absent from original receipts.
    """
    identities={eid:row for items in grouped.values() for eid,row in items}
    quotes={cid:{q["at_utc"]:q for q in rows} for cid,rows in tapes.items()}
    conflicting=collections.defaultdict(set)
    counts=collections.Counter()
    if not directories:
        return {"member_counts":{},"distinct_receipts":len(identities),"quote_candidates":len(tapes)},conflicting
    verified=runpy.run_path(str(Path(__file__).resolve().parent/"R7-Paper-Nachbetrachtung.py"))["verified_original_inventory"]
    for directory in directories:
        if not directory.is_dir() or any(p.is_symlink() or getattr(p,"is_junction",lambda:False)() for p in (directory,*directory.parents)):
            raise ValueError("unsafe original archive path")
        for name,raw in verified(directory):
            counts[name.split("/",1)[0].split(":",1)[0]]+=1
            if not (name=="ack.json" or name.endswith((".json",".quote"))):
                continue
            row=json.loads(raw)
            if name=="ack.json":
                acked.update(native._ack_ids(Path(directory)/"__nonexistent_ack__",series_id,
                                             [("ack.json:"+hashlib.sha256(raw).hexdigest(),raw)]))
            elif name.startswith("journal/") and name.endswith(".json"):
                eid=native.event_id(row)
                if name!=f"journal/{eid}.json" or row["series_id"]!=series_id or row["orders"] is not False or row["real_money_actions"] is not False:
                    raise ValueError("unexpected archive receipt identity")
                old=identities.get(eid)
                if old is not None and old!=row:
                    raise ValueError("original receipt conflict")
                if old is None:
                    identities[eid]=row
                    grouped[row["candidate_id"]].append((eid,row))
            elif name.endswith(".quote"):
                if name!=f"capture_dir/{hashlib.sha256(raw).hexdigest()}.quote" or row["kind"]!="R7_ACCEPTED_SWEEP_QUOTE_V1" or row["series_id"]!=series_id:
                    raise ValueError("unexpected original quote")
                at=row["at_utc"]
                native._quote(row,at,at,row["pair"],QUOTE_AGE_SECONDS)
                target=quotes.setdefault(row["candidate_id"],{})
                # Compact quote exports may omit identity fields; compare the
                # actual price and source clocks, not JSON representation.
                old=target.get(at)
                if old and any(old[k]!=row[k] for k in ("bid","ask","observed_at_utc")):
                    raise ValueError("conflicting original quote")
                target[at]=row
            elif name.startswith("capture_dir/") and name.endswith(".json") and row.get("kind")=="KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1":
                if name!=f"capture_dir/{hashlib.sha256(raw).hexdigest()}.json" or row["kind"]!="KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1" or row["source"]!="KRAKEN_SPOT_EUR_PUBLIC" or row["orders"] is not False or row["real_money_actions"] is not False:
                    raise ValueError("unexpected archived candle identity")
                observed=native.clock(row["observed_at_utc"])
                captured=native.clock(row["captured_at_utc"])
                if captured<observed:
                    raise ValueError("archive candle clock conflict")
                index=bars.setdefault(row["pair"],{})
                for candle in row["closed_bars"]:
                    minute=native.clock(candle["start_at_utc"])
                    if minute+MINUTE>observed:
                        raise ValueError("unclosed archived candle")
                    if captured-minute-MINUTE>15*MINUTE or minute in conflicting[row["pair"]]:
                        continue
                    previous=index.get(minute)
                    if previous is not None and previous[1]!=candle:
                        conflicting[row["pair"]].add(minute)
                        index.pop(minute,None)
                        continue
                    if previous is None or captured<previous[0]:
                        index[minute]=(captured,candle)
    for cid,items in quotes.items():
        tapes[cid]=sorted(items.values(),key=lambda q:native.clock(q["at_utc"]))
    return {"member_counts":dict(counts),"distinct_receipts":len(identities),
            "quote_candidates":len(tapes)},conflicting


def read_original_supplement(native, path, trial):
    """Read the Mini-PC's verified, deduplicated original supplement, offline.

    Journal and quote bytes are independently hash-checked. Candle rows are
    host-verified projections, not original snapshot bytes: their recorded
    witness clocks are used without claiming independent snapshot verification.
    Late historical closes and price-only data never supply decision quotes.
    """
    grouped = collections.defaultdict(list)
    bars = collections.defaultdict(dict)
    tapes = collections.defaultdict(list)
    conflicts = collections.defaultdict(set)
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names):
            raise ValueError("Duplicate supplement ZIP member")
        manifest = json.loads(archive.read("Auswertungsnachweis.json"))
        if (manifest["kind"] != "R7_STRATEGY_ORIGINAL_SUPPLEMENT_V1"
                or manifest["source_commit"] != trial["source_commit"]
                or manifest["completion"] != "ORIGINAL_READ_COMPLETE_FOR_LOCATED_SOURCES"
                or manifest["production_writes"] is not False
                or manifest["writer_control_actions"] is not False
                or any((manifest["errors"], manifest["ack_without_read_receipt"],
                        manifest["disputed_receipts"], manifest["quote_conflicts"]))):
            raise ValueError("Incomplete, conflicting or mismatched supplement")
        series, cutoff = manifest["series_id"], native.clock(manifest["cutoff_utc"])

        def rows(name):
            with archive.open(name) as handle:
                for line in handle:
                    yield json.loads(line)

        def originals(name):
            for envelope in rows(name):
                raw = envelope["raw_utf8"].encode("utf-8")
                if hashlib.sha256(raw).hexdigest() != envelope["sha256"]:
                    raise ValueError("Supplement original digest mismatch")
                yield envelope, json.loads(raw)

        ack_list = json.loads(archive.read("verified-ack-union.json"))
        acked = set(ack_list)
        seen = set()
        for envelope, row in originals("original-journal.jsonl"):
            eid = native.event_id(row)
            if (envelope["name"] != eid+".json" or eid in seen or eid not in acked
                    or envelope["acked"] is not True or envelope["disputed"] is not False
                    or row["series_id"] != series or row["orders"] is not False
                    or row["real_money_actions"] is not False
                    or native.clock(row["known_at_utc"]) > cutoff):
                raise ValueError("Supplement journal identity, time or ACK mismatch")
            seen.add(eid)
            grouped[row["candidate_id"]].append((eid, row))
        if seen != acked or len(seen) != len(ack_list) or len(seen) != manifest["acked_ids"]:
            raise ValueError("Supplement journal/ACK inventory mismatch")

        fills = {}
        for cid, records in grouped.items():
            entries = [r for _,r in records if r["phase"] == "PAPER_FILL" and r["result"] == "PAPER_FILLED"]
            if len(entries) == 1:
                fills[cid] = entries[0]
        if len(fills) != manifest["fill_count"]:
            raise ValueError("Supplement fill inventory mismatch")
        pairs = {r["pair"] for r in fills.values()}
        seen_quotes = set()
        for envelope, row in originals("original-bid-ask.jsonl"):
            digest = envelope["sha256"]
            at = native.clock(row["at_utc"])
            if (envelope["name"] != digest+".quote" or digest in seen_quotes
                    or row["kind"] != "R7_ACCEPTED_SWEEP_QUOTE_V1" or row["series_id"] != series
                    or at > cutoff):
                raise ValueError("Supplement quote identity mismatch")
            seen_quotes.add(digest)
            native._quote(row, row["at_utc"], row["at_utc"], row["pair"], QUOTE_AGE_SECONDS)
            fill = fills.get(row["candidate_id"])
            if fill is None:
                continue
            if row["pair"] != fill["pair"]:
                raise ValueError("Supplement fill/quote pair mismatch")
            if at > native.clock(fill["known_at_utc"]):
                tapes[row["candidate_id"]].append(row)
        if len(seen_quotes) != manifest["counts"]["capture_dir.quote"]:
            raise ValueError("Supplement quote inventory mismatch")
        for tape in tapes.values():
            tape.sort(key=lambda q:native.clock(q["at_utc"]))
            if any(native.clock(a["at_utc"]) == native.clock(b["at_utc"]) for a,b in zip(tape,tape[1:])):
                raise ValueError("Conflicting supplement decision clocks")

        def minute_clock(epoch):
            if type(epoch) is not int or epoch % 60:
                raise ValueError("Invalid projected candle start")
            return datetime.fromtimestamp(epoch, timezone.utc)

        def witness(value, minute):
            captured, observed = (datetime.fromtimestamp(x, timezone.utc) for x in value[:2])
            digest = value[2]
            if (len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest)
                    or not minute+MINUTE <= observed <= captured <= cutoff):
                raise ValueError("Invalid projected candle witness")
            return captured

        for row in rows("conflicting-1m.jsonl"):
            conflicts[row["pair"]].add(minute_clock(row["start_utc"]))
        if sum(map(len, conflicts.values())) != manifest["candle_conflicts"]:
            raise ValueError("Supplement candle conflict inventory mismatch")
        previous = None
        candle_count = prospective_count = 0
        for row in rows("original-closed-1m-deduplicated.jsonl"):
            pair, minute = row["pair"], minute_clock(row["start_utc"])
            index_key = (pair, minute)
            if ((previous is not None and index_key <= previous)
                    or minute in conflicts.get(pair, ())):
                raise ValueError("Duplicate, unsorted or disputed projected candle")
            previous = index_key
            candle_count += 1
            first = witness(row["first_known_observed_sha256"], minute)
            o,h,l,c = row["ohlc"]
            if (not all(type(v) in (float,int) and math.isfinite(v) for v in (o,h,l,c))
                    or not 0 < l <= min(o,c) <= max(o,c) <= h):
                raise ValueError("Invalid projected candle prices")
            prospective = row["prospective_15m_known_observed_sha256"]
            if prospective is None:
                continue
            captured = witness(prospective, minute)
            if captured < first or captured-minute-MINUTE > 15*MINUTE:
                raise ValueError("Late or inconsistent prospective candle witness")
            prospective_count += 1
            if pair in pairs:
                bars[pair][minute] = (captured, {"start_at_utc":minute.isoformat(),
                    "open":o, "high":h, "low":l, "close":c})
    coverage = {"supplement_kind":manifest["kind"], "series_id":series,
                "distinct_receipts":len(seen), "distinct_original_quotes":len(seen_quotes),
                "quote_candidates":len(tapes), "projected_minute_bars":candle_count,
                "prospective_minute_bars":prospective_count,
                "candle_evidence":"HOST_VERIFIED_PROJECTION_NOT_INDEPENDENT_RAW_SNAPSHOT_HASH",
                "ack_evidence":"HOST_VERIFIED_ACK_UNION_MATCHES_ORIGINAL_RECEIPT_IDENTITIES",
                "cutoff_utc":manifest["cutoff_utc"]}
    return grouped, bars, acked, tapes, conflicts, coverage


def adaptive_report(matched):
    paired=[c for c in matched["cases"] if set(c.get("adaptive_exit_comparison",{}))=={"PR921","ADAPTIVE"}]
    result={"scope":"MATCHED_EXISTING_SCOUT_EXIT_POLICIES_ONLY",
            "matched":len(paired),"total_cases":len(matched["cases"]),
            "entry_comparison":"NOT_ESTABLISHED_WITHOUT_COMPLETE_PIT_PRE_ENTRY_INPUTS",
            "portfolio_drawdown":"NOT_ESTABLISHED_WITHOUT_PORTFOLIO_EVENT_REPLAY",
            "stage2":"EXCLUDED_EXISTING_MATCHED_COHORT",
            "source_effect":"NOT_ESTABLISHED_WITHOUT_ORIGINAL_PIT_SOURCE_SNAPSHOTS",
            "memory_conditions":"CONTINUOUS_WITNESSED_CANDLES; RESTART_AND_NATIVE_CACHE_AVAILABILITY_NOT_REPLAYED",
            "profitability_proven":False,"arms":{}}
    for arm in ("PR921","ADAPTIVE"):
        values=[x["adaptive_exit_comparison"][arm] for x in paired]
        n=len(values)
        net=[x["net_eur"] for x in values]
        gains=[x for x in net if x>0]
        losses=[x for x in net if x<0]
        result["arms"][arm]={"net_eur":math.fsum(net) if n else None,
            "profit_factor":math.fsum(gains)/-math.fsum(losses) if losses else None,
            "mean_win_eur":math.fsum(gains)/len(gains) if gains else None,
            "mean_loss_eur":math.fsum(losses)/len(losses) if losses else None,
            "expectancy_eur":math.fsum(net)/n if n else None,
            "fees_eur":math.fsum(x["fees_eur"] for x in values) if n else None,
            "capital_eur_minutes":math.fsum(x["capital_eur_minutes"] for x in values) if n else None,
            "holding_minutes":sorted(x["holding_minutes"] for x in values),
            "worst_single_position_mark_eur":min((x["minimum_net_eur"] for x in values),default=None)}
    result["paired_net_delta_eur"]=(result["arms"]["ADAPTIVE"]["net_eur"]-result["arms"]["PR921"]["net_eur"] if paired else None)
    return result


def load_pinned_baseline_position_module(path, expected_blob):
    """Use actual PR921 source, not a behaviour flag in the candidate module."""
    from importlib.util import spec_from_file_location, module_from_spec
    if path is None or not path.is_file() or path.is_symlink():
        raise ValueError("Separate regular PR921 position module required")
    raw=path.read_bytes().replace(b"\r\n",b"\n")
    blob=hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
    if blob!=expected_blob or blob!="2a19c0419f1c3d36252f195a2e83bb85560ca8a7":
        raise ValueError("Exact protected PR921 position module required")
    spec=spec_from_file_location("r7_pr921_position_reference",path)
    if spec is None or spec.loader is None:
        raise ValueError("Cannot load PR921 reference")
    module=module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive",type=Path)
    parser.add_argument("source_root",type=Path)
    parser.add_argument("--trial",type=Path,required=True)
    parser.add_argument("--quotes",type=Path)
    parser.add_argument("--original-archive",type=Path,action="append",default=[],
                        help="Existing verified full R7-Originalbestand directory; read-only.")
    parser.add_argument("--adaptive-candidate-blob",help="Exact candidate module Git blob for an offline PR921/adaptive comparison.")
    parser.add_argument("--baseline-position-module",type=Path,help="Separate exact protected PR921 position source, required with --adaptive-candidate-blob.")
    parser.add_argument("--horizon-minutes",type=int,choices=(30,60,120,360,1440,4320),default=120)
    parser.add_argument("--output",type=Path)
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    api = runpy.run_path(str(here/"R7-Originaldaten-Vergleich-v2.py"))
    scorer = runpy.run_path(str(here/"R7-Paper-Lernvergleich-v3.py"))
    trial = api["read_trial"](args.trial)
    root = args.source_root.resolve()
    module = root/"paper_evaluator"/"v3_paper_position_protection_v1.py"
    raw = module.read_bytes().replace(b"\r\n",b"\n")
    blob = hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
    if args.adaptive_candidate_blob:
        if trial["native_position_module_git_blob"]!="2a19c0419f1c3d36252f195a2e83bb85560ca8a7" or blob!=args.adaptive_candidate_blob:
            raise ValueError("Expected exact PR921 baseline trial and pinned adaptive module")
    elif blob != trial["native_position_module_git_blob"]:
        raise ValueError("R7 native source blob mismatch")
    sys.dont_write_bytecode = True
    sys.path.insert(0,str(root))
    native = importlib.import_module("paper_evaluator.v3_paper_position_protection_v1")
    if Path(native.__file__).resolve() != module:
        raise ValueError("Unexpected R7 module source")
    baseline=(load_pinned_baseline_position_module(args.baseline_position_module,trial["native_position_module_git_blob"])
              if args.adaptive_candidate_blob else None)
    with zipfile.ZipFile(args.archive) as archive:
        supplement = "Auswertungsnachweis.json" in archive.namelist()
    quote_hash = None
    if supplement:
        if args.quotes or args.original_archive:
            parser.error("Use a verified supplement alone; do not merge it with other tapes")
        grouped,bars,acked,tapes,conflicts,original_report = read_original_supplement(native,args.archive,trial)
    else:
        manifest, grouped, bars, acked, _ = api["read_evidence"](args.archive,trial)
        tapes = {}
        if args.quotes:
            raw = args.quotes.read_bytes()
            doc = json.loads(raw)
            if doc["kind"] != "R7_ORIGINAL_DECISION_QUOTES_V1" or doc["series_id"] != manifest["runtime"]["series_id"]:
                raise ValueError("Quote tape series or format mismatch")
            if set(doc["candidates"])-set(grouped):
                raise ValueError("Quote tape contains unknown candidates")
            tapes = doc["candidates"]
            quote_hash = hashlib.sha256(raw).hexdigest()
        original_report,conflicts=augment_original_archives(native,args.original_archive,grouped,bars,acked,tapes,
                                                            series_id=manifest["runtime"]["series_id"])
    # Reject foreign quote identities even after merging the full originals.
    if set(tapes)-set(grouped):
        raise ValueError("Archive quote without original candidate")
    matched = observations(native,api,grouped,bars,acked,tapes,trial,timedelta(minutes=args.horizon_minutes),
                           candle_conflicts=conflicts,adaptive_compare=bool(args.adaptive_candidate_blob),
                           baseline_native=baseline,candidate_blob=blob)
    result = {"observations":matched,"economic_report":scorer["evaluate"](matched),
              "quote_quality_report":quality_report(matched),
              "early_cost_floor_sensitivity":sensitivity_report(matched,scorer),
              "structure_price_diagnostic":structure_price_report(matched),
              "source_commit":trial["source_commit"],"native_source_blob":blob,
              "archive_sha256":hashlib.sha256(args.archive.read_bytes()).hexdigest(),
              "input_quote_tape_sha256":quote_hash,
              "original_archive_coverage":original_report,
              "adaptive_exit_comparison":adaptive_report(matched) if args.adaptive_candidate_blob else None}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output or Path(os.environ["USERPROFILE"])/"Downloads"/f"R7-Wirtschaftsreplay-{stamp}.json"
    with output.open("x",encoding="utf-8") as handle:
        json.dump(result,handle,indent=2,allow_nan=False)
    print(output)


if __name__ == "__main__":
    main()
