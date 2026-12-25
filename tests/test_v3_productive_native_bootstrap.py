"""Offline executable-entry plumbing; no physical Windows/Cloud claims."""
import argparse
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from paper_evaluator import v3_paper_minipc_native_launcher_v1 as native
from paper_evaluator import v3_experimental_paper_journal_v1 as journal_contract
from paper_evaluator import v3_paper_cloud_receipt_sync_v1 as sync
from paper_evaluator.v3_paper_native_scanner_input_v1 import original_candidate


class ProductiveNativeBootstrapTests(unittest.TestCase):
    def test_bounded_parser_rejects_duplicate_and_nonfinite_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'spec.json'
            for raw in ('{"phase":1,"phase":2}', '{"v":NaN}', '[]'):
                p.write_text(raw)
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    native._bounded_release_json(p)
            p.write_text('{"valid":true}')
            self.assertEqual(native._bounded_release_json(p), {'valid': True})
            with self.assertRaises(ValueError):
                native._bounded_release_json(Path('relative.json'))

    def test_provider_uses_fixed_original_operator_and_no_secret_arguments(self):
        args = argparse.Namespace(runtime_spec='spec', approval_json='approval',
            approval_cms='cms', admission_json='admission', admission_sha256='a'*64,
            expected_source_sha='b'*40, host_receipt='host', host_cms='host-cms')
        result = argparse.Namespace(returncode=0, stdout='{"kind":"observed"}')
        with patch.object(native.subprocess, 'run', return_value=result) as run:
            self.assertEqual(native.authenticated_originalhost_release_provider(args=args), {'kind':'observed'})
        cmd = run.call_args.args[0]
        self.assertIn('PaperHostReadback', cmd)
        self.assertIn('-ExpectedReleaseCommit', cmd)
        self.assertNotIn('-PostgresPassword', cmd)
        self.assertEqual(cmd[cmd.index('-File')+1], str(Path(native.__file__).absolute().parents[1]/'tools/v3-one-time-release.ps1'))

    def test_provider_failure_never_returns_report(self):
        args = argparse.Namespace(**{k:'x' for k in ('runtime_spec','approval_json',
            'approval_cms','admission_json','admission_sha256','expected_source_sha','host_receipt','host_cms')})
        for code, out in ((1,'{}'), (0,''), (0,'[]'), (0,'x'*65537)):
            with self.subTest(code=code, length=len(out)), patch.object(native.subprocess,
                'run', return_value=argparse.Namespace(returncode=code,stdout=out,stderr='')), self.assertRaises(ValueError):
                native.authenticated_originalhost_release_provider(args=args)


    def test_native_error_markers_are_bounded_and_quota_pause_is_exact(self):
        now = datetime(2026, 11, 26, tzinfo=timezone.utc)
        record = {"status": 429, "remaining": 0, "reset_epoch": None,
                  "retry_after_sec": 90, "web_status": "ProtocolError"}
        def failure(row, category="POWERSHELL_UNCLASSIFIED_ERROR", code=1):
            exc = native._OriginalhostReadbackHold(category, returncode=code)
            exc.native_diagnostics = native._originalhost_native_diagnostics(
                "V3_OWNER_HTTP_FAILURE_V1 " + json.dumps(row))
            return exc
        self.assertEqual(native._owner_http_retry_at(failure(record), now),
                         now + timedelta(seconds=91))
        self.assertEqual(native._owner_http_retry_at(failure({**record, "status":403}), now),
                         now + timedelta(seconds=91))
        for row in ({**record, "status":403, "remaining":1},
                    {**record, "status":401},
                    {**record, "web_status":"TrustFailure"},
                    {**record, "private":"must not persist"},
                    {**record, "retry_after_sec":True}):
            with self.subTest(row=row):
                self.assertIsNone(native._owner_http_retry_at(failure(row), now))
        self.assertIsNone(native._owner_http_retry_at(
            failure(record, "POWERSHELL_REPORTED_FIXED_CODE"), now))
        self.assertEqual(native._originalhost_native_diagnostics(
            "V3_OWNER_HTTP_FAILURE_V1 " + json.dumps(record) + "\n" +
            "V3_OWNER_HTTP_FAILURE_V1 " + json.dumps(record)), {})

    def test_runtime_spec_forbids_paid_model_and_transport_injection(self):
        spec = dict.fromkeys(('kind','series_id','repo_sha','bundle_sha256','strategy_sha256',
            'phase','journal','capture_dir','model_reservations','ack_file','release_root',
            'release_packet','candidate','preflight','paper_plan'), '')
        spec.update(kind='V3_NATIVE_RELEASE_RUNTIME_SPEC_V1',repo_sha='a'*40,phase=native.PHASES[0])
        args=argparse.Namespace(expected_source_sha='a'*40)
        for extra in ('model_key','model_client','read_active_series','clock_now','approval'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                native.run_authenticated_windows_spec(args=args,spec={**spec,extra:'untrusted'})

    def test_productive_bootstrap_rejects_non_windows_before_import_or_io(self):
        argv=['native','--released-one-shot']
        for flag in ('runtime-spec','approval-json','approval-cms','admission-json',
                     'admission-sha256','expected-source-sha','host-receipt','host-cms'):
            argv += ['--'+flag,'missing']
        with patch.object(native.sys,'platform','linux'), patch.object(native.sys,'argv',argv), \
             patch.object(native,'load_native_runtime_snapshot') as load, self.assertRaises(ValueError):
            native._released_windows_bootstrap()
        load.assert_not_called()


class RepeatedPaperTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.state = self.root / "State"
        self.state.mkdir()
        self.journal = self.root / "journal"
        self.journal.mkdir()
        self.ack_file = self.root / "ack.json"
        self.heartbeat = self.state / "v3-paper-single-writer-heartbeat.json"
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.deadline = self.now + timedelta(seconds=65)
        self.capture_dir = self.root / "capture"
        self.capture_dir.mkdir()
        self.model_reservations = self.root / "reservations"
        self.model_reservations.mkdir()
        self.scanner_heartbeat = self.state / "v2r4-ws-shadow-heartbeat.json"
        self.write_scanner_heartbeat()
        self.spec = dict(kind=native.REPEATED_SPEC, series_id="PAPER-V3-20260101T000000Z",
            repo_sha="a"*40, bundle_sha256="b"*64, strategy_sha256="c"*64,
            release_root=str(self.root), candidate=None, preflight=None)
        self.lease = dict(scope="V3_PAPER_RUNTIME_REPEATED", approval_sha256="d"*64,
                          runtime_spec=self.spec.copy(),
                          not_before_utc=(self.now-timedelta(seconds=1)).isoformat())
        self.phases = []
        self.heartbeats = []

    def write_scanner_heartbeat(self):
        self.scanner_heartbeat.write_text(json.dumps({
            "kind": "V2R4_WS_SHADOW_HEARTBEAT_V1", "checked_at_utc": self.now.isoformat(),
            "status": "HEALTHY", "paper_only": True, "real_money_actions": False,
        }))

    def run_writer(self):
        return native._run_repeated_paper(args=None, spec=self.spec,
            params={"journal": self.journal, "capture_dir": self.capture_dir,
                    "model_reservations": self.model_reservations, "ack_file": self.ack_file}, packet={"primary_decision_route": native.FREE_RULE_ROUTE,
                    "bounded_research_scope":{"max_observation_days":1, "max_candidates":4}},
            token="offline")

    def test_unbounded_runs_after_both_limits_and_holds_on_removed_approval(self):
        self.spec["kind"] = native.UNBOUNDED_SPEC
        self.lease.update(scope=native.UNBOUNDED_SCOPE, runtime_spec=self.spec.copy(),
                          expires_at_utc=None)
        revoked = False

        def observe(**kwargs):
            if revoked:
                raise native._OriginalhostReadbackHold("POWERSHELL_REPORTED_FIXED_CODE",
                    reported_code="V3_RELEASE_AUTHORITY_PIN_OR_CMS_HOLD", returncode=1)
            return {"kind": "V3_PAPER_RUNTIME_BOOTSTRAP_V1" if kwargs["bootstrap"] else "live",
                    "runtime_lease": self.lease}

        def dispatch(**kwargs):
            kwargs["originalhost_release_readback"]()
            self.phases.append(kwargs["phase"])
            if kwargs.get("position_sweep") is True:
                self.assertEqual(kwargs["phase"], "FOLLOWUP_6H24H72H")
                return {"position_checks_complete": True, "new_intake_allowed_before_recheck": True,
                        "positions": []}
            return {"status": "NO_UNSYNCED_V3_RECEIPTS", "count": 0}

        def pause(seconds):
            nonlocal revoked
            self.heartbeats.append(json.loads(self.heartbeat.read_text()))
            self.now += timedelta(days=22)
            self.write_scanner_heartbeat()
            revoked = len(self.heartbeats) == 2

        with patch.object(native, "ORIGINALHOST_TRADING_ROOT", str(self.root)), \
             patch.object(native, "_originalhost_wall_clock_utc", side_effect=lambda: self.now), \
             patch.object(native, "authenticated_originalhost_release_provider", side_effect=observe), \
             patch.object(native, "dispatch_from_original_windows_one_shot", side_effect=dispatch), \
             patch.object(native, "prepare_next_scanner_input", return_value=None), \
             patch.object(native.time, "sleep", side_effect=pause):
            with self.assertRaises(native._OriginalhostReadbackHold):
                native._run_repeated_paper(args=None, spec=self.spec,
                    params={"journal": self.journal, "capture_dir": self.capture_dir,
                    "model_reservations": self.model_reservations, "ack_file": self.ack_file},
                    packet={"primary_decision_route": native.FREE_RULE_ROUTE,
                            "bounded_research_scope": {"max_observation_days": None,
                                                       "max_candidates": None}},
                    token="offline")
        self.assertEqual(self.phases, ["FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK"] * 2)
        self.assertEqual([beat["status"] for beat in self.heartbeats], ["HEALTHY", "HEALTHY"])
        self.assertTrue(all(beat["expires_at_utc"] is None for beat in self.heartbeats))
        self.assertEqual(json.loads(self.heartbeat.read_text())["status"], "HOLD")

    def test_readonly_timeout_budget_recovers_again_after_successful_cycle(self):
        self.spec["kind"] = native.UNBOUNDED_SPEC
        self.lease.update(scope=native.UNBOUNDED_SCOPE, runtime_spec=self.spec.copy(),
                          expires_at_utc=None)
        attempted = 0

        def observe(**kwargs):
            return {"kind": "V3_PAPER_RUNTIME_BOOTSTRAP_V1" if kwargs["bootstrap"] else "live",
                    "runtime_lease": self.lease}

        def dispatch(**kwargs):
            nonlocal attempted
            kwargs["originalhost_release_readback"]()
            if kwargs.get("position_sweep") is True:
                attempted += 1
                if attempted in (1, 2, 4, 5, 6, 7, 8, 9):
                    raise native._OriginalhostReadbackHold("POWERSHELL_TIMEOUT")
                if attempted == 11:
                    raise native._OriginalhostReadbackHold("POWERSHELL_REPORTED_FIXED_CODE",
                        reported_code="V3_PAPER_PINNED_BYTES_HOLD", returncode=1)
                self.phases.append("protected")
                return {"position_checks_complete": True, "new_intake_allowed_before_recheck": True,
                        "positions": []}
            self.phases.append(kwargs["phase"])
            return {"status": "NO_UNSYNCED_V3_RECEIPTS", "count": 0}

        def pause(seconds):
            self.heartbeats.append(json.loads(self.heartbeat.read_text()))
            self.now += timedelta(seconds=seconds)
            self.write_scanner_heartbeat()

        with patch.object(native, "ORIGINALHOST_TRADING_ROOT", str(self.root)), \
             patch.object(native, "_originalhost_wall_clock_utc", side_effect=lambda: self.now), \
             patch.object(native, "authenticated_originalhost_release_provider", side_effect=observe), \
             patch.object(native, "dispatch_from_original_windows_one_shot", side_effect=dispatch), \
             patch.object(native, "prepare_next_scanner_input", return_value=None), \
             patch.object(native.time, "sleep", side_effect=pause):
            with self.assertRaises(native._OriginalhostReadbackHold):
                native._run_repeated_paper(args=None, spec=self.spec,
                    params={"journal": self.journal, "capture_dir": self.capture_dir,
                    "model_reservations": self.model_reservations, "ack_file": self.ack_file},
                    packet={"primary_decision_route": native.FREE_RULE_ROUTE,
                            "bounded_research_scope": {"max_observation_days": None, "max_candidates": None}},
                    token="offline")
        self.assertEqual(attempted, 11)
        self.assertEqual(self.phases, ["protected", "CLOUD_RECEIPT_ACK"] * 2)
        self.assertTrue(any(beat["status"] == "DEGRADED_AUTHORITY_READ" for beat in self.heartbeats))
        self.assertTrue(any(beat["status"] == "HEALTHY" for beat in self.heartbeats))
        self.assertEqual(json.loads(self.heartbeat.read_text())["status"], "HOLD")
        self.assertFalse(list(self.state.glob("v3-paper-readback-timeout-*.attempted")))

    def test_ack_backlog_and_controlled_stop_drain_without_idle_sleep(self):
        import os
        self.spec["kind"]=native.UNBOUNDED_SPEC
        self.lease.update(scope=native.UNBOUNDED_SCOPE,runtime_spec=self.spec.copy(),expires_at_utc=None)
        pending=[61]; batches=[]; pauses=[]
        stop=self.state/f"v3-paper-routine-stop-{os.getpid()}.json"
        def inventory(*args):
            return dict(seen=set(),positions={},conflicts={},acked_without_local=[],
                pending_trade_event_ids=[],pending_event_ids=list(range(pending[0])),
                research_pending=set(),original_history_available=True)
        def observe(**kwargs):
            return {"kind":"V3_PAPER_RUNTIME_BOOTSTRAP_V1" if kwargs.get("bootstrap") else "live",
                    "runtime_lease":self.lease}
        def dispatch(**kwargs):
            kwargs["originalhost_release_readback"]()
            self.phases.append(kwargs["phase"])
            if kwargs.get("position_sweep"):
                if len(batches)==1:
                    stop.write_text(json.dumps(dict(kind="V3_PAPER_ROUTINE_STOP_REQUEST_V1",
                        pid=os.getpid(),series_id=self.spec["series_id"],release_commit=self.spec["repo_sha"],
                        runtime_approval_sha256=self.lease["approval_sha256"],requested_at_utc=self.now.isoformat())))
                return dict(position_checks_complete=True,new_intake_allowed_before_recheck=True,positions=[])
            count=min(pending[0],30); pending[0]-=count; batches.append(count)
            return dict(status="V3_RECEIPTS_CLOUD_ACK_VERIFIED" if count else "NO_UNSYNCED_V3_RECEIPTS",count=count)
        with patch.object(native,"ORIGINALHOST_TRADING_ROOT",str(self.root)), \
             patch.object(native,"_originalhost_wall_clock_utc",side_effect=lambda:self.now), \
             patch.object(native,"authenticated_originalhost_release_provider",side_effect=observe), \
             patch.object(native,"position_inventory",side_effect=inventory), \
             patch.object(native,"dispatch_from_original_windows_one_shot",side_effect=dispatch), \
             patch.object(native,"prepare_next_scanner_input",return_value=None), \
             patch.object(native.time,"sleep",side_effect=lambda seconds:pauses.append(seconds)):
            native._run_repeated_paper(args=None,spec=self.spec,
                params=dict(journal=self.journal,capture_dir=self.capture_dir,
                    model_reservations=self.model_reservations,ack_file=self.ack_file),
                packet=dict(primary_decision_route=native.FREE_RULE_ROUTE,
                    bounded_research_scope=dict(max_observation_days=None,max_candidates=None)),token="offline")
        self.assertEqual(batches,[30,30,1])
        self.assertEqual(pauses,[])
        self.assertEqual(self.phases,["FOLLOWUP_6H24H72H","CLOUD_RECEIPT_ACK"]*3)
        self.assertEqual(json.loads(self.heartbeat.read_text())["status"],"STOPPED_BY_OPERATOR")
        self.assertFalse(stop.exists())

    def test_idle_wait_not_delaying_current_writer_stop(self):
        import os
        self.spec["kind"]=native.UNBOUNDED_SPEC
        self.lease.update(scope=native.UNBOUNDED_SCOPE,runtime_spec=self.spec.copy(),expires_at_utc=None)
        stop=self.state/f"v3-paper-routine-stop-{os.getpid()}.json"
        pauses=[]
        def observe(**kwargs):
            return {"kind":"V3_PAPER_RUNTIME_BOOTSTRAP_V1" if kwargs.get("bootstrap") else "live",
                    "runtime_lease":self.lease}
        def dispatch(**kwargs):
            kwargs["originalhost_release_readback"]()
            if kwargs.get("position_sweep"):
                return dict(position_checks_complete=True,new_intake_allowed_before_recheck=True,positions=[])
            return dict(status="NO_UNSYNCED_V3_RECEIPTS",count=0)
        def sleep(seconds):
            pauses.append(seconds); self.now+=timedelta(seconds=seconds)
            stop.write_text(json.dumps(dict(kind="V3_PAPER_ROUTINE_STOP_REQUEST_V1",pid=os.getpid(),
                series_id=self.spec["series_id"],release_commit=self.spec["repo_sha"],
                runtime_approval_sha256=self.lease["approval_sha256"],requested_at_utc=self.now.isoformat())))
        with patch.object(native,"ORIGINALHOST_TRADING_ROOT",str(self.root)), \
             patch.object(native,"_originalhost_wall_clock_utc",side_effect=lambda:self.now), \
             patch.object(native,"authenticated_originalhost_release_provider",side_effect=observe), \
             patch.object(native,"dispatch_from_original_windows_one_shot",side_effect=dispatch), \
             patch.object(native,"prepare_next_scanner_input",return_value=None), \
             patch.object(native.time,"sleep",side_effect=sleep):
            native._run_repeated_paper(args=None,spec=self.spec,
                params=dict(journal=self.journal,capture_dir=self.capture_dir,
                    model_reservations=self.model_reservations,ack_file=self.ack_file),
                packet=dict(primary_decision_route=native.FREE_RULE_ROUTE,
                    bounded_research_scope=dict(max_observation_days=None,max_candidates=None)),token="offline")
        self.assertEqual(len(pauses),1)
        self.assertLessEqual(pauses[0],1.0)
        self.assertEqual(json.loads(self.heartbeat.read_text())["status"],"STOPPED_BY_OPERATOR")
        self.assertFalse(stop.exists())

    def test_multiple_cycles_expiry_and_restart_use_one_owner(self):
        def observe(**kwargs):
            if not kwargs["bootstrap"]:
                self.assertTrue(self.heartbeat.exists())
            return {"kind": "V3_PAPER_RUNTIME_BOOTSTRAP_V1" if kwargs["bootstrap"] else "live",
                    "runtime_lease": {**self.lease, "expires_at_utc": self.deadline.isoformat()}}

        candidate = {"candidate_id": "real-original-fixture"}
        preflight = {"selected_candidates": [candidate]}

        def prepare(**kwargs):
            return None if candidate["candidate_id"] in kwargs["seen"] else (candidate, preflight)

        def dispatch(**kwargs):
            kwargs["originalhost_release_readback"]()
            phase = kwargs["phase"]
            self.phases.append(phase)
            if phase == "FIRST_SCANNER_MODEL_P4":
                self.assertEqual(kwargs["preflight"], preflight)
                # R7 folds actual immutable identity, not an arbitrary scanner.json.
                receipt = journal_contract.make_receipt(
                    series_id=self.spec["series_id"], revision=sync.REVISION,
                    candidate_id=candidate["candidate_id"], pair="ALGO/EUR",
                    event_time_utc=self.now.isoformat(), known_at_utc=self.now.isoformat(),
                    phase="SCANNER_CAPTURE", result="SEEN", event_key="FIRST",
                    data={"candidate_origin": "SCANNER"})
                journal_contract.store_receipt_explicitly(self.journal, receipt)
            elif phase == "FOLLOWUP_6H24H72H" and kwargs.get("position_sweep") is not True:
                self.assertEqual(kwargs["candidate"], candidate)
            with self.assertRaisesRegex(ValueError, "ANOTHER_CANARY_OWNER"):
                self.run_writer()
            if kwargs.get("position_sweep") is True:
                self.assertEqual(phase, "FOLLOWUP_6H24H72H")
                return {"position_checks_complete": True, "new_intake_allowed_before_recheck": True,
                        "positions": []}
            return {"status": {
                "FIRST_SCANNER_MODEL_P4": "FIRST_SCANNER_FREE_RULE_P4_DURABLE_WAIT_FOR_FOLLOWUP",
                "FOLLOWUP_6H24H72H": "NONCANARY_FOLLOWUP_HOLD_ALL_FOLLOWUPS_FINAL_NO_NEW_SOURCE",
                "CLOUD_RECEIPT_ACK": "NO_UNSYNCED_V3_RECEIPTS",
            }[kwargs["phase"]], **({"count": 0} if phase == "CLOUD_RECEIPT_ACK" else {})}

        def wait(seconds):
            self.heartbeats.append(json.loads(self.heartbeat.read_text()))
            self.now += timedelta(seconds=seconds)
            self.write_scanner_heartbeat()

        with patch.object(native, "ORIGINALHOST_TRADING_ROOT", str(self.root)), \
             patch.object(native, "_originalhost_wall_clock_utc", side_effect=lambda: self.now), \
             patch.object(native, "authenticated_originalhost_release_provider", side_effect=observe), \
             patch.object(native, "dispatch_from_original_windows_one_shot", side_effect=dispatch), \
             patch.object(native, "prepare_next_scanner_input", side_effect=prepare), \
             patch.object(native.time, "sleep", side_effect=wait):
            self.run_writer()
            self.assertEqual(self.phases, ["FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK",
                                          "FIRST_SCANNER_MODEL_P4", "FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK"]
                              + ["FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK", "FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK"] * 2)
            self.assertTrue(all(row["status"] == "HEALTHY" and row["paper_only"]
                                and not row["orders"] for row in self.heartbeats))
            self.assertEqual(json.loads(self.heartbeat.read_text())["status"], "EXPIRED")
            with self.assertRaises(native.PaperRuntimeLeaseExpired):
                self.run_writer()
            self.deadline += timedelta(seconds=20)
            self.run_writer()
            self.assertEqual(len(self.phases), 17)

    def test_missing_wrong_or_expired_signature_never_dispatches_or_writes_heartbeat(self):
        for lease in (None, {**self.lease, "scope": "V3_PAPER_RUNTIME"},
                      {**self.lease, "runtime_spec": {}},
                      {**self.lease, "expires_at_utc": self.now.isoformat()}):
            with self.subTest(lease=lease), \
                 patch.object(native, "ORIGINALHOST_TRADING_ROOT", str(self.root)), \
                 patch.object(native, "_originalhost_wall_clock_utc", return_value=self.now), \
                 patch.object(native, "authenticated_originalhost_release_provider",
                              return_value={"kind": "V3_PAPER_RUNTIME_BOOTSTRAP_V1", "runtime_lease": lease}), \
                 patch.object(native, "dispatch_from_original_windows_one_shot") as dispatch:
                with self.assertRaises(ValueError):
                    self.run_writer()
                dispatch.assert_not_called()
                self.assertFalse(self.heartbeat.exists())

    def test_phase_failure_publishes_hold_and_releases_process_lock(self):
        lease = {**self.lease, "expires_at_utc": self.deadline.isoformat()}
        with patch.object(native, "ORIGINALHOST_TRADING_ROOT", str(self.root)), \
             patch.object(native, "_originalhost_wall_clock_utc", return_value=self.now), \
             patch.object(native, "authenticated_originalhost_release_provider",
                          return_value={"kind": "V3_PAPER_RUNTIME_BOOTSTRAP_V1", "runtime_lease": lease}), \
             patch.object(native, "dispatch_from_original_windows_one_shot",
                          side_effect=ValueError("reconciliation required")) as dispatch:
            with self.assertRaisesRegex(ValueError, "reconciliation required"):
                self.run_writer()
            self.assertEqual(json.loads(self.heartbeat.read_text())["status"], "HOLD")
            self.assertEqual(dispatch.call_count, 1)
            with native._one_canary_owner(self.state):
                pass


if __name__ == '__main__':
    unittest.main()


class OriginalScannerTests(unittest.TestCase):
    def test_only_fresh_eligible_source_preserves_original_clock_and_identity(self):
        observed = datetime(2026, 11, 8, 15, 42, tzinfo=timezone.utc)
        event = {
            "kind": "V2R4_WS_SHADOW_DISCOVERY", "schema_version": 1, "pair": "SCOR/EUR",
            "shadow_only": True, "paper_only": True, "real_money_actions_enabled": False,
            "fresh_recheck_invoked": False, "next_action": "SHADOW_OBSERVE_ONLY",
            "would_request_fresh_recheck": True,
            "liquidity_class_without_depth": "STANDARD_EXECUTION_GATE",
            "observed_at_utc": "2026-11-08T15:34:44.133104Z",
            "source_pair_received_at_utc": "2026-11-08T15:34:41.420751Z",
            "source_snapshot_written_at_utc": "2026-11-08T15:34:43.309110Z",
            "last_eur": 1.0, "returns": {}, "reasons": [],
        }
        window = {"observed": observed, "series_started": observed - timedelta(minutes=9)}
        candidate = original_candidate(event, **window)
        self.assertEqual(candidate["event_time_utc"], event["observed_at_utc"])
        self.assertEqual(candidate["scanner_market_context"]["source_event"], event)
        self.assertEqual(candidate, original_candidate(event, **window))
        watch = {**event, "would_request_fresh_recheck": False,
                 "liquidity_class_without_depth": "WATCH_ONLY"}
        admitted = original_candidate(watch, **window)
        self.assertEqual(admitted["candidate_id"], candidate["candidate_id"])
        self.assertEqual(admitted["scanner_market_context"]["source_event"], watch)
        for invalid in (
            {"real_money_actions_enabled": True},
            {"source_pair_received_at_utc": "2026-11-08T15:42:01Z"},
        ):
            with self.subTest(invalid=invalid):
                self.assertIsNone(original_candidate({**event, **invalid}, **window))
        self.assertIsNone(original_candidate(event, observed=observed + timedelta(minutes=5),
                                             series_started=window["series_started"]))

    def test_live_input_preflight_keeps_market_and_source_identity(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner

        observed = datetime(2026, 11, 8, 15, 42, tzinfo=timezone.utc)
        event = {
            "kind": "V2R4_WS_SHADOW_DISCOVERY", "schema_version": 1, "pair": "SCOR/EUR",
            "shadow_only": True, "paper_only": True, "real_money_actions_enabled": False,
            "fresh_recheck_invoked": False, "next_action": "SHADOW_OBSERVE_ONLY",
            "would_request_fresh_recheck": False,
            "liquidity_class_without_depth": "WATCH_ONLY",
            "observed_at_utc": "2026-11-08T15:34:44.133104Z",
            "source_pair_received_at_utc": "2026-11-08T15:34:41.420751Z",
            "source_snapshot_written_at_utc": "2026-11-08T15:34:43.309110Z",
            "last_eur": 1.0, "returns": {}, "reasons": [],
        }
        pairs = {"result": {"SCOREUR": {"status": "online", "wsname": "SCOR/EUR",
                                       "quote": "EUR", "altname": "SCOREUR"}}}
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            file = source / "20261108T153444.133104Z-SCOR-EUR.json"
            file.write_text(json.dumps({**event, "real_money_actions_enabled": True}))
            attempted = set()
            args = dict(source=source, series_id="PAPER-V3-20261108T153400Z",
                        series_started=observed - timedelta(minutes=8), seen=set(),
                        attempted=attempted, clock=lambda: observed, read_json=native._bounded_release_json)
            def evidence_with_reads(*unused, loader, **kw):
                for interval in (1, 5, 15):
                    loader("SCOREUR", interval)
                return {"pit": "fixture"}
            budgets = []
            args["before_public_read"] = budgets.append
            with patch.object(scanner, "http_json", return_value=pairs) as fetch, \
                 patch.object(scanner, "fetch_public_entry_evidence", side_effect=evidence_with_reads), \
                 patch.object(scanner, "kraken_ticker", return_value={"ask": 1.0}), \
                 patch.object(scanner, "verified_spot_metadata", return_value={"status": "online"}), \
                 patch.object(scanner, "plan_writer_preflight") as plan:
                self.assertIsNone(scanner.prepare_next_scanner_input(**args))
                fetch.assert_not_called()
                file.write_text(json.dumps(event))
                unreadable = source / "20261108T153443.133104Z-SCOR-EUR.json"
                unreadable.write_text(json.dumps(event))
                class UnknownFixture(Exception):
                    pass
                original_reader = args["read_json"]
                def reader(path):
                    if path == unreadable:
                        raise UnknownFixture()
                    return original_reader(path)
                args["read_json"] = reader
                plan.side_effect = lambda **kw: {
                    "selected_candidates": kw["scanner_events"],
                    "review_preflights": [{"eligible_for_full_model_review": True}],
                }
                candidate, preflight = scanner.prepare_next_scanner_input(**args)
                self.assertEqual(candidate["scanner_market_context"]["source_event"], event)
                self.assertEqual(candidate["altname"], "SCOREUR")
                self.assertEqual(preflight["selected_candidates"], [candidate])
                self.assertEqual(plan.call_args.kwargs["series_id"], args["series_id"])
                self.assertEqual(plan.call_args.kwargs["market_observations"]["SCOR/EUR"]["entry_evidence"],
                                 {"pit": "fixture"})
                self.assertIsNone(scanner.prepare_next_scanner_input(**args))
                self.assertEqual(fetch.call_count, 4)
                self.assertEqual(budgets, [10.5, 10.5, 10.5, 10.5, 10.5])
                # A deferred read must never run the ticker or create a review.
                attempted.clear(); budgets.clear(); plan.reset_mock()
                class PriorityDeferred(Exception):
                    pass
                def protect(seconds):
                    budgets.append(seconds)
                    if len(budgets) == 5:
                        raise PriorityDeferred()
                args["before_public_read"] = protect
                with patch.object(scanner, "kraken_ticker") as ticker:
                    with self.assertRaises(PriorityDeferred):
                        scanner.prepare_next_scanner_input(**args)
                    ticker.assert_not_called()
                    plan.assert_not_called()
                self.assertEqual(budgets, [10.5, 10.5, 10.5, 10.5, 10.5])

    def test_scanner_reuses_real_pair_metadata_and_preserves_observation_time(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        now = datetime(2026, 12, 17, 8, 39, tzinfo=timezone.utc)
        wall = [now]
        events, seen, attempted, cache = {}, set(), set(), {}
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            for i in range(3):
                stamp = now-timedelta(seconds=i+5)
                event = dict(kind="V2R4_WS_SHADOW_DISCOVERY", schema_version=1,
                    pair="SCOR/EUR", shadow_only=True, paper_only=True, real_money_actions_enabled=False,
                    fresh_recheck_invoked=False, next_action="SHADOW_OBSERVE_ONLY",
                    observed_at_utc=stamp.isoformat(), source_pair_received_at_utc=stamp.isoformat(),
                    source_snapshot_written_at_utc=stamp.isoformat(), last_eur=1.0, returns={}, reasons=[])
                path = source/(stamp.strftime("%Y%m%dT%H%M%S.%fZ")+"-SCOR-EUR.json")
                path.touch(); events[path]=event
            pairs={"result":{"SCOREUR":{"status":"online","wsname":"SCOR/EUR","quote":"EUR",
                                         "altname":"SCOREUR","ordermin":"1","costmin":"1"}}}
            snapshots=[]
            def plan(**kw):
                snapshots.extend(kw["market_observations"].values())
                return {"selected_candidates":kw["scanner_events"],
                        "review_preflights":[{"eligible_for_full_model_review":True}]}
            with patch.object(scanner,"http_json",return_value=pairs) as public, \
                 patch.object(scanner,"fetch_public_entry_evidence",return_value={}), \
                 patch.object(scanner,"kraken_ticker",return_value={"ask":1.0}), \
                 patch.object(scanner,"plan_writer_preflight",side_effect=plan):
                for advance in (0,20,45):
                    wall[0]+=timedelta(seconds=advance)
                    result,_ = scanner.prepare_next_scanner_input(source=source,
                        series_id="PAPER-V3-20261124T140152Z",series_started=now-timedelta(hours=1),
                        seen=seen,attempted=attempted,clock=lambda:wall[0],
                        read_json=lambda path:events[path],asset_pairs_cache=cache)
                    seen.add(result["candidate_id"])
                self.assertEqual(public.call_count,2)
                self.assertEqual(snapshots[0]["pair_metadata"]["observed_at_utc"],
                                 snapshots[1]["pair_metadata"]["observed_at_utc"])
                self.assertNotEqual(snapshots[1]["pair_metadata"]["observed_at_utc"],
                                    snapshots[2]["pair_metadata"]["observed_at_utc"])
                self.assertTrue(all(x["pair_metadata"]["minimum_order_passed"] for x in snapshots))

    def test_scanner_skips_historical_names_and_seen_prefix_without_starvation(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        now = datetime(2026, 12, 17, 8, 39, tzinfo=timezone.utc)
        seen, events = set(), {}
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            # Two unseen signals: the freshest must win, regardless of the older backlog.
            for i in range(121):
                observed = now-timedelta(seconds=400-i)
                stamp = observed.isoformat().replace("+00:00", "Z")
                event = dict(kind="V2R4_WS_SHADOW_DISCOVERY", schema_version=1,
                    pair="SCOR/EUR", shadow_only=True, paper_only=True,
                    real_money_actions_enabled=False, fresh_recheck_invoked=False,
                    next_action="SHADOW_OBSERVE_ONLY", observed_at_utc=stamp,
                    source_pair_received_at_utc=stamp, source_snapshot_written_at_utc=stamp,
                    last_eur=1.0, returns={}, reasons=[])
                path = source/(observed.strftime("%Y%m%dT%H%M%S.%fZ")+"-SCOR-EUR.json")
                path.touch(); events[path]=event
                if 0 < i < 120:
                    seen.add(scanner.original_candidate(event, observed=now,
                        series_started=now-timedelta(hours=1))["candidate_id"])
            old = source/"20261201T080000.000000Z-SCOR-EUR.json"
            old.touch(); reads=[]
            def read(path):
                reads.append(path)
                return events[path]
            pairs={"result":{"SCOREUR":{"status":"online","wsname":"SCOR/EUR","quote":"EUR","altname":"SCOREUR"}}}
            with patch.object(scanner,"http_json",return_value=pairs) as public, \
                 patch.object(scanner,"fetch_public_entry_evidence",return_value={}), \
                 patch.object(scanner,"kraken_ticker",return_value={"ask":1.0}), \
                 patch.object(scanner,"verified_spot_metadata",return_value={}), \
                 patch.object(scanner,"plan_writer_preflight",side_effect=lambda **kw:{
                     "selected_candidates":kw["scanner_events"],
                     "review_preflights":[{"eligible_for_full_model_review":True}]}):
                candidate, _ = scanner.prepare_next_scanner_input(source=source,
                    series_id="PAPER-V3-20261124T140152Z",series_started=now-timedelta(hours=1),
                    seen=seen,attempted=set(),clock=lambda:now.astimezone(timezone(timedelta(hours=1))),read_json=read)
                self.assertNotIn(candidate["candidate_id"],seen)
                self.assertNotIn(old,reads)
                self.assertEqual(reads, [max(events)])
                self.assertEqual(candidate["event_time_utc"], events[max(events)]["observed_at_utc"])
                public.assert_called_once()


    def test_scanner_progress_checkpoint_resumes_large_directory_without_restarting(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        now = datetime(2026, 12, 17, 8, 39, tzinfo=timezone.utc)
        event = dict(kind="V2R4_WS_SHADOW_DISCOVERY", schema_version=1,
            pair="SCOR/EUR", shadow_only=True, paper_only=True, real_money_actions_enabled=False,
            fresh_recheck_invoked=False, next_action="SHADOW_OBSERVE_ONLY",
            observed_at_utc=now.isoformat(), source_pair_received_at_utc=now.isoformat(),
            source_snapshot_written_at_utc=now.isoformat(), last_eur=1.0, returns={}, reasons=[])
        class Deferred(Exception):
            pass
        progress, scanned, reads = {}, [0], []
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            for i in range(310):
                (source/f"20261201T080000.{i:06d}Z-SCOR-EUR.json").touch()
            fresh = source/(now.strftime("%Y%m%dT%H%M%S.%fZ")+"-SCOR-EUR.json")
            fresh.touch()
            def checkpoint():
                scanned[0] += 1
                if scanned[0] % 30 == 0:
                    raise Deferred()
            def read(path):
                reads.append(path)
                self.assertEqual(path, fresh)
                return event
            args = dict(source=source, series_id="PAPER-V3-20261124T140152Z",
                        series_started=now-timedelta(hours=1), seen=set(), attempted=set(),
                        clock=lambda:now, read_json=read, scan_progress=progress,
                        before_work=checkpoint)
            pairs={"result":{"SCOREUR":{"status":"online","wsname":"SCOR/EUR","quote":"EUR","altname":"SCOREUR"}}}
            try:
                with patch.object(scanner,"http_json",return_value=pairs), \
                     patch.object(scanner,"fetch_public_entry_evidence",return_value={}), \
                     patch.object(scanner,"kraken_ticker",return_value={"ask":1.0}), \
                     patch.object(scanner,"verified_spot_metadata",return_value={}), \
                     patch.object(scanner,"plan_writer_preflight",side_effect=lambda **kw:{
                         "selected_candidates":kw["scanner_events"],
                         "review_preflights":[{"eligible_for_full_model_review":True}]}):
                    result = None
                    deferred = 0
                    for _ in range(15):
                        try:
                            result = scanner.prepare_next_scanner_input(**args)
                        except Deferred:
                            deferred += 1
                            continue
                        if result is not None:
                            break
                    self.assertIsNotNone(result)
                    self.assertGreater(deferred,0)
                    self.assertEqual(set(reads),{fresh})
                    self.assertEqual(len(args["attempted"]),1)
            finally:
                if progress.get("entries") is not None:
                    progress["entries"].close()

    def test_scanner_global_priority_persistent_cache_and_new_arrival(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        from types import SimpleNamespace
        now = datetime(2026, 12, 17, 8, 39, tzinfo=timezone.utc)
        wall = [now]
        progress, attempted, seen, events, reads, scans = {}, set(), set(), {}, [], []
        class Deferred(Exception):
            pass
        class Entries:
            def __init__(self, names):
                self.iterator = iter(SimpleNamespace(name=n) for n in names)
            def __next__(self):
                return next(self.iterator)
            def close(self):
                pass
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            names = []
            def add(seconds):
                stamp = now-timedelta(seconds=seconds)
                event = dict(kind="V2R4_WS_SHADOW_DISCOVERY", schema_version=1,
                    pair="SCOR/EUR", shadow_only=True, paper_only=True, real_money_actions_enabled=False,
                    fresh_recheck_invoked=False, next_action="SHADOW_OBSERVE_ONLY",
                    observed_at_utc=stamp.isoformat(), source_pair_received_at_utc=stamp.isoformat(),
                    source_snapshot_written_at_utc=stamp.isoformat(), last_eur=1.0, returns={}, reasons=[])
                path = source/(stamp.strftime("%Y%m%dT%H%M%S.%fZ")+"-SCOR-EUR.json")
                path.touch(); events[path] = event; names.append(path.name)
                return path
            older = add(60)
            for i in range(310):
                path = source/f"20261201T080000.{i:06d}Z-SCOR-EUR.json"
                path.touch(); names.append(path.name)
            newest = add(10)  # Deliberately after the former 256-entry page.
            middle = add(30)
            def entries(_):
                scans.append(len(names))
                return Entries(list(names))
            def read(path):
                reads.append(path)
                return events[path]
            args = dict(source=source, series_id="PAPER-V3-20261124T140152Z",
                        series_started=now-timedelta(hours=1), seen=seen, attempted=attempted,
                        clock=lambda:wall[0], read_json=read, scan_progress=progress,
                        asset_pairs_cache={})
            calls = [0]
            def checkpoint():
                calls[0]+=1
                if calls[0]==100:
                    raise Deferred()
            args["before_work"]=checkpoint
            pairs={"result":{"SCOREUR":{"status":"online","wsname":"SCOR/EUR","quote":"EUR","altname":"SCOREUR"}}}
            with patch.object(scanner.os,"scandir",side_effect=entries), \
                 patch.object(scanner,"http_json",return_value=pairs), \
                 patch.object(scanner,"fetch_public_entry_evidence",return_value={}), \
                 patch.object(scanner,"kraken_ticker",return_value={"ask":1.0}), \
                 patch.object(scanner,"verified_spot_metadata",return_value={}), \
                 patch.object(scanner,"plan_writer_preflight",side_effect=lambda **kw:{
                     "selected_candidates":kw["scanner_events"],
                     "review_preflights":[{"eligible_for_full_model_review":True}]}):
                with self.assertRaises(Deferred):
                    scanner.prepare_next_scanner_input(**args)
                self.assertEqual(reads,[])  # A partial directory must not admit older.
                self.assertEqual(len(scans),1)
                during=add(5)  # Arrived behind the interrupted listing's cursor.
                import os
                before=source.stat()
                os.utime(source,ns=(before.st_atime_ns,before.st_mtime_ns+1000000))
                first,_=scanner.prepare_next_scanner_input(**args)
                self.assertEqual(reads,[during])
                seen.add(first["candidate_id"])
                self.assertEqual(len(scans),2)  # one necessary coalesced catch-up
                second,_=scanner.prepare_next_scanner_input(**args)
                self.assertEqual(reads[-1],newest)
                seen.add(second["candidate_id"])
                third,_=scanner.prepare_next_scanner_input(**args)
                self.assertEqual(reads[-1],middle)
                seen.add(third["candidate_id"])
                self.assertEqual(len(scans),2)  # unchanged index reused
                # A new original preempts the old cached candidate, and the
                # already-known IDs do not trigger another original JSON read.
                arriving=add(1)
                before=source.stat()
                os.utime(source,ns=(before.st_atime_ns,before.st_mtime_ns+1000000))
                fourth,_=scanner.prepare_next_scanner_input(**args)
                self.assertEqual(reads[-1],arriving)
                self.assertEqual(len(scans),3)
                # Reconsider a candidate not actually dispatched (attempt
                # revoked by the launcher) without a new full directory scan.
                attempted.discard(fourth["candidate_id"])
                retried,_=scanner.prepare_next_scanner_input(**args)
                self.assertEqual(retried["candidate_id"],fourth["candidate_id"])
                seen.add(retried["candidate_id"])
                last,_=scanner.prepare_next_scanner_input(**args)
                self.assertEqual(reads[-1],older)
                seen.add(last["candidate_id"])
                self.assertIsNone(scanner.prepare_next_scanner_input(**args))
                self.assertEqual(len(scans),3)
                self.assertEqual(reads,[during,newest,middle,arriving,arriving,older])

    def test_scanner_changing_directory_never_restarts_indefinitely(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        import os
        now = datetime(2026,12,17,8,39,tzinfo=timezone.utc)
        event=dict(kind="V2R4_WS_SHADOW_DISCOVERY",schema_version=1,pair="SCOR/EUR",
            shadow_only=True,paper_only=True,real_money_actions_enabled=False,
            fresh_recheck_invoked=False,next_action="SHADOW_OBSERVE_ONLY",
            observed_at_utc=now.isoformat(),source_pair_received_at_utc=now.isoformat(),
            source_snapshot_written_at_utc=now.isoformat(),last_eur=1.0,returns={},reasons=[])
        real_scandir=os.scandir
        passes=[]
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)
            path=source/(now.strftime("%Y%m%dT%H%M%S.%fZ")+"-SCOR-EUR.json")
            path.touch()
            class ChangingEntries:
                def __init__(self):
                    self.iterator=real_scandir(source)
                    passes.append(1)
                    if len(passes)>2:
                        self.iterator.close()
                        raise AssertionError("unbounded refresh before candidate admission")
                def __next__(self):
                    return next(self.iterator)
                def close(self):
                    self.iterator.close()
                    stat=source.stat()
                    # Model an original producer writing during every pass.
                    os.utime(source,ns=(stat.st_atime_ns,stat.st_mtime_ns+1000000))
            pairs={"result":{"SCOREUR":{"status":"online","wsname":"SCOR/EUR","quote":"EUR","altname":"SCOREUR"}}}
            with patch.object(scanner.os,"scandir",side_effect=lambda _:ChangingEntries()), \
                 patch.object(scanner,"http_json",return_value=pairs), \
                 patch.object(scanner,"fetch_public_entry_evidence",return_value={}), \
                 patch.object(scanner,"kraken_ticker",return_value={"ask":1.0}), \
                 patch.object(scanner,"verified_spot_metadata",return_value={}), \
                 patch.object(scanner,"plan_writer_preflight",side_effect=lambda **kw:{
                     "selected_candidates":kw["scanner_events"],
                     "review_preflights":[{"eligible_for_full_model_review":True}]}):
                result,_=scanner.prepare_next_scanner_input(source=source,
                    series_id="PAPER-V3-20261124T140152Z",series_started=now-timedelta(hours=1),
                    seen=set(),attempted=set(),clock=lambda:now,read_json=lambda _:event,scan_progress={})
                self.assertEqual(result["pair"],"SCOR/EUR")
                self.assertEqual(len(passes),2)

    def test_scanner_candidate_failure_continues_to_next_original(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        now = datetime(2026, 12, 17, 8, 39, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp); events={}; errors=[]; attempted=set()
            for pair, seconds in (("FAIL/EUR",1),("GOOD/EUR",2)):
                stamp=now-timedelta(seconds=seconds)
                event=dict(kind="V2R4_WS_SHADOW_DISCOVERY",schema_version=1,pair=pair,
                    shadow_only=True,paper_only=True,real_money_actions_enabled=False,
                    fresh_recheck_invoked=False,next_action="SHADOW_OBSERVE_ONLY",
                    observed_at_utc=stamp.isoformat(),source_pair_received_at_utc=stamp.isoformat(),
                    source_snapshot_written_at_utc=stamp.isoformat(),last_eur=1.0,returns={},reasons=[])
                path=source/(stamp.strftime("%Y%m%dT%H%M%S.%fZ")+"-"+pair.replace("/","-")+".json")
                path.touch(); events[path]=event
            pairs={"result":{p+"EUR":{"status":"online","wsname":p+"/EUR","quote":"EUR","altname":p+"EUR"}
                             for p in ("FAIL","GOOD")}}
            def ticker(alias, *, timeout):
                self.assertEqual(timeout, scanner.PUBLIC_READ_TIMEOUT_SECONDS)
                if alias=="FAILEUR":
                    raise OSError("isolated candidate transport failure")
                return {"ask":1.0}
            with patch.object(scanner,"http_json",return_value=pairs) as public, \
                 patch.object(scanner,"fetch_public_entry_evidence",return_value={}), \
                 patch.object(scanner,"kraken_ticker",side_effect=ticker), \
                 patch.object(scanner,"verified_spot_metadata",return_value={}), \
                 patch.object(scanner,"plan_writer_preflight",side_effect=lambda **kw:{
                     "selected_candidates":kw["scanner_events"],
                     "review_preflights":[{"eligible_for_full_model_review":True}]}):
                result,_=scanner.prepare_next_scanner_input(source=source,
                    series_id="PAPER-V3-20261124T140152Z",series_started=now-timedelta(hours=1),
                    seen=set(),attempted=attempted,clock=lambda:now,read_json=events.__getitem__,
                    on_candidate_error=lambda cid,exc: errors.append((cid,type(exc))))
                self.assertEqual(result["pair"],"GOOD/EUR")
                self.assertEqual(len(attempted),2)
                self.assertEqual(len(errors),1)
                self.assertEqual(errors[0][1],OSError)
                public.assert_called_once()



class SignedPositionParameterChannelTests(unittest.TestCase):
    """Actual parameter selection with disposable data and verified-readback fixtures."""
    def setUp(self):
        import base64
        import hashlib
        self.base64, self.hashlib = base64, hashlib
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.now = datetime(2026, 12, 1, 18, 30, tzinfo=timezone.utc)
        self.release = "V3-ONETIME-" + "a"*32
        self.approval = "d"*64
        self.spec = dict(series_id="PAPER-V3-20261124T140152Z", repo_sha="a"*40, strategy_sha256="b"*64)
        self.directory = self.state/(self.release+".position-parameters")
        self.directory.mkdir()
        self.head = self.directory/"head.json"
        self.head.write_text(json.dumps(dict(kind="V3_PAPER_POSITION_PARAMETER_HEAD_V1",
            runtime_approval_sha256=self.approval, version=0, update_sha256=None,
            accepted_at_utc=None, existing_policy_migrations={})))
        self.contract = dict(kind="V3_POSITION_EXECUTION_CONTRACT_V1", series_id=self.spec["series_id"],
            strategy_fingerprint_sha256=self.spec["strategy_sha256"],
            explicit_owner_strategy_decision="APPROVED_PAPER_EXIT_PARAMETERS_AND_BUDGET",
            owner_strategy_decision_sha256="1"*64, economic_evidence_sha256="2"*64,
            budget_source_sha256="3"*64, initial_budget_eur=800,
            effective_from_utc=(self.now-timedelta(minutes=2)).isoformat(),
            existing_positions_policy="APPROVED_EXIT_RULES_FROM_CUTOVER",
            exit_policy=dict(break_even_r=1, atr_period=14, momentum_period=12, momentum_band_atr=1,
                atr_multiples=dict(RISING=3,RANGE=2,FALLING=1), time_review_minutes=180,
                partial_r=2, partial_fraction=.25, min_partial_eur=5),
            stage2_policy=dict(max_price_over_trigger_pct=.5,max_position_loss_eur=5))
        self.inventory = dict(conflicts={}, acked_without_local=set(), pending_trade_event_ids=set(),
            positions={"existing":dict(fill={"known_at_utc":(self.now-timedelta(hours=1)).isoformat()},
                                       last_transition_at=self.now-timedelta(minutes=10),
                                       protection_policy_sha256="e"*64,stop=1.5)})
        self.params = dict(journal=self.state/"journal", ack_file=self.state/"ack.json")

    def payload(self, version=1, previous=None, contract=None):
        value = dict(kind="V3_PAPER_POSITION_PARAMETER_UPDATE_V1", version=version,
            previous_update_sha256=previous, release_id=self.release,
            release_commit=self.spec["repo_sha"], runtime_approval_sha256=self.approval,
            series_id=self.spec["series_id"], strategy_fingerprint_sha256=self.spec["strategy_sha256"],
            contract=contract)
        raw=json.dumps(value,sort_keys=True,separators=(",",":")).encode()
        encoded=self.base64.b64encode(raw).decode()
        digest=self.hashlib.sha256(raw).hexdigest()
        envelope=dict(kind="V3_PAPER_POSITION_PARAMETER_CMS_V1",payload_base64=encoded,
                      cms_base64="OFFLINE_FIXTURE_NO_AUTHORITY")
        (self.directory/f"{version:08d}.json").write_text(json.dumps(envelope))
        return encoded,digest

    def channel(self, pending=None, active=None):
        h=json.loads(self.head.read_bytes())
        return dict(kind="V3_PAPER_POSITION_PARAMETER_READBACK_V1",status="READY",
            release_id=self.release,version=h["version"],update_sha256=h["update_sha256"],
            accepted_at_utc=h["accepted_at_utc"],existing_policy_migrations=h["existing_policy_migrations"],
            head_sha256=self.hashlib.sha256(self.head.read_bytes()).hexdigest(),
            active_payload_base64=active,
            pending_payload_base64=pending[0] if pending else None,
            pending_update_sha256=pending[1] if pending else None)

    def select(self,channel,accept):
        with patch.object(native,"position_inventory",return_value=self.inventory):
            return native._runtime_position_parameter_selection(channel,spec=self.spec,params=self.params,
                packet={},approval_sha=self.approval,state=self.state,accept_pending=accept,now=self.now)

    def test_signed_parameters_activate_only_at_protection_boundary(self):
        pending=self.payload(contract=self.contract)
        self.assertEqual(self.select(self.channel(),False)["status"],"BASELINE")
        self.assertTrue(self.select(self.channel(pending),False)["hold_intake"])
        self.assertEqual(json.loads(self.head.read_bytes())["version"],0)
        selection=self.select(self.channel(pending),True)
        self.assertEqual(selection["status"],"ACTIVE")
        self.assertEqual(selection["version"],1)
        self.assertEqual(selection["contract"]["existing_policy_migrations"],{"existing":"e"*64})
        self.assertEqual(selection["contract"]["effective_from_utc"],self.now.isoformat())
        self.assertEqual(self.inventory["positions"]["existing"]["stop"],1.5)
        self.assertEqual(self.select(self.channel(active=pending[0]),False),selection)
        self.assertTrue((self.directory/"00000001.json").exists())
        disable=self.payload(2,pending[1],None)
        disabled=self.select(self.channel(disable,active=pending[0]),True)
        self.assertEqual(disabled["status"],"ACTIVE_PROTECTION_ONLY")
        self.assertTrue(disabled["hold_intake"])
        self.assertIsNone(disabled["contract"])
        self.assertTrue((self.directory/"00000001.json").exists())

    def test_same_series_successor_retains_active_channel_and_original_cutover(self):
        original = self.payload(contract=self.contract)
        accepted = self.select(self.channel(original),True)
        original_head = self.head.read_bytes()
        original_envelope = (self.directory/"00000001.json").read_bytes()
        origin = dict(release_id=self.release, release_commit=self.spec["repo_sha"],
                      runtime_approval_sha256=self.approval, series_id=self.spec["series_id"],
                      strategy_fingerprint_sha256=self.spec["strategy_sha256"])
        # A new parameter signed for the same original channel remains
        # pending until the successor's verified sweep boundary.
        pending = self.payload(2, original[1], self.contract)
        self.spec = {**self.spec, "repo_sha":"7"*40, "strategy_sha256":"8"*64}
        self.approval = "9"*64
        readback = {**self.channel(active=original[0]), "channel_binding":origin}
        restored = self.select(readback,False)
        self.assertEqual(restored["status"],"ACTIVE")
        self.assertEqual(restored["version"],1)
        self.assertEqual(restored["update_sha256"],original[1])
        self.assertEqual(restored["contract"]["effective_from_utc"],accepted["contract"]["effective_from_utc"])
        self.assertEqual(restored["contract"]["exit_policy"],accepted["contract"]["exit_policy"])
        self.assertEqual(restored["contract"]["strategy_fingerprint_sha256"],"8"*64)
        self.assertEqual(self.head.read_bytes(),original_head)
        self.assertEqual((self.directory/"00000001.json").read_bytes(),original_envelope)
        self.assertTrue(self.select({**readback,"channel_binding":{**origin,"series_id":"foreign"}},False)["hold_intake"])
        selected = self.select({**self.channel(pending,active=original[0]),"channel_binding":origin},True)
        self.assertEqual(selected["version"],2)
        self.assertEqual(json.loads(self.head.read_bytes())["runtime_approval_sha256"],origin["runtime_approval_sha256"])
        self.assertEqual((self.directory/"00000001.json").read_bytes(),original_envelope)

    def test_unknown_or_conflicting_parameter_evidence_holds_only_optional_policy(self):
        pending=self.payload(contract=self.contract)
        bad=self.channel(pending);bad["pending_update_sha256"]="9"*64
        self.assertTrue(self.select(bad,True)["hold_intake"])
        self.assertIsNone(self.select(None,True)["contract"])
        self.inventory["pending_trade_event_ids"]={"unacked"}
        self.assertTrue(self.select(self.channel(pending),True)["hold_intake"])
        self.inventory["pending_trade_event_ids"]=set()
        self.contract["existing_policy_migrations"]={"existing":"f"*64}
        conflict=self.payload(contract=self.contract)
        self.assertTrue(self.select(self.channel(conflict),True)["hold_intake"])
        self.assertEqual(json.loads(self.head.read_bytes())["version"],0)

    def test_exact_existing_validator_and_cutover_stage2_guard(self):
        pending=self.payload(contract=self.contract)
        result=native.validate_parameter_contract_readonly(self.directory/"00000001.json",
            pending[1],self.spec["series_id"],self.spec["strategy_sha256"],self.spec["repo_sha"],
            runtime_strategy_sha="e"*64)
        self.assertEqual(result["kind"],"V3_PAPER_POSITION_PARAMETER_CONTRACT_READONLY_PASS_V1")
        self.assertFalse(result["paper_authorized"])
        from paper_evaluator import v3_paper_position_protection_v1 as protection
        contract={**self.contract,"effective_from_utc":self.now.isoformat()}
        inv={"positions":{"at-cutover":{"fill":{"known_at_utc":self.now.isoformat()},
                                       "protection_policy_sha256":None,"trigger":2.0}}}
        exits,stages=protection.execution_policies(inv,contract,self.now.isoformat())
        self.assertIn("at-cutover",exits)
        self.assertEqual(stages,{})
