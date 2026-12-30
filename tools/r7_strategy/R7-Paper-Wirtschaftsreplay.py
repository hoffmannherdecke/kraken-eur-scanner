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
simulate Stage2 in the legacy A/P1/P2 exit-only study. It creates no real or
production receipts.

Controlled prospective comparison (offline, not a second writer):
use the exact protected PR921 reference modules separately, with
--baseline-position-module, --baseline-entry-module, --baseline-rule-module,
--adaptive-candidate-blob (the installed adaptive position Git blob),
and --controlled-all-horizons (30m, 1h, 2h, 6h, 24h, 72h). The trial's
source_commit identifies the evidence export, and its reference position blob
must identify PR921 in this comparison mode. The same captured decision
inputs are used by both policies. Quote/path gaps, omitted inputs, and
unobserved WAIT descendants remain censored. Capital/size, partial exit,
Stage2 and source ablations are research arms, not changes to signed limits.
The comparison covers matched witnessed opportunities, not a complete
alternative market opportunity universe.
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


def replay(native, api, fill, index, frames, profile, *, early_floor=False, historical_921=False, checkpoint=lambda:None):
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
        checkpoint()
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
                 previous_cases=(),adaptive_compare=False, baseline_native=None, candidate_blob=None, checkpoint=lambda:None):
    if adaptive_compare and (baseline_native is None or not candidate_blob):
        raise ValueError("Exact separate PR921 position module and candidate blob required for comparison")
    reference=baseline_native if adaptive_compare else native
    cases = []
    previous = {case["case_id"]: case for case in previous_cases}
    trial_digest = api["fingerprint"](trial)
    for cid, records in sorted(grouped.items()):
        checkpoint()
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
        indexes = all_bars.get(fill["pair"], {})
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
            outcome,error = replay(reference,api,fill,indexes,frames,trial["exit_policies"].get(name),checkpoint=checkpoint)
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
                                        trial["exit_policies"][base],early_floor=True,checkpoint=checkpoint)
                if error:
                    sensitivity = {"status": "INCOMPLETE", "reason": error}
                    break
                sensitivity[name] = {**outcome,"quote_path_sha256":path_binding}
            if not sensitivity.get("status"):
                case["early_floor_sensitivity"] = sensitivity
            if adaptive_compare:
                paired={}
                for name,model in (("PR921",reference),("ADAPTIVE",native)):
                    outcome,error=replay(model,api,fill,indexes,frames,trial["exit_policies"]["P2"],checkpoint=checkpoint)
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
                if old and "comparison_input" in old:
                    if "comparison_input" in row and old["comparison_input"]!=row["comparison_input"]:
                        raise ValueError("conflicting original comparison input")
                    row={**row,"comparison_input":old["comparison_input"]}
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


def historical_capital_sensitivity(native, grouped, acked, tapes, *, checkpoint=lambda:None):
    """Actual ledger economics only, no fitted parameter or invented execution.

    Risk budgets use the 2% and 4% stop-distance scenarios predeclared in the
    01.12.2026 research, not a threshold selected from these outcomes.
    Proportional resizing holds all observed execution prices and transitions
    fixed. Report partial minimum violations explicitly; it is NOT a native
    execution or counterfactual entry/exit/portfolio claim.
    """
    factor=(1-native.SLIPPAGE)*(1-native.FEE)
    arms={name:[] for name in ("ACTUAL","RISK_2PCT","RISK_4PCT")}
    stage_diagnostic=collections.Counter()
    partial_deltas=[]
    included=0
    for cid,records in grouped.items():
        checkpoint()
        trades=sorted((r for eid,r in records if r["phase"] in
            ("PAPER_FILL","PAPER_STAGE2","PAPER_STOP_UPDATE","PAPER_PARTIAL_EXIT","PAPER_EXIT")
            and eid in acked),key=lambda r:native.clock(r["known_at_utc"]))
        if (len([r for r in trades if r["phase"]=="PAPER_FILL"])!=1
                or len([r for r in trades if r["phase"]=="PAPER_EXIT"])!=1
                or any(eid not in acked for eid,r in records if r["phase"] in
                    ("PAPER_FILL","PAPER_STAGE2","PAPER_STOP_UPDATE","PAPER_PARTIAL_EXIT","PAPER_EXIT"))):
            continue
        fill=next(r for r in trades if r["phase"]=="PAPER_FILL")
        exit_=next(r for r in trades if r["phase"]=="PAPER_EXIT")
        d=fill["data"]
        initial=d["paper_entry_qty"]*d["paper_entry_ask_eur"]+d["paper_entry_fee_eur"]
        risk=initial-d["paper_entry_qty"]*d["validated_stop_eur"]*factor
        if not risk>0:
            continue
        included+=1
        cancellation=min(native.clock(exit_["known_at_utc"]),
            native.clock(fill["known_at_utc"])+MINUTE*d["stage2_ttl_minutes"],
            *(native.clock(r["known_at_utc"]) for r in trades if r["phase"] in ("PAPER_PARTIAL_EXIT","PAPER_STOP_UPDATE")))
        hit=False
        for q in tapes.get(cid,[]):
            at=native.clock(q["at_utc"])
            if native.clock(fill["known_at_utc"])<at<cancellation:
                try:
                    native._quote(q,q["at_utc"],q["at_utc"],fill["pair"],QUOTE_AGE_SECONDS)
                except (KeyError,ValueError,TypeError):
                    continue
                hit |= q["bid"]>=d["validated_stage2_eur"]
        stage_diagnostic["observed_trigger_before_cancellation" if hit else "no_observed_trigger_not_proof_of_no_hit"]+=1
        stage_diagnostic["actual_stage2_fills"]+=sum(r["phase"]=="PAPER_STAGE2" for r in trades)
        for r in trades:
            if r["phase"]=="PAPER_PARTIAL_EXIT":
                px=exit_["data"]["paper_exit_bid_eur"]
                # Same actual terminal price, no claim stop/holding path stays same.
                sold=r["data"]["position_exit_qty"]
                no_partial=sold*px*(1-native.FEE)-r["data"]["position_released_cost_eur"]
                partial_deltas.append(r["data"]["position_net_pnl_eur"]-no_partial)
        scales={"ACTUAL":1.0}
        for distance in (.02,.04):
            cap=native.SCOUT_EUR*((1+native.FEE)-(1-distance)*factor)
            scales[f"RISK_{int(distance*100)}PCT"]=min(1.0,cap/risk)
        for name,scale in scales.items():
            for r in trades:
                data=r["data"];phase=r["phase"]; cost_delta=net=fee=0.; invalid_partial=False
                if phase=="PAPER_FILL":
                    cost_delta=initial;fee=data["paper_entry_fee_eur"]
                elif phase=="PAPER_STAGE2":
                    cost_delta=data["paper_stage2_qty"]*data["paper_stage2_fill_eur"]+data["paper_stage2_fee_eur"]
                    fee=data["paper_stage2_fee_eur"]
                elif phase in ("PAPER_PARTIAL_EXIT","PAPER_EXIT"):
                    cost_delta=-(data["position_released_cost_eur"] if phase=="PAPER_PARTIAL_EXIT" else data["position_cost_eur"])
                    net=data["position_net_pnl_eur"];fee=data["paper_exit_fee_eur"]
                    if phase=="PAPER_PARTIAL_EXIT":
                        px=data["paper_exit_bid_eur"]*(1-native.FEE)
                        invalid_partial=min(data["position_exit_qty"],data["position_remaining_qty"])*px*scale<15.
                arms[name].append((native.clock(r["known_at_utc"]),cid,cost_delta*scale,net*scale,fee*scale,invalid_partial))
    reports={}
    for name,events in arms.items():
        balance=realized=peak=drawdown=peak_capital=fees=0.
        for at,cid,cost,net,fee,_ in sorted(events):
            balance+=cost;realized+=net;fees+=fee;peak=max(peak,realized)
            drawdown=max(drawdown,peak-realized);peak_capital=max(peak_capital,balance)
        reports[name]={"closed_cases":included,"net_eur":realized,"fees_eur":fees,
            "peak_actual_schedule_cost_eur":peak_capital,"realized_only_drawdown_eur":drawdown,
            "partial_minimum_15_eur_violations":sum(e[-1] for e in events)}
    return {"scope":"ACTUAL_ACKED_CLOSED_TRANSITIONS_FIXED_PRICE_LINEAR_SENSITIVITY_NOT_EXECUTABLE",
            "risk_scenario_provenance":"2026-12-01_WIRTSCHAFTLICHE_FORSCHUNG_2_AND_4_PERCENT",
            "arms":reports,"stage2_observed_trigger_diagnostic":dict(stage_diagnostic),
            "stage2_cap_and_missing_quotes":"NO_HISTORICAL_COUNTERFACTUAL_STAGE2_EXECUTION_CLAIM",
            "actual_partial_versus_same_terminal_price_delta_eur":partial_deltas,
            "profitability_proven":False}


PR921_ENTRY_BLOBS={"rule":"75bbe9dd87e587962b43a3782c6c138b109aeddc",
                   "entry":"2af59c29d271028faaf99c7279660a805475029d"}


def load_pinned_entry_comparison(rule_path, entry_path):
    """Exact immutable prior source, only loaded by the offline research path.

    Inject the old rule ONLY into the old wrapper's private import namespace;
    never swap sys.modules in the running V3 process or mutate strategy state.
    """
    import builtins
    import types
    def load(path,kind,namespace=None):
        if path is None or not path.is_file() or path.is_symlink():
            raise ValueError("Exact regular PR921 reference file required")
        raw=path.read_bytes().replace(b"\r\n",b"\n")
        digest=hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
        if digest!=PR921_ENTRY_BLOBS[kind]:
            raise ValueError("PR921 entry reference blob mismatch")
        module=types.ModuleType("r7_pr921_"+kind)
        if namespace is not None:
            module.__dict__["__builtins__"]=namespace
        exec(compile(raw,str(path),"exec"),module.__dict__)
        return module
    rule=load(rule_path,"rule")
    original_import=builtins.__import__
    def private_import(name,*args,**kwargs):
        if name=="paper_evaluator.rule_based_paper_decision_v1":
            return rule
        return original_import(name,*args,**kwargs)
    entry=load(entry_path,"entry",{**vars(builtins),"__import__":private_import})
    return entry.validate_free_rule_based_entry


def evaluate_p4_witness(validator,witness,*,baseline=False,context=None,source=None,
                        use_original_source=True):
    """Re-run only the pure original validator at the original decision clock."""
    kwargs={"decision_at_utc":witness["decision_at_utc"],"slippage_pct_each_side":.08,
            "source_assisted_entry":witness.get("source_assisted_entry") if use_original_source else source}
    if not baseline:
        kwargs["economic_context"]=witness.get("economic_context",{}) if context is None else context
    result=validator(*(witness[k] for k in ("eligibility","candidate","entry_evidence","fresh_ticker","pair_metadata")),**kwargs)
    gate=witness.get("wait_gate")
    if gate is not None:
        clock=lambda k:datetime.fromisoformat(gate[k].replace("Z","+00:00"))
        matched,deadline,checked=(clock(k) for k in ("matched_at_utc","deadline_utc","checked_at_utc"))
        if not matched<=checked<deadline or (checked-matched).total_seconds()>120:
            result={**result,"decision":"REJECT","status":"WAIT_FRESH_REVIEW_EXPIRED",
                    "reason_codes":["WAIT_FRESH_REVIEW_EXPIRED"]}
    return result


def controlled_entry_comparison(native,grouped,acked,*,baseline=None,checkpoint=lambda:None):
    """Paired P4 decisions and individual source/horizon ablations, no trades.

    Reproduction of the deployed decision is required before a comparison.
    Only exact-candidate inputs and ACKed P4 receipts qualify. Price outcomes
    and WAIT descendants are separate hypotheses, not fabricated fills.
    """
    import copy
    from paper_evaluator.v3_full_entry_decision_candidate_v1 import validate_free_rule_based_entry
    counts=collections.Counter(); changes=collections.defaultdict(collections.Counter)
    size_changes=collections.Counter()
    plans={}; cases=[]
    for cid,records in sorted(grouped.items()):
        checkpoint()
        p4=[(eid,r) for eid,r in records if r["phase"]=="P4_VALIDATION"]
        for eid,row in p4:
            witness=row["data"].get("market_phase_evidence",{}).get("comparison_input",{})
            if eid not in acked or witness.get("status")!="CAPTURED":
                counts["MISSING_OR_UNACKED_PIT_INPUT"]+=1;continue
            if len(p4)!=1 or witness.get("kind")!="R7_P4_COMPARISON_INPUT_V1":
                counts["AMBIGUOUS_P4"]+=1;continue
            try:
                if (witness["candidate"]["candidate_id"]!=cid or witness["candidate"]["pair"]!=row["pair"]
                        or native.clock(witness["decision_at_utc"])>native.clock(row["known_at_utc"])):
                    raise ValueError("comparison identity")
                current=evaluate_p4_witness(validate_free_rule_based_entry,witness)
                if current["decision"]!=row["data"]["p4_decision"] or current["status"]!=row["data"]["p4_status"]:
                    raise ValueError("decision mismatch")
                if current["decision"]=="BUY_SCOUT":
                    for k,actual in (("stop_eur","validated_stop_eur"),("stage2_trigger_eur","validated_stage2_eur"),
                                     ("total_round_trip_cost_pct","total_cost_pct"),("expected_remaining_move_pct","expected_remaining_move_pct")):
                        if current[k]!=row["data"][actual]:
                            raise ValueError("buy contract mismatch")
                if current["decision"]=="BUY_SCOUT":
                    size=current.get("economic_evidence",{}).get("adaptive_allocation")
                    if size!=row["data"].get("market_phase_evidence",{}).get("adaptive_allocation"):
                        raise ValueError("deployed allocation mismatch")
                    fills=[r for e,r in records if r["phase"]=="PAPER_FILL" and r["result"]=="PAPER_FILLED" and e in acked]
                    if size is not None and (len(fills)!=1 or not native.valid_scout_size(fills[0]["data"],row["data"])):
                        raise ValueError("deployed fill size not verified")
                if current["decision"]=="WAIT":
                    wait=[r for e,r in records if r["phase"]=="WAIT_WATCH" and r["event_key"]==row["event_key"] and e in acked]
                    if (len(wait)!=1 or wait[0]["data"]["raw_watch_conditions"]!=current["watch_conditions"]
                            or wait[0]["data"]["raw_wait_ttl_minutes"]!=current["ttl_minutes"]):
                        raise ValueError("wait contract mismatch")
                if current["decision"] not in ("BUY_SCOUT","WAIT","REJECT"):
                    raise ValueError("unknown decision")
            except (KeyError,ValueError,TypeError,OverflowError,AttributeError):
                counts["DEPLOYED_DECISION_NOT_REPRODUCED"]+=1;continue
            counts["REPRODUCED"]+=1
            base=evaluate_p4_witness(baseline,witness,baseline=True) if baseline else None
            if base is not None:
                changes["PR921_TO_ADAPTIVE"][base["decision"]+"->"+current["decision"]]+=1
            ctx=witness.get("economic_context",{})
            variants={}
            source=witness.get("source_assisted_entry")
            names=set(ctx.get("research_context",{}).get("sources",{}))
            names.update(h.get("name") for h in ctx.get("source_event_hints",[]) if h.get("name"))
            names.update(h.get("name") for h in (source or {}).get("hints",[]) if h.get("name"))
            names.update(k for k in ("global_market_crosscheck","economic_history") if k in ctx)
            for name in sorted(names):
                modified=copy.deepcopy(ctx)
                if name=="economic_history":
                    # Ablate learned/cohort outcomes, not spendable cash,
                    # total exposure or ACK authority required for execution.
                    if name in modified:
                        for field in ("day_returns_pct","recent_episode_returns_pct","recent_episode_ages_hours",
                                      "followup_episode_returns","research_class_returns"):
                            modified[name].pop(field,None)
                else:
                    modified.pop(name,None)
                modified.get("research_context",{}).get("sources",{}).pop(name,None)
                if "source_event_hints" in modified:
                    modified["source_event_hints"]=[h for h in modified["source_event_hints"] if h.get("name")!=name]
                hints=copy.deepcopy(source)
                if hints:
                    hints["hints"]=[h for h in hints.get("hints",[]) if h.get("name")!=name]
                variants[name]=(modified,hints)
            source_variants={}
            for name,(context,hints) in variants.items():
                without=evaluate_p4_witness(validate_free_rule_based_entry,witness,context=context,
                                            source=hints,use_original_source=False)
                source_variants[name]=without
                changes[name][without["decision"]+"->"+current["decision"]]+=1
                if (without["decision"]==current["decision"]=="BUY_SCOUT"
                        and without.get("economic_evidence",{}).get("adaptive_allocation",{}).get("scout_eur")
                        !=current.get("economic_evidence",{}).get("adaptive_allocation",{}).get("scout_eur")):
                    size_changes[name]+=1
            for key in witness["entry_evidence"]["frames"]["15"].get("economic_horizons",{}):
                modified=copy.deepcopy(witness)
                del modified["entry_evidence"]["frames"]["15"]["economic_horizons"][key]
                without=evaluate_p4_witness(validate_free_rule_based_entry,modified)
                changes["HORIZON_"+key][without["decision"]+"->"+current["decision"]]+=1
            case={"candidate_id":cid,"pair":row["pair"],"known_at_utc":row["known_at_utc"],
                  "adaptive":current["decision"],"pr921":base["decision"] if base else None,
                  "origin":witness["candidate"].get("entry_origin","SCANNER")}
            cases.append(case)
            if base is not None and base["decision"] in ("BUY_SCOUT","WAIT","REJECT"):
                plans[cid]={"record":row,"witness":witness,"PR921":base,"ADAPTIVE":current,
                    "source_variants":source_variants}
    return {"scope":"IDENTICAL_CAPTURED_P4_INPUTS_NO_PRODUCTION_ACTION","counts":dict(counts),
            "reference_blobs":PR921_ENTRY_BLOBS if baseline else None,
            "decision_changes":{k:dict(v) for k,v in changes.items()},"scout_size_changes":dict(size_changes),"cases":cases,
            "economic_effect":"NOT_INFERRED_FROM_DECISION_CHANGES","profitability_proven":False},plans


def controlled_case_path(native, api, plan, cid, records, bars, tape, horizon, *,
                         arm, risk_distance=None, allow_stage2=True, allow_partial=True,
                         checkpoint=lambda:None,omit_source=None):
    """Same recorded market conditions; a pure isolated synthetic position.

    Exact strategy times/context for actual sweeps, explicitly simulated
    decisions for prospective non-invested comparison observations.
    A missing strategy clock, ambiguous witness or quote gap censors the
    outcome. No new exchange requests, journal operations or trading authority.
    """
    decision=plan[arm]
    if decision["decision"]!="BUY_SCOUT":
        return {"status":"NO_IMMEDIATE_SCOUT","decision":decision["decision"],"events":[],
                "net_eur":0.,"fees_eur":0.,"capital_eur_minutes":0.}
    row=plan["record"]; witness=plan["witness"]; pair=row["pair"]
    fills=[r for _,r in records if r["phase"]=="PAPER_FILL" and r["result"]=="PAPER_FILLED"]
    start=native.clock(fills[0]["known_at_utc"] if len(fills)==1 else row["known_at_utc"])
    fresh=witness["fresh_ticker"]
    try:
        if not 0<=(start-native.clock(fresh["observed_at_utc"])).total_seconds()<=QUOTE_AGE_SECONDS:
            return {"status":"ENTRY_EXECUTION_CLOCK_UNPROVEN"}
        price=decision["execution_ask_eur"]
        factor=(1-native.SLIPPAGE)*(1-native.FEE)
        notional=decision.get("scout_eur",native.SCOUT_EUR)
        if risk_distance is not None:
            risk=1+native.FEE-decision["stop_eur"]/price*factor
            cap=native.SCOUT_EUR*(1+native.FEE-(1-risk_distance)*factor)
            if risk<=0:
                return {"status":"INVALID_SCOUT_RISK"}
            notional=min(native.SCOUT_EUR,cap/risk)
            history=witness.get("economic_context",{}).get("economic_history",{})
            if type(history.get("spendable_cash_eur")) in (float,int):
                notional=min(notional,history["spendable_cash_eur"]/(1+native.FEE))
            meta=witness["pair_metadata"]
            if notional<max(float(meta.get("costmin") or 0),float(meta.get("ordermin") or 0)*price):
                return {"status":"NO_IMMEDIATE_SCOUT","decision":"SKIP_UNDER_OBSERVED_MINIMUM",
                    "events":[],"net_eur":0.,"fees_eur":0.,"capital_eur_minutes":0.}
        fill={**row,"phase":"PAPER_FILL","result":"PAPER_FILLED",
              "known_at_utc":start.isoformat(),"data":{
                "paper_entry_ask_eur":price,"paper_entry_qty":
                    (native.scout_quantity(notional,price,adaptive=True)
                     if arm!="PR921" and decision.get("economic_evidence",{}).get("adaptive_allocation") else round(notional/price,10)),
                "paper_entry_fee_eur":round(notional*native.FEE,6),
                "validated_stop_eur":decision["stop_eur"],"validated_stage2_eur":decision["stage2_trigger_eur"],
                "stage2_ttl_minutes":decision["stage2_ttl_minutes"],
                "total_cost_pct":decision["total_round_trip_cost_pct"],
                "market_phase_evidence":decision.get("economic_evidence",{})}}
        state=api["position"](fill,native)
        state.update(trigger=decision["stage2_trigger_eur"],original_cost_pct=decision["total_round_trip_cost_pct"])
        frames,gap=check_quotes(native,[q for q in tape if native.clock(q["at_utc"])>start],start,horizon,pair)
        if not frames:
            return {"status":gap or "MISSING_ORIGINAL_QUOTES"}
        if gap not in (None,"QUOTE_COVERAGE_GAP_OVER_60_SECONDS","MATURE_DECISION_QUOTE_PATH_MISSING"):
            return {"status":gap}
        events=[{"at":start.isoformat(),"type":"SCOUT","cost_delta":state["cost"],"net":0.,
                 "fee":fill["data"]["paper_entry_fee_eur"]}]
        fees=events[0]["fee"];realized=capital=0.;last=start;partial_count=stage_count=0
        # The time index preserves original witnesses. Nothing from a later
        # archive capture is admitted at an earlier observed timestamp.
        witnessed=sorted((captured,minute,bar) for minute,(captured,bar) in bars.items() if minute>=start-4320*MINUTE)
        known={};cursor=0
        adaptive=arm!="PR921"
        strategy_model="EXACT_OPEN_SWEEP_CLOCKS_AND_MARKET_ONLY_SENSITIVITY"
        for at,q in frames:
            checkpoint()
            while cursor<len(witnessed) and witnessed[cursor][0]<=at:
                captured,minute,bar=witnessed[cursor]
                known[minute]=(captured,bar);cursor+=1
            trace=q.get("comparison_input",{})
            captured=trace.get("status")=="CAPTURED"
            market_only=captured and trace.get("kind")=="R7_MARKET_ONLY_COMPARISON_INPUT_V1"
            direct=captured and trace.get("kind")=="R7_POSITION_COMPARISON_INPUT_V1"
            received=trace.get("quote_received_at_utc",q["at_utc"]) if direct else q["at_utc"]
            quote=native._quote(q,received,received,pair,QUOTE_AGE_SECONDS)
            state["pending_trade_ack"]=["OBSERVED_ACK_PENDING"] if trace.get("pending_trade_acks",0) else []
            receipt=native._trade_receipt(state,quote,at.isoformat())
            evidence={}
            effective_at=at
            if receipt is None:
                if not (direct or market_only):
                    return {"status":"ORIGINAL_STRATEGIC_INPUT_MISSING"}
                policy=trace.get("exit_policy")
                if policy is not None:
                    policy=dict(policy,candidate_id=cid)
                mode=trace.get("strategy_mode") if direct else ("ANALYZED" if policy else "NO_POLICY")
                if market_only and policy:
                    required=max(policy["atr_period"],policy["momentum_period"])+1
                    first=start.replace(second=0,microsecond=0)
                    if first<start: first+=MINUTE
                    mode="WARMUP" if at<first+required*MINUTE else "ANALYZED"
                if direct and mode in ("ANALYZED","WARMUP","PARTIAL_ONLY"):
                    effective_at=native.clock(trace["strategy_at_utc"])
                    if not at<=effective_at or not 0<=(effective_at-quote["observed_at"]).total_seconds()<=QUOTE_AGE_SECONDS:
                        return {"status":"ORIGINAL_STRATEGY_CLOCK_INVALID"}
                if mode=="WARMUP" and adaptive and policy:
                    # Re-evaluate the exact prospective warmup opportunity
                    # from the same clock, source inputs and spendable capital.
                    growth=False
                    if native.adaptive_position(state):
                        from paper_evaluator.rule_based_paper_decision_v1 import qualitative_thesis,economic_market_context
                        context=trace.get("economic_context",{})
                        thesis=qualitative_thesis(context,pair,effective_at,{},market=economic_market_context(context,pair,effective_at))
                        evidence={"qualitative_thesis":thesis,"combined_score":thesis["source_impulse"],"regime":"WARMUP"}
                        stage=trace.get("stage2_policy")
                        cash=trace.get("spendable_before_stage2_eur")
                        if stage and cash is not None and trace.get("stage2_global_gate"):
                            addition=native.adaptive_stage2_notional(state,quote,effective_at,stage,spendable=cash,evidence=evidence)
                            growth=addition>0 and native.stage2_economics(state,quote,effective_at,stage,notional_eur=addition) is not None
                    if not growth:
                        receipt=native.strategic_net_cost_floor(state,quote,effective_at.isoformat(),policy,
                            economic_context=trace.get("economic_context",{}))
                elif mode=="PARTIAL_ONLY":
                    receipt=native._trade_receipt(state,quote,effective_at.isoformat(),partial_policy=trace.get("partial_policy"))
                elif mode=="ANALYZED" and policy:
                    # Capture clocks can advance between hard-stop and
                    # strategy passes; admit only by the recorded path clock.
                    until=native.clock(trace["path"]["captured_at_utc"]) if direct else effective_at
                    if until>effective_at:
                        return {"status":"STRATEGY_PATH_FUTURE"}
                    while cursor<len(witnessed) and witnessed[cursor][0]<=until:
                        cap,minute,bar=witnessed[cursor]
                        known[minute]=(cap,bar);cursor+=1
                    if direct:
                        bounds=trace["path"]
                        selected=[] if bounds["count"]==0 else [
                            known[m][1] for m in sorted(known) if
                            native.clock(bounds["first"])<=m<=native.clock(bounds["last"])
                            and known[m][0]<=until]
                        if len(selected)!=bounds["count"]:
                            return {"status":"ORIGINAL_STRATEGIC_PATH_NOT_RECREATED"}
                    else:
                        latest=max((m for m,(cap,_) in known.items() if cap<=until),default=None)
                        selected=[]
                        if latest is not None:
                            for offset in range(4321):
                                item=known.get(latest-offset*MINUTE)
                                if item is None or item[0]>until or latest-offset*MINUTE<start:break
                                selected.append(item[1])
                            selected.reverse()
                    assembled={"kind":"KRAKEN_CLOSED_1M_PATH_CAPTURE_V1","source":"KRAKEN_SPOT_EUR_PUBLIC",
                        "pair":pair,"no_future_backfill":True,"historical_late_backfill_excluded":True,
                        "source_snapshots_with_conflicts":False,"max_original_snapshot_lag_minutes":15,
                        "captured_at_utc":until.isoformat(),"closed_bars":selected}
                    context=trace.get("economic_context",{})
                    if omit_source is not None:
                        import copy
                        context=copy.deepcopy(context)
                        if omit_source=="economic_history":
                            context.get(omit_source,{}).pop("day_returns_pct",None)
                        else:
                            context.pop(omit_source,None)
                        context.get("research_context",{}).get("sources",{}).pop(omit_source,None)
                        if "source_event_hints" in context:
                            context["source_event_hints"]=[h for h in context["source_event_hints"] if h.get("name")!=omit_source]
                        if context.get("source_assisted_entry"):
                            context["source_assisted_entry"]["hints"]=[h for h in context["source_assisted_entry"].get("hints",[]) if h.get("name")!=omit_source]
                    result=native.strategic_protection(state,quote,effective_at.isoformat(),policy,assembled,
                        **({"economic_context":context} if adaptive else {}))
                    if result["status"] not in ("HOLD","TIGHTEN","PARTIAL","EXIT"):
                        return {"status":"STRATEGIC_EVIDENCE_"+result["status"]}
                    receipt=result.get("receipt");evidence=result.get("evidence",{})
                elif mode not in ("NO_POLICY","WARMUP"):
                    return {"status":"STRATEGY_NOT_EVALUATED_OR_DEFERRED"}
                if receipt and receipt["phase"]=="PAPER_PARTIAL_EXIT" and not allow_partial:
                    receipt=None
                # Stage2 is always after protection, never rearmed. On market-
                # only tapes this is explicitly a simulated observation.
                stage=trace.get("stage2_policy")
                if market_only and trace.get("stage2_policy_template"):
                    template=trace["stage2_policy_template"]
                    stage={"candidate_id":cid,"trigger_basis":"FRESH_BID",
                        "max_effective_price_eur":state["trigger"]*(1+template["max_price_over_trigger_pct"]/100),
                        "max_position_loss_eur":template["max_position_loss_eur"]}
                stage_gate=(trace.get("stage2_global_gate") is True if direct else not state["pending_trade_ack"])
                economic_clear=not adaptive or not (evidence.get("combined_score",0)<0 and evidence.get("regime")!="RISING")
                if (receipt is None and allow_stage2 and stage and stage_gate and economic_clear
                        and native._stage2_state(state,effective_at)=="PENDING" and quote["bid"]>=state["trigger"]):
                    stage_clock=trace.get("stage2_at_utc",trace.get("stage2_considered_at_utc")) if direct else at.isoformat()
                    if stage_clock is None:
                        return {"status":"STAGE2_DECISION_CLOCK_MISSING"}
                    stage_at=native.clock(stage_clock)
                    if not effective_at<=stage_at or not 0<=(stage_at-quote["observed_at"]).total_seconds()<=QUOTE_AGE_SECONDS:
                        return {"status":"STAGE2_DECISION_CLOCK_INVALID"}
                    effective_at=stage_at
                    if risk_distance is not None and adaptive:
                        # Keep both research tranches below the existing
                        # authorization and reuse the exact Stage2 risk guard.
                        data=native.stage2_economics(state,quote,effective_at,stage,
                            notional_eur=min(native.STAGE2_EUR,notional))
                        receipt={"phase":"PAPER_STAGE2","data":data} if data else None
                    elif adaptive and native.adaptive_position(state):
                        # Individual path uses the available recorded cash;
                        # portfolio model later decides actual joint funding.
                        cash=trace.get("spendable_before_stage2_eur")
                        if cash is None and market_only:
                            cash=plan["witness"].get("economic_context",{}).get("economic_history",{}).get("budget_eur")
                        if cash is None:
                            return {"status":"STAGE2_CAPITAL_CONTEXT_MISSING"}
                        addition=native.adaptive_stage2_notional(state,quote,effective_at,stage,spendable=cash,evidence=evidence)
                        receipt=native._trade_receipt(state,quote,effective_at.isoformat(),stage2_policy=stage,stage2_notional=addition)
                    else:
                        receipt=native._trade_receipt(state,quote,effective_at.isoformat(),stage2_policy=stage)
            capital+=state["cost"]*max(0.,(effective_at-last).total_seconds())/60
            last=effective_at
            if receipt is not None:
                data=receipt["data"];phase=receipt["phase"];fee=net=cost_delta=0.
                state["last_transition_at"]=effective_at
                if data.get("exit_policy_sha256"):
                    state["protection_policy_sha256"]=data["exit_policy_sha256"]
                if phase=="PAPER_STOP_UPDATE":
                    state.update(stop=data["validated_stop_eur"],protection_sequence=data["protection_sequence"])
                elif phase=="PAPER_STAGE2":
                    cost_delta=data["position_cost_eur"]-state["cost"];fee=data["paper_stage2_fee_eur"]
                    state.update(qty=data["position_remaining_qty"],cost=data["position_cost_eur"],stage2=receipt)
                    stage_count+=1
                elif phase=="PAPER_PARTIAL_EXIT":
                    cost_delta=-data["position_released_cost_eur"];net=data["position_net_pnl_eur"];fee=data["paper_exit_fee_eur"]
                    state.update(qty=data["position_remaining_qty"],cost=data["position_remaining_cost_eur"],partial=receipt)
                    partial_count+=1
                elif phase=="PAPER_EXIT":
                    cost_delta=-state["cost"];net=data["position_net_pnl_eur"];fee=data["paper_exit_fee_eur"]
                    state.update(qty=0,cost=0)
                else:
                    return {"status":"UNKNOWN_REPLAY_TRANSITION"}
                realized+=net;fees+=fee
                if phase!="PAPER_STOP_UPDATE":
                    events.append({"at":effective_at.isoformat(),"type":phase,"cost_delta":cost_delta,"net":net,"fee":fee,
                        "sweep_key":trace.get("sweep_key",effective_at.isoformat()),
                        "stage2_score":evidence.get("combined_score",0.)})
                if phase=="PAPER_EXIT":
                    return {"status":"COMPLETE_TERMINAL","events":events,"net_eur":realized,"fees_eur":fees,
                        "capital_eur_minutes":capital,"stage2_count":stage_count,"partial_count":partial_count,
                        "decision":decision["decision"],"scope":strategy_model}
            marked=realized+state["qty"]*quote["bid"]*factor-state["cost"]
            if effective_at>=start+horizon:
                return {"status":"COMPLETE_HORIZON_MARK","events":events,"net_eur":marked,"fees_eur":fees,
                    "capital_eur_minutes":capital,"stage2_count":stage_count,"partial_count":partial_count,
                    "unrealized_net_eur":marked-realized,"decision":decision["decision"],"scope":strategy_model}
        return {"status":gap or "HORIZON_NOT_MATURE"}
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,ZeroDivisionError):
        return {"status":"ORIGINAL_INPUT_NOT_REPLAYABLE"}


def controlled_portfolio_schedule(paths,budget,*,no_stage2_paths=None):
    """Cash-constrained same-sweep schedule on the completed paired cohort.

    Decline an unfunded scout; if Stage2 cannot be funded, switch that case
    to its independently replayed NO_STAGE2 path. No same-sweep sale credit.
    If the alternative path lacks evidence, withhold portfolio economics.
    """
    no_stage2_paths=no_stage2_paths or {}
    selected=dict(paths)
    skipped=set();switched=set();issues=[]
    def group_clock(event):
        return datetime.fromisoformat(event.get("sweep_key",event["at"]).replace("Z","+00:00"))
    events=[(group_clock(e),cid,e) for cid,p in paths.items() for e in p["events"]]
    cost=realized=peak=drawdown=maximum=fees=0.
    key=lambda t:(t[0],t[2]["at"],t[1],t[2]["type"])
    events.sort(key=key)
    while events:
        at=events[0][0];j=0
        while j<len(events) and events[j][0]==at:j+=1
        batch,events=events[:j],events[j:]
        available=max(0.,budget+realized-cost)
        ordered=sorted(batch,key=lambda t:(0 if t[2]["type"]=="PAPER_STAGE2" else 1 if t[2]["type"]=="SCOUT" else 2,
            -t[2].get("stage2_score",0.),t[2]["at"],t[1]))
        for _,cid,e in ordered:
            if cid in skipped:continue
            add=max(0.,e["cost_delta"])
            if add>available+1e-8:
                if e["type"]=="SCOUT":
                    skipped.add(cid);selected.pop(cid,None)
                    events=[t for t in events if t[1]!=cid]
                    continue
                replacement=no_stage2_paths.get(cid)
                if (e["type"]!="PAPER_STAGE2" or cid in switched or not replacement
                        or replacement["status"] not in ("COMPLETE_TERMINAL","COMPLETE_HORIZON_MARK")):
                    issues.append({"candidate_id":cid,"at_utc":at.isoformat(),"status":"UNFUNDED_ALTERNATIVE_PATH_UNPROVEN"})
                    continue
                switched.add(cid);selected[cid]=replacement
                events=[t for t in events if t[1]!=cid]
                # Prior transitions were identical before the omitted Stage2.
                # Preserve realized cash already booked. Requeue only its
                # independently calculated later transitions.
                events.extend((group_clock(x),cid,x) for x in replacement["events"] if x["at"]>e["at"])
                events.sort(key=key)
                continue
            available-=add
            cost+=e["cost_delta"];realized+=e["net"];fees+=e["fee"]
            maximum=max(maximum,cost);peak=max(peak,realized);drawdown=max(drawdown,peak-realized)
    return {"scope":"MATCHED_OBSERVATION_COHORT_NOT_COMPLETE_MARKET_OPPORTUNITY_SET",
            "status":"CAPITAL_CONFLICT_NO_ECONOMIC_PORTFOLIO_CLAIM" if issues else "CAPITAL_SCHEDULE_FEASIBLE",
            "budget_eur":budget,"capital_conflicts":issues,"scouts_skipped_for_cash":len(skipped),
            "stage2_declined_for_cash":len(switched),"peak_committed_cost_eur":maximum if not issues else None,
            "realized_only_drawdown_eur":drawdown if not issues else None,"realized_net_eur":realized if not issues else None,
            "net_including_horizon_marks_eur":math.fsum(p["net_eur"] for p in selected.values()) if not issues else None,
            "fees_eur":fees if not issues else None,"remaining_cost_eur":cost if not issues else None}


def prospective_research_portfolios(grouped,acked,*,checkpoint=lambda:None):
    """Fixed small research scouts on the same mature no-buy cohort.

    Original quote/decision plus subsequent verified candles only; no fake
    journal fills, no capital credit before the shared scheduler permits it.
    Compare exit scenarios using identical cases and entry assumptions.
    Coverage and selection bias are explicit; results are not strategy P&L.
    """
    horizons={}
    for cid,records in grouped.items():
        checkpoint()
        p4=next((r for eid,r in records if eid in acked and r["phase"]=="P4_VALIDATION"),None)
        if p4 is None or p4["result"] not in ("REJECT","WAIT"):
            continue
        witness=p4["data"].get("market_phase_evidence",{}).get("comparison_input",{})
        try:
            budget=float(witness["economic_context"]["economic_history"]["budget_eur"])
            min_qty=float(witness["pair_metadata"]["ordermin"])
            min_cost=float(witness["pair_metadata"]["costmin"])
            if not all(math.isfinite(x) for x in (budget,min_qty,min_cost)) or budget<=0 or min_qty<=0 or min_cost<0:
                continue
        except (KeyError,ValueError,TypeError,OverflowError):
            continue
        for eid,row in records:
            if eid not in acked or row["phase"] not in ("FOLLOWUP_6H","FOLLOWUP_24H","FOLLOWUP_72H"):
                continue
            h=horizons.setdefault(row["phase"],{"eligible":0,"missing":0,"groups":{}})
            data=row.get("data",{});r=data.get("r7_research_replay",{})
            if (row["result"]!="MATURE_COMPLETE" or data.get("path_contiguous_1m_verified") is not True
                    or r.get("kind")!="R7_RESEARCH_REPLAY_V1" or r.get("simulated_only") is not True):
                h["missing"]+=1;continue
            try:
                entry=float(r["entry_ask_eur"]);stop=float(r["original_stop_eur"])
                scenario=float(r["scenario_gross_pct"])-float(r["all_in_cost_pct"])
                qty=math.floor(10./entry*1e10)/1e10
                if not 0<stop<entry or qty<min_qty or qty*entry<min_cost or scenario<=0:
                    h["missing"]+=1;continue
                group=h["groups"].setdefault(budget,{"STOP_FIRST":{},"TARGET_OR_STOP":{},"HIGHER_EDGE_TARGET_OR_STOP":{},"SIMPLE_TREND_STOP_FIRST":{}})
                results={}
                for arm,name in (("STOP_FIRST","stop_first"),("TARGET_OR_STOP","target_or_stop")):
                    path=r[name]
                    exit_bid=float(path["exit_bid_eur"])
                    if not math.isfinite(exit_bid) or exit_bid<=0 or path["exit_at_utc"]<=r["entry_at_utc"]:
                        raise ValueError("invalid research path")
                    actual_cost=qty*entry*1.006
                    net=qty*exit_bid*.994-actual_cost
                    results[arm]={"status":"COMPLETE_TERMINAL","net_eur":net,"events":[
                        {"type":"SCOUT","at":r["entry_at_utc"],"cost_delta":actual_cost,"net":0.,"fee":qty*entry*.006},
                        {"type":"PAPER_EXIT","at":path["exit_at_utc"],"cost_delta":-actual_cost,"net":net,"fee":qty*exit_bid*.006}]}
                for arm,value in results.items():group[arm][cid]=value
                if r.get("simple_trend_baseline_eligible") is True:
                    group["SIMPLE_TREND_STOP_FIRST"][cid]=results["STOP_FIRST"]
                downside=100*(1-stop/entry)+float(r["all_in_cost_pct"])
                if scenario>=1.5 and downside>0 and scenario/downside>=1.25:
                    group["HIGHER_EDGE_TARGET_OR_STOP"][cid]=results["TARGET_OR_STOP"]
                h["eligible"]+=1
            except (KeyError,ValueError,TypeError,OverflowError,ZeroDivisionError):
                h["missing"]+=1
    return {"scope":"SAMPLED_ACKED_NO_BUY_RESEARCH_ONLY_NOT_LIVE_PORTFOLIO",
            "scout_notional_eur":10.,"profitability_proven":False,
            "horizons":{name:{"eligible_matched_cases":h["eligible"],"incomplete_or_unusable":h["missing"],
                "budgets":[{"budget_eur":budget,"arms":{arm:{"candidate_count":len(paths),
                    **controlled_portfolio_schedule(paths,budget)} for arm,paths in group.items()}}
                    for budget,group in sorted(h["groups"].items())]} for name,h in horizons.items()}}


def controlled_lifecycle_comparison(native,baseline,api,plans,grouped,bars,tapes,conflicts,horizon,*,checkpoint=lambda:None):
    """Compare exact prior/current logic plus prespecified one-change arms.

    Each candidate is admitted to a paired economic cohort only when ALL
    variants have complete original observation paths (or terminal exits).
    WAIT paths are labeled immediate-scout comparisons, not full counterfactual
    WAIT descendant enrollment. Unobserved alternative candidates are censored.
    """
    labels=("PR921","ADAPTIVE","ADAPTIVE_RISK_2PCT","ADAPTIVE_RISK_4PCT","ADAPTIVE_NO_STAGE2","ADAPTIVE_NO_PARTIAL")
    counts=collections.Counter();cases=[];matched={key:{} for key in labels};no_stage={key:{} for key in labels};budgets=set()
    source_effects=collections.defaultdict(list)
    for cid,plan in plans.items():
        checkpoint()
        row=plan["record"]
        if not any(plan[a]["decision"]=="BUY_SCOUT" for a in ("PR921","ADAPTIVE")):
            counts["NO_IMMEDIATE_SCOUT_EITHER_ARM"]+=1;continue
        start=native.clock(row["known_at_utc"])
        actual_fills=[r for _,r in grouped[cid] if r["phase"]=="PAPER_FILL"]
        if len(actual_fills)==1: start=native.clock(actual_fills[0]["known_at_utc"])
        if any(start<=m<=start+horizon+MINUTE for m in conflicts.get(row["pair"],())):
            counts["CONFLICTING_ORIGINAL_CANDLES"]+=1;continue
        if plan["witness"]["candidate"].get("entry_origin")=="WAIT_RECHECK":
            parent=plans.get(plan["witness"]["candidate"].get("reentry_parent_candidate_id"))
            if not parent or not all(parent[a]["decision"]=="WAIT" for a in ("PR921","ADAPTIVE")) or parent["PR921"].get("watch_conditions")!=parent["ADAPTIVE"].get("watch_conditions"):
                counts["COUNTERFACTUAL_WAIT_LINEAGE_UNPROVEN"]+=1;continue
        budget=plan["witness"].get("economic_context",{}).get("economic_history",{}).get("budget_eur")
        if type(budget) not in (int,float) or not math.isfinite(budget) or budget<=0:
            counts["NO_VERIFIED_COMMON_BUDGET"]+=1;continue
        outcomes={}
        for name in labels:
            arm="PR921" if name=="PR921" else "ADAPTIVE"
            model=baseline if arm=="PR921" else native
            outcomes[name]=controlled_case_path(model,api,plan,cid,grouped[cid],bars.get(row["pair"],{}),
                tapes.get(cid,[]),horizon,arm=arm,
                risk_distance=.02 if name.endswith("2PCT") else .04 if name.endswith("4PCT") else None,
                allow_stage2=name!="ADAPTIVE_NO_STAGE2",allow_partial=name!="ADAPTIVE_NO_PARTIAL",checkpoint=checkpoint)
        case={"candidate_id":cid,"pair":row["pair"],"arms":outcomes}
        cases.append(case)
        if all(v["status"] in ("COMPLETE_TERMINAL","COMPLETE_HORIZON_MARK","NO_IMMEDIATE_SCOUT") for v in outcomes.values()):
            counts["COMPLETE_ALL_ARMS"]+=1;budgets.add(budget)
            for name in labels:
                matched[name][cid]=outcomes[name]
                if outcomes[name].get("stage2_count"):
                    if name=="ADAPTIVE":
                        no_stage[name][cid]=outcomes["ADAPTIVE_NO_STAGE2"]
                    else:
                        arm="PR921" if name=="PR921" else "ADAPTIVE"
                        no_stage[name][cid]=controlled_case_path(baseline if arm=="PR921" else native,api,plan,cid,
                            grouped[cid],bars.get(row["pair"],{}),tapes.get(cid,[]),horizon,arm=arm,
                            risk_distance=.02 if name.endswith("2PCT") else .04 if name.endswith("4PCT") else None,
                            allow_stage2=False,allow_partial=name!="ADAPTIVE_NO_PARTIAL",checkpoint=checkpoint)
            variants=dict(plan.get("source_variants",{}))
            for tick in tapes.get(cid,[]):
                ctx=tick.get("comparison_input",{}).get("economic_context",{})
                present=set(ctx)&{"global_market_crosscheck","economic_history"}
                present.update(ctx.get("research_context",{}).get("sources",{}))
                present.update(h.get("name") for h in ctx.get("source_assisted_entry",{}).get("hints",[]) if h.get("name"))
                for name in present:variants.setdefault(name,plan["ADAPTIVE"])
            for name,alternative in variants.items():
                ablated=controlled_case_path(native,api,{**plan,"ADAPTIVE":alternative},cid,
                    grouped[cid],bars.get(row["pair"],{}),tapes.get(cid,[]),horizon,arm="ADAPTIVE",
                    omit_source=name,checkpoint=checkpoint)
                if ablated["status"] in ("COMPLETE_TERMINAL","COMPLETE_HORIZON_MARK","NO_IMMEDIATE_SCOUT"):
                    source_effects[name].append(outcomes["ADAPTIVE"]["net_eur"]-ablated["net_eur"])
                else:
                    counts["SOURCE_"+name+":"+ablated["status"]]+=1
        else:
            for name,v in outcomes.items():
                if v["status"] not in ("COMPLETE_TERMINAL","COMPLETE_HORIZON_MARK","NO_IMMEDIATE_SCOUT"):
                    counts[name+":"+v["status"]]+=1
    result={"scope":"CONTROLLED_SAME_OBSERVATION_IMMEDIATE_SCOUT_AND_LIFECYCLE_RESEARCH",
        "horizon_minutes":horizon.total_seconds()/60,"counts":dict(counts),"cases":cases,
        "arms":{},"profitability_proven":False,"wait_scope":"NO_FABRICATED_COUNTERFACTUAL_WAIT_ENROLLMENT",
        "ack_scope":"OBSERVED_ORIGINAL_ACK_GATES_NO_SIMULATED_CLOUD_WRITES",
        "source_economic_effects":{name:{"matched_cases":len(values),"paired_net_delta_eur":math.fsum(values)}
                                   for name,values in source_effects.items()}}
    for name in labels:
        subset=matched[name]
        result["arms"][name]={"matched_candidates":len(subset),
            "net_eur":math.fsum(p["net_eur"] for p in subset.values()) if subset else None,
            "fees_eur":math.fsum(p["fees_eur"] for p in subset.values()) if subset else None,
            "capital_eur_minutes":math.fsum(p["capital_eur_minutes"] for p in subset.values()) if subset else None,
            "stage2_count":sum(p.get("stage2_count",0) for p in subset.values()),
            "partial_count":sum(p.get("partial_count",0) for p in subset.values()),
            "portfolio":controlled_portfolio_schedule(subset,next(iter(budgets)),no_stage2_paths=no_stage[name]) if subset and len(budgets)==1 else {"status":"NO_COMMON_COMPLETE_CAPITAL_COHORT"}}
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
    parser.add_argument("--baseline-entry-module",type=Path)
    parser.add_argument("--baseline-rule-module",type=Path)
    parser.add_argument("--controlled-all-horizons",action="store_true")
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
    result["historical_capital_sensitivity"]=historical_capital_sensitivity(native,grouped,acked,tapes)
    if bool(args.baseline_entry_module)!=bool(args.baseline_rule_module):
        parser.error("Both exact PR921 entry reference files are required")
    base_entry=load_pinned_entry_comparison(args.baseline_rule_module,args.baseline_entry_module) if args.baseline_entry_module else None
    result["controlled_entry_comparison"],plans=controlled_entry_comparison(native,grouped,acked,baseline=base_entry)
    if base_entry:
        if baseline is None:
            parser.error("Controlled full comparison also requires exact PR921 position reference")
        horizons=(30,60,120,360,1440,4320) if args.controlled_all_horizons else (args.horizon_minutes,)
        result["controlled_lifecycle_comparisons"]={str(h):controlled_lifecycle_comparison(
            native,baseline,api,plans,grouped,bars,tapes,conflicts,timedelta(minutes=h)) for h in horizons}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output or Path(os.environ["USERPROFILE"])/"Downloads"/f"R7-Wirtschaftsreplay-{stamp}.json"
    with output.open("x",encoding="utf-8") as handle:
        json.dump(result,handle,indent=2,allow_nan=False)
    print(output)


if __name__ == "__main__":
    main()
