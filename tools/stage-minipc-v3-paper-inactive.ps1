param(
  [Parameter(Mandatory=$true)][string]$SourceRoot,
  [Parameter(Mandatory=$true)][string]$ExpectedSourceSha,
  [string]$TradingRoot=(Join-Path $env:USERPROFILE 'Trading'),
  [switch]$Stage,
  [string]$Confirm='',
  [switch]$CanonicalGitBytes,
  [string]$RoutineSeriesId=''
)
# Original Issue #99: ONE-SHOT, source-only, INACTIVE V3 Paper release stage.
# Default is READ-ONLY. This is not a launcher, updater, task installer, Cloud
# CAS, Edge deploy, model caller, Supervisor or trading approval.
$ErrorActionPreference='Stop'

function Need([bool]$Condition,[string]$Reason) {
  if(-not $Condition){throw ('V3_INACTIVE_CODE_STAGE_BLOCKED: '+$Reason)}
}
function IsUnder([string]$Path,[string]$Root) {
  $base=[IO.Path]::GetFullPath($Root).TrimEnd('\','/')
  $child=[IO.Path]::GetFullPath($Path).TrimEnd('\','/')
  return $child.Equals($base,[StringComparison]::OrdinalIgnoreCase) -or
    $child.StartsWith($base+[IO.Path]::DirectorySeparatorChar,
                      [StringComparison]::OrdinalIgnoreCase)
}
function Fingerprint([string]$FilePath) {
  Need (Test-Path -LiteralPath $FilePath -PathType Leaf) 'tracked source missing'
  $item=Get-Item -LiteralPath $FilePath -Force -ErrorAction Stop
  Need (-not [bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'linked file forbidden'
  $hash=([string](Get-FileHash -LiteralPath $FilePath -Algorithm SHA256 -ErrorAction Stop).Hash).ToLowerInvariant()
  Need ($hash -cmatch '^[0-9a-f]{64}$') 'invalid file digest'
  return $hash
}

Need ($ExpectedSourceSha -cmatch '^[0-9a-f]{40}$') 'exact reviewed source SHA required'
Need (-not $CanonicalGitBytes -or $Stage) 'canonical bytes require explicit source-only staging'
Need (-not $RoutineSeriesId -or ($Stage -and $CanonicalGitBytes -and
      $RoutineSeriesId -cmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$')) 'exact routine series and canonical stage required'
Need (Test-Path -LiteralPath $SourceRoot -PathType Container) 'independent source checkout missing'
Need (Test-Path -LiteralPath $TradingRoot -PathType Container) 'Trading root missing'
$source=[IO.Path]::GetFullPath((Resolve-Path -LiteralPath $SourceRoot).ProviderPath)
$trading=[IO.Path]::GetFullPath((Resolve-Path -LiteralPath $TradingRoot).ProviderPath)
Need (-not [bool]((Get-Item -LiteralPath $source -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) 'linked source root'
Need (-not (IsUnder $source $trading)) 'source MUST be a separate, independently pinned checkout outside Trading'
$root=(& git -C $source rev-parse --show-toplevel 2>$null)
Need ($LASTEXITCODE -eq 0 -and $root -and
  [IO.Path]::GetFullPath(([string]$root).Trim()).TrimEnd('\','/') -ieq $source.TrimEnd('\','/')) 'not a clean separate Git root'
$head=(& git -C $source rev-parse HEAD 2>$null)
Need ($LASTEXITCODE -eq 0 -and $head -and ([string]$head).Trim() -ceq $ExpectedSourceSha) 'source Git HEAD differs from reviewed release'
$uncommitted=@(& git -C $source status --porcelain --untracked-files=normal 2>$null | Where-Object {$_})
Need ($LASTEXITCODE -eq 0 -and $uncommitted.Count -eq 0) 'independent source checkout dirty'

# Select *tracked code only*. This intentionally includes its full existing
# paper_evaluator and market_data Python dependencies rather than a handpicked
# incomplete subset pretending to be a bootable V3 writer. No .env, database,
# secrets, logs, user state, new daemon or Task definitions are imported.
$bundle='research/v3/v3-experimental-paper-all-lessons-bundle-20261011.json'
$relay='supabase/functions/v3-paper-evidence-relay/index.ts'
# The current native launcher imports the original six-proof technical gate.
# The technical gate itself lazily imports the ORIGINAL Paper-series transition
# guard. Both existing tools/*.py source bytes are required even for a real
# pinned V3 release. Keep them in the ONE original staging manifest.
# The existing evaluator and V3 model path import build_context here.
# Root module must be pinned alongside its paper_evaluator package.
$coreSupport='paper_context.py'
$operatorSource=@(
 'tools/v3-one-time-release.ps1',
 'tools/v3-one-time-release-authorization.psm1',
 'tools/v3-one-time-paper-release.ps1',
 # Same-series operator and its exact SQL are one mandatory staged pair.
 'tools/v3-one-time-paper-same-series.ps1',
 'supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql',
 'supabase/v3-cas-audit-stage4-followup-release.sql','supabase/v3-cas-audit-stage5-original-epoch-seal-INACTIVE.sql',
 'tools/v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1',
 'tools/v3-one-time-originalhost-release.psm1',
 'supabase/v3-experimental-paper-atomic-cas-INACTIVE-20261013.sql',
 'supabase/v3-cas-prepared-fence-abort-INACTIVE.sql',
 'supabase/v3-cas-prepared-fence-abort-release.sql',
 'supabase/v3-cas-prepared-fence-abort-release-readback.sql',
 'tools/minipc-runtime-supervisor.ps1',
 'tools/check-minipc-v3-physical-writer-readiness.ps1',
 'tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1',
 'tools/v3_experimental_paper_technical_gate.py',
 'tools/paper_series_transition_guard.py'
)
$economicsSource=@(
 'tools/mistral-transfer.psm1',
 'tools/r7_strategy/R7-Paper-Nachbetrachtung.py',
 'tools/r7_strategy/R7-Paper-Beobachtung.py',
 'tools/r7_strategy/R7-Originaldaten-Vergleich-v2.py',
 'tools/r7_strategy/R7-Paper-Wirtschaftsreplay.py',
 'tools/r7_strategy/R7-Paper-Lernvergleich-v3.py',
 'tools/r7_strategy/R7-Parametervergleich-P1-P2-v1.json'
)
$tracked=@(& git -C $source ls-files --cached -- paper_evaluator market_data $coreSupport $bundle $relay $operatorSource $economicsSource 2>$null)
Need ($LASTEXITCODE -eq 0) 'tracked source inventory unavailable'
$selected=@($tracked | Where-Object {
  $_ -cmatch '^(paper_evaluator|market_data)/[A-Za-z0-9_]+\.py$' -or
  $_ -cin @('tools/v3_experimental_paper_technical_gate.py',
             'tools/paper_series_transition_guard.py') -or
  $_ -ceq $coreSupport -or $_ -ceq $bundle -or $_ -ceq $relay -or $_ -cin $operatorSource -or $_ -cin $economicsSource
} | Sort-Object -Unique)
# Reuse the existing original V3 technical gate's verified local Python
# source closure, not a manually chosen subset. This is SOURCE ONLY.
$closureProgram=Join-Path $source 'tools/v3_experimental_paper_technical_gate.py'
Need (Test-Path -LiteralPath $closureProgram -PathType Leaf) 'source closure gate absent'
$python=Get-Command -Name python -CommandType Application -ErrorAction Stop |
    Select-Object -First 1
Need ($null -ne $python) 'source-only Python interpreter missing'
$closureJson=& ([string]$python.Source) -B $closureProgram --source-closure-readonly --source-root $source
Need ($LASTEXITCODE -eq 0 -and $closureJson) 'original transitive source closure could not be read'
$closure=($closureJson -join "`n") | ConvertFrom-Json
Need ([string]$closure.kind -ceq 'V3_NATIVE_SOURCE_IMPORT_CLOSURE_READONLY_V1' -and
      [string]$closure.inspection_authority -ceq 'SOURCE_ONLY_NO_ORIGINALHOST_OR_CLOUD_ACK' -and
      $closure.static_local_import_closure_complete -eq $true -and
      $closure.paper_release_authorized -eq $false -and
      $closure.actual_loaded_python_bytecode_independently_verified -eq $false -and
      [string]$closure.candidate_transitive_source_sha256 -cmatch '^[a-f0-9]{64}$') 'transitive stage import closure incomplete'
$rows=@($closure.candidate_transitive_files)
Need ($rows.Count -ge 20 -and $rows.Count -le 512 -and
      $rows.Count -eq [int]$closure.candidate_transitive_file_count) 'invalid transitive closure size'
$allPythonTracked=@(& git -C $source ls-files --cached -- '*.py' 2>$null)
Need ($LASTEXITCODE -eq 0) 'tracked Python dependency inventory unavailable'
$closureFiles=@()
$closureHashes=@{}
foreach($record in $rows){
 $rel=[string]$record[0]
 $sha=[string]$record[1]
 Need ($rel -cmatch '^[A-Za-z_][A-Za-z0-9_./-]*\.py$' -and
       $rel -notmatch '(^|/)\.\.(/|$)' -and
       $rel -notmatch '//|\\' -and
       $allPythonTracked -ccontains $rel -and
       $sha -cmatch '^[0-9a-f]{64}$') 'unsafe or untracked transitive Python dependency'
 Need (-not $closureHashes.ContainsKey($rel)) 'duplicate transitive dependency'
 $closureHashes[$rel]=$sha
 $closureFiles+=@($rel)
}
$selected=@(($selected + $closureFiles) | Sort-Object -Unique)

$must=@(
 'paper_evaluator/v3_paper_minipc_one_candidate_v1.py',
 'paper_evaluator/v3_paper_minipc_selective_tick_v1.py',
 'paper_evaluator/v3_paper_cloud_receipt_sync_v1.py',
 'paper_evaluator/v3_paper_shared_candidate_intake_plan_v1.py',
 'paper_evaluator/v3_paper_existing_owner_source_bridge_v1.py',
 'paper_evaluator/v3_paper_intake_receipt_stage_v1.py',
 'paper_evaluator/v3_paper_signed_source_journal_stage_v1.py',
 'paper_evaluator/v3_paper_single_writer_preflight_v1.py',
 'paper_evaluator/v3_paper_minipc_native_launcher_v1.py',
 'tools/v3_experimental_paper_technical_gate.py',
 'tools/paper_series_transition_guard.py',
 'market_data/__init__.py',
 $coreSupport,$bundle,$relay
) + $operatorSource + $economicsSource
foreach($required in $must){Need ($selected -ccontains $required) 'required tracked V3 dependency absent'}
Need ($selected.Count -ge 20 -and $selected.Count -le 350) 'source allowlist count outside bounded range'

$stageParent=Join-Path $trading 'Staging'
Need (Test-Path -LiteralPath $stageParent -PathType Container) 'existing Staging parent missing'
Need (-not [bool]((Get-Item -LiteralPath $stageParent -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) 'linked Staging parent'
$target=Join-Path $stageParent ('V3Paper-INACTIVE-'+$ExpectedSourceSha.Substring(0,12))
Need (-not (Test-Path -LiteralPath $target)) 'stage target exists: no overwrite or automatic retry'
$manifest=@(
 foreach($rel in $selected){
  $file=Join-Path $source ($rel.Replace('/','\'))
  Need (IsUnder $file $source) 'source path escaped checkout'
  $folder=Split-Path -Parent $file
  Need (-not [bool]((Get-Item -LiteralPath $folder -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) 'linked source folder'
  $digest=Fingerprint $file
  if($closureHashes.ContainsKey($rel)){
    Need ($digest -ceq [string]$closureHashes[$rel]) 'closure dependency source hash changed'
  }
  [pscustomobject]@{
   relative_path=$rel
   sha256=$digest
  }
 }
)
$report=[ordered]@{
  kind='V3_PAPER_INACTIVE_ISOLATED_SOURCE_STAGE_V1'
  status='READ_ONLY_SOURCE_PREFLIGHT_PASS_NOT_STAGED'
  source_git_sha=$ExpectedSourceSha
  target_directory=(Split-Path $target -Leaf)
  tracked_code_files=$manifest.Count
  source_manifest=$manifest
  static_transitive_closure_file_count=$rows.Count
  static_transitive_closure_sha256=$closure.candidate_transitive_source_sha256
  static_transitive_closure_files=@($closureFiles | Sort-Object)
  source_closure_is_only_candidate_not_loaded_code_ack=$true
  source_only=$true
  original_v2r4_unchanged=$true
  task_changes=$false
  supervisor_restart=$false
  model_calls=0
  cloud_cas_performed=$false
  cloud_edge_deployed=$false
  release_proofs_credited=0
  v3_writer_installed=$false
  v3_paper_activated=$false
  real_money_actions=$false
}
if(-not $Stage){
  $report | ConvertTo-Json -Depth 7
  return
}
Need ($Confirm -ceq 'V3_SOURCE_ONLY_INACTIVE_NO_TASKS') 'independent explicit source-only staging confirmation required'
# ONLY a new directory under Staging. Do not touch repos, Runtime,
# Research, backups, the original V2R4 tasks, Secrets, or the relay.
New-Item -ItemType Directory -Path $target -ErrorAction Stop | Out-Null
foreach($item in $manifest){
  $relative=[string]$item.relative_path
  $origin=Join-Path $source ($relative.Replace('/','\'))
  $destination=Join-Path $target ($relative.Replace('/','\'))
  $parent=Split-Path $destination -Parent
  if(-not (Test-Path -LiteralPath $parent -PathType Container)){
    New-Item -ItemType Directory -Path $parent -Force -ErrorAction Stop | Out-Null
  }
  Copy-Item -LiteralPath $origin -Destination $destination -ErrorAction Stop
  Need ((Fingerprint $destination) -ceq [string]$item.sha256) 'staged source checksum mismatch'
}
if($CanonicalGitBytes){
 # Canonical tracked Git blobs, not checkout-dependent Windows line endings.
 # Only the already selected files in the newly created inactive stage.
 $code=@'
import hashlib, json, os, re, subprocess, sys
from pathlib import Path
src, target, commit = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
paths = sys.argv[4:]
def need(ok, msg):
    if not ok:
        raise ValueError(msg)
need(re.fullmatch(r'[0-9a-f]{40}', commit) is not None, 'commit')
need(20 <= len(paths) <= 350 and len(set(paths)) == len(paths), 'inventory')
need(all(re.fullmatch(r'[A-Za-z0-9_./-]+', p) and not p.startswith('/') and
         '..' not in p.split('/') and '//' not in p for p in paths), 'paths')
def git(*args):
    return subprocess.check_output(['git', '-C', str(src), *args], timeout=120)
need(git('rev-parse', 'HEAD').decode().strip() == commit, 'source HEAD')
tree = {}
for item in git('ls-tree', '-r', '-z', commit, '--', *paths).split(b'\0'):
    if not item:
        continue
    meta, name = item.split(b'\t', 1)
    mode, kind, pin = meta.decode('ascii').split()
    rel = name.decode('ascii')
    need(mode in ('100644', '100755') and kind == 'blob' and
         re.fullmatch(r'[0-9a-f]{40}', pin) and rel not in tree, 'regular tracked blob required')
    tree[rel] = pin
need(set(tree) == set(paths), 'exact blob inventory')
proc = subprocess.Popen(['git', '-C', str(src), 'cat-file', '--batch'],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
rows = []
try:
    for rel in paths:
        pin = tree[rel]
        proc.stdin.write((pin+'\n').encode('ascii'))
        proc.stdin.flush()
        hdr = proc.stdout.readline(256).decode('ascii').split()
        need(len(hdr) == 3 and hdr[:2] == [pin, 'blob'], 'blob header')
        length = int(hdr[2])
        need(0 < length <= 524288, 'bounded blob')
        raw = proc.stdout.read(length)
        need(len(raw) == length and proc.stdout.read(1) == b'\n', 'blob size')
        need(hashlib.sha1(('blob %d' % length).encode()+b'\0'+raw).hexdigest() == pin, 'git blob digest')
        out = target / rel
        need(not any(p.is_symlink() or getattr(p, 'is_junction', lambda: False)()
                     for p in (out, *out.parents)) and out.is_file(), 'unsafe stage path')
        if out.read_bytes() != raw:
            temp = out.with_name(out.name + '.canonical.tmp')
            with temp.open('xb') as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, out)
        rows.append({'relative_path':rel,'sha256':hashlib.sha256(raw).hexdigest()})
    proc.stdin.close()
    need(proc.wait(timeout=30) == 0, 'git batch read')
finally:
    if proc.poll() is None:
        proc.kill()
        proc.wait()
print(json.dumps(rows, separators=(',', ':')))
'@
 $wire=@($code | & ([string]$python.Source) -I -B - $source $target $ExpectedSourceSha @selected)
 Need ($LASTEXITCODE -eq 0 -and $wire.Count -eq 1) 'canonical tracked blob staging failed'
 $canonical=@(($wire[0] | ConvertFrom-Json))
 Need ($canonical.Count -eq $selected.Count) 'canonical stage inventory incomplete'
 $report.source_manifest=$canonical
 foreach($row in $canonical){
  Need ((Fingerprint (Join-Path $target $row.relative_path)) -ceq [string]$row.sha256) 'canonical staged bytes differ'
 }
 $stagedClosure=@(& ([string]$python.Source) -B (Join-Path $target 'tools/v3_experimental_paper_technical_gate.py') --source-closure-readonly --source-root $target)
 Need ($LASTEXITCODE -eq 0 -and $stagedClosure) 'canonical source closure failed'
 $c=($stagedClosure -join [Environment]::NewLine)|ConvertFrom-Json
 Need ($c.static_local_import_closure_complete -eq $true -and $c.paper_release_authorized -eq $false -and
       [string]$c.candidate_transitive_source_sha256 -cmatch '^[a-f0-9]{64}$' -and
       [int]$c.candidate_transitive_file_count -eq $closureFiles.Count) 'canonical closure incomplete'
 $pins=@{};foreach($row in $canonical){$pins[[string]$row.relative_path]=[string]$row.sha256}
 $actualClosure=@(foreach($row in $c.candidate_transitive_files){
  Need ($pins.ContainsKey([string]$row[0]) -and $pins[[string]$row[0]] -ceq [string]$row[1]) 'canonical closure byte drift'
  [string]$row[0]
 })
 Need ((@($actualClosure|Sort-Object)-join '|') -ceq (@($closureFiles|Sort-Object)-join '|')) 'canonical dependency set drift'
 $report.static_transitive_closure_sha256=[string]$c.candidate_transitive_source_sha256
}
$report.status='STAGED_INACTIVE_CODE_ONLY_NOT_INSTALLED'
[IO.File]::WriteAllText(
  (Join-Path $target 'v3-paper-inactive-source-manifest.json'),
  (($report | ConvertTo-Json -Depth 7)+[Environment]::NewLine),
  [Text.UTF8Encoding]::new($false)
)
if($RoutineSeriesId){
 $native=Join-Path $trading 'Runtime\kraken-eur-scanner-venv\Scripts\python.exe'
 Need ((Fingerprint $native) -ceq '72b29481593c5da37c99248c82777fbfb56217ea7809b771bc760d0a9ecb179b') 'original runtime interpreter identity'
 $clock=[Diagnostics.Stopwatch]::StartNew()
 $identityProgram=@'
import sys,runpy
root=sys.argv[1]
sys.path.insert(0,root)
sys.argv=["v3_paper_minipc_native_launcher_v1"]+sys.argv[2:]
runpy.run_module("paper_evaluator.v3_paper_minipc_native_launcher_v1",run_name="__main__")
'@
 $identity=@($identityProgram | & $native -I -B - $target --runtime-identity-readonly --expected-source-sha $ExpectedSourceSha --proposed-v3-series $RoutineSeriesId)
 Need ($LASTEXITCODE -eq 0 -and $identity.Count -eq 1) 'native readonly identity failed'
 $id=$identity[0]|ConvertFrom-Json
 $pin=Fingerprint (Join-Path $target 'v3-paper-inactive-source-manifest.json')
 Need ($id.repo_sha -ceq $ExpectedSourceSha -and $id.successor_series_id -ceq $RoutineSeriesId -and
       $id.code_identity.source_manifest_sha256 -ceq $pin -and
       $id.paper_release_authorized -eq $false -and $id.cloud_cas_performed -eq $false) 'readonly runtime identity mismatch'
 $evidence=Join-Path $stageParent ('V3R7-NACHWEISE-'+$ExpectedSourceSha.Substring(0,12))
 if(-not (Test-Path -LiteralPath $evidence)){[void](New-Item -ItemType Directory -Path $evidence -ErrorAction Stop)}
 $item=Get-Item -LiteralPath $evidence -Force -ErrorAction Stop
 Need ($item.PSIsContainer -and -not [bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'unsafe evidence root'
 $identityFile=Join-Path $evidence 'runtime-identity.json'
 $identityBytes=[Text.UTF8Encoding]::new($false,$true).GetBytes([string]$identity[0])
 $stream=[IO.File]::Open($identityFile,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
 try{$stream.Write($identityBytes,0,$identityBytes.Length);$stream.Flush($true)}finally{$stream.Dispose()}
 $report['runtime_identity_path']=$identityFile
 $report['manifest_sha256']=$pin
 $report['runtime_identity']=$id
 $report['identity_measurement_seconds']=[math]::Round($clock.Elapsed.TotalSeconds,1)
 # The existing proof adapter requires the actual output of targeted
 # regression on the exact current source. No full test suite is repeated.
 $research=Join-Path $evidence 'research'
 [void](New-Item -ItemType Directory -Path $research -Force -ErrorAction Stop)
 Need (-not [bool]((Get-Item -LiteralPath $research -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) 'unsafe regression evidence directory'
 $logPath=Join-Path $research 'routine-current-regression.txt'
 $metaPath=Join-Path $research 'routine-current-regression-source.json'
 if((Test-Path -LiteralPath $logPath) -or (Test-Path -LiteralPath $metaPath)){
  $meta=Get-Content -LiteralPath $metaPath -Raw -ErrorAction Stop|ConvertFrom-Json
  Need ($meta.source_commit -ceq $ExpectedSourceSha -and $meta.manifest_sha256 -ceq $pin -and
        (Fingerprint $logPath) -ceq $meta.output_sha256) 'existing regression evidence differs'
 }else{
  $program=@'
import sys,types,unittest,io,json,os,subprocess
from pathlib import Path
root=sys.argv[1]
sys.path.insert(0,root)
tests=types.ModuleType("tests")
tests.__path__=[root+"/tests"]
sys.modules["tests"]=tests
names=[
 "tests.test_v3_paper_native_owner_launcher_v1.R7AftercareRestartRecoveryTests.test_strict_marker_only_and_bounded_attempts",
 "tests.test_v3_experimental_paper_technical_gate.R7RoutinePreparationTests",
 "tests.test_v3_owner_read_resilience_v1.R7ScannerNoEntryContinuity",
 "tests.test_v3_paper_native_owner_launcher_v1.PaperRoutineStopRequestTests",
 "tests.test_v3_owner_read_resilience_v1.WriterControlFlow.test_outage_then_recovery_then_controlled_stop_after_ack",
]
# Run only established offline fixtures; the complete protected CI is not repeated.
# The same actual test IDs and result log are available to the independent review.
class R7EconomicEvidenceTests(unittest.TestCase):
    def offline(self,name):
        env={k:v for k,v in os.environ.items()
             if not any(x in k.upper() for x in ("SECRET","TOKEN","PASSWORD","API_KEY","PRIVATE_KEY"))
             and not k.upper().startswith("PG")}
        path=Path(root)/"tools"/"r7_strategy"/name
        p=subprocess.run([sys.executable,"-I","-B",str(path),root],cwd=root,
                         env=env,capture_output=True,timeout=120)
        self.assertEqual(p.returncode,0,name+" offline regression failed")
        self.assertTrue(p.stdout.strip(),name+" produced no result")
    def test_observation_failure_isolation_and_stop(self):
        self.offline("R7-Fehlerisolierung-Test.py")
    def test_native_sweep_observation_aftercare_report(self):
        self.offline("R7-Paper-Nachbetrachtung-Test.py")
class R7OperationEvidenceTests(unittest.TestCase):
    def offline_powershell(self, name, *args):
        import shutil
        shell=shutil.which("pwsh") or shutil.which("powershell")
        self.assertIsNotNone(shell,"PowerShell is required for offline operation evidence")
        env={k:v for k,v in os.environ.items()
             if not any(x in k.upper() for x in ("SECRET","TOKEN","PASSWORD","API_KEY","PRIVATE_KEY"))
             and not k.upper().startswith("PG")}
        path=Path(root)/"tests"/name
        p=subprocess.run([shell,"-NoProfile","-NonInteractive","-File",str(path),*args],
                         cwd=root,env=env,capture_output=True,timeout=120)
        self.assertEqual(p.returncode,0,name+" offline regression failed")
        return p.stdout
    def test_supervisor_respects_controlled_stop(self):
        self.assertTrue(self.offline_powershell("test_v3_one_time_paper_release.ps1"))
    def test_resume_selection_no_replay(self):
        output=self.offline_powershell("test_v3_paper_inactive_stage.ps1","-ResumeSelectionOnly")
        self.assertIn(b"V3_ENTRY_RESUME_SELECTION_OFFLINE_PASS",output)
suite=unittest.defaultTestLoader.loadTestsFromNames(names)
suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(R7EconomicEvidenceTests))
suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(R7OperationEvidenceTests))
expected=suite.countTestCases()
if not 3 <= expected <= 256:
    raise RuntimeError("bounded targeted evidence count required")
buf=io.StringIO()
result=unittest.TextTestRunner(stream=buf,verbosity=2).run(suite)
print(json.dumps(dict(log=buf.getvalue(),tests_run=result.testsRun,expected=expected,
                      failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped))))
sys.exit(0 if result.wasSuccessful() and result.testsRun==expected and not result.skipped else 1)
'@
  $out=@($program | & $native -I -B - $source)
  if($LASTEXITCODE -ne 0 -or $out.Count -ne 1){throw ('V3_ROUTINE_TARGETED_REGRESSION_HOLD: '+($out -join [Environment]::NewLine))}
  $reg=$out[0]|ConvertFrom-Json -ErrorAction Stop
  Need ($reg.tests_run -eq $reg.expected -and $reg.tests_run -ge 3 -and $reg.tests_run -le 256 -and $reg.failures -eq 0 -and $reg.errors -eq 0 -and $reg.skipped -eq 0) 'targeted regression failed'
  Need (([string](& git -C $source rev-parse HEAD)).Trim() -ceq $ExpectedSourceSha -and $LASTEXITCODE -eq 0) 'regression source drift'
  $dirty=@(& git -C $source status --porcelain --untracked-files=normal)
  Need ($LASTEXITCODE -eq 0 -and -not $dirty.Count) 'regression source modified'
  $raw=[Text.UTF8Encoding]::new($false,$true).GetBytes([string]$reg.log)
  Need ($raw.Length -gt 0 -and $raw.Length -le 262144) 'bounded regression output'
  $stream=[IO.File]::Open($logPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
  try{$stream.Write($raw,0,$raw.Length);$stream.Flush($true)}finally{$stream.Dispose()}
  $meta=[ordered]@{source_commit=$ExpectedSourceSha;manifest_sha256=$pin;output_sha256=(Fingerprint $logPath);tests_run=[int]$reg.tests_run;production_mutated=$false;real_money_actions=$false}
  $raw=[Text.UTF8Encoding]::new($false,$true).GetBytes(($meta|ConvertTo-Json -Compress))
  $stream=[IO.File]::Open($metaPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
  try{$stream.Write($raw,0,$raw.Length);$stream.Flush($true)}finally{$stream.Dispose()}
 }
 $report['targeted_regression_output_sha256']=Fingerprint $logPath
}
$report | ConvertTo-Json -Depth 30
