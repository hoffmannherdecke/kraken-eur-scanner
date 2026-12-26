"""Read-only, offline analysis of an R7 export. Requires the matching R7 source.

Usage: python -B R7-Originaldaten-Vergleich.py EXPORT.zip R7_SOURCE_ROOT
On Windows the report is saved to Downloads. --output can override the path.
"""
import argparse
import collections
import hashlib
import importlib
import itertools
import json
import inspect
import textwrap
import math
import os
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

MINUTE = timedelta(minutes=1)
POLICY_FIELDS = {
    "break_even_r", "atr_period", "momentum_period", "momentum_band_atr",
    "atr_multiples", "time_review_minutes", "partial_r", "partial_fraction", "min_partial_eur",
}
WINDOW_FIELDS = {"atr_period", "momentum_period", "time_review_minutes"}
REGIMES = {"RISING", "RANGE", "FALLING"}


def fingerprint(document):
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def read_trial(path):
    trial = json.loads(path.read_bytes())
    if trial["kind"] != "R7_OFFLINE_PARAMETER_COMPARISON_V1":
        raise ValueError("Unexpected trial format")
    profiles = trial["exit_policies"]
    if set(profiles) != {"P1", "P2"} or type(trial["version"]) is not int or trial["version"] < 1:
        raise ValueError("Versioned paired P1 and P2 policies required")
    for profile in profiles.values():
        if set(profile) != POLICY_FIELDS or set(profile["atr_multiples"]) != REGIMES:
            raise ValueError("Incomplete R7 exit_policy")
        if any(type(profile[key]) is not int or not 1 <= profile[key] <= 4320 for key in WINDOW_FIELDS):
            raise ValueError("Invalid native policy window")
        values = [profile[key] for key in POLICY_FIELDS - WINDOW_FIELDS - {"atr_multiples"}]
        values.extend(profile["atr_multiples"].values())
        if any(type(value) not in (int, float) or not math.isfinite(value) or value <= 0 for value in values):
            raise ValueError("Positive finite policy values required")
        if profile["partial_fraction"] >= 1:
            raise ValueError("Invalid partial sale fraction")
    return trial


def read_evidence(path, trial, *, isolate_candle_conflicts=False, checkpoint=lambda: None):
    rows = collections.defaultdict(list)
    bars = collections.defaultdict(dict)
    conflicts = collections.defaultdict(set)
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if manifest["runtime"]["repo_sha"] != trial["source_commit"]:
            raise ValueError("This trial is bound to the exported source commit")
        contract_count = manifest["packet_position_execution_contract_count"]
        contracts = (json.loads(archive.read("packet-position-contracts.json"))
                     if contract_count else [])
        if len(contracts) != contract_count:
            raise ValueError("Packet contract count mismatch")
        raw_ack = archive.read("ack.json")
        if hashlib.sha256(raw_ack).hexdigest() != manifest["original_sha256"]["ack"]:
            raise ValueError("ACK digest mismatch")
        ack = json.loads(raw_ack)
        if ack["series_id"] != manifest["runtime"]["series_id"]:
            raise ValueError("ACK series mismatch")
        count = collections.Counter()
        for n, member in enumerate(archive.infolist()):
            parts = member.filename.replace(chr(92), "/").split("/")
            if len(parts) != 2 or not parts[1].endswith(".json"):
                # Quotes are verified in the dedicated quote reader. This
                # metadata-only skip must not trigger per-quote I/O pacing.
                if n % 128 == 0:
                    checkpoint()
                continue
            checkpoint()
            group, name = parts
            raw = archive.read(member)
            row = json.loads(raw)
            count[group] += 1
            if row["orders"] is not False or row["real_money_actions"] is not False:
                raise ValueError("Paper-only evidence required")
            if group == "journal":
                event = "|".join(row[key] for key in ("series_id", "candidate_id", "phase", "event_key"))
                if hashlib.sha256(event.encode()).hexdigest() + ".json" != name:
                    raise ValueError("Journal identity mismatch")
                if row["series_id"] != ack["series_id"]:
                    raise ValueError("Exported journal series mismatch")
                rows[row["candidate_id"]].append((name[:-5], row))
            elif group == "capture_dir":
                if hashlib.sha256(raw).hexdigest() + ".json" != name:
                    raise ValueError("Snapshot hash mismatch")
                if row["kind"] != "KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1" or row["source"] != "KRAKEN_SPOT_EUR_PUBLIC":
                    raise ValueError("Unexpected snapshot provenance")
                observed = datetime.fromisoformat(row["observed_at_utc"])
                captured = datetime.fromisoformat(row["captured_at_utc"])
                if observed > captured:
                    raise ValueError("Snapshot timestamp conflict")
                index = bars[row["pair"]]
                for bar in row["closed_bars"]:
                    start = datetime.fromisoformat(bar["start_at_utc"])
                    if start + MINUTE > observed:
                        raise ValueError("Unclosed candle in snapshot")
                    if observed - (start + MINUTE) > 15 * MINUTE:
                        continue
                    if start in conflicts[row["pair"]]:
                        continue
                    old = index.get(start)
                    if old is not None and old[1] != bar:
                        if not isolate_candle_conflicts:
                            raise ValueError("Conflicting original candles")
                        # Two individually verified originals disagree. Neither
                        # is authoritative for research; never re-admit this
                        # minute even when a third snapshot agrees with one.
                        del index[start]
                        conflicts[row["pair"]].add(start)
                        continue
                    if old is None or captured < old[0]:
                        index[start] = (captured, bar)
        if count["journal"] != manifest["journal_count"] or count["capture_dir"] != manifest["capture_count"]:
            raise ValueError("Archive inventory mismatch")
    if isolate_candle_conflicts:
        manifest["conflicting_original_candles"] = {
            pair: [at.isoformat() for at in sorted(minutes)]
            for pair, minutes in sorted(conflicts.items()) if minutes}
    return manifest, rows, bars, set(ack["acked"]), contracts


def position(fill, native):
    data = fill["data"]
    start = native.clock(fill["known_at_utc"])
    qty = data["paper_entry_qty"]
    stop = data["validated_stop_eur"]
    return {
        "fill": fill, "stop": stop, "initial_stop": stop, "qty": qty,
        "cost": qty * data["paper_entry_ask_eur"] + data["paper_entry_fee_eur"],
        "stage2": None, "pending_trade_ack": [], "last_transition_at": start,
        "expires_at": start + MINUTE * data["stage2_ttl_minutes"],
        "basis_id": hashlib.sha256("|".join(fill[k] for k in ("series_id", "candidate_id", "phase", "event_key")).encode()).hexdigest(),
    }


def coverage(index, at, width):
    start = at.replace(second=0, microsecond=0)
    if start < at:
        start += MINUTE
    return sum(start + offset * MINUTE in index for offset in range(width))


def original_exit(native, fill, exit_row, index):
    state = position(fill, native)
    data = exit_row["data"]
    at = native.clock(exit_row["known_at_utc"])
    received = native.clock(data["input_known_at_utc"])
    quote = {"bid": data["bid_eur"], "ask": data["ask_eur"],
             "observed_at": received, "received_at": received, "spread_pct": data["spread_pct"]}
    policy_receipts = {}
    for arm in ("A", "P1", "P2"):
        # The baseline hard stop precedes all optional strategy decisions.
        # This test replays this single witnessed quote, not the preceding path.
        receipt = native._trade_receipt(state, quote, at.isoformat())
        if receipt is None:
            raise AssertionError("Original stop failed to reproduce")
        reproduced = receipt["data"]
        for key in ("paper_exit_bid_eur", "paper_exit_fee_eur", "position_cost_eur", "position_net_pnl_eur"):
            if not math.isclose(reproduced[key], data[key], rel_tol=1e-10, abs_tol=1e-10):
                raise AssertionError(f"Native stop arithmetic differs: {key}")
        policy_receipts[arm] = reproduced["position_net_pnl_eur"]
    known = sum(start >= native.clock(fill["known_at_utc"]) and witnessed <= at
                and start + MINUTE <= at for start, (witnessed, _) in index.items())
    return {"actual_exit_utc": exit_row["known_at_utc"], "net_eur": data["position_net_pnl_eur"],
            "single_observed_stop_quote_net_eur": policy_receipts, "bars_known_by_exit": known}


# Exact historical and current optional-exit predicates. Reuse the native
# policy arithmetic, changing only this condition for observational trials.
_TIMED_BID = 'age>=tr and regime=="FALLING" and q["bid"]<min(v[2] for v in vals[-mp:])'
_TIMED_MID = 'age>=tr and regime=="FALLING" and (q["bid"]+q["ask"])/2<min(v[2] for v in vals[-mp:])'
_DYNAMIC = 'regime=="FALLING" and vals[-1][3]<prior_support and (q["bid"]+q["ask"])/2<prior_support'


def isolated_time_variant(native, predicate):
    source = textwrap.dedent(inspect.getsource(native.strategic_protection))
    adaptive = _DYNAMIC + " and not broader_intact"
    matches = [base for base in (_TIMED_BID, _TIMED_MID, _DYNAMIC, adaptive)
               if source.count("if " + base + ":") == 1]
    if len(matches) != 1:
        raise ValueError("Pinned native structure-exit condition is missing or ambiguous")
    if predicate in (_TIMED_BID, _TIMED_MID):
        predicate = predicate.replace("age>=tr", '(t-clock(f["known_at_utc"])).total_seconds()/60>=tr')
    elif predicate == _DYNAMIC:
        predicate = predicate.replace("prior_support", "min(v[2] for v in vals[-mp-1:-1])")
    namespace = vars(native).copy()
    exec(compile(source.replace("if " + matches[0] + ":", "if " + predicate + ":"),
                 "<isolated structure-exit trial>", "exec"), namespace)
    variant = namespace["strategic_protection"]
    if matches[0] == adaptive:
        return lambda *args,**kwargs: variant(*args,**kwargs,_historical_921_control=True)
    return variant


def conditional_windows(native, fill, index, stop_at, spread_pct, time_variants, profiles):
    """Snapshot-time single decisions from initial state, without inferred fills."""
    state = position(fill, native)
    first = state["last_transition_at"]
    known = sorted((witness, start, bar) for start, (witness, bar) in index.items()
                   if first <= start and witness <= stop_at)
    history_length = 1 + max(p[k] for p in profiles.values() for k in ("atr_period", "momentum_period"))
    witnessed = {}
    decisions = collections.Counter()
    by_arm = {arm: collections.Counter() for arm in ("A", "P1", "P2", "P2_mid", "P2_bid", "P2_dynamic", "P2_no_time", "P2_no_partial")}
    for at, group in itertools.groupby(known, key=lambda row: row[0]):
        for _, minute, bar in group:
            witnessed[minute] = bar
        end = max(witnessed)
        segment = [end - offset * MINUTE for offset in reversed(range(history_length))]
        if end + 8 * MINUTE < at or any(t not in witnessed for t in segment):
            continue
        candles = [witnessed[t] for t in segment]
        assembled = {
            "kind": "KRAKEN_CLOSED_1M_PATH_CAPTURE_V1", "source": "KRAKEN_SPOT_EUR_PUBLIC",
            "pair": fill["pair"], "no_future_backfill": True,
            "historical_late_backfill_excluded": True, "source_snapshots_with_conflicts": False,
            "max_original_snapshot_lag_minutes": 15, "closed_bars": candles,
            "captured_at_utc": at.isoformat(),
        }
        close = candles[-1]["close"]
        half = spread_pct / 200
        quote = {"bid": close * (1-half), "ask": close * (1+half), "spread_pct": spread_pct,
                 "received_at": at, "observed_at": at}
        hard = native._trade_receipt(state, quote, at.isoformat())
        decisions["eligible"] += 1
        by_arm["A"]["HARD_STOP" if hard is not None else "HOLD"] += 1
        for arm in ("P1", "P2", "P2_mid", "P2_bid", "P2_dynamic", "P2_no_time", "P2_no_partial"):
            config = {"candidate_id": fill["candidate_id"], **profiles[arm[:2]]}
            if arm == "P2_no_partial":
                config["min_partial_eur"] = 1e100
            rule = time_variants.get(arm, native.strategic_protection)
            result = ({"status": "HARD_STOP"} if hard is not None else
                      rule(state, quote, at.isoformat(), config, assembled))
            by_arm[arm][result["status"]] += 1
    return {"eligible": decisions["eligible"], "arms": by_arm}


def analyze(native, export, trial):
    manifest, grouped, all_bars, acked, contracts = read_evidence(export, trial)
    profiles = trial["exit_policies"]
    if contracts:
        contracts = [
            native.validate_position_execution_contract(contract, manifest["runtime"]["series_id"],
                                                        manifest["runtime"]["strategy_sha256"])
            for contract in contracts
        ]
    policy_receipts = collections.Counter()
    known_policies = collections.Counter()
    for records in grouped.values():
        for _, row in records:
            phase = row["phase"]
            data = row["data"]
            if phase in ("PAPER_STOP_UPDATE", "PAPER_PARTIAL_EXIT") or (
                phase == "PAPER_EXIT" and data.get("paper_exit_reason") == "MOMENTUM_STRUCTURE_TIME_EXIT"
            ):
                policy_receipts[phase] += 1
                if data.get("exit_policy_sha256"):
                    known_policies[data["exit_policy_sha256"]] += 1
    cases = []
    end = native.clock(manifest["captured_at_utc"])
    time_variants = {
        "P2_mid": isolated_time_variant(native, _TIMED_MID),
        "P2_bid": isolated_time_variant(native, _TIMED_BID),
        "P2_dynamic": isolated_time_variant(native, _DYNAMIC),
        "P2_no_time": isolated_time_variant(native, "False"),
    }
    for records in grouped.values():
        filled = [row for _, row in records if row["phase"] == "PAPER_FILL" and row["result"] == "PAPER_FILLED"]
        if not filled:
            continue
        if len(filled) != 1:
            raise ValueError("Ambiguous fill")
        fill = filled[0]
        at = native.clock(fill["known_at_utc"])
        index = all_bars[fill["pair"]]
        transitions = [(eid, row) for eid, row in records if row["phase"] in
                       ("PAPER_EXIT", "PAPER_STAGE2", "PAPER_PARTIAL_EXIT", "PAPER_STOP_UPDATE")]
        transitions.sort(key=lambda item: native.clock(item[1]["known_at_utc"]))
        terminals = [(eid, row) for eid, row in transitions if row["phase"] == "PAPER_EXIT"]
        if len(terminals) > 1:
            raise ValueError("Ambiguous terminal exit")
        terminal_id, terminal = terminals[0] if terminals else (None, None)
        direct_stop = terminal is not None and len(transitions) == 1 and terminal["data"]["paper_exit_reason"] == "STOP"
        before_entry = [row for _, row in records if row["phase"] == "SOURCE_INPUT"
                        and native.clock(row["known_at_utc"]) <= at and "spread_pct" in row["data"]]
        spread = max(before_entry, key=lambda row: native.clock(row["known_at_utc"]))["data"]["spread_pct"] if before_entry else None
        before = native.clock(transitions[0][1]["known_at_utc"]) if transitions else end
        checks = (conditional_windows(native, fill, index, before, spread, time_variants, profiles)
                  if spread is not None else None)
        end_result = (original_exit(native, fill, terminal, index) if direct_stop else None)
        cases.append({
            "candidate_id": fill["candidate_id"], "pair": fill["pair"], "fill_at_utc": at.isoformat(),
            "observed_minutes": {i: coverage(index, at, i) for i in (30, 60, 120, 360)},
            "entry_spread_pct_for_proxy": spread,
            "acknowledged_exit": terminal_id is not None and terminal_id in acked,
            "observed_terminal_net_eur": terminal["data"]["position_net_pnl_eur"] if terminal else None,
            "observed_transition_phases": [row["phase"] for _, row in transitions],
            "exit": end_result,
            "conditional_snapshot_diagnostics": checks,
        })
    cases.sort(key=lambda case: case["fill_at_utc"])
    exits = [case["exit"]["net_eur"] for case in cases if case["exit"] is not None]
    summary = collections.defaultdict(collections.Counter)
    for case in cases:
        for arm, counts in (case["conditional_snapshot_diagnostics"] or {}).get("arms", {}).items():
            summary[arm].update(counts)
    observed_sales = [(eid, row) for records in grouped.values() for eid, row in records
                      if row["phase"] in ("PAPER_EXIT", "PAPER_PARTIAL_EXIT")]
    return {
        "trial": trial,
        "trial_sha256": fingerprint(trial),
        "source_commit": trial["source_commit"],
        "native_position_module_git_blob": trial["native_position_module_git_blob"],
        "exit_policy_sha256": {name: fingerprint(profile) for name, profile in profiles.items()},
        "decision": "INSUFFICIENT_ECONOMIC_EVIDENCE_FOR_ACTIVATION",
        "economic_full_replay_performed": False,
        "export_sha256": hashlib.sha256(export.read_bytes()).hexdigest(),
        "binding_evidence": manifest["binding_evidence"],
        "packet_contract_count": manifest["packet_position_execution_contract_count"],
        "packet_exit_policies": [contract["exit_policy"] for contract in contracts],
        "observed_optional_exit_actions": dict(policy_receipts),
        "observed_candidate_bound_policy_sha256": dict(known_policies),
        "optional_execution_evidence": ("OPTIONAL_ACTION_OBSERVED" if policy_receipts else
                                         "NO_OPTIONAL_ACTION_OBSERVED"),
        "parameter_change_route": {"pull_request": 817, "requires_personal_owner_decision": True,
                                   "existing_positions_migration": "EXISTING_SIGNED_ROUTE"},
        "mature_followup_count": sum(row["result"] == "MATURE_COMPLETE" and row["phase"].startswith("FOLLOWUP_")
                                     for records in grouped.values() for _, row in records),
        "fills": len(cases), "exit_replays": len(exits),
        "realized_net_local_eur": math.fsum(row["data"]["position_net_pnl_eur"] for _, row in observed_sales),
        "realized_net_acked_eur": math.fsum(row["data"]["position_net_pnl_eur"] for eid, row in observed_sales if eid in acked),
        "full_initial_windows": {i: sum(case["observed_minutes"][i] == i for case in cases) for i in (30, 60, 120, 360)},
        "conditional_snapshot_summary": dict(summary),
        "limitations": ["Original exit quotes only establish the terminal hard-stop check.",
                        "Conditional diagnostics reset to the original state at every snapshot. Bid and ask are proxies based on trade close and pre-entry spread, never simulated fills or P&L.",
                        "Proxy mid equals the last candle close, so historical timed-mid exits below the same candle low are structurally impossible. Dynamic prior-support diagnostics can differ, but remain proxy decisions, not executable trades or P&L.",
                        "No authorization, capital recycling, Stage2 execution or account changes."],
        "cases": cases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("source_root", type=Path)
    parser.add_argument("--trial", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    trial = read_trial(args.trial)
    source = args.source_root.resolve() / "paper_evaluator/v3_paper_position_protection_v1.py"
    raw = source.read_bytes().replace(b"\r\n", b"\n")
    blob = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
    if blob != trial["native_position_module_git_blob"]:
        raise ValueError("The supplied R7 position module must match the pinned Git blob")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.source_root.resolve()))
    native = importlib.import_module("paper_evaluator.v3_paper_position_protection_v1")
    if Path(native.__file__).resolve() != source:
        raise ValueError("Native module imported from another source root")
    report = analyze(native, args.archive, trial)
    report["execution_mode"] = "pinned_native_module"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output or Path(os.environ["USERPROFILE"]) / "Downloads" / f"R7-Originaldaten-Vergleich-{stamp}.json"
    with output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, allow_nan=False)
    print(output)


if __name__ == "__main__":
    main()
