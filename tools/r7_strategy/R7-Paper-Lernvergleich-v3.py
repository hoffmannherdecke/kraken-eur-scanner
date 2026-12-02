"""Reevaluate complete matched offline Paper observations without changing the runtime.

Input is JSON with kind R7_MATCHED_PAPER_OBSERVATIONS_V1, trial_sha256, and
cases. Each case declares case_id, pair, fill_at_utc, regime, quote_path_sha256,
complete, and arms A/P1/P2. Each arm carries quote_path_sha256, net_eur,
peak_net_eur, minimum_net_eur, fees_eur, capital_eur_minutes, and exit_reason.
Numbers are outputs of the upstream replay on the same initial fill, cost
model, quote path and maturity horizon. This tool scores those outputs;
it does not infer a quote tape from a journal or manufacture executions.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
import statistics
from datetime import datetime, timezone
from pathlib import Path

ARMS = ("A", "P1", "P2")
METRICS = ("net_eur", "peak_net_eur", "minimum_net_eur", "fees_eur", "capital_eur_minutes")


def sha256(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def summary(values):
    values = sorted(values)
    count = len(values)
    if not count:
        return None
    return {"count": count, "mean": statistics.fmean(values), "median": statistics.median(values),
            "p10_nearest_rank": values[math.ceil(0.1 * count) - 1],
            "worst": values[0], "total": math.fsum(values)}


def paired(cases, candidate, baseline):
    parts = [(row["arms"][candidate], row["arms"][baseline]) for row in cases]
    deltas = [a["net_eur"] - b["net_eur"] for a, b in parts]
    return {
        "paired_cases": len(parts), "net_delta_eur": summary(deltas),
        "better": sum(x > 1e-9 for x in deltas), "worse": sum(x < -1e-9 for x in deltas),
        "equal": sum(abs(x) <= 1e-9 for x in deltas),
        "net_eur": summary(a["net_eur"] for a, _ in parts),
        "minimum_path_net_eur": summary(a["minimum_net_eur"] for a, _ in parts),
        "fees_delta_eur": summary(a["fees_eur"]-b["fees_eur"] for a, b in parts),
        "capital_binding_delta_eur_minutes": summary(a["capital_eur_minutes"]-b["capital_eur_minutes"] for a, b in parts),
        "gain_giveback_eur": summary(max(0, a["peak_net_eur"]-a["net_eur"]) for a, _ in parts),
    }


def evaluate(document):
    if document["kind"] != "R7_MATCHED_PAPER_OBSERVATIONS_V1" or not sha256(document["trial_sha256"]):
        raise ValueError("Versioned Paper observations required")
    complete, excluded, seen = [], [], set()
    for row in document["cases"]:
        key = row["case_id"]
        if key in seen:
            raise ValueError("Duplicate observation")
        seen.add(key)
        if row["complete"] is not True:
            excluded.append(key)
            continue
        if set(row["arms"]) != set(ARMS) or not sha256(row["quote_path_sha256"]):
            raise ValueError("Matched path and all arms required for complete observations")
        dt = datetime.fromisoformat(row["fill_at_utc"].replace("Z","+00:00"))
        if dt.utcoffset() is None or row["regime"] not in ("RISING", "RANGE", "FALLING", "UNOBSERVED"):
            raise ValueError("Valid timestamp and regime required")
        for arm in row["arms"].values():
            if not isinstance(arm["exit_reason"], str) or not arm["exit_reason"]:
                raise ValueError("Each arm must declare an exit or horizon-mark reason")
            if arm["quote_path_sha256"] != row["quote_path_sha256"]:
                raise ValueError("Arms did not use the same path")
            if any(type(arm[key]) not in (int,float) or not math.isfinite(arm[key]) for key in METRICS):
                raise ValueError("Missing or nonfinite economic inputs")
            if not arm["minimum_net_eur"] <= arm["net_eur"] <= arm["peak_net_eur"] or (
                    arm["fees_eur"] < 0 or arm["capital_eur_minutes"] < 0):
                raise ValueError("Inconsistent lifecycle economics")
        complete.append({**row,"utc_month":dt.astimezone(timezone.utc).strftime("%Y-%m")})

    def comparisons(cases):
        return {f"{arm}_versus_{base}":paired(cases,arm,base) for arm,base in
                (("P1","A"),("P2","A"),("P2","P1"))}

    arm_results = {}
    for name in ARMS:
        positions = [case["arms"][name] for case in complete]
        arm_results[name] = {key:summary(row[key] for row in positions) for key in METRICS}
        arm_results[name]["exit_reasons"] = dict(Counter(row["exit_reason"] for row in positions))
        arm_results[name]["gain_giveback_eur"] = summary(
            max(0,row["peak_net_eur"]-row["net_eur"]) for row in positions)
    groups = {field:{v:comparisons([r for r in complete if r[field] == v])
                     for v in sorted({r[field] for r in complete})}
              for field in ("pair","utc_month","regime")}
    return {"kind":"R7_PAPER_PAIRED_ECONOMIC_REPORT_V2","trial_sha256":document["trial_sha256"],
            "complete_cases":len(complete),"incomplete_cases":excluded,
            "arm_results":arm_results,"comparisons":comparisons(complete),"stratified":groups,
            "decision":"OWNER_REVIEW_REQUIRED" if complete else "INSUFFICIENT_COMPLETE_OBSERVATIONS"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    raw = args.observations.read_bytes()
    report = evaluate(json.loads(raw))
    report["input_sha256"] = hashlib.sha256(raw).hexdigest()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output or Path(os.environ["USERPROFILE"])/"Downloads"/f"R7-Paper-Lernvergleich-{stamp}.json"
    with output.open("x", encoding="utf-8") as handle:
        json.dump(report,handle,indent=2,allow_nan=False)
    print(output)


if __name__ == "__main__":
    main()
