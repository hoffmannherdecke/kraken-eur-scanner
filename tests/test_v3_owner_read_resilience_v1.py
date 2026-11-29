"""Offline regression for the existing V3 authority recovery and local alert route.

AST extraction avoids importing or invoking the originalhost entry point.
All transport, dispatch, clocks, journal inventory and local writes are simulated.
"""
import ast
import contextlib
import hashlib
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "paper_evaluator/v3_paper_minipc_native_launcher_v1.py"
ROUTER = ROOT / "tools/process-health-alert-router.py"
NOW = datetime(2026, 11, 28, 14, 24, 32, tzinfo=timezone.utc)
CODE = "LOCAL_V3_WRITER_AUTHORITY_OR_UNAVAILABLE"


def load(path, names, **extra):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    nodes = [n for n in tree.body if getattr(n, "name", None) in names]
    if {n.name for n in nodes} != set(names):
        raise AssertionError("source function missing")
    env = dict(globals(), **extra)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), env)
    return env


class ReadbackHold(ValueError):
    def __init__(self, category="POWERSHELL_UNCLASSIFIED_ERROR", code=1):
        self.detail = {"category": category, "returncode": code}
        super().__init__(category)


def failure(status=None, web="ProtocolError", remaining=4890, reset=None,
            retry=None, category="POWERSHELL_UNCLASSIFIED_ERROR", code=1):
    exc = ReadbackHold(category, code)
    exc.native_diagnostics = {"owner_http_failure": dict(
        status=status, web_status=web, remaining=remaining,
        reset_epoch=reset, retry_after_sec=retry)}
    return exc


class RetryPolicy(unittest.TestCase):
    def setUp(self):
        self.retry = load(LAUNCHER, ["_owner_http_retry_at"],
                          _OriginalhostReadbackHold=ReadbackHold)["_owner_http_retry_at"]

    def test_server_and_network(self):
        for status in (500, 502, 503, 504):
            self.assertEqual(self.retry(failure(status), NOW), NOW + timedelta(seconds=30))
        for web in ("NameResolutionFailure", "ConnectFailure", "ReceiveFailure",
                    "SendFailure", "ConnectionClosed", "KeepAliveFailure", "Timeout",
                    "ProxyNameResolutionFailure"):
            self.assertIsNotNone(self.retry(failure(web=web), NOW))

    def test_long_outage_and_server_headers(self):
        self.assertEqual([(self.retry(failure(500), NOW, i)-NOW).total_seconds()
                          for i in range(10)], [30,60,120,240,300,300,300,300,300,300])
        self.assertEqual(self.retry(failure(503, retry=600), NOW),
                         NOW + timedelta(seconds=601))
        reset = int((NOW + timedelta(hours=1)).timestamp())
        self.assertEqual(self.retry(failure(500, reset=reset), NOW),
                         NOW + timedelta(seconds=30))
        for exc in (failure(429, reset=reset), failure(403, remaining=0, reset=reset)):
            self.assertEqual(self.retry(exc, NOW, 20), NOW+timedelta(seconds=3601))

    def test_security_and_unknown_fail_closed(self):
        for exc in ([failure(s) for s in (400,401,403,404,409,501,505)] +
                    [failure(web=s) for s in ("TrustFailure","SecureChannelFailure",
                     "RequestCanceled","UnknownError","ProtocolError","ServerProtocolViolation")] +
                    [failure(500, category="POWERSHELL_REPORTED_FIXED_CODE"),
                     failure(500, category="POWERSHELL_MULTIPLE_FIXED_CODES"),
                     failure(500, category="POWERSHELL_TIMEOUT"),
                     failure(500, code=2), failure(500, web="TrustFailure")]):
            self.assertIsNone(self.retry(exc, NOW))
        self.assertIsNone(self.retry(ReadbackHold(), NOW))
        self.assertIsNone(self.retry(ValueError("revoked"), NOW))


class WriterControlFlow(unittest.TestCase):
    def test_outage_then_recovery_then_revocation(self):
        # Same real loop, with no network, task, order, journal or Cloud access.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            capture = root / "captures"
            capture.mkdir()
            journal = root / "journal"
            journal.mkdir()
            series = "PAPER-V3-20261124T140152Z"
            spec = dict(kind="UNBOUNDED", series_id=series, repo_sha="a"*40,
                        bundle_sha256="b"*64, strategy_sha256="c"*64,
                        release_root=str(root))
            elapsed = [0]
            attempts, actions, heartbeats = [], [], []
            pending = {"existing-paper-candidate"}
            approval = "d"*64
            errors = [failure(500), failure(502), failure(503), failure(504),
                      failure(web="Timeout"), failure(web="ConnectFailure"),
                      failure(500)]

            def clock():
                return NOW + timedelta(seconds=elapsed[0])

            def sleep(seconds):
                self.assertGreaterEqual(seconds, 0)
                self.assertLessEqual(seconds, 30)
                elapsed[0] += seconds

            def auth(*, args, repeated, bootstrap):
                if not bootstrap:
                    attempts.append(elapsed[0])
                    if errors:
                        raise errors.pop(0)
                    # First completed cycle reconciles the existing candidate;
                    # the next cycle sees an empty pending inventory, then
                    # the following read observes a real fixed-code HOLD.
                    if len(actions) >= 4:
                        raise failure(403, category="POWERSHELL_REPORTED_FIXED_CODE")
                return dict(kind="V3_PAPER_RUNTIME_BOOTSTRAP_V1",
                            runtime_lease=dict(scope="UNTIL_REVOKED",
                                runtime_spec=spec, approval_sha256=approval,
                                not_before_utc=(NOW-timedelta(days=1)).isoformat(),
                                expires_at_utc=None))

            def dispatch(*, originalhost_release_readback, phase, **kwargs):
                originalhost_release_readback()
                actions.append((elapsed[0], phase))
                if phase == "FOLLOWUP_6H24H72H":
                    self.assertIn("existing-paper-candidate", pending)
                    pending.remove("existing-paper-candidate")
                    return {"status": "NONCANARY_FOLLOWUP_HOLD_ALL_FOLLOWUPS_FINAL_NO_NEW_SOURCE"}
                return {"status": "OK"}

            def read_json(path):
                if path.name == "v2r4-ws-shadow-heartbeat.json":
                    return dict(kind="V2R4_WS_SHADOW_HEARTBEAT_V1", status="HEALTHY",
                                paper_only=True, real_money_actions=False,
                                checked_at_utc=clock().isoformat())
                return {"candidate_id": "existing-paper-candidate"}

            def write_json(path, value):
                if path.name == "v3-paper-single-writer-heartbeat.json":
                    heartbeats.append((elapsed[0], dict(value)))

            def check_deadline(deadline):
                self.assertIsNone(deadline)

            env = load(LAUNCHER, ["_owner_http_retry_at", "_run_repeated_paper"],
                _OriginalhostReadbackHold=ReadbackHold,
                TransientCloudReadUnavailable=type("CloudRead", (Exception,), {}),
                TransientCloudReceiptAckUnavailable=type("CloudAck", (Exception,), {}),
                PaperRuntimeLeaseExpired=type("Expired", (Exception,), {}),
                FREE_RULE_ROUTE="FREE", ORIGINALHOST_TRADING_ROOT=str(root),
                UNBOUNDED_SPEC="UNBOUNDED", UNBOUNDED_SCOPE="UNTIL_REVOKED",
                FILE_SHA=re.compile(r"[a-f0-9]{64}"),
                time=SimpleNamespace(sleep=sleep, monotonic=lambda: elapsed[0]),
                _originalhost_wall_clock_utc=clock, _check_runtime_deadline=check_deadline,
                authenticated_originalhost_release_provider=auth,
                _one_canary_owner=lambda state: contextlib.nullcontext(),
                dispatch_from_original_windows_one_shot=dispatch,
                _scanner_journal_progress=lambda *a: ({"existing-paper-candidate"}, set(pending)),
                _scanner_candidate_capture=lambda *a: capture / "candidate.json",
                _bounded_release_json=read_json, _replace_json=write_json,
                prepare_next_scanner_input=lambda **kw: None,
                utc=datetime.fromisoformat)
            with self.assertRaises(ReadbackHold):
                env["_run_repeated_paper"](args=None, spec=spec,
                    params=dict(journal=journal, capture_dir=capture, series_id=series,
                                repo_sha=spec["repo_sha"], bundle_sha256=spec["bundle_sha256"],
                                strategy_sha256=spec["strategy_sha256"], phase="CLOUD_RECEIPT_ACK"),
                    packet=dict(primary_decision_route="FREE",
                                bounded_research_scope=dict(max_observation_days=None,max_candidates=None)),
                    token="offline-test")
            self.assertEqual(attempts[:8], [0,30,90,210,450,750,1050,1350])
            self.assertEqual([p for _,p in actions],
                ["CLOUD_RECEIPT_ACK","FOLLOWUP_6H24H72H","CLOUD_RECEIPT_ACK","CLOUD_RECEIPT_ACK"])
            self.assertTrue(all(t >= 1350 for t,_ in actions))
            waiting = [(t,h) for t,h in heartbeats if t < 1350 and h["status"] != "STARTING"]
            self.assertTrue(waiting)
            self.assertTrue(all(h["status"]=="DEGRADED_AUTHORITY_READ" and h["operating_level"]==3
                                and h["expires_at_utc"] is None for _,h in waiting))
            self.assertLessEqual(max(b[0]-a[0] for a,b in zip(waiting,waiting[1:])),30)
            self.assertTrue(any(h["status"]=="HEALTHY" for _,h in heartbeats))
            self.assertEqual(heartbeats[-1][1]["status"],"HOLD")
            self.assertEqual(pending,set())


class LocalAlert(unittest.TestCase):
    def test_existing_grace_dedupe_and_recovery(self):
        env = load(ROUTER, ["parse_dt","critical_items","fingerprint","route_decision",
                            "local_age","local_task_result","local_observations",
                            "local_report","local_state_row"],
                   REPAIRABLE_GRACE_SECONDS=900, REMINDER_AFTER_SECONDS=21600,
                   LOCAL_CODES={CODE:"test"})
        observe = env["local_observations"]
        route = env["route_decision"]
        report = env["local_report"]
        row = env["local_state_row"]
        for value, expected in ((True,True),(False,False),(None,None),("true",None)):
            faults,_ = observe({"writer_authority_fault":value}, {}, NOW, True, True)
            self.assertIs(faults[CODE],expected)
        first = route(report(CODE,True),{},NOW)
        self.assertEqual(first["action"],"PENDING")
        prior = row(first,{},NOW)
        later = NOW+timedelta(seconds=900)
        alert = route(report(CODE,True),prior,later)
        self.assertEqual(alert["action"],"ALERT")
        sent = row(alert,prior,later,sent=True)
        self.assertEqual(route(report(CODE,True),sent,later+timedelta(seconds=60))["action"],"NONE")
        self.assertEqual(route(report(CODE,False),sent,later+timedelta(seconds=60))["action"],"RECOVERY")


if __name__ == "__main__":
    unittest.main()
