"""Offline regression for the 02 December expired scanner original HOLD.

The exact production branch is executed without a native Task, network or
release authority. The expiry receipt comes from the actual existing worker.
"""
import ast
import hashlib
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from tests.test_v3_owner_read_resilience_v1 import LAUNCHER, load
from tests.test_v3_paper_minipc_one_candidate_v1 import (
    SID, fixture, stage_scanner_original, one_candidate, dt,
)


class R7ScannerExpiryContinuity(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = Path(self.temp.name) / "journal"
        self.budgets = Path(self.temp.name) / "budgets"
        self.journal.mkdir()
        self.budgets.mkdir()
        self.candidate = dict(fixture()[0], entry_origin="SCANNER")
        stage_scanner_original(self.journal, self.candidate)
        result = one_candidate(
            candidate=self.candidate, series_id=SID,
            local_receipts=self.journal, model_reservations=self.budgets,
            admit_staged_scanner_no_model=True,
            acquire=lambda *_: self.fail("expired original must not acquire"),
            clock=lambda: dt(800))
        self.scan = dict(
            status="FIRST_SCANNER_RULE_OR_SOURCE_INCOMPLETE_HOLD",
            series_id=SID, candidate_id=self.candidate["candidate_id"],
            rule_result=result, paper_entry_receipt_verified_local=False,
            paper_entry_receipt_sha256=None, independent_cloud_paper_fill_ack=False,
            model_http_calls=0, model_http_attempts_reserved=0,
            orders=False, real_money_actions=False)
        self.env = load(
            LAUNCHER, ["_scanner_expiry_is_durable"],
            _bounded_release_json=lambda p: json.loads(p.read_bytes()),
            _originalhost_wall_clock_utc=lambda: datetime.fromisoformat(dt(801).replace("Z","+00:00")))
        self.check = self.env["_scanner_expiry_is_durable"]
        key = "|".join((SID, self.candidate["candidate_id"], "SOURCE_INPUT", "FRESHRECHECK"))
        self.receipt = self.journal / (hashlib.sha256(key.encode()).hexdigest() + ".json")
        self.original = self.receipt.read_bytes()

    def accepted(self, scan=None, candidate=None):
        return self.check(self.scan if scan is None else scan,
                          self.candidate if candidate is None else candidate,
                          SID, self.journal)

    def test_exact_native_expiry_remains_unknown_and_does_not_stop_writer(self):
        self.assertTrue(self.accepted())
        tree = ast.parse(LAUNCHER.read_bytes())
        fn = next(n for n in tree.body if getattr(n, "name", "") == "_run_repeated_paper")
        branch = next(
            n for n in ast.walk(fn) if isinstance(n, ast.If)
            and isinstance(n.test, ast.Compare)
            and isinstance(n.test.comparators[0], ast.Constant)
            and n.test.comparators[0].value == "FIRST_SCANNER_POSITION_BUDGET_HOLD"
            and ast.unparse(n.test.left) == "scan.get('status')")
        code = compile(ast.Module(body=[branch], type_ignores=[]), "actual scanner branch", "exec")
        pending = {"existing"}
        env = dict(self.env, scan=self.scan, candidate=self.candidate, series_id=SID,
                   params={"journal": self.journal}, scanner_ready=True, pending=pending)
        exec(code, env)
        self.assertTrue(env["scanner_ready"])
        self.assertEqual(env["cycle_status"], "SCANNER_ORIGINAL_EXPIRED_NO_REPLAY")
        self.assertEqual(pending, {"existing"})
        self.assertEqual(self.receipt.read_bytes(), self.original)
        self.assertEqual(len(list(self.journal.glob("*.json"))), 3)
        self.assertFalse(list(self.budgets.glob("*.json")))

    def test_other_return_statuses_remain_unaccepted(self):
        for status in ("FIRST_SCANNER_ALREADY_JOURNALED_NO_RULE_REPLAY",
                       "FIRST_SCANNER_RULE_OR_LEDGER_INCOMPLETE_HOLD",
                       "FIRST_SCANNER_POSITION_BUDGET_HOLD", "UNKNOWN"):
            with self.subTest(status=status):
                self.assertFalse(self.accepted(dict(self.scan, status=status)))
        for flag, value in (("paper_entry_receipt_verified_local", True),
                            ("paper_entry_receipt_sha256", "a"*64),
                            ("independent_cloud_paper_fill_ack", True),
                            ("model_http_calls", 1), ("model_http_attempts_reserved", 1),
                            ("orders", True), ("real_money_actions", True),
                            ("candidate_id", "foreign"), ("series_id", "foreign")):
            with self.subTest(flag=flag):
                self.assertFalse(self.accepted(dict(self.scan, **{flag: value})))
        self.assertFalse(self.accepted(dict(self.scan, rule_result={"status": "UNKNOWN_SOURCE_INPUT_FAILED"})))

    def test_missing_corrupt_foreign_or_non_expired_receipt_does_not_pass(self):
        self.receipt.unlink()
        self.assertFalse(self.accepted())
        self.receipt.write_text("invalid json")
        self.assertFalse(self.accepted())
        original = json.loads(self.original)
        for key, value in (("pair", "OTHER/EUR"), ("candidate_id", "foreign"),
                           ("series_id", "foreign"), ("result", "PASS"),
                           ("event_key", "FIRST"), ("orders", True),
                           ("real_money_actions", True), ("data", {}),
                           ("known_at_utc", dt(1)), ("known_at_utc", dt(8000))):
            with self.subTest(key=key):
                row = dict(original, **{key: value})
                self.receipt.write_text(json.dumps(row))
                self.assertFalse(self.accepted())
        self.receipt.write_bytes(self.original)
        self.assertTrue(self.accepted())
