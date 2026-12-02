"""Offline R7 multi-position sweep, receipt/ACK restart, and residual accounting tests."""
import argparse
import hashlib
import importlib
import json
import math
import os
import runpy
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

START = datetime(2026, 12, 1, tzinfo=timezone.utc)
MINUTE = timedelta(minutes=1)
SERIES = "PAPER-V3-20261201T000000Z"


def require(condition, label):
    if not condition:
        raise AssertionError(label)


class Scenario:
    def __init__(self, path, native, capture):
        self.native = native
        self.capture = capture
        self.journal = path / "journal"
        self.snapshots = path / "capture"
        self.ack = path / "ack.json"
        self.journal.mkdir(parents=True)
        self.snapshots.mkdir()
        self.now = START
        self.quotes = {}

    def add_fill(self, cid, symbol):
        native = self.native
        pair = symbol + "/EUR"
        stamp = START.isoformat()
        receipt = native.make_receipt(
            series_id=SERIES, revision=native.REVISION, candidate_id=cid,
            pair=pair, event_time_utc=stamp, known_at_utc=stamp,
            phase="PAPER_FILL", result="PAPER_FILLED",
            data={"paper_entry_ask_eur":100.0,"paper_entry_qty":0.5,"paper_entry_fee_eur":0.30,
                  "validated_stop_eur":95.0,"validated_stage2_eur":102.0,"stage2_ttl_minutes":60,
                  "total_cost_pct":2.0,"source_status":"ASSUMED_VIRTUAL_PAPER_ASK_NOT_REAL_EXCHANGE_FILL"},
        )
        native.store_receipt_explicitly(self.journal,receipt)
        native.preserve_candidate_capture(self.snapshots,SERIES,
            {"candidate_id":cid,"pair":pair,"event_time_utc":stamp,"altname":symbol+"EUR"})

    def add_path(self, symbol):
        for end in (15, 30, 45, 59):
            observed = START + end * MINUTE
            rows = [[int((START+i*MINUTE).timestamp()),100,100.5,99.5,100,100,1]
                    for i in range(max(0,end-15),end)]
            self.capture.capture_public_1m(pair=symbol+"/EUR",altname=symbol+"EUR",
                outdir=self.snapshots,loader=lambda _:{"error":[],"result":{symbol+"EUR":rows}},
                clock=lambda:observed)

    def ack_all(self, extra=()):
        ids = sorted([p.stem for p in self.journal.glob("*.json")] + list(extra))
        self.ack.write_text(json.dumps({"series_id":SERIES,"revision":self.native.REVISION,"acked":ids}))

    def inventory(self):
        return self.native.position_inventory(self.journal,SERIES,self.ack)

    def sweep(self, contract=None, monotonic=None):
        def ticker(alt):
            bid, age = self.quotes[alt]
            return {"bid":bid,"ask":bid+0.2,"observed_at_utc":(self.now-timedelta(seconds=age)).isoformat()}

        def no_capture(**_):
            raise AssertionError("Unexpected capture request")

        return self.native.run_position_sweep(
            series_id=SERIES,journal=self.journal,capture_dir=self.snapshots,ack_file=self.ack,
            clock_now=lambda:self.now.isoformat(),ticker=ticker,capture=no_capture,
            authorize_candidate=lambda _ : {"can_tick":True},capture_budget_seconds=0,
            initial_budget_eur=500 if contract is None else None,execution_contract=contract,
            monotonic=monotonic or (lambda:0),_capability=self.native._LOCKED_SWEEP_CAPABILITY,
        )


def exercise(root,native,capture,trial):
    first = Scenario(root/"multiple",native,capture)
    first.add_fill("a","AAA")
    first.add_fill("b","BBB")
    first.ack_all()
    first.now = START+5*MINUTE
    first.quotes = {"AAAEUR":(105,61),"BBBEUR":(90,0)}
    sweep = first.sweep()
    result = {r["candidate_id"]:r["status"] for r in sweep["positions"]}
    require(result == {"a":"POSITION_CHECK_UNKNOWN","b":"CLOSED_LOCAL_ACK_PENDING"}, "An unknown quote must not suppress the other hard stop")
    require(not sweep["new_intake_allowed_before_recheck"] and sweep["new_receipts"] == 1, "Unknown protection blocks intake")
    require(first.sweep()["new_receipts"] == 0, "Restart after terminal local write must not duplicate exit")
    first.ack_all(extra=("f"*64,))
    conflict = first.sweep()
    require(conflict["conflicts"]["journal"] == "ACK_WITHOUT_LOCAL_RECEIPT" and conflict["new_receipts"] == 0,
            "Orphan ACK fails closed")
    profiles = {}
    for name, profile in trial["exit_policies"].items():
        case = Scenario(root/name,native,capture)
        case.add_fill("position","CCC")
        case.add_path("CCC")
        case.ack_all()
        case.now = START+59*MINUTE
        case.quotes = {"CCCEUR":(110,0)}
        contract = dict(kind="V3_POSITION_EXECUTION_CONTRACT_V1",series_id=SERIES,
            strategy_fingerprint_sha256="a"*64,owner_strategy_decision_sha256="b"*64,
            economic_evidence_sha256="c"*64,budget_source_sha256="d"*64,
            explicit_owner_strategy_decision="APPROVED_PAPER_EXIT_PARAMETERS_AND_BUDGET",
            initial_budget_eur=500,effective_from_utc=(START+MINUTE).isoformat(),
            existing_positions_policy="APPROVED_EXIT_RULES_FROM_CUTOVER",exit_policy=profile,stage2_policy=None)
        budget = iter([0,10])
        deferred = case.sweep(contract,monotonic=lambda:next(budget))
        require(not deferred["strategy_checks_complete"] and not deferred["new_intake_allowed_before_recheck"]
                and deferred["new_receipts"] == 0,"Analysis budget fail closed")
        stop = case.sweep(contract)
        require(stop["positions"][0]["status"] == "PROTECTION_LOCAL_ACK_PENDING" and stop["new_receipts"] == 1,
                "Stop raise precedes eligible partial")
        case.now += timedelta(seconds=1)
        require(case.sweep(contract)["new_receipts"] == 0,"Pending stop ACK blocks partial")
        case.ack_all()
        case.now += timedelta(seconds=1)
        partial = case.sweep(contract)
        require(partial["positions"][0]["status"] == "PARTIAL_LOCAL_ACK_PENDING","Native partial after ACK")
        inv = case.inventory()
        rem = inv["positions"]["position"]
        require(math.isclose(rem["qty"],0.35) and math.isclose(rem["cost"],35.21),"Remaining size/cost reconstruct from journal")
        require(partial["accounting"]["spendable_cash_eur"] is None,"Unacknowledged proceeds not spendable")
        case.now += timedelta(seconds=1)
        resumed = case.sweep(contract)
        restored = case.inventory()
        require(sum(row["phase"] == "PAPER_PARTIAL_EXIT" for row in restored["by"]["position"]) == 1,
                "Restart cannot repeat partial")
        stop_delta = restored["positions"]["position"]["stop"] - rem["stop"]
        require(stop_delta >= 0 and not resumed["new_intake_allowed_before_recheck"],
                "Restart keeps protection monotone and intake blocked until ACK")
        case.ack_all()
        case.now += timedelta(seconds=1)
        require(case.sweep(contract)["new_receipts"] == 0,"ACK cannot rearm partial")
        case.quotes = {"CCCEUR":(99,0)}
        case.now += timedelta(seconds=1)
        terminal = case.sweep(contract)
        require(terminal["open_positions_after"] == 0 and terminal["new_receipts"] == 1,
                "Persisted raised stop protects remainder while bid is above original stop")
        expected = (0.15*110+0.35*99)*(1-native.FEE)*(1-native.SLIPPAGE)-50.3
        require(math.isclose(terminal["accounting"]["realized_net_pnl_eur"],expected,abs_tol=1e-10),
                "Partial and terminal P&L counted exactly once")
        require(case.sweep(contract)["new_receipts"] == 0,"Restart cannot repeat residual exit")
        case.ack_all()
        finished = case.sweep(contract)
        require(finished["pending_trade_acks"] == 0 and math.isclose(
            finished["accounting"]["spendable_cash_eur"],500+expected,abs_tol=1e-10),
            "ACK settles exactly the documented proceeds")
        profiles[name] = {"budget_hold":"PASS","stop_partial_priority":"PASS","ack_restart":"PASS",
                          "remaining_stop_and_cash_conservation":"PASS",
                          "stop_delta_after_partial_eur":stop_delta,
                          "net_eur_of_synthetic_lifecycle":expected}
    return {"mixed_quote_sweep":"PASS","orphan_ack_hold":"PASS","profiles":profiles}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_root",type=Path)
    parser.add_argument("--trial",type=Path,required=True)
    parser.add_argument("--output",type=Path)
    args = parser.parse_args()
    root = args.source_root.resolve()
    target = root/"paper_evaluator"/"v3_paper_position_protection_v1.py"
    api = runpy.run_path(str(Path(__file__).with_name("R7-Originaldaten-Vergleich-v2.py")))
    trial = api["read_trial"](args.trial)
    raw = target.read_bytes().replace(b"\r\n",b"\n")
    blob = hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
    require(blob == trial["native_position_module_git_blob"],"Native source hash mismatch")
    sys.dont_write_bytecode = True
    sys.path.insert(0,str(root))
    native = importlib.import_module("paper_evaluator.v3_paper_position_protection_v1")
    capture = importlib.import_module("paper_evaluator.v3_paper_minipc_closed_1m_capture_v1")
    require(Path(native.__file__).resolve() == target,"Unexpected native source location")
    with tempfile.TemporaryDirectory(prefix="r7-offline-sweep-") as directory:
        checks = exercise(Path(directory),native,capture,trial)
    report = {"scope":"synthetic_native_sweep_and_on_disk_restart","source_blob":blob,
              "trial_sha256":api["fingerprint"](trial),"checks":checks}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output or Path(os.environ["USERPROFILE"])/"Downloads"/f"R7-Paper-Sweep-{stamp}.json"
    with output.open("x",encoding="utf-8") as handle:
        json.dump(report,handle,indent=2,allow_nan=False)
    print(output)


if __name__ == "__main__":
    main()
