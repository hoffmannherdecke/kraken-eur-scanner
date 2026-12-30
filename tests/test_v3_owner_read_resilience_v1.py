"""Offline regression for the existing V3 authority recovery and local alert route.

AST extraction avoids importing or invoking the originalhost entry point.
All transport, dispatch, clocks, journal inventory and local writes are simulated.
"""
import ast
import contextlib
import hashlib
import json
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
        self.assertEqual(self.retry(failure(500), NOW, 0, jitter_seconds=3), NOW + timedelta(seconds=33))
        self.assertEqual(self.retry(failure(500), NOW, 5, jitter_seconds=5), NOW + timedelta(seconds=300))
        self.assertEqual(self.retry(failure(503, retry=600), NOW, jitter_seconds=5), NOW + timedelta(seconds=601))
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
        self._run_outage_scenario(stop_requested=False)

    def test_outage_then_recovery_then_controlled_stop_after_ack(self):
        self._run_outage_scenario(stop_requested=True)

    def test_stop_waits_for_nontrade_ack_and_retains_original_request(self):
        self._run_outage_scenario(stop_requested=True, ack_backlog=True)

    def _run_outage_scenario(self, *, stop_requested, ack_backlog=False):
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
                    if len(actions) >= 4 and not ack_backlog:
                        raise failure(403, category="POWERSHELL_REPORTED_FIXED_CODE")
                return dict(kind="V3_PAPER_RUNTIME_BOOTSTRAP_V1",
                            runtime_lease=dict(scope="UNTIL_REVOKED",
                                runtime_spec=spec, approval_sha256=approval,
                                not_before_utc=(NOW-timedelta(days=1)).isoformat(),
                                expires_at_utc=None))

            state = root / "State"
            state.mkdir()
            stop_path = state / f"v3-paper-routine-stop-{os.getpid()}.json"

            def dispatch(*, originalhost_release_readback, phase, **kwargs):
                originalhost_release_readback()
                actions.append((elapsed[0], phase))
                if stop_requested and len(actions) == 1:
                    stop_path.write_text(json.dumps({
                        "kind": "V3_PAPER_ROUTINE_STOP_REQUEST_V1", "pid": os.getpid(),
                        "series_id": series, "release_commit": spec["repo_sha"],
                        "runtime_approval_sha256": approval, "requested_at_utc": clock().isoformat(),
                    }), encoding="utf-8")
                if kwargs.get("position_sweep") is True:
                    self.assertEqual(phase, "FOLLOWUP_6H24H72H")
                    if ack_backlog and len(actions) > 1:
                        self.assertTrue(stop_path.exists())
                    return {"position_checks_complete": True, "new_intake_allowed_before_recheck": True,
                            "positions": []}
                if phase == "FOLLOWUP_6H24H72H":
                    self.assertIn("existing-paper-candidate", pending)
                    pending.remove("existing-paper-candidate")
                    return {"status": "NONCANARY_FOLLOWUP_HOLD_ALL_FOLLOWUPS_FINAL_NO_NEW_SOURCE"}
                return {"status": "NO_UNSYNCED_V3_RECEIPTS", "count": 0}

            def read_json(path):
                if path == stop_path:
                    return json.loads(path.read_text(encoding="utf-8"))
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

            from paper_evaluator.v3_paper_native_scanner_input_v1 import PUBLIC_READ_RESERVE_SECONDS
            from paper_evaluator.v3_paper_position_protection_v1 import due_purchase_followups, MAX_JOURNAL_FILES
            env = load(LAUNCHER, ["_owner_http_retry_at", "_native_guard_retry_at", "_aftercare_guard_retry_at", "_publish_optional_position_report", "_writer_exception_identity", "_terminal_writer_failure_detail", "_routine_stop_request_matches",  "_PositionPriorityDeferred", "_select_followup_candidate", "_reserve_followup_turn", "_followup_missed_after_scanner", "_reconcile_candidate_exception_inventory", "_original_scanner_ready", "_original_legacy_scanner_ready", "_original_ticker_ready", "_CycleOriginalhostReadback", "_read_only_snapshot_time", "_due_live_rule_waits", "_run_repeated_paper"],
                PUBLIC_READ_RESERVE_SECONDS=PUBLIC_READ_RESERVE_SECONDS,
                due_purchase_followups=due_purchase_followups, MAX_JOURNAL_FILES=MAX_JOURNAL_FILES,
                _OriginalhostReadbackHold=ReadbackHold,
                TransientCloudReadUnavailable=type("CloudRead", (Exception,), {}),
                TransientCloudReceiptAckUnavailable=type("CloudAck", (Exception,), {}),
                PaperRuntimeLeaseExpired=type("Expired", (Exception,), {}),
                CloudReleaseGuardError=type("CloudReleaseGuardError", (ValueError,), {}),
                FREE_RULE_ROUTE="FREE", ORIGINALHOST_TRADING_ROOT=str(root),
                UNBOUNDED_SPEC="UNBOUNDED", UNBOUNDED_SCOPE="UNTIL_REVOKED",
                FILE_SHA=re.compile(r"[a-f0-9]{64}"),
                time=SimpleNamespace(sleep=sleep, monotonic=lambda: elapsed[0]),
                _originalhost_wall_clock_utc=clock, _check_runtime_deadline=check_deadline,
                authenticated_originalhost_release_provider=auth,
                _runtime_position_parameter_selection=lambda *args, **kwargs: dict(status='BASELINE',contract=None,hold_intake=False,version=0,update_sha256=None),
                _one_canary_owner=lambda state: contextlib.nullcontext(),
                dispatch_from_original_windows_one_shot=dispatch,
                active_followup_candidates=lambda inv, *a: set(inv["research_pending"]),
                position_inventory=lambda *a: {"seen": {"existing-paper-candidate"}, "research_pending": set(pending),
                    "positions": {}, "conflicts": {}, "pending_trade_event_ids": [],
                    "pending_event_ids": ["research-receipt"] if ack_backlog and len(actions) < 4 else [],
                    "acked_without_local": []},
                _scanner_candidate_capture=lambda *a: capture / "candidate.json",
                _bounded_release_json=read_json, _replace_json=write_json,
                prepare_next_scanner_input=lambda **kw: None,
                utc=datetime.fromisoformat)
            expectation = contextlib.nullcontext() if stop_requested else self.assertRaises(ReadbackHold)
            with expectation:
                env["_run_repeated_paper"](args=None, spec=spec,
                    params=dict(journal=journal, capture_dir=capture, model_reservations=root/"reservations", ack_file=root/"ack.json", series_id=series,
                                repo_sha=spec["repo_sha"], bundle_sha256=spec["bundle_sha256"],
                                strategy_sha256=spec["strategy_sha256"], phase="CLOUD_RECEIPT_ACK"),
                    packet=dict(primary_decision_route="FREE",
                                bounded_research_scope=dict(max_observation_days=None,max_candidates=None)),
                    token="offline-test")
            self.assertEqual(len(attempts[:8]), 8)
            self.assertEqual(attempts[0], 0)
            for previous, current, base in zip(attempts[:7], attempts[1:8], (30,60,120,240,300,300,300)):
                self.assertGreaterEqual(current-previous, base-1e-5)
                self.assertLessEqual(current-previous, min(300,base+5)+1e-5)
            self.assertEqual([p for _,p in actions],
                ["FOLLOWUP_6H24H72H","CLOUD_RECEIPT_ACK"] if stop_requested and not ack_backlog else
                ["FOLLOWUP_6H24H72H","CLOUD_RECEIPT_ACK","FOLLOWUP_6H24H72H","CLOUD_RECEIPT_ACK"])
            self.assertTrue(all(t >= attempts[7] for t,_ in actions))
            startup = [(t,h) for t,h in heartbeats if h["status"] == "STARTING_UNVERIFIED"]
            self.assertEqual(len(startup), 1)
            self.assertEqual(startup[0][0], 0)
            self.assertFalse(startup[0][1]["authority_verified"])
            self.assertIsNone(startup[0][1]["runtime_approval_sha256"])
            waiting = [(t,h) for t,h in heartbeats if t < attempts[7] and h["status"] not in ("STARTING", "STARTING_UNVERIFIED")]
            self.assertTrue(waiting)
            self.assertTrue(all(h["status"]=="DEGRADED_AUTHORITY_READ" and h["operating_level"]==3
                                and h["expires_at_utc"] is None for _,h in waiting))
            # Float subtraction of accumulated simulated jitter may round up by a few ULPs.
            self.assertLessEqual(max(b[0]-a[0] for a,b in zip(waiting,waiting[1:])),30+1e-9)
            if stop_requested:
                self.assertEqual(heartbeats[-1][1]["status"], "STOPPED_BY_OPERATOR")
                self.assertEqual(heartbeats[-1][1]["cycle_status"], "ROUTINE_STOP_JOURNAL_ACK_DRAINED")
                self.assertFalse(stop_path.exists())
                self.assertEqual(actions[-1][1], "CLOUD_RECEIPT_ACK")
                if ack_backlog:
                    self.assertTrue(any(h["status"] == "DEGRADED_CLOUD_ACK" for _,h in heartbeats))
            else:
                self.assertTrue(any(h["status"]=="HEALTHY" for _,h in heartbeats))
                self.assertEqual(heartbeats[-1][1]["status"],"HOLD")
            self.assertEqual(pending,{"existing-paper-candidate"} if stop_requested else set())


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



class InstalledCadenceAdapter(unittest.TestCase):
    """Review the real PR776 overlay seam, without invoking host or credentials."""

    def test_current_guard_has_no_owner_admission_mode(self):
        guard = (ROOT / "tools/minipc-github-cadence-guard.py").read_text(encoding="utf-8")
        self.assertNotIn("--read-owner-admission", guard)
        self.assertNotIn("/issues/comments/", guard)

    def test_original_adapter_patch_and_typed_powershell_failure_boundary(self):
        import subprocess
        previous = (ROOT / "tools/v3-paper-postcas-followup-repair-20261127.patch").read_text(
            encoding="utf-8").splitlines()
        first = next(i for i, line in enumerate(previous)
                     if line.startswith("+function Read-V3ExistingCadenceOwnerComment("))
        last = next(i for i, line in enumerate(previous[first+1:], first+1)
                    if line.startswith("+function Assert-V3ReleaseAuthorityAdmission("))
        self.assertTrue(all(line.startswith("+") for line in previous[first:last]))
        adapter = "\n".join(line[1:] for line in previous[first:last])
        self.assertEqual(hashlib.sha256(adapter.encode("utf-8")).hexdigest(),
                         "d1eeb16f3886c5536e540cb4671cd0facc3185169b9aa750f04e37724f6ee7ad")
        delta = (ROOT / "tools/v3-paper-postcas-owner-resilience-20261129.patch").read_text(
            encoding="utf-8").split("--- a/tools/v3-one-time-release-authorization.psm1\n")
        self.assertEqual(len(delta), 2)
        hunks = re.split(r"^@@[^\n]*@@\n", delta[1], flags=re.M)[1:]
        self.assertEqual(len(hunks), 2)
        for hunk in hunks:
            lines = hunk.splitlines()
            self.assertTrue(all(line and line[0] in " +-" for line in lines))
            before = "\n".join(line[1:] for line in lines if line[0] in " -") + "\n"
            after = "\n".join(line[1:] for line in lines if line[0] in " +") + "\n"
            self.assertEqual(adapter.count(before), 1)
            adapter = adapter.replace(before, after)
        self.assertEqual(hashlib.sha256(adapter.encode("utf-8")).hexdigest(),
                         "a34039efeaefe5481d84daa679c634b62d9e376bdd7ff00031d9ab466e8e2b4d")
        # Parse the complete exact candidate adapter. Execute ONLY its pure
        # error-schema block with synthetic JSON, never the function or host.
        ps = r'''
param([string]$AdapterFile)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$tokens=$null;$errors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile($AdapterFile,[ref]$tokens,[ref]$errors)
if(@($errors).Count){throw 'ADAPTER_PARSE_HOLD'}
$matches=@($ast.FindAll({param($n) $n -is [System.Management.Automation.Language.IfStatementAst] -and $n.Extent.Text.StartsWith('if(-not $r.ok){')},$true))
if($matches.Count -ne 1){throw 'ADAPTER_SCHEMA_AST_HOLD'}
$check=[scriptblock]::Create($matches[0].Extent.Text)
function Probe([string]$Json,[bool]$Typed) {
 $r=$Json|ConvertFrom-Json
 $saved=[Console]::Error
 $buf=[IO.StringWriter]::new()
 $message=''
 try{
  [Console]::SetError($buf)
  try{& $check;throw 'UNEXPECTED_NO_HOLD'}catch{$message=$_.Exception.Message}
 }finally{[Console]::SetError($saved)}
 $wire=$buf.ToString().Trim();$buf.Dispose()
 if($Typed){
  if($message -cne 'Authenticated GitHub owner HTTP read failed.' -or
      -not $wire.StartsWith('V3_OWNER_HTTP_FAILURE_V1 ')){throw 'TYPED_ERROR_FORWARD_HOLD'}
  $out=$wire.Substring('V3_OWNER_HTTP_FAILURE_V1 '.Length)|ConvertFrom-Json
  if(($out|ConvertTo-Json -Compress) -cne ($r.failure|ConvertTo-Json -Compress)){throw 'ERROR_CHANGED_HOLD'}
 }else{
  if($message -cne 'V3_RELEASE_CADENCE_FAILURE_SCHEMA_HOLD' -or $wire.Length){throw 'UNKNOWN_SCHEMA_RETRY_HOLD'}
 }
}
foreach($status in @(500,502,503,504,401,403,429)){
 Probe ('{"ok":false,"failure":{"status":'+$status+',"remaining":4890,"reset_epoch":null,"retry_after_sec":null,"web_status":"ProtocolError"}}') $true
}
foreach($kind in @('NameResolutionFailure','ConnectFailure','ConnectionClosed','SendFailure','Timeout')){
 Probe ('{"ok":false,"failure":{"status":null,"remaining":null,"reset_epoch":null,"retry_after_sec":null,"web_status":"'+$kind+'"}}') $true
}
foreach($kind in @('TrustFailure','SecureChannelFailure','Other','RequestCanceled')){
 Probe ('{"ok":false,"failure":{"status":null,"remaining":null,"reset_epoch":null,"retry_after_sec":null,"web_status":"'+$kind+'"}}') $false
}
Probe '{"ok":false,"failure":{"status":null,"remaining":null,"reset_epoch":null,"retry_after_sec":null,"web_status":"ProtocolError"}}' $false
Probe '{"ok":false,"failure":{"status":500,"remaining":null,"reset_epoch":null,"retry_after_sec":null,"web_status":"Timeout"}}' $false
Probe '{"ok":false,"failure":{"status":null,"remaining":0,"reset_epoch":null,"retry_after_sec":null,"web_status":"Timeout"}}' $false
Probe '{"ok":false,"failure":{"status":null,"remaining":null,"reset_epoch":null,"foreign":null,"web_status":"Timeout"}}' $false
Probe '{"ok":false,"failure":{"Status":null,"remaining":null,"reset_epoch":null,"retry_after_sec":null,"web_status":"Timeout"}}' $false
Write-Output 'PR784_POSTCAS_POWERSHELL_SCHEMA_PASS'
'''
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            script, candidate = root / "probe.ps1", root / "adapter.ps1"
            script.write_text(ps, encoding="utf-8")
            candidate.write_text(adapter, encoding="utf-8")
            result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-File",
                                     str(script), str(candidate)], text=True,
                                    capture_output=True, timeout=60, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "PR784_POSTCAS_POWERSHELL_SCHEMA_PASS")


class ExactPostcasProofLineage(unittest.TestCase):
    def test_exact_delta_only_and_original_followup_normalization(self):
        # Exercise the actual added AST, not an alternate implementation.
        # Full manifest lineage was separately exercised against the original
        # installed gate in the isolated differential test. No native key,
        # proof or runtime permission is simulated as production evidence.
        import textwrap
        patch = (ROOT / "tools/v3-paper-postcas-proof-binding-20261129.patch").read_text(
            encoding="utf-8").splitlines()
        added = textwrap.dedent("\n".join(line[1:] for line in patch
                              if line.startswith("+") and not line.startswith("+++")))
        tree = ast.parse(added)
        self.assertEqual(len(tree.body), 2)
        mapping = ast.literal_eval(tree.body[0].value)
        expected = {
            "paper_evaluator/v3_paper_minipc_native_launcher_v1.py": (
                "51b7eff1c8b2289321991f00cb380e9c5f6b0febb36f2d8323b86c7b3edf15e4",
                "253a4f6a3f493be5d0a8d711cc99cc656217d44aad41c9ed37300538674457aa"),
            "tools/v3-one-time-release-authorization.psm1": (
                "831f4f2db83e99e42f268cb1d310b22030b66539a240029a442abbc777080fc5",
                "03729fbe7b431ee45fa2598cee8578f6ef3ff0be954579054146153388953c40"),
        }
        self.assertEqual(mapping, expected)
        self.assertFalse(any(isinstance(n, (ast.Return, ast.Import, ast.ImportFrom))
                             for n in ast.walk(tree)))
        compiled = compile(tree, "exact-postcas-delta", "exec")
        def normalize(inv, post):
            env = {"inventory": dict(inv), "postcas_reuse": post}
            exec(compiled, env)
            return env["inventory"]
        old = {k: v[0] for k, v in expected.items()}
        new = {k: v[1] for k, v in expected.items()}
        for k in ("unchanged-followup", "unchanged-guard"):
            old[k] = new[k] = "f"*64
        self.assertEqual(normalize(new, True), old)
        self.assertEqual(normalize(new, False), new)
        self.assertEqual(normalize(old, True), old)
        for k in expected:
            for v in (old[k], "0"*64):
                mixed = dict(new, **{k: v})
                self.assertEqual(normalize(mixed, True), mixed)
            missing = dict(new)
            del missing[k]
            self.assertEqual(normalize(missing, True), missing)
        # Exact subsequent historical map is retained as unchanged context.
        self.assertIn("         if postcas_reuse and all(inventory.get(path) == new", patch)
        self.assertIn("                 for path, (_, new) in followup_repair_delta.items()):", patch)


class ExactRecoveryStartBinding(unittest.TestCase):
    def test_exact_package_and_retained_operator_pins(self):
        import json
        record = json.loads((ROOT / "tools/v3-paper-postcas-start-binding-20261129.json").read_text(
            encoding="utf-8"))
        self.assertEqual(record["protected_runtime_merge"],
                         "17d4ab240ccecedb365da521730862e8d4fe2a7c")
        self.assertEqual(record["package_sha256"],
                         "c2c9d394072408199176a781ac7e697848721c6dfa144b7543ed35028122dd17")
        self.assertEqual(record["series_id"], "PAPER-V3-20261124T140152Z")
        self.assertEqual(record["runtime_scope"], "V3_PAPER_RUNTIME_UNTIL_REVOKED")
        self.assertIsNone(record["expires_at_utc"])
        self.assertNotEqual(record["new_start_id"], record["previous_start_id"])
        self.assertEqual(record["native_ps51_execution"], "PENDING_ON_ORIGINAL_HOSTS")
        self.assertEqual(record["runtime_bundle_sha256"],
                         "6ad238055407019412b0751a2538cbc2293a5e8181765c4ce6d4cd2fe9a63bb9")
        self.assertEqual(record["strategy_fingerprint_sha256"],
                         "902ac2cfe68fcd34e21639954569a3b16a63101da48e13b07a0b2811667bb9ea")
        pins = {row["name"]: row for row in record["files"]}
        self.assertEqual(len(record["files"]), 18)
        self.assertEqual(len(pins), 18)
        for row in pins.values():
            for field in ("before", "after"):
                self.assertRegex(row[field], r"^[a-f0-9]{64}$")
        for name in ("Notebook-Cms-Verifier.psm1", "Test-Aftercare.ps1",
                     "v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1"):
            self.assertEqual(pins[name]["before"], pins[name]["after"])
        self.assertEqual(pins["Retained-v3-one-time-paper-release.ps1"]["before"],
                         "3fcafba19a64c2c6730873a820896db6841fb55c4ca5e20a784d0f24e01485c6")
        self.assertEqual(pins["Retained-v3-one-time-paper-release.ps1"]["after"],
                         "5857aaebc5a71bf8e24e52e2aff0df8c2b1a599d40ae77f72cd30e8ce12bb1f5")
        patch = (ROOT / "tools/v3-paper-postcas-start-binding-20261129.patch").read_bytes()
        self.assertEqual(hashlib.sha256(patch).hexdigest(),
                         record["retained_operator_patch_sha256"])
        text = patch.decode("utf-8")
        self.assertEqual(len(re.findall(r"^@@ ", text, flags=re.M)), 7)
        changes = [s[1:] for s in text.splitlines()
                   if s.startswith("+") and not s.startswith("+++")]
        self.assertEqual(len(changes), 10)
        for key in ("new_start_id", "previous_start_id", "current_install_attempt_sha256",
                    "previous_failed_install_attempt_sha256", "previous_start_attempt_sha256",
                    "stopped_heartbeat_sha256", "source_manifest_sha256"):
            self.assertIn(record[key], "\n".join(changes))
        self.assertFalse(any(re.search(r"\b(?:Start-ScheduledTask|Enable-ScheduledTask|Remove-Item|Invoke-V3ReleasePg)\b", s)
                             for s in changes))


class NativeGuardReadRecoveryCandidate(unittest.TestCase):
    """Test actual patch code offline; originalhost pins/native ACK remain separate."""
    @staticmethod
    def hunks(patch):
        return re.split(r"^@@[^\n]*@@\n", patch, flags=re.M)[1:]

    @staticmethod
    def apply_hunk(source, hunk):
        lines = hunk.splitlines()
        assert all(line and line[0] in " +-" for line in lines)
        old = "\n".join(line[1:] for line in lines if line[0] in " -") + "\n"
        new = "\n".join(line[1:] for line in lines if line[0] in " +") + "\n"
        if source.count(old) != 1:
            raise AssertionError("nonunique exact patch context")
        return source.replace(old, new)

    def test_exact_native_diagnostic_schema_and_retry_policy(self):
        import json
        patch = (ROOT / "tools/v3-paper-postcas-native-guard-repair-20261129.patch").read_text(
            encoding="utf-8").split("--- a/paper_evaluator/v3_paper_minipc_native_launcher_v1.py\n")[1]
        hunks = self.hunks(patch)
        self.assertEqual(len(hunks), 6)
        source = LAUNCHER.read_text(encoding="utf-8")
        integrated = "def _native_guard_retry_at(" in source
        if integrated:
            # R7 has the exact guard delta in its actual source. Verify the
            # complete two resulting parser hunks, not a broad marker match.
            # Preserve the exact historic CIM hunks while allowing ONLY the
            # explicit new diagnostic schema insertion. Execute the current
            # parser below; never substitute this projection for runtime code.
            lineage = source
            if 'def _aftercare_guard_retry_at(' in source:
                additions = (
                    '        "V3_NATIVE_AFTERCARE_DIAGNOSTIC_V1 ": "aftercare_diagnostic",\n',
                    '''        elif key == "aftercare_diagnostic":
            allowed = {"READY", "RESTART_WAIT", "HISTORICAL_DELAY", "UNKNOWN",
                       "IDENTITY_HOLD", "TASK_STATE_HOLD", "HEARTBEAT_HOLD",
                       "TIME_HOLD", "RESTART_EVIDENCE_EXPIRED", "HEARTBEAT_WAIT"}
            if (set(obj) != {"lifecycle", "cloudsync"}
                    or not all(isinstance(v, str) and v in allowed for v in obj.values())):
                continue
''',
                )
                for addition in additions:
                    self.assertEqual(lineage.count(addition), 1)
                    lineage = lineage.replace(addition, "", 1)
            for hunk in hunks[:2]:
                exact_new = "\n".join(l[1:] for l in hunk.splitlines() if l[0] in " +") + "\n"
                self.assertEqual(lineage.count(exact_new), 1)
        else:
            for hunk in hunks[:2]:
                source = self.apply_hunk(source, hunk)
        # Actual parser and exact helper, not a second retry implementation.
        tree = ast.parse(source)
        helper_lines = [l[1:] for l in hunks[2].splitlines() if l.startswith("+")]
        helper = ast.parse("\n".join(helper_lines)).body
        self.assertEqual([x.name for x in helper], ["_native_guard_retry_at"])
        if integrated:
            actual = [n for n in tree.body if getattr(n, "name", "") == "_native_guard_retry_at"]
            self.assertEqual(len(actual), 1)
            # V5 deliberately replaces the historical finite retry budget.
            # Execute the actual helper and retain all negative guard tests below.
            helper = actual
        names = {"_originalhost_native_diagnostics", "_OriginalhostReadbackHold"}
        selected = [n for n in tree.body if getattr(n, "name", "") in names or
                    (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and
                      (t.id.startswith("_NATIVE_") or t.id == "_ORIGINALHOST_PS_CODES")
                      for t in n.targets))]
        env = dict(globals(), json=json)
        exec(compile(ast.Module(body=selected+helper, type_ignores=[]), "guard", "exec"), env)
        retry = env["_native_guard_retry_at"]
        parse = env["_originalhost_native_diagnostics"]
        hold = env["_OriginalhostReadbackHold"]
        diag = dict(failed_checks=["PARENT_PROCESS", "SYSTEM_TOKEN"],
                    inventory_status="COMPLETE", read_failure="CIM_TIMEOUT")
        code = "V3_PAPER_ACTUAL_NATIVE_TASK_PROCESS_SOURCE_HOLD"
        def check(value, attempt=0, extra="", category="POWERSHELL_REPORTED_FIXED_CODE"):
            exc = hold(category, reported_code=code, returncode=1)
            exc.native_diagnostics = parse("V3_NATIVE_GUARD_FAILURE_V1 "+json.dumps(value)+"\n"+extra)
            return retry(exc, NOW, attempt)
        for typ in ("CIM_TIMEOUT", "CIM_RPC_BUSY"):
            for i, delay in enumerate((5, 10, 20, 60, 120, 120) if integrated else (5, 10, 20)):
                self.assertEqual(check(dict(diag,read_failure=typ),i), NOW+timedelta(seconds=delay))
        if integrated:
            self.assertEqual(check(diag,100), NOW+timedelta(seconds=120))
        for attempt in ((-1, True) if integrated else (3, 4, -1, True)):
            self.assertIsNone(check(diag,attempt))
        for key in ("TASK_RUNNING","TASK_ACTION_COUNT","TASK_SYSTEM","OLD_INTAKE_DISABLED",
                    "AFTERCARE_READY","TASK_ACTION_PIN","LAUNCHER_PIN"):
            combined = dict(diag,failed_checks=diag["failed_checks"]+[key])
            if integrated:
                self.assertEqual(check(combined), NOW+timedelta(seconds=5))
                self.assertIsNone(check(dict(combined,read_failure=None)))
            else:
                self.assertIsNone(check(combined))
        for val in (None,"UNKNOWN",[],{}):
            self.assertIsNone(check(dict(diag,read_failure=val)))
        if integrated:
            self.assertEqual(check(dict(diag,read_failure="CIM_OTHER")), NOW+timedelta(seconds=5))
            self.assertEqual(check(dict(diag,inventory_status="UNREADABLE",read_failure=None)), NOW+timedelta(seconds=5))
        else:
            self.assertIsNone(check(dict(diag,read_failure="CIM_OTHER")))
            self.assertIsNone(check(dict(diag,inventory_status="UNREADABLE")))
        self.assertIsNone(check(diag,extra="V3_NATIVE_GUARD_FAILURE_V1 "+json.dumps(diag)))
        self.assertIsNone(check(diag,category="POWERSHELL_MULTIPLE_FIXED_CODES"))

    def test_native_candidate_parser_and_synthetic_error_forwarding(self):
        import subprocess
        patch = (ROOT / "tools/v3-paper-postcas-native-cim-observer-20261129.patch").read_text(
            encoding="utf-8")
        path = ROOT / "tools/check-minipc-v3-physical-writer-readiness.ps1"
        # Accept only the two exact documented source representations.
        # The R7 integrated source must already equal the PR793 target bytes.
        raw = path.read_bytes()
        # Reverse only the explicit V5 omission of unrelated historical task
        # observations; the pinned V3/CIM reader must otherwise be identical.
        projection = raw
        if b"[switch]$SkipHistoricalAftercare" in raw:
            param_delta = b" [string]$TradingRoot=(Join-Path $env:USERPROFILE 'Trading'),\n [switch]$SkipHistoricalAftercare\n"
            skip_delta = b" if($SkipHistoricalAftercare -and $name -in @('CryptoMiniPC-V2R4PaperLifecycle','CryptoMiniPC-V2R4PaperCloudSync')){continue}\n"
            self.assertEqual(raw.count(param_delta), 1)
            self.assertEqual(raw.count(skip_delta), 1)
            projection = raw.replace(param_delta, b" [string]$TradingRoot=(Join-Path $env:USERPROFILE 'Trading')\n", 1).replace(skip_delta, b"", 1)
        digest = hashlib.sha256(projection).hexdigest()
        source = path.read_text(encoding="utf-8")
        target = "596306defa076402aaad1a9e52c0af5b9420185ce3a0bcecdfc9e038229c9260"
        # R7 preserves the PR793 CIM observer except for the exact widening
        # of the scheduler result integer (Windows HRESULT can exceed int32).
        # Prove the reverse delta against the original pin and run the actual
        # current source, not a reconstructed production permission.
        current_aftercare_delta = False
        widened = "$record.last_task_result=[long]$oldInfo.LastTaskResult"
        if digest != target and source.count(widened) == 1:
            self.assertEqual(projection.count(widened.encode("utf-8")), 1)
            predecessor = projection.replace(widened.encode("utf-8"),
                b"$record.last_task_result=[int]$oldInfo.LastTaskResult", 1)
            self.assertEqual(hashlib.sha256(predecessor).hexdigest(), target)
            current_aftercare_delta = True
        if digest != target and not current_aftercare_delta:
            self.assertEqual(digest,
                             "69638dd6fc0f07823f5dda4a280b88d756f2b53b7476241feb02fc8c720d4462")
            baseline = (ROOT / "tools/v3-paper-postcas-installed-venv-baseline-20261129.patch").read_text(
                encoding="utf-8")
            for hunk in self.hunks(baseline):
                source = self.apply_hunk(source,hunk)
            self.assertEqual(hashlib.sha256(source.encode("utf-8")).hexdigest(),
                             "bacc25ec08b4d743f9920cd646e34362959d067c03095e5c8c281763870ab32e")
            for hunk in self.hunks(patch):
                source = self.apply_hunk(source,hunk)
        historical = predecessor.decode("utf-8") if current_aftercare_delta else (projection.decode("utf-8") if digest == target else source)
        self.assertEqual(hashlib.sha256(historical.encode("utf-8")).hexdigest(), target)
        # Six process identity queries (three outer, three Venv including
        # the two iterations of the worker/launcher reread).
        self.assertEqual(source.count("Get-CimInstance Win32_Process"),2)
        helper = re.search(r"(?ms)^function Read-V3PostCasCimProcess\([^\n]*\n.*?^\}",source).group(0)
        helper += "\n" + re.search(r"(?ms)^function Test-V3PaperVenvWorker\([^\n]*\n.*?^\}",source).group(0)
        script = r'''
param([string]$Reader,[string]$Helper)
$ErrorActionPreference='Stop'
$tokens=$null;$errors=$null
[void][System.Management.Automation.Language.Parser]::ParseFile($Reader,[ref]$tokens,[ref]$errors)
if(@($errors).Count){throw 'NATIVE_READER_PARSE_HOLD'}
. $Helper
function Get-CimInstance {
 [CmdletBinding()]param([string]$ClassName,[string]$Filter)
 switch($script:mode){
 'timeout'{throw [System.TimeoutException]::new('synthetic')}
 'busy'{throw [Runtime.InteropServices.COMException]::new('synthetic',-2147023173)}
 'denied'{throw [UnauthorizedAccessException]::new('synthetic')}
 'ok'{[pscustomobject]@{ProcessId=7}}
 }
}
foreach($entry in @(
 @{mode='timeout';eligible=$true;expected='CIM_TIMEOUT'},
 @{mode='busy';eligible=$true;expected='CIM_RPC_BUSY'},
 @{mode='denied';eligible=$true;expected='CIM_OTHER'},
 @{mode='timeout';eligible=$false;expected='CIM_OTHER'},
 @{mode='busy';eligible=$false;expected='CIM_OTHER'}
)){
 $script:mode=$entry.mode
 $v3PostCas=[ordered]@{native_process_read_failure=$null}
 $thrown=$false
 try{Read-V3PostCasCimProcess 7 $entry.eligible|Out-Null}catch{$thrown=$true}
 if(-not $thrown -or $v3PostCas.native_process_read_failure -cne $entry.expected){
  throw ('NATIVE_READ_CLASSIFICATION_HOLD '+$entry.mode)
 }
}
$script:mode='ok'
$v3PostCas=[ordered]@{native_process_read_failure=$null}
$r=Read-V3PostCasCimProcess 7 $true
if($r.ProcessId -ne 7 -or $null -ne $v3PostCas.native_process_read_failure){throw 'NATIVE_READ_SUCCESS_HOLD'}
# Execute the actual Venv helper, with no native CIM access or real files.
$venv='C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe'
$python='C:\Users\ADMIN\AppData\Local\Programs\Python\Python313\python.exe'
$argsText='--synthetic-offline-test'
$born=[datetime]'2026-11-29T10:00:00Z'
$worker=[pscustomobject]@{ProcessId=7;ParentProcessId=6;ExecutablePath=$python;CreationDate=$born;CommandLine=('"'+$python+'" '+$argsText)}
$launcher=[pscustomobject]@{ProcessId=6;ParentProcessId=5;ExecutablePath=$venv;CreationDate=$born.AddSeconds(-1);CommandLine=('"'+$venv+'" '+$argsText)}
function Get-FileHash {
 [CmdletBinding()]param([string]$LiteralPath,[string]$Algorithm)
 $h=if($script:badHash){'0'*64}elseif($LiteralPath -ceq $venv){
 '72b29481593c5da37c99248c82777fbfb56217ea7809b771bc760d0a9ecb179b'
 }else{'85b71d8c6ec1905935f74be0c9869aae198d00e98f39df699ec66f9c5a84cecd'}
 [pscustomobject]@{Hash=$h}
}
function Get-CimInstance {
 [CmdletBinding()]param([string]$ClassName,[string]$Filter)
 $script:reads++
 if($script:reads -eq $script:failRead){throw [System.TimeoutException]::new('synthetic')}
 $id=[int]($Filter.Split('=')[1])
 if($script:reads -eq $script:negativeRead){return}
 if($id -eq 6){$launcher}else{$worker}
}
$script:badHash=$false
foreach($failAt in @(1,2,3)){
 foreach($eligible in @($true,$false)){
  $script:reads=0;$script:failRead=$failAt;$script:negativeRead=0
  $v3PostCas=[ordered]@{native_process_read_failure=$null}
  $thrown=$false
  try{Test-V3PaperVenvWorker $worker $venv $argsText $eligible|Out-Null}catch{$thrown=$true}
  $expected=if($eligible){'CIM_TIMEOUT'}else{'CIM_OTHER'}
  if(-not $thrown -or $v3PostCas.native_process_read_failure -cne $expected -or $script:reads -ne $failAt){throw 'VENV_TYPED_READ_HOLD'}
 }
}
foreach($negativeAt in @(1,2,3)){
 $script:reads=0;$script:failRead=0;$script:negativeRead=$negativeAt
 $v3PostCas=[ordered]@{native_process_read_failure=$null}
 if((Test-V3PaperVenvWorker $worker $venv $argsText $true) -or $null -ne $v3PostCas.native_process_read_failure){throw 'VENV_NEGATIVE_MUST_HOLD'}
}
$script:reads=0;$script:failRead=1;$script:negativeRead=0;$script:badHash=$true
$v3PostCas=[ordered]@{native_process_read_failure=$null}
if((Test-V3PaperVenvWorker $worker $venv $argsText $true) -or $script:reads -ne 0 -or $null -ne $v3PostCas.native_process_read_failure){throw 'VENV_HASH_MISMATCH_MUST_HOLD'}
$script:reads=0;$script:failRead=0;$script:negativeRead=0;$script:badHash=$false
$v3PostCas=[ordered]@{native_process_read_failure=$null}
if(-not (Test-V3PaperVenvWorker $worker $venv $argsText $true) -or $script:reads -ne 3 -or $null -ne $v3PostCas.native_process_read_failure){throw 'VENV_SUCCESS_HOLD'}
Write-Output 'NATIVE_GUARD_CIM_SYNTHETIC_PASS'
'''
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            probe, reader, helper_file = root/"probe.ps1",root/"reader.ps1",root/"helper.ps1"
            probe.write_text(script,encoding="utf-8")
            reader.write_text(source,encoding="utf-8")
            helper_file.write_text(helper,encoding="utf-8")
            result=subprocess.run(["pwsh","-NoProfile","-NonInteractive","-File",str(probe),
                                   str(reader),str(helper_file)],text=True,capture_output=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout.strip(),"NATIVE_GUARD_CIM_SYNTHETIC_PASS")


class ExactNativeGuardProofLineage(unittest.TestCase):
    def test_exact_three_file_mapping_preserves_prior_proof_path(self):
        import textwrap
        p = ROOT / "tools/v3-paper-postcas-native-guard-proof-binding-20261129.patch"
        patch = p.read_text(encoding="utf-8").splitlines()
        code = textwrap.dedent("\n".join(line[1:] for line in patch
                              if line.startswith("+") and not line.startswith("+++")))
        tree = ast.parse(code)
        self.assertEqual(len(tree.body), 2)
        mapping = ast.literal_eval(tree.body[0].value)
        expected = {
            "tools/check-minipc-v3-physical-writer-readiness.ps1": (
                "bacc25ec08b4d743f9920cd646e34362959d067c03095e5c8c281763870ab32e",
                "596306defa076402aaad1a9e52c0af5b9420185ce3a0bcecdfc9e038229c9260"),
            "tools/v3-one-time-paper-release.ps1": (
                "afb4b5e9abec2eeb8f3567a9a7f7abe6058b34900ef601996b99e2cbd8802452",
                "1f52c33454fa7b2ae484be2993a54adc6423f2070dad15a8c78cf9e5dc5dda4c"),
            "paper_evaluator/v3_paper_minipc_native_launcher_v1.py": (
                "253a4f6a3f493be5d0a8d711cc99cc656217d44aad41c9ed37300538674457aa",
                "048b1e048f113dfac4016f8c6b0895b58e28dfd0a160f7b755fdc260920364ca"),
        }
        self.assertEqual(mapping, expected)
        self.assertFalse(any(isinstance(n,(ast.Return,ast.Import,ast.ImportFrom))
                             for n in ast.walk(tree)))
        fn=compile(tree,"exact-native-guard-delta","exec")
        def normalize(inv,post):
            env={"inventory":dict(inv),"postcas_reuse":post}
            exec(fn,env)
            return env["inventory"]
        old={k:v[0] for k,v in mapping.items()}
        new={k:v[1] for k,v in mapping.items()}
        old["untouched"]=new["untouched"]="a"*64
        self.assertEqual(normalize(new,True),old)
        self.assertEqual(normalize(new,False),new)
        self.assertEqual(normalize(old,True),old)
        for k in mapping:
            for replacement in (old[k],"0"*64):
                mixed=dict(new,**{k:replacement})
                self.assertEqual(normalize(mixed,True),mixed)
            missing=dict(new)
            del missing[k]
            self.assertEqual(normalize(missing,True),missing)
        self.assertIn("         if postcas_reuse and all(inventory.get(path) == new",patch)
        self.assertIn("                 for path, (_, new) in owner_read_resilience_delta.items()):",patch)


class ExactPR793RecoveryStartBinding(unittest.TestCase):
    def test_exact_native_start_binding_and_unchanged_signing_components(self):
        import json
        record=json.loads((ROOT/"tools/v3-paper-postcas-pr793-start-binding-20261129.json").read_text(encoding="utf-8"))
        self.assertEqual(record["protected_runtime_merge"],"ebbdcca51a0270345c1bc17646adf8e189800cc1")
        self.assertEqual(record["package_sha256"],"7209ddce9f62b6b2c69891265ed63f3d17a13c3d05182b6b365d636b756c205a")
        self.assertEqual(record["series_id"],"PAPER-V3-20261124T140152Z")
        self.assertEqual(record["runtime_scope"],"V3_PAPER_RUNTIME_UNTIL_REVOKED")
        self.assertIsNone(record["expires_at_utc"])
        self.assertNotEqual(record["new_start_id"],record["previous_start_id"])
        self.assertEqual(record["native_ps51_execution"],"PENDING_ON_ORIGINAL_HOSTS")
        self.assertEqual(record["runtime_bundle_sha256"],"e8fda73a022859a3f066ad43a2fc26b2711fa9aed25be7760666290ec82dc85d")
        self.assertEqual(record["strategy_fingerprint_sha256"],"35059691d501518f7bffd0b357b3f8a401731b02b906d1a76cc6a404f1c95fcd")
        pins={row["name"]:row for row in record["files"]}
        self.assertEqual(len(record["files"]),18)
        self.assertEqual(len(pins),18)
        for row in pins.values():
            for field in ("before","after"):
                self.assertRegex(row[field],r"^[a-f0-9]{64}$")
        for name in ("Notebook-Cms-Verifier.psm1","Test-Aftercare.ps1",
                     "v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1"):
            self.assertEqual(pins[name]["before"],pins[name]["after"])
        self.assertEqual(pins["Retained-v3-one-time-paper-release.ps1"]["before"],"5857aaebc5a71bf8e24e52e2aff0df8c2b1a599d40ae77f72cd30e8ce12bb1f5")
        self.assertEqual(pins["Retained-v3-one-time-paper-release.ps1"]["after"],"3951d1c578eee05007cf390399cdf80fd95f7c0457958203ddec80f952d5dfd9")
        patch=(ROOT/"tools/v3-paper-postcas-pr793-start-binding-20261129.patch").read_bytes()
        self.assertEqual(hashlib.sha256(patch).hexdigest(),record["retained_operator_patch_sha256"])
        text=patch.decode("utf-8")
        self.assertEqual(len(re.findall(r"^@@ ",text,flags=re.M)),7)
        changes=[s[1:] for s in text.splitlines() if s.startswith("+") and not s.startswith("+++")]
        self.assertEqual(len(changes),8)
        for key in ("new_start_id","previous_start_id","current_install_attempt_sha256",
                    "previous_start_attempt_sha256","stopped_heartbeat_sha256","source_manifest_sha256"):
            self.assertIn(record[key],"\n".join(changes))
        self.assertFalse(any(re.search(r"\b(?:Start-ScheduledTask|Enable-ScheduledTask|Remove-Item|Invoke-V3ReleasePg)\b",s) for s in changes))


class R7OriginalProofBinding(unittest.TestCase):
    """Actual integrated adapter and lease predicate; offline fixtures only."""

    def test_exact_native_guard_delta_is_in_integrated_adapter(self):
        gate = ROOT / "tools/v3_experimental_paper_technical_gate.py"
        fn = next(n for n in ast.parse(gate.read_bytes()).body
                  if getattr(n, "name", "") == "_pr692_original_proof_pins")
        for patch_name, variable in (
            ("v3-paper-postcas-proof-binding-20261129.patch", "owner_read_resilience_delta"),
            ("v3-paper-postcas-native-guard-proof-binding-20261129.patch", "native_guard_delta"),
        ):
            import textwrap
            patch = (ROOT / "tools" / patch_name).read_text(encoding="utf-8")
            code = textwrap.dedent("\n".join(line[1:] for line in patch.splitlines()
                       if line.startswith("+") and not line.startswith("+++")))
            expected = ast.parse(code).body
            actual = next(n for n in ast.walk(fn) if isinstance(n, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == variable for t in n.targets))
            self.assertEqual(ast.dump(actual), ast.dump(expected[0]))
            parent = next(n for n in ast.walk(fn) if isinstance(n, ast.If)
                          and ast.dump(n) == ast.dump(expected[1]))
            self.assertIsNotNone(parent)

    def test_exact_original_manifest_and_r7_fail_closed(self):
        gate = ROOT / "tools/v3_experimental_paper_technical_gate.py"
        import subprocess
        original = subprocess.check_output(
            ["git", "show", "6b40ca7c5ed35aab90f9e38626c2cc6612f6790a:tools/v3_experimental_paper_technical_gate.py"],
            cwd=ROOT,
        )
        inventory = dict(line.split(" ", 1) for line in """\
market_data/__init__.py 3b3a659c19761fbf52d3fc7c4f55e6424c6f2254f88997b362e891abc87441ba
market_data/kraken_public_budget.py 26e075e6de5f50f67b68fc6ebad6247ec340f20e6589051cfb929203f0c517ad
market_data/microstructure.py 922946bd4443a44e8b6ffc76abba0c6cae891c8db7a27d4a56b50d4d5a2d3957
market_data/parity.py d3236e3fc90a739605a8859eec124c8c731a02f2d423c260a1001cbe3e4bc08c
market_data/rest.py a77b90678ab9df5a1318a1abc7c81a3dcf2ce14348c20dd87f277708e3336b39
market_data/runtime.py 37a6af3616952515f9411713f97e9cc119df50ed2419d28a1bbd48a6cc7a7d80
market_data/stream.py 7c7952e524f958f033bdb568ac32e7330ee7673c21509789f738c84625f501b5
market_data/test_parity.py c92adb2a8f24f77646ac0f497cf97e35655547cdf6d138fe670268aa939d4514
market_data/universe.py 54a749e588fc391ac1ba8c24632c78fee3a095bd3ce0f3f517c1f16cdc664dde
paper_context.py 6d97798ea4fc376111eb3578eed003059db3a97af659bef81cb384135179d7e3
paper_evaluator/evaluate.py 6663023eb5883724f6c61ecd4737e41f75f7919cd6653f5c787e865e02eb4f06
paper_evaluator/revalidate.py 64f6893a7f867b1c0596570ffdc2ff1faa296db7428d43d5ef42d33c1fbda1c2
paper_evaluator/rule_based_paper_decision_v1.py 2f200158d2ee3a2abb87fc63aeb8935626ef59ee28f1341e9c82de0e86573d5b
paper_evaluator/slack_action_push.py 8e80f5cb1abf424933d4e20f2c11c8e2397454b450e62d12c66dd478cf8e99e4
paper_evaluator/successor_coin_entry_evidence_v1.py 892d92b57a3d4abeb34cdcacb1bf02f706342e1f14be036fe77e7e9f83e0323f
paper_evaluator/v2r4_local_recheck.py c621b996e43fd93894bf5e009958f10ca9b185be22e95b1c43cd98a42821ca22
paper_evaluator/v2r4_precandidate_discovery.py 8b44ab27911eb75b87cb0c9bf3f06986f501eca0c4482923a836538c8e1d2d61
paper_evaluator/v2r4_precandidate_watcher.py a471dbbbd121b436dfcbadc6fd27e98971e4b1f30ea4c115720fd57514dbfe2d
paper_evaluator/v2r4_trigger_contract.py f86a87d56e0ab38410ac4c9bbd4b061af995f8f5f8b271aefff973a9aaf73cff
paper_evaluator/v2r4_trigger_plan.py 2cd1cd28d09af1f166ebbfd49edcd900dc208855281ca5af8e471560d7bab62c
paper_evaluator/v2r4_wait_runtime.py fc8f303a964aacdddbc72d8e1de69b83e4e362ef338b06114bfaf0cde7280426
paper_evaluator/v2r4_wait_watcher.py a636fb9b937d9ebcdad3956a66c69f8b9b3fe4a1c4affa79a0e530aac16e28c3
paper_evaluator/v2r4_ws_shadow_watcher.py 62f728312652f69f0f8ad195a2d5f06fb8a2ecfe75e8c2950887c192a3d3d5c6
paper_evaluator/v3_a_historical_learning_closure_v1.py bab376d3243258fe1aae763f12d96ba787435edc6e49b07a5e4b16df24bc22e5
paper_evaluator/v3_b_bounded_shadow_five.py 2b6f97e2ea90a734f729af3a72d29b6af716fdfe669edf74402658e3a9e6f8b9
paper_evaluator/v3_bounded_four_candidate_compare.py c33aac7cd71563079768c8f1187aec4c2ceb6d9fa875ca71660331dc49bd64de
paper_evaluator/v3_continuity_fresh_review_candidate_v1.py 0f56f607ab0f6fe7654973b60fcdf48b6a132069d6a053fb71f032517c8f9b79
paper_evaluator/v3_entry_handoff_probe.py 6b6a3c82d4d23c9f1a6143acf8bae3798075ac6fc39a8d561578ddea1b7419d2
paper_evaluator/v3_experimental_continuity_volume_review_v1.py a90d027637d13091a0e65ee066deacc50c6de513cc304f0bfcabf8e9e49d4060
paper_evaluator/v3_experimental_paper_family_router_v1.py a1a3ba570e33731cb7cbca16687dc9005a2e00ddb9b33df14d25b2f43b0e871f
paper_evaluator/v3_experimental_paper_initial_review_v1.py 47a275936fcf5cafc9151de103a41078b1cfa9a3ee1a36e8d2245c4cb9224754
paper_evaluator/v3_experimental_paper_journal_v1.py accdd2b59f54fa00ec1a0aacd46bfd91b444c9d6d56d2bbda4707b653f347b00
paper_evaluator/v3_experimental_paper_model_prompt_v1.py a9e5b876ff846af6addfc785edc96319740ef30ba32bf4101c28708c5487f3b6
paper_evaluator/v3_experimental_paper_pathwise_economics_v1.py bdcff9ae40d3849cc91a4387ee70091ee5eb976e415541464cfd6ba46b73fe20
paper_evaluator/v3_extended_reentry_review_v1.py 0e40e34686f73d76f65ee532441a567b2b0f6c5956a1e0579ee77a35709dc53b
paper_evaluator/v3_first_pit_presignal_15m_v1.py 6ebe4d92f6193b0cdc6e317d47880fed0d4f09aa79a84cd09c56608c42116200
paper_evaluator/v3_full_entry_decision_candidate_v1.py 238abadf0eed9a2e582f4fcbe5d5322804042c372e264f2bfeb4b1f3ddf6c50a
paper_evaluator/v3_one_shot_model_compare.py 2e75d15517afcce5036bda22b5c1f8048027aeb982ac55b493e538dcb6980051
paper_evaluator/v3_p3_ab_five_bounded_research.py 05b6bfd821e6fe901a8af4d12341b04ed028a26c747d9ec9c60b81515c21c685
paper_evaluator/v3_p3_early_5m_continuity_research_v1.py dc626dfb778a5862e34fa88a0069ef48087a011c530b904d0f85f5ce3259176b
paper_evaluator/v3_p3_future_diagnostics_offline_v1.py 50a86146db38537d518c97a7f42196622b78f547549b5145c56b754282087d65
paper_evaluator/v3_paper_cloud_receipt_sync_v1.py 416ad4667f92d2d519f093b82fd4652caf6ca78fd0471ebc4e8cdfb4610fcac3
paper_evaluator/v3_paper_context_bridge_v1.py 489ea71f8920fa37645e2e6970675bb08590fd70b7d675b8418141be60aa204a
paper_evaluator/v3_paper_existing_owner_source_bridge_v1.py ae9b1154e2918f1364c079aa4f4f9ca028844f6f42d3b9fd73d5aacad983092c
paper_evaluator/v3_paper_h10_context_read_v1.py 0c5fc25b9fe673f4f5cbaa5dbe15706b87293cee40779699ebfc8c19cce90e80
paper_evaluator/v3_paper_intake_receipt_stage_v1.py 78c77605a00b8eb0605fc1ceefafbfbdfe155a6876d90fb7927013bca7228595
paper_evaluator/v3_paper_minipc_closed_1m_capture_v1.py a395ab04e3295c3f04354bb4afabf94f3017f4ee172e7bf7d40c2d899d32cc55
paper_evaluator/v3_paper_minipc_followup_v1.py b35fc84a7ec10fd6fe2237e3e0e137125e2a5229822e5c7d7eed6dd0de2212f0
paper_evaluator/v3_paper_minipc_learning_health_v1.py 3f06769374b783994994cb597a4f8c1f38595b44aca48374980c28529be3b651
paper_evaluator/v3_paper_minipc_native_launcher_v1.py 048b1e048f113dfac4016f8c6b0895b58e28dfd0a160f7b755fdc260920364ca
paper_evaluator/v3_paper_minipc_one_candidate_v1.py b3fc8f7ac79ca53f85154f23e40d1de747ad20104f2f886ba6ee20c7a7be4e22
paper_evaluator/v3_paper_minipc_selective_tick_v1.py 9d5d277d0cfa5b5b6c7a3d11e7e3a08cb9100ba493e52eefd049728863ba75a0
paper_evaluator/v3_paper_minipc_single_writer_smoke_v1.py 73aa6e93148b85e0af4ce73e8536ae736d559d168c9bf0e8608d966450560539
paper_evaluator/v3_paper_missed_opportunity_followup_v1.py eede5332c0d8166f4f0cc9d7296d962ee9972d8f57bade2e4c00ceb31a8acf35
paper_evaluator/v3_paper_native_scanner_input_v1.py 79c1526e70c4e600c7056e7c79d46106acdeae340a610c299fe7365016f0a685
paper_evaluator/v3_paper_positive_source_entry_v1.py 80a12caef1a93856f4c61c1b3acb538098ded463786eb0a450292012f8d60599
paper_evaluator/v3_paper_post_canary_evidence_verdict_v1.py 4e5b5f1406730c4794defa83f587b3f3a84559d9d6ad02fbdcbb36264f8858b4
paper_evaluator/v3_paper_precas_wait_witness_v1.py d38564872dbdd27bfda889e82323f34a08a0853495d384be01bac4fc6003f0e3
paper_evaluator/v3_paper_shared_candidate_intake_plan_v1.py 93660ef3cfc24c915cb2889ecb060011b0c08e3dadeca609b282ac285bc3de13
paper_evaluator/v3_paper_signed_source_journal_stage_v1.py c223dc34fa5e7abff442a4c345c06259e188e346151b216c075636655521a6d1
paper_evaluator/v3_paper_single_writer_preflight_v1.py ad370cb79b9e5e03bd3a1d00c9caba709e045f6c658edefc049a96d7b3bfbeb7
paper_evaluator/v3_paper_source_owner_hmac_v1.py cc51f3af44179281846c42ea90970aa0ca0cd3557f177fdf9ea439e81cef8f83
paper_evaluator/v3_paper_wait_observer_v1.py 8c22b429542899b6d2b6b0b6f5a6cdf8cfa3aa375e5dec2b721bf362f93a4106
paper_evaluator/v3_second_leg_policy_candidate_v1.py fc389a533cbad06df2b4a1eeac059e243c30bb2b5753ebfae4751d1a2bd14ef6
paper_evaluator/v3_wait_fresh_review_candidate_v1.py de84a451a872108db0fbb44f0a66a824d6afe8aafc2dc0b4c4dd6e381e98bf03
research/v3/v3-experimental-paper-all-lessons-bundle-20261011.json d156bf9c6e21e75cf32059df8d1ad4ec621545325e18967dd59801d59f52249a
supabase/functions/v3-paper-evidence-relay/index.ts 305c742242e586839d9a1e4880b79b4e4ebf8dd4f4ab39e70be7ddf53a38aa8b
supabase/v3-cas-audit-stage4-followup-release.sql 848a3f1086c9ed214cf1e28cfdb9a5a72082b5676fd7117b43f97c1a0327350e
supabase/v3-cas-audit-stage5-original-epoch-seal-INACTIVE.sql 1ae8282be2542fa75fb9f86f99f42a99d9886756ceefe7911e2220b229bc26fa
supabase/v3-cas-prepared-fence-abort-INACTIVE.sql 86dfebe688eda78ba14000a63f534e3295af63dcf19c48e07aab26d75e76fbd6
supabase/v3-cas-prepared-fence-abort-release.sql 7e238d1c469563176d1fe40ccbfd17dc9fccfd6bdac1e3f2127735d2fbf339fe
supabase/v3-cas-prepared-fence-abort-release-readback.sql 8b29462ea37ce69072e415fa3d0afecfdf4d24486d7fbc8033ed7118a08e6950
supabase/v3-experimental-paper-atomic-cas-INACTIVE-20261013.sql 8b27c2392c2c8165660a40e15f5ab896c99da39befcd2201e43220acaa2e1251
tools/check-minipc-v3-physical-writer-readiness.ps1 596306defa076402aaad1a9e52c0af5b9420185ce3a0bcecdfc9e038229c9260
tools/minipc-runtime-supervisor.ps1 25d318f8b5f9fefd91fc28921719e3549e4e19fca1e1bc898e9561d158b49c96
tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1 3f1649306ef6ae6da13ee521849e36e47a8842de3f40f1f5af849f640ef892e7
tools/paper_series_transition_guard.py c6bf0d531ea1986159343fa73b3372285aac1af244c86f20d89ec373b8b9438d
tools/v3_experimental_paper_technical_gate.py 85cd005c053f457156ae2dacb37dfa0a66ab1b91ada815536cb0f0f1083eea4c
tools/v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1 76ce704d5a44e757de85bdcb890bcf2f2e90f7824a60e1af6e5e4f10c377dae7
tools/v3-one-time-originalhost-release.psm1 011480507001212cf9e3e2ee4405886b72f9150a7cf3eedf20d6d93a1dc3c7f0
tools/v3-one-time-paper-release.ps1 1f52c33454fa7b2ae484be2993a54adc6423f2070dad15a8c78cf9e5dc5dda4c
tools/v3-one-time-release.ps1 55fd1e9a47fb91c9b30e564b43c82c48055471e03a00bf3ca99f3784b4f5dd11
tools/v3-one-time-release-authorization.psm1 03729fbe7b431ee45fa2598cee8578f6ef3ff0be954579054146153388953c40
tools/v3-paper-positive-source-candidate.py fe4ec43f5105bd5e1967d20cc71358704db895b4fc8863e03606f94acb962090
""".splitlines())
        self.assertEqual(len(inventory), 84)
        rel = "tools/v3_experimental_paper_technical_gate.py"
        old_commit = "46c5abbd6af16266c1229943db973dc9d6b2fb4f"
        r7_commit = "da386ecc15ea1d2df207628d3f5016126961518f"
        def check(inv, commit=old_commit, post=True, altered_gate=False,
                  wrong_python=False, duplicate=False):
            with tempfile.TemporaryDirectory() as t:
                stage = Path(t) / "Staging" / ("V3Paper-INACTIVE-" + commit[:12])
                p = stage / rel
                p.parent.mkdir(parents=True)
                raw = original + (b"\n# modified core\n" if altered_gate else b"")
                p.write_bytes(raw)
                inv = dict(inv, **{rel:hashlib.sha256(raw).hexdigest()})
                rows = [{"relative_path":k,"sha256":v} for k,v in inv.items()]
                if duplicate:
                    rows.append(rows[0])
                (stage/"v3-paper-inactive-source-manifest.json").write_text(
                    json.dumps({"source_git_sha":commit,"source_manifest":rows}))
                fake = Path(t)/"offline-interpreter-fixture"
                fake.write_bytes(b"OFFLINE_INTERPRETER_FIXTURE")
                def digest(data=b""):
                    if data==b"OFFLINE_INTERPRETER_FIXTURE" and not wrong_python:
                        return SimpleNamespace(hexdigest=lambda:
                            "72b29481593c5da37c99248c82777fbfb56217ea7809b771bc760d0a9ecb179b")
                    return hashlib.sha256(data)
                env = load(gate, ["_pr692_original_proof_pins"],
                           hashlib=SimpleNamespace(sha256=digest),
                           sys=SimpleNamespace(flags=SimpleNamespace(optimize=0),executable=str(fake)),
                           __file__=str(p))
                return env["_pr692_original_proof_pins"](pr699=True,postcas_reuse=post)
        self.assertEqual(check(inventory), (
            "edf23b4553d3a6a7221dc64d55e9bffc64215a554b5de0d3978b68e4782e7d37",
            "891658b679e20b9fc17a2f7c949f65ee73ebb808b352b8e8a134ca9189166721"))
        self.assertIsNone(check(inventory,commit=r7_commit))
        for kw in (dict(post=False),dict(altered_gate=True),dict(wrong_python=True),dict(duplicate=True)):
            self.assertIsNone(check(inventory,**kw))
        # Added/changed R7 positions, journals, relay and capital logic must
        # never be normalized by the old post-CAS compatibility rule.
        for key in ("paper_evaluator/v3_paper_position_protection_v1.py",
                    "paper_evaluator/v3_paper_exit_replay_v1.py",
                    "paper_evaluator/v3_experimental_paper_journal_v1.py",
                    "paper_evaluator/v3_paper_cloud_receipt_sync_v1.py",
                    "supabase/functions/v3-paper-evidence-relay/index.ts"):
            self.assertIsNone(check(dict(inventory,**{key:"a"*64})))

    def test_current_unbounded_lease_exact_binding(self):
        tree = ast.parse(LAUNCHER.read_bytes())
        fn = next(n for n in tree.body if getattr(n,"name","") ==
                  "dispatch_after_native_release_readback")
        node = next(n for n in fn.body if isinstance(n,ast.If)
                    and ast.unparse(n.test)=="postcas_reuse or same_series_transition or unbounded_packet")
        compiled = compile(ast.Module(body=[node],type_ignores=[]),"actual native lease","exec")
        scope = "V3_PAPER_RUNTIME_UNTIL_REVOKED"
        kind = "V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1"
        spec = dict(kind=kind,phase="REPEATED_PAPER",candidate=None,preflight=None,release_root="root")
        for field in ("series_id","repo_sha","bundle_sha256","strategy_sha256",
                      "journal","capture_dir","model_reservations","ack_file"):
            spec[field] = field
        lease = dict(scope=scope,runtime_spec=spec,approval_sha256="a"*64,
                     not_before_utc=(NOW-timedelta(seconds=1)).isoformat(),expires_at_utc=None)
        def check(current, same_series=False):
            exec(compiled,dict(globals(),postcas_reuse=not same_series,
                same_series_transition=same_series,unbounded_packet=True,
                report={"runtime_lease":current},phase_args=dict(spec),release_root="root",
                UNBOUNDED_SCOPE=scope,UNBOUNDED_SPEC=kind,
                REPEATED_SPEC="V3_NATIVE_REPEATED_PAPER_RUNTIME_SPEC_V1",
                FILE_SHA=re.compile("[a-f0-9]{64}"),_originalhost_wall_clock_utc=lambda:NOW,
                release_packet={"bounded_research_scope":{"max_observation_days":None}}))
        check(lease)
        check(lease, same_series=True)
        with self.assertRaises(ValueError):
            check(dict(lease, approval_sha256="bad"), same_series=True)
        for kw in (dict(scope="V3_PAPER_RUNTIME_REPEATED"),dict(approval_sha256="bad"),
                   dict(not_before_utc=(NOW+timedelta(seconds=1)).isoformat()),
                   dict(expires_at_utc=""),dict(runtime_spec=None)):
            with self.assertRaises(ValueError):
                check(dict(lease,**kw))
        for k in spec:
            with self.assertRaises(ValueError):
                check(dict(lease,runtime_spec=dict(spec,**{k:"wrong"})))
        with self.assertRaises(ValueError):
            check(None)


class R7ScannerExpiryContinuity(unittest.TestCase):
    def setUp(self):
        from tests.test_v3_paper_minipc_one_candidate_v1 import (
            SID, fixture, stage_scanner_original, one_candidate, dt,
        )
        self.sid, self.dt = SID, dt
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
                          self.sid, self.journal)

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
        env = dict(self.env, scan=self.scan, candidate=self.candidate, series_id=self.sid,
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
                           ("known_at_utc", self.dt(1)), ("known_at_utc", self.dt(8000))):
            with self.subTest(key=key):
                row = dict(original, **{key: value})
                self.receipt.write_text(json.dumps(row))
                self.assertFalse(self.accepted())
        self.receipt.write_bytes(self.original)
        self.assertTrue(self.accepted())


class OptionalProjectionIsolation(unittest.TestCase):
    def setUp(self):
        self.env = load(LAUNCHER, ["_publish_optional_position_report",
                                   "_terminal_writer_failure_detail"])
        self.report = self.env["_publish_optional_position_report"]

    def test_reporting_failure_never_fabricates_a_projection(self):
        calls = []
        def unavailable(path, value):
            calls.append((path, value))
            raise OSError("projection unavailable")
        self.assertFalse(self.report(Path("state"), {"positions": []}, unavailable))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0].name, "v3-paper-position-protection.json")
        self.assertFalse(self.report(Path("state"), {"oversized": "x"*1000001},
                                     lambda *_: self.fail("oversized projection written")))
        self.assertTrue(self.report(Path("state"), {"positions": []},
                                    lambda path, value: calls.append((path, value))))
        self.assertEqual(len(calls), 2)

    def test_integrity_errors_not_reclassified_as_reporting_failure(self):
        for value in (float("nan"), object()):
            with self.assertRaises((ValueError, TypeError)):
                self.report(Path("state"), {"invalid": value},
                            lambda *_: self.fail("invalid report written"))
        def unsafe(*_):
            raise ValueError("integrity boundary")
        with self.assertRaisesRegex(ValueError, "integrity boundary"):
            self.report(Path("state"), {"positions": []}, unsafe)

    def test_terminal_failure_diagnostic_is_not_authority(self):
        site = {"file": "worker.py", "function": "run", "line": 10}
        result = self.env["_terminal_writer_failure_detail"](
            ValueError("private secret must not appear"), "FIRST_SCANNER_MODEL_P4",
            site, "VALUEERROR")
        self.assertEqual(result["failure_site"], site)
        self.assertEqual(result["phase"], "FIRST_SCANNER_MODEL_P4")
        self.assertFalse(result["recovery_authorized"])
        self.assertFalse(result["automatic_replay"])
        self.assertNotIn("private secret", json.dumps(result))

    def test_actual_cycle_reports_projection_outage_without_overriding_protection(self):
        tree = ast.parse(LAUNCHER.read_bytes())
        fn = next(n for n in tree.body if getattr(n, "name", "") == "_run_repeated_paper")
        branch = next(n for n in ast.walk(fn) if isinstance(n, ast.If)
                      and ast.unparse(n.test) == "not position_report_ok or followup_selection_failed")
        for restricted in (True, False):
            env = dict(position_report_ok=False, followup_selection_failed=False,
                       scanner_ready=True, position_restricted=restricted,
                       cycle_status="POSITION_PROTECTION_NOT_COMPLETE_INTAKE_HELD",
                       first_cycle_failure=("POSITION_PROTECTION_NOT_COMPLETE_INTAKE_HELD" if restricted else None),
                       protection_ok=not restricted)
            exec(compile(ast.Module(body=[branch], type_ignores=[]),
                         "actual cycle reporting outage", "exec"), env)
            self.assertTrue(env["scanner_ready"])
            self.assertEqual(env["position_restricted"], restricted)
            self.assertEqual(env["cycle_status"],
                             "POSITION_PROTECTION_NOT_COMPLETE_INTAKE_HELD" if restricted else
                             "POSITION_REPORT_UNAVAILABLE")

    def test_unknown_optional_write_exception_is_degraded(self):
        def unavailable(*_):
            raise RuntimeError("unavailable projection")
        self.assertFalse(self.report(Path("state"), {"positions": []}, unavailable))


class R7ScannerNoEntryContinuity(unittest.TestCase):
    def make_case(self, mutate=None, source_error=None):
        from tests.test_v3_paper_minipc_one_candidate_v1 import (
            SID, REVISION, fixture, stage_scanner_original, one_candidate, dt,
        )
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        journal, budgets = Path(temp.name) / "journal", Path(temp.name) / "budgets"
        journal.mkdir()
        budgets.mkdir()
        xs = fixture()
        candidate = dict(xs[0], entry_origin="SCANNER")
        stage_scanner_original(journal, candidate)
        if mutate is not None:
            mutate(xs)

        def acquire(_):
            if source_error is not None:
                raise source_error
            return tuple(xs[1:])

        # Exercise the actual staged worker and its immutable receipts,
        # without calling a model, public network or Paper runtime.
        result = one_candidate(
            candidate=candidate, series_id=SID,
            local_receipts=journal, model_reservations=budgets,
            admit_staged_scanner_no_model=True,
            acquire=acquire, clock=lambda: dt(12))
        scan = dict(
            status="FIRST_SCANNER_RULE_OR_SOURCE_INCOMPLETE_HOLD",
            series_id=SID, candidate_id=candidate["candidate_id"],
            rule_result=result, paper_entry_receipt_verified_local=False,
            paper_entry_receipt_sha256=None,
            paper_entry_status="NO_VERIFIED_FINAL_P4_HOLD",
            independent_cloud_paper_fill_ack=False, paper_writer_active=False,
            model_http_calls=0, model_http_attempts_reserved=0,
            orders=False, real_money_actions=False)
        env = load(
            LAUNCHER, ["_scanner_no_entry_disposition", "_scanner_expiry_is_durable",
                       "_bounded_release_json"],
            REVISION=REVISION,
            _originalhost_wall_clock_utc=lambda: datetime.fromisoformat(dt(13).replace("Z","+00:00")))
        return env, scan, candidate, SID, journal, budgets

    def run_disposition(self, case):
        env, scan, candidate, sid, journal, budgets = case
        return env["_scanner_no_entry_disposition"](scan, candidate, sid, journal)

    def verify_actual_branch(self, case, expected, healthy):
        env, scan, candidate, sid, journal, budgets = case
        before = {p.name:p.read_bytes() for p in journal.glob("*.json")}
        fn = next(n for n in ast.parse(LAUNCHER.read_bytes()).body
                  if getattr(n, "name", "") == "_run_repeated_paper")
        branch = next(n for n in ast.walk(fn) if isinstance(n, ast.If)
                      and isinstance(n.test, ast.Compare)
                      and isinstance(n.test.comparators[0], ast.Constant)
                      and n.test.comparators[0].value == "FIRST_SCANNER_POSITION_BUDGET_HOLD"
                      and ast.unparse(n.test.left) == "scan.get('status')")
        code = compile(ast.Module(body=[branch], type_ignores=[]),
                       "actual scanner continuity branch", "exec")
        env = dict(env, scan=scan, candidate=candidate, series_id=sid,
                   cid=candidate["candidate_id"], params={"journal":journal},
                   scanner_ready=True, pending={"existing-position"},
                   unbounded=True, note_maintenance=lambda *_: None)
        if expected is None:
            with self.assertRaisesRegex(ValueError, "requires reconciliation"):
                exec(code, env)
        else:
            exec(code, env)
            self.assertEqual(env["cycle_status"], expected)
            self.assertIs(env["scanner_ready"], healthy)
        self.assertEqual(env["pending"], {"existing-position"})
        self.assertEqual(before, {p.name:p.read_bytes() for p in journal.glob("*.json")})
        self.assertFalse(list(budgets.glob("*.json")))

    def test_real_candidate_rejection_and_quote_data_dispositions(self):
        cases = (
            (lambda xs: xs[3].update(minimum_order_passed=False),
             "CORE_ENTRY_OR_TRADABILITY_NOT_READY",
             "SCANNER_INELIGIBLE_NO_REPLAY", True),
            (lambda xs: xs[2].update(bid=11.0),
             "UNKNOWN_INVERTED_OR_INVALID_EXECUTION_QUOTE",
             "SCANNER_CANDIDATE_DATA_UNAVAILABLE_NO_REPLAY", True),
        )
        for mutation, review, expected, healthy in cases:
            with self.subTest(review=review):
                case = self.make_case(mutation)
                self.assertEqual(case[1]["rule_result"]["review_status"], review)
                self.assertEqual(self.run_disposition(case), expected)
                self.verify_actual_branch(case, expected, healthy)

    def test_real_source_timeout_and_nontransient_failure(self):
        for error in (TimeoutError("offline timeout"), ConnectionResetError("offline reset")):
            with self.subTest(error=type(error).__name__):
                case = self.make_case(source_error=error)
                self.assertEqual(case[1]["rule_result"]["status"], "UNKNOWN_SOURCE_INPUT_FAILED")
                expected = "SCANNER_CANDIDATE_TRANSPORT_UNAVAILABLE_NO_REPLAY"
                self.assertEqual(self.run_disposition(case), expected)
                self.verify_actual_branch(case, expected, True)
        case = self.make_case(source_error=ValueError("ambiguous source identity"))
        self.assertIsNone(self.run_disposition(case))
        self.verify_actual_branch(case, None, False)

    def test_all_explicit_market_data_statuses_and_clock_bound_expiry(self):
        from tests.test_v3_paper_minipc_one_candidate_v1 import dt
        cases = (
            ("UNKNOWN_COIN_ATR_LOW_OR_VOLUME", None,
             "SCANNER_CANDIDATE_DATA_UNAVAILABLE_NO_REPLAY"),
            ("UNKNOWN_STALE_EXECUTION_OR_METADATA", None,
             "SCANNER_CANDIDATE_DATA_UNAVAILABLE_NO_REPLAY"),
            ("UNKNOWN_REQUIRED_INITIAL_PIT_OR_QUOTE", "CLOSED_1M_5M_15M_COIN",
             "SCANNER_CANDIDATE_DATA_UNAVAILABLE_NO_REPLAY"),
            ("UNKNOWN_REQUIRED_INITIAL_PIT_OR_QUOTE", "KRAKEN_EXECUTION_METADATA",
             "SCANNER_CANDIDATE_DATA_UNAVAILABLE_NO_REPLAY"),
            ("UNKNOWN_REQUIRED_INITIAL_PIT_OR_QUOTE", "ORIGINAL_CANDIDATE_TIME", None),
            ("UNKNOWN_KRAKEN_EUR_PAIR_MISMATCH", None, None),
            ("UNKNOWN_EXECUTION_OR_METADATA_CLOCK", None, None),
            ("UNKNOWN_CANONICAL_CANDIDATE", None, None),
            ("UNRECOGNIZED_FUTURE_STATUS", None, None),
            ("STALE_OR_FUTURE_ORIGINAL_CANDIDATE", None, None),
        )
        for status, stage, expected in cases:
            with self.subTest(status=status, stage=stage):
                case = self.make_case(lambda xs: xs[3].update(minimum_order_passed=False))
                env, scan, candidate, sid, journal, _ = case
                key = "|".join((sid, candidate["candidate_id"], "FULL_REVIEW_ELIGIBILITY", "FRESHRECHECK"))
                path = journal / (hashlib.sha256(key.encode()).hexdigest() + ".json")
                row = json.loads(path.read_bytes())
                row["data"].update(review_status=status, phase_failure_stage=stage, review_checks={})
                path.write_text(json.dumps(row), encoding="utf-8")
                scan["rule_result"]["review_status"] = status
                self.assertEqual(self.run_disposition(case), expected)
                if status == "STALE_OR_FUTURE_ORIGINAL_CANDIDATE":
                    # Stale and future-clock cases share the producer status.
                    # Only an actually elapsed age can be accepted.
                    row["known_at_utc"] = dt(1000)
                    path.write_text(json.dumps(row), encoding="utf-8")
                    env["_scanner_no_entry_disposition"].__globals__["_originalhost_wall_clock_utc"] = (
                        lambda: datetime.fromisoformat(dt(1001).replace("Z","+00:00")))
                    self.assertEqual(self.run_disposition(case), "SCANNER_ORIGINAL_EXPIRED_NO_REPLAY")

    def test_foreign_unsafe_or_incomplete_evidence_never_normalized(self):
        case = self.make_case(lambda xs: xs[3].update(minimum_order_passed=False))
        env, scan, candidate, sid, journal, _ = case
        check = env["_scanner_no_entry_disposition"]
        self.assertEqual(self.run_disposition(case), "SCANNER_INELIGIBLE_NO_REPLAY")
        for key, value in (("series_id","foreign"),("candidate_id","foreign"),
                           ("paper_entry_receipt_verified_local",True),
                           ("paper_entry_receipt_sha256","a"*64),
                           ("independent_cloud_paper_fill_ack",True),
                           ("paper_writer_active",True),("model_http_calls",1),
                           ("model_http_attempts_reserved",1),("orders",True),
                           ("real_money_actions",True),("paper_entry_status","FILLED"),
                           ("status","FIRST_SCANNER_RULE_OR_LEDGER_INCOMPLETE_HOLD")):
            with self.subTest(key=key):
                self.assertIsNone(check(dict(scan, **{key:value}),candidate,sid,journal))
        key = "|".join((sid, candidate["candidate_id"], "FULL_REVIEW_ELIGIBILITY", "FRESHRECHECK"))
        review = journal / (hashlib.sha256(key.encode()).hexdigest() + ".json")
        raw = review.read_bytes()
        for field, value in (("pair","OTHER/EUR"),("result","PASS"),("orders",True),
                             ("real_money_actions",True),("known_at_utc","2099-01-01T00:00:00Z"),
                             ("revision","V3-FOREIGN")):
            row = json.loads(raw)
            row[field] = value
            review.write_text(json.dumps(row), encoding="utf-8")
            self.assertIsNone(self.run_disposition(case))
        review.unlink()
        self.assertIsNone(self.run_disposition(case))
        review.write_bytes(raw)
        for phase in ("MODEL_REQUEST", "P4_VALIDATION", "PAPER_FILL"):
            key = "|".join((sid, candidate["candidate_id"], phase, "FRESHRECHECK"))
            p = journal / (hashlib.sha256(key.encode()).hexdigest() + ".json")
            p.write_text("{}", encoding="utf-8")
            self.assertIsNone(self.run_disposition(case))
            p.unlink()
        self.assertEqual(self.run_disposition(case), "SCANNER_INELIGIBLE_NO_REPLAY")



if __name__ == "__main__":
    unittest.main()
