"""Synthetic read-only status projection tests; never production inputs."""
import base64
import io
import hashlib
import json
import tempfile
import unittest
from unittest.mock import Mock, patch
from datetime import datetime, timezone
from pathlib import Path

from minipc_native_accounting_status import project, verified_costs, read_json, captured_report, project_with_heartbeat_retry, AccountingRejected

SID = "PAPER-V3-20000101T000000Z"
REPO, BUNDLE, STRATEGY = "a"*40, "b"*64, "c"*64
OBS = "2000-01-01T00:01:00Z"
NOW = datetime(2000,1,1,0,1,30,tzinfo=timezone.utc)


def fixture():
    p = dict(pair="TEST/EUR", buy_cost_eur=100.6, remaining_cost_eur=50.3,
             remaining_qty=25, realized_net_pnl_eur=-.6, cash_released_eur=49.7,
             trade_cloud_acked=True, position_status="OPEN", partial_filled=True,
             private_unneeded="do not export")
    a = dict(kind="V3_PAPER_POSITION_ACCOUNTING_V1", complete=True, paper_only=True,
             real_money_actions=False, ledger_scope="LOCAL_ORIGINAL_JOURNAL",
             cloud_inventory_verified=False, cloud_trade_ack_complete=True,
             initial_budget_eur=800, available_cash_eur=749.1, spendable_cash_eur=749.1,
             open_cost_eur=50.3, realized_net_pnl_eur=-.6, cash_released_eur=49.7,
             total_buy_cost_eur=100.6, positions={"p":p})
    report = dict(kind="V3_NATIVE_POSITION_PROTECTION_CANDIDATE_V1", series_id=SID,
                  checked_at_utc=OBS, paper_only=True, orders=False, real_money_actions=False,
                  conflicts={}, pending_trade_acks=0, open_positions_after=1, accounting=a)
    heartbeat = dict(kind="V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1", series_id=SID,
                     release_repo_sha=REPO, runtime_bundle_sha256=BUNDLE, strategy_sha256=STRATEGY,
                     runtime_approval_sha256="d"*64, pid=123, paper_only=True, orders=False,
                     real_money_actions=False, runtime_scope="V3_PAPER_RUNTIME_UNTIL_REVOKED",
                     expires_at_utc=None, checked_at_utc="2000-01-01T00:01:20Z")
    kwargs = dict(series=SID, repo_sha=REPO, bundle_sha=BUNDLE, strategy_sha=STRATEGY, pid=123,
                  writer_started="2000-01-01T00:00:00Z", watchdog_heartbeat=heartbeat["checked_at_utc"],
                  cutoff="2000-01-01T00:01:25Z", now=NOW)
    return report, heartbeat, kwargs


class ProjectionTests(unittest.TestCase):
    def test_exact_native_values_and_whitelist(self):
        r,h,k=fixture();v=project(r,h,**k)
        self.assertEqual(v["observed_at"],OBS)
        self.assertEqual(v["accounting"]["positions"]["p"]["remaining_qty"],25)
        self.assertNotIn("private_unneeded",v["accounting"]["positions"]["p"])
        self.assertEqual(v["accounting"]["realized_net_pnl_eur"],-.6)
        self.assertIsNone(v["history"])

    def test_report_and_heartbeat_identity_mismatch(self):
        for field,value in [("pid",124),("series_id","OTHER"),("release_repo_sha","e"*40),("runtime_bundle_sha256","e"*64),("strategy_sha256","e"*64),("expires_at_utc",OBS),("orders",True),("real_money_actions",True)]:
            with self.subTest(field=field):
                r,h,k=fixture();h[field]=value
                with self.assertRaises(ValueError):project(r,h,**k)
        r,h,k=fixture();r["series_id"]="OTHER"
        with self.assertRaises(ValueError):project(r,h,**k)

    def test_report_is_not_retimed_or_taken_before_current_process(self):
        for value in ["1999-12-31T23:59:00Z","2000-01-01T00:01:26Z","2000-01-01T00:01:21Z"]:
            r,h,k=fixture();r["checked_at_utc"]=value
            with self.assertRaises(ValueError):project(r,h,**k)
        r,h,k=fixture();k["writer_started"]="2000-01-01T00:01:10Z"
        with self.assertRaises(ValueError):project(r,h,**k)

    def test_distinct_time_and_ack_rejection_codes(self):
        from minipc_native_accounting_status import AccountingRejected
        cases = [
            ("REPORT_AFTER_CUTOFF", {"checked_at_utc": "2000-01-01T00:01:26Z"}, {}),
            ("REPORT_AFTER_HEARTBEAT", {"checked_at_utc": "2000-01-01T00:01:21Z"}, {}),
            ("PENDING_ACK", {"pending_trade_acks": 1}, {}),
            ("REPORT_CONFLICTS", {"conflicts": {"private": "never export"}}, {}),
            ("REPORT_BEFORE_WRITER", {}, {"writer_started": "2000-01-01T00:01:10Z"}),
        ]
        for code, report_changes, arg_changes in cases:
            r,h,k=fixture();r.update(report_changes);k.update(arg_changes)
            with self.subTest(code=code), self.assertRaisesRegex(AccountingRejected, "^"+code+"$"):
                project(r,h,**k)

    def test_retry_only_real_heartbeat_catches_up_to_unchanged_report(self):
        r,h,k=fixture()
        r["checked_at_utc"]="2000-01-01T00:01:21Z"
        k.pop("now")
        newer=dict(h, checked_at_utc="2000-01-01T00:01:23Z")
        read=Mock(side_effect=[h,newer])
        with patch("minipc_native_accounting_status.datetime") as dt, patch("minipc_native_accounting_status.time.sleep"), patch("minipc_native_accounting_status.time.monotonic", side_effect=[0,1,2]):
            dt.now.return_value=NOW
            dt.fromisoformat.side_effect=datetime.fromisoformat
            result=project_with_heartbeat_retry(r,h,k,read)
        self.assertEqual(result["observed_at"],r["checked_at_utc"])
        self.assertEqual(read.call_count,2)

    def test_retry_revalidates_identity_and_does_not_retry_other_errors(self):
        r,h,k=fixture()
        r["checked_at_utc"]="2000-01-01T00:01:21Z"
        k.pop("now")
        read=Mock(return_value=dict(h, pid=124, checked_at_utc="2000-01-01T00:01:23Z"))
        with patch("minipc_native_accounting_status.datetime") as dt, patch("minipc_native_accounting_status.time.sleep"):
            dt.now.return_value=NOW
            dt.fromisoformat.side_effect=datetime.fromisoformat
            with self.assertRaisesRegex(AccountingRejected,"^HEARTBEAT_IDENTITY$"):
                project_with_heartbeat_retry(r,h,k,read)
            self.assertEqual(read.call_count,1)
            read.reset_mock()
            r["pending_trade_acks"]=1
            with self.assertRaisesRegex(AccountingRejected,"^PENDING_ACK$"):
                project_with_heartbeat_retry(r,h,k,read)
            read.assert_not_called()

    def test_retry_is_bounded_and_original_cutoff_never_extended(self):
        r,h,k=fixture()
        r["checked_at_utc"]="2000-01-01T00:01:21Z"
        k.pop("now")
        read=Mock(return_value=h)
        with patch("minipc_native_accounting_status.datetime") as dt, patch("minipc_native_accounting_status.time.sleep"), patch("minipc_native_accounting_status.time.monotonic", side_effect=[0,1,30]):
            dt.now.return_value=NOW
            dt.fromisoformat.side_effect=datetime.fromisoformat
            with self.assertRaisesRegex(AccountingRejected,"^REPORT_AFTER_HEARTBEAT$"):
                project_with_heartbeat_retry(r,h,k,read)
            self.assertEqual(read.call_count,1)
        with patch("minipc_native_accounting_status.datetime") as dt, patch("minipc_native_accounting_status.time.sleep"):
            dt.now.side_effect=[NOW,datetime(2000,1,1,0,4,0,tzinfo=timezone.utc)]
            dt.fromisoformat.side_effect=datetime.fromisoformat
            with self.assertRaisesRegex(AccountingRejected,"^CUTOFF_AGE$"):
                project_with_heartbeat_retry(r,h,k,read)

    def test_conflicts_pending_ack_and_wrong_count_fail_closed(self):
        for field,value in [("pending_trade_acks",1),("pending_trade_acks",False),("conflicts",{"x":"ValueError"}),("open_positions_after",0)]:
            r,h,k=fixture();r[field]=value
            with self.assertRaises(ValueError):project(r,h,**k)

    def test_accounting_completeness_and_conservation(self):
        for field,value in [("complete",False),("cloud_trade_ack_complete",False),("cloud_inventory_verified",True),("open_cost_eur",50),("available_cash_eur",800),("positions",{})]:
            r,h,k=fixture();r["accounting"][field]=value
            with self.assertRaises(ValueError):project(r,h,**k)
        r,h,k=fixture();r["accounting"]["positions"]["p"]["trade_cloud_acked"]=False
        with self.assertRaises(ValueError):project(r,h,**k)

    def test_missing_budget_stays_missing(self):
        r,h,k=fixture();r["accounting"].update(initial_budget_eur=None,available_cash_eur=None,spendable_cash_eur=None)
        self.assertIsNone(project(r,h,**k)["accounting"]["initial_budget_eur"])

    def test_shared_budget_is_not_historical_opening_capital(self):
        r,h,k=fixture();a=r["accounting"]
        a.update(initial_budget_eur=None, configured_paper_budget_eur=800,
                 paper_budget=dict(kind="PAPER_APP_BUDGET_V1", series_id=SID, read_at=OBS,
                                   currency="EUR", amount_eur=800, source="OWNER_CONFIGURED_PAPER", real_money=False))
        v=project(r,h,**k)["accounting"]
        self.assertIsNone(v["initial_budget_eur"])
        self.assertEqual(v["configured_paper_budget_eur"],800)
        self.assertEqual(v["available_cash_eur"],749.1)
        self.assertEqual(v["paper_budget"],a["paper_budget"])
        for field,value in [("series_id","OTHER"),("read_at","2000-01-01T00:01:01Z"),("read_at","1999-12-31T23:59:29Z"),("amount_eur",801),("real_money",True)]:
            with self.subTest(field=field,value=value):
                original=a["paper_budget"].copy();a["paper_budget"][field]=value
                with self.assertRaises(ValueError):project(r,h,**k)
                a["paper_budget"]=original
        a["available_cash_eur"]=750
        with self.assertRaises(ValueError):project(r,h,**k)
        a.update(available_cash_eur=749.1,initial_budget_eur=800)
        with self.assertRaises(ValueError):project(r,h,**k)
        a.update(initial_budget_eur=None,configured_paper_budget_eur=None,paper_budget=None,available_cash_eur=None,spendable_cash_eur=None)
        self.assertIsNone(project(r,h,**k)["accounting"]["configured_paper_budget_eur"])
        a["available_cash_eur"]=1
        with self.assertRaises(ValueError):project(r,h,**k)

    def test_native_empty_positions_only_when_original_totals_reconcile(self):
        r,h,k=fixture();r["open_positions_after"]=0;r["accounting"].update(positions={},total_buy_cost_eur=0,open_cost_eur=0,cash_released_eur=0,realized_net_pnl_eur=0,available_cash_eur=800,spendable_cash_eur=800)
        self.assertEqual(project(r,h,**k)["accounting"]["positions"],{})

    def test_bounded_file_parser_rejects_duplicate_and_nonfinite(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"a.json"
            for raw in ['{"x":1,"x":2}','{"x":NaN}']:
                p.write_text(raw,encoding="utf-8")
                with self.assertRaises(ValueError):read_json(p,1000)
            p.write_text('{"x":1}',encoding="utf-8")
            with self.assertRaises(ValueError):read_json(p,2)

    def test_capture_is_exact_original_json_not_a_new_timestamp(self):
        r,h,k=fixture()
        raw=base64.b64encode(json.dumps(r).encode())+b"\n"
        self.assertEqual(project(captured_report(io.BytesIO(raw)),h,**k)["observed_at"],OBS)
        for bad in (b"not base64",base64.b64encode(b'{"x":1,"x":2}'),base64.b64encode(b"null")):
            with self.assertRaises(ValueError):captured_report(io.BytesIO(bad))

    def test_rates_from_pinned_source_only_and_no_module_execution(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);stage=root/"Staging"/("V3Paper-INACTIVE-"+REPO[:12]);src=stage/"paper_evaluator/v3_paper_position_protection_v1.py";src.parent.mkdir(parents=True)
            original=b'FEE = 0.012\nSLIPPAGE = 0.003\nraise RuntimeError("never execute")\ndef f(p,q): return p["qty"]*q["bid"]*(1-SLIPPAGE)*(1-FEE)\n'
            manifest=stage/"v3-paper-inactive-source-manifest.json"
            def write(raw,sha=REPO):
                src.write_bytes(raw);manifest.write_text(json.dumps({"source_git_sha":sha,"source_manifest":[{"relative_path":str(src.relative_to(stage)).replace("\\","/"),"sha256":hashlib.sha256(raw).hexdigest()}]+[{"relative_path":str(i)} for i in range(19)]}),encoding="utf-8")
            write(original)
            self.assertEqual(verified_costs(root,REPO),{"verified":True,"fee_rate":.012,"slippage_rate":.003})
            src.write_bytes(original+b'\n# drift\n');self.assertIsNone(verified_costs(root,REPO))
            write(original+b'\nFEE = 0.02\n');self.assertIsNone(verified_costs(root,REPO))
            write(original.replace(b'*(1-SLIPPAGE)',b''));self.assertIsNone(verified_costs(root,REPO))
            write(original,"e"*40);self.assertIsNone(verified_costs(root,REPO))


if __name__ == "__main__":unittest.main()
