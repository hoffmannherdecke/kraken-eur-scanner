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
                if kwargs.get("position_sweep") is True:
                    self.assertEqual(phase, "FOLLOWUP_6H24H72H")
                    return {"position_checks_complete": True, "new_intake_allowed_before_recheck": True,
                            "positions": []}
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

            env = load(LAUNCHER, ["_owner_http_retry_at", "_native_guard_retry_at", "_run_repeated_paper"],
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
                position_inventory=lambda *a: {"seen": {"existing-paper-candidate"}, "research_pending": set(pending),
                    "positions": {}, "conflicts": {}, "pending_trade_event_ids": [], "acked_without_local": []},
                _scanner_candidate_capture=lambda *a: capture / "candidate.json",
                _bounded_release_json=read_json, _replace_json=write_json,
                prepare_next_scanner_input=lambda **kw: None,
                utc=datetime.fromisoformat)
            with self.assertRaises(ReadbackHold):
                env["_run_repeated_paper"](args=None, spec=spec,
                    params=dict(journal=journal, capture_dir=capture, ack_file=root/"ack.json", series_id=series,
                                repo_sha=spec["repo_sha"], bundle_sha256=spec["bundle_sha256"],
                                strategy_sha256=spec["strategy_sha256"], phase="CLOUD_RECEIPT_ACK"),
                    packet=dict(primary_decision_route="FREE",
                                bounded_research_scope=dict(max_observation_days=None,max_candidates=None)),
                    token="offline-test")
            self.assertEqual(attempts[:8], [0,30,90,210,450,750,1050,1350])
            self.assertEqual([p for _,p in actions],
                ["FOLLOWUP_6H24H72H","CLOUD_RECEIPT_ACK","FOLLOWUP_6H24H72H","CLOUD_RECEIPT_ACK"])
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



class InstalledCadenceAdapter(unittest.TestCase):
    """Review the real PR776 overlay seam, without invoking host or credentials."""

    def test_exact_guard_hash_and_adapter_pin(self):
        guard = (ROOT / "tools/minipc-github-cadence-guard.py").read_bytes()
        self.assertEqual(hashlib.sha256(guard).hexdigest(),
                         "1944e9cc3af3550383803acbe748bd9a59860106a5bca712793ce0373c0e0ae5")
        self.assertEqual(hashlib.sha256(guard.replace(b"\n", b"\r\n")).hexdigest(),
                         "c52ea05f6102d90e83c187c4a2d7f8c4fd83fdcfbafa45d20a2516e5afc25814")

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
            for hunk in hunks[:2]:
                exact_new = "\n".join(l[1:] for l in hunk.splitlines() if l[0] in " +") + "\n"
                self.assertEqual(source.count(exact_new), 1)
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
            self.assertEqual(ast.dump(actual[0]), ast.dump(helper[0]))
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
            for i, delay in enumerate((5, 10, 20)):
                self.assertEqual(check(dict(diag,read_failure=typ),i), NOW+timedelta(seconds=delay))
        for attempt in (3, 4, -1, True):
            self.assertIsNone(check(diag,attempt))
        for key in ("TASK_RUNNING","TASK_ACTION_COUNT","TASK_SYSTEM","OLD_INTAKE_DISABLED",
                    "AFTERCARE_READY","TASK_ACTION_PIN","LAUNCHER_PIN"):
            self.assertIsNone(check(dict(diag,failed_checks=diag["failed_checks"]+[key])))
        for val in (None,"CIM_OTHER","UNKNOWN",[],{}):
            self.assertIsNone(check(dict(diag,read_failure=val)))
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
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        source = path.read_text(encoding="utf-8")
        target = "596306defa076402aaad1a9e52c0af5b9420185ce3a0bcecdfc9e038229c9260"
        if digest != target:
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
        self.assertEqual(hashlib.sha256(source.encode("utf-8")).hexdigest(), target)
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

if __name__ == "__main__":
    unittest.main()
