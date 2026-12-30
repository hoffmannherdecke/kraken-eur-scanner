"""Original V3 Paper one native-owner launcher: offline only, never Cloud/model."""

import contextlib
import ast
import hashlib
import io
import json
from datetime import datetime, timedelta, timezone
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from paper_evaluator import v3_paper_minipc_native_launcher_v1 as launcher


class CycleOriginalhostReadbackTests(unittest.TestCase):
    def test_only_live_readback_can_be_reused_and_age_never_renewed(self):
        start = datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc)
        now = [start]
        def observe():
            return {"observed_at_utc": now[0].isoformat()}
        with patch.object(launcher, "_originalhost_wall_clock_utc", side_effect=lambda: now[0]), \
             patch.object(launcher, "read_originalhost_readonly", side_effect=observe) as probe:
            cycle = launcher._CycleOriginalhostReadback()
            first = cycle.observe()
            now[0] += timedelta(seconds=59)
            self.assertIs(cycle.observe(), first)
            self.assertEqual(probe.call_count, 1)
            now[0] += timedelta(seconds=2)
            self.assertIsNot(cycle.observe(), first)
            self.assertEqual(probe.call_count, 2)
            self.assertFalse(cycle.fresh(first))
            self.assertFalse(cycle.fresh({"observed_at_utc": (now[0]+timedelta(seconds=1)).isoformat()}))
            self.assertFalse(cycle.fresh({"observed_at_utc": "invalid"}))
            cycle._authority = cycle.observe()
            cycle.invalidate()
            self.assertIsNone(cycle._authority)
            self.assertIsNot(cycle.observe(), first)
            self.assertEqual(probe.call_count, 3)
            other = launcher._CycleOriginalhostReadback()
            other.observe()
            self.assertEqual(probe.call_count, 4)
            self.assertEqual(cycle.native_reads, 3)
            self.assertEqual(other.native_reads, 1)


class MaintenanceRestartTests(unittest.TestCase):
    def test_restart_keeps_bounded_counters_and_valid_failure_site(self):
        site={"file":"capture.py","function":"assemble","line":432}
        record={"series_id":"same","release_repo_sha":"a"*40,"maintenance_events":[
            {"code":"FOLLOWUP_CANDIDATE_DEFERRED","category":"VALUEERROR","observations":181,"failure_site":site},
            {"code":"REPORT","category":"OSERROR","observations":7},
            {"code":"BAD_SITE","category":"VALUEERROR","observations":3,"failure_site":{"file":"../../secret","line":-1}},
            {"code":"INVALID","category":"INVALID","observations":1000001}]}
        recovered=launcher._restore_maintenance_events(json.loads(json.dumps(record)),"same","a"*40)
        self.assertEqual(recovered[("FOLLOWUP_CANDIDATE_DEFERRED","VALUEERROR")]["failure_site"],site)
        self.assertEqual(recovered[("FOLLOWUP_CANDIDATE_DEFERRED","VALUEERROR")]["observations"],181)
        self.assertEqual(recovered[("REPORT","OSERROR")]["observations"],7)
        self.assertNotIn("failure_site",recovered[("BAD_SITE","VALUEERROR")])
        self.assertNotIn(("INVALID","INVALID"),recovered)
        self.assertEqual(launcher._restore_maintenance_events(record,"other","a"*40),{})
        self.assertEqual(launcher._restore_maintenance_events(record,"same","b"*40),{})


class OptionalRetentionDispatchTests(unittest.TestCase):
    def test_retention_maintenance_runs_only_in_optional_worker(self):
        tree = ast.parse(Path(launcher.__file__).read_text(encoding="utf-8"))
        parents = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parents[child] = parent
        maintenance_calls = [node for node in ast.walk(tree)
                             if isinstance(node, ast.Call)
                             and isinstance(node.func, ast.Name)
                             and node.func.id == "_paper_original_inventory_maintenance"]
        self.assertEqual(len(maintenance_calls), 1)
        owner = parents[maintenance_calls[0]]
        while owner is not None and not isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = parents.get(owner)
        self.assertEqual(owner.name, "_paper_economics_aftercare")
        workers = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                   and isinstance(node.func, ast.Name) and node.func.id == "Thread"
                   and any(k.arg == "target" and isinstance(k.value, ast.Name)
                           and k.value.id == "_paper_economics_aftercare" for k in node.keywords)]
        self.assertEqual(len(workers), 1)
        kwargs = next(k.value for k in workers[0].keywords if k.arg == "kwargs")
        self.assertTrue({"run_retention", "run_economics"} <=
                        {key.value for key in kwargs.keys if isinstance(key, ast.Constant)})

    def test_catalog_priority_and_optional_archive_and_report_failure(self):
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture
        trace, status, retention = [], {}, {}
        class UnknownFixture(Exception):
            pass
        class Catalog:
            def build(self, **kwargs):
                trace.append("catalog")
        def unavailable_warm(*args, **kwargs):
            trace.append("warm")
            raise UnknownFixture()
        def unavailable_archive(**kwargs):
            trace.append("archive")
            raise UnknownFixture()
        def unavailable_report(sources):
            trace.append("report")
            raise UnknownFixture()
        with patch.object(capture, "original_capture_catalog", return_value=Catalog()), \
             patch.object(launcher, "_background_windows_priority"), \
             patch.object(launcher, "_paper_original_inventory_archive", side_effect=unavailable_warm), \
             patch.object(launcher, "_paper_original_inventory_maintenance", side_effect=unavailable_archive), \
             patch.object(launcher, "_paper_economics_mistral", side_effect=unavailable_report):
            launcher._paper_economics_aftercare(
                sources={}, spec={"series_id":"PAPER-V3-20261124T140152Z"},
                params={"capture_dir":Path("unused")}, state=Path("unused-state"),
                run_retention=True, run_economics=True, status=status,
                retention_status=retention)
        self.assertEqual(trace, ["catalog", "warm", "archive", "report"])
        self.assertEqual(status["status"], "UNAVAILABLE")
        self.assertEqual(retention["status"], "UNAVAILABLE")

    def test_missing_catalog_initialization_isolated_then_retried(self):
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture
        status, retention = {}, {}
        from unittest.mock import Mock
        catalog = Mock()
        with patch.object(capture, "original_capture_catalog", return_value=None), \
             patch.object(launcher, "_background_windows_priority"), \
             patch.object(launcher, "_paper_original_inventory_archive", side_effect=OSError()), \
             patch.object(capture, "enable_original_capture_catalog", side_effect=[RuntimeError(), catalog]) as enable, \
             patch.object(launcher, "_paper_original_inventory_maintenance", return_value={}) as maintain, \
             patch.object(launcher, "_paper_economics_mistral", side_effect=OSError()) as report:
            for _ in range(2):
                launcher._paper_economics_aftercare(sources={}, spec={"series_id": "PAPER-V3-20261124T140152Z"},
                    params={"capture_dir": Path("unused")}, run_retention=True,
                    status=status, retention_status=retention)
            self.assertEqual(enable.call_count, 2)
            self.assertEqual(maintain.call_count, 2)
            catalog.build.assert_called_once()
            self.assertEqual(report.call_count, 2)
            self.assertEqual(retention["status"], "COMPLETE")

    def test_resource_deferral_stops_remaining_bulk_then_retries(self):
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture
        from unittest.mock import Mock
        for failing in ("warm", "catalog", "report"):
            for error in (launcher._BackgroundResourceDeferred("pressure"), MemoryError("capacity")):
                with self.subTest(failing=failing, error=type(error).__name__):
                    trace = []
                    def phase(name, result=None):
                        def call(*args, **kwargs):
                            trace.append(name)
                            if name == failing and trace.count(name) == 1:
                                raise error
                            if name == "report":
                                raise RuntimeError("ordinary optional source failure")
                            return result
                        return call
                    catalog = Mock()
                    catalog.build.side_effect = phase("catalog")
                    with patch.object(capture, "original_capture_catalog", return_value=catalog), \
                         patch.object(launcher, "_background_windows_priority"), \
                         patch.object(launcher, "_paper_original_inventory_archive", side_effect=phase("warm", (Path("unused"), None))), \
                         patch.object(launcher, "_paper_economics_mistral", side_effect=phase("report")), \
                         patch.object(launcher, "_paper_original_inventory_maintenance", side_effect=phase("archive", {})):
                        status, retention = {}, {}
                        kwargs = dict(sources={}, spec={"series_id":"PAPER-V3-20261124T140152Z"},
                                      params={"capture_dir":Path("unused")}, run_retention=True,
                                      status=status, retention_status=retention)
                        launcher._paper_economics_aftercare(**kwargs)
                        expected = ["catalog", "warm", "archive", "report"]
                        self.assertEqual(trace, expected[:expected.index(failing)+1])
                        if failing == "report":
                            self.assertEqual(retention["status"], "COMPLETE")
                            self.assertEqual(status["failure_class"], type(error).__name__)
                        else:
                            self.assertEqual(retention["failure_class"], type(error).__name__)
                        self.assertGreater(retention["next_due_monotonic"], launcher.time.monotonic())
                        old_length = len(trace)
                        launcher._paper_economics_aftercare(**kwargs)
                        self.assertEqual(trace[old_length:], expected)
                        self.assertEqual(retention["status"], "COMPLETE")

    def test_urgent_retention_preempts_optional_report_without_restarting_core(self):
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture
        from unittest.mock import Mock
        status={"status":"RUNNING"}; retention={}; urgent=[False]; trace=[]
        def maintain(**kwargs):
            trace.append("retention")
            urgent[0]=True
            return {"retired_files":2}
        report=Mock(side_effect=AssertionError("optional report may not run under urgent pressure"))
        with patch.object(capture,"original_capture_catalog",return_value=Mock()), \
             patch.object(launcher,"_background_windows_priority"), \
             patch.object(launcher,"_paper_original_inventory_archive",return_value=(Path("unused"),None)), \
             patch.object(launcher,"_paper_original_inventory_maintenance",side_effect=maintain), \
             patch.object(launcher,"_paper_economics_mistral",report):
            launcher._paper_economics_aftercare(sources={},spec={"series_id":"PAPER-V3-20261124T140152Z"},
                params={"capture_dir":Path("unused")},status=status,retention_status=retention,
                run_retention=True,retention_requested=lambda:urgent[0])
        self.assertEqual(trace,["retention"])
        report.assert_not_called()
        self.assertEqual(status["status"],"DEFERRED")
        self.assertEqual(retention["status"],"COMPLETE")
        self.assertEqual(retention["last_retired_files"],2)

    def test_retention_only_worker_does_not_run_full_economic_aftercare(self):
        retention_status = {}
        with patch.object(launcher, "_background_windows_priority"), \
             patch.object(launcher, "_paper_original_inventory_archive", side_effect=OSError()), \
             patch.object(launcher, "_paper_original_inventory_maintenance",
                          return_value={"retired_files": 3}) as maintain:
            launcher._paper_economics_aftercare(
                sources={}, spec={"series_id":"PAPER-V3-20261124T140152Z"},
                params={}, state=Path("unused-state"), run_retention=True,
                run_economics=False, retention_status=retention_status)
        maintain.assert_called_once()
        self.assertEqual(retention_status["status"], "COMPLETE")
        self.assertEqual(retention_status["last_retired_files"], 3)
        self.assertGreater(retention_status["next_due_monotonic"], 0)


class PurchasedFollowupRotationTests(unittest.TestCase):
    def test_pr898_realistic_backlog_priority_and_fair_rotation(self):
        buys={f"buy-{i:02}" for i in range(18)}
        others={f"other-{i:03}" for i in range(373)}
        eligible=buys|others
        checked={}
        resume=None
        turn=False
        streak=0
        processed=set()
        for step in range(1,81):
            cid,turn,streak=launcher._select_followup_candidate(eligible,buys,checked,resume,turn,streak)
            checked[cid]=step
            if cid in buys:
                # The actual horizon is finalized and drops out of due priority.
                buys.remove(cid)
                eligible.remove(cid)
                processed.add(cid)
            else:
                processed.add(cid)
            if eligible-buys:
                self.assertLessEqual(streak,3)
        self.assertEqual(len([cid for cid in processed if cid.startswith("buy-")]),18)
        self.assertGreaterEqual(len([cid for cid in processed if cid.startswith("other-")]),20)


class HistoricalAftercareRestartTests(unittest.TestCase):
    def test_continuous_authority_does_not_depend_on_any_historical_state(self):
        reports = [{}, {"old_lifecycle_task_running": False, "old_cloudsync_task_running": False}]
        for state in ("READY", "HISTORICAL_DELAY", "RESTART_WAIT", "RESTART_EVIDENCE_EXPIRED",
                      "HEARTBEAT_WAIT", "UNKNOWN", "IDENTITY_HOLD", "TASK_STATE_HOLD", "TIME_HOLD"):
            reports.append({"old_lifecycle_task_running": False, "old_cloudsync_task_running": False,
                            "historical_aftercare_restart": {"lifecycle": state, "cloudsync": "UNKNOWN"}})
        for report in reports:
            with self.subTest(report=report):
                self.assertTrue(launcher._historical_aftercare_admissible(report, True))
                self.assertFalse(launcher._historical_aftercare_admissible(report, False))
        self.assertTrue(launcher._historical_aftercare_admissible(
            {"old_lifecycle_task_running": True, "old_cloudsync_task_running": True}, False))


class SharedCloudClockGuardTests(unittest.TestCase):
    """Deterministic clock-only regressions; no network, task or journal writes."""

    def setUp(self):
        from paper_evaluator import v3_paper_minipc_selective_tick_v1 as tick
        self.tick = tick
        self.base = datetime(2026, 12, 1, 19, 53, 14, tzinfo=timezone.utc)
        self.elapsed = 0.0
        self.sid = "PAPER-V3-20261124T140152Z"
        self.repo, self.bundle, self.strategy = "a"*40, "b"*64, "c"*64
        self.row = {"series_id": self.sid, "status": "active",
                    "strategy_revision": tick.REVISION,
                    "config": {"series_id": self.sid,
                               "strategy_revision": tick.REVISION,
                               "release_repo_sha": self.repo,
                               "runtime_bundle_fingerprint_sha256": self.bundle,
                               "strategy_fingerprint_sha256": self.strategy,
                               "paper_only": True, "real_money_actions_enabled": False,
                               "automatic_activation_allowed": False,
                               "physical_v2r4_writer_fence_verified": True,
                               "supervisor_old_intake_rearm_blocked": True,
                               "old_followup_owner_preserved": True,
                               "independent_six_e2e_proofs_verified": True}}

    def advance(self, seconds):
        self.elapsed += seconds

    def invoke(self, lead, clock=None):
        self.row["observed_at_utc"] = (self.base+timedelta(seconds=lead)).isoformat()
        with patch.object(self.tick.time, "monotonic", side_effect=lambda: self.elapsed), \
             patch.object(self.tick.time, "sleep", side_effect=self.advance):
            return self.tick._require_released_paper_cloud(
                series_id=self.sid, expected_repo_sha=self.repo,
                expected_bundle_sha256=self.bundle,
                expected_strategy_sha256=self.strategy,
                read_active_series=lambda sid: self.row,
                clock_now=clock or (lambda: (self.base+timedelta(seconds=self.elapsed)).isoformat()))

    def test_submillisecond_future_converges_on_actual_clock(self):
        self.assertIs(self.invoke(0.000374), self.row)
        self.assertGreaterEqual(self.elapsed, 0.000374)

    def test_bounded_wait_handles_larger_future_skew(self):
        self.assertIs(self.invoke(14.5), self.row)
        self.assertLessEqual(self.elapsed, 15)

    def test_future_outside_inline_wait_defers_but_never_authorizes(self):
        with self.assertRaises(self.tick.CloudReleaseClockDeferred) as caught:
            self.invoke(60)
        self.assertEqual(caught.exception.detail["condition"],
                         "CLOUD_TIMESTAMP_FUTURE_RECHECK_REQUIRED")
        self.assertTrue(caught.exception.detail["retryable"])

    def test_excessive_future_stays_hard_hold(self):
        with self.assertRaises(self.tick.CloudReleaseGuardError) as caught:
            self.invoke(60.001)
        self.assertEqual(caught.exception.detail["condition"],
                         "CLOUD_TIMESTAMP_FUTURE_OUTSIDE_RECOVERY")

    def test_freshness_boundary_unchanged(self):
        self.assertIs(self.invoke(-90), self.row)
        with self.assertRaises(self.tick.CloudReleaseGuardError) as caught:
            self.invoke(-90.000001)
        self.assertEqual(caught.exception.detail["condition"], "CLOUD_TIMESTAMP_STALE")

    def test_foreign_or_unsafe_identity_never_clock_deferred(self):
        for field, value, code in (
                ("release_repo_sha", "f"*40, "REPO_SHA_MISMATCH"),
                ("real_money_actions_enabled", True, "REAL_MONEY_FORBIDDEN"),
                ("paper_only", 1, "PAPER_ONLY_REQUIRED")):
            with self.subTest(field=field):
                old = self.row["config"][field]
                self.row["config"][field] = value
                try:
                    with self.assertRaises(self.tick.CloudReleaseGuardError) as caught:
                        self.invoke(1)
                    self.assertEqual(caught.exception.detail["condition"], code)
                    self.assertEqual(self.elapsed, 0)
                finally:
                    self.row["config"][field] = old

    def test_frozen_host_clock_cannot_exhaust_monotonic_wait(self):
        with self.assertRaises(self.tick.CloudReleaseClockDeferred):
            self.invoke(1, clock=lambda: self.base.isoformat())
        self.assertLessEqual(self.elapsed, 15)

    def test_host_authority_recheck_failure_is_not_swallowed(self):
        def clock():
            if self.elapsed:
                raise self.tick.CloudReleaseClockDeferred(
                    "ORIGINALHOST_TIMESTAMP_STALE_RECHECK_REQUIRED")
            return self.base.isoformat()
        with self.assertRaises(self.tick.CloudReleaseClockDeferred) as caught:
            self.invoke(1, clock=clock)
        self.assertEqual(caught.exception.detail["condition"],
                         "ORIGINALHOST_TIMESTAMP_STALE_RECHECK_REQUIRED")


class SingleNativeOwnerLauncherTests(unittest.TestCase):
    SID = "PAPER-V3-20261017T170000Z"

    def setUp(self):
        # Pin the actual-wall-clock provider only in offline unit tests.
        clock = patch.object(
            launcher, "_originalhost_wall_clock_utc",
            return_value=datetime(2026, 10, 19, 14, 0, 25, tzinfo=timezone.utc))
        clock.start()
        self.addCleanup(clock.stop)
        # The original Windows PowerShell probe must be a child of the
        # launcher process whose PID appears in the offline CIM fixture.
        # These mocked PIDs are NEVER host attestation.
        native_pid = patch.object(launcher.os, "getpid", return_value=21704)
        native_pid.start()
        self.addCleanup(native_pid.stop)
        binding = patch.object(launcher, "_COMPILED_RUNTIME_BINDING",
            (self.BUNDLE, self.STRATEGY, self.REPO, self.SID))
        binding.start()
        self.addCleanup(binding.stop)

    REPO = "a" * 40
    BUNDLE = "b" * 64
    STRATEGY = "c" * 64

    def roots(self, root):
        r = Path(root)
        journal = r / "journal"
        capture = r / "capture"
        budget = r / "budget"
        ackdir = r / "ack"
        for p in (journal, capture, budget, ackdir):
            p.mkdir()
        return journal, capture, budget, ackdir / "v3.json"

    def common(self, root):
        journal, capture, budget, ack = self.roots(root)
        return dict(
            series_id=self.SID, repo_sha=self.REPO,
            bundle_sha256=self.BUNDLE, strategy_sha256=self.STRATEGY,
            journal=journal, capture_dir=capture,
            model_reservations=budget, ack_file=ack,
            read_active_series=lambda _: self.fail(
                "Offline dispatcher must not query Cloud before locked worker"))

    @staticmethod
    def correlated_originalhost(timestamp="2026-10-19T14:00:10Z", **overrides):
        # Offline fixture ONLY: no actual Windows/SYSTEM/loaded PID evidence.
        local_sha = hashlib.sha256(Path(launcher.__file__).read_bytes()).hexdigest()
        report = {
            "status": "ORIGINALHOST_INVENTORY_ONLY_NO_RELEASE",
            "native_task_state": "Running",
            "native_task_uses_old_readonly_launcher": False,
            "native_python_parent_process_observed": True,
            "native_python_parent_matches_task_action_hint": True,
            "native_python_parent_pid": 21704,
            "native_python_parent_started_at_utc": "2026-10-19T13:40:00Z",
            "native_powershell_process_token_is_system": True,
            "native_task_action_sha256": "a" * 64,
            "native_task_launcher_file_sha256": local_sha,
            "observed_at_utc": timestamp,
        }
        report.update(overrides)
        return report

    def test_read_only_cli_discloses_gaps_without_start_or_cloud(self):
        buf = io.StringIO()
        with patch("sys.argv", ["launcher", "--read-only"]):
            with contextlib.redirect_stdout(buf):
                self.assertEqual(launcher.main(), 0)
        out = json.loads(buf.getvalue())
        self.assertEqual(out["status"], "SOURCE_DISPATCH_READY_RUNTIME_NOT_AUTHORIZED")
        self.assertEqual(out["phases"], list(launcher.PHASES))
        for key in ("native_windows_task_installed",
                    "originalhost_source_pins_verified",
                    "independent_six_e2e_proofs_verified",
                    "cloud_cas_performed", "v3_paper_activated",
                    "task_changes", "orders", "real_money_actions"):
            self.assertFalse(out[key])
        self.assertEqual(out["model_http_calls"], 0)
        for args in (["launcher"], ["launcher", "--execute"],
                     ["launcher", "--activate"]):
            with self.subTest(args=args):
                with patch("sys.argv", args), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as err:
                        launcher.main()
                    self.assertEqual(err.exception.code, 2)


    def test_one_shot_readonly_source_acceptance_reuses_exact_stage_pins(self):
        # A checked SHA is only an observed staged FILE identity, not a
        # physical loaded-module/OS-owner/E2E/Cloud CAS release credential.
        host = self.correlated_originalhost()
        with patch.object(launcher, "_require_staged_v3_source_manifest") as stage, patch.object(
                launcher, "read_originalhost_readonly", return_value=host
                ) as original, patch.object(
                launcher, "read_active_paper_series") as cloud, patch.object(
                launcher, "dispatch_one_owned_paper_phase") as worker:
            out = launcher.preflight_native_windows_one_shot(
                expected_repo_sha=self.REPO)
            stage.assert_called_once_with(repo_sha=self.REPO)
            original.assert_called_once_with()
            self.assertTrue(out["staged_source_manifest_sha256_rechecked_read_only"])
            self.assertTrue(out["staged_source_sha_is_only_local_source_identity"])
            self.assertFalse(out["actual_loaded_python_bytecode_independently_verified"])
            self.assertFalse(out["v3_paper_activated"])
            self.assertEqual(out["model_http_calls"], 0)
            cloud.assert_not_called()
            worker.assert_not_called()

    def test_one_shot_source_preflight_blocks_bad_pins_before_any_host_probe(self):
        with patch.object(launcher, "_require_staged_v3_source_manifest",
                          side_effect=ValueError("native staged source byte drift")), patch.object(
                launcher, "read_originalhost_readonly") as original, patch.object(
                launcher, "read_active_paper_series") as cloud, patch.object(
                launcher, "dispatch_one_owned_paper_phase") as worker:
            with self.assertRaisesRegex(ValueError, "byte drift"):
                launcher.preflight_native_windows_one_shot(
                    expected_repo_sha=self.REPO)
            original.assert_not_called()
            cloud.assert_not_called()
            worker.assert_not_called()

    def test_native_source_readonly_cli_rejects_other_modes_and_no_worker(self):
        for args in (["launcher", "--read-only", "--expected-source-sha", self.REPO],
                     ["launcher", "--originalhost-readonly",
                      "--expected-source-sha", self.REPO]):
            with self.subTest(args=args), patch("sys.argv", args):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as exc:
                        launcher.main()
                self.assertEqual(exc.exception.code, 2)
        with patch("sys.argv", ["launcher", "--one-shot-preflight",
                                "--expected-source-sha", self.REPO]), patch.object(
                launcher, "_require_staged_v3_source_manifest") as stage, patch.object(
                launcher, "read_originalhost_readonly",
                return_value=self.correlated_originalhost()), patch.object(
                launcher, "dispatch_one_owned_paper_phase") as worker:
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                self.assertEqual(launcher.main(), 0)
            out = json.loads(buffer.getvalue())
            self.assertTrue(out["staged_source_manifest_sha256_rechecked_read_only"])
            self.assertFalse(out["independent_task_pid_and_source_ack"])
            self.assertFalse(out["six_real_technical_e2e_proofs_accepted"])
            self.assertFalse(out["actual_v3_cloud_cas_committed"])
            stage.assert_called_once_with(repo_sha=self.REPO)
            worker.assert_not_called()

    def test_real_windows_one_shot_preflight_is_diagnostic_not_live(self):
        original = {
            "kind": "V3_NATIVE_ORIGINALHOST_DIAGNOSTIC_HANDOFF_V1",
            "status": "ORIGINALHOST_INVENTORY_ONLY_NO_RELEASE",
            "native_task_state": "Disabled",
            "paper_activated": False,
        }
        with patch.object(launcher, "read_originalhost_readonly",
                          return_value=original) as inventory, patch.object(
                          launcher, "dispatch_one_owned_paper_phase") as worker, patch.object(
                          launcher, "read_active_paper_series") as cloud:
            buf = io.StringIO()
            with patch("sys.argv", ["launcher", "--one-shot-preflight"]):
                with contextlib.redirect_stdout(buf):
                    self.assertEqual(launcher.main(), 0)
            result = json.loads(buf.getvalue())
            inventory.assert_called_once_with()
            worker.assert_not_called()
            cloud.assert_not_called()
        self.assertEqual(result["kind"], "V3_NATIVE_WINDOWS_ONE_SHOT_PREFLIGHT_V1")
        self.assertEqual(result["status"],
                         "BLOCKED_PENDING_MAINTENANCE_AND_ORIGINAL_RELEASE")
        self.assertEqual(result["diagnostic"], original)
        self.assertEqual(result["phase_names"], list(launcher.PHASES))
        self.assertEqual(result["existing_native_release_entrypoint"],
                         "dispatch_after_originalhost_and_cloud_readback")
        for flag in ("premaintenance_activation_allowed",
                     "independent_task_pid_and_source_ack",
                     "six_real_technical_e2e_proofs_accepted",
                     "physical_maintenance_and_script_ack_accepted",
                     "actual_v3_cloud_cas_committed",
                     "one_shot_worker_invoked", "windows_task_changes",
                     "v2r4_changed", "v3_paper_activated", "orders",
                     "real_money_actions"):
            self.assertIs(result[flag], False, flag)
        self.assertEqual(result["model_http_calls"], 0)
        self.assertEqual(result["cloud_writes"], 0)

    def test_one_shot_preflight_joins_exact_originalhost_and_relay_without_release(self):
        series = "PAPER-V3-20261020T090000Z"
        report = self.correlated_originalhost()
        reply = {"series_id": series, "status": "active",
                 "strategy_revision": launcher.REVISION,
                 "observed_at_utc": "2026-10-19T14:00:20Z",
                 "config": {"untrusted_secret": "NEVER_DISCLOSE"}}
        token = "ONLY_FOR_LOCAL_OFFLINE_RELAY_TEST_NOT_REAL"
        with patch.dict(launcher.os.environ, {"V3_PAPER_RELAY_TOKEN": token}), patch.object(
                launcher, "read_originalhost_readonly", return_value=report) as host, patch.object(
                launcher, "read_active_paper_series", return_value=reply) as cloud, patch.object(
                launcher, "dispatch_one_owned_paper_phase") as worker:
            buf = io.StringIO()
            with patch("sys.argv", ["launcher", "--one-shot-preflight",
                                   "--proposed-v3-series", series]), contextlib.redirect_stdout(buf):
                self.assertEqual(launcher.main(), 0)
            host.assert_called_once_with()
            cloud.assert_called_once_with(series_id=series, token=token)
            worker.assert_not_called()
        text = buf.getvalue()
        self.assertNotIn(token, text)
        self.assertNotIn("NEVER_DISCLOSE", text)
        result = json.loads(text)
        self.assertTrue(result["cloud_readback_requested"])
        self.assertTrue(result["originalhost_task_process_source_correlated_read_only"])
        self.assertEqual(result["diagnostic"], report)
        self.assertEqual(result["cloud_readonly_observation"]["series_id"], series)
        self.assertTrue(result["cloud_readonly_observation"]["temporal_pair_checked_read_only"])
        self.assertFalse(result["cloud_readonly_observation"]["cloud_cas_independently_proven"])
        self.assertEqual(result["status"],
                         "BLOCKED_PENDING_MAINTENANCE_AND_ORIGINAL_RELEASE")
        self.assertFalse(result["one_shot_worker_invoked"])
        self.assertFalse(result["v3_paper_activated"])
        self.assertFalse(result["actual_v3_cloud_cas_committed"])
        self.assertEqual(result["model_http_calls"], 0)
        self.assertEqual(result["cloud_writes"], 0)

    def test_proposed_series_wrong_or_missing_relay_token_blocks_every_worker(self):
        valid = "PAPER-V3-20261020T090000Z"
        with patch.object(launcher, "read_originalhost_readonly",
                          return_value=self.correlated_originalhost()) as host, patch.object(
                          launcher, "read_active_paper_series") as relay, patch.object(
                          launcher, "dispatch_one_owned_paper_phase") as worker, patch.dict(
                          launcher.os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "exact non-CANARY"):
                launcher.preflight_native_windows_one_shot(proposed_v3_series="CANARY")
            host.assert_not_called()
            with self.assertRaisesRegex(ValueError, "credential unavailable"):
                launcher.preflight_native_windows_one_shot(proposed_v3_series=valid)
            relay.assert_not_called()
            worker.assert_not_called()


    def test_one_shot_rejects_stale_or_future_host_before_cloud_request(self):
        series = "PAPER-V3-20261020T090000Z"
        for observed in ("2026-10-19T13:56:00Z",
                         "2026-10-19T14:00:50Z",
                         "2026-10-19T14:00:10",
                         "not-a-timestamp", None):
            with self.subTest(observed=observed), patch.object(
                    launcher, "read_originalhost_readonly",
                    return_value=self.correlated_originalhost(observed)), patch.object(
                    launcher, "read_active_paper_series") as relay, patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                with self.assertRaises(ValueError):
                    launcher.preflight_native_windows_one_shot(
                        proposed_v3_series=series)
                relay.assert_not_called()
                worker.assert_not_called()

    def test_one_shot_cloud_timestamp_denied_when_stale_naive_or_future(self):
        series = "PAPER-V3-20261020T090000Z"
        valid_host = self.correlated_originalhost()
        for observed in ("2026-10-19T13:56:00Z",
                         "2026-10-19T14:00:50Z",
                         "2026-10-19T14:00:10",
                         "garbled"):
            cloud = {"series_id": series, "status": "active",
                     "strategy_revision": launcher.REVISION,
                     "observed_at_utc": observed}
            with self.subTest(observed=observed), patch.dict(
                    launcher.os.environ, {"V3_PAPER_RELAY_TOKEN": "R"*32}), patch.object(
                    launcher, "read_originalhost_readonly",
                    return_value=valid_host), patch.object(
                    launcher, "read_active_paper_series", return_value=cloud), patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                with self.assertRaises(ValueError):
                    launcher.preflight_native_windows_one_shot(
                        proposed_v3_series=series)
                worker.assert_not_called()

    def test_one_shot_rejects_two_individually_fresh_but_uncorrelated_clocks(self):
        # Each sample is less than 180s old at the fixed test clock,
        # but separated by 184s; a coincidental match cannot become an ACK.
        series = "PAPER-V3-20261020T090000Z"
        host = self.correlated_originalhost("2026-10-19T13:57:26Z")
        reply = {"series_id": series, "status": "active",
                 "strategy_revision": launcher.REVISION,
                 "observed_at_utc": "2026-10-19T14:00:30Z"}
        with patch.dict(launcher.os.environ, {"V3_PAPER_RELAY_TOKEN": "R"*32}), patch.object(
                launcher, "read_originalhost_readonly", return_value=host), patch.object(
                launcher, "read_active_paper_series", return_value=reply) as relay, patch.object(
                launcher, "dispatch_one_owned_paper_phase") as worker:
            with self.assertRaisesRegex(ValueError, "do not correlate"):
                launcher.preflight_native_windows_one_shot(
                    proposed_v3_series=series)
            relay.assert_called_once()
            worker.assert_not_called()

    def test_slow_cloud_relay_cannot_reuse_host_snapshot_that_aged_out(self):
        # At entry the host report is only 15 seconds old. During the
        # authenticated relay call real time advances; the Cloud result
        # and the host are mutually within 180s, and Cloud is still fresh,
        # but the HOST is now 190s old. PR467's pre-relay-only host check
        # must not incorrectly accept this as a current paired observation.
        series = "PAPER-V3-20261020T090000Z"
        report = self.correlated_originalhost()
        reply = {"series_id": series, "status": "active",
                 "strategy_revision": launcher.REVISION,
                 "observed_at_utc": "2026-10-19T14:01:30Z"}
        before = datetime(2026, 10, 19, 14, 0, 25, tzinfo=timezone.utc)
        after = datetime(2026, 10, 19, 14, 3, 20, tzinfo=timezone.utc)
        with patch.dict(launcher.os.environ, {"V3_PAPER_RELAY_TOKEN": "R"*32}), patch.object(
                launcher, "read_originalhost_readonly", return_value=report), patch.object(
                launcher, "read_active_paper_series", return_value=reply) as cloud, patch.object(
                launcher, "_originalhost_wall_clock_utc",
                side_effect=[before, after]) as clock, patch.object(
                launcher, "dispatch_one_owned_paper_phase") as worker:
            with self.assertRaisesRegex(ValueError, "originalhost post-relay"):
                launcher.preflight_native_windows_one_shot(
                    proposed_v3_series=series)
            cloud.assert_called_once_with(series_id=series, token="R"*32)
            self.assertEqual(clock.call_count, 2)
            worker.assert_not_called()

    def test_paired_cloud_preflight_requires_running_real_task_source_hints(self):
        series = "PAPER-V3-20261020T090000Z"
        invalid = (
            {"native_task_state": "Disabled"},
            {"native_task_uses_old_readonly_launcher": True},
            {"native_python_parent_process_observed": False},
            {"native_python_parent_matches_task_action_hint": False},
            {"native_powershell_process_token_is_system": False},
            {"native_powershell_process_token_is_system": 1},
            {"native_task_action_sha256": None},
            {"native_task_action_sha256": "f" * 63},
            {"native_task_launcher_file_sha256": "b" * 64},
            {"status": "RELEASE_APPROVED"},
        )
        for fields in invalid:
            with self.subTest(fields=fields), patch.dict(
                    launcher.os.environ, {"V3_PAPER_RELAY_TOKEN": "R"*32}), patch.object(
                    launcher, "read_originalhost_readonly",
                    return_value=self.correlated_originalhost(**fields)), patch.object(
                    launcher, "read_active_paper_series") as cloud, patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                with self.assertRaisesRegex(ValueError, "Task/PID/source"):
                    launcher.preflight_native_windows_one_shot(
                        proposed_v3_series=series)
                cloud.assert_not_called()
                worker.assert_not_called()

    def test_native_windows_binding_uses_one_actual_imported_core_source_root(self):
        # Positive source-only observation, NOT external loaded-bytecode proof.
        launcher._require_one_loaded_release_module_root()

    def test_native_windows_binding_blocks_mixed_imported_module_origins(self):
        actual = launcher.sys.modules["paper_evaluator.v3_paper_minipc_selective_tick_v1"]
        origin = actual.__spec__.origin
        for modpath, modorigin in (
                (str(Path(origin).with_name("incorrect_checkout.py")), origin),
                (actual.__file__, str(Path(origin).with_name("wrong_import_spec.py")))):
            with self.subTest(path=modpath, origin=modorigin), patch.object(
                    launcher.sys, "platform", "win32"), patch.object(
                    actual, "__file__", modpath), patch.object(
                    actual.__spec__, "origin", modorigin), patch.object(
                    launcher, "read_originalhost_readonly") as inspector, patch.object(
                    launcher, "dispatch_after_originalhost_and_cloud_readback") as owner:
                with self.assertRaisesRegex(ValueError, "mixed-vintage"):
                    launcher.dispatch_from_original_windows_one_shot(
                        originalhost_release_readback=lambda: {},
                        phase="FOLLOWUP_6H24H72H", series_id=self.SID)
                inspector.assert_not_called()
                owner.assert_not_called()

    def test_native_windows_binding_blocks_missing_core_module_source(self):
        name = "tools.v3_experimental_paper_technical_gate"
        original = launcher.sys.modules[name]
        with patch.object(launcher.sys, "platform", "win32"), patch.dict(
                launcher.sys.modules, {name: None}), patch.object(
                launcher, "read_originalhost_readonly") as inspector, patch.object(
                launcher, "dispatch_after_originalhost_and_cloud_readback") as owner:
            with self.assertRaisesRegex(ValueError, "source unavailable"):
                launcher.dispatch_from_original_windows_one_shot(
                    originalhost_release_readback=lambda: {},
                    phase="FOLLOWUP_6H24H72H", series_id=self.SID)
            inspector.assert_not_called()
            owner.assert_not_called()
        self.assertIs(launcher.sys.modules[name], original)

    def test_native_windows_phase_binding_stops_before_inspector_without_real_owner(self):
        with patch.object(launcher.sys, "platform", "win32"), patch.object(
                launcher, "read_originalhost_readonly") as inspector, patch.object(
                launcher, "dispatch_after_originalhost_and_cloud_readback") as owner:
            with self.assertRaisesRegex(ValueError, "owner unavailable"):
                launcher.dispatch_from_original_windows_one_shot(
                    originalhost_release_readback=None)
            inspector.assert_not_called()
            owner.assert_not_called()
        with patch.object(launcher.sys, "platform", "linux"), patch.object(
                launcher, "read_originalhost_readonly") as inspector:
            with self.assertRaisesRegex(ValueError, "original Windows host"):
                launcher.dispatch_from_original_windows_one_shot(
                    originalhost_release_readback=lambda: {})
            inspector.assert_not_called()

    def test_native_windows_phase_binding_rejects_old_task_and_false_owner(self):
        with patch.object(launcher.sys, "platform", "win32"), patch.object(
                launcher, "read_originalhost_readonly",
                return_value=self.correlated_originalhost(
                    native_task_state="Disabled")) as inspector, patch.object(
                launcher, "dispatch_after_originalhost_and_cloud_readback") as owner:
            with self.assertRaisesRegex(ValueError, "Task/PID/source"):
                launcher.dispatch_from_original_windows_one_shot(
                    originalhost_release_readback=lambda: {
                        "six_external_original_e2e_proofs_approved": True},
                    phase="FOLLOWUP_6H24H72H", series_id=self.SID)
            inspector.assert_called_once()
            owner.assert_not_called()

    def test_native_windows_phase_binding_reuses_exact_original_dispatcher(self):
        # An offline mock of a real release owner is NOT a physical E2E proof.
        # Two offline synthetic observations only: not physical attestation.
        host = self.correlated_originalhost()
        external = {
            "observed_at_utc": "2026-10-19T14:00:16Z",
            "native_task_action_sha256": host["native_task_action_sha256"],
            "native_task_launcher_file_sha256":
                host["native_task_launcher_file_sha256"],
            "native_python_parent_pid": host["native_python_parent_pid"],
            "native_python_parent_started_at_utc":
                host["native_python_parent_started_at_utc"],
        }
        calls = []
        def physical_provider():
            calls.append(1)
            return dict(external)
        def delegated(**kwargs):
            # The one original dispatcher obtains the same independent
            # release-owner callback, not the unauthoritative host inventory.
            got = kwargs["originalhost_readback"]()
            self.assertEqual(got, external)
            return {"status": "OFFLINE_DELEGATED_NO_WORKER"}
        with patch.object(launcher.sys, "platform", "win32"), patch.object(
                launcher, "read_originalhost_readonly",
                return_value=host) as inspector, patch.object(
                launcher, "_require_staged_v3_source_manifest") as stage_pin, patch.object(
                launcher, "dispatch_after_originalhost_and_cloud_readback",
                side_effect=delegated) as owner, patch.object(
                launcher, "dispatch_one_owned_paper_phase") as worker:
            result=launcher.dispatch_from_original_windows_one_shot(
                originalhost_release_readback=physical_provider,
                release_root=Path("offline-only"), release_packet={},
                original_cloud_relay_token="OFFLINE_TOKEN_NO_NETWORK_123456",
                phase="FOLLOWUP_6H24H72H", series_id=self.SID,
                repo_sha=self.REPO)
            self.assertEqual(result["status"], "OFFLINE_DELEGATED_NO_WORKER")
            stage_pin.assert_called_once_with(repo_sha=self.REPO)
            inspector.assert_called_once_with()
            owner.assert_called_once()
            params=owner.call_args.kwargs
            self.assertTrue(callable(params["originalhost_readback"]))
            self.assertEqual(params["phase"], "FOLLOWUP_6H24H72H")
            self.assertEqual(params["series_id"], self.SID)
            self.assertEqual(calls, [1])
            worker.assert_not_called()

    def test_native_windows_process_cannot_borrow_another_valid_task_parent(self):
        # Both source fingerprints, Task state, inspected SYSTEM parent and
        # external release-owner callback could look valid for DIFFERENT
        # Python process 21704. Our actual native launcher is PID 21705.
        # The original host PowerShell child is not its own child, so refuse
        # the attempt before independent owner/Cloud or any Paper worker.
        host = self.correlated_originalhost()
        with patch.object(launcher.sys, "platform", "win32"), patch.object(
                launcher.os, "getpid", return_value=21705), patch.object(
                launcher, "read_originalhost_readonly",
                return_value=host) as inspector, patch.object(
                launcher, "dispatch_after_originalhost_and_cloud_readback"
                ) as dispatcher, patch.object(
                launcher, "dispatch_one_owned_paper_phase") as worker:
            with self.assertRaisesRegex(ValueError,
                                        "inspector parent is not invoking Python"):
                launcher.dispatch_from_original_windows_one_shot(
                    originalhost_release_readback=lambda:
                        self.fail("wrong OS parent may not request owner receipt"),
                    release_root=Path("offline-only"),
                    phase="FOLLOWUP_6H24H72H", series_id=self.SID)
            inspector.assert_called_once()
            dispatcher.assert_not_called()
            worker.assert_not_called()

    def test_native_windows_release_must_match_original_task_and_launcher_hashes(self):
        host = self.correlated_originalhost()
        expected = dict(
            observed_at_utc="2026-10-19T14:00:16Z",
            native_task_action_sha256=host["native_task_action_sha256"],
            native_task_launcher_file_sha256=host["native_task_launcher_file_sha256"],
            native_python_parent_pid=host["native_python_parent_pid"],
            native_python_parent_started_at_utc=host["native_python_parent_started_at_utc"])
        changes = (
            {"native_task_action_sha256": "d"*64},
            {"native_task_launcher_file_sha256": "e"*64},
            {"native_task_action_sha256": None},
            {"native_task_launcher_file_sha256": "BAD"},
        )
        for change in changes:
            external = dict(expected, **change)
            with self.subTest(change=change), patch.object(
                    launcher.sys, "platform", "win32"), patch.object(
                    launcher, "read_originalhost_readonly",
                    return_value=host), patch.object(
                    launcher, "dispatch_after_originalhost_and_cloud_readback"
                    ) as dispatcher, patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                def evaluate_adapter(**kwargs):
                    return kwargs["originalhost_readback"]()
                dispatcher.side_effect = evaluate_adapter
                with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
                    launcher.dispatch_from_original_windows_one_shot(
                        originalhost_release_readback=lambda: external,
                        phase="FOLLOWUP_6H24H72H", series_id=self.SID)
                dispatcher.assert_called_once()
                worker.assert_not_called()

    def test_native_windows_release_requires_fresh_independent_pair(self):
        host = self.correlated_originalhost()
        aligned = dict(
            native_task_action_sha256=host["native_task_action_sha256"],
            native_task_launcher_file_sha256=host["native_task_launcher_file_sha256"],
            native_python_parent_pid=host["native_python_parent_pid"],
            native_python_parent_started_at_utc=host["native_python_parent_started_at_utc"])
        for obs in ("2026-10-19T14:02:00Z", None, "bad-time"):
            with self.subTest(obs=obs), patch.object(
                    launcher.sys, "platform", "win32"), patch.object(
                    launcher, "read_originalhost_readonly",
                    return_value=host), patch.object(
                    launcher, "dispatch_after_originalhost_and_cloud_readback"
                    ) as owner, patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                owner.side_effect = lambda **kw: kw["originalhost_readback"]()
                with self.assertRaises(ValueError):
                    launcher.dispatch_from_original_windows_one_shot(
                        originalhost_release_readback=lambda: dict(aligned,
                            observed_at_utc=obs),
                        phase="FOLLOWUP_6H24H72H", series_id=self.SID)
                worker.assert_not_called()

    def test_native_windows_release_rejects_pid_reuse_and_birth_mismatch(self):
        host = self.correlated_originalhost()
        original = {
            "observed_at_utc": "2026-10-19T14:00:16Z",
            "native_task_action_sha256": host["native_task_action_sha256"],
            "native_task_launcher_file_sha256": host["native_task_launcher_file_sha256"],
            "native_python_parent_pid": host["native_python_parent_pid"],
            "native_python_parent_started_at_utc": host["native_python_parent_started_at_utc"],
        }
        changed_cases = (
            {"native_python_parent_pid": 21705},
            {"native_python_parent_started_at_utc": "2026-10-19T13:40:01Z"},
            {"native_python_parent_pid": True},
            {"native_python_parent_pid": None},
            {"native_python_parent_started_at_utc": "invalid"},
            {"native_python_parent_started_at_utc": "2026-10-19T13:40:00"},
        )
        for changed in changed_cases:
            with self.subTest(changed=changed), patch.object(
                    launcher.sys, "platform", "win32"), patch.object(
                    launcher, "read_originalhost_readonly",
                    return_value=host), patch.object(
                    launcher, "dispatch_after_originalhost_and_cloud_readback"
                    ) as delegate, patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                delegate.side_effect = lambda **kw: kw["originalhost_readback"]()
                with self.assertRaises(ValueError):
                    launcher.dispatch_from_original_windows_one_shot(
                        originalhost_release_readback=lambda: dict(original, **changed),
                        phase="FOLLOWUP_6H24H72H", series_id=self.SID)
                delegate.assert_called_once()
                worker.assert_not_called()

    def test_native_windows_release_rejects_missing_local_pid_birth(self):
        for mutation in (
            {"native_python_parent_pid": None},
            {"native_python_parent_pid": False},
            {"native_python_parent_started_at_utc": "bad"},
        ):
            with self.subTest(mutation=mutation), patch.object(
                    launcher.sys, "platform", "win32"), patch.object(
                    launcher, "read_originalhost_readonly",
                    return_value=self.correlated_originalhost(**mutation)), patch.object(
                    launcher, "dispatch_after_originalhost_and_cloud_readback"
                    ) as owner, patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                with self.assertRaisesRegex(ValueError, "Task/PID/source"):
                    launcher.dispatch_from_original_windows_one_shot(
                        originalhost_release_readback=lambda: {},
                        phase="FOLLOWUP_6H24H72H", series_id=self.SID)
                owner.assert_not_called()
                worker.assert_not_called()

    def test_existing_windows_inventory_process_birth_is_rechecked(self):
        original = Path(launcher.__file__).resolve().parent.parent
        source = (original / "tools" /
                  "check-minipc-v3-physical-writer-readiness.ps1").read_text("utf-8")
        for text in (
            "native_python_parent_pid=$parentId",
            "native_python_parent_started_at_utc=$parentBorn.ToString('o')",
            'Get-CimInstance Win32_Process -Filter "ProcessId=$ProcessId" -ErrorAction Stop',
            "$freshParent=@(Read-V3PostCasCimProcess $parentId ($priorParentMatch -and $venvMatch))",
            "$freshParent.Count -eq 1 -and $parentId -gt 0",
            "([datetime]$freshParent[0].CreationDate).ToUniversalTime() -eq $parentBorn",
            "[string]$freshParent[0].ExecutablePath -ceq $parentExe",
            "[string]$freshParent[0].CommandLine -ceq $parentArgs",
            "$stableParent", "native_runtime_identity_independently_verified=$false"):
            self.assertIn(text, source)

    def test_native_windows_release_rejects_stale_local_task_before_owner(self):
        report = self.correlated_originalhost("2026-10-19T13:58:00Z")
        with patch.object(launcher.sys, "platform", "win32"), patch.object(
                launcher, "read_originalhost_readonly",
                return_value=report), patch.object(
                launcher, "dispatch_after_originalhost_and_cloud_readback"
                ) as owner, patch.object(
                launcher, "dispatch_one_owned_paper_phase") as worker:
            with self.assertRaisesRegex(ValueError, "original Windows Task"):
                launcher.dispatch_from_original_windows_one_shot(
                    originalhost_release_readback=lambda: {},
                    phase="FOLLOWUP_6H24H72H", series_id=self.SID)
            owner.assert_not_called()
            worker.assert_not_called()

    def test_native_windows_binding_rejects_injected_cloud_before_inspector(self):
        for injected in ("read_active_series", "clock_now", "cloud_post",
                         "model_client", "source_acquire", "source_ticker"):
            with self.subTest(injected=injected), patch.object(
                    launcher.sys, "platform", "win32"), patch.object(
                    launcher, "read_originalhost_readonly") as inspector, patch.object(
                    launcher, "dispatch_after_originalhost_and_cloud_readback") as owner:
                with self.assertRaisesRegex(ValueError, "injected source"):
                    launcher.dispatch_from_original_windows_one_shot(
                        originalhost_release_readback=lambda: {},
                        phase="FOLLOWUP_6H24H72H", series_id=self.SID,
                        **{injected: object()})
                inspector.assert_not_called()
                owner.assert_not_called()

    def test_one_shot_host_only_mode_has_no_new_clock_gate(self):
        # Pre-maintenance V2R4 diagnostics must remain usable even with
        # historic/absent timestamps; no relay is requested in this mode.
        with patch.object(launcher, "read_originalhost_readonly",
                          return_value={"observed_at_utc": None}) as host, patch.object(
                          launcher, "read_active_paper_series") as relay:
            report = launcher.preflight_native_windows_one_shot()
            host.assert_called_once_with()
            relay.assert_not_called()
            self.assertIsNone(report["cloud_readonly_observation"])
            self.assertEqual(report["status"],
                             "BLOCKED_PENDING_MAINTENANCE_AND_ORIGINAL_RELEASE")

    def test_unavailable_or_wrong_relay_series_fails_without_paper_release(self):
        valid = "PAPER-V3-20261020T090000Z"
        with patch.dict(launcher.os.environ, {"V3_PAPER_RELAY_TOKEN": "R"*32}), patch.object(
                launcher, "read_originalhost_readonly",
                return_value=self.correlated_originalhost()), patch.object(
                launcher, "dispatch_one_owned_paper_phase") as worker:
            with patch.object(launcher, "read_active_paper_series",
                              side_effect=ValueError("Cloud has no active V3 series")):
                with self.assertRaisesRegex(ValueError, "no active V3"):
                    launcher.preflight_native_windows_one_shot(proposed_v3_series=valid)
            with patch.object(launcher, "read_active_paper_series",
                              return_value={"series_id": "PAPER-V3-20261020T100000Z",
                                            "status": "active",
                                            "strategy_revision": launcher.REVISION,
                                            "observed_at_utc": "2026-10-20T09:00:00Z"}):
                with self.assertRaisesRegex(ValueError, "exact authenticated"):
                    launcher.preflight_native_windows_one_shot(proposed_v3_series=valid)
            worker.assert_not_called()

    def test_proposed_cloud_series_forbidden_without_one_shot_host_preflight(self):
        with patch("sys.argv", ["launcher", "--read-only", "--proposed-v3-series",
                               "PAPER-V3-20261020T090000Z"]):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as stop:
                    launcher.main()
        self.assertEqual(stop.exception.code, 2)

    def test_one_shot_preflight_propagates_missing_original_host_not_false_success(self):
        with patch.object(launcher, "read_originalhost_readonly",
                          side_effect=ValueError("physical host missing")), patch.object(
                          launcher, "dispatch_one_owned_paper_phase") as worker:
            with patch("sys.argv", ["launcher", "--one-shot-preflight"]):
                with self.assertRaisesRegex(ValueError, "physical host missing"):
                    launcher.main()
            worker.assert_not_called()

    def test_physical_inventory_powershell_execution_policy_is_process_local(self):
        with patch.object(launcher.sys, "platform", "win32"), patch.object(
                launcher.Path, "is_file", return_value=True), patch.object(
                launcher.Path, "is_symlink", return_value=False), patch.object(
                launcher.subprocess, "run") as call:
            report = {
                "kind": "V3_MINIPC_SINGLE_WRITER_PHYSICAL_READONLY_PREFLIGHT_V1",
                "checked_at_utc": "2026-10-20T08:00:00Z",
                "filesystem_writes": False,
                "v2r4_changed": False,
                "new_v3_writer_started": False,
                "experimental_paper_release_authorized_by_this_check": False,
                "physical_v3_postcas_local_inventory": {
                    "kind": "V3_NATIVE_POSTCAS_LOCAL_INSPECTION_ONLY_V1",
                    "status": "NOT_INDEPENDENT_RELEASE_EVIDENCE",
                    "native_task_state": "Disabled",
                    "live_paper_activation_authorized": False,
                    "tasks_changed": 0, "cloud_writes": 0, "model_calls": 0
                }
            }
            call.return_value.returncode = 0
            call.return_value.stdout = json.dumps(report)
            result = launcher.read_originalhost_readonly()
            self.assertEqual(result["status"], "ORIGINALHOST_INVENTORY_ONLY_NO_RELEASE")
            args = call.call_args.args[0]
            self.assertEqual(args[1:5],
                ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"])
            self.assertEqual(args[5], "-File")
            self.assertEqual(args[-2:], ["-TradingRoot",
                                         launcher.ORIGINALHOST_TRADING_ROOT])
            self.assertEqual(call.call_args.kwargs["timeout"], 90)
            self.assertFalse(call.call_args.kwargs["check"])

    def test_native_phase_uses_original_cloud_readback_inside_worker(self):
        with tempfile.TemporaryDirectory() as root:
            common = self.common(root)
            common.pop("read_active_series")
            kwargs = dict(common, phase="FOLLOWUP_6H24H72H",
                          candidate={"candidate_id": "ORIGINAL_ONLY"})
            original = self.original_release_host(self.SID, self.REPO)
            packet = {"strategy_revision": launcher.REVISION,
                      "code_fingerprint_sha256": self.BUNDLE,
                      "strategy_fingerprint_sha256": self.STRATEGY}
            cloud = {"series_id": self.SID, "status": "active", "config": {}}
            token = "OFFLINE_ONLY_NOT_A_REAL_SECRET_12345678"
            with patch.object(launcher, "validate_experimental_paper_packet",
                              return_value=[]), patch.object(
                    launcher, "read_active_paper_series", return_value=cloud) as relay, \
                    patch.object(launcher, "dispatch_one_owned_paper_phase") as phase:
                def single_phase(**parameters):
                    return parameters["read_active_series"](self.SID)
                phase.side_effect = single_phase
                result = launcher.dispatch_after_originalhost_and_cloud_readback(
                    originalhost_readback=lambda: original,
                    release_root=Path(root), release_packet=packet,
                    original_cloud_relay_token=token, **kwargs)
                self.assertEqual(result, cloud)
                relay.assert_called_once_with(series_id=self.SID, token=token)
                phase.assert_called_once()
                args = phase.call_args.kwargs
                self.assertIsNone(args.get("relay_token"))
                self.assertEqual(args["phase"], "FOLLOWUP_6H24H72H")

    def test_native_phase_rechecks_host_after_slow_cloud_relay_inside_lock(self):
        # Real native boundary, mocked Cloud/phase only. Host is fresh at the
        # original independent native release check (25s) but after the one
        # Cloud request it is 105s old. This must fail before any phase body.
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="FOLLOWUP_6H24H72H",
                          candidate={"candidate_id": "OFFLINE_NATIVE_ONLY"})
            kwargs.pop("read_active_series")
            host = self.original_release_host(self.SID, self.REPO)
            packet = {"strategy_revision": launcher.REVISION,
                      "code_fingerprint_sha256": self.BUNDLE,
                      "strategy_fingerprint_sha256": self.STRATEGY}
            first = datetime(2026, 10, 19, 14, 0, 25, tzinfo=timezone.utc)
            after = datetime(2026, 10, 19, 14, 1, 45, tzinfo=timezone.utc)
            cloud = {"series_id": self.SID, "status": "active",
                     "observed_at_utc": "2026-10-19T14:01:44Z",
                     "config": {}}
            token = "OFFLINE_ONLY_NOT_A_REAL_SECRET_12345678"
            with patch.object(launcher, "validate_experimental_paper_packet",
                              return_value=[]), patch.object(
                    launcher, "_originalhost_wall_clock_utc",
                    side_effect=[first, after]) as clock, patch.object(
                    launcher, "read_active_paper_series", return_value=cloud) as relay, \
                    patch.object(launcher, "dispatch_one_owned_paper_phase") as phase:
                def locked_phase(**parameters):
                    parameters["read_active_series"](self.SID)
                    self.fail("stale host would have reached the Paper phase")
                phase.side_effect = locked_phase
                with self.assertRaises(launcher.CloudReleaseClockDeferred):
                    launcher.dispatch_after_originalhost_and_cloud_readback(
                        originalhost_readback=lambda: host,
                        release_root=Path(root), release_packet=packet,
                        original_cloud_relay_token=token, **kwargs)
                relay.assert_called_once_with(series_id=self.SID, token=token)
                self.assertEqual(clock.call_count, 2)
                phase.assert_called_once()

    def test_native_cloud_callback_cannot_run_without_native_host_readback(self):
        # A mocked native caller cannot skip the physical host gate and then
        # use the authenticated relay callback to mint a release.
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="FOLLOWUP_6H24H72H",
                          candidate={"candidate_id": "NO_HOST"})
            kwargs.pop("read_active_series")
            with patch.object(launcher, "dispatch_after_native_release_readback"
                              ) as native, patch.object(
                              launcher, "read_active_paper_series") as relay:
                def skip_host(**forwarded):
                    return forwarded["read_active_series"](self.SID)
                native.side_effect = skip_host
                with self.assertRaisesRegex(ValueError, "originalhost release missing"):
                    launcher.dispatch_after_originalhost_and_cloud_readback(
                        originalhost_readback=lambda: {},
                        release_root=Path(root), release_packet={},
                        original_cloud_relay_token="OFFLINE_ONLY_1234567890_1234567890",
                        **kwargs)
                relay.assert_not_called()

    def test_native_original_cloud_adapter_rejects_injected_transport(self):
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="FIRST_SCANNER_MODEL_P4",
                          candidate={})
            kwargs.pop("read_active_series")
            token = "FAKE_MODELLESS_TEST_ONLY_TOKEN_123456"
            with patch.object(launcher, "dispatch_after_native_release_readback") as owner, \
                    patch.object(launcher, "read_active_paper_series") as relay:
                for field, value in (
                    ("read_active_series", lambda sid: {}),
                    ("cloud_post", lambda *_: {}),
                    ("relay_token", "different"),
                    ("clock_now", lambda: "2026-10-19T14:00:00Z"),
                    ("model_client", lambda **_: None),
                    ("source_capture", lambda **_: None),
                    ("source_acquire", lambda *_: None),
                    ("source_fetch", lambda *_: None),
                    ("source_ticker", lambda *_: None)):
                    with self.subTest(field=field), self.assertRaisesRegex(
                            ValueError, "forbidden"):
                        launcher.dispatch_after_originalhost_and_cloud_readback(
                            originalhost_readback=lambda: {},
                            release_root=Path(root), release_packet={},
                            original_cloud_relay_token=token,
                            **dict(kwargs, **{field: value}))
                for bad in (None, "", "short", "fake token with space",
                            "T" * 513):
                    with self.subTest(token=repr(bad)), self.assertRaises(ValueError):
                        launcher.dispatch_after_originalhost_and_cloud_readback(
                            originalhost_readback=lambda: {},
                            release_root=Path(root), release_packet={},
                            original_cloud_relay_token=bad, **kwargs)
                owner.assert_not_called()
                relay.assert_not_called()

    def test_original_cloud_ack_receives_only_existing_relay_token(self):
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="CLOUD_RECEIPT_ACK")
            kwargs.pop("read_active_series")
            with patch.object(launcher, "dispatch_after_native_release_readback",
                              return_value={"status": "OFFLINE"}) as owner:
                token = "ORIGINAL_CLOUD_TEST_TOKEN_NO_NETWORK_1234567"
                self.assertEqual(
                    launcher.dispatch_after_originalhost_and_cloud_readback(
                        originalhost_readback=lambda: {}, release_root=Path(root),
                        release_packet={}, original_cloud_relay_token=token,
                        **kwargs)["status"], "OFFLINE")
                owner.assert_called_once()
                forwarded = owner.call_args.kwargs
                self.assertEqual(forwarded["relay_token"], token)
                self.assertTrue(callable(forwarded["read_active_series"]))

    def test_native_action_and_file_hash_inventory_is_not_a_release(self):
        fixture = {
            "kind": "V3_MINIPC_SINGLE_WRITER_PHYSICAL_READONLY_PREFLIGHT_V1",
            "checked_at_utc": "2026-10-20T08:00:00Z",
            "filesystem_writes": False, "v2r4_changed": False,
            "new_v3_writer_started": False,
            "experimental_paper_release_authorized_by_this_check": False,
            "physical_v3_postcas_local_inventory": {
                "kind": "V3_NATIVE_POSTCAS_LOCAL_INSPECTION_ONLY_V1",
                "status": "NOT_INDEPENDENT_RELEASE_EVIDENCE",
                "native_task_state": "Disabled",
                "native_task_action_sha256": "a" * 64,
                "native_task_launcher_file_sha256": "b" * 64,
                "native_task_loaded_module_independently_verified": False,
                "live_paper_activation_authorized": False,
                "tasks_changed": 0, "cloud_writes": 0, "model_calls": 0,
            },
        }
        summary = launcher.summarize_originalhost_readonly(fixture)
        self.assertEqual(summary["native_task_action_sha256"], "a" * 64)
        self.assertEqual(summary["native_task_launcher_file_sha256"], "b" * 64)
        self.assertFalse(summary["native_task_loaded_module_independently_verified"])
        self.assertFalse(summary["paper_activated"])
        for candidate in ("Not-A-Hash", "z" * 64, None):
            local = dict(fixture["physical_v3_postcas_local_inventory"],
                         native_task_action_sha256=candidate)
            summary = launcher.summarize_originalhost_readonly(dict(
                fixture, physical_v3_postcas_local_inventory=local))
            self.assertIsNone(summary["native_task_action_sha256"])
            self.assertFalse(summary["runtime_bootstrap_executable"])

    def test_native_process_hint_cannot_authorize_loaded_module_or_paper(self):
        local = {
            "kind": "V3_NATIVE_POSTCAS_LOCAL_INSPECTION_ONLY_V1",
            "status": "NOT_INDEPENDENT_RELEASE_EVIDENCE",
            "native_task_state": "Running",
            "native_python_parent_process_observed": True,
            "native_python_parent_matches_task_action_hint": True,
            "native_powershell_process_token_is_system": True,
            "native_runtime_identity_independently_verified": True,
            "native_task_loaded_module_independently_verified": True,
            "live_paper_activation_authorized": False,
            "tasks_changed": 0, "cloud_writes": 0, "model_calls": 0,
        }
        report = {
            "kind": "V3_MINIPC_SINGLE_WRITER_PHYSICAL_READONLY_PREFLIGHT_V1",
            "physical_v3_postcas_local_inventory": local,
            "new_v3_writer_started": False, "filesystem_writes": False,
            "v2r4_changed": False,
            "experimental_paper_release_authorized_by_this_check": False,
        }
        summary = launcher.summarize_originalhost_readonly(report)
        self.assertTrue(summary["native_python_parent_process_observed"])
        self.assertTrue(summary["native_powershell_process_token_is_system"])
        self.assertTrue(summary["native_python_parent_matches_task_action_hint"])
        self.assertFalse(summary["native_runtime_identity_independently_verified"])
        self.assertFalse(summary["native_task_loaded_module_independently_verified"])
        self.assertFalse(summary["paper_activated"])
        self.assertFalse(summary["runtime_bootstrap_executable"])

    def test_originalhost_readonly_report_never_claims_release(self):
        fixed = {
            "kind": "V3_MINIPC_SINGLE_WRITER_PHYSICAL_READONLY_PREFLIGHT_V1",
            "checked_at_utc": "2026-10-20T08:00:00Z",
            "filesystem_writes": False,
            "v2r4_changed": False,
            "new_v3_writer_started": False,
            "experimental_paper_release_authorized_by_this_check": False,
            "physical_v3_postcas_local_inventory": {
                "kind": "V3_NATIVE_POSTCAS_LOCAL_INSPECTION_ONLY_V1",
                "status": "NOT_INDEPENDENT_RELEASE_EVIDENCE",
                "native_task_state": "Disabled",
                "native_task_uses_old_readonly_launcher": True,
                "old_intake_tasks_disabled": False,
                "protected_old_aftercare_running": True,
                "live_paper_activation_authorized": False,
                "tasks_changed": 0, "cloud_writes": 0, "model_calls": 0,
            },
        }
        summary = launcher.summarize_originalhost_readonly(fixed)
        self.assertEqual(summary["status"], "ORIGINALHOST_INVENTORY_ONLY_NO_RELEASE")
        self.assertTrue(summary["native_task_uses_old_readonly_launcher"])
        self.assertFalse(summary["runtime_bootstrap_executable"])
        self.assertFalse(summary["paper_activated"])
        self.assertFalse(summary["six_original_e2e_proofs_verified"])
        for edits in ({"new_v3_writer_started": True},
                      {"filesystem_writes": True},
                      {"experimental_paper_release_authorized_by_this_check": True}):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                launcher.summarize_originalhost_readonly(dict(fixed, **edits))
        local = fixed["physical_v3_postcas_local_inventory"]
        for edits in ({"status": "VERIFIED_PHYSICAL_OR_CLOUD_E2E"},
                      {"live_paper_activation_authorized": True},
                      {"tasks_changed": 1}, {"native_task_state": "FOREIGN"}):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                launcher.summarize_originalhost_readonly(dict(
                    fixed, physical_v3_postcas_local_inventory=dict(local, **edits)))

    def test_originalhost_cli_offline_reuses_one_readonly_script_not_worker(self):
        with patch.object(launcher, "read_originalhost_readonly",
                          return_value={"status": "ORIGINALHOST_INVENTORY_ONLY_NO_RELEASE"}) as host, \
                patch.object(launcher, "dispatch_one_owned_paper_phase") as worker:
            out = io.StringIO()
            with patch("sys.argv", ["launcher", "--originalhost-readonly"]), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(launcher.main(), 0)
            self.assertEqual(json.loads(out.getvalue())["status"],
                             "ORIGINALHOST_INVENTORY_ONLY_NO_RELEASE")
            host.assert_called_once()
            worker.assert_not_called()

    def test_originalhost_physical_probe_unavailable_off_windows(self):
        with patch.object(launcher.sys, "platform", "linux"):
            with self.assertRaisesRegex(ValueError, "physical Windows host"):
                launcher.read_originalhost_readonly()

    def test_originalhost_readonly_timeout_is_typed_but_os_failure_is_not(self):
        with patch.object(launcher.sys, "platform", "win32"), \
                patch.object(launcher.Path, "is_file", return_value=True), \
                patch.object(launcher.Path, "is_symlink", return_value=False), \
                patch.object(launcher.subprocess, "run",
                             side_effect=launcher.subprocess.TimeoutExpired("probe", 90)):
            with self.assertRaises(launcher._OriginalhostReadbackHold) as caught:
                launcher.read_originalhost_readonly()
            self.assertEqual(caught.exception.detail["category"], "POWERSHELL_TIMEOUT")
        with patch.object(launcher.sys, "platform", "win32"), \
                patch.object(launcher.Path, "is_file", return_value=True), \
                patch.object(launcher.Path, "is_symlink", return_value=False), \
                patch.object(launcher.subprocess, "run", side_effect=OSError()):
            with self.assertRaisesRegex(ValueError, "inventory unavailable"):
                launcher.read_originalhost_readonly()

    def test_originalhost_readonly_runs_only_existing_fixed_windows_script(self):
        report = {
            "kind": "V3_MINIPC_SINGLE_WRITER_PHYSICAL_READONLY_PREFLIGHT_V1",
            "checked_at_utc": "2026-10-20T08:00:00Z",
            "filesystem_writes": False, "v2r4_changed": False,
            "new_v3_writer_started": False,
            "experimental_paper_release_authorized_by_this_check": False,
            "physical_v3_postcas_local_inventory": {
                "kind": "V3_NATIVE_POSTCAS_LOCAL_INSPECTION_ONLY_V1",
                "status": "NOT_INDEPENDENT_RELEASE_EVIDENCE",
                "native_task_state": "Disabled",
                "native_task_uses_old_readonly_launcher": True,
                "old_intake_tasks_disabled": False,
                "protected_old_aftercare_running": True,
                "live_paper_activation_authorized": False,
                "tasks_changed": 0, "cloud_writes": 0, "model_calls": 0,
            },
        }
        from unittest.mock import Mock
        completed = Mock(returncode=0, stdout=json.dumps(report))
        with patch.object(launcher.sys, "platform", "win32"), \
                patch.object(launcher.Path, "is_file", return_value=True), \
                patch.object(launcher.Path, "is_symlink", return_value=False), \
                patch.object(launcher.subprocess, "run",
                             return_value=completed) as probe, \
                patch.object(launcher, "dispatch_one_owned_paper_phase") as writer:
            result = launcher.read_originalhost_readonly()
        self.assertEqual(result["status"], "ORIGINALHOST_INVENTORY_ONLY_NO_RELEASE")
        probe.assert_called_once()
        args = probe.call_args.args[0]
        self.assertEqual(args[0], str(launcher.ORIGINALHOST_POWERSHELL))
        self.assertEqual(args[1:6], [
                    "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                    "Bypass", "-File"])
        self.assertTrue(args[6].replace(chr(92), "/").endswith(
            launcher.ORIGINALHOST_READONLY_SCRIPT))
        self.assertEqual(args[7:], ["-TradingRoot",
                                   launcher.ORIGINALHOST_TRADING_ROOT])
        self.assertEqual(probe.call_args.kwargs["timeout"], 90)
        self.assertFalse(probe.call_args.kwargs["check"])
        writer.assert_not_called()

    def test_first_scanner_dispatches_exact_original_p4_once_without_cloud_ack(self):
        with tempfile.TemporaryDirectory() as tmp:
            common = self.common(tmp)
            candidate = {"entry_origin": "SCANNER", "candidate_id": "ACTUAL_HANDED_OFF"}
            preflight = {"kind": "EXISTING_SOURCE_PREFLIGHT"}
            approval = {"explicit_user_new_budget_approval": True}
            called = []
            with patch.object(launcher, "released_paper_first_scanner_model_once",
                              side_effect=lambda **kw: called.append(kw) or
                              {"status": "OFFLINE_ORIGINAL_DELEGATE"}) as first, patch.object(
                              launcher, "released_paper_followup_tick_once") as follow, patch.object(
                              launcher, "released_paper_cloud_ack_once") as ack:
                out = launcher.dispatch_one_owned_paper_phase(
                    phase="FIRST_SCANNER_MODEL_P4", **common,
                    candidate=candidate, preflight=preflight, approval=approval,
                    model_key="ONLY_A_FAKE_OFFLINE_TEST_API_KEY",
                    source_capture=lambda **_: None,
                    source_acquire=lambda *_: None,
                    model_client=lambda *_: None)
                self.assertEqual(out["status"], "OFFLINE_ORIGINAL_DELEGATE")
                first.assert_called_once()
                follow.assert_not_called()
                ack.assert_not_called()
            self.assertEqual(called[0]["series_id"], self.SID)
            self.assertEqual(called[0]["expected_repo_sha"], self.REPO)
            self.assertIs(called[0]["preflight"], preflight)
            self.assertIs(called[0]["candidate"], candidate)

    def test_followup_dispatches_original_locked_worker_and_forbids_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            common = self.common(tmp)
            candidate = {"candidate_id": "EXISTING_ORIGINAL"}
            with patch.object(launcher, "released_paper_followup_tick_once",
                              return_value={"status": "SOURCE_ONLY_STUB"}) as follow, patch.object(
                              launcher, "released_paper_first_scanner_model_once") as model, patch.object(
                              launcher, "released_paper_cloud_ack_once") as ack:
                out = launcher.dispatch_one_owned_paper_phase(
                    phase="FOLLOWUP_6H24H72H", candidate=candidate, **common)
                self.assertEqual(out["status"], "SOURCE_ONLY_STUB")
                follow.assert_called_once()
                self.assertIs(follow.call_args.kwargs["candidate"], candidate)
                self.assertIs(follow.call_args.kwargs["ack_file"], common["ack_file"])
                model.assert_not_called()
                ack.assert_not_called()
            with self.assertRaises(ValueError):
                launcher.dispatch_one_owned_paper_phase(
                    phase="FOLLOWUP_6H24H72H", candidate=candidate,
                    model_key="SHOULD_NEVER_SPEND", **common)

    def test_cloud_ack_dispatches_existing_native_lock_and_no_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            common = self.common(tmp)
            with patch.object(launcher, "released_paper_cloud_ack_once",
                              return_value={"status": "ORIGINAL_ACK_STUB"}) as ack, patch.object(
                              launcher, "released_paper_first_scanner_model_once") as first, patch.object(
                              launcher, "released_paper_followup_tick_once") as follow:
                out = launcher.dispatch_one_owned_paper_phase(
                    phase="CLOUD_RECEIPT_ACK", **common,
                    relay_token="NON_REAL_TOKEN_123456789_TEST_ONLY",
                    cloud_post=lambda *_: None)
                self.assertEqual(out["status"], "ORIGINAL_ACK_STUB")
                ack.assert_called_once()
                self.assertEqual(ack.call_args.kwargs["token"],
                                 "NON_REAL_TOKEN_123456789_TEST_ONLY")
                self.assertEqual(ack.call_args.kwargs["expected_bundle_sha256"],
                                 self.BUNDLE)
                first.assert_not_called()
                follow.assert_not_called()
            with self.assertRaises(ValueError):
                launcher.dispatch_one_owned_paper_phase(
                    phase="CLOUD_RECEIPT_ACK", **common,
                    relay_token="NON_REAL_TOKEN_123456789_TEST_ONLY",
                    candidate={})
            with self.assertRaises(ValueError):
                launcher.dispatch_one_owned_paper_phase(
                    phase="CLOUD_RECEIPT_ACK", **common, relay_token="SHORT")

    def test_foreign_identity_and_unsafe_dirs_fail_before_any_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            common = self.common(tmp)
            cases = (
                dict(series_id="PAPER-V3-CANARY-FAKE"),
                dict(series_id="PAPER-V2R4-20261009T110135Z"),
                dict(repo_sha="f" * 39),
                dict(bundle_sha256="a" * 63),
                dict(strategy_sha256="g" * 64),
                dict(journal=common["capture_dir"]),
                dict(ack_file=common["journal"] / "journal-is-not-ack.json"),
                dict(read_active_series=None),
            )
            with patch.object(launcher, "released_paper_cloud_ack_once") as ack:
                for mod in cases:
                    with self.subTest(mod=mod):
                        params = dict(common, **mod)
                        with self.assertRaises(ValueError):
                            launcher.dispatch_one_owned_paper_phase(
                                phase="CLOUD_RECEIPT_ACK", **params,
                                relay_token="NON_REAL_TOKEN_123456789_TEST_ONLY")
                ack.assert_not_called()

    def test_unknown_phase_or_missing_real_model_approval_never_calls_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            common = self.common(tmp)
            with patch.object(launcher, "released_paper_first_scanner_model_once") as first:
                for phase in ("ACTIVATE", "INSTALL_TASK", "CAS", ""):
                    with self.assertRaises(ValueError):
                        launcher.dispatch_one_owned_paper_phase(
                            phase=phase, **common)
                for bad in (None, {}, {"status": "NOT_APPROVED"}):
                    with self.subTest(bad=bad):
                        if bad is None:
                            with self.assertRaises(ValueError):
                                launcher.dispatch_one_owned_paper_phase(
                                    phase="FIRST_SCANNER_MODEL_P4", **common,
                                    candidate={}, preflight={},
                                    model_key="FAKE_BUT_NO_AUTHORIZED_BUDGET")
                        else:
                            # The worker owns actual budget policy; dispatcher
                            # may delegate only a real-looking approval object.
                            with self.assertRaises(ValueError):
                                launcher.dispatch_one_owned_paper_phase(
                                    phase="FIRST_SCANNER_MODEL_P4", **common,
                                    candidate={}, preflight={},
                                    approval=None, model_key="FAKE")
                first.assert_not_called()


    def original_release_host(self, series_id, pin):
        # Contract fixture only, not an original Windows receipt.
        return {
            "kind": "V3_NATIVE_ONE_OWNER_POST_CAS_ORIGINALHOST_READBACK_V1",
            "source": "ORIGINAL_MINIPC_WINDOWS_TASK_PROCESS_AND_FENCE",
            "task_name": "CryptoMiniPC-V3PaperSingleWriter",
            "task_state": "Running",
            "series_id": series_id,
            "release_repo_sha": pin,
            "successor_series_assignment": {
                "release_owner": "https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/99",
                "decision": "ISSUED_FOR_EXACT_RUNTIME_RELEASE",
                "successor_series_id": series_id, "repo_sha": pin,
                "code_fingerprint_sha256": self.BUNDLE,
                "strategy_fingerprint_sha256": self.STRATEGY,
            },
            # Strict OS process/task identity fields are MOCK-only here;
            # they cannot grant real independent originalhost authority.
            "native_python_parent_pid": 21704,
            "native_python_parent_started_at_utc": "2026-10-19T13:59:00Z",
            "native_task_action_sha256": "e" * 64,
            "native_task_launcher_file_sha256": "f" * 64,
            # Contract-only synthetic values, not physical observed bytes.
            "release_bundle_sha256": self.BUNDLE,
            "release_strategy_sha256": self.STRATEGY,
            "old_candidates_task_state": "Disabled",
            "old_wait_task_state": "Disabled",
            "old_candidates_workers_absent": True,
            "old_wait_workers_absent": True,
            "v3_task_one_original_action_verified": True,
            "v3_worker_pinned_source_verified": True,
            "native_writer_owner_singleton_verified": True,
            "original_no_rearm_fence": "CLOUD_COMMITTED",
            "original_supervisor_no_rearm_ack": True,
            "old_lifecycle_task_running": True,
            "old_cloudsync_task_running": True,
            "independent_cloud_cas_committed": True,
            "six_external_original_e2e_proofs_approved": True,
            # OFFLINE fixture only. The real independent owner must obtain
            # this digest from its separately authenticated six-proof review.
            "approved_six_proof_release_packet_sha256": hashlib.sha256(
                json.dumps({
                    "strategy_revision": launcher.REVISION,
                    "code_fingerprint_sha256": self.BUNDLE,
                    "strategy_fingerprint_sha256": self.STRATEGY,
                }, sort_keys=True, separators=(",", ":"),
                    allow_nan=False).encode("utf-8")).hexdigest(),
            "paper_only": True,
            "real_money_actions": False,
            "observed_at_utc": "2026-10-19T14:00:00Z",
            # OFFLINE FAKE only, never a physical maintenance approval.
            "maintenance_receipt_kind":
                "V3_EXISTING_MINIPC_MAINTENANCE_ORIGINALHOST_ACK_V1",
            "maintenance_receipt_sha256": "d" * 64,
            "maintenance_release_repo_sha": pin,
            "maintenance_completed_at_utc": "2026-10-19T13:00:00Z",
            "maintenance_cpu_bios_boot_thermal_originalhost_pass": True,
            "maintenance_windows_drivers_reboots_originalhost_pass": True,
            "maintenance_ups_configuration_shutdown_originalhost_pass": True,
            "maintenance_scripts_originalhost_source_ack_pass": True,
            "maintenance_v2r4_restart_and_aftercare_originalhost_pass": True,
        }

    def test_authenticated_host_boundary_connects_exactly_one_existing_phase(self):
        # No worker/HTTP/Cloud/Windows call; delegation is mocked.
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="FOLLOWUP_6H24H72H",
                          candidate={"candidate_id": "ORIGINAL_RECEIPT_ONLY"})
            host = self.original_release_host(self.SID, self.REPO)
            original = dict(kwargs)
            packet = {"strategy_revision": launcher.REVISION,
                      "code_fingerprint_sha256": self.BUNDLE,
                      "strategy_fingerprint_sha256": self.STRATEGY}
            with patch.object(launcher, "validate_experimental_paper_packet",
                              return_value=[]) as proofs, patch.object(
                    launcher, "dispatch_one_owned_paper_phase",
                    return_value={"status": "SOURCE_ONLY_MOCK"}) as one:
                result = launcher.dispatch_after_native_release_readback(
                    originalhost_readback=lambda: host,
                    release_root=Path(root), release_packet=packet, **kwargs)
                self.assertEqual(result["status"], "SOURCE_ONLY_MOCK")
                proofs.assert_called_once_with(Path(root), launcher.REVISION, packet)
                one.assert_called_once_with(**original)
            # This seam does not silently modify the CLI or task definition.
            self.assertFalse((Path(root) / "release-proof.json").exists())

    def test_native_seam_fail_closed_on_missing_bad_stale_or_false_originals(self):
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="FIRST_SCANNER_MODEL_P4",
                          candidate={"candidate_id": "NOT_ACTUALLY_BOUGHT"})
            good = self.original_release_host(self.SID, self.REPO)
            invalid = [
                {"task_state": "Disabled"},
                {"task_name": "CryptoMiniPC-V2R4PaperWait"},
                {"series_id": "PAPER-V3-20261018T170000Z"},
                {"release_repo_sha": "d" * 40},
                {"release_bundle_sha256": "d" * 64},
                {"release_strategy_sha256": "e" * 64},
                {"release_bundle_sha256": None},
                {"release_strategy_sha256": True},
                {"native_python_parent_pid": 21705},
                {"native_python_parent_pid": True},
                {"native_python_parent_started_at_utc": "2026-10-19T14:01:00Z"},
                {"native_python_parent_started_at_utc": "NOT-A-TIME"},
                {"native_task_action_sha256": None},
                {"native_task_action_sha256": "INVALID"},
                {"native_task_launcher_file_sha256": True},
                {"native_task_launcher_file_sha256": "0" * 63},
                {"old_wait_task_state": "Running"},
                {"old_candidates_workers_absent": False},
                {"old_wait_workers_absent": False},
                {"v3_task_one_original_action_verified": False},
                {"v3_worker_pinned_source_verified": False},
                {"native_writer_owner_singleton_verified": False},
                {"original_no_rearm_fence": "QUIESCED"},
                {"original_supervisor_no_rearm_ack": False},
                {"old_lifecycle_task_running": False},
                {"old_cloudsync_task_running": False},
                {"independent_cloud_cas_committed": False},
                {"six_external_original_e2e_proofs_approved": False},
                {"approved_six_proof_release_packet_sha256": None},
                {"approved_six_proof_release_packet_sha256": "a" * 64},
                {"approved_six_proof_release_packet_sha256": True},
                {"maintenance_receipt_sha256": "not-a-sha"},
                {"maintenance_receipt_kind": "USER_ASSERTED"},
                {"maintenance_release_repo_sha": "b" * 40},
                {"maintenance_completed_at_utc": "2026-10-19T14:10:00Z"},
                {"maintenance_completed_at_utc": "2026-10-19T13:00:00"},
                {"maintenance_cpu_bios_boot_thermal_originalhost_pass": False},
                {"maintenance_windows_drivers_reboots_originalhost_pass": False},
                {"maintenance_scripts_originalhost_source_ack_pass": False},
                {"maintenance_v2r4_restart_and_aftercare_originalhost_pass": False},
                {"paper_only": False},
                {"real_money_actions": True},
                {"observed_at_utc": "2026-10-19T13:58:00Z"},
                {"observed_at_utc": "2026-10-19T14:01:00Z"},
                {"observed_at_utc": "2026-10-19T14:00:00"},
                {"observed_at_utc": "NOT-A-TIMESTAMP"},
            ]
            packet = {"strategy_revision": launcher.REVISION,
                      "code_fingerprint_sha256": self.BUNDLE,
                      "strategy_fingerprint_sha256": self.STRATEGY}
            with patch.object(launcher, "validate_experimental_paper_packet",
                              return_value=[]), patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                with self.assertRaises(ValueError):
                    launcher.dispatch_after_native_release_readback(**kwargs)
                with self.assertRaises(ValueError):
                    launcher.dispatch_after_native_release_readback(
                        originalhost_readback=lambda: None,
                        release_root=Path(root), release_packet=packet, **kwargs)
                for edits in invalid:
                    with self.subTest(edits=edits):
                        row = dict(good, **edits)
                        with self.assertRaises(ValueError):
                            launcher.dispatch_after_native_release_readback(
                                originalhost_readback=lambda r=row: r,
                                release_root=Path(root), release_packet=packet,
                                **kwargs)
                worker.assert_not_called()

    def test_packet_code_fingerprint_must_equal_exact_worker_bundle(self):
        # The outer technical release packet may be individually hash-valid
        # while describing a different runtime bundle. Reject before even
        # requesting the external physical originalhost release report.
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="FOLLOWUP_6H24H72H")
            packet = {"strategy_revision": launcher.REVISION,
                      "code_fingerprint_sha256": "f" * 64,
                      "strategy_fingerprint_sha256": self.STRATEGY}
            with patch.object(launcher, "validate_experimental_paper_packet",
                              return_value=[]), patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                originalhost = unittest.mock.Mock()
                with self.assertRaisesRegex(ValueError, "differs from worker bundle"):
                    launcher.dispatch_after_native_release_readback(
                        originalhost_readback=originalhost,
                        release_root=Path(root), release_packet=packet, **kwargs)
                originalhost.assert_not_called()
                worker.assert_not_called()

    def test_native_owner_binds_exact_six_proof_packet_not_rehashed_other_packet(self):
        # A real authenticated owner must independently approve the exact
        # packet, including every evidence-file digest. A credible-looking
        # but different packet is not the same authorization.
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="FOLLOWUP_6H24H72H",
                          candidate={"candidate_id": "SIX_PACKET_BINDING"})
            packet = {"strategy_revision": launcher.REVISION,
                      "code_fingerprint_sha256": self.BUNDLE,
                      "strategy_fingerprint_sha256": self.STRATEGY}
            host = self.original_release_host(self.SID, self.REPO)
            with patch.object(launcher, "validate_experimental_paper_packet",
                              return_value=[]), patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                for changed in (
                    dict(packet, technical_evidence_marker="FOREIGN"),
                    dict(packet, experimental_paper_technical_proofs=[
                        {"id": "OTHER_PROOF", "sha256": "f" * 64}]),
                ):
                    with self.subTest(changed=changed), self.assertRaisesRegex(
                            ValueError, "different six-proof release packet"):
                        launcher.dispatch_after_native_release_readback(
                            originalhost_readback=lambda: host,
                            release_root=Path(root), release_packet=changed, **kwargs)
                # Contradictory approval digest cannot be hidden by rehashing
                # an otherwise unchanged source packet.
                counterfeit = dict(host,
                    approved_six_proof_release_packet_sha256="f" * 64)
                with self.assertRaisesRegex(
                        ValueError, "different six-proof release packet"):
                    launcher.dispatch_after_native_release_readback(
                        originalhost_readback=lambda: counterfeit,
                        release_root=Path(root), release_packet=packet, **kwargs)
                worker.assert_not_called()

    def test_optional_ups_is_not_a_paper_release_veto(self):
        # Source-only regression: no optional UPS while genuine gates stay mandatory.
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="FOLLOWUP_6H24H72H",
                          candidate={"candidate_id": "OPTIONAL_UPS_ONLY"})
            packet = {"strategy_revision": launcher.REVISION,
                      "code_fingerprint_sha256": self.BUNDLE,
                      "strategy_fingerprint_sha256": self.STRATEGY}
            base = self.original_release_host(self.SID, self.REPO)
            with patch.object(launcher, "validate_experimental_paper_packet",
                              return_value=[]), patch.object(
                    launcher, "dispatch_one_owned_paper_phase",
                    return_value={"status": "SOURCE_ONLY_MOCK"}) as worker:
                variants = [
                    {k: v for k, v in base.items()
                     if k != "maintenance_ups_configuration_shutdown_originalhost_pass"},
                    dict(base, maintenance_ups_configuration_shutdown_originalhost_pass=False),
                    dict(base, maintenance_ups_configuration_shutdown_originalhost_pass=True),
                ]
                for host in variants:
                    with self.subTest(optional_ups=host.get(
                            "maintenance_ups_configuration_shutdown_originalhost_pass",
                            "MISSING")):
                        result = launcher.dispatch_after_native_release_readback(
                            originalhost_readback=lambda h=host: h,
                            release_root=Path(root), release_packet=packet,
                            **kwargs)
                        self.assertEqual(result["status"], "SOURCE_ONLY_MOCK")
                self.assertEqual(worker.call_count, 3)
                # Still deny missing real physical, cloud or six-proof gates.
                for blocker in (
                    {"maintenance_scripts_originalhost_source_ack_pass": False},
                    {"maintenance_cpu_bios_boot_thermal_originalhost_pass": False},
                    {"maintenance_windows_drivers_reboots_originalhost_pass": False},
                    {"maintenance_v2r4_restart_and_aftercare_originalhost_pass": False},
                    {"six_external_original_e2e_proofs_approved": False},
                    {"independent_cloud_cas_committed": False},
                ):
                    with self.subTest(blocker=blocker):
                        with self.assertRaises(ValueError):
                            launcher.dispatch_after_native_release_readback(
                                originalhost_readback=lambda b=blocker: dict(base, **b),
                                release_root=Path(root), release_packet=packet,
                                **kwargs)
                self.assertEqual(worker.call_count, 3)

    def test_maintenance_receipt_is_not_seventh_technical_proof_or_cli_release(self):
        # The physical maintenance handoff is part of the original native
        # stop-start/rollback/release source, not a replacement for six proofs.
        self.assertEqual(len(launcher.PHASES), 3)
        with patch("sys.argv", ["launcher", "--read-only"]):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(launcher.main(), 0)
        status = json.loads(buf.getvalue())
        self.assertFalse(status["v3_paper_activated"])
        self.assertFalse(status["independent_six_e2e_proofs_verified"])
        self.assertFalse(status["cloud_cas_performed"])

        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="FOLLOWUP_6H24H72H",
                          candidate={"candidate_id": "OFFLINE_ONLY"})
            good = self.original_release_host(self.SID, self.REPO)
            packet = {"strategy_revision": launcher.REVISION,
                      "code_fingerprint_sha256": self.BUNDLE,
                      "strategy_fingerprint_sha256": self.STRATEGY}
            with patch.object(launcher, "validate_experimental_paper_packet",
                              return_value=[]), patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                for changed in (
                    {"maintenance_receipt_sha256": None},
                    {"maintenance_cpu_bios_boot_thermal_originalhost_pass": 1},
                    {"maintenance_v2r4_restart_and_aftercare_originalhost_pass": None},
                    {"maintenance_completed_at_utc": "2026-10-19T14:00:01Z"},
                    {"maintenance_release_repo_sha": "f" * 40},
                ):
                    host = dict(good, **changed)
                    with self.subTest(changed=changed), self.assertRaises(ValueError):
                        launcher.dispatch_after_native_release_readback(
                            originalhost_readback=lambda h=host: h,
                            release_root=Path(root), release_packet=packet,
                            **kwargs)
                worker.assert_not_called()

    def test_native_release_clock_is_real_and_cannot_be_injected(self):
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="FOLLOWUP_6H24H72H",
                          candidate={"candidate_id": "OFFLINE_ONLY"})
            host = self.original_release_host(self.SID, self.REPO)
            packet = {"strategy_revision": launcher.REVISION,
                      "code_fingerprint_sha256": self.BUNDLE,
                      "strategy_fingerprint_sha256": self.STRATEGY}
            with patch.object(launcher, "validate_experimental_paper_packet",
                              return_value=[]), patch.object(
                    launcher, "dispatch_one_owned_paper_phase") as worker:
                # A client-supplied clock cannot make a prior host report fresh.
                with self.assertRaisesRegex(ValueError, "injected clock override"):
                    launcher.dispatch_after_native_release_readback(
                        originalhost_readback=lambda: host,
                        release_root=Path(root), release_packet=packet,
                        clock_now=lambda: "2026-10-19T14:00:25Z", **kwargs)
                # Even a release packet with mocked six proofs cannot make
                # yesterday's host readback pass the actual wall clock.
                with patch.object(
                        launcher, "_originalhost_wall_clock_utc",
                        return_value=datetime(2026, 10, 20, 14, 0, 25,
                                              tzinfo=timezone.utc)):
                    with self.assertRaisesRegex(ValueError, "stale or future"):
                        launcher.dispatch_after_native_release_readback(
                            originalhost_readback=lambda: host,
                            release_root=Path(root), release_packet=packet,
                            **kwargs)
                worker.assert_not_called()

    def test_six_proof_release_envelopes_mandatory_before_originalhost_or_worker(self):
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="FOLLOWUP_6H24H72H")
            host = self.original_release_host(self.SID, self.REPO)
            packet = {"strategy_revision": launcher.REVISION,
                      "code_fingerprint_sha256": self.BUNDLE,
                      "strategy_fingerprint_sha256": self.STRATEGY}
            with patch.object(launcher, "dispatch_one_owned_paper_phase") as worker:
                # A forged trusted-looking originalhost dict is insufficient.
                with self.assertRaisesRegex(ValueError, "release evidence missing"):
                    launcher.dispatch_after_native_release_readback(
                        originalhost_readback=lambda: host, **kwargs)
                # A syntactically reasonable yet unsupported six-proof packet
                # is independently refused by the existing real release gate.
                with self.assertRaisesRegex(ValueError, "envelopes incomplete"):
                    launcher.dispatch_after_native_release_readback(
                        originalhost_readback=lambda: host,
                        release_root=Path(root), release_packet=packet, **kwargs)
                # Even a mocked host cannot override an explicit proof blocker.
                with patch.object(launcher, "validate_experimental_paper_packet",
                                  return_value=["original cloud SHA missing"]):
                    with self.assertRaisesRegex(ValueError, "cloud SHA missing"):
                        launcher.dispatch_after_native_release_readback(
                            originalhost_readback=lambda: host,
                            release_root=Path(root), release_packet=packet, **kwargs)
                worker.assert_not_called()

    def test_wrong_revision_strategy_or_root_never_hits_six_proof_gate(self):
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="CLOUD_RECEIPT_ACK")
            host = self.original_release_host(self.SID, self.REPO)
            good = {"strategy_revision": launcher.REVISION,
                    "code_fingerprint_sha256": self.BUNDLE,
                      "strategy_fingerprint_sha256": self.STRATEGY}
            bad = [dict(good, strategy_revision="V3-FOREIGN"),
                   dict(good, strategy_fingerprint_sha256="0" * 64)]
            with patch.object(launcher, "validate_experimental_paper_packet") as gate, \
                    patch.object(launcher, "dispatch_one_owned_paper_phase") as worker:
                for packet in bad:
                    with self.assertRaisesRegex(ValueError, "evidence missing"):
                        launcher.dispatch_after_native_release_readback(
                            originalhost_readback=lambda: host,
                            release_root=Path(root), release_packet=packet, **kwargs)
                with self.assertRaisesRegex(ValueError, "evidence missing"):
                    launcher.dispatch_after_native_release_readback(
                        originalhost_readback=lambda: host,
                        release_root=Path(root) / "DOES_NOT_EXIST",
                        release_packet=good, **kwargs)
                gate.assert_not_called()
                worker.assert_not_called()

    def test_native_seam_never_activates_on_invalid_local_release_paths(self):
        with tempfile.TemporaryDirectory() as root:
            kwargs = dict(self.common(root), phase="CLOUD_RECEIPT_ACK")
            kwargs["journal"] = kwargs["capture_dir"]
            with patch.object(launcher, "dispatch_one_owned_paper_phase") as worker:
                with self.assertRaises(ValueError):
                    launcher.dispatch_after_native_release_readback(
                        originalhost_readback=lambda: self.original_release_host(
                            self.SID, self.REPO), **kwargs)
                worker.assert_not_called()




class NativeStageSourcePinTests(unittest.TestCase):
    """One original source manifest only; these are synthetic bytes, not an E2E."""

    SHA = "e" * 40
    REQUIRED = (
        "paper_evaluator/v3_paper_minipc_native_launcher_v1.py",
        "paper_evaluator/v3_paper_minipc_one_candidate_v1.py",
        "paper_evaluator/v3_paper_minipc_selective_tick_v1.py",
        "paper_evaluator/v3_paper_cloud_receipt_sync_v1.py",
        "tools/v3_experimental_paper_technical_gate.py",
        "tools/paper_series_transition_guard.py",
        "research/v3/v3-experimental-paper-all-lessons-bundle-20261011.json",
    )

    def stage(self, root):
        r = Path(root) / "Staging" / ("V3Paper-INACTIVE-" + self.SHA[:12])
        r.mkdir(parents=True)
        files = list(self.REQUIRED) + [
            f"paper_evaluator/offline_dep_{i:02d}.py" for i in range(15)
        ]
        rows = []
        for relative in files:
            destination = r / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            data = ("# FAKE STAGE " + relative + "\n").encode("utf-8")
            destination.write_bytes(data)
            rows.append({"relative_path": relative,
                         "sha256": hashlib.sha256(data).hexdigest()})
        closure_names = [row["relative_path"] for row in rows]
        manifest = {
            "kind": "V3_PAPER_INACTIVE_ISOLATED_SOURCE_STAGE_V1",
            "status": "STAGED_INACTIVE_CODE_ONLY_NOT_INSTALLED",
            "source_git_sha": self.SHA,
            "v3_paper_activated": False,
            "task_changes": False,
            "source_closure_is_only_candidate_not_loaded_code_ack": True,
            "tracked_code_files": len(rows),
            "source_manifest": rows,
            "static_transitive_closure_file_count": len(closure_names),
            "static_transitive_closure_files": closure_names,
            "static_transitive_closure_sha256": "f" * 64,
        }
        (r / "v3-paper-inactive-source-manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8")
        closure = {
            "static_local_import_closure_complete": True,
            "candidate_transitive_file_count": len(closure_names),
            "candidate_transitive_files": [
                [n, next(row["sha256"] for row in rows
                         if row["relative_path"] == n)]
                for n in closure_names],
            "candidate_transitive_source_sha256": "f" * 64,
        }
        return r, manifest, closure

    @staticmethod
    def rewrite(root, manifest):
        (root / "v3-paper-inactive-source-manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8")

    def test_exact_stage_source_and_existing_closure_pass_only_locally(self):
        with tempfile.TemporaryDirectory() as temp:
            root, manifest, closure = self.stage(temp)
            with patch.object(launcher, "assess_v3_native_source_import_closure",
                              return_value=closure) as check:
                self.assertIsNone(launcher._require_staged_v3_source_manifest(
                    repo_sha=self.SHA, stage_root=root))
                check.assert_called_once_with(root)
            self.assertTrue(manifest["source_closure_is_only_candidate_not_loaded_code_ack"])

    def test_inactive_stage_rejects_byte_tampering_wrong_sha_or_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            root, manifest, closure = self.stage(temp)
            path = root / self.REQUIRED[0]
            path.write_bytes(b"# different imported Python source")
            with patch.object(launcher, "assess_v3_native_source_import_closure",
                              return_value=closure) as check:
                with self.assertRaisesRegex(ValueError, "byte drift"):
                    launcher._require_staged_v3_source_manifest(
                        repo_sha=self.SHA, stage_root=root)
                check.assert_not_called()
        for corruption in ("source_git_sha", "v3_paper_activated",
                           "task_changes", "duplicate", "escape",
                           "static_transitive_closure_file_count",
                           "closure_foreign_name"):
            with self.subTest(corruption=corruption), tempfile.TemporaryDirectory() as temp:
                root, m, closure = self.stage(temp)
                if corruption == "source_git_sha":
                    m["source_git_sha"] = "c" * 40
                elif corruption == "v3_paper_activated":
                    m["v3_paper_activated"] = True
                elif corruption == "task_changes":
                    m["task_changes"] = True
                elif corruption == "duplicate":
                    m["source_manifest"][-1] = dict(m["source_manifest"][0])
                elif corruption == "escape":
                    m["source_manifest"][-1]["relative_path"] = "../outside.py"
                elif corruption == "static_transitive_closure_file_count":
                    m["static_transitive_closure_file_count"] += 1
                else:
                    m["static_transitive_closure_files"][-1] = "../foreign.py"
                self.rewrite(root, m)
                with patch.object(launcher, "assess_v3_native_source_import_closure",
                                  return_value=closure):
                    with self.assertRaises(ValueError):
                        launcher._require_staged_v3_source_manifest(
                            repo_sha=self.SHA, stage_root=root)

    def test_symlinked_stage_file_and_changed_closure_block(self):
        with tempfile.TemporaryDirectory() as temp:
            root, m, closure = self.stage(temp)
            item = root / self.REQUIRED[0]
            item.unlink()
            item.symlink_to(root / self.REQUIRED[1])
            with patch.object(launcher, "assess_v3_native_source_import_closure",
                              return_value=closure):
                with self.assertRaises(ValueError):
                    launcher._require_staged_v3_source_manifest(
                        repo_sha=self.SHA, stage_root=root)
        for changed in ({"static_local_import_closure_complete": False},
                        {"candidate_transitive_source_sha256": "0" * 64},
                        {"candidate_transitive_file_count": 1},
                        {"candidate_transitive_files": []}):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as temp:
                root, m, closure = self.stage(temp)
                with patch.object(launcher, "assess_v3_native_source_import_closure",
                                  return_value=dict(closure, **changed)):
                    with self.assertRaisesRegex(ValueError, "closure changed"):
                        launcher._require_staged_v3_source_manifest(
                            repo_sha=self.SHA, stage_root=root)

    def test_native_dispatch_cannot_skip_stage_source_verification(self):
        # Correlated offline Task + independent callback are insufficient if
        # the original pinned stage cannot be re-read. No actual E2E authority.
        case = SingleNativeOwnerLauncherTests()
        host = case.correlated_originalhost()
        independent = dict(
            observed_at_utc="2026-10-19T14:00:16Z",
            native_task_action_sha256=host["native_task_action_sha256"],
            native_task_launcher_file_sha256=host["native_task_launcher_file_sha256"],
            native_python_parent_pid=host["native_python_parent_pid"],
            native_python_parent_started_at_utc=host["native_python_parent_started_at_utc"])
        with patch.object(launcher.sys, "platform", "win32"), patch.object(
                launcher.os, "getpid", return_value=21704), patch.object(
                launcher, "_originalhost_wall_clock_utc",
                return_value=datetime(2026, 10, 19, 14, 0, 25, tzinfo=timezone.utc)), patch.object(
                launcher, "read_originalhost_readonly",
                return_value=host), patch.object(
                launcher, "dispatch_after_originalhost_and_cloud_readback",
                side_effect=lambda **kw: kw["originalhost_readback"]()) as owner, patch.object(
                launcher, "dispatch_one_owned_paper_phase") as worker:
            with self.assertRaisesRegex(ValueError, "native source not in exact original inactive stage"):
                launcher.dispatch_from_original_windows_one_shot(
                    originalhost_release_readback=lambda: independent,
                    phase="FOLLOWUP_6H24H72H",
                    series_id=case.SID, repo_sha=self.SHA)
            owner.assert_called_once()
            worker.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class CompiledRuntimeSnapshotTests(unittest.TestCase):
    """Fresh isolated processes, synthetic stages only; no host/release ACKs."""
    REPO = 'a' * 40
    SID = 'PAPER-V3-20261104T133710Z'

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name) / 'Staging' / ('V3Paper-INACTIVE-' + cls.REPO[:12])
        cls.root.mkdir(parents=True)
        cls.repo = Path(launcher.__file__).resolve().parent.parent
        from tools.v3_experimental_paper_technical_gate import assess_v3_native_source_import_closure, BUNDLE_SOURCE
        import shutil
        closure = assess_v3_native_source_import_closure(cls.repo)
        assert closure['static_local_import_closure_complete'], closure
        cls.files = [r[0] for r in closure['candidate_transitive_files']] + [BUNDLE_SOURCE]
        for rel in cls.files:
            p = cls.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cls.repo / rel, p)
        cls.manifest = dict(
            kind='V3_PAPER_INACTIVE_ISOLATED_SOURCE_STAGE_V1',
            status='STAGED_INACTIVE_CODE_ONLY_NOT_INSTALLED', source_git_sha=cls.REPO,
            v3_paper_activated=False, task_changes=False,
            source_closure_is_only_candidate_not_loaded_code_ack=True,
            tracked_code_files=len(cls.files),
            source_manifest=[dict(relative_path=r, sha256=hashlib.sha256((cls.root/r).read_bytes()).hexdigest()) for r in cls.files],
            static_transitive_closure_files=[r[0] for r in closure['candidate_transitive_files']],
            static_transitive_closure_file_count=len(closure['candidate_transitive_files']),
            static_transitive_closure_sha256=closure['candidate_transitive_source_sha256'])
        cls.marker = cls.root / 'v3-paper-inactive-source-manifest.json'
        cls.marker.write_text(json.dumps(cls.manifest))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def measure(self, *, isolated=True):
        import subprocess, sys
        return subprocess.run([sys.executable, *(['-I'] if isolated else []), '-B',
            str(self.root/'paper_evaluator/v3_paper_minipc_native_launcher_v1.py'),
            '--runtime-identity-readonly', '--expected-source-sha', self.REPO,
            '--proposed-v3-series', self.SID], capture_output=True, text=True, timeout=30)

    def test_fresh_runtime_deterministic_pins_and_no_authority(self):
        a, b = self.measure(), self.measure()
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertEqual(b.returncode, 0, b.stderr)
        first, second = json.loads(a.stdout), json.loads(b.stdout)
        for field in ('code_fingerprint_sha256', 'strategy_fingerprint_sha256'):
            self.assertEqual(first[field], second[field])
            self.assertRegex(first[field], '^[a-f0-9]{64}$')
        self.assertEqual(first['series_status'], 'PROPOSED_NOT_ISSUED')
        self.assertFalse(first['paper_release_authorized'])
        self.assertFalse(first['task_changes'])
        self.assertFalse(first['cloud_cas_performed'])
        self.assertEqual(set(first['loaded_snapshot_files']), set(self.manifest['static_transitive_closure_files']))
        for obj, field in ((first['code_identity'], 'code_fingerprint_sha256'),
                           (first['strategy_identity'], 'strategy_fingerprint_sha256')):
            raw = json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), first[field])
        self.assertFalse(list(self.root.rglob('__pycache__')))

    def test_nonisolated_process_rejected(self):
        result = self.measure(isolated=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('isolated -I -B', result.stderr)
        self.assertEqual(result.stdout, '')

    def test_changed_bytes_abort_before_any_proposal(self):
        p = self.root/'paper_evaluator/v3_paper_minipc_one_candidate_v1.py'
        old = p.read_bytes()
        try:
            p.write_bytes(old + b'\n# unapproved change\n')
            result = self.measure()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('snapshot byte drift', result.stderr)
            self.assertEqual(result.stdout, '')
        finally:
            p.write_bytes(old)

    def test_valid_timestamp_poisoned_pyc_is_never_loaded(self):
        import importlib.util, importlib._bootstrap_external, marshal, shutil
        p = self.root/'paper_evaluator/v3_paper_minipc_one_candidate_v1.py'
        pyc = Path(importlib.util.cache_from_source(str(p)))
        pyc.parent.mkdir()
        try:
            payload = importlib._bootstrap_external._code_to_timestamp_pyc(
                compile("raise RuntimeError('POISONED_PYC_EXECUTED')", str(p), 'exec'),
                int(p.stat().st_mtime), p.stat().st_size)
            pyc.write_bytes(payload)
            result = self.measure()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn('POISONED_PYC_EXECUTED', result.stderr)
        finally:
            shutil.rmtree(pyc.parent)

    def test_measurement_blocks_import_time_network_and_file_write(self):
        p = self.root/'paper_evaluator/v3_paper_minipc_one_candidate_v1.py'
        old = p.read_bytes()
        marker = self.marker.read_bytes()
        target = self.root/'must-not-exist'
        for code in (f"open({str(target)!r}, 'w').write('bad')", "__import__('socket').socket()"):
            with self.subTest(code=code):
                try:
                    p.write_bytes(old + ('\n' + code + '\n').encode())
                    m = json.loads(marker)
                    for row in m['source_manifest']:
                        if row['relative_path'] == p.relative_to(self.root).as_posix():
                            row['sha256'] = hashlib.sha256(p.read_bytes()).hexdigest()
                    self.marker.write_text(json.dumps(m))
                    result = self.measure()
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('runtime measurement forbids', result.stderr)
                    self.assertEqual(result.stdout, '')
                    self.assertFalse(target.exists())
                finally:
                    p.write_bytes(old)
                    self.marker.write_bytes(marker)

    def test_binding_and_cms_series_identity_fail_closed(self):
        args = dict(bundle_sha256='b'*64, strategy_sha256='c'*64,
                    repo_sha=self.REPO, series_id=self.SID)
        with patch.object(launcher, '_COMPILED_RUNTIME_BINDING', None):
            with self.assertRaisesRegex(ValueError, 'retained compiled'):
                launcher._require_compiled_runtime_binding(args)
        with patch.object(launcher, '_COMPILED_RUNTIME_BINDING',
                ('b'*64, 'c'*64, self.REPO, self.SID)):
            launcher._require_compiled_runtime_binding(args)
            with self.assertRaises(ValueError):
                launcher._require_compiled_runtime_binding(dict(args, bundle_sha256='d'*64))
        assignment = {
            'release_owner': 'https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/99',
            'decision': 'ISSUED_FOR_EXACT_RUNTIME_RELEASE',
            'successor_series_id': self.SID, 'repo_sha': self.REPO,
            'code_fingerprint_sha256': 'b'*64,
            'strategy_fingerprint_sha256': 'c'*64,
        }
        launcher.validate_successor_series_assignment(assignment, **args)
        for decision in (None, {}, {'decision': 'PROPOSED_NOT_ISSUED'}):
            with self.assertRaisesRegex(ValueError, 'successor-series identity'):
                launcher.validate_successor_series_assignment(decision, **args)


class R7BackgroundResourceTests(unittest.TestCase):
    def test_pressure_defers_optional_batch_and_recovers(self):
        from types import SimpleNamespace
        memory = [False] * 11 + [True]
        with patch.object(launcher.time, "sleep"), patch("shutil.disk_usage", return_value=SimpleNamespace(free=2**31)):
            check = launcher._background_checkpoint(disk_paths=("fixture",), memory_available=lambda: memory.pop(0))
            with self.assertRaises(launcher._BackgroundResourceDeferred):
                check()
            for _ in range(31):
                check()
            # A later batch automatically continues once memory returns.
            with patch("shutil.disk_usage", return_value=SimpleNamespace(free=1)):
                with self.assertRaises(launcher._BackgroundResourceDeferred):
                    launcher._background_checkpoint(disk_paths=("fixture",), memory_available=lambda: True)()

    def test_optional_checkpoint_yields_in_place_during_core_demand(self):
        demand = iter([True, True, False])
        with patch.object(launcher.time, "sleep") as pause:
            launcher._background_checkpoint(memory_available=lambda: True,
                core_busy=lambda: next(demand))()
            self.assertEqual([c.args[0] for c in pause.call_args_list], [0.02, 0.25, 0.25])

    def test_continuously_busy_core_does_not_starve_background_or_block_retention(self):
        from unittest.mock import Mock
        requested = Mock(return_value=False)
        progress = Mock()
        with patch.object(launcher.time,"sleep") as pause:
            check = launcher._background_checkpoint(memory_available=lambda:True,core_busy=lambda:True,
                retention_requested=requested,progress=progress)
            for _ in range(64):
                check()
            self.assertEqual(progress.call_count,3)
            self.assertEqual(pause.call_count,9)  # two short yields per bounded batch
            requested.return_value=True
            with self.assertRaises(launcher._BackgroundRetentionRequested):
                for _ in range(32):
                    check()
            self.assertEqual(progress.call_count,3)

    def test_cold_archive_warmup_is_not_throttled_by_busy_core_but_retirement_is(self):
        from types import SimpleNamespace
        from paper_evaluator import v3_paper_position_protection_v1 as native
        real_checkpoint = launcher._background_checkpoint
        sleeps = {"warmup": [], "retirement": []}
        phase = [None]
        def make_checkpoint(**kwargs):
            return real_checkpoint(memory_available=lambda: True, **kwargs)
        def warm(directory, *, checkpoint):
            phase[0] = "warmup"
            for _ in range(65):
                checkpoint()
        def maintain(*, checkpoint, **kwargs):
            phase[0] = "retirement"
            for _ in range(65):
                checkpoint()
            return {}
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp)
            (archive / "R7-Originalbestand-fixture.json").touch()
            retention = {"status": "RUNNING"}
            with patch.object(launcher, "_background_windows_priority"), \
                 patch.object(launcher, "_background_checkpoint", side_effect=make_checkpoint), \
                 patch.object(launcher, "_paper_original_inventory_archive", return_value=(archive, None)), \
                 patch.object(native, "prepare_original_inventory_archive", side_effect=warm), \
                 patch.object(native, "original_inventory_cache_usage", return_value={}), \
                 patch.object(launcher, "_paper_original_inventory_maintenance", side_effect=maintain), \
                 patch("shutil.disk_usage", return_value=SimpleNamespace(free=2**31)), \
                 patch.object(launcher.time, "sleep", side_effect=lambda delay: sleeps[phase[0]].append(delay)):
                launcher._paper_economics_aftercare(sources={}, spec={"series_id":"PAPER-V3-20261124T140152Z"},
                    params={}, run_retention=True, run_economics=False, retention_status=retention,
                    core_busy=lambda: True)
        self.assertEqual(sleeps["warmup"], [0.001] * 3)
        self.assertEqual(sleeps["retirement"], [0.001, 0.25, 0.25] * 3)
        self.assertEqual(retention["status"], "COMPLETE")
        self.assertIsNotNone(retention["last_progress_at_utc"])

    def test_transient_archive_and_report_io_have_bounded_retry_not_integrity_bypass(self):
        for error, delay, retryable in ((OSError("temporary storage unavailable"), 300, True),
                                        (ValueError("archive digest mismatch"), 3600, False)):
            with self.subTest(error=type(error).__name__), tempfile.TemporaryDirectory() as tmp:
                status, retention = {"status": "RUNNING"}, {"status": "RUNNING"}
                with patch.object(launcher, "_background_windows_priority"), \
                     patch.object(launcher, "_paper_original_inventory_archive", return_value=(Path(tmp), None)), \
                     patch.object(launcher, "_paper_original_inventory_maintenance", side_effect=error), \
                     patch.object(launcher, "_paper_economics_mistral", side_effect=error):
                    started = launcher.time.monotonic()
                    launcher._paper_economics_aftercare(sources={}, spec={"series_id":"PAPER-V3-20261124T140152Z"},
                        params={}, run_retention=True, run_economics=True,
                        status=status, retention_status=retention)
                    self.assertGreaterEqual(retention["next_due_monotonic"], started + delay)
                    self.assertLessEqual(retention["next_due_monotonic"], launcher.time.monotonic() + delay)
                self.assertEqual(retention["status"], "UNAVAILABLE")
                self.assertEqual(status["status"], "UNAVAILABLE")
                self.assertEqual(status["retryable_io"], retryable)
                self.assertEqual(retention["failure_class"], type(error).__name__)

    def test_optional_checkpoint_defers_stale_scanner_and_resumes(self):
        readiness = [False, True]
        with patch.object(launcher.time, "sleep"):
            with self.assertRaises(launcher._BackgroundResourceDeferred):
                launcher._background_checkpoint(memory_available=lambda: True,
                    source_ready=lambda: readiness.pop(0))()
            launcher._background_checkpoint(memory_available=lambda: True,
                source_ready=lambda: readiness.pop(0))()



class R7AftercareRestartRecoveryTests(unittest.TestCase):
    """Actual existing repeated-loop recovery, with offline authority/phase boundaries."""

    @staticmethod
    def failure(lifecycle="RESTART_WAIT", cloudsync="READY", checks=None):
        exc = launcher._OriginalhostReadbackHold(
            "POWERSHELL_REPORTED_FIXED_CODE",
            reported_code="V3_PAPER_ACTUAL_NATIVE_TASK_PROCESS_SOURCE_HOLD",
            returncode=1)
        guard = dict(failed_checks=checks or ["AFTERCARE_READY"],
                     read_failure=None, inventory_status="COMPLETE")
        diag = dict(lifecycle=lifecycle, cloudsync=cloudsync)
        exc.native_diagnostics = launcher._originalhost_native_diagnostics(
            "V3_NATIVE_GUARD_FAILURE_V1 " + json.dumps(guard) + "\n"
            "V3_NATIVE_AFTERCARE_DIAGNOSTIC_V1 " + json.dumps(diag))
        return exc

    def test_strict_marker_only_and_capped_retry_spacing(self):
        from datetime import timedelta
        now = datetime(2026, 12, 1, 7, 45, tzinfo=timezone.utc)
        for i, delay in enumerate((5, 15, 30, 60, 120, 120)):
            self.assertEqual(launcher._aftercare_guard_retry_at(self.failure(), now, i),
                             now + timedelta(seconds=delay))
        self.assertEqual(launcher._aftercare_guard_retry_at(self.failure("HEARTBEAT_WAIT"), now, 0),
                         now + timedelta(seconds=5))
        for other in ("READY", "RESTART_WAIT"):
            self.assertEqual(launcher._aftercare_guard_retry_at(
                self.failure("HISTORICAL_DELAY", other), now, 0), now + timedelta(seconds=5))
        self.assertEqual(launcher._aftercare_guard_retry_at(
            self.failure("RESTART_EVIDENCE_EXPIRED", "HEARTBEAT_HOLD"), now, 0), now + timedelta(seconds=5))
        for bad in (
                self.failure("UNKNOWN"),
                self.failure("READY", "READY"),
                self.failure("HISTORICAL_DELAY", "IDENTITY_HOLD"),
                self.failure(checks=["AFTERCARE_READY", "TASK_ACTION_PIN"])):
            self.assertIsNone(launcher._aftercare_guard_retry_at(bad, now, 0))
        self.assertEqual(launcher._aftercare_guard_retry_at(self.failure(), now, 100), now + timedelta(seconds=120))
        duplicate = launcher._originalhost_native_diagnostics(
            'V3_NATIVE_AFTERCARE_DIAGNOSTIC_V1 {"lifecycle":"RESTART_WAIT","cloudsync":"READY"}\n'
            'V3_NATIVE_AFTERCARE_DIAGNOSTIC_V1 {"lifecycle":"READY","cloudsync":"READY"}')
        self.assertNotIn("aftercare_diagnostic", duplicate)
        malformed = launcher._originalhost_native_diagnostics(
            'V3_NATIVE_AFTERCARE_DIAGNOSTIC_V1 {"lifecycle":"RESTART_WAIT","cloudsync":"READY","extra":true}')
        self.assertNotIn("aftercare_diagnostic", malformed)
        # Also prove preservation of terminal evidence in the selected stage test.
        # Unknown read evidence retains strict aftercare and never authorizes a
        # phase until the original proof is actually available again.
        self.exercise_loop([self.failure(), self.failure("UNKNOWN"), "ok", "ok"], expect_effect=True)
        self.exercise_loop([self.failure(), "late", "ok"], expect_effect=True)
        self.assert_degraded_heartbeat_level_contract()
        self.assert_combined_temporary_readback_recovery()
        self.assert_kraken_public_budget_deferral()
        self.assert_cloud_500_read_and_ack_recovery()
        self.assert_work_progress_and_freshness()

    def test_cloud_original_transport_exception_evidence(self):
        import errno
        import socket
        import ssl
        from urllib.error import HTTPError, URLError
        from paper_evaluator import v3_paper_cloud_receipt_sync_v1 as relay
        sid = "PAPER-V3-20261124T140152Z"
        site = {"file": "v3_paper_cloud_receipt_sync_v1.py",
                "function": "read_active_paper_series", "line": 94}
        cases = (
            (URLError(socket.gaierror(socket.EAI_AGAIN, "secret fixture")), True,
             {"exception_class": "URLError", "reason_class": "gaierror", "errno": socket.EAI_AGAIN}),
            (URLError(TimeoutError(errno.ETIMEDOUT, "secret fixture")), True,
             {"exception_class": "URLError", "reason_class": "TimeoutError", "errno": errno.ETIMEDOUT}),
            (URLError(ssl.SSLCertVerificationError(1, "secret fixture")), False,
             {"exception_class": "URLError", "reason_class": "SSLCertVerificationError", "errno": 1}),
            (HTTPError("https://secret.invalid", 403, "secret fixture", {}, None), False,
             {"exception_class": "HTTPError", "http_status": 403}),
            (OSError(errno.EINVAL, "secret fixture"), True,
             {"exception_class": "OSError", "reason_class": "OSError", "errno": errno.EINVAL}),
        )
        for original, transient, expected in cases:
            with self.subTest(original=type(original).__name__), patch.object(relay.time, "sleep"):
                with patch.object(relay, "_post_to_existing_relay", side_effect=original) as post:
                    with self.assertRaises(ValueError) as caught:
                        relay.read_active_paper_series(series_id=sid, token="x"*24)
                    exc = caught.exception
                    self.assertIs(exc.__cause__, original)
                    self.assertEqual(isinstance(exc, relay.TransientCloudReadUnavailable), transient)
                    self.assertEqual(post.call_count, 2 if transient else 1)
                    evidence = relay.cloud_transport_exception_detail(exc)
                    self.assertEqual(evidence, expected)
                    self.assertNotIn("secret", json.dumps(evidence))
                    if not transient:
                        detail = launcher._terminal_writer_failure_detail(exc, "FOLLOWUP_6H24H72H", site, "VALUEERROR")
                        self.assertEqual(detail["transport_exception"], expected)
                        self.assertFalse(detail["recovery_authorized"])
                        self.assertFalse(detail["automatic_replay"])
        self.assertIsNone(relay.cloud_transport_exception_detail(ValueError("identity mismatch")))

    def assert_cloud_500_read_and_ack_recovery(self):
        from paper_evaluator import v3_paper_cloud_receipt_sync_v1 as relay
        from urllib.error import HTTPError
        sid = "PAPER-V3-20261124T140152Z"
        def http_error(code):
            return HTTPError("https://example.invalid", code, "fixture", {}, None)
        good = dict(ok=True, kind="V3_PAPER_ACTIVE_SERIES_READONLY_V1", series_id=sid,
                    status="active", strategy_revision=relay.REVISION, read_only=True,
                    orders=False, real_money_actions=False, cloud_cas_performed=False,
                    physical_release_proofs_credited=0, observed_at_utc="2026-12-02T18:00:00Z", config={})
        with patch.object(relay.time, "sleep"):
            with patch.object(relay, "_post_to_existing_relay", side_effect=[http_error(500), good]) as post:
                self.assertEqual(relay.read_active_paper_series(series_id=sid, token="x"*24)["series_id"], sid)
                self.assertEqual(post.call_count, 2)
            with patch.object(relay, "_post_to_existing_relay", side_effect=http_error(500)) as post:
                with self.assertRaises(relay.TransientCloudReadUnavailable):
                    relay.read_active_paper_series(series_id=sid, token="x"*24)
                self.assertEqual(post.call_count, 2)
            for code in (401, 403, 409):
                with patch.object(relay, "_post_to_existing_relay", side_effect=http_error(code)) as post:
                    with self.assertRaises(ValueError) as caught:
                        relay.read_active_paper_series(series_id=sid, token="x"*24)
                    self.assertIs(type(caught.exception), ValueError)
                    post.assert_called_once()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); journal = root / "journal"; journal.mkdir()
            row = dict(series_id=sid, revision=relay.REVISION, real_money_actions=False,
                       candidate_id="fixture", phase="PAPER_EXIT", event_key="TERMINAL")
            eid = hashlib.sha256("|".join(row[k] for k in ("series_id","candidate_id","phase","event_key")).encode()).hexdigest()
            (journal / (eid+".json")).write_text(json.dumps(row), encoding="utf-8")
            ack = root / "ack.json"
            kwargs = dict(journal=journal, series_id=sid, ack_file=ack, token="x"*24,
                          _released_cloud_sync_capability=relay._RELEASED_CLOUD_SYNC_NATIVE_OWNER)
            with patch.object(relay, "_post_to_existing_relay", side_effect=http_error(500)) as post:
                with self.assertRaises(relay.TransientCloudReceiptAckUnavailable):
                    relay.sync_once(**kwargs)
                post.assert_called_once()
                first = post.call_args.args[2]
                self.assertFalse(ack.exists())
            with patch.object(relay, "_post_to_existing_relay", return_value=dict(ok=True, accepted_receipts=1, series_id=sid)) as post:
                self.assertEqual(relay.sync_once(**kwargs)["status"], "V3_RECEIPTS_CLOUD_ACK_VERIFIED")
                self.assertEqual(post.call_args.args[2], first)
                self.assertEqual(json.loads(ack.read_text())["acked"], [eid])

    def assert_work_progress_and_freshness(self):
        import ast
        tree = ast.parse(Path(launcher.__file__).read_text(encoding="utf-8"))
        outer = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_run_repeated_paper")
        names = {"record_work_progress", "sweep_quotes_fresh"}
        functions = [n for n in outer.body if isinstance(n, ast.FunctionDef) and n.name in names]
        self.assertEqual({n.name for n in functions}, names)
        base = datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc)
        clock = [base]; progress = {}
        env = dict(work_progress=progress, _originalhost_wall_clock_utc=lambda: clock[0], utc=datetime.fromisoformat)
        exec(compile(ast.Module(body=functions, type_ignores=[]), "<actual-work-progress>", "exec"), env)
        record = env["record_work_progress"]; fresh = env["sweep_quotes_fresh"]
        record("FOLLOWUP_6H24H72H", {"position_checks_complete":False}, True)
        record("CLOUD_RECEIPT_ACK", {"status":"UNKNOWN", "count":1})
        self.assertEqual(progress, {})
        record("FOLLOWUP_6H24H72H", {"position_checks_complete":True}, True)
        record("CLOUD_RECEIPT_ACK", {"status":"NO_UNSYNCED_V3_RECEIPTS", "count":0})
        self.assertNotIn("ack_batch_verified_at_utc", progress)
        clock[0] += timedelta(seconds=1)
        record("CLOUD_RECEIPT_ACK", {"status":"V3_RECEIPTS_CLOUD_ACK_VERIFIED", "count":1})
        self.assertEqual(progress["position_sweep_completed_at_utc"], base.isoformat())
        self.assertEqual(progress["ack_batch_verified_at_utc"], clock[0].isoformat())
        sweep = {"positions":[{"remaining_qty":1,"last_valid_quote_at_utc":base.isoformat()}]}
        clock[0] = base + timedelta(seconds=60)
        self.assertTrue(fresh(sweep))
        self.assertFalse(fresh(sweep, 10.5))
        clock[0] += timedelta(seconds=1)
        self.assertFalse(fresh(sweep))
        sweep["positions"][0]["remaining_qty"] = 0
        self.assertTrue(fresh(sweep))

    def assert_kraken_public_budget_deferral(self):
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture
        from market_data.kraken_public_budget import KrakenPublicBudgetDeferred, KrakenPublicBudgetUnsafe
        with tempfile.TemporaryDirectory() as tmp:
            outdir = Path(tmp)
            for failure, expected in (
                (KrakenPublicBudgetDeferred('fixture slot denied'), capture.PublicOHLCDeferred),
                (KrakenPublicBudgetUnsafe('fixture unsafe state'), KrakenPublicBudgetUnsafe),
                (RuntimeError('fixture unclassified error'), RuntimeError),
            ):
                with self.subTest(failure=type(failure).__name__):
                    with patch.object(capture, 'reserve_public_request', side_effect=failure) as reserve, \
                         patch.object(capture.urllib.request, 'urlopen') as request:
                        with self.assertRaises(expected) as caught:
                            capture.capture_public_1m(pair='XBT/EUR', altname='XBTEUR', outdir=outdir)
                        self.assertIs(type(caught.exception), expected)
                        reserve.assert_called_once()
                        request.assert_not_called()
                        self.assertEqual(list(outdir.iterdir()), [])

    def assert_combined_temporary_readback_recovery(self):
        def http(status=503, remaining=None, retry_after=None):
            exc = launcher._OriginalhostReadbackHold("POWERSHELL_UNCLASSIFIED_ERROR", returncode=1)
            exc.native_diagnostics = launcher._originalhost_native_diagnostics(
                "V3_OWNER_HTTP_FAILURE_V1 " + json.dumps(dict(
                    status=status, remaining=remaining, reset_epoch=None,
                    retry_after_sec=retry_after, web_status="ProtocolError")))
            return exc

        cim = self.failure()
        cim.native_diagnostics = launcher._originalhost_native_diagnostics(
            "V3_NATIVE_GUARD_FAILURE_V1 " + json.dumps(dict(
                failed_checks=["PARENT_PROCESS", "SYSTEM_TOKEN"],
                read_failure="CIM_TIMEOUT", inventory_status="COMPLETE")))
        for second in (http(), cim, launcher._OriginalhostReadbackHold("POWERSHELL_TIMEOUT")):
            with self.subTest(second=second.detail):
                trace, statuses, calls, elapsed = self.exercise_loop(
                    [self.failure(), second, "ok", "ok"], expect_effect=True)
                self.assertEqual([x[0] for x in calls], [False, True, True, False])
                self.assertTrue(all(x[1] is None for x in calls))
                self.assertLess(elapsed, 180)
                self.assertEqual(sum(row[0] == "phase_effect" for row in trace), 1)
        for second in (http(401), http(403, remaining=1),
                       self.failure(checks=["AFTERCARE_READY", "TASK_ACTION_PIN"])):
            with self.subTest(rejected=second.detail):
                trace, statuses, calls, elapsed = self.exercise_loop([self.failure(), second])
                self.assertFalse(any(row[0] == "phase_effect" for row in trace))
                self.assertEqual(statuses[-1][0], "HOLD")
                self.assertEqual(len(calls), 2)
        trace, statuses, calls, elapsed = self.exercise_loop(
            [self.failure(), http(429, retry_after=180), "ok", "ok"], expect_effect=True)
        self.assertGreaterEqual(elapsed, 180)
        self.assertEqual(sum(row[0] == "phase_effect" for row in trace), 1)
        mixed = http()
        mixed.native_diagnostics.update(cim.native_diagnostics)
        self.assertIsNone(launcher._combined_aftercare_read_retry_at(
            mixed, datetime(2026, 12, 2, tzinfo=timezone.utc), 1))

    def assert_degraded_heartbeat_level_contract(self):
        # Exercise the actual nested heartbeat publisher without invoking any
        # native runtime, Task, authority provider or filesystem operation.
        import ast
        import os
        tree = ast.parse(Path(launcher.__file__).read_text(encoding="utf-8"))
        outer = next(n for n in tree.body
                     if isinstance(n, ast.FunctionDef) and n.name == "_run_repeated_paper")
        fn = next(n for n in outer.body
                  if isinstance(n, ast.FunctionDef) and n.name == "publish")
        rows = []
        now = datetime(2026, 12, 2, 17, 0, tzinfo=timezone.utc)
        env = dict(os=os, heartbeat=None, spec=dict(series_id="PAPER-V3-20261124T140152Z",
                   repo_sha="a"*40, bundle_sha256="b"*64, strategy_sha256="c"*64),
                   approval_sha="d"*64, deadline=None, unbounded=True,
                   UNBOUNDED_SCOPE=launcher.UNBOUNDED_SCOPE, parameter_selection=None,
                   economics_status={"status":"UNAVAILABLE","failure_class":"OSError"},
                   original_retention_status={"status":"UNAVAILABLE","next_due_monotonic":600,
                                              "archive_position_cache_limit_bytes":512*1024*1024},
                   work_progress={}, cycle_timing={"seconds": 12}, followup_queue={"status":"SELECTED","active_candidates":100,"eligible_candidates":14}, maintenance_events={}, owner_retry_at=None,
                   _originalhost_wall_clock_utc=lambda: now,
                   _replace_json=lambda path, value: rows.append(value))
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "<actual-heartbeat>", "exec"), env)
        for status in ("DEGRADED_SCANNER_INPUT", "DEGRADED_FOLLOWUP_SOURCE",
                       "DEGRADED_CLOUD_READ", "DEGRADED_CLOUD_ACK",
                       "DEGRADED_AUTHORITY_READ"):
            with self.subTest(status=status):
                env["publish"](status)
                self.assertEqual(rows[-1]["operating_level"], 3)
                self.assertEqual(rows[-1]["status"], status)
                self.assertEqual(rows[-1]["checked_at_utc"], now.isoformat())
                self.assertTrue(rows[-1]["paper_only"])
                self.assertFalse(rows[-1]["orders"])
                self.assertFalse(rows[-1]["real_money_actions"])
        env["publish"]("HEALTHY", "FOLLOWUP_DEFERRED_MODEL_NOT_FINAL")
        self.assertEqual(rows[-1]["cycle_timing"]["seconds"],12)
        self.assertEqual(rows[-1]["followup_queue"]["active_candidates"],100)
        self.assertEqual(rows[-1]["followup_queue"]["eligible_candidates"],14)
        self.assertEqual(rows[-1]["operating_level"], 2)
        self.assertEqual(rows[-1]["paper_economics"], env["economics_status"])
        self.assertEqual(rows[-1]["original_inventory_retention"],
                         {"status":"UNAVAILABLE", "archive_position_cache_limit_bytes":512*1024*1024})
        env["publish"]("HOLD")
        self.assertEqual(rows[-1]["operating_level"], 4)

    def exercise_loop(self, outcomes, expect_effect=False, cycle_case=None, bootstrap_outcomes=(), recovery_failures=None,
                      heartbeat_write_failures=0, fresh_readbacks=False):
        from datetime import timedelta
        class StopAfterProof(BaseException):
            pass
        clock = [0.0]
        expected_heartbeat_failures = heartbeat_write_failures
        trace, statuses, calls = [], [], []
        bootstrap_attempts = iter(bootstrap_outcomes)
        recovery_failures = None if recovery_failures is None else list(recovery_failures)
        now = datetime(2026, 12, 1, 7, 45, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root = Path(tmp)
            (root / "State").mkdir()
            capture = root / "capture"
            capture.mkdir()
            journal = root / "journal"
            journal.mkdir()
            spec = dict(kind=launcher.UNBOUNDED_SPEC,
                        series_id="PAPER-V3-20261124T140152Z",
                        repo_sha="a"*40, bundle_sha256="b"*64,
                        strategy_sha256="c"*64, release_root=str(root))
            params = dict(journal=journal, capture_dir=capture,
                          model_reservations=root/"reservations", ack_file=root/"ack.json")
            packet = dict(primary_decision_route=launcher.FREE_RULE_ROUTE,
                          bounded_research_scope=dict(max_observation_days=None,
                                                      max_candidates=None))
            lease = dict(scope=launcher.UNBOUNDED_SCOPE, runtime_spec=spec,
                         approval_sha256="d"*64, not_before_utc=now.isoformat(),
                         expires_at_utc=None)

            def provider(*, args, repeated=False, bootstrap=False,
                         require_fresh_aftercare=False, recovery_timeout=None):
                self.assertTrue(repeated)
                if bootstrap:
                    self.assertFalse(require_fresh_aftercare)
                    attempt = next(bootstrap_attempts, None)
                    if isinstance(attempt, BaseException):
                        self.assertTrue(all(x[0] == 'STARTING_UNVERIFIED' for x in statuses))
                        self.assertFalse(trace)
                        raise attempt
                    if isinstance(attempt, dict):
                        return attempt
                    return dict(kind="V3_PAPER_RUNTIME_BOOTSTRAP_V1",
                                runtime_lease=lease)
                calls.append((require_fresh_aftercare, recovery_timeout))
                trace.append(("readback", require_fresh_aftercare, clock[0]))
                i = len(calls)-1
                self.assertLess(i, len(outcomes), "unbounded or unexpected readback")
                outcome = outcomes[i]
                if isinstance(outcome, BaseException):
                    raise outcome
                if outcome == "late":
                    clock[0] += 181
                return dict(kind="V3_NATIVE_ONE_OWNER_POST_CAS_ORIGINALHOST_READBACK_V1",
                            runtime_lease=lease,
                            **({"observed_at_utc": (now+timedelta(seconds=clock[0])).isoformat()}
                               if fresh_readbacks else {}))

            candidate = {"candidate_id": "fixture-pending"}
            cycle_rows = []
            phase_calls = []
            backlog = cycle_case in ("candidate_backlog", "candidate_fault_backlog", "open_position_backlog", "empty_fast_backlog", "slow_core_backlog", "slow_position_ack_backlog", "followup_pressure")
            fast_backlog = cycle_case in ("open_position_backlog", "empty_fast_backlog", "slow_core_backlog", "slow_position_ack_backlog", "followup_pressure")
            open_position = cycle_case in ("open_position_backlog", "slow_position_ack_backlog", "followup_pressure")
            followup_pressure = cycle_case == "followup_pressure"
            backlog_count = 5 if followup_pressure else 9
            pending_trade = [False]
            faults = cycle_case == "candidate_fault_backlog"
            followup_times = []
            admitted, followups, seen_backlog = [], [], set()
            if backlog:
                from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
                event_dir = root / "State/v2r4-ws-shadow-events"
                event_dir.mkdir()
                # Nine queued originals, initially 120 seconds old at most.
                # The actual scanner input prioritizes the freshest canonical original.
                for i in range(backlog_count):
                    stamp = now - timedelta(seconds=(60 if followup_pressure else 120) - i*12)
                    pair = f"C{i}/EUR"
                    event = dict(kind="V2R4_WS_SHADOW_DISCOVERY", schema_version=1,
                        shadow_only=True, paper_only=True, real_money_actions_enabled=False,
                        fresh_recheck_invoked=False, next_action="SHADOW_OBSERVE_ONLY",
                        pair=pair, observed_at_utc=stamp.isoformat(),
                        source_pair_received_at_utc=stamp.isoformat(),
                        source_snapshot_written_at_utc=stamp.isoformat(), last_eur=1.0,
                        returns={}, reasons=[])
                    (event_dir / f"{stamp:%Y%m%dT%H%M%S.%fZ}-C{i}-EUR.json").write_text(json.dumps(event))
                public_reads = [0]
                def public_call(*args, **kwargs):
                    clock[0] += 1 if fast_backlog else 4
                    public_reads[0] += 1
                    if faults and public_reads[0] == 4:
                        raise OSError("simulated Kraken read outage")
                    return {"error": [], "result": {}}
                def ticker(*args, **kwargs):
                    clock[0] += 1 if fast_backlog else 4
                    return {}
                def plan(**kwargs):
                    return {"review_preflights":[{"eligible_for_full_model_review":True}],
                            "selected_candidates": kwargs["scanner_events"]}
                for name, value in (
                    ("http_json", public_call), ("kraken_ticker", ticker),
                    ("online_eur_universe", lambda _: [{"symbol":f"C{i}/EUR","altname":f"C{i}EUR"} for i in range(backlog_count)]),
                    ("fetch_public_entry_evidence", lambda *a, **k: (k["loader"]("fixture", 1), k["loader"]("fixture", 5))),
                    ("verified_spot_metadata", lambda *a, **k: {}),
                    ("plan_writer_preflight", plan)):
                    stack.enter_context(patch.object(scanner, name, value))
            if cycle_case:
                launcher._scanner_candidate_capture(capture, spec["series_id"], candidate["candidate_id"]).write_text(json.dumps(candidate))
                (root / "State/v2r4-ws-shadow-heartbeat.json").write_text(json.dumps({
                    "kind": "V2R4_WS_SHADOW_HEARTBEAT_V1", "status": "HEALTHY",
                    "paper_only": True, "real_money_actions": False, "checked_at_utc": now.isoformat()}))

            def inventory(*unused):
                trace.append(("inventory", clock[0]))
                if recovery_failures and recovery_failures[0][0] == "inventory":
                    raise recovery_failures.pop(0)[1]
                result = dict(seen=set(seen_backlog), research_pending=({candidate["candidate_id"]} | seen_backlog) if backlog else {candidate["candidate_id"]} if cycle_case and (cycle_case != "position_quote_stale_without_candidate" or cycle_rows) else set(), positions=[],
                            conflicts=[], pending_trade_event_ids=["fixture-fill"] if pending_trade[0] else [],
                            acked_without_local=[])
                if followup_pressure:
                    result["by"] = {candidate["candidate_id"]: [
                        {"phase":"PAPER_FILL", "result":"PAPER_FILLED",
                         "known_at_utc":(now-timedelta(hours=7)).isoformat()}]}
                return result

            def scanner_input(**kwargs):
                if backlog:
                    return scanner.prepare_next_scanner_input(**kwargs)
                if cycle_rows:
                    return None
                if cycle_case == "scanner_failure":
                    raise OSError("fixture scanner input unavailable")
                if cycle_case == "position_priority_during_prepare":
                    clock[0] += 32
                    kwargs["before_public_read"](31.5)
                    self.fail("ticker admitted without remaining request budget")
                if cycle_case == "position_quote_stale_without_candidate":
                    clock[0] += 65
                    return None
                if cycle_case in ("position_priority_after_prepare", "position_priority_followup"):
                    clock[0] += 52
                    if cycle_case == "position_priority_followup":
                        return None
                    kwargs["attempted"].add("fixture-expired")
                return {"candidate_id": "fixture-expired"}, {}

            def dispatch(**kwargs):
                kwargs["originalhost_release_readback"]()
                trace.append(("phase_effect", clock[0]))
                if recovery_failures is not None:
                    phase = kwargs["phase"]
                    trace.append(("phase", phase, clock[0]))
                    if recovery_failures and recovery_failures[0][0] == phase:
                        outcome = recovery_failures.pop(0)[1]
                        if isinstance(outcome, Exception):
                            raise outcome
                        return outcome
                    if kwargs.get("position_sweep"):
                        return dict(position_checks_complete=True, new_intake_allowed_before_recheck=True, positions=[])
                    if phase == "CLOUD_RECEIPT_ACK":
                        return dict(status="NO_UNSYNCED_V3_RECEIPTS", count=0)
                    raise StopAfterProof("unexpected phase")
                if cycle_case:
                    phase_calls.append(kwargs["phase"])
                    if backlog:
                        if kwargs.get("position_sweep"):
                            clock[0] += 50 if cycle_case == "slow_core_backlog" else (1 if fast_backlog else 4)
                        elif kwargs["phase"] == "CLOUD_RECEIPT_ACK":
                            clock[0] += 52 if cycle_case == "slow_position_ack_backlog" and len(phase_calls)==2 else (1 if fast_backlog else 4)
                            pending_trade[0] = False
                            scanner_path = root / "State/v2r4-ws-shadow-heartbeat.json"
                            current = json.loads(scanner_path.read_text())
                            current["checked_at_utc"] = (now+timedelta(seconds=clock[0])).isoformat()
                            scanner_path.write_text(json.dumps(current))
                        elif kwargs["phase"] == "FIRST_SCANNER_MODEL_P4":
                            clock[0] += 54 if followup_pressure else (1 if fast_backlog else 10)
                            original = kwargs["candidate"]
                            cid = original["candidate_id"]
                            self.assertNotIn(cid, seen_backlog)
                            age = (now+timedelta(seconds=clock[0])-datetime.fromisoformat(original["event_time_utc"])).total_seconds()
                            self.assertLessEqual(age, 600)
                            admitted.append((cid, age))
                            seen_backlog.add(cid)
                            if faults and len(admitted) == 1:
                                raise OSError("simulated exception after durable original")
                            if open_position and len(admitted)==1:
                                pending_trade[0] = True
                                return dict(status="FIRST_SCANNER_FREE_RULE_P4_DURABLE_WAIT_FOR_FOLLOWUP",
                                            paper_entry_receipt_verified_local=True,
                                            p4_decision="BUY_SCOUT")
                            return dict(status="FIRST_SCANNER_FREE_RULE_P4_DURABLE_WAIT_FOR_FOLLOWUP",
                                        paper_entry_receipt_verified_local=False,
                                        paper_entry_status="NO_BUY_NO_PAPER_FILL_AS_EXPECTED",
                                        p4_decision="REJECT")
                        else:
                            clock[0] += 8
                            followups.append((kwargs["candidate"]["candidate_id"], len(admitted)))
                            followup_times.append(clock[0])
                            if faults and kwargs["candidate"]["candidate_id"] == followups[0][0]:
                                raise ValueError("different captured prices for same closed 1m")
                    if kwargs.get("position_sweep"):
                        positions = ([{"remaining_qty": 1, "last_valid_quote_at_utc": (now+timedelta(seconds=clock[0])).isoformat()}]
                                     if open_position or cycle_case in ("position_quote_stale", "position_quote_stale_after_scan", "position_priority_before_prepare", "position_priority_after_prepare", "position_priority_followup", "position_priority_during_prepare", "position_priority_ack_pending", "position_quote_stale_without_candidate") else [])
                        return dict(position_checks_complete=True, new_intake_allowed_before_recheck=not pending_trade[0],
                                    new_intake_requires_ack_recheck=pending_trade[0], positions=positions,
                                    **({"strategy_checks_complete":not kwargs.get("protection_recheck_only",False),
                                        "strategy_optional_pending_count":0,
                                        "protection_recheck_only":kwargs.get("protection_recheck_only",False)}
                                       if cycle_case=="slow_position_ack_backlog" else {}),
                                    **({"research":{"optional_horizons":{"horizons":{"overdue":1}}},
                                        "position_checks_at_decision_complete":True,
                                        "strategy_authority_verified":True}
                                       if followup_pressure else {}))
                    if kwargs["phase"] == "CLOUD_RECEIPT_ACK":
                        if cycle_case in ("position_quote_stale", "position_quote_stale_after_scan", "position_priority_before_prepare", "position_priority_after_prepare", "position_priority_followup", "position_priority_during_prepare", "position_priority_ack_pending", "position_quote_stale_without_candidate"):
                            if cycle_case == "position_quote_stale" and not cycle_rows:
                                clock[0] += 65
                            elif cycle_case in ("position_priority_before_prepare", "position_priority_ack_pending") and len(phase_calls) == 2:
                                clock[0] += 52
                            scanner_path = root / "State/v2r4-ws-shadow-heartbeat.json"
                            scanner = json.loads(scanner_path.read_text())
                            scanner["checked_at_utc"] = (now+timedelta(seconds=clock[0])).isoformat()
                            scanner_path.write_text(json.dumps(scanner))
                        if cycle_case == "position_priority_ack_pending" and len(phase_calls) == 2:
                            return dict(status="V3_RECEIPTS_CLOUD_ACK_VERIFIED", count=30)
                        return dict(status="NO_UNSYNCED_V3_RECEIPTS", count=0)
                    if kwargs["phase"] == "FIRST_SCANNER_MODEL_P4":
                        if cycle_case == "position_quote_stale_after_scan":
                            clock[0] += 65
                            return dict(status="FIRST_SCANNER_FREE_RULE_P4_DURABLE_WAIT_FOR_FOLLOWUP",
                                        paper_entry_receipt_verified_local=False)
                        return dict(status="FIRST_SCANNER_RULE_OR_SOURCE_INCOMPLETE_HOLD")
                    return dict(status="NONCANARY_FOLLOWUP_HOLD_MODEL_NOT_FINAL_NO_AUTOMATIC_SPEND_OR_FOLLOWUP")
                raise StopAfterProof()

            def publish(path, payload):
                nonlocal heartbeat_write_failures
                if payload.get("kind") == "V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1":
                    if heartbeat_write_failures:
                        heartbeat_write_failures -= 1
                        raise RuntimeError("unclassified heartbeat write failure")
                    statuses.append((payload["status"], payload.get("cycle_status")))
                    if payload["status"] == "STARTING_UNVERIFIED":
                        self.assertFalse(payload["authority_verified"])
                        if payload.get("cycle_status") == "WAITING_FOR_BOOTSTRAP_AUTHORITY":
                            self.assertIn("recovery_retry_at_utc", payload)
                    if payload["status"] == "DEGRADED_AUTHORITY_READ":
                        self.assertIn("recovery_retry_at_utc", payload)
                    if payload.get("failure_detail", {}).get("kind") == "V3_WRITER_RECOVERY_OBSERVATION_V1":
                        self.assertNotIn("recovery_authorized", payload["failure_detail"])
                    path.write_text(json.dumps(payload), encoding="utf-8")
                    if recovery_failures is not None and not recovery_failures and payload.get("cycle_status") == "HOLD_ORIGINAL_SCANNER_HEARTBEAT":
                        self.assertIn("ack_cycle_completed_at_utc", payload["work_progress"])
                        self.assertIn("authorized_cycle_completed_at_utc", payload["work_progress"])
                        if expected_heartbeat_failures:
                            self.assertEqual(next(row["observations"] for row in payload["maintenance_events"]
                                                  if row["code"] == "HEARTBEAT_PUBLICATION"), expected_heartbeat_failures)
                        raise StopAfterProof()
                    if faults and payload.get("status") in ("HEALTHY", "DEGRADED_FOLLOWUP_SOURCE", "DEGRADED_SCANNER_INPUT"):
                        cycle_rows.append(payload)
                        if len(admitted) == 9 and len(cycle_rows) >= 30:
                            raise StopAfterProof()
                    elif backlog:
                        if "seconds" in payload.get("cycle_timing",{}):
                            cycle_rows.append(payload)
                            if len(admitted) == backlog_count and len(followups) >= 3:
                                raise StopAfterProof()
                    elif cycle_case and payload.get("cycle_status") in (
                            "FOLLOWUP_DEFERRED_MODEL_NOT_FINAL", "POSITION_QUOTES_STALE_RECHECK_REQUIRED",
                            "POSITION_PRIORITY_CANDIDATE_DEFERRED", "POSITION_PRIORITY_FOLLOWUP_DEFERRED",
                            "SCANNER_ORIGINAL_EXPIRED_NO_REPLAY"):
                        cycle_rows.append(payload)
                        if len(cycle_rows) == 2:
                            raise StopAfterProof()
                elif payload.get("kind") == "V3_ORIGINALHOST_LOCAL_ERROR_V2":
                    path.write_text(json.dumps(payload), encoding="utf-8")
                elif backlog and payload.get("kind") == "CANONICAL_CANDIDATE_HANDOFF_V1":
                    path.write_text(json.dumps(payload), encoding="utf-8")

            for name, value in (
                    ("ORIGINALHOST_TRADING_ROOT", str(root)),
                    ("_one_canary_owner", lambda *_: contextlib.nullcontext()),
                    ("_originalhost_wall_clock_utc", lambda: now+timedelta(seconds=clock[0])),
                    ("authenticated_originalhost_release_provider", provider),
                    ("position_inventory", inventory),
                    ("active_followup_candidates", lambda inv, *a: set(inv["research_pending"])),
                    ("dispatch_from_original_windows_one_shot", dispatch),
                    ("_replace_json", publish)):
                stack.enter_context(patch.object(launcher, name, value))
            stack.enter_context(patch.object(launcher.time, "monotonic", lambda: clock[0]))
            stack.enter_context(patch.object(launcher.time, "sleep",
                                            lambda seconds: clock.__setitem__(0, clock[0]+seconds)))
            if faults:
                stack.enter_context(patch.object(launcher, "_publish_optional_position_report", side_effect=OSError("report unavailable")))
            if cycle_case:
                stack.enter_context(patch.object(launcher, "prepare_next_scanner_input", scanner_input))
                stack.enter_context(patch.object(launcher, "_scanner_expiry_is_durable", return_value=cycle_case == "expired"))
                stack.enter_context(patch.object(launcher, "_PAPER_ECONOMICS_SOURCES", {}, create=True))
            expected = StopAfterProof if expect_effect else ((launcher.CloudReleaseGuardError if isinstance(bootstrap_outcomes[-1], dict) else type(bootstrap_outcomes[-1])) if bootstrap_outcomes else launcher._OriginalhostReadbackHold)
            with self.assertRaises(expected) as caught:
                launcher._run_repeated_paper(args=object(), spec=spec,
                                             params=params, packet=packet, token="fixture")
            if not expect_effect and bootstrap_outcomes:
                self.assertEqual(statuses[-1], ('HOLD', 'HOLD_BOOTSTRAP_AUTHORITY'))
                self.assertFalse(trace)
                self.assertFalse(calls)
            elif not expect_effect:
                hb_raw = (root / "State/v3-paper-single-writer-heartbeat.json").read_bytes()
                hb = json.loads(hb_raw)
                error = json.loads((root / "State/v3-paper-originalhost-readback-error.json").read_bytes())
                self.assertEqual(error["terminal_heartbeat_sha256"], hashlib.sha256(hb_raw).hexdigest())
                self.assertEqual(error["failure"], hb["failure_detail"])
                self.assertEqual(error["native"], caught.exception.native_diagnostics)
                self.assertIsNone(error["retry_at_utc"])
                if "late" in outcomes:
                    self.assertEqual(error["native"], outcomes[0].native_diagnostics)
            if backlog:
                self.assertEqual(len(admitted), backlog_count)
                self.assertEqual(len(seen_backlog), backlog_count)
                self.assertGreaterEqual(len(followups), 3, (followups, admitted, statuses[-30:]))
                if faults:
                    self.assertGreaterEqual(len(cycle_rows), 30)
                    self.assertTrue(all("ack_cycle_completed_at_utc" in r["work_progress"] for r in cycle_rows))
                    self.assertTrue(all("authorized_cycle_completed_at_utc" in r["work_progress"] for r in cycle_rows))
                    self.assertNotIn(("DEGRADED_FOLLOWUP_SOURCE", "WAITING_FOR_ORIGINAL_STATE_RECONCILIATION"), statuses)
                    repeated = [t for (cid, _), t in zip(followups, followup_times) if cid == followups[0][0]]
                    self.assertTrue(all(b-a >= 300 for a,b in zip(repeated,repeated[1:])))
                elif followup_pressure:
                    reserved = [r for r in cycle_rows if r["cycle_timing"].get("followup_priority_turn")]
                    self.assertTrue(reserved)
                    self.assertTrue(all(r["cycle_timing"]["scanner_dispatches"] == 0 for r in reserved))
                    self.assertTrue(any(r["cycle_timing"]["followup_dispatched"] for r in reserved))
                    self.assertTrue(any(cid == candidate["candidate_id"] and n < backlog_count for cid,n in followups))
                    self.assertTrue(any(r["cycle_timing"]["scanner_dispatches"] > 0 for r in cycle_rows))
                else:
                    self.assertEqual([n for _, n in followups[:3]], [9, 9, 9])
                    self.assertEqual(len({cid for cid, _ in followups[:3]}), 3)
                if faults:
                    self.assertEqual(len({cid for cid, _ in followups[:3]}), 3)
                self.assertTrue(all("ack_cycle_completed_at_utc" in row["work_progress"] for row in cycle_rows))
                if fresh_readbacks:
                    self.assertGreater(len(phase_calls), len(calls)*2)
                    if fast_backlog and not followup_pressure:
                        self.assertTrue(any(row["cycle_timing"]["scanner_dispatches"] > 1 for row in cycle_rows))
                    elif not followup_pressure:
                        # Slower requests must yield rather than assume the
                        # next full public timeout fits the heartbeat window.
                        self.assertTrue(all(row["cycle_timing"]["seconds"] < 100 for row in cycle_rows))
                    self.assertTrue(all(row["cycle_timing"]["authenticated_host_reads"] <= 2
                                        for row in cycle_rows))
                    # Between every two scanner effects is a verified ACK.
                    scan_indices = [i for i, phase in enumerate(phase_calls) if phase == "FIRST_SCANNER_MODEL_P4"]
                    self.assertTrue(all("CLOUD_RECEIPT_ACK" in phase_calls[a+1:b]
                                        for a,b in zip(scan_indices, scan_indices[1:])))
                    self.assertLess(admitted[0][1], 110 if followup_pressure else 100 if cycle_case in ("slow_core_backlog","slow_position_ack_backlog") else 60)  # freshest original
                    if cycle_case == "slow_position_ack_backlog":
                        self.assertEqual(phase_calls[:4],["FOLLOWUP_6H24H72H","CLOUD_RECEIPT_ACK",
                            "FOLLOWUP_6H24H72H","FIRST_SCANNER_MODEL_P4"])
                        self.assertTrue(any("POSITION_RECHECK" in row["cycle_timing"]["phase_seconds"] for row in cycle_rows))
                        self.assertTrue(all("strategy_sweep_completed_at_utc" in row["work_progress"] for row in cycle_rows))
                    if open_position:
                        self.assertIn("FOLLOWUP_6H24H72H",phase_calls[scan_indices[0]+1:scan_indices[1]])
                        self.assertFalse(pending_trade[0])
            elif cycle_case:
                self.assertEqual(len(cycle_rows), 2)
                first, recovered = cycle_rows
                self.assertEqual(first["status"], "DEGRADED_SCANNER_INPUT" if cycle_case == "scanner_failure" else "DEGRADED_FOLLOWUP_SOURCE" if cycle_case in ("position_quote_stale", "position_quote_stale_after_scan", "position_quote_stale_without_candidate") else "HEALTHY")
                if cycle_case in ("position_quote_stale", "position_quote_stale_without_candidate"):
                    self.assertEqual(first["failure_detail"]["reported_code"], "POSITION_QUOTES_STALE_RECHECK_REQUIRED")
                    self.assertEqual(phase_calls, ["FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK", "FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK", "FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK"])
                elif cycle_case == "position_quote_stale_after_scan":
                    self.assertEqual(first["failure_detail"]["reported_code"], "POSITION_QUOTES_STALE_RECHECK_REQUIRED")
                    self.assertEqual(phase_calls, ["FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK", "FIRST_SCANNER_MODEL_P4", "CLOUD_RECEIPT_ACK", "FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK", "FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK"])
                elif cycle_case.startswith("position_priority_"):
                    self.assertEqual(first["cycle_status"], "POSITION_PRIORITY_FOLLOWUP_DEFERRED" if cycle_case == "position_priority_followup" else "POSITION_PRIORITY_CANDIDATE_DEFERRED")
                    self.assertNotIn("failure_detail", first)
                    expected = ["FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK", "FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK", "FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK"]
                    self.assertEqual(phase_calls, expected)
                    self.assertEqual(clock[0], 32 if cycle_case == "position_priority_during_prepare" else 52)
                elif cycle_case == "scanner_failure":
                    self.assertEqual(first["failure_detail"]["reported_code"], "HOLD_ORIGINAL_SCANNER_INPUT")
                else:
                    self.assertNotIn("failure_detail", first)
                if cycle_case in ("position_quote_stale", "position_quote_stale_after_scan", "position_quote_stale_without_candidate"):
                    self.assertEqual(clock[0], 65)  # no avoidable idle before the next protected sweep
                self.assertEqual(recovered["status"], "HEALTHY")
                self.assertNotIn("failure_detail", recovered)
                self.assertIn("position_sweep_completed_at_utc", recovered["work_progress"])
                self.assertIn("ack_cycle_completed_at_utc", recovered["work_progress"])
        return trace, statuses, calls, clock[0]

    def test_unknown_multi_boundary_failures_reconcile_before_work(self):
        class UnknownFixture(Exception):
            pass
        failures = [
            ("inventory", UnknownFixture()),
            ("FOLLOWUP_6H24H72H", UnknownFixture()),
            ("CLOUD_RECEIPT_ACK", UnknownFixture()),
            ("CLOUD_RECEIPT_ACK", {"status": "UNCONFIRMED", "count": 0}),
        ]
        trace, statuses, calls, elapsed = self.exercise_loop(
            ["ok"] * 20, expect_effect=True, recovery_failures=failures,
            bootstrap_outcomes=[UnknownFixture()] * 6)
        self.assertGreater(elapsed, 180)
        self.assertEqual(sum(row[0] == "inventory" for row in trace), 5)
        self.assertEqual(sum(status[1] == "WAITING_FOR_ORIGINAL_STATE_RECONCILIATION"
                             for status in statuses), 3)
        self.assertIn(("DEGRADED_FOLLOWUP_SOURCE", "POSITION_SWEEP_UNCONFIRMED"), statuses)
        self.assertEqual(statuses[-1][1], "HOLD_ORIGINAL_SCANNER_HEARTBEAT")
        self.assertEqual([x[1] for x in trace if x[0] == "phase"],
                         ["FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK",
                          "FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK", "FOLLOWUP_6H24H72H",
                          "CLOUD_RECEIPT_ACK"])
        self.assertTrue(all(not call[0] for call in calls))

    def test_bootstrap_read_only_outage_retries_without_effect_before_authority(self):
        def http(status, remaining=None, retry_after=None):
            exc = launcher._OriginalhostReadbackHold("POWERSHELL_UNCLASSIFIED_ERROR", returncode=1)
            exc.native_diagnostics = launcher._originalhost_native_diagnostics(
                "V3_OWNER_HTTP_FAILURE_V1 " + json.dumps(dict(
                    status=status, remaining=remaining, reset_epoch=None,
                    retry_after_sec=retry_after, web_status="ProtocolError")))
            return exc
        cim = self.failure()
        cim.native_diagnostics = launcher._originalhost_native_diagnostics(
            "V3_NATIVE_GUARD_FAILURE_V1 " + json.dumps(dict(
                failed_checks=["PARENT_PROCESS", "SYSTEM_TOKEN"],
                read_failure="CIM_TIMEOUT", inventory_status="COMPLETE")))
        trace, _, _, elapsed = self.exercise_loop(
            ["ok", "ok"], expect_effect=True,
            bootstrap_outcomes=[http(503)] * 6 + [http(429, 0, 360), cim])
        self.assertGreaterEqual(elapsed, 361)
        self.assertEqual(sum(row[0] == "phase_effect" for row in trace), 1)
        for denied in (http(401), http(403, 1), self.failure(checks=["AFTERCARE_READY", "TASK_ACTION_PIN"]),
                       launcher.CloudReleaseGuardError("EXPECTED_RELEASE_IDENTITY_INVALID")):
            self.exercise_loop([], bootstrap_outcomes=[denied])
        self.exercise_loop([], bootstrap_outcomes=[{"kind": "V3_PAPER_RUNTIME_BOOTSTRAP_V1", "runtime_lease": {"scope": "wrong"}}])

    def test_combined_candidate_and_report_errors_preserve_core_progress(self):
        self.exercise_loop([self.failure("HEARTBEAT_WAIT"), "ok"] + ["ok"] * 400,
                           expect_effect=True, cycle_case="candidate_fault_backlog")

    def test_valid_scanner_backlog_preserves_deadlines_and_wait_rotation(self):
        self.exercise_loop(["ok"] * 100, expect_effect=True, cycle_case="candidate_backlog", fresh_readbacks=True)

    def test_empty_position_fast_backlog_allows_multiple_serial_decisions(self):
        self.exercise_loop(["ok"] * 100, expect_effect=True, cycle_case="empty_fast_backlog", fresh_readbacks=True)

    def test_slow_verified_empty_core_publishes_progress_and_does_not_starve_intake(self):
        self.exercise_loop(["ok"] * 100, expect_effect=True, cycle_case="slow_core_backlog", fresh_readbacks=True)

    def test_open_positions_and_new_fill_allow_serial_acknowledged_scanner_decisions(self):
        self.exercise_loop(["ok"] * 100, expect_effect=True, cycle_case="open_position_backlog", fresh_readbacks=True)

    def test_continuous_scanner_pressure_allows_due_followup_before_backlog_exhaustion(self):
        self.exercise_loop(["ok"] * 100, expect_effect=True, cycle_case="followup_pressure", fresh_readbacks=True)

    def test_slow_ack_with_open_positions_rechecks_protection_before_intake(self):
        self.exercise_loop(["ok"] * 100, expect_effect=True, cycle_case="slow_position_ack_backlog", fresh_readbacks=True)

    def test_cycle_restriction_retained_and_recovered_without_restart(self):
        for case in ("scanner_failure", "expired", "position_quote_stale", "position_quote_stale_after_scan",
                     "position_priority_before_prepare", "position_priority_after_prepare", "position_priority_followup",
                     "position_priority_during_prepare", "position_priority_ack_pending", "position_quote_stale_without_candidate"):
            with self.subTest(case=case):
                self.exercise_loop(["ok"] * 12, expect_effect=True, cycle_case=case)

    def test_staggered_restarts_require_full_fresh_readback_before_effect(self):
        trace, statuses, calls, elapsed = self.exercise_loop(
            [self.failure(), self.failure("READY", "RESTART_WAIT"), "ok", "ok"],
            expect_effect=True)
        self.assertEqual([x[0] for x in calls], [False, True, True, False])
        self.assertTrue(all(x[1] is None for x in calls))
        self.assertIsNone(calls[3][1])
        self.assertEqual(sum(row[0] == "phase_effect" for row in trace), 1)
        self.assertEqual(sum(row[0] == "inventory" for row in trace), 2)
        self.assertIn(("DEGRADED_AUTHORITY_READ", "WAITING_FOR_AFTERCARE_RESTART_RECOVERY"), statuses)
        self.assertEqual(elapsed, 20)

    def test_heartbeat_wait_requires_full_recheck_before_effect(self):
        trace, statuses, calls, elapsed = self.exercise_loop(
            [self.failure("HEARTBEAT_WAIT"), "ok", "ok"], expect_effect=True)
        self.assertEqual([x[0] for x in calls], [False, True, False])
        self.assertEqual(sum(row[0] == "phase_effect" for row in trace), 1)
        self.assertIn(("DEGRADED_AUTHORITY_READ", "WAITING_FOR_AFTERCARE_RESTART_RECOVERY"), statuses)
        self.assertEqual(elapsed, 5)

    def test_persistent_restart_recovers_after_old_attempt_and_time_limits(self):
        trace, statuses, calls, elapsed = self.exercise_loop(
            [self.failure() for _ in range(9)] + ["ok", "ok"], expect_effect=True)
        self.assertEqual(len(calls), 11)
        self.assertGreater(elapsed, 180)
        self.assertTrue(all(x[0] for x in calls[1:-1]))
        self.assertFalse(calls[-1][0])
        self.assertEqual(sum(row[0] == "phase_effect" for row in trace), 1)

    def test_security_violation_during_wait_cannot_switch_recovery_path(self):
        trace, statuses, calls, _ = self.exercise_loop(
            [self.failure(), self.failure(checks=["AFTERCARE_READY", "TASK_ACTION_PIN"])])
        self.assertEqual(len(calls), 2)
        self.assertFalse(any(row[0] == "phase_effect" for row in trace))
        self.assertEqual(statuses[-1][0], "HOLD")

    def test_unknown_aftercare_evidence_rechecks_without_relaxing_authority(self):
        trace, statuses, calls, elapsed = self.exercise_loop(
            [self.failure("UNKNOWN"), "ok", "ok"], expect_effect=True)
        self.assertEqual([x[0] for x in calls], [False, True, False])
        self.assertGreaterEqual(elapsed, 5)
        self.assertEqual(sum(row[0] == "phase_effect" for row in trace), 1)
        self.assertIn(("DEGRADED_AUTHORITY_READ", "WAITING_FOR_AFTERCARE_RESTART_RECOVERY"), statuses)

    def test_unclassified_and_invalid_readonly_results_recover_without_exit(self):
        unknown = launcher._OriginalhostReadbackHold("POWERSHELL_UNCLASSIFIED_ERROR", returncode=1)
        malformed = launcher._OriginalhostReadbackHold("POWERSHELL_REPORT_JSON_HOLD", returncode=0)
        trace, statuses, calls, elapsed = self.exercise_loop(
            [unknown, malformed, "ok"], expect_effect=True,
            bootstrap_outcomes=[unknown, malformed] * 4)
        self.assertGreater(elapsed, 120)
        self.assertEqual(sum(row[0] == "phase_effect" for row in trace), 1)
        self.assertTrue(all(not call[0] for call in calls))
        self.assertIn(("DEGRADED_AUTHORITY_READ", "WAITING_TO_RECHECK_HOST_READBACK"), statuses)
        trace, statuses, calls, elapsed = self.exercise_loop(
            [self.failure(), unknown, malformed, "ok", "ok"], expect_effect=True)
        self.assertEqual([x[0] for x in calls], [False, True, True, True, False])
        self.assertEqual(sum(row[0] == "phase_effect" for row in trace), 1)

    def test_combined_incomplete_guard_reads_recover_without_effect_or_restart(self):
        failures = []
        for inventory, read_error, checks in (
                ("UNREADABLE", None, ["TASK_RUNNING", "PARENT_PROCESS", "SYSTEM_TOKEN"]),
                ("COMPLETE", "CIM_OTHER", ["OLD_INTAKE_DISABLED", "PARENT_PROCESS", "SYSTEM_TOKEN"]),
                ("COMPLETE", "CIM_TIMEOUT", ["PARENT_PROCESS", "SYSTEM_TOKEN", "TASK_ACTION_PIN"])):
            exc = launcher._OriginalhostReadbackHold("POWERSHELL_REPORTED_FIXED_CODE",
                reported_code="V3_PAPER_ACTUAL_NATIVE_TASK_PROCESS_SOURCE_HOLD", returncode=1)
            exc.native_diagnostics = launcher._originalhost_native_diagnostics(
                "V3_NATIVE_GUARD_FAILURE_V1 " + json.dumps(dict(inventory_status=inventory,
                    read_failure=read_error, failed_checks=checks)))
            failures.append(exc)
        trace, statuses, calls, elapsed = self.exercise_loop(failures + ["ok"], expect_effect=True)
        self.assertTrue(all(not call[0] for call in calls))
        self.assertGreaterEqual(elapsed, 35)
        self.assertEqual(sum(row[0] == "phase_effect" for row in trace), 1)
        self.assertIn(("DEGRADED_AUTHORITY_READ", "WAITING_FOR_NATIVE_GUARD_READ_RECOVERY"), statuses)

    def test_failed_heartbeat_publication_is_not_writer_veto(self):
        trace, statuses, _, _ = self.exercise_loop(
            ["ok"] * 4, expect_effect=True, recovery_failures=[],
            heartbeat_write_failures=2)
        self.assertTrue(any(row[0] == "phase" and row[1] == "CLOUD_RECEIPT_ACK" for row in trace))

    def test_late_success_after_readback_still_requires_fresh_phase_authority(self):
        trace, statuses, calls, _ = self.exercise_loop(
            [self.failure(), "late", "ok"], expect_effect=True)
        self.assertEqual(len(calls), 3)
        self.assertEqual([x[0] for x in calls], [False, True, False])
        self.assertEqual(sum(row[0] == "phase_effect" for row in trace), 1)

    def test_readback_provider_passes_explicit_pinned_package_root_in_both_modes(self):
        from pathlib import Path
        from types import SimpleNamespace
        args = SimpleNamespace(runtime_spec="spec", approval_json="approval",
                               approval_cms="cms", admission_json="admission",
                               admission_sha256="a"*64, expected_source_sha="b"*40,
                               host_receipt="receipt", host_cms="reader")
        expected_root = Path(launcher.__file__).absolute().parents[1]
        with patch.object(launcher.subprocess, "run",
                          return_value=SimpleNamespace(returncode=0, stdout="{}", stderr="")) as run:
            for bootstrap, mode in ((True, "PaperRuntimeBootstrap"),
                                    (False, "PaperHostReadback")):
                with self.subTest(mode=mode):
                    launcher.authenticated_originalhost_release_provider(
                        args=args, repeated=True, bootstrap=bootstrap)
                    command = run.call_args.args[0]
                    self.assertEqual(command.count("-PackageRoot"), 1)
                    self.assertEqual(command[command.index("-PackageRoot")+1],
                                     str(expected_root))
                    self.assertEqual(command[command.index("-File")+1],
                                     str(expected_root / "tools/v3-one-time-release.ps1"))
                    self.assertEqual(command[command.index("-Mode")+1], mode)
            self.assertEqual(run.call_count, 2)

    def test_readback_provider_propagates_strict_switch_and_bounded_timeout(self):
        from types import SimpleNamespace
        args = SimpleNamespace(runtime_spec="spec", approval_json="approval",
                               approval_cms="cms", admission_json="admission",
                               admission_sha256="a"*64, expected_source_sha="b"*40,
                               host_receipt="receipt", host_cms="reader")
        with patch.object(launcher.subprocess, "run",
                          return_value=SimpleNamespace(returncode=0, stdout="{}", stderr="")) as run:
            launcher.authenticated_originalhost_release_provider(
                args=args, repeated=True, require_fresh_aftercare=True, recovery_timeout=19)
            self.assertIn("-RequireFreshAftercare", run.call_args.args[0])
            self.assertEqual(run.call_args.kwargs["timeout"], 19)
            with self.assertRaises(ValueError):
                launcher.authenticated_originalhost_release_provider(
                    args=args, repeated=True, bootstrap=True, require_fresh_aftercare=True)
            self.assertEqual(run.call_count, 1)


class PaperRoutineStopRequestTests(unittest.TestCase):
    def setUp(self):
        started = datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)
        now = started + timedelta(seconds=30)
        self.runtime = dict(pid=42, series_id="PAPER-V3-20261124T140152Z",
                            commit="a" * 40, approval_sha="b" * 64, started=started, now=now)
        self.request = dict(kind="V3_PAPER_ROUTINE_STOP_REQUEST_V1", pid=42,
                            series_id=self.runtime["series_id"], release_commit=self.runtime["commit"],
                            runtime_approval_sha256=self.runtime["approval_sha"],
                            requested_at_utc=now.isoformat())

    def test_exact_current_writer(self):
        self.assertTrue(launcher._routine_stop_request_matches(self.request, **self.runtime))

    def test_pid_reuse_does_not_carry_stop_across_start(self):
        restarted = dict(self.runtime, started=self.runtime["now"] + timedelta(seconds=1),
                         now=self.runtime["now"] + timedelta(seconds=2))
        self.assertFalse(launcher._routine_stop_request_matches(self.request, **restarted))

    def test_wrong_runtime_or_malformed_request_is_ignored(self):
        for changed in ({"pid": True}, {"release_commit": "c" * 40},
                        {"runtime_approval_sha256": "c" * 64},
                        {"requested_at_utc": "invalid"}):
            with self.subTest(changed=changed):
                self.assertFalse(launcher._routine_stop_request_matches(
                    dict(self.request, **changed), **self.runtime))
