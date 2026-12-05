#!/usr/bin/env python3
"""Read-only projection of the native R7 report into the existing watchdog.

No native module execution, journal fold, network, tasks, strategy or release
mutation. The existing watchdog's task/process/fence binding is a prerequisite,
not an independent release authorization. No stale timestamp is refreshed.
"""
from __future__ import annotations

import argparse
import ast
import base64
import binascii
import hashlib
import json
import math
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SERIES = re.compile(r"PAPER-V3-\d{8}T\d{6}Z")
SHA40 = re.compile(r"[0-9a-f]{40}")
SHA64 = re.compile(r"[0-9a-f]{64}")
PAIR = re.compile(r"[A-Z0-9]{1,20}/EUR")
REPORT_LIMIT = 2_000_000
MAX_AGE = 150
HEARTBEAT_RETRY_SECONDS = 30
REL = "paper_evaluator/v3_paper_position_protection_v1.py"


class AccountingRejected(ValueError):
    """Fixed internal diagnostic code; never carries original data."""


def require(ok, code="VALIDATION"):
    if not ok:
        raise AccountingRejected(code)


def clock(value):
    require(isinstance(value, str), "TIME_01")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(dt.tzinfo is not None, "TIME_02")
    return dt.astimezone(timezone.utc)


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def nonnegative(v):
    return number(v) and v >= 0


def same(x, y):
    return number(x) and number(y) and math.isclose(x, y, rel_tol=1e-8, abs_tol=1e-9)


def safe_bytes(path, limit):
    require(path.is_file() and all(not p.is_symlink() and not getattr(p, "is_junction", lambda: False)() for p in (path, *path.parents)), "FILE_01")
    before = path.stat()
    require(0 < before.st_size <= limit, "FILE_02")
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    after = path.stat()
    require(len(raw) == before.st_size and (before.st_size, before.st_mtime_ns, before.st_ino) == (after.st_size, after.st_mtime_ns, after.st_ino), "FILE_03")
    return raw


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "JSON_01")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError("nonfinite JSON")


def parse_json(raw):
    v = json.loads(raw, object_pairs_hook=unique, parse_constant=reject_constant)
    require(isinstance(v, dict), "JSON_01")
    return v


def read_json(path, limit):
    return parse_json(safe_bytes(path, limit))


def captured_report(stream):
    limit = ((REPORT_LIMIT + 2) // 3) * 4 + 2
    encoded = stream.read(limit + 1)
    require(0 < len(encoded) <= limit, "CAPTURE_01")
    raw = base64.b64decode(encoded.rstrip(b"\r\n"), validate=True)
    require(0 < len(raw) <= REPORT_LIMIT, "CAPTURE_02")
    return parse_json(raw)


def verified_costs(root, repo_sha):
    """Read literals from the bound immutable native module; never import it."""
    try:
        stage = root / "Staging" / ("V3Paper-INACTIVE-" + repo_sha[:12])
        manifest = read_json(stage / "v3-paper-inactive-source-manifest.json", 131072)
        require(manifest.get("source_git_sha") == repo_sha)
        rows = manifest.get("source_manifest")
        require(isinstance(rows, list) and 20 <= len(rows) <= 350)
        pins = [r for r in rows if isinstance(r, dict) and r.get("relative_path") == REL]
        raw = safe_bytes(stage / REL, 524288)
        require(len(pins) == 1 and pins[0].get("sha256") == hashlib.sha256(raw).hexdigest())
        tree = ast.parse(raw)
        formula = ast.dump(ast.parse('p["qty"]*q["bid"]*(1-SLIPPAGE)*(1-FEE)', mode="eval").body, include_attributes=False)
        require(any(ast.dump(n, include_attributes=False) == formula for n in ast.walk(tree) if isinstance(n, ast.BinOp)))
        rates = {}
        for name in ("FEE", "SLIPPAGE"):
            assignments = [n for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and n.targets[0].id == name]
            stores = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id == name]
            require(len(assignments) == len(stores) == 1 and isinstance(assignments[0].value, ast.Constant))
            value = assignments[0].value.value
            require(nonnegative(value) and value < 1)
            rates[name] = value
        return {"verified": True, "fee_rate": rates["FEE"], "slippage_rate": rates["SLIPPAGE"]}
    except (OSError, ValueError, TypeError, KeyError, SyntaxError, OverflowError, RecursionError):
        return None


def project(report, heartbeat, *, series, repo_sha, bundle_sha, strategy_sha, pid, writer_started, watchdog_heartbeat, cutoff, now):
    require(SERIES.fullmatch(series) and SHA40.fullmatch(repo_sha) and SHA64.fullmatch(bundle_sha) and SHA64.fullmatch(strategy_sha), "IDENTITY_PINS")
    require(type(pid) is int and pid > 0, "WRITER_PID")
    started, bound_stamp, host_cutoff = map(clock, (writer_started, watchdog_heartbeat, cutoff))
    require(started <= bound_stamp <= now, "WATCHDOG_HEARTBEAT_TIME")
    require(started <= host_cutoff <= now, "CUTOFF_TIME")
    require((now-host_cutoff).total_seconds() <= MAX_AGE, "CUTOFF_AGE")
    require(heartbeat.get("kind") == "V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1" and heartbeat.get("pid") == pid and heartbeat.get("series_id") == series, "HEARTBEAT_IDENTITY")
    for k, expected in (("release_repo_sha", repo_sha), ("runtime_bundle_sha256", bundle_sha), ("strategy_sha256", strategy_sha)):
        require(heartbeat.get(k) == expected, "HEARTBEAT_PINS")
    require(SHA64.fullmatch(str(heartbeat.get("runtime_approval_sha256", ""))), "APPROVAL_HASH")
    require(heartbeat.get("paper_only") is True and heartbeat.get("orders") is False and heartbeat.get("real_money_actions") is False, "HEARTBEAT_PAPER_FLAGS")
    require(heartbeat.get("runtime_scope") == "V3_PAPER_RUNTIME_UNTIL_REVOKED" and "expires_at_utc" in heartbeat and heartbeat["expires_at_utc"] is None, "HEARTBEAT_SCOPE")
    hb = clock(heartbeat.get("checked_at_utc"))
    require(bound_stamp <= hb <= now, "HEARTBEAT_TIME")
    require((now-hb).total_seconds() <= 180, "HEARTBEAT_AGE")
    require(report.get("kind") == "V3_NATIVE_POSITION_PROTECTION_CANDIDATE_V1" and report.get("series_id") == series, "REPORT_IDENTITY")
    require(report.get("paper_only") is True and report.get("orders") is False and report.get("real_money_actions") is False, "REPORT_PAPER_FLAGS")
    observed = clock(report.get("checked_at_utc"))
    require(started <= observed, "REPORT_BEFORE_WRITER")
    require(observed <= host_cutoff, "REPORT_AFTER_CUTOFF")
    require((now-observed).total_seconds() <= MAX_AGE, "REPORT_AGE")
    require(report.get("conflicts") == {}, "REPORT_CONFLICTS")
    require(type(report.get("pending_trade_acks")) is int and report["pending_trade_acks"] == 0, "PENDING_ACK")
    a = report.get("accounting")
    require(isinstance(a, dict) and a.get("kind") == "V3_PAPER_POSITION_ACCOUNTING_V1" and a.get("complete") is True and a.get("paper_only") is True and a.get("real_money_actions") is False, "ACCOUNTING_COMPLETE")
    require(a.get("ledger_scope") == "LOCAL_ORIGINAL_JOURNAL" and a.get("cloud_inventory_verified") is False and a.get("cloud_trade_ack_complete") is True, "ACCOUNTING_ACK_SCOPE")
    fields = ("total_buy_cost_eur", "open_cost_eur", "cash_released_eur", "realized_net_pnl_eur")
    require(all(nonnegative(a.get(k)) for k in fields[:3]) and number(a.get(fields[3])), "ACCOUNTING_TOTAL_TYPES")
    items = a.get("positions")
    require(isinstance(items, dict) and len(items) <= 5000, "POSITION_MAP")
    positions = {}
    open_count = 0
    for cid, p in items.items():
        require(isinstance(cid, str) and 0 < len(cid) <= 160 and cid not in ("__proto__", "constructor", "prototype") and isinstance(p, dict), "POSITION_ID")
        require(isinstance(p.get("pair"), str) and PAIR.fullmatch(p["pair"]) and p.get("trade_cloud_acked") is True, "POSITION_PAIR_ACK")
        require(number(p.get("buy_cost_eur")) and p["buy_cost_eur"] > 0 and all(nonnegative(p.get(k)) for k in ("remaining_cost_eur", "remaining_qty", "cash_released_eur")) and number(p.get("realized_net_pnl_eur")), "POSITION_AMOUNTS")
        require(p["remaining_cost_eur"] <= p["buy_cost_eur"] and same(p["buy_cost_eur"], p["remaining_cost_eur"] + p["cash_released_eur"] - p["realized_net_pnl_eur"]), "POSITION_CONSERVATION")
        if p.get("position_status") == "OPEN":
            require(p["remaining_qty"] > 0 and p["remaining_cost_eur"] > 0, "OPEN_POSITION_AMOUNTS")
            open_count += 1
        else:
            require(p.get("position_status") == "CLOSED" and p["remaining_qty"] == p["remaining_cost_eur"] == 0, "CLOSED_POSITION_AMOUNTS")
        row = {k:p[k] for k in ("pair", "buy_cost_eur", "remaining_cost_eur", "remaining_qty", "realized_net_pnl_eur", "cash_released_eur", "trade_cloud_acked", "position_status")}
        row.update({k:p[k] for k in ("partial_filled", "stage2_filled") if type(p.get(k)) is bool})
        positions[cid] = row
    require(type(report.get("open_positions_after")) is int and report["open_positions_after"] == open_count, "OPEN_COUNT")
    for total, field in zip(fields, ("buy_cost_eur", "remaining_cost_eur", "cash_released_eur", "realized_net_pnl_eur")):
        require(same(a[total], math.fsum(p[field] for p in positions.values())), "TOTALS_SUM")
    require(same(a[fields[0]], a[fields[1]] + a[fields[2]] - a[fields[3]]), "TOTAL_CONSERVATION")
    require(all(k in a for k in ("initial_budget_eur", "available_cash_eur", "spendable_cash_eur")), "BUDGET_FIELDS")
    budget = a["initial_budget_eur"]
    shared = "paper_budget" in a or "configured_paper_budget_eur" in a
    if shared:
        require(budget is None and all(k in a for k in ("paper_budget", "configured_paper_budget_eur")), "SHARED_BUDGET_FIELDS")
        b = a["paper_budget"]
        budget = a["configured_paper_budget_eur"]
        if b is None:
            require(budget is None, "SHARED_BUDGET_MISSING")
        else:
            require(isinstance(b, dict) and set(b) == {"kind", "series_id", "read_at", "currency", "amount_eur", "source", "real_money"}, "BUDGET_ENVELOPE")
            require(b["kind"] == "PAPER_APP_BUDGET_V1" and b["series_id"] == series and b["currency"] == "EUR" and b["source"] == "OWNER_CONFIGURED_PAPER" and b["real_money"] is False, "BUDGET_IDENTITY")
            require(0 <= (observed - clock(b["read_at"])).total_seconds() <= 90, "BUDGET_TIME")
            require(number(budget) and 0 < budget <= 1_000_000_000 and abs(budget*100-round(budget*100)) <= 0.00001 and number(b["amount_eur"]) and b["amount_eur"] == budget, "BUDGET_AMOUNT")
    if budget is None:
        require(a["available_cash_eur"] is None and a["spendable_cash_eur"] is None, "NO_BUDGET_CASH")
    else:
        require(nonnegative(budget) and same(a["available_cash_eur"], budget - a[fields[0]] + a[fields[2]]) and nonnegative(a["spendable_cash_eur"]) and same(a["spendable_cash_eur"], max(0, a["available_cash_eur"])), "BUDGET_CASH_CONSERVATION")
    projected = {k:a[k] for k in ("kind", "complete", "paper_only", "real_money_actions", "ledger_scope", "cloud_inventory_verified", "cloud_trade_ack_complete", "initial_budget_eur", "available_cash_eur", "spendable_cash_eur", *fields)}
    if shared:
        projected.update(paper_budget=a["paper_budget"], configured_paper_budget_eur=a["configured_paper_budget_eur"])
    projected["positions"] = positions
    require(observed <= hb, "REPORT_AFTER_HEARTBEAT")
    return {"verified":True, "source":"LOCAL_ORIGINAL_JOURNAL", "series_id":series, "observed_at":report["checked_at_utc"], "accounting":projected, "execution_costs":None, "history":None}


def project_with_heartbeat_retry(report, heartbeat, args, read_heartbeat):
    """Wait only for the real heartbeat to catch up with the captured report."""
    deadline = time.monotonic() + HEARTBEAT_RETRY_SECONDS
    while True:
        try:
            return project(report, heartbeat, **args, now=datetime.now(timezone.utc))
        except AccountingRejected as exc:
            remaining = deadline - time.monotonic()
            if str(exc) != "REPORT_AFTER_HEARTBEAT" or remaining <= 0:
                raise
            time.sleep(min(1, remaining))
            heartbeat = read_heartbeat()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("trading-root", "series", "repo-sha", "bundle-sha", "strategy-sha", "writer-started", "watchdog-heartbeat", "cutoff"):
        p.add_argument("--"+name, required=True)
    p.add_argument("--pid", required=True, type=int)
    p.add_argument("--captured-report-stdin", action="store_true")
    args = vars(p.parse_args())
    root = Path(args.pop("trading_root"))
    use_capture = args.pop("captured_report_stdin")
    state = root / "State"
    stage = "ARGUMENT"
    try:
        require(root.is_absolute(), "ARGUMENT_01")
        stage = "REPORT_READ"
        report = captured_report(sys.stdin.buffer) if use_capture else read_json(state / "v3-paper-position-protection.json", REPORT_LIMIT)
        stage = "HEARTBEAT_READ"
        def read_heartbeat():
            return read_json(state / "v3-paper-single-writer-heartbeat.json", 65536)
        heartbeat = read_heartbeat()
        stage = "PROJECT"
        result = project_with_heartbeat_retry(report, heartbeat, args, read_heartbeat)
        result["execution_costs"] = verified_costs(root, args["repo_sha"])
        print(json.dumps(result, ensure_ascii=True, separators=(",", ":"), allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError, binascii.Error) as exc:
        # The code is generated solely by the fixed checks above; no original data.
        code = str(exc) if type(exc) is AccountingRejected else "READ_OR_FORMAT_ERROR"
        print("ACCOUNTING_" + stage + "_" + code, file=sys.stderr)
        print("null")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
