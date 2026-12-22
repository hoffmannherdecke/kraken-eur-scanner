# Offline operator fault injection; never contacts a host, Cloud or task.
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
# Bounded diagnostic for the existing offline CI check. No full job log
# or runtime data is required to identify an unhandled fixture failure.
trap {
 if($env:GITHUB_ACTIONS -eq 'true'){
  $line=[Math]::Max(1,[int]$_.InvocationInfo.ScriptLineNumber)
  $message=([string]$_.Exception.Message) -replace '[\r\n]',' '
  if($message.Length -gt 500){$message=$message.Substring(0,500)}
  $message=$message.Replace('%','%25')
  Write-Host ('::error file=tests/test_v3_one_time_paper_release.ps1,line='+$line+'::'+$message)
 }
 break
}
$root=Split-Path $PSScriptRoot -Parent
if ($PSVersionTable.PSEdition -eq 'Desktop') {
 $probe = {
  $ErrorActionPreference = 'Stop'
  $tools = Join-Path (Get-Location).Path 'tools'
  $authorization = Join-Path $tools 'v3-one-time-release-authorization.psm1'
  $originalhost = Join-Path $tools 'v3-one-time-originalhost-release.psm1'
  Import-Module $authorization -ErrorAction Stop
  & {
   . (Join-Path $tools 'v3-one-time-paper-release.ps1')
   . (Join-Path $tools 'v3-one-time-paper-same-series.ps1')
   Import-Module $originalhost -Scope Local -ErrorAction Stop
   foreach ($name in @('Read-V3ReleaseLocalBytes','Read-V3ReleaseJson','Get-V3ReleaseSha256',
    'Assert-V3OriginalInteractiveOwner','Assert-V3ReleaseCms','Invoke-V3ReleasePg','Confirm-V3PaperOperationCode')) {
    if ((Get-Command $name -CommandType Function -ErrorAction Stop).Module.Path -cne $authorization) {
     throw "Wrong authorization module for $name"
    }
   }
   if ((Get-Command Invoke-V3OneTimeOriginalhostRelease -CommandType Function).Module.Path -cne $originalhost) {
    throw 'Wrong originalhost module'
   }
   foreach ($name in @('Invoke-V3OneTimePaperRelease','Invoke-V3SameSeriesPrecommitRestore',
    'Get-V3RoutinePostcommit','Invoke-V3PaperSameSeriesPrepareStart','Publish-V3RoutineOperationObservation')) {
    $command = Get-Command $name -CommandType Function -ErrorAction Stop
    if ((Split-Path -Parent $command.ScriptBlock.File) -cne $tools) {
     throw "Wrong native implementation for $name"
    }
   }
   $sql = Join-Path (Get-Location).Path 'supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql'
   if ((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $sql 1048576)) -ne (Get-FileHash $sql).Hash) {
    throw 'Packaged SQL byte reader hash mismatch'
   }
  }
  $null = Get-Command Read-V3ReleaseLocalBytes -CommandType Function -ErrorAction Stop
 }
 Push-Location -LiteralPath $root
 try {
  $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($probe.ToString()))
  & (Join-Path $PSHOME 'powershell.exe') -NoLogo -NoProfile -NonInteractive -EncodedCommand $encoded
  if ($LASTEXITCODE -ne 0) { throw 'V3_RELEASE_PACKAGED_MODULE_SCOPE_HOLD' }
 } finally { Pop-Location }
}
Import-Module (Join-Path $root 'tools/v3-one-time-release-authorization.psm1') -Force
. (Join-Path $root 'tools/v3-one-time-paper-release.ps1')
function Need($x,$why){if(-not $x){throw $why}}
function Reject([scriptblock]$f,[string]$message){
 try{& $f;throw 'EXPECTED_REJECTION_MISSING'}catch{
  if($_.Exception.Message -notlike ('*'+$message+'*')){throw}
 }
}
function RejectExistingAttempt([scriptblock]$Action){
 try { & $Action }
 catch {
  $io=$_.Exception.GetBaseException()
  if($io -isnot [IO.IOException] -or ($io.HResult -band 65535) -cnotin @(17,80,183)){throw}
  return
 }
 throw 'ATTEMPT_REPLAY_NOT_BLOCKED'
}
foreach($file in @('tools/v3-one-time-paper-release.ps1','tools/v3-one-time-release.ps1','tools/v3-one-time-paper-same-series.ps1','tools/v3-paper-operation.ps1')){
 $t=$null;$e=$null
 $null=[Management.Automation.Language.Parser]::ParseFile((Join-Path $root $file),[ref]$t,[ref]$e)
 Need ($e.Count -eq 0) 'PAPER_PARSE_FAILURE'
}
# Archived special-case permissions cannot authorize a new operation.
& {
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 foreach($kind in @('V3_CLOUD_RELEASE_CLOCK_FAILED_PREDECESSOR_V1','V3_SCANNER_EXPIRY_FAILED_PREDECESSOR_V1','V3_AFTERCARE_READY_FAILED_PREDECESSOR_V1')){
  $plan=[pscustomobject]@{previous_failed_writer=[pscustomobject]@{
   kind=$kind;heartbeat_sha256=('a'*64);readback_error_sha256=('b'*64);
   last_run_utc='2026-12-02T09:00:00Z';last_task_result=1}}
  Reject {Get-V3RoutinePredecessorTaskState $plan} 'V3_ROUTINE_UNSUPPORTED_FAILED_PREDECESSOR_HOLD'
  Reject {Assert-V3SameSeriesFailedPredecessor $plan $null $null ([byte[]]@())} 'V3_ORIGINAL_BOUND_FAILED_PLAN_HOLD'
  Reject {Invoke-V3SameSeriesPrecommitRestore $null $plan $null $null '' '' ''} 'V3_REBIND_FAILED_ACTIVATION_FORWARD_ONLY_HOLD'
 }
 Write-Output 'V3_ARCHIVED_FAILED_PREDECESSOR_CONTRACTS_CANNOT_AUTHORIZE_PASS'
}
# Exercise common live identity separately from functional health. All
# task/CIM/receipt IO is disposable; no activation or recovery authority.
& {
 $dir=Join-Path ([IO.Path]::GetTempPath()) ('r7-deferred-'+[guid]::NewGuid().ToString('N'))
 [void][IO.Directory]::CreateDirectory($dir)
 try{
  $now=[datetimeoffset]::UtcNow
  $started=$now.AddSeconds(-120)
  $plan=[pscustomobject]@{series_id='PAPER-V3-20261124T140152Z';bundle_sha256=('b'*64);strategy_sha256=('c'*64)}
  $ctx=[pscustomobject]@{plan=$plan;commit=('a'*40);authorization=[pscustomobject]@{expires_at=$null}}
  $runtime=[pscustomobject]@{approval_sha256=('d'*64);expires_at=$null}
  $action=[pscustomobject]@{Execute='fixture-python';Arguments='fixture arguments';WorkingDirectory=$dir}
  $fixture=@{identity=$true;state='Running';competing=$false}
  function Assert-V3PaperNoCompetingTasks {if($fixture.competing){throw 'COMPETING_TASK_HOLD'}}
  function Assert-V3PaperProcesses {}
  function Assert-V3PaperFence {}
  function Get-V3PaperFencePath {Join-Path $dir 'fence.json'}
  function Get-ScheduledTask {param($TaskName,$TaskPath,$ErrorAction)
   return [pscustomobject]@{TaskName=$TaskName;State=$fixture.state;Actions=@($action)}
  }
  function Get-V3PaperNativeWriterIdentity {if($fixture.identity){return @{worker_pid=8524;launcher_pid=8523}}}
  function Read-V3ReleaseLocalBytes {param($Path,$MaxBytes);return ,([IO.File]::ReadAllBytes($Path))}
  $hb=[pscustomobject]@{kind='V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1';status='DEGRADED_SCANNER_INPUT';
   cycle_status='FOLLOWUP_DEFERRED_MODEL_NOT_FINAL';operating_level=3;checked_at_utc=$now.AddSeconds(-1).ToString('o');
   series_id=$plan.series_id;release_repo_sha=$ctx.commit;runtime_bundle_sha256=$plan.bundle_sha256;
   strategy_sha256=$plan.strategy_sha256;runtime_approval_sha256=$runtime.approval_sha256;pid=8524;
   runtime_scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';expires_at_utc=$null;paper_only=$true;orders=$false;real_money_actions=$false}
  $marker=[pscustomobject]@{proposed_successor_series_id=$plan.series_id;successor_task_name='CryptoMiniPC-V3PaperSingleWriter';
   proposed_v3_repo_sha=$ctx.commit;proposed_v3_bundle_sha256=$plan.bundle_sha256;proposed_v3_strategy_sha256=$plan.strategy_sha256;
   paper_only=$true;orders_enabled=$false;real_money_actions=$false}
  $t=$null;$e=$null
  $ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $root 'tools/minipc-runtime-supervisor.ps1'),[ref]$t,[ref]$e)
  Need ($e.Count -eq 0) 'R7_SUPERVISOR_PARSE_HOLD'
  $fn=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and
   $n.Name -ceq 'Get-V3PaperSuccessorReadOnlyObservation'},$true)
  Need ($null -ne $fn) 'R7_SUPERVISOR_FUNCTION_MISSING'
  . ([scriptblock]::Create($fn.Extent.Text))
  $task=Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
  $observation=Get-V3PaperSuccessorReadOnlyObservation -FenceMode 'CLOUD_COMMITTED' -Marker $marker -NativeTask $task -Heartbeat $hb -ObservedUtc $now.UtcDateTime
  Need ($observation.status -ceq 'LOCAL_TASK_AND_DEGRADED_HEARTBEAT_MATCH_NOT_RELEASE_PROOF' -and
   $observation.v3_auto_restart_authorized -eq $false -and $observation.independent_cloud_or_host_proof_verified -eq $false) 'R7_RESTRICTED_SUPERVISOR_CLASSIFICATION_HOLD'
  $sup=[pscustomobject]@{kind='MINIPC_RUNTIME_SUPERVISOR_V1';status='WARNING';error=$null;
   checked_at_utc=$now.ToString('o');v3_paper_old_intake_fence=[pscustomobject]@{mode='CLOUD_COMMITTED';marker_present=$true};
   v3_paper_successor_readonly=$observation}
  function Publish-Fixture {
   [IO.File]::WriteAllText((Join-Path $dir 'v3-paper-single-writer-heartbeat.json'),($hb|ConvertTo-Json -Compress))
   [IO.File]::WriteAllText((Join-Path $dir 'minipc-runtime-supervisor.json'),($sup|ConvertTo-Json -Compress -Depth 6))
  }
  # No historical cycle or supervisor snapshot is required to identify the
  # exact live task; the readback never claims functional health.
  foreach($state in @('HEALTHY','DEGRADED_SCANNER_INPUT','DEGRADED_FOLLOWUP_SOURCE','DEGRADED_CLOUD_READ','DEGRADED_CLOUD_ACK','DEGRADED_AUTHORITY_READ')){
   $hb.status=$state;$hb.operating_level=if($state -ceq 'HEALTHY'){2}else{3}
   $hb.cycle_status='POSITION_PROTECTION_NOT_COMPLETE_INTAKE_HELD';Publish-Fixture
   $r=Get-V3PaperRepeatedHealth $ctx $runtime $action $started
   Need ($null -ne $r -and $r.writer_status -ceq $state -and $r.operating_level -eq $hb.operating_level -and -not $r.paper_operational_claimed) 'LIVE_STATE_IDENTITY_REJECTED'
  }
  $hb.status='HEALTHY';$hb.operating_level=1;Publish-Fixture
  Need ($null -ne (Get-V3PaperRepeatedHealth $ctx $runtime $action $started)) 'LEVEL1_REJECTED'
  Remove-Item -LiteralPath (Join-Path $dir 'minipc-runtime-supervisor.json')
  Need ($null -ne (Get-V3PaperRepeatedHealth $ctx $runtime $action $started)) 'PERIODIC_SUPERVISOR_DUPLICATE_GATE'
  $fixture.identity=$false
  Need ($null -eq (Get-V3PaperRepeatedHealth $ctx $runtime $action $started)) 'UNKNOWN_WRITER_ACCEPTED'
  $fixture.identity=$true;$fixture.competing=$true
  Reject {Get-V3PaperRepeatedHealth $ctx $runtime $action $started} 'COMPETING_TASK_HOLD'
  $fixture.competing=$false
  foreach($state in @('HOLD','EXPIRED','STOPPED_BY_OPERATOR','STARTING','UNKNOWN')){
   $hb.status=$state;$hb.operating_level=3;Publish-Fixture
   Need ($null -eq (Get-V3PaperRepeatedHealth $ctx $runtime $action $started)) 'TERMINAL_OR_UNKNOWN_HEARTBEAT_ADMITTED'
  }
  $hb.status='DEGRADED_SCANNER_INPUT';$hb.operating_level=2;Publish-Fixture
  Need ($null -eq (Get-V3PaperRepeatedHealth $ctx $runtime $action $started)) 'INCONSISTENT_LEVEL_ADMITTED'
  $hb.operating_level=3
  foreach($field in @('series_id','release_repo_sha','runtime_bundle_sha256','strategy_sha256','runtime_approval_sha256','runtime_scope','paper_only','orders','real_money_actions','pid','expires_at_utc')){
   $saved=$hb.$field;$hb.$field='foreign';Publish-Fixture
   Need ($null -eq (Get-V3PaperRepeatedHealth $ctx $runtime $action $started)) 'FOREIGN_OR_MALFORMED_HEARTBEAT_ADMITTED'
   $hb.$field=$saved
  }
  foreach($stamp in @($now.AddSeconds(-200),$now.AddSeconds(30))){
   $hb.checked_at_utc=$stamp.ToString('o');Publish-Fixture
   Need ($null -eq (Get-V3PaperRepeatedHealth $ctx $runtime $action $started)) 'STALE_OR_FUTURE_HEARTBEAT_ADMITTED'
  }
  $hb.checked_at_utc=$now.ToString('o');$fixture.state='Ready';Publish-Fixture
  Need ($null -eq (Get-V3PaperRepeatedHealth $ctx $runtime $action $started)) 'IDLE_TASK_FALSE_LIVE_OBSERVATION'
  Write-Output 'V3_SHARED_ACTIVE_WRITER_IDENTITY_AND_RESTRICTED_STATE_PASS'
 }finally{Remove-Item -LiteralPath $dir -Recurse -Force}
}
# Windows venv topology: one proxy and its exact heartbeat worker, not two
# independent native Writers. Exercise actual shared identity function and
# same-series STOP admission with disposable in-memory inputs only.
& {
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $venv='C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe'
 $base='C:\Users\ADMIN\AppData\Local\Programs\Python\Python313\python.exe'
 $argsText='-I -B v3_paper_minipc_native_launcher_v1.py --paper'
 $action=[pscustomobject]@{Execute=$venv;Arguments=$argsText;WorkingDirectory='fixture'}
 $now=[datetimeoffset]::UtcNow.AddSeconds(-1)
 $parent=[pscustomobject]@{Name='python.exe';ProcessId=8008;ParentProcessId=1828;
  ExecutablePath=$venv;CreationDate=$now.AddSeconds(-60).UtcDateTime;
  CommandLine=('"'+$venv+'" '+$argsText)}
 $child=[pscustomobject]@{Name='python.exe';ProcessId=16204;ParentProcessId=8008;
  ExecutablePath=$base;CreationDate=$now.AddSeconds(-59).UtcDateTime;
  CommandLine=('"'+$base+'" '+$argsText)}
 $fixture=@{rows=@($parent,$child);second=$null;reads=0;badHash=$false;state='Running';enabled=$true}
 function Get-CimInstance {
  param($ClassName,$Filter,$ErrorAction)
  Need ($ClassName -ceq 'Win32_Process') 'UNEXPECTED_CIM_CLASS'
  if($Filter -like 'ProcessId=*'){
   return @($fixture.rows|Where-Object {$_.ProcessId -eq [int]($Filter.Split('=')[1])})
  }
  Need ($Filter -ceq "Name='python.exe' OR Name='pythonw.exe'") 'UNEXPECTED_CIM_QUERY'
  $fixture.reads++
  if($fixture.reads -eq 2 -and $null -ne $fixture.second){return $fixture.second}
  return $fixture.rows
 }
 function Get-FileHash {
  param($LiteralPath,$Algorithm,$ErrorAction)
  Need ($Algorithm -ceq 'SHA256') 'UNEXPECTED_EXECUTABLE_HASH_ALGORITHM'
  if($fixture.badHash){return @{Hash=('0'*64)}}
  if($LiteralPath -ceq $venv){return @{Hash='72b29481593c5da37c99248c82777fbfb56217ea7809b771bc760d0a9ecb179b'}}
  Need ($LiteralPath -ceq $base) 'UNEXPECTED_EXECUTABLE_PATH'
  return @{Hash='85b71d8c6ec1905935f74be0c9869aae198d00e98f39df699ec66f9c5a84cecd'}
 }
 $id=Get-V3PaperNativeWriterIdentity $action 16204 $now ($now.AddSeconds(-61))
 Need ($null -ne $id -and $id.launcher_pid -eq 8008 -and $id.worker_pid -eq 16204 -and
  [datetimeoffset]$id.worker_started_at_utc -eq [datetimeoffset]$child.CreationDate) 'PINNED_VENV_WRITER_PAIR_NOT_ACCEPTED'
 Need ($null -eq (Get-V3PaperNativeWriterIdentity $action 8008 $now)) 'PROXY_AS_HEARTBEAT_ACCEPTED'
 Need ($null -eq (Get-V3PaperNativeWriterIdentity $action 16204 $now ($now.AddSeconds(-30)))) 'OLD_PAIR_AS_NEW_START_ACCEPTED'
 $child.ParentProcessId=9999
 Need ($null -eq (Get-V3PaperNativeWriterIdentity $action 16204 $now)) 'INDEPENDENT_WRITER_ACCEPTED'
 $child.ParentProcessId=8008
 $child.CommandLine+=' --drift'
 Need ($null -eq (Get-V3PaperNativeWriterIdentity $action 16204 $now)) 'WRITER_ARGUMENT_DRIFT_ACCEPTED'
 $child.CommandLine=('"'+$base+'" '+$argsText)
 $fixture.badHash=$true
 Need ($null -eq (Get-V3PaperNativeWriterIdentity $action 16204 $now)) 'WRONG_INTERPRETER_HASH_ACCEPTED'
 $fixture.badHash=$false
 $fixture.rows=@($parent)
 Need ($null -eq (Get-V3PaperNativeWriterIdentity $action 16204 $now)) 'ORPHAN_PROXY_ACCEPTED'
 $fixture.rows=@($child)
 Need ($null -eq (Get-V3PaperNativeWriterIdentity $action 16204 $now)) 'ORPHAN_WORKER_ACCEPTED'
 $extra=$child.PSObject.Copy();$extra.ProcessId=333
 $fixture.rows=@($parent,$child,$extra)
 Need ($null -eq (Get-V3PaperNativeWriterIdentity $action 16204 $now)) 'THIRD_WRITER_ACCEPTED'
 $fixture.rows=@($parent,$child)
 $drift=$child.PSObject.Copy();$drift.CreationDate=$child.CreationDate.AddSeconds(1)
 $fixture.reads=0;$fixture.second=@($parent,$drift)
 Need ($null -eq (Get-V3PaperNativeWriterIdentity $action 16204 $now)) 'REPLACED_PID_ACCEPTED'
 $fixture.second=$null
 # Use the actual STOP precondition function; only host IO boundaries mocked.
 function Assert-V3PaperTaskPins {}
 function Assert-V3PaperProcesses {}
 function Assert-V3PaperNoCompetingTasks {}
 function Assert-V3PaperFence {}
 $fenceBytes=[Text.Encoding]::UTF8.GetBytes('fixture fence')
 $heartbeatBytes=[Text.Encoding]::UTF8.GetBytes((@{kind='V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1';status='DEGRADED_SCANNER_INPUT';operating_level=3;
  pid=16204;checked_at_utc=$now.ToString('o');series_id='PAPER-V3-20261124T140152Z';release_repo_sha=('a'*40);
  runtime_bundle_sha256=('b'*64);strategy_sha256=('c'*64);runtime_approval_sha256=('d'*64);
  runtime_scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';expires_at_utc=$null;paper_only=$true;orders=$false;real_money_actions=$false}|ConvertTo-Json -Compress))
 $readbackBytes=$null
 function Read-V3ReleaseLocalBytes {
  param($Path,$MaxBytes)
  if($Path -ceq 'fixture-fence'){return ,$fenceBytes}
  if($Path -like '*v3-paper-originalhost-readback-error.json'){
   Need ($null -ne $readbackBytes) 'UNEXPECTED_READBACK_ERROR_READ'
   return ,$readbackBytes
  }
  Need ($Path -like '*v3-paper-single-writer-heartbeat.json') 'UNEXPECTED_HOST_READ'
  return ,$heartbeatBytes
 }
 function Get-ScheduledTask {
  param($TaskName,$TaskPath)
  if($TaskName -cne 'CryptoMiniPC-V3PaperSingleWriter'){
   return @{State='Disabled';Settings=@{Enabled=$false}}
  }
  return @{State=$fixture.state;Actions=@($action);Settings=@{
   Enabled=$fixture.enabled;RestartCount=0;MultipleInstances='IgnoreNew';ExecutionTimeLimit='PT0S'}}
 }
 $ctx=[pscustomobject]@{plan=@{series_id='PAPER-V3-20261124T140152Z';bundle_sha256=('b'*64);strategy_sha256=('c'*64)};commit=('a'*40);fence='fixture-fence'}
 $plan=[pscustomobject]@{previous_fence_sha256=(Get-V3ReleaseSha256 $fenceBytes);
  previous_writer_action_sha256=(Get-V3PaperTaskActionSha256 $action);previous_runtime_approval_sha256=('d'*64)}
 $null=Assert-V3SameSeriesHost $ctx $plan
 $fixture.rows=@($parent,$child,$extra)
 Reject {Assert-V3SameSeriesHost $ctx $plan} 'V3_REBIND_RUNNING_WRITER_IDENTITY_HOLD'
 $fixture.state='Disabled';$fixture.enabled=$false
 $fixture.rows=@($parent,$child)
 Reject {Assert-V3SameSeriesHost $ctx $plan -Stopped} 'V3_REBIND_STOP_NOT_CONFIRMED_HOLD'
 $fixture.rows=@($child)
 Reject {Assert-V3SameSeriesHost $ctx $plan -Stopped} 'V3_REBIND_STOP_NOT_CONFIRMED_HOLD'
 $fixture.rows=@()
 $null=Assert-V3SameSeriesHost $ctx $plan -Stopped
 Write-Output 'V3_PINNED_VENV_WRITER_CHAIN_AND_ZERO_PROCESS_STOP_PASS'

 # Exact failed predecessor is admitted only by the explicit signed plan
 # branch, with a matching persisted failure and no live writer process.
 $fixture.state='Ready';$fixture.enabled=$true;$fixture.rows=@()
 $fixture.lastRun=[datetime]::UtcNow.AddHours(-2)
 $fixture.lastResult=1
 function Get-ScheduledTaskInfo {
  param($TaskPath,$TaskName,$ErrorAction)
  Need ($TaskPath -ceq '\' -and $TaskName -ceq 'CryptoMiniPC-V3PaperSingleWriter') 'UNEXPECTED_TASK_INFO'
  return @{LastRunTime=$fixture.lastRun;LastTaskResult=$fixture.lastResult}
 }
 Reject {Assert-V3SameSeriesHost $ctx $plan} 'V3_REBIND_RUNNING_WRITER_IDENTITY_HOLD'
 Reject {Assert-V3SameSeriesHost $ctx $plan -Stopped -AlreadyFailed} 'V3_REBIND_STOP_MODE_HOLD'
 $writer=Assert-V3SameSeriesHost $ctx $plan -AlreadyFailed
 $fixture.rows=@($parent)
 Reject {Assert-V3SameSeriesHost $ctx $plan -AlreadyFailed} 'V3_REBIND_FAILED_PREDECESSOR_NOT_ABSENT_HOLD'
 $fixture.rows=@()
 $series='PAPER-V3-20261124T140152Z'
 $t=[pscustomobject]@{series_id=$series;previous=[pscustomobject]@{repo_sha=('a'*40);bundle_sha256=('b'*64);strategy_sha256=('c'*64)}}
 $heartbeat=[pscustomobject]@{kind='V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1';status='HOLD';cycle_status='HOLD_FOLLOWUP_6H24H72H_VALUEERROR';operating_level=4;
  pid=16204;series_id=$series;release_repo_sha=$t.previous.repo_sha;runtime_bundle_sha256=$t.previous.bundle_sha256;
  strategy_sha256=$t.previous.strategy_sha256;runtime_approval_sha256=$plan.previous_runtime_approval_sha256;
  runtime_scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';expires_at_utc=$null;paper_only=$true;orders=$false;real_money_actions=$false;
  checked_at_utc=[datetimeoffset]::UtcNow.AddHours(-1).ToString('o')}
 $heartbeatBytes=[Text.Encoding]::UTF8.GetBytes(($heartbeat|ConvertTo-Json -Depth 10 -Compress))
 $readbackBytes=[Text.Encoding]::UTF8.GetBytes('synthetic original failure bytes')
 $signedFailure=[pscustomobject]@{kind='V3_ORIGINAL_BOUND_FAILED_PREDECESSOR_V1';heartbeat_sha256=(Get-V3ReleaseSha256 $heartbeatBytes);
  readback_error_sha256=(Get-V3ReleaseSha256 $readbackBytes);observation_sha256=$null;last_task_result=1;last_run_utc=$fixture.lastRun.ToUniversalTime().ToString('o')}
 $plan|Add-Member -NotePropertyName previous_failed_writer -NotePropertyValue $signedFailure
 $plan|Add-Member NoteProperty release_packet_path (Join-Path ([IO.Path]::GetTempPath()) 'release-packet.json')
 $plan|Add-Member NoteProperty repo_sha ('e'*40)
 $plan|Add-Member NoteProperty series_id $series
 $t|Add-Member NoteProperty previous_release_packet_sha256 ('f'*64)
 foreach($key in @('previous_plan_sha256','previous_runtime_spec_sha256','previous_admission_sha256')){
  $plan|Add-Member NoteProperty $key ('a'*64)
 }
 $observation=[ordered]@{kind='V3_ROUTINE_FAILED_PREDECESSOR_ORIGINAL_OBSERVATION_V1';status='FAILED_PREDECESSOR_ORIGINALS_READY_NOT_AUTHORIZED';
  last_heartbeat_status='HOLD';proposed_release_commit=$plan.repo_sha;series_id=$series;
  previous_release_packet_sha256=$t.previous_release_packet_sha256;heartbeat_sha256=$signedFailure.heartbeat_sha256;
  error_sha256=$signedFailure.readback_error_sha256;last_run_utc=$signedFailure.last_run_utc;last_task_result=1;
  native_writer_absent=$true;recovery_authorized=$false}
 foreach($key in @('previous_plan_sha256','previous_runtime_spec_sha256','previous_runtime_approval_sha256',
  'previous_admission_sha256','previous_fence_sha256','previous_writer_action_sha256')){$observation[$key]=$plan.$key}
 $observationBytes=[Text.Encoding]::UTF8.GetBytes(($observation|ConvertTo-Json -Compress))
 $signedFailure.observation_sha256=Get-V3ReleaseSha256 $observationBytes
 function Read-V3SameSeriesTradingBytes {param($Path,$MaxBytes) return ,$observationBytes}
 Assert-V3SameSeriesFailedPredecessor $plan $t $writer $heartbeatBytes
 $fixture.lastResult=0
 Reject {Assert-V3SameSeriesFailedPredecessor $plan $t $writer $heartbeatBytes} 'V3_ORIGINAL_BOUND_FAILED_TASK_DRIFT_HOLD'
 $fixture.lastResult=1;$fixture.rows=@($child)
 Reject {Assert-V3SameSeriesFailedPredecessor $plan $t $writer $heartbeatBytes} 'V3_ORIGINAL_BOUND_FAILED_TASK_DRIFT_HOLD'
 $fixture.rows=@();$signedFailure.heartbeat_sha256=('0'*64)
 Reject {Assert-V3SameSeriesFailedPredecessor $plan $t $writer $heartbeatBytes} 'V3_ORIGINAL_BOUND_FAILED_HEARTBEAT_DRIFT_HOLD'
 Write-Output 'V3_SIGNED_ALREADY_FAILED_PREDECESSOR_GUARDS_PASS'
}

# Exact already-disabled failed activation: exercise the real new guard
# with local in-memory receipts and explicitly mocked external boundaries.
# No production task, HTTP, credentials, or Cloud mutation is involved.
& {
 trap {
  # Only synthetic CI fixtures. Emit a bounded actionable annotation.
  $message=($_.Exception.Message -replace '[\r\n]',' ')
  if($message.Length -gt 300){$message=$message.Substring(0,300)}
  Write-Output ('::error title=R7 forward-only fixture::'+$message)
  throw
 }
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 function Bytes($v){return ,([Text.Encoding]::UTF8.GetBytes(($v|ConvertTo-Json -Depth 20 -Compress)))}
 $now=[datetimeoffset]::UtcNow
 $lastRun=$now.AddMinutes(-5)
 $priorId='V3-ONETIME-'+('a'*32)
 $nextId='V3-ONETIME-'+('b'*32)
 $series='PAPER-V3-20261124T140152Z'
 $anchorIdentity=[pscustomobject]@{repo_sha=('1'*40);bundle_sha256=('2'*64);strategy_sha256=('3'*64);manifest_sha256=('4'*64)}
 $priorIdentity=[pscustomobject]@{repo_sha=('5'*40);bundle_sha256=('6'*64);strategy_sha256=('7'*64);manifest_sha256=('8'*64)}
 $rb=[pscustomobject]@{historical_cas_commit=('1'*40);transition_sha256=('9'*64);approval_sha256=('a'*64);stop_receipt_sha256=('b'*64);release_packet_sha256=('c'*64)}
 $old=[pscustomobject]@{repo_sha=$priorIdentity.repo_sha;runtime_bootstrap=[pscustomobject]@{admission_json='/fixture/admission';approval_json='/fixture/approval';approval_cms='/fixture/approval.cms';host_receipt='/fixture/reader';host_cms='/fixture/reader.cms'};same_series_runtime_transition_binding=$rb}
 $reader=[pscustomobject]@{runtime_transition_sha256=$rb.transition_sha256;runtime_transition_approval_sha256=$rb.approval_sha256;runtime_transition_stop_receipt_sha256=$rb.stop_receipt_sha256;runtime_transition_release_packet_sha256=$rb.release_packet_sha256;same_series_runtime_transition=[pscustomobject]@{previous=$anchorIdentity;next=$priorIdentity}}
 $t=[pscustomobject]@{series_id=$series;previous=$priorIdentity;previous_release_packet_sha256=$rb.release_packet_sha256}
 $ctx=[pscustomobject]@{plan=$old;fence='fixture-fence';authorization=[pscustomobject]@{claims=[pscustomobject]@{release_id=$nextId}}}
 $plan=[pscustomobject]@{previous_plan_path='/fixture/plan';previous_plan_sha256=('d'*64);previous_admission_sha256=('e'*64);previous_runtime_spec_sha256=('f'*64);previous_runtime_spec_path='/fixture/spec';previous_runtime_approval_sha256=''}
 $spec=[pscustomobject]@{kind='V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1';paper_plan=$plan.previous_plan_path}
 $writer=[pscustomobject]@{State='Disabled';Settings=[pscustomobject]@{Enabled=$false}}
 $fx=@{result=1;lastRun=$lastRun;processes=@();preparedCalls=0;authorityCalls=0;activationWrite=$lastRun.AddSeconds(-2)}
 $approvalRaw=Bytes @{fixture='prior-approval'}
 $plan.previous_runtime_approval_sha256=Get-V3ReleaseSha256 $approvalRaw
 $runtime=[pscustomobject]@{approval_sha256=$plan.previous_runtime_approval_sha256;claims=[pscustomobject]@{release_id=$priorId;bindings=[pscustomobject]@{plan_sha256=$plan.previous_plan_sha256;runtime_spec_sha256=$plan.previous_runtime_spec_sha256;same_series_prepared_receipt_sha256=('0'*64);host_receipt_sha256=('1'*64)}}}
 $activationRaw=Bytes @{approval_sha256=('2'*64);runtime_approval_sha256=$runtime.approval_sha256;post_cas_receipt_sha256=$runtime.claims.bindings.host_receipt_sha256}
 $hb=[ordered]@{kind='V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1';series_id=$series;release_repo_sha=$anchorIdentity.repo_sha;runtime_bundle_sha256=$anchorIdentity.bundle_sha256;strategy_sha256=$anchorIdentity.strategy_sha256;paper_only=$true;orders=$false;real_money_actions=$false;runtime_approval_sha256=('3'*64);checked_at_utc=$lastRun.AddHours(-2).ToString('o')}
 $err=[ordered]@{kind='V3_ORIGINALHOST_LOCAL_ERROR_V2';series_id=$series;runtime_bundle_sha256=$hb.runtime_bundle_sha256;runtime_approval_sha256=$hb.runtime_approval_sha256;checked_at_utc=$lastRun.AddHours(-2).AddSeconds(1).ToString('o')}
 $priorBase='/fixture/prior'
 $hbPath='C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json'
 $errPath='C:\Users\ADMIN\Trading\State\v3-paper-originalhost-readback-error.json'
 $fixtureBytes=@{'/fixture/admission'=(Bytes @{fixture='admission'});'/fixture/approval'=$approvalRaw;'/fixture/approval.cms'=(Bytes @{fixture='cms'});'/fixture/reader'=(Bytes @{fixture='reader'});'/fixture/reader.cms'=(Bytes @{fixture='reader-cms'})}
 $fixtureBytes[$priorBase+'.activate.attempted.json']=$activationRaw
 $fixtureBytes[$hbPath]=Bytes $hb;$fixtureBytes[$errPath]=Bytes $err
 $failure=[pscustomobject]@{kind='V3_SAME_SERIES_FAILED_ACTIVATION_DISABLED_V1';previous_release_id=$priorId;activation_sha256=(Get-V3ReleaseSha256 $activationRaw);prepared_sha256=$runtime.claims.bindings.same_series_prepared_receipt_sha256;heartbeat_sha256=(Get-V3ReleaseSha256 $fixtureBytes[$hbPath]);readback_error_sha256=(Get-V3ReleaseSha256 $fixtureBytes[$errPath]);last_run_utc=$lastRun.ToString('o');last_task_result=1}
 $plan|Add-Member -NotePropertyName previous_failed_activation -NotePropertyValue $failure
 function Get-ScheduledTaskInfo {param($TaskPath,$TaskName,$ErrorAction) return @{LastRunTime=$fx.lastRun.UtcDateTime;LastTaskResult=$fx.result}}
 function Get-V3SameSeriesWriterProcesses {return $fx.processes}
 function Read-V3ReleaseLocalBytes {param($Path,$MaxBytes) if(-not $fixtureBytes.ContainsKey([string]$Path)){throw 'UNEXPECTED_FIXTURE_READ'};return ,([byte[]]$fixtureBytes[[string]$Path])}
 function Read-V3SameSeriesTradingBytes {param($Path,$Limit) return ,(Read-V3ReleaseLocalBytes $Path $Limit)}
 function Get-V3PaperReleaseInventory {param($PackageRoot) return @{'tools/v3-one-time-release.ps1'=('4'*64)}}
 function Read-V3SameSeriesStage {param($Root,$Identity) return @{'tools/v3-one-time-release.ps1'=('4'*64)}}
 function Open-V3ReleasePackageReadLease {param($PackageRoot,$Inventory) return @()}
 function Assert-V3ReleaseAuthorityAdmission {param($Bytes,$ExpectedSha256,$ReleaseCommit) $fx.authorityCalls++;return ('5'*64)}
 function Assert-V3OneTimeReleaseAuthorization {param($Payload,$Cms,$ReviewedAuthorityCertificateSha256,$Scope,$ExpectedReleaseCommit,$ExpectedArtifacts) Need ($Scope -ceq 'V3_PAPER_RUNTIME_UNTIL_REVOKED') 'WRONG_PRIOR_SCOPE';return $runtime}
 function Read-V3PaperPinnedJson {param($Path,$ExpectedSha256) return $spec}
 function Assert-V3PaperRuntimeSpec {param($Spec,$Plan)}
 function Read-V3PaperIndependentReceipt {param($Context,$Json,$Cms,$ExpectedSha256) return @{kind='fixture'}}
 function Get-V3PaperRepeatedStart {param($Context,$Spec,$CloudReceipt) return @{}}
 function Assert-V3SameSeriesActivationPrepared {param($Context,$Reader) $fx.preparedCalls++;return @{base=$priorBase}}
 function Get-Item {param($LiteralPath) return @{LastWriteTimeUtc=$fx.activationWrite.UtcDateTime}}
 function Start-ScheduledTask {throw 'UNEXPECTED_START'}
 function Enable-ScheduledTask {throw 'UNEXPECTED_ENABLE'}
 function Disable-ScheduledTask {throw 'UNEXPECTED_DISABLE'}
 function Stop-ScheduledTask {throw 'UNEXPECTED_STOP'}
 $package=Join-Path $root 'fixture-stage'
 Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $package $writer
 Need ($fx.authorityCalls -eq 1 -and $fx.preparedCalls -eq 1) 'PRIOR_AUTHORITY_OR_PREPARE_NOT_CHECKED'
 $fx.result=0
 Reject {Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $package $writer} 'V3_REBIND_FAILED_ACTIVATION_NOT_ABSENT_HOLD'
 $fx.result=1;$fx.processes=@(1)
 Reject {Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $package $writer} 'V3_REBIND_FAILED_ACTIVATION_NOT_ABSENT_HOLD'
 $fx.processes=@();$writer.Settings.Enabled=$true
 Reject {Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $package $writer} 'V3_REBIND_FAILED_ACTIVATION_NOT_ABSENT_HOLD'
 $writer.Settings.Enabled=$false
 $pin=$reader.runtime_transition_sha256;$reader.runtime_transition_sha256=('0'*64)
 Reject {Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $package $writer} 'V3_REBIND_FAILED_ACTIVATION_PREVIOUS_CAS_HOLD'
 $reader.runtime_transition_sha256=$pin
 $pin=$failure.activation_sha256;$failure.activation_sha256=('0'*64)
 Reject {Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $package $writer} 'V3_REBIND_FAILED_ACTIVATION_LATCH_HOLD'
 $failure.activation_sha256=$pin
 $hb.checked_at_utc=$lastRun.AddSeconds(1).ToString('o')
 $fixtureBytes[$hbPath]=Bytes $hb;$failure.heartbeat_sha256=Get-V3ReleaseSha256 $fixtureBytes[$hbPath]
 Reject {Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $package $writer} 'V3_REBIND_FAILED_ACTIVATION_HISTORICAL_RECEIPT_HOLD'
 $failure.previous_release_id=$nextId
 Reject {Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $package $writer} 'V3_REBIND_FAILED_ACTIVATION_SIGNED_EVIDENCE_HOLD'
 $failure.previous_release_id=$priorId
 Reject {Invoke-V3SameSeriesPrecommitRestore $ctx $plan $t $reader $package '/fixture/new' ('0'*64)} 'V3_REBIND_FAILED_ACTIVATION_FORWARD_ONLY_HOLD'
 Write-Output 'V3_SIGNED_DISABLED_FAILED_ACTIVATION_FORWARD_ONLY_GUARDS_PASS'
}

# Original process identity and replacement detection use the same inventory.
& {
 $old=[datetime]::new(2026,11,23,15,53,45,[DateTimeKind]::Utc)
 $recent=$old.AddDays(3)
 $oldCommand='python.exe candidate-worker.py --original-intake'
 $hash=Get-V3ReleaseSha256 ([Text.Encoding]::UTF8.GetBytes($oldCommand))
 $fixtureTaskXml='<Task><Actions><Exec><Arguments>wait-worker.py --paper-intake</Arguments></Exec></Actions></Task>'
 $xmlHash=Get-V3ReleaseSha256 ([Text.Encoding]::UTF8.GetBytes($fixtureTaskXml))
 $plan=[pscustomobject]@{
  intake_processes=@(
   [pscustomobject]@{pid=15336;started_at_utc=$old.ToString('o');command_sha256=$hash}
   [pscustomobject]@{pid=18196;started_at_utc=$old.ToString('o');command_sha256=$hash}
  )
  tasks=@(
   [pscustomobject]@{name='CryptoMiniPC-V2R4PaperCandidates';xml_path='candidate.xml';xml_sha256=$xmlHash}
   [pscustomobject]@{name='CryptoMiniPC-V2R4PaperWait';xml_path='wait.xml';xml_sha256=$xmlHash}
  )
 }
 function Read-V3ReleaseLocalBytes { return ,[Text.Encoding]::UTF8.GetBytes($fixtureTaskXml) }
 function Get-CimInstance {
  param($ClassName,$Filter,$ErrorAction)
  if($inventoryFailure){throw 'SIMULATED_CIM_FAILURE'}
  if($Filter){
   if($Filter -cnotmatch '^ProcessId=([1-9][0-9]*)$'){throw 'UNEXPECTED_PID_RECHECK_FILTER'}
   $pidValue=[int]$Matches[1]
   $row=@($inventory|Where-Object {$_.ProcessId -eq $pidValue})
   if($row.Count -ne 1 -or -not [string]::IsNullOrWhiteSpace([string]$row[0].CommandLine)){
    throw 'UNEXPECTED_PID_RECHECK'
   }
   if(-not $recheckAbsent){$row}
   return
  }
  $inventory
 }
 $inventoryFailure=$false
 $recheckAbsent=$false
 $inventory=@([pscustomobject]@{ProcessId=15336;CreationDate=$recent;Name='python.exe';CommandLine='python.exe unrelated.py'})
 Assert-V3PaperProcesses $plan -Absent
 $inventory[0].CreationDate=$old
 Reject {Assert-V3PaperProcesses $plan -Absent} 'V3_PAPER_OLD_PROCESS_REMAINS'
 $inventory[0].CreationDate=$null
 Reject {Assert-V3PaperProcesses $plan -Absent} 'V3_PAPER_PROCESS_IDENTITY_HOLD'
 $inventory[0].CreationDate=$recent
 $inventory[0].CommandLine=$oldCommand
 Reject {Assert-V3PaperProcesses $plan -Absent} 'V3_PAPER_REPLACEMENT_INTAKE_PROCESS_HOLD'
 $inventory[0].ProcessId=1234
 Reject {Assert-V3PaperProcesses $plan -Absent} 'V3_PAPER_REPLACEMENT_INTAKE_PROCESS_HOLD'
 $inventory[0].CommandLine='python.exe WAIT-WORKER.PY --paper-intake'
 Reject {Assert-V3PaperProcesses $plan -Absent} 'V3_PAPER_REPLACEMENT_INTAKE_PROCESS_HOLD'
 $inventory[0].CommandLine=$null
 Reject {Assert-V3PaperProcesses $plan -Absent} 'V3_PAPER_PROCESS_IDENTITY_HOLD'
 # The exact unidentified PID must be confirmed absent before proceeding.
 $recheckAbsent=$true
 Assert-V3PaperProcesses $plan -Absent
 $recheckAbsent=$false
 $inventory=@()
 Assert-V3PaperProcesses $plan -Absent
 $inventoryFailure=$true
 Reject {Assert-V3PaperProcesses $plan -Absent} 'SIMULATED_CIM_FAILURE'
}
# Exact historical completion-delay policy. No real host, network or task access.
& {
 $now=[datetimeoffset]::Parse('2026-11-26T15:00:00Z')
 $series='PAPER-V3-20261124T140152Z'
 function Life { [pscustomobject]@{
  schema_version=1;kind='V2R4_PAPER_LIFECYCLE_HEARTBEAT_V1';status='HEALTHY'
  paper_only=$true;order_api=$false;real_money_actions=$false;checked_at_utc='2026-11-26T14:51:22.4Z'
  errors=@();ran=@('recheck_reconciliation','paper_position_tracker.py','paper_followup.py')
 } }
 function Sync { [pscustomobject]@{
  schema_version=1;kind='V2R4_PAPER_CLOUD_SYNC_HEARTBEAT_V1';status='HEALTHY'
  paper_only=$true;order_api=$false;real_money_actions=$false;checked_at_utc='2026-11-26T14:59:02Z'
  mode='CLOSED_ORIGINAL_AFTERCARE';series_id='PAPER-V2R4-20261009T110135Z';successor_series_id=$series
 } }
 Need (Test-V3PaperHistoricalAftercareDelay (Life) (Sync) $series $now) 'LIFECYCLE_DELAY_NOT_ISOLATED'
 $l=Life;$c=Sync;$l.checked_at_utc='2026-11-26T14:59:02Z';$c.checked_at_utc='2026-11-26T14:51:22Z'
 Need (Test-V3PaperHistoricalAftercareDelay $l $c $series $now) 'CLOUDSYNC_DELAY_NOT_ISOLATED'
 $l=Life;$c=Sync;$c.checked_at_utc=$l.checked_at_utc
 Need (Test-V3PaperHistoricalAftercareDelay $l $c $series $now) 'JOINT_DELAY_NOT_ISOLATED'
 foreach($bad in @('status','paper_only','order_api','real_money_actions','kind','checked_at_utc','ran','errors')){
  $l=Life;$c=Sync
  switch($bad){
   status{$l.status='DEGRADED'};paper_only{$l.paper_only='true'};order_api{$l.order_api=$true}
   real_money_actions{$l.real_money_actions=$true};kind{$l.kind='OTHER'}
   checked_at_utc{$l.checked_at_utc='2026-11-26T15:01:00Z'}
   ran{$l.ran=@('paper_followup.py')};errors{$l.errors=@('failure')}
  }
  Need (-not (Test-V3PaperHistoricalAftercareDelay $l $c $series $now)) "INVALID_LIFECYCLE_ACCEPTED_$bad"
 }
 foreach($bad in @('mode','series_id','successor_series_id','status','order_api')){
  $l=Life;$c=Sync
  switch($bad){
   mode{$c.mode='ACTIVE_ORIGINAL'};series_id{$c.series_id=$series}
   successor_series_id{$c.successor_series_id='PAPER-V3-20261125T000000Z'}
   status{$c.status='DEGRADED'};order_api{$c.order_api=$true}
  }
  Need (-not (Test-V3PaperHistoricalAftercareDelay $l $c $series $now)) "INVALID_CLOUDSYNC_ACCEPTED_$bad"
 }
 Need (-not (Test-V3PaperHistoricalAftercareDelay $null (Sync) $series $now)) 'MISSING_LIFECYCLE_ACCEPTED'
 $l=Life;$c=Sync;$l.checked_at_utc=$c.checked_at_utc
 Need (-not (Test-V3PaperHistoricalAftercareDelay $l $c $series $now)) 'FRESH_CASE_NOT_DELAY'
 $release=(Get-Command Invoke-V3OneTimePaperRelease).ScriptBlock.ToString()
 Need ($release.Contains('if(-not $continuousPaper)') -and $release.Contains('if(-not $aftercareReady -and -not $RequireFreshAftercare') -and $release.Contains('Assert-V3PaperTaskPins $plan -AllowDisabledIntake -AllowRunningWriter') -and $release.Contains('Assert-V3PaperProcesses $plan -Absent') -and $release.Contains("Assert-V3PaperFence " + '$ctx' + " @('CLOUD_COMMITTED')")) 'HISTORICAL_DELAY_SAFETY_CONTEXT_LOST'
}

# The native module reloads authorization, so restore the caller's commands
# before the archive branch reads its local fence or writes an attempt.
$archiveSource = (Get-Command Invoke-V3PaperPostStopFenceArchive).ScriptBlock.ToString()
Need ($archiveSource -match '(?s)Import-Module[^\r\n]*originalhost-release\.psm1[^\r\n]*-Force.*Import-Module[^\r\n]*release-authorization\.psm1[^\r\n]*-Scope Local.*Read-V3ReleaseLocalBytes \$fence') 'POSTSTOP_ARCHIVE_AUTHORIZATION_SCOPE_NOT_RESTORED'
# Post-STOP archive must reject scope and exact terminal-byte drift before any host effect.
& {
 $b=[pscustomobject]@{
  epoch_id='wrong-epoch'
  series_id='PAPER-V3-20261114T104214Z'
  local_fence_file_sha256='c924bbbc9d47ca00cd2478ac422185e33b417026a29f32535eb2f8331e94bf34'
  epoch_fence_sha256='548615beee65139c2f4cdf8172ba5ddc383d68452c41821b4af1ea2de91f4d0a'
  terminal_receipt_sha256='8a89ded0a2cf482bc47e1f9f848990861ca22cd3748da6f5dc996d05c5a37631'
  terminal_reader_sha256=('0'*64)
 }
 $auth=[pscustomobject]@{claims=[pscustomobject]@{bindings=$b}}
 function Read-V3ReleaseLocalBytes {return ,[byte[]](123,125)}
 Reject {Invoke-V3PaperPostStopFenceArchive $auth 'unused' 'unused'} 'ARCHIVE_TARGET_HOLD'
 $b.epoch_id='V3CAS-AUDIT-3c6b22d02d8a413c88bfede21acce2ea'
 Reject {Invoke-V3PaperPostStopFenceArchive $auth 'unused' 'unused'} 'ARCHIVE_TERMINAL_BYTES_HOLD'
}
& {
 $restore=Get-Command Invoke-V3PaperPostArchiveRestore
 $entry=(Get-Command Invoke-V3OneTimePaperRelease).ScriptBlock.ToString()
 Need ($entry.Contains('Import-Module -Name $nativePath -Force -PassThru') -and
       $entry.Contains('-NativeModule $native[0]') -and
       $restore.ScriptBlock.ToString().Contains('& $NativeModule {') -and
       -not $restore.ScriptBlock.ToString().Contains('Get-Module v3-one-time-originalhost-release')) 'POSTARCHIVE_RESTORE_MODULE_INSTANCE_NOT_PINNED'
 Need ($restore.ScriptBlock.ToString() -notmatch '\b(Stop-ScheduledTask|Invoke-V3ReleasePg|Remove-Item)\b') 'POSTARCHIVE_RESTORE_FORBIDDEN_EFFECT'
 $bindings=[pscustomobject]@{
  epoch_id='V3CAS-AUDIT-3c6b22d02d8a413c88bfede21acce2ea'
  series_id='PAPER-V3-20261114T104214Z'
  archive_sha256=('0'*64)
  epoch_fence_sha256='548615beee65139c2f4cdf8172ba5ddc383d68452c41821b4af1ea2de91f4d0a'
  terminal_receipt_sha256=('3'*64)
  archive_journal_sha256=('1'*64)
  terminal_reader_sha256=('2'*64)
 }
 $auth=[pscustomobject]@{claims=[pscustomobject]@{bindings=$bindings}}
 function Read-V3ReleaseLocalBytes {return ,[byte[]](123,125)}
 Reject {Invoke-V3PaperPostArchiveRestore $auth 'unused' 'unused'} 'POSTARCHIVE_RESTORE_TARGET_HOLD'
 $bindings.archive_sha256='c924bbbc9d47ca00cd2478ac422185e33b417026a29f32535eb2f8331e94bf34'
 Reject {Invoke-V3PaperPostArchiveRestore $auth 'unused' 'unused'} 'POSTARCHIVE_RESTORE_READER_BYTES_HOLD'
}
if($env:OS -eq 'Windows_NT'){
 & {
  $dir='C:\Users\ADMIN\Trading\TestOnly'
  $plan=@{runtime_bootstrap=@{approval_json="$dir\approval.json";approval_cms="$dir\approval.cms";
   admission_json="$dir\admission.json";host_receipt="$dir\reader.json";host_cms="$dir\reader.cms"}}
  $spec="$dir\runtime.json"
  $present=@{}
  $present[$spec]=$true
  $present[$plan.runtime_bootstrap.admission_json]=$true
  function Read-V3ReleaseLocalBytes([string]$Path){
   if(-not $present.ContainsKey($Path)){throw 'FIXTURE_FUTURE_FILE_MISSING'}
   return ,[byte[]](123,125)
  }
  function Test-Path([string]$LiteralPath,$ErrorAction){return $present.ContainsKey($LiteralPath)}
  function Get-Item([string]$LiteralPath,[switch]$Force,$ErrorAction){
   $attributes=if($LiteralPath -ceq $reparse){[IO.FileAttributes]::ReparsePoint}else{[IO.FileAttributes]::Directory}
   return @{PSIsContainer=$true;Attributes=$attributes}
  }
  $reparse=''
  $prepared=Get-V3PaperNativeActionArguments $plan $dir $spec ('a'*64) ('b'*40) -PrepareDisabledAction
  Need ($prepared.Contains('--host-receipt "'+$plan.runtime_bootstrap.host_receipt+'"')) 'FUTURE_PATH_NOT_BOUND'
  Reject {Get-V3PaperNativeActionArguments $plan $dir $spec ('a'*64) ('b'*40)} 'FIXTURE_FUTURE_FILE_MISSING'
  foreach($path in $plan.runtime_bootstrap.Values){$present[$path]=$true}
  $ready=Get-V3PaperNativeActionArguments $plan $dir $spec ('a'*64) ('b'*40)
  Need ($prepared -ceq $ready) 'DISABLED_ACTION_PATH_BINDING_CHANGED_AT_ACTIVATION'
  $present.Remove($plan.runtime_bootstrap.host_receipt)
  $reparse=$dir
  Reject {Get-V3PaperNativeActionArguments $plan $dir $spec ('a'*64) ('b'*40) -PrepareDisabledAction} 'BOOTSTRAP_DESTINATION_HOLD'
  $reparse=''
  $plan.runtime_bootstrap.host_receipt='C:\Users\ADMIN\Trading\..\reader.json'
  Reject {Get-V3PaperNativeActionArguments $plan $dir $spec ('a'*64) ('b'*40) -PrepareDisabledAction} 'BOOTSTRAP_LOCAL_TRADING_PATH_REQUIRED'
 }
}
$inventoryWire=& (Join-Path $root 'tools/v3-one-time-release.ps1') -Mode PaperInventory -PackageRoot $root
$inventory=$inventoryWire|ConvertFrom-Json
# Exact inventory, including all new signed same-series components.
# Keep the original three inert flags and verify every file digest independently.
$legacyPaths=@(
 'tools/v3-one-time-release.ps1','tools/v3-one-time-release-authorization.psm1',
 'tools/v3-one-time-originalhost-release.psm1','tools/check-minipc-v3-physical-writer-readiness.ps1',
 'tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1',
 'supabase/v3-cas-prepared-fence-abort-INACTIVE.sql',
 'supabase/v3-cas-prepared-fence-abort-release.sql',
 'supabase/v3-cas-prepared-fence-abort-release-readback.sql',
 'tools/v3-one-time-paper-release.ps1',
 'supabase/v3-cas-audit-stage4-followup-release.sql',
 'supabase/v3-cas-audit-stage5-original-epoch-seal-INACTIVE.sql',
 'tools/v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1',
 'paper_evaluator/v3_paper_minipc_native_launcher_v1.py',
 'supabase/v3-experimental-paper-atomic-cas-INACTIVE-20261013.sql')
$rbPaths=@('tools/v3-one-time-paper-same-series.ps1',
 'supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql',
 'tools/v3_experimental_paper_technical_gate.py')
$installedOperatorPaths=@('tools/v3-paper-operation.ps1',
 'tools/install-minipc-runtime-supervisor.ps1',
 'tools/repair-minipc-v3-observer-28h-health-signal.ps1',
 'tools/install-minipc-status-sync.ps1',
 'tools/uninstall-minipc-status-sync.ps1')
$expectedPaths=@($legacyPaths+$rbPaths+$installedOperatorPaths)
Need ($inventory.production_authorized -eq $false -and $inventory.cloud_contacted -eq $false -and
 $inventory.host_mutated -eq $false -and @($inventory.artifacts.PSObject.Properties).Count -eq $expectedPaths.Count) 'PRODUCTIVE_INVENTORY_NOT_INERT_OR_INCOMPLETE'
foreach($rel in $expectedPaths){
 $prop=$inventory.artifacts.PSObject.Properties[$rel]
 Need ($null -ne $prop -and [string]$prop.Value -ceq (Get-V3ReleaseSha256 ([IO.File]::ReadAllBytes((Join-Path $root $rel))))) ('PRODUCTIVE_INVENTORY_ARTIFACT_MISMATCH: '+$rel)
}
# Synthetic file inventory only: legacy packages preserve their exact fourteen
# bindings; a partial new artifact set or missing gate must fail closed.
$inventoryTmp=Join-Path ([IO.Path]::GetTempPath()) ('v3-inventory-test-'+[guid]::NewGuid().ToString('N'))
$null=New-Item $inventoryTmp -ItemType Directory
try{
 foreach($rel in $legacyPaths){
  $dest=Join-Path $inventoryTmp $rel
  $null=New-Item (Split-Path $dest -Parent) -ItemType Directory -Force
  [IO.File]::WriteAllText($dest,'synthetic inventory bytes: '+$rel)
 }
 $legacy=Get-V3PaperReleaseInventory $inventoryTmp
 Need ($legacy.Count -eq 14) 'LEGACY_INVENTORY_DRIFT'
 foreach($rel in $legacyPaths){
  Need ($legacy.ContainsKey($rel) -and $legacy[$rel] -ceq (Get-V3ReleaseSha256 ([IO.File]::ReadAllBytes((Join-Path $inventoryTmp $rel))))) 'LEGACY_INVENTORY_PIN_DRIFT'
 }
 [IO.File]::WriteAllText((Join-Path $inventoryTmp $rbPaths[0]),'synthetic operator')
 Reject {Get-V3PaperReleaseInventory $inventoryTmp} 'V3_REBIND_ARTIFACT_SET_HOLD'
 [IO.File]::WriteAllText((Join-Path $inventoryTmp $rbPaths[1]),'synthetic SQL')
 $missingGateAccepted=$false
 try{$null=Get-V3PaperReleaseInventory $inventoryTmp;$missingGateAccepted=$true}catch{}
 Need (-not $missingGateAccepted) 'MISSING_SAME_SERIES_GATE_ACCEPTED'
 [IO.File]::WriteAllText((Join-Path $inventoryTmp $rbPaths[2]),'synthetic gate')
 $full=Get-V3PaperReleaseInventory $inventoryTmp
 Need ($full.Count -eq 17) 'SAME_SERIES_INVENTORY_INCOMPLETE'
 foreach($rel in ($legacyPaths+$rbPaths)){
  Need ($full.ContainsKey($rel) -and $full[$rel] -ceq (Get-V3ReleaseSha256 ([IO.File]::ReadAllBytes((Join-Path $inventoryTmp $rel))))) 'SAME_SERIES_INVENTORY_PIN_DRIFT'
 }
}finally{Remove-Item -LiteralPath $inventoryTmp -Recurse -Force}
Write-Host 'V3_SAME_SERIES_EXACT_INERT_INVENTORY_PASS'
# .NET Framework PowerShell 5.1 resolves CMS from System.Security.
if($null -eq ('System.Security.Cryptography.Pkcs.SignedCms' -as [type])){
 Add-Type -AssemblyName System.Security
}
# Real ephemeral CMS signature, pin and freshness tests; no mock verifier.
$rsa=[Security.Cryptography.RSA]::Create(2048)
$req=[Security.Cryptography.X509Certificates.CertificateRequest]::new('CN=OFFLINE-NOT-RELEASE-AUTHORITY',$rsa,
 [Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.RSASignaturePadding]::Pkcs1)
$cert=$req.CreateSelfSigned([datetimeoffset]::UtcNow.AddMinutes(-1),[datetimeoffset]::UtcNow.AddMinutes(10))
$pin=Get-V3ReleaseSha256 $cert.RawData
$tmp=Join-Path ([IO.Path]::GetTempPath()) ('v3-paper-test-'+[guid]::NewGuid().ToString('N'))
$null=New-Item $tmp -ItemType Directory
try{
 $ctx=[pscustomobject]@{commit=('a'*40);authorization=@{claims=@{scope='V3_PAPER_ROLLBACK';release_id='V3-ONETIME-test';bindings=@{reader_certificate_sha256=$pin;plan_sha256=('b'*64)}}}}
 $r=[ordered]@{release_commit=('a'*40);release_id='V3-ONETIME-test';plan_sha256=('b'*64);observed_at_utc=[datetimeoffset]::UtcNow.ToString('o');state='TEST_ONLY'}
 function SaveSigned($row){
  $bytes=[Text.Encoding]::UTF8.GetBytes(($row|ConvertTo-Json -Depth 12 -Compress))
  $cms=[Security.Cryptography.Pkcs.SignedCms]::new([Security.Cryptography.Pkcs.ContentInfo]::new($bytes),$true)
  $signer=[Security.Cryptography.Pkcs.CmsSigner]::new($cert)
  $signer.DigestAlgorithm=[Security.Cryptography.Oid]::new('2.16.840.1.101.3.4.2.1')
  $cms.ComputeSignature($signer)
  [IO.File]::WriteAllBytes((Join-Path $tmp 'receipt.json'),$bytes)
  [IO.File]::WriteAllBytes((Join-Path $tmp 'receipt.cms'),$cms.Encode())
 }
 SaveSigned $r
 $valid=Read-V3PaperIndependentReceipt $ctx (Join-Path $tmp 'receipt.json') (Join-Path $tmp 'receipt.cms')
 Need ($valid.state -ceq 'TEST_ONLY') 'REAL_CMS_PROVIDER_FAILED'
 $ctx.commit='c'*40
 Reject {Read-V3PaperIndependentReceipt $ctx (Join-Path $tmp 'receipt.json') (Join-Path $tmp 'receipt.cms')} 'CURRENT_RECEIPT_HOLD'
 $ctx.commit='a'*40;$r.observed_at_utc=[datetimeoffset]::UtcNow.AddSeconds(-91).ToString('o');SaveSigned $r
 Reject {Read-V3PaperIndependentReceipt $ctx (Join-Path $tmp 'receipt.json') (Join-Path $tmp 'receipt.cms')} 'CURRENT_RECEIPT_HOLD'
 $r.observed_at_utc=[datetimeoffset]::UtcNow.AddMinutes(1).ToString('o');SaveSigned $r
 Reject {Read-V3PaperIndependentReceipt $ctx (Join-Path $tmp 'receipt.json') (Join-Path $tmp 'receipt.cms')} 'CURRENT_RECEIPT_HOLD'
 $r.observed_at_utc=[datetimeoffset]::UtcNow.ToString('o');SaveSigned $r
 [IO.File]::AppendAllText((Join-Path $tmp 'receipt.json'),' ')
 Reject {Read-V3PaperIndependentReceipt $ctx (Join-Path $tmp 'receipt.json') (Join-Path $tmp 'receipt.cms')} 'signature'
 # Genuine signed Cloud witness and separately signed operating lease.
 $commit='a'*40
 $id='V3-ONETIME-'+('b'*32)
 $sid='PAPER-V3-20261108T110000Z'
 $plan=@{series_id=$sid;bundle_sha256=('c'*64);strategy_sha256=('d'*64);
  cas_request=@{new_v3_config=@{}}}
 $cloud=[ordered]@{kind='V3_PAPER_RELEASE_EPOCH_READER_V1';state='CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE';
  release_commit=$commit;release_id=$id;plan_sha256=('e'*64);repo_sha=$commit;successor_series_id=$sid;
  bundle_sha256=$plan.bundle_sha256;strategy_sha256=$plan.strategy_sha256;observed_at_utc=[datetimeoffset]::UtcNow.ToString('o')}
 foreach($key in @('preinvoke_epoch_id','preinvoke_intent_id','preinvoke_request_sha256',
   'preinvoke_source_sha256','preinvoke_fence_sha256','preinvoke_inhibit_receipt_sha256')){
  $cloud[$key]='fixture-'+$key
  $plan.cas_request.new_v3_config[$key]=$cloud[$key]
 }
 SaveSigned $cloud
 $cloudJson=Join-Path $tmp 'cloud.json';$cloudCms=Join-Path $tmp 'cloud.cms'
 Move-Item (Join-Path $tmp 'receipt.json') $cloudJson
 Move-Item (Join-Path $tmp 'receipt.cms') $cloudCms
 $packetPath=Join-Path $tmp 'packet.json'
 $packetBytes=[Text.Encoding]::UTF8.GetBytes('{"primary_decision_route":"FREE_RULE_P4","bounded_research_scope":{"max_candidates":4,"max_observation_days":1}}')
 [IO.File]::WriteAllBytes($packetPath,$packetBytes)
 $static=[ordered]@{native_task_action_sha256=('a'*64);native_task_launcher_file_sha256=('b'*64);
  runtime_release_packet_file_sha256=(Get-V3ReleaseSha256 $packetBytes);
  successor_series_assignment=@{
   successor_series_id=$sid;repo_sha=$commit;code_fingerprint_sha256=$plan.bundle_sha256;strategy_fingerprint_sha256=$plan.strategy_sha256};
  paper_only=$true;real_money_actions=$false}
 $artifacts=@{'tools/a.ps1'=('a'*64);'tools/b.ps1'=('b'*64)}
 $claims=[ordered]@{kind='V3_ONE_TIME_RELEASE_AUTHORIZATION_V1';release_id=$id;scope='V3_PAPER_RUNTIME_REPEATED';
  base_commit='5b1789e349b157d06d3109c5f0ff10d95154bf81';release_commit=$commit;
  not_before_utc=[datetime]::UtcNow.AddSeconds(-5).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'");
  expires_at_utc=[datetime]::UtcNow.AddMinutes(5).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'");
  project_ref='nlgzjmqgwueojlyqmoru';computer_name='MINI-PC';trading_root='C:\Users\ADMIN\Trading';artifacts=$artifacts;
  bindings=@{reader_certificate_sha256=$pin;plan_sha256=$cloud.plan_sha256;
   host_receipt_sha256=(Get-V3ReleaseSha256 ([IO.File]::ReadAllBytes($cloudJson)));start_authority=$static}}
 # A real resolution-only CMS must be unusable by an older normal-Rebind
 # operator, even if it ignores all newly introduced binding fields.
 $resolveClaims=($claims|ConvertTo-Json -Depth 20 -Compress)|ConvertFrom-Json
 $resolveClaims.scope='V3_PAPER_SAME_SERIES_REBIND_RESOLVE'
 $resolveClaims.expires_at_utc=$null
 $resolveClaims.bindings=[pscustomobject]@{reader_certificate_sha256=$pin;plan_sha256=('e'*64);
  same_series_package_binding_sha256=('f'*64);resolve_only=$true}
 SaveSigned $resolveClaims
 $resolveRaw=[IO.File]::ReadAllBytes((Join-Path $tmp 'receipt.json'))
 $resolveCms=[IO.File]::ReadAllBytes((Join-Path $tmp 'receipt.cms'))
 $resolveAuth=Assert-V3OneTimeReleaseAuthorization -Payload $resolveRaw -Cms $resolveCms -ReviewedAuthorityCertificateSha256 $pin -Scope V3_PAPER_SAME_SERIES_REBIND_RESOLVE -ExpectedReleaseCommit $commit -ExpectedArtifacts $artifacts
 Need ($resolveAuth.claims.bindings.resolve_only -eq $true) 'RESOLUTION_CMS_BINDING_MISSING'
 Reject {Assert-V3OneTimeReleaseAuthorization -Payload $resolveRaw -Cms $resolveCms -ReviewedAuthorityCertificateSha256 $pin -Scope V3_PAPER_SAME_SERIES_REBIND -ExpectedReleaseCommit $commit -ExpectedArtifacts $artifacts} 'V3_RELEASE_SCOPE_OR_IDENTITY_HOLD'
 function ReadRuntimeFixture {
  SaveSigned $claims
  $payload=[IO.File]::ReadAllBytes((Join-Path $tmp 'receipt.json'))
  $cmsBytes=[IO.File]::ReadAllBytes((Join-Path $tmp 'receipt.cms'))
  return (Assert-V3OneTimeReleaseAuthorization -Payload $payload -Cms $cmsBytes -ReviewedAuthorityCertificateSha256 $pin `
   -Scope V3_PAPER_RUNTIME_REPEATED -ExpectedReleaseCommit $commit -ExpectedArtifacts $artifacts)
 }
 $startupContext=[pscustomobject]@{commit=$commit;authorization=(ReadRuntimeFixture);plan=$plan}
 $observedCloud=Read-V3PaperIndependentReceipt $startupContext $cloudJson $cloudCms
 $startLease=Get-V3PaperRepeatedStart $startupContext @{kind='V3_NATIVE_REPEATED_PAPER_RUNTIME_SPEC_V1';release_packet=$packetPath} $observedCloud
 Need ($startLease.scope -ceq 'V3_PAPER_RUNTIME_REPEATED') 'SIGNED_START_REQUIRES_LIVE_TASK'
 $observedCloud.successor_series_id='PAPER-V3-20261108T120000Z'
 Reject {Get-V3PaperRepeatedStart $startupContext @{kind='V3_NATIVE_REPEATED_PAPER_RUNTIME_SPEC_V1';release_packet=$packetPath} $observedCloud} 'START_CLOUD_RECEIPT_HOLD'
 $observedCloud.successor_series_id=$sid
 [IO.File]::AppendAllText($packetPath,' ')
 Reject {Get-V3PaperRepeatedStart $startupContext @{kind='V3_NATIVE_REPEATED_PAPER_RUNTIME_SPEC_V1';release_packet=$packetPath} $observedCloud} 'START_PROOF_BINDING_HOLD'
 $claims.expires_at_utc=[datetime]::UtcNow.AddSeconds(-1).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
 Reject {ReadRuntimeFixture} 'APPROVAL_EXPIRED_OR_FUTURE_HOLD'
 # Durable latch is crash-safe and cannot be reopened as a second attempt.
 Write-V3PaperReceipt (Join-Path $tmp 'attempt.json') @{state='DISPATCH_UNKNOWN'}
 RejectExistingAttempt {Write-V3PaperReceipt (Join-Path $tmp 'attempt.json') @{state='RETRY'}}
 Need ((Get-Content (Join-Path $tmp 'attempt.json') -Raw|ConvertFrom-Json).state -ceq 'DISPATCH_UNKNOWN') 'UNKNOWN_OVERWRITTEN'
 # Typed SQL encoding prevents quotes, dollar tags, Unicode and backslashes
 # in config/test identifiers from escaping a data literal.
 $request=[ordered]@{}
 foreach($key in @('expected_old_series_id','expected_old_release_sha','expected_old_strategy_sha256','expected_old_runtime_sha256',
  'expected_old_candidate_count','expected_old_trade_count','expected_old_last_outcome_updated_at','expected_old_last_trade_updated_at',
  'proposed_v3_series_id','proposed_v3_test_id','proposed_v3_revision','cutover_at_utc','new_v3_config',
  'reviewed_new_repo_sha','reviewed_new_bundle_sha256','reviewed_new_strategy_sha256')){$request[$key]='x'}
 $request.expected_old_candidate_count=2;$request.expected_old_trade_count=0
 $request.expected_old_last_trade_updated_at=$null
 $request.new_v3_config=@{attack="'; DROP TABLE public.paper_series; --";unicode=([string][char]0x00fc)}
 $sql=Get-V3PaperCasCallSql ([pscustomobject]$request)
 Need (-not $sql.Contains('DROP TABLE')) 'SQL_INJECTION'
 Need ($sql.Contains('NULL::timestamptz')) 'NULL_TYPED_TIMESTAMP_LOST'
 Need (([regex]::Matches($sql,'convert_from\(decode\(')).Count -eq 15) 'RPC_ARGUMENT_LOST'
 $request.extra='forbidden'
 Reject {Get-V3PaperCasCallSql ([pscustomobject]$request)} 'EXACT_16_ARGUMENTS'
 $original=[IO.File]::ReadAllText((Join-Path $root 'supabase/v3-experimental-paper-atomic-cas-INACTIVE-20261013.sql'))
 $released=Get-V3PaperCasInstallSql $original @{authorization=@{expires_at=[datetimeoffset]::UtcNow.AddMinutes(1)}}
 Need ($released.Contains("session_user <> 'postgres'")) 'INSTALL_IDENTITY_GATE_MISSING'
 Need ($released.Contains('GRANT v3_cas_executor TO v3_cas_executor_actor WITH INHERIT FALSE, SET TRUE, ADMIN FALSE')) 'EXECUTOR_BINDING_MISSING'
 $body=[regex]::Match($original,'(?s)as \$v3_atomic_cas\$(.*?)\$v3_atomic_cas\$;').Value
 Need ($body.Length -gt 1000 -and $released.Contains($body)) 'ORIGINAL_ATOMIC_CAS_CHANGED'
 Reject {Get-V3PaperCasInstallSql 'altered' @{authorization=@{expires_at=[datetimeoffset]::UtcNow}}} 'SEAM_DRIFT'

 # Exact existing-definition CAS replacement: never a second first-install.
 $epoch=@{epoch_id=('V3CAS-AUDIT-'+('a'*32));source_sha256=('a'*64);fence_sha256=('b'*64);caller_acl_sha256=('c'*64)}
 $replaceContext=@{commit=('d'*40);authorization=@{expires_at=[datetimeoffset]::UtcNow.AddMinutes(1)}}
 $replaced=Get-V3PaperCasInstallSql $original $replaceContext $epoch -ReplaceExisting
 Need ($replaced.Contains('d9973febcd429fe76bbc582ca4e7827c801b83e2f07d381f1fde9de8c1060c10') -and
  $replaced.Contains('V3_CAS_REPLACEMENT_OLD_DEFINITION_OR_ACL_DRIFT_HOLD') -and
  $replaced.Contains('V3_CAS_REPLACEMENT_POSTCHECK_HOLD')) 'REPLACEMENT_OLD_DEF_OR_POSTCHECK_MISSING'
 Need (-not $replaced.Contains('GRANT v3_cas_executor TO v3_cas_executor_actor WITH INHERIT FALSE, SET TRUE, ADMIN FALSE')) 'REPLACEMENT_CHANGED_MEMBERSHIP'
 Need ($replaced.Contains("p.proacl::text='{postgres=X/postgres,v3_cas_executor=X/postgres}'")) 'REPLACEMENT_ACL_DRIFT_GUARD_MISSING'
 Need ($replaced.Contains("CREATE OR REPLACE FUNCTION") -or $replaced.Contains('create or replace function')) 'REPLACEMENT_DROPPED_FUNCTION'
 Need (-not $replaced.Contains('DROP FUNCTION') -and -not $replaced.Contains('CREATE ROLE')) 'REPLACEMENT_ILLEGAL_DDL'
 Need (([regex]::Matches($replaced,'V3_CAS_INSTALL_EXISTING_SIGNATURE_HOLD')).Count -eq 0) 'REPLACEMENT_OLD_FIRST_INSTALL_BLOCK'
 Reject {Get-V3PaperCasInstallSql $original @{authorization=@{expires_at=[datetimeoffset]::UtcNow}} -ReplaceExisting} 'CURRENT_EPOCH_REQUIRED'
 Reject {Get-V3PaperCasInstallSql ($original.Replace("V3_CAS_INSTALL_EXISTING_SIGNATURE_HOLD","OTHER")) $replaceContext $epoch -ReplaceExisting} 'ORIGINAL_GUARD_DRIFT'
 $entry=[IO.File]::ReadAllText((Join-Path $root 'tools/v3-one-time-release.ps1'))
 $operator=[IO.File]::ReadAllText((Join-Path $root 'tools/v3-one-time-paper-release.ps1'))
 Need ($entry.Contains('-ReplaceExistingCas:$ReplaceExistingCas') -and
  $operator.Contains('V3_CAS_REPLACEMENT_SIGNED_OLD_AND_NEW_HASH_HOLD') -and
  $operator.Contains('V3_PAPER_CAS_INSTALL_READER_HOLD') -and
  $operator.Contains("Write-V3PaperReceipt ($([char]36)base+'.install.attempted.json')")) 'REPLACEMENT_MISSING_AUTH_OR_LATCH'

 # Resume/rollback decisions are exercised below with mock native boundaries;
 # these mocks are confined to this test script, absent from CLI parameters.
 function Import-Module {
  param($Name,[switch]$Force,$Scope)
  if([IO.Path]::GetFileName($Name) -cne 'v3-one-time-release-authorization.psm1'){
   Microsoft.PowerShell.Core\Import-Module -Name $Name -Force:$Force
  }
 }
 function Assert-V3PaperOriginalHost {}
 function Get-V3ReleaseSha256([byte[]]$Bytes){
  $hasher=[Security.Cryptography.SHA256]::Create()
  try{return ([BitConverter]::ToString($hasher.ComputeHash($Bytes))).Replace('-','').ToLowerInvariant()}
  finally{$hasher.Dispose()}
 }
 function Get-V3PaperReleaseInventory {return @{'paper_evaluator/v3_paper_minipc_native_launcher_v1.py'=('e'*64)}}
 function Open-V3ReleasePackageReadLease {return @()}
 function Assert-V3ReleaseAuthorityAdmission {return 'd'*64}
 # This fixture mocks the native authority boundary. Its scoped import mock
 # intentionally does not restore module exports between legacy dispatches.
 function Read-V3ReleaseJson([byte[]]$Bytes,[switch]$ObjectScopedKeys){return ([Text.Encoding]::UTF8.GetString($Bytes)|ConvertFrom-Json -ErrorAction Stop)}
 function Assert-V3PaperRoutineAdmissionCmsBinding($Admission,$Auth,[string]$ExpectedAdmissionSha256=''){
  if([string]$Admission.kind -cne 'V3_INDEPENDENT_RELEASE_AUTHORITY_ADMISSION_V1'){throw 'FIXTURE_LEGACY_ADMISSION_REQUIRED'}
 }
 function Read-V3ReleaseLocalBytes([string]$Path) {
  if($Path -ceq 'fixture-admission.json'){return ,([Text.Encoding]::UTF8.GetBytes('{"kind":"V3_INDEPENDENT_RELEASE_AUTHORITY_ADMISSION_V1"}'))}
  return ,[byte[]](123,125)
 }
 function Assert-V3OneTimeReleaseAuthorization {
  param($Scope)
  if($Scope -ceq 'V3_PAPER_RUNTIME_REPEATED'){
   if($script:runtime.expires_at -le [datetimeoffset]::UtcNow){throw 'V3_RELEASE_APPROVAL_EXPIRED_OR_FUTURE_HOLD'}
   return $script:runtime
  }
  return $script:authorization
 }
 function Read-V3PaperIndependentReceipt {return $script:receipt}
 function Read-V3PaperPinnedJson($path){
  if($path -ceq 'runtime.json'){return $script:runtimeSpec}
  return $script:plan
 }
 function Assert-V3PaperRuntimeSpec {}
 function Open-V3PaperIntakePair {return $null}
 $script:writerEnabled=$false
 $script:writerXmlDrift=$false
 function Assert-V3PaperTaskPins {
  param($Plan,[switch]$AllowDisabledIntake,[switch]$AllowRunningWriter)
  if($script:writerXmlDrift -or ($script:writerEnabled -and -not $AllowRunningWriter)){
   throw 'V3_PAPER_ORIGINAL_TASK_XML_DRIFT'
  }
 }
 function Assert-V3PaperEpochPlan {return @{epoch_id='V3CAS-AUDIT-'+('9'*32);source_sha256=('2'*64);
  caller_acl_sha256=('3'*64);fence_sha256=(Get-V3ReleaseSha256 ([byte[]](123,125)))}}
 function Assert-V3PaperEpochReceipt {}
 function Assert-V3PaperProcesses {}
 function Assert-V3PaperFence {return @{phase='QUIESCED'}}
 function Get-V3PaperStateBase {return (Join-Path $tmp 'run')}
 function Get-V3PaperFencePath {return (Join-Path $tmp 'fence.json')}
 function Get-ScheduledTask {return @{State='Disabled'}}
 function Disable-ScheduledTask {$script:effects+='disable'}
 function Stop-ScheduledTask {$script:effects+='stop'}
 function Invoke-V3ReleasePg {throw 'UNEXPECTED_DATABASE_CALL'}
 $script:authorization=@{expires_at=[datetimeoffset]::UtcNow.AddMinutes(1);approval_sha256=('d'*64);
  claims=@{release_id='test';bindings=@{plan_sha256=('b'*64);runtime_spec_sha256=('c'*64);reader_certificate_sha256=('d'*64)}}}
 $script:plan=@{kind='V3_ONE_TIME_PAPER_RELEASE_PLAN_V1';repo_sha=('a'*40);series_id='PAPER-V3-20261106T120000Z';bundle_sha256=('b'*64);strategy_sha256=('c'*64)}
 $script:receipt=@{state='UNKNOWN'};$script:effects=@()
 $common=@{PackageRoot=$root;ExpectedReleaseCommit=('a'*40);AuthorityAdmissionJson='fixture-admission.json'}
 $oldPlan=$script:plan
 $script:plan=[pscustomobject]($script:plan.Clone())
 $script:plan | Add-Member NoteProperty supersession ([pscustomobject]@{
  prior_epoch_id='V3CAS-AUDIT-'+('8'*32);prior_commit=('a'*40);prior_source_sha256=('9'*64);prior_terminal_sha256=('1'*64);
  installed_cas_sha256=('2'*64);installed_issuer_sha256=('3'*64);installed_reader_sha256=('4'*64)})
 $script:plan.series_id='PAPER-V3-'+[datetimeoffset]::UtcNow.AddMinutes(11).ToString("yyyyMMdd'T'HHmmss'Z'")
 $openPw=ConvertTo-SecureString 'OFFLINE-NOT-A-CREDENTIAL' -AsPlainText -Force
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperOpenEpoch -PostgresPassword $openPw @common} 'SUCCESSOR_SERIES_OUTSIDE_CAS_WINDOW'
 Need (@(Get-ChildItem -LiteralPath $tmp -Filter 'run*.epoch.attempted.json').Count -eq 0) 'FUTURE_EPOCH_CREATED_DISPATCH_LATCH'
 $pastSuccessor='PAPER-V3-'+[datetimeoffset]::UtcNow.AddMinutes(-11).ToString("yyyyMMdd'T'HHmmss'Z'")
 $null=Assert-V3PaperCurrentSuccessor $pastSuccessor
 $script:plan.series_id='PAPER-V3-'+[datetimeoffset]::UtcNow.ToString("yyyyMMdd'T'HHmmss'Z'")
 Need ((Get-V3PaperSupersessionSettings $script:plan).prior_epoch_id -ceq $script:plan.supersession.prior_epoch_id) 'FRESH_SIGNED_EPOCH_NOT_PREPARABLE'

 $supersession=Get-V3PaperSupersessionSettings $script:plan
 Need ($supersession.prior_source_sha256 -ceq ('9'*64) -and
   $supersession.prior_source_sha256 -cne ('2'*64)) 'PRIOR_SOURCE_NOT_INDEPENDENT_OF_SUCCESSOR'
 $prior=$script:plan.supersession.prior_source_sha256
 $script:plan.supersession.prior_source_sha256=''
 Reject {Get-V3PaperSupersessionSettings $script:plan} 'SUPERSESSION_DIGEST_HOLD'
 $script:plan.supersession.prior_source_sha256=('g'*64)
 Reject {Get-V3PaperSupersessionSettings $script:plan} 'SUPERSESSION_DIGEST_HOLD'
 $script:plan.supersession.PSObject.Properties.Remove('prior_source_sha256')
 Reject {Get-V3PaperSupersessionSettings $script:plan} 'SUPERSESSION_PINS_REQUIRED'
 $script:plan.supersession | Add-Member NoteProperty prior_source_sha256 $prior
 Need ((Get-V3PaperSupersessionSettings $script:plan).prior_source_sha256 -ceq $prior) 'ORIGINAL_PRIOR_SOURCE_PIN_NOT_RESTORED'
 $openPw.Dispose()
 $script:plan=$oldPlan
 $res=Invoke-V3OneTimePaperRelease -Mode PaperResume @common
 Need ($res.automatic_retry -eq $false -and -not $res.cas_attempted) 'RESUME_REDISPATCHED'
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperActivate @common} 'COMMITTED_INDEPENDENT_READER_REQUIRED'
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperRollback @common} 'TERMINAL_ABORT_REQUIRED'
 $script:writerEnabled=$true
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperResume @common} 'ORIGINAL_TASK_XML_DRIFT'
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperRollback @common} 'ORIGINAL_TASK_XML_DRIFT'
 Write-V3PaperReceipt (Join-Path $tmp 'run.cas.attempted.json') @{state='DISPATCH_UNKNOWN'}
 $script:writerXmlDrift=$true
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperResume @common} 'ORIGINAL_TASK_XML_DRIFT'
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperRollback @common} 'ORIGINAL_TASK_XML_DRIFT'
 $script:writerXmlDrift=$false
 $res=Invoke-V3OneTimePaperRelease -Mode PaperResume @common
 Need ($res.cas_attempted -eq $true -and $script:effects.Count -eq 0) 'UNKNOWN_RESUME_MUTATED'
 $res=Invoke-V3OneTimePaperRelease -Mode PaperRollback @common
 Need ($res.old_intake_rearmed -eq $false -and ($script:effects -join ',') -ceq 'disable,stop') 'POST_CAS_REARMED_OLD_WRITER'
 $script:writerEnabled=$false
 # Successful STOP and CAS plumbing; faults preserve their create-new latches.
 Remove-Item (Join-Path $tmp 'run.cas.attempted.json')
 $script:receipt=@{state='PRESTOP_INHIBITED_OLD_ONLY_NO_ATTEMPTS'}
 function Assert-V3PaperFence {return @{phase='ARMED'}}
 function Set-V3PaperFence {$script:effects+='fence'}
 $script:effects=@()
 [IO.File]::WriteAllBytes((Join-Path $tmp 'fence.json'),[byte[]](123,125))
 # Confirmed Stage4 historical timestamp remains immutable after pause.
 $script:plan.series_id='PAPER-V3-'+[datetimeoffset]::UtcNow.AddMinutes(-11).ToString("yyyyMMdd'T'HHmmss'Z'")
 $script:receipt=@{state='UNKNOWN'}
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperStop @common} 'PRESTOP_INDEPENDENT_INHIBIT_REQUIRED'
 Need ($script:effects.Count -eq 0 -and -not [IO.File]::Exists((Join-Path $tmp 'run.stop.attempted.json'))) 'UNSAFE_PRESTOP_READER_MUTATED_TASKS'
 $script:receipt=@{state='PRESTOP_INHIBITED_OLD_ONLY_NO_ATTEMPTS'}
 $res=Invoke-V3OneTimePaperRelease -Mode PaperStop @common
 Need ($res.kind -ceq 'V3_PAPER_STOP_QUIESCED_LOCAL_ACK') 'STOP_POSITIVE_MISSING'
 Need (($script:effects -join ',') -ceq 'disable,disable,stop,stop,fence') 'STOP_SCOPE_OR_ORDER'
 RejectExistingAttempt {Invoke-V3OneTimePaperRelease -Mode PaperStop @common}
 function Assert-V3PaperFence {return @{phase='QUIESCED'}}
 $request.Remove('extra');$request.expected_old_series_id='PAPER-V2R4-20261009T110135Z'
 $request.proposed_v3_series_id=$script:plan.series_id
 $request.reviewed_new_repo_sha=$script:plan.repo_sha
 $request.reviewed_new_bundle_sha256=$script:plan.bundle_sha256
 $request.reviewed_new_strategy_sha256=$script:plan.strategy_sha256
 $request.new_v3_config=[pscustomobject]@{preinvoke_epoch_id=('V3CAS-AUDIT-'+('a'*32));preinvoke_intent_id='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';
  preinvoke_request_sha256=('a'*64);preinvoke_source_sha256=('b'*64);preinvoke_fence_sha256=('c'*64);preinvoke_inhibit_receipt_sha256=('d'*64)}
 $script:plan.cas_request=[pscustomobject]$request
 $script:receipt=@{state='SEALED_INTENT_INHIBIT_STOP_CONFIRMED'}
 foreach($key in $request.new_v3_config.PSObject.Properties.Name){$script:receipt[$key]=$request.new_v3_config.$key}
 $script:sqlCalls=@()
 function Invoke-V3ReleasePg {
  param($Sql,$Password,$Ca,$Actor)
  $script:sqlCalls+=@{sql=$Sql;actor=$Actor}
  if($script:sqlCalls.Count -eq 1){return '2026-11-06T12:00:00Z'}
  return ('{"ok":true,"kind":"V3_EXPERIMENTAL_PAPER_ATOMIC_CAS_V1","successor_series_id":"'+$script:plan.series_id+'"}')
 }
 $pw=ConvertTo-SecureString 'OFFLINE-NOT-A-CREDENTIAL' -AsPlainText -Force
 $res=Invoke-V3OneTimePaperRelease -Mode PaperCas -PostgresPassword $pw @common
 Need ($script:sqlCalls.Count -eq 2 -and $script:sqlCalls[0].sql.Contains('append_dispatch_unknown_v1') -and
  $script:sqlCalls[1].sql.Contains('rotate_v2r4_to_v3_experimental_paper') -and
  $script:sqlCalls[1].sql.Contains('statement_timeout')) 'CAS_COMMIT_ORDER_OR_DEADLINE'
 RejectExistingAttempt {Invoke-V3OneTimePaperRelease -Mode PaperCas -PostgresPassword $pw @common}
 Need ($script:sqlCalls.Count -eq 2) 'CAS_REPLAY_DISPATCHED'
 $script:receipt=@{kind='V3_PAPER_RELEASE_EPOCH_READER_V1';state='CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE';successor_series_id=$script:plan.series_id;
  repo_sha=$script:plan.repo_sha;bundle_sha256=$script:plan.bundle_sha256;strategy_sha256=$script:plan.strategy_sha256}
 foreach($key in $request.new_v3_config.PSObject.Properties.Name){$script:receipt[$key]=$request.new_v3_config.$key}
 $nativeLauncher=Join-Path $root 'paper_evaluator\v3_paper_minipc_native_launcher_v1.py'
 $script:nativeArguments=(Get-V3PaperNativeActionPrefix $root)+' --runtime-spec "pinned.json"'
 Need ($script:nativeArguments.StartsWith('-I -B ',[StringComparison]::Ordinal)) 'PREPARED_NATIVE_PREFIX_DRIFT'
 function Get-ScheduledTask {
  param($TaskName)
  if(-not $TaskName){return $script:otherWriters}
  return @{State='Disabled';Actions=@($script:nativeAction)}
 }
 function Enable-ScheduledTask {$script:effects+='enable'}
 function Start-ScheduledTask {$script:effects+='start'}
 $script:effects=@()
 $script:otherWriters=@()
 $common.RuntimeSpecJson='runtime.json'
 $script:runtimeSpec=@{kind='V3_NATIVE_REPEATED_PAPER_RUNTIME_SPEC_V1';paper_plan='plan.json';release_packet='proof.json'}
 $script:plan.runtime_bootstrap=@{approval_json='runtime-approval.json';approval_cms='runtime-approval.cms';
  admission_json='admission.json';host_receipt='cas-reader.json';host_cms='cas-reader.cms'}
 $common.ExpectedAuthorityAdmissionSha256=Get-V3ReleaseSha256 ([byte[]](123,125))
 $script:nativeAction=@{Execute='python.exe';WorkingDirectory=$root;Arguments=$script:nativeArguments}
 $runtimeBindings=$script:authorization.claims.bindings.Clone()
 $runtimeBindings.host_receipt_sha256=$common.ExpectedAuthorityAdmissionSha256
 $runtimeBindings.start_authority=@{native_task_action_sha256=(Get-V3PaperTaskActionSha256 $script:nativeAction);
  native_task_launcher_file_sha256=('e'*64)}
 $script:runtime=@{claims=@{release_id='test';scope='V3_PAPER_RUNTIME_REPEATED';bindings=$runtimeBindings};approval_sha256=('9'*64);
  not_before=[datetimeoffset]::UtcNow.AddMinutes(-1);expires_at=[datetimeoffset]::UtcNow.AddMinutes(5)}
 function Get-V3PaperNativeActionArguments {return $reviewedArguments}
 $reviewedArguments=$script:nativeArguments
 foreach($drift in @((' '+$reviewedArguments),
                    ($reviewedArguments -replace '--released-one-shot','--released-one-shot-extra'),
                    ($reviewedArguments.Replace($nativeLauncher,(Join-Path $root 'other.py'))))){
  $script:nativeAction.Arguments=$drift
  Reject {Invoke-V3OneTimePaperRelease -Mode PaperActivate @common} 'REVIEWED_DISABLED_NATIVE_ACTION_REQUIRED'
 }
 Need ($script:effects.Count -eq 0) 'DRIFTED_ACTIVATION_MUTATED_TASKS'
 $script:nativeAction.Arguments=$reviewedArguments
 $script:receipt.preinvoke_request_sha256='f'*64
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperActivate @common} 'ACTIVATION_REQUEST_DRIFT'
 Need ($script:effects.Count -eq 0) 'DRIFTED_CAS_RECEIPT_MUTATED_TASKS'
 $script:receipt.preinvoke_request_sha256=$request.new_v3_config.preinvoke_request_sha256
 $expires=$script:runtime.expires_at
 $script:runtime.expires_at=[datetimeoffset]::UtcNow.AddSeconds(-1)
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperActivate @common} 'APPROVAL_EXPIRED'
 $script:runtime.expires_at=$expires
 function Get-V3PaperRepeatedStart {}
 $script:runtime.claims.bindings.host_receipt_sha256='0'*64
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperActivate @common} 'START_BYTES_HOLD'
 $script:runtime.claims.bindings.host_receipt_sha256=$common.ExpectedAuthorityAdmissionSha256
 $script:otherWriters=@(@{TaskName='CryptoMiniPC-V3PaperOtherWriter';TaskPath='\';State='Ready'})
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperActivate @common} 'COMPETING_NATIVE_WRITER_HOLD'
 $script:otherWriters=@()
 Need ($script:effects.Count -eq 0) 'INVALID_RUNTIME_MUTATED_TASKS'
 function Get-ScheduledTask {
  param($TaskName)
  if(-not $TaskName){return $script:otherWriters}
  return @{State='Running';Actions=@($script:nativeAction)}
 }
 function Assert-V3PaperFence {return @{phase='QUIESCED'}}
 $healthContext=@{authorization=$script:authorization;plan=$script:plan}
 Need ($null -eq (Get-V3PaperRepeatedHealth $healthContext $script:runtime $script:nativeAction ([datetimeoffset]::UtcNow))) 'MISSING_HEARTBEAT_ACCEPTED'
 function Get-ScheduledTask {
  param($TaskName)
  if(-not $TaskName){return $script:otherWriters}
  return @{State='Disabled';Actions=@($script:nativeAction)}
 }
 function Get-V3PaperRepeatedHealth {return @{kind='V3_PAPER_ORIGINALHOST_RUNTIME_READBACK_V1';paper_operational_claimed=$false}}
 $res=Invoke-V3OneTimePaperRelease -Mode PaperActivate @common
 Need (($script:effects -join ',') -ceq 'fence,enable,start') 'ACTIVATION_ORDER'
 Need ($res.paper_operational_claimed -eq $false) 'FALSE_RUNTIME_ACK'
 RejectExistingAttempt {Invoke-V3OneTimePaperRelease -Mode PaperActivate @common}
 Need ($script:effects.Count -eq 3) 'DUPLICATE_ACTIVATION'
 $pw.Dispose()
 # Separate disposable recovery fixture for expiry after Prepare but before STOP.
 Remove-Item (Join-Path $tmp 'run.stop.attempted.json'),(Join-Path $tmp 'run.cas.attempted.json')
 function Assert-V3PaperFence {return @{phase='ARMED'}}
 function Get-ScheduledTask {
  param($TaskName)
  if($TaskName -ceq 'CryptoMiniPC-V3PaperSingleWriter'){return @{State='Disabled'}}
  return @{State='Running'}
 }
 $script:effects=@()
 $script:receipt=@{state='UNKNOWN'}
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperRollback @common} 'TERMINAL_ABORT_REQUIRED'
 Need ([IO.File]::Exists((Join-Path $tmp 'fence.json'))) 'PRESTOP_FENCE_ARCHIVED_WITHOUT_TERMINAL_RECEIPT'
 $script:receipt.state='PRECAS_ABORT_SEALED_OLD_ONLY_ZERO_ATTEMPTS'
 $res=Invoke-V3OneTimePaperRelease -Mode PaperRollback @common
 Need ($res.kind -ceq 'V3_PAPER_PRESTOP_EXPIRED_FENCE_ARCHIVED' -and $script:effects.Count -eq 0 -and
  [IO.File]::Exists((Join-Path $tmp 'fence.json.test.rollback'))) 'PRESTOP_ARCHIVE_REARMED_OR_LOST_FENCE'
 # Fault after the first task restart must preserve the original fence and
 # create-new attempt latch. Never reopen automatically after a partial restore.
 Remove-Item (Join-Path $tmp 'run.rollback.attempted.json'),(Join-Path $tmp 'fence.json.test.rollback')
 [IO.File]::WriteAllBytes((Join-Path $tmp 'fence.json'),[byte[]](123,125))
 Write-V3PaperReceipt (Join-Path $tmp 'run.stop.attempted.json') @{state='TEST'}
 function Assert-V3PaperFence {return @{phase='QUIESCED'}}
 function Get-ScheduledTask {return @{State='Disabled'}}
 function Start-ScheduledTask {throw 'SIMULATED_RESTORE_START_FAILURE'}
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperRollback @common} 'SIMULATED_RESTORE_START_FAILURE'
 Need ([IO.File]::Exists((Join-Path $tmp 'fence.json'))) 'FAILED_RESTORE_REMOVED_FENCE'
 Need ([IO.File]::Exists((Join-Path $tmp 'run.rollback.attempted.json'))) 'FAILED_RESTORE_ATTEMPT_LOST'
 RejectExistingAttempt {Invoke-V3OneTimePaperRelease -Mode PaperRollback @common}
 Remove-Item (Join-Path $tmp 'run.rollback.attempted.json')
 function Start-ScheduledTask {$script:effects+='restore-start'}
 function Wait-V3PaperOriginalIntakeRestore {
  Need ([IO.File]::Exists((Join-Path $tmp 'fence.json'))) 'FENCE_REMOVED_BEFORE_WORKER_ACK'
  throw 'SIMULATED_MISSING_RESTORE_HEARTBEAT'
 }
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperRollback @common} 'SIMULATED_MISSING_RESTORE_HEARTBEAT'
 Need ([IO.File]::Exists((Join-Path $tmp 'fence.json'))) 'STALE_HEARTBEAT_REMOVED_FENCE'
 Remove-Item (Join-Path $tmp 'run.rollback.attempted.json')
 function Wait-V3PaperOriginalIntakeRestore {
  Need ([IO.File]::Exists((Join-Path $tmp 'fence.json'))) 'FENCE_REMOVED_BEFORE_WORKER_ACK'
  $script:effects+='two-original-heartbeats'
 }
 $res=Invoke-V3OneTimePaperRelease -Mode PaperRollback @common
 Need ($res.kind -ceq 'V3_PAPER_PRECAS_RESTORE_REQUESTED_AFTERCARE_ACK_PENDING' -and
  [IO.File]::Exists((Join-Path $tmp 'fence.json.test.rollback'))) 'CONFIRMED_WORKERS_NOT_ARCHIVED'
 Write-Output 'V3_PAPER_RELEASE_OFFLINE_CMS_SQL_LATCH_RESUME_ROLLBACK_PASS'
}finally{Remove-Item $tmp -Recurse -Force;$cert.Dispose();$rsa.Dispose()}

# R7 aftercare restart classification: offline, no Task, Cloud or host mutation.
& {
 $now=[datetimeoffset]::Parse('2026-12-01T07:45:00Z')
 $series='PAPER-V3-20261124T140152Z'
 function R7Role([string]$name,[string]$mode,[int]$startAge,[bool]$fresh=$true,[string]$state='Running'){
  [pscustomobject]@{task_name=$name;state=$state;principal_is_system=$true;action_count=1;
   multiple_instances='IgnoreNew';native_scheduler_xml_status='READ';action_sha256=('a'*64);
   documented_script_basename_hint_matches=$true;paper_task_mode=$mode;
   last_run_utc=$now.AddSeconds(-$startAge).ToString('o');heartbeat_status='HEALTHY';
   heartbeat_fresh_for_role=$fresh}
 }
 function R7Life([int]$age){
  [pscustomobject]@{schema_version=1;kind='V2R4_PAPER_LIFECYCLE_HEARTBEAT_V1';status='HEALTHY';
   paper_only=$true;order_api=$false;real_money_actions=$false;checked_at_utc=$now.AddSeconds(-$age).ToString('o');
   errors=@();ran=@('paper_followup.py','paper_position_tracker.py','recheck_reconciliation')}
 }
 function R7Sync([int]$age){
  [pscustomobject]@{schema_version=1;kind='V2R4_PAPER_CLOUD_SYNC_HEARTBEAT_V1';status='HEALTHY';
   paper_only=$true;order_api=$false;real_money_actions=$false;checked_at_utc=$now.AddSeconds(-$age).ToString('o');
   mode='CLOSED_ORIGINAL_AFTERCARE';series_id='PAPER-V2R4-20261009T110135Z';successor_series_id=$series}
 }
 $l=R7Role 'CryptoMiniPC-V2R4PaperLifecycle' 'lifecycle' 92 $false 'Ready'
 $c=R7Role 'CryptoMiniPC-V2R4PaperCloudSync' 'UNREAD' 210
 $observed=[pscustomobject]@{physical_v2r4_paper_task_readback=@($l,$c)}
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 125) (R7Sync 40) $series $now
 Need ($d.lifecycle -ceq 'RESTART_WAIT' -and $d.cloudsync -ceq 'READY') 'R7_LIFECYCLE_RESTART_NOT_ISOLATED'
 Need (Test-V3PaperIsolatedHistoricalRestart $d) 'R7_EXISTING_HISTORICAL_RESTART_BLOCKS_WRITER'
 $l.state='Running';$l.heartbeat_fresh_for_role=$true
 $c.last_run_utc=$now.AddSeconds(-45).ToString('o');$c.heartbeat_fresh_for_role=$false
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 10) (R7Sync 60) $series $now
 Need ($d.lifecycle -ceq 'READY' -and $d.cloudsync -ceq 'RESTART_WAIT') 'R7_STAGGERED_CLOUDSYNC_RESTART_NOT_ISOLATED'
 Need (Test-V3PaperIsolatedHistoricalRestart $d) 'R7_CLOSED_RELAY_RESTART_BLOCKS_WRITER'
 $c.heartbeat_fresh_for_role=$true
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 10) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'READY' -and $d.cloudsync -ceq 'READY') 'R7_FRESH_AFTERCARE_NOT_RECOGNIZED'
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 10) (R7Sync 20) $series $now ($now.AddSeconds(-5))
 Need ($d.lifecycle -ceq 'TIME_HOLD' -and $d.cloudsync -ceq 'TIME_HOLD') 'R7_PRE_FAILURE_HEARTBEAT_NOT_RECOVERY_PROOF'
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 10) (R7Sync 20) $series $now ($now.AddSeconds(-25))
 Need ($d.lifecycle -ceq 'READY' -and $d.cloudsync -ceq 'READY') 'R7_POST_FAILURE_FRESH_HEARTBEATS_NOT_RECOGNIZED'
 # Previous execution heartbeat is not current, even if its age is below 180 seconds.
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 125) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'RESTART_WAIT') 'R7_PRE_RESTART_HEARTBEAT_TREATED_AS_CURRENT'
 $l.heartbeat_fresh_for_role=$false
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 400) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'RESTART_WAIT') 'R7_RECENT_RESTART_WITH_OLDER_VALID_HEARTBEAT_NOT_WAITED'
 $l.last_run_utc=$now.AddSeconds(-181).ToString('o');$l.heartbeat_fresh_for_role=$false
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 200) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'RESTART_EVIDENCE_EXPIRED') 'R7_UNBOUNDED_RESTART_ACCEPTED'
 Need (Test-V3PaperIsolatedHistoricalRestart $d) 'R7_HISTORICAL_RESTART_TIMEOUT_BLOCKS_WRITER'
 foreach($blocked in @('UNKNOWN','IDENTITY_HOLD','TASK_STATE_HOLD','HEARTBEAT_HOLD','TIME_HOLD')){
  Need (-not (Test-V3PaperIsolatedHistoricalRestart ([pscustomobject]@{lifecycle='RESTART_WAIT';cloudsync=$blocked}))) ('R7_UNSAFE_OTHER_ROLE_ACCEPTED_'+$blocked)
 }
 Need (-not (Test-V3PaperIsolatedHistoricalRestart ([pscustomobject]@{lifecycle='READY';cloudsync='READY'}))) 'R7_NO_RESTART_NOT_EXCEPTION'
 Need (Test-V3PaperIsolatedHistoricalRestart ([pscustomobject]@{lifecycle='HEARTBEAT_WAIT';cloudsync='READY'})) 'V5_VALID_HISTORICAL_WAIT_ISOLATION'
 Need (Test-V3PaperIsolatedHistoricalRestart ([pscustomobject]@{lifecycle='HISTORICAL_DELAY';cloudsync='READY'})) 'V5_PR898_HISTORICAL_DELAY_ISOLATION'
 Need (-not (Test-V3PaperIsolatedHistoricalRestart ([pscustomobject]@{lifecycle='HISTORICAL_DELAY';cloudsync='IDENTITY_HOLD'}))) 'V5_PR898_IDENTITY_HOLD_NOT_ISOLATED'
 $l.last_run_utc=$now.AddSeconds(-900).ToString('o')
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 200) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'HISTORICAL_DELAY') 'R7_HISTORICAL_CURRENT_EXECUTION_CLASSIFICATION_LOST'
 $l.last_run_utc=$now.AddSeconds(-92).ToString('o')
 $life=R7Life 10
 $d=Get-V3PaperAftercareRestartDiagnostic $observed $life (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'HEARTBEAT_WAIT' -and $d.cloudsync -ceq 'READY') 'R7_REFRESH_SNAPSHOT_NOT_RECHECKED'
 $life.status='DEGRADED';$life.errors=@('paper_followup.py:TimeoutExpired');$life.ran=@('paper_position_tracker.py','recheck_reconciliation')
 $d=Get-V3PaperAftercareRestartDiagnostic $observed $life (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'HEARTBEAT_WAIT') 'R7_VALID_DEGRADED_LIFECYCLE_NOT_RECHECKED'
 $life.order_api=$true
 $d=Get-V3PaperAftercareRestartDiagnostic $observed $life (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'HEARTBEAT_HOLD') 'R7_UNSAFE_DEGRADED_LIFECYCLE_RETRY'
 foreach($bad in @('principal','xml','mode','disabled','missing','orders','series','future','old')){
  $l=R7Role 'CryptoMiniPC-V2R4PaperLifecycle' 'lifecycle' 92 $false 'Ready'
  $c=R7Role 'CryptoMiniPC-V2R4PaperCloudSync' 'UNREAD' 210
  $observed.physical_v2r4_paper_task_readback=@($l,$c)
  $life=R7Life 125;$sync=R7Sync 40
  switch($bad){
   principal{$l.principal_is_system=$false}
   xml{$l.native_scheduler_xml_status='UNREAD'}
   mode{$l.paper_task_mode='candidates'}
   disabled{$l.state='Disabled'}
   missing{$life=$null}
   orders{$life.order_api=$true}
   series{$sync.successor_series_id='PAPER-V3-20990101T000000Z'}
   future{$l.last_run_utc=$now.AddSeconds(1).ToString('o')}
   old{$life.checked_at_utc=$now.AddSeconds(-400).ToString('o');$l.last_run_utc=$now.AddSeconds(-181).ToString('o')}
  }
  $d=Get-V3PaperAftercareRestartDiagnostic $observed $life $sync $series $now
  Need ($d.lifecycle -cnotin @('READY','RESTART_WAIT','HISTORICAL_DELAY') -or
        $d.cloudsync -cnotin @('READY','RESTART_WAIT','HISTORICAL_DELAY')) ('R7_UNKNOWN_OR_SECURITY_FAILURE_CLASSIFIED_TRANSIENT_'+$bad)
 }
 $release=(Get-Command Invoke-V3OneTimePaperRelease).ScriptBlock.ToString()
 Need ($release.Contains('-ObserveAftercareRestart:$repeated') -and
       $release.Contains('-not $RequireFreshAftercare') -and
       $release.Contains('V3_NATIVE_AFTERCARE_DIAGNOSTIC_V1') -and
       $release.Contains('Assert-V3PaperFence $ctx')) 'R7_RECOVERY_FULL_GUARD_SEAM_MISSING'
  Need ($release.Contains('-SkipHistoricalAftercare:$continuousPaper') -and
        $release.Contains('if(-not $continuousPaper -and -not $aftercareReady)') -and
        $release.Contains('$live.old_lifecycle_task_running=$null') -and
        -not $release.Contains('$live.historical_aftercare_restart=$aftercareDiagnostic')) 'V5_CONTINUOUS_AFTERCARE_INDEPENDENCE_MISSING'
  $readiness=Get-Content -LiteralPath (Join-Path $root 'tools/check-minipc-v3-physical-writer-readiness.ps1') -Raw
  Need ($readiness.IndexOf('if($SkipHistoricalAftercare -and $name -in') -ge 0 -and
        $readiness.IndexOf('if($SkipHistoricalAftercare -and $name -in') -lt $readiness.IndexOf('$oldTask=Get-ScheduledTask -TaskName $name')) 'V5_CONTINUOUS_READER_HISTORICAL_CONTACT'
  & {
   # No task/heartbeat access for missing historical roles, but the live
   # Writer and fenced intake task identities remain mandatory.
   $ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $root 'tools/v3-one-time-paper-release.ps1'),[ref]$null,[ref]$null)
   $pins=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq 'Assert-V3PaperTaskPins'},$false)
   . ([scriptblock]::Create($pins.Extent.Text))
   $seen=[Collections.Generic.List[string]]::new()
   $broken=[pscustomobject]@{writer=$false}
   function Get-ScheduledTask($TaskName,$TaskPath,$ErrorAction){
    $seen.Add([string]$TaskName)
    if($TaskName -cin @('CryptoMiniPC-V2R4PaperLifecycle','CryptoMiniPC-V2R4PaperCloudSync')){throw 'HISTORICAL_TASK_UNAVAILABLE'}
    [pscustomobject]@{Actions=@(1);Principal=[pscustomobject]@{UserId=if($broken.writer -and $TaskName -ceq 'CryptoMiniPC-V3PaperSingleWriter'){'Wrong'}else{'SYSTEM'}};
      Settings=[pscustomobject]@{MultipleInstances='IgnoreNew'};State='Disabled'}
   }
   function Export-ScheduledTask($TaskName,$TaskPath){'<Task/>'}
   function Read-V3ReleaseLocalBytes($Path,$Limit){return ,([Text.Encoding]::UTF8.GetBytes('<Task/>'))}
   $pin=Get-V3ReleaseSha256 ([Text.Encoding]::UTF8.GetBytes('<Task/>'))
   $tasks=@('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait','CryptoMiniPC-V2R4PaperLifecycle',
     'CryptoMiniPC-V2R4PaperCloudSync','CryptoMiniPC-V3PaperSingleWriter') | ForEach-Object {
      [pscustomobject]@{name=$_;xml_path='ignored';xml_sha256=$pin}
     }
   $plan=[pscustomobject]@{tasks=@($tasks)}
   Assert-V3PaperTaskPins $plan -AllowDisabledIntake -AllowRunningWriter -SkipHistoricalAftercare
   Need ($seen.Count -eq 3) ('CONTINUOUS_HISTORICAL_TASK_CONTACT_'+$seen.Count+'_'+($seen -join '|'))
   $broken.writer=$true
   Reject {Assert-V3PaperTaskPins $plan -AllowDisabledIntake -AllowRunningWriter -SkipHistoricalAftercare} 'V3_PAPER_NATIVE_TASK_SCOPE_HOLD'
   $broken.writer=$false
   Reject {Assert-V3PaperTaskPins $plan -AllowDisabledIntake -AllowRunningWriter} 'HISTORICAL_TASK_UNAVAILABLE'
  }
 Write-Output 'V3_R7_AFTERCARE_RESTART_CLASSIFICATION_OFFLINE_PASS'
}

# Routine chain tests load just the two new functions, never the entrypoint.
# No live task, credential, Cloud connection or signed authority is exercised.
& {
 $tokens=$null;$errors=$null
 $ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $root 'tools/v3-one-time-release.ps1'),[ref]$tokens,[ref]$errors)
 Need ($errors.Count -eq 0) 'CHAIN_PARSE_FAILURE'
 foreach($name in @('Get-V3PaperSignedChainPhases','Invoke-V3PaperSignedPhaseChain')){
  $definition=@($ast.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq $name},$true))
  Need ($definition.Count -eq 1) 'CHAIN_FUNCTION_NOT_UNIQUE'
  . ([scriptblock]::Create($definition[0].Extent.Text))
 }
 $commit='a'*40
 $release='V3-ONETIME-'+('b'*32)
 $series='PAPER-V3-20261124T140152Z'
 $modes=@('PaperSameSeriesStop','PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperActivate')
 $p=[pscustomobject]@{kind='V3_PAPER_SIGNED_PHASE_CHAIN_V1';release_commit=$commit;release_id=$release;series_id=$series;phases=@()}
 foreach($mode in $modes){
  $prefix='C:\Users\ADMIN\Trading\State\fixture-'+$mode
  $spec=if($mode -cin @('PaperSameSeriesPrepareStart','PaperActivate')){$prefix+'.spec.json'}else{''}
  $p.phases+= [pscustomobject]@{mode=$mode;plan_json=$prefix+'.plan.json';runtime_spec_json=$spec;
   approval_json=$prefix+'.approval.json';approval_cms=$prefix+'.approval.cms';
   reader_json=$prefix+'.reader.json';reader_cms=$prefix+'.reader.cms';ready_json=$prefix+'.ready.json'}
 }
 if($env:OS -ceq 'Windows_NT'){
  Need (@(Get-V3PaperSignedChainPhases $p $commit).Count -eq 4) 'CHAIN_FULL_SEQUENCE_REJECTED'
  $all=$p.phases;$p.phases=@($all[1],$all[2],$all[3])
  Need (@(Get-V3PaperSignedChainPhases $p $commit).Count -eq 3) 'CHAIN_SUFFIX_REJECTED'
  $p.phases=@($all[1],$all[3])
  Reject {Get-V3PaperSignedChainPhases $p $commit} 'V3_CHAIN_PHASE_ORDER_OR_FIELDS_HOLD'
  $p.phases=$all
  $saved=$all[3].approval_json;$all[3].approval_json='C:\Users\ADMIN\Trading\..\outside.json'
  Reject {Get-V3PaperSignedChainPhases $p $commit} 'V3_CHAIN_LOCAL_PATH_HOLD'
  $all[3].approval_json=$saved
  $saved=$all[3].ready_json;$all[3].ready_json=$all[2].ready_json
  Reject {Get-V3PaperSignedChainPhases $p $commit} 'V3_CHAIN_READY_ALIAS_HOLD'
  $all[3].ready_json=$saved
 }else{
  $p.phases=@($p.phases[0],$p.phases[3])
  Reject {Get-V3PaperSignedChainPhases $p $commit} 'V3_CHAIN_PHASE_ORDER_OR_FIELDS_HOLD'
 }
 # Exercise actual sequencing with local disposable files and a mocked
 # already-existing native operator. These fixtures convey no authority.
 & {
  $dir=Join-Path ([IO.Path]::GetTempPath()) ('v3-chain-test-'+[guid]::NewGuid().ToString('N'))
  $null=New-Item -ItemType Directory -Path $dir
  try{
   $scopes=@('V3_PAPER_SAME_SERIES_STOP','V3_PAPER_SAME_SERIES_REBIND','V3_PAPER_SAME_SERIES_PREPARE_START','V3_PAPER_ACTIVATE')
   $rows=@()
   for($i=0;$i -lt $modes.Count;$i++){
    $prefix=Join-Path $dir ([string]$i)
    $row=[pscustomobject]@{mode=$modes[$i];plan_json=$prefix+'.plan.json';runtime_spec_json='';
     approval_json=$prefix+'.approval.json';approval_cms=$prefix+'.approval.cms';
     reader_json=$prefix+'.reader.json';reader_cms=$prefix+'.reader.cms';ready_json=$prefix+'.ready.json'}
    if($i -ge 2){$row.runtime_spec_json=$prefix+'.spec.json';[IO.File]::WriteAllText($row.runtime_spec_json,'{}')}
    foreach($name in @('approval_cms','reader_json','reader_cms')){[IO.File]::WriteAllText($row.$name,'{}')}
    [IO.File]::WriteAllText($row.plan_json,(@{repo_sha=$commit;series_id=$series}|ConvertTo-Json -Compress))
    [IO.File]::WriteAllText($row.approval_json,(@{release_id=$release;release_commit=$commit;scope=$scopes[$i]}|ConvertTo-Json -Compress))
    [IO.File]::WriteAllText($row.ready_json,(@{release_id=$release}|ConvertTo-Json -Compress))
    $rows+=$row
   }
   function Get-V3PaperSignedChainPhases($Plan,[string]$Commit){return $rows}
   $fixture=@{calls=@();fail='';badResult='';deferred=$false}
   function Invoke-V3OneTimePaperRelease {
    param($Mode,$PackageRoot,$ExpectedReleaseCommit,$AuthorityAdmissionJson,$ExpectedAuthorityAdmissionSha256,
     $PaperPlanJson,$RuntimeSpecJson,$ApprovalJson,$ApprovalCms,$HostReceiptJson,$HostReceiptCms,$PostgresPassword,$CaFile)
    $fixture.calls+= $Mode
    if($Mode -ceq $fixture.fail){throw 'FIXTURE_NATIVE_ERROR'}
    if($Mode -ceq $fixture.badResult){return @{kind='WRONG_KIND'}}
    switch($Mode){
     'PaperSameSeriesStop'{return @{kind='V3_SAME_SERIES_STOP_RETURNED';writer_started=$false;cloud_cas_performed=$false}}
     'PaperSameSeriesRebind'{return @{kind='V3_SAME_SERIES_CAS_RETURNED_INDEPENDENT_READER_REQUIRED';writer_started=$false;retry_authorized=$false}}
     'PaperSameSeriesPrepareStart'{return @{kind='V3_SAME_SERIES_DISABLED_START_PREPARED_V1';writer_started=$false}}
     'PaperActivate'{
      $out=@{kind='V3_PAPER_ORIGINALHOST_RUNTIME_READBACK_V1';release_commit=$commit;series_id=$series;writer_pid=123;paper_operational_claimed=$false}
      if($fixture.deferred){$out.writer_status='DEGRADED_SCANNER_INPUT';$out.operating_level=3}
      return $out
     }
    }
    throw 'FIXTURE_UNEXPECTED_PHASE'
   }
   $result=Invoke-V3PaperSignedPhaseChain $p $commit $root 'fixture' ('c'*64) $null '' 1
   Need (($fixture.calls -join '|') -ceq ($modes -join '|')) 'CHAIN_DISPATCH_ORDER'
   Need ($result.completed_phases.Count -eq 4 -and -not $result.paper_operational_claimed -and -not $result.retry_authorized) 'CHAIN_HEALTH_NOT_CLOUD_ACK'
   $fixture.calls=@();$fixture.deferred=$true
   $restricted=Invoke-V3PaperSignedPhaseChain $p $commit $root 'fixture' ('c'*64) $null '' 1
   Need (($fixture.calls -join '|') -ceq ($modes -join '|')) 'CHAIN_RESTRICTED_START_REPLAY'
   Need ($restricted.completed_phases.Count -eq 4 -and $restricted.native_start_readback.operating_level -eq 3 -and
    $restricted.native_start_readback.writer_status -ceq 'DEGRADED_SCANNER_INPUT' -and -not $restricted.paper_operational_claimed -and
    -not $restricted.retry_authorized) 'CHAIN_RESTRICTED_START_MISCLASSIFIED'
   $fixture.deferred=$false
   $coordinator=@{received=@();published=@()}
   function Receive-V3RoutinePhase($C,$Row){$C.received+= [string]$Row.mode}
   function Publish-V3RoutineOriginalReceipt($C,[string]$Mode,$Result){$C.published+= $Mode}
   function Publish-V3RoutineOperationObservation($C,$Result,$Timings){Need ($Timings.Count -eq 4) 'ROUTINE_PHASE_TIMING_COUNT';return [pscustomobject]@{paper_operational_claimed=$false}}
   $fixture.calls=@()
   $null=Invoke-V3PaperSignedPhaseChain $p $commit $root 'fixture' ('c'*64) $null '' 1 -Coordinator $coordinator
   Need (($coordinator.received -join '|') -ceq ($modes -join '|') -and
    ($coordinator.published -join '|') -ceq ($modes -join '|')) 'ROUTINE_HANDOFF_NOT_ALL_PHASES'
   $coordinator.received=@();$coordinator.published=@()
   $fixture.calls=@();$fixture.fail='PaperSameSeriesRebind'
   Reject {Invoke-V3PaperSignedPhaseChain $p $commit $root 'fixture' ('c'*64) $null '' 1 -Coordinator $coordinator} 'V3_CHAIN_HOLD_NO_RETRY PaperSameSeriesRebind'
   Need (($coordinator.received -join '|') -ceq 'PaperSameSeriesStop|PaperSameSeriesRebind' -and
    ($coordinator.published -join '|') -ceq 'PaperSameSeriesStop') 'ROUTINE_HANDOFF_PUBLISHED_UNKNOWN_EFFECT'
   $fixture.calls=@();$fixture.fail='PaperSameSeriesRebind'
   Reject {Invoke-V3PaperSignedPhaseChain $p $commit $root 'fixture' ('c'*64) $null '' 1} 'V3_CHAIN_HOLD_NO_RETRY PaperSameSeriesRebind'
   Need (($fixture.calls -join '|') -ceq 'PaperSameSeriesStop|PaperSameSeriesRebind') 'CHAIN_DISPATCHED_AFTER_FAILURE'
   $fixture.calls=@();$fixture.fail='';$fixture.badResult='PaperSameSeriesPrepareStart'
   Reject {Invoke-V3PaperSignedPhaseChain $p $commit $root 'fixture' ('c'*64) $null '' 1} 'V3_CHAIN_NATIVE_RESULT_HOLD'
   Need ($fixture.calls.Count -eq 3) 'CHAIN_ACTIVATED_AFTER_BAD_PREPARE'
   $fixture.calls=@();$fixture.badResult=''
   [IO.File]::WriteAllText($rows[1].approval_json,(@{release_id=('V3-ONETIME-'+('d'*32));release_commit=$commit;scope=$scopes[1]}|ConvertTo-Json -Compress))
   Reject {Invoke-V3PaperSignedPhaseChain $p $commit $root 'fixture' ('c'*64) $null '' 1} 'V3_CHAIN_APPROVAL_IDENTITY_HOLD'
   Need ($fixture.calls.Count -eq 1) 'CHAIN_DISPATCHED_WRONG_RELEASE'
   [IO.File]::WriteAllText($rows[1].approval_json,(@{release_id=$release;release_commit=$commit;scope=$scopes[1]}|ConvertTo-Json -Compress))
   $fixture.calls=@()
   [IO.File]::WriteAllText($rows[1].plan_json,(@{repo_sha=$commit;series_id='PAPER-V3-20261125T140152Z'}|ConvertTo-Json -Compress))
   Reject {Invoke-V3PaperSignedPhaseChain $p $commit $root 'fixture' ('c'*64) $null '' 1} 'V3_CHAIN_PHASE_PLAN_IDENTITY_HOLD'
   Need ($fixture.calls.Count -eq 1) 'CHAIN_DISPATCHED_WRONG_SERIES'
   $fixture.calls=@()
   Remove-Item -LiteralPath $rows[0].ready_json
   Reject {Invoke-V3PaperSignedPhaseChain $p $commit $root 'fixture' ('c'*64) $null '' 1} 'V3_CHAIN_INPUT_NOT_READY'
   Need ($fixture.calls.Count -eq 0) 'CHAIN_DISPATCHED_WITHOUT_READY_INPUT'
  }finally{Remove-Item -LiteralPath $dir -Recurse -Force}
 }
 Write-Output 'V3_PAPER_SIGNED_PHASE_CHAIN_OFFLINE_PASS'
}


# Routine restart is deliberately distinct from failed activation recovery.
# Load the actual source guards only; no task, CMS signer or Cloud is invoked.
& {
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $t=$null;$e=$null
 $ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $root 'tools/v3-one-time-release.ps1'),[ref]$t,[ref]$e)
 Need ($e.Count -eq 0) 'ROUTINE_RESTART_PARSE_FAILURE'
 foreach($name in @('Get-V3PaperRoutineTaskInputs','Assert-V3PaperRoutinePriorHealth','Get-V3PaperAutomaticExitClass','Test-V3PaperAutomaticStopPending','Get-V3PaperIdleRecoveryStopRequest','Assert-V3PaperAutomaticTransitionComplete')){
  $definition=@($ast.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq $name},$true))
  Need ($definition.Count -eq 1) 'ROUTINE_RESTART_FUNCTION_NOT_UNIQUE'
  . ([scriptblock]::Create($definition[0].Extent.Text))
 }
 $commit='a'*40
 $bundle='b'*64
 $strategy='c'*64
 $approval='d'*64
 $series='PAPER-V3-20261124T140152Z'
 $now=[datetimeoffset]::UtcNow
 $ctx=[pscustomobject]@{commit=$commit;plan=[pscustomobject]@{series_id=$series;repo_sha=$commit;bundle_sha256=$bundle;strategy_sha256=$strategy};
  authorization=[pscustomobject]@{not_before=$now.AddDays(-2);approval_sha256=$approval}}
 $info=[pscustomobject]@{LastTaskResult=0;LastRunTime=$now.AddDays(-1)}
 $hb=[pscustomobject]@{kind='V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1';status='HEALTHY';operating_level=2;cycle_status='FOLLOWUP_DEFERRED_MODEL_NOT_FINAL';runtime_scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';series_id=$series;
  release_repo_sha=$commit;runtime_bundle_sha256=$bundle;strategy_sha256=$strategy;runtime_approval_sha256=$approval;
  checked_at_utc=$now.AddHours(-2).ToString('o');expires_at_utc=$null;pid=123;paper_only=$true;orders=$false;real_money_actions=$false}
 Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now
 # A signed idle task is recoverable irrespective of exit code.
 Need ((Get-V3PaperAutomaticExitClass $hb $info $ctx $now $null $null) -ceq 'UNEXPECTED_NATIVE_PROCESS_EXIT') 'AUTO_ZERO_EXIT_NOT_STOP_PROOF'
 $info.LastTaskResult=3221225477L
 Need ((Get-V3PaperAutomaticExitClass $hb $info $ctx $now $null $null) -ceq 'UNEXPECTED_NATIVE_PROCESS_EXIT') 'AUTO_NATIVE_CRASH'
 $info.LastTaskResult=-1073741819L
 Need ((Get-V3PaperAutomaticExitClass $hb $info $ctx $now $null $null) -ceq 'UNEXPECTED_NATIVE_PROCESS_EXIT') 'AUTO_SIGNED_NATIVE_CRASH'
 $info.LastTaskResult=3221225786L # Ctrl+C is not a proved crash.
 Need ((Get-V3PaperAutomaticExitClass $hb $info $ctx $now $null $null) -ceq 'UNEXPECTED_NATIVE_PROCESS_EXIT') 'AUTO_UNKNOWN_EXIT'
 $info.LastTaskResult=3221225477L
 $oldAt=$hb.checked_at_utc
 $hb.checked_at_utc=$now.AddSeconds(-60).ToString('o')
 Reject {Get-V3PaperAutomaticExitClass $hb $info $ctx $now $null $null} 'V3_AUTO_RESTART_EXIT_TIME_HOLD'
 $hb.checked_at_utc=$oldAt
 $hb.runtime_approval_sha256='f'*64
 Reject {Get-V3PaperAutomaticExitClass $hb $info $ctx $now $null $null} 'V3_AUTO_RESTART_EXIT_IDENTITY_HOLD'
 $hb.runtime_approval_sha256=$approval
 # Independently test the existing supervisor's bounded retry spacing,
 # not a finite outage budget in the signed operator.
 $t=$null;$e=$null
 $supAst=[Management.Automation.Language.Parser]::ParseFile((Join-Path $root 'tools/minipc-runtime-supervisor.ps1'),[ref]$t,[ref]$e)
 Need ($e.Count -eq 0) 'AUTO_SUPERVISOR_PARSE'
 $d=@($supAst.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq 'Get-V3PaperRecoveryCooldownSeconds'},$true))
 Need ($d.Count -eq 1) 'AUTO_COOLDOWN_FUNCTION'
 . ([scriptblock]::Create($d[0].Extent.Text))
 Need ((Get-V3PaperRecoveryCooldownSeconds 0) -eq 180) 'AUTO_INITIAL_BACKOFF'
 Need ((Get-V3PaperRecoveryCooldownSeconds 4) -eq 600) 'AUTO_LATER_RETRY'
 Need ((Get-V3PaperRecoveryCooldownSeconds 100) -eq 600) 'AUTO_NO_TERMINAL_BUDGET'
 foreach($fn in @('Parse-Utc','Test-V3PaperRecoveryProgress','Test-V3PaperAutomaticRecoveryCandidate')){
  $d=@($supAst.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq $fn},$true))
  Need ($d.Count -eq 1) 'AUTO_CANDIDATE_FUNCTION'
  . ([scriptblock]::Create($d[0].Extent.Text))
 }
 $degraded=[pscustomobject]@{status='LOCAL_TASK_AND_DEGRADED_HEARTBEAT_MATCH_NOT_RELEASE_PROOF'}
 $progress=[pscustomobject]@{checked_at_utc=$now.AddSeconds(-10).ToString('o');work_progress=[pscustomobject]@{
  authorized_cycle_completed_at_utc=$now.AddSeconds(-11).ToString('o')
  ack_cycle_completed_at_utc=$now.AddSeconds(-12).ToString('o')}}
 Need (Test-V3PaperRecoveryProgress $degraded $progress $now.AddMinutes(-2) $now.UtcDateTime) 'AUTO_DEGRADED_VERIFIED_PROGRESS_RESETS_BACKOFF'
 Need (-not (Test-V3PaperRecoveryProgress $degraded $progress $now.AddSeconds(-5) $now.UtcDateTime)) 'AUTO_PREATTEMPT_PROGRESS_NOT_RECOVERY'
 $progress.work_progress.ack_cycle_completed_at_utc=$now.AddMinutes(-5).ToString('o')
 Need (-not (Test-V3PaperRecoveryProgress $degraded $progress $now.AddMinutes(-6) $now.UtcDateTime)) 'AUTO_OLD_ACK_NOT_RECOVERY'
 Need (-not (Test-V3PaperRecoveryProgress $degraded ([pscustomobject]@{checked_at_utc=$now.ToString('o')}) $null $now.UtcDateTime)) 'AUTO_MISSING_WORK_PROGRESS_NOT_RECOVERY'
 $obs=[pscustomobject]@{status='HOLD_NATIVE_SUCCESSOR_TASK_NOT_RUNNING'}
 $marker=[pscustomobject]@{proposed_successor_series_id=$series;proposed_v3_repo_sha=$commit;proposed_v3_bundle_sha256=$bundle;proposed_v3_strategy_sha256=$strategy}
 $task=[pscustomobject]@{TaskName='CryptoMiniPC-V3PaperSingleWriter';State='Ready';Settings=[pscustomobject]@{Enabled=$true}}
 $info.LastTaskResult=789L
 Need (Test-V3PaperAutomaticRecoveryCandidate $obs 'NONE' 'CLOUD_COMMITTED' $marker $task $hb $info $now.UtcDateTime) 'AUTO_CANDIDATE_UNKNOWN_EXIT'
 Need (Test-V3PaperAutomaticRecoveryCandidate $obs 'NONE' 'CLOUD_COMMITTED' $marker $task $null $info $now.UtcDateTime) 'AUTO_CANDIDATE_MISSING_HEARTBEAT'
 $task.State='Running'
 Need (-not (Test-V3PaperAutomaticRecoveryCandidate $obs 'NONE' 'CLOUD_COMMITTED' $marker $task $hb $info $now.UtcDateTime)) 'AUTO_RUNNING_TASK_NEVER_CANDIDATE'
 # The actual pure stall detector distinguishes real work, stale heartbeat,
 # startup without a heartbeat and optional/ACK outages with useful progress.
 $stallHb=$hb|ConvertTo-Json -Depth 10|ConvertFrom-Json
 $stallHb.checked_at_utc=$now.AddSeconds(-10).ToString('o')
 $stallHb|Add-Member -NotePropertyName work_progress -NotePropertyValue ([pscustomobject]@{
  position_sweep_completed_at_utc=$now.AddMinutes(-20).ToString('o');
  ack_cycle_completed_at_utc=$now.AddMinutes(-20).ToString('o');
  authorized_cycle_completed_at_utc=$now.AddMinutes(-20).ToString('o')})
 Need ((Get-V3PaperStallReason $stallHb $info $now) -ceq 'CORE_WORK_PROGRESS_STALLED') 'AUTO_FRESH_HEARTBEAT_NO_WORK'
 $waitHb=$stallHb|ConvertTo-Json -Depth 10|ConvertFrom-Json
 $waitHb.status='DEGRADED_AUTHORITY_READ'
 $waitHb|Add-Member -NotePropertyName recovery_retry_at_utc -NotePropertyValue $now.AddHours(1).ToString('o')
 Need ((Get-V3PaperStallReason $waitHb $info $now) -ceq 'CORE_WORK_PROGRESS_STALLED') 'AUTO_RENEWED_RETRY_CANNOT_HIDE_STALL'
 foreach($status in @('STARTING_UNVERIFIED','DEGRADED_CLOUD_READ','DEGRADED_CLOUD_ACK','DEGRADED_FOLLOWUP_SOURCE')){
  $waitHb.status=$status
  $waitHb.recovery_retry_at_utc=$now.AddSeconds(30).ToString('o')
  Need ((Get-V3PaperStallReason $waitHb $info $now) -ceq 'CORE_WORK_PROGRESS_STALLED') 'AUTO_ANY_RETRY_WITHOUT_PROGRESS_STALLED'
 }
 $waitHb.work_progress.position_sweep_completed_at_utc=$now.AddMinutes(-2).ToString('o')
 Need (-not (Get-V3PaperStallReason $waitHb $info $now)) 'AUTO_RECENT_PROTECTION_WORK_DURING_RETRY'
 $waitHb.work_progress.position_sweep_completed_at_utc=$now.AddMinutes(-20).ToString('o')
 $waitHb.checked_at_utc=$now.AddMinutes(-20).ToString('o')
 Need ((Get-V3PaperStallReason $waitHb $info $now) -ceq 'HEARTBEAT_STALLED') 'AUTO_STALE_RETRY_NOT_EXEMPT'
 $waitHb.checked_at_utc=$now.AddSeconds(-10).ToString('o')
 $waitHb.recovery_retry_at_utc=$now.AddMinutes(-4).ToString('o')
 Need ((Get-V3PaperStallReason $waitHb $info $now) -ceq 'CORE_WORK_PROGRESS_STALLED') 'AUTO_EXPIRED_RETRY_NOT_EXEMPT'
 $waitHb.recovery_retry_at_utc=$now.AddDays(2).ToString('o')
 Need ((Get-V3PaperStallReason $waitHb $info $now) -ceq 'CORE_WORK_PROGRESS_STALLED') 'AUTO_UNBOUNDED_RETRY_NOT_EXEMPT'
 Need (Test-V3PaperAutomaticRecoveryCandidate $obs 'NONE' 'CLOUD_COMMITTED' $marker $task $stallHb $info $now.UtcDateTime 'CORE_WORK_PROGRESS_STALLED') 'AUTO_RUNNING_STALLED_TASK_CANDIDATE'
 Need (-not (Test-V3PaperAutomaticRecoveryCandidate $obs 'ACTIVE' 'CLOUD_COMMITTED' $marker $task $stallHb $info $now.UtcDateTime 'CORE_WORK_PROGRESS_STALLED')) 'AUTO_STALL_MAINTENANCE_NO_DISPATCH'
 $stallHb.work_progress.position_sweep_completed_at_utc=$now.AddSeconds(-11).ToString('o')
 Need (-not (Get-V3PaperStallReason $stallHb $info $now)) 'AUTO_SAFE_POSITION_PROGRESS_SURVIVES_ACK_OUTAGE'
 $stallHb.work_progress.position_sweep_completed_at_utc=$now.AddMinutes(-20).ToString('o')
 $stallHb.work_progress.ack_cycle_completed_at_utc=$now.AddSeconds(-12).ToString('o')
 Need (-not (Get-V3PaperStallReason $stallHb $info $now)) 'AUTO_ACK_PROGRESS_IS_WORK'
 Need ((Get-V3PaperStallReason $null $info $now) -ceq 'NO_STARTUP_HEARTBEAT') 'AUTO_STARTUP_FROZEN'
 Need (-not (Get-V3PaperStallReason $null ([pscustomobject]@{LastRunTime=$now.AddMinutes(-2)}) $now)) 'AUTO_STARTUP_GRACE'
 Need ((Get-V3PaperStallReason $hb $info $now) -ceq 'HEARTBEAT_STALLED') 'AUTO_FROZEN_HEARTBEAT'
 & {
  # Exercise the actual termination function with no Windows mutations.
  $fixture=[ordered]@{stopped=$false;third=$false;stopPending=$false;drift=$false;birthDrift=$false;kill=0;free=$true;single=$false;waitFail=$false;noProcess=$false}
  $task|Add-Member -NotePropertyName Actions -NotePropertyValue @([pscustomobject]@{Execute='fixture';Arguments='exact';WorkingDirectory='fixture'})
  $task|Add-Member -NotePropertyName TaskPath -NotePropertyValue '\'
  $hb=$hb|ConvertTo-Json -Depth 10|ConvertFrom-Json
  $hb.pid=123
  $born=$now.AddHours(-2).AddSeconds(-1)
  $hb.checked_at_utc=$now.AddHours(-2).ToString('o')
  $state=Join-Path ([IO.Path]::GetTempPath()) ('v5-stall-fixture-'+[guid]::NewGuid().ToString('n'))
  $null=New-Item -ItemType Directory -Path $state
  try{
   $hbPath=Join-Path $state 'v3-paper-single-writer-heartbeat.json'
   $raw=[Text.Encoding]::UTF8.GetBytes(($hb|ConvertTo-Json -Compress))
   [IO.File]::WriteAllBytes($hbPath,$raw)
   function Get-V3ReleaseLocalFixtureBytes($path){return ,([IO.File]::ReadAllBytes($path))}
   function Read-V3ReleaseLocalBytes($path){return ,([IO.File]::ReadAllBytes($path))}
   function Get-V3PaperTaskActionSha256($a){return [string]$a.Arguments}
   function Get-V3PaperNativeWriterProcesses {
    if($fixture.noProcess -or ($fixture.stopped -and $fixture.free)){return}
    if($fixture.third){[pscustomobject]@{ProcessId=777;ExecutablePath='other'}}
    if(-not $fixture.single){[pscustomobject]@{ProcessId=122;ExecutablePath='venv'}}
    [pscustomobject]@{ProcessId=123;ExecutablePath='C:\Users\ADMIN\AppData\Local\Programs\Python\Python313\python.exe';
     CreationDate=$born.UtcDateTime;CommandLine='python.exe exact'}
   }
   function Get-V3PaperNativeWriterIdentity {return [pscustomobject]@{worker_pid=123;launcher_pid=122;worker_started_at_utc=$born.ToString('o');launcher_started_at_utc=$born.ToString('o')}}
   function Get-FileHash {return [pscustomobject]@{Hash='85b71d8c6ec1905935f74be0c9869aae198d00e98f39df699ec66f9c5a84cecd'}}
   function Get-Process {
    param($Id,$ErrorAction)
    $proc=[pscustomobject]@{Handle=42;HasExited=$false;StartTime=if($fixture.birthDrift){$born.AddSeconds(1).UtcDateTime}else{$born.UtcDateTime}}
    $proc|Add-Member ScriptMethod Kill {$this.HasExited=$true;$fixture.kill++}
    $proc|Add-Member ScriptMethod WaitForExit {param($ms);return ($this.HasExited -and -not $fixture.waitFail)}
    $proc|Add-Member ScriptMethod Dispose {}
    return $proc
   }
   function Get-ScheduledTask {
    param($TaskName,$TaskPath,$ErrorAction)
    return [pscustomobject]@{TaskName=$task.TaskName;State=if($fixture.stopped){'Ready'}else{'Running'};Actions=@([pscustomobject]@{Arguments=if($fixture.drift){'changed'}else{'exact'}})}
   }
   function Get-ScheduledTaskInfo {return $info}
   function Test-V3PaperAutomaticStopPending {return $fixture.stopPending}
   function Assert-V3PaperFence {}
   function Assert-V3PaperNoCompetingTasks {}
   function Assert-V3PaperDeadline {}
   function Stop-ScheduledTask {$fixture.stopped=$true}
   $fixture.third=$true
   Reject {Stop-V3PaperStalledWriter $task $info $hb $ctx $state $raw} 'V3_AUTO_STALL_PROCESS_IDENTITY_HOLD'
   $fixture.third=$false;$fixture.birthDrift=$true
   Reject {Stop-V3PaperStalledWriter $task $info $hb $ctx $state $raw} 'V3_AUTO_STALL_PROCESS_BIRTH_HOLD'
   $fixture.birthDrift=$false;$fixture.stopPending=$true
   Reject {Stop-V3PaperStalledWriter $task $info $hb $ctx $state $raw} 'V3_AUTO_STALL_ORIGINAL_DRIFT_HOLD'
   $fixture.stopPending=$false;$fixture.drift=$true
   Reject {Stop-V3PaperStalledWriter $task $info $hb $ctx $state $raw} 'V3_AUTO_STALL_ORIGINAL_DRIFT_HOLD'
   $fixture.drift=$false
   Need (-not $fixture.stopped -and $fixture.kill -eq 0) 'AUTO_STALL_NO_EFFECT_BEFORE_GUARDS'
   Stop-V3PaperStalledWriter $task $info $hb $ctx $state $raw
   Need ($fixture.stopped -and $fixture.kill -eq 2) 'AUTO_STALL_EXACT_PROCESS_TERMINATION_CONFIRMED'
   # An explicit, original STOP may complete despite changing live retry
   # heartbeats. No claim of ACK drain, no permission for automatic dispatch.
   $fixture.stopped=$false;$fixture.kill=0;$fixture.stopPending=$true
   $anchor=[pscustomobject]@{pid=123;worker_started_at_utc=$born.ToString('o');
    last_run_utc=([datetimeoffset]$info.LastRunTime).ToString('o');requested_at_utc=$now.AddMinutes(-5).ToString('o')}
   $req=Join-Path $state 'v3-paper-routine-stop-123.json'
   $request=[ordered]@{kind='V3_PAPER_ROUTINE_STOP_REQUEST_V1';pid=123;series_id=$ctx.plan.series_id;
    release_commit=$ctx.plan.repo_sha;runtime_approval_sha256=$approval;requested_at_utc=$anchor.requested_at_utc}
   [IO.File]::WriteAllText($req,($request|ConvertTo-Json -Compress))
   $request.runtime_approval_sha256='f'*64
   [IO.File]::WriteAllText($req,($request|ConvertTo-Json -Compress))
   Reject {Stop-V3PaperStalledWriter $task $info $waitHb $ctx $state $null $anchor $approval} 'V3_RECOVERY_STOP_REQUEST_HOLD'
   $request.runtime_approval_sha256=$approval
   $request.requested_at_utc=[datetimeoffset]::UtcNow.ToString('o')
   [IO.File]::WriteAllText($req,($request|ConvertTo-Json -Compress))
   Reject {Stop-V3PaperStalledWriter $task $info $waitHb $ctx $state $null $anchor $approval} 'V3_RECOVERY_STOP_REQUEST_HOLD'
   $request.requested_at_utc=$anchor.requested_at_utc
   [IO.File]::WriteAllText($req,($request|ConvertTo-Json -Compress))
   Need (-not $fixture.stopped -and $fixture.kill -eq 0) 'RECOVERY_STOP_NO_EFFECT_BEFORE_EXACT_REQUEST'
   $waitHb.pid=123
   $recovered=Invoke-V3PaperControlledStop $task $info $waitHb $ctx.plan $approval $state $anchor (Get-V3PaperNativeWriterIdentity) $ctx
   $confirmed=Assert-V3PaperRecoveryStopCompletion ([pscustomobject]@{State='Ready'}) $info $ctx.plan $approval $state $anchor
   Need ($fixture.stopped -and $fixture.kill -eq 2 -and $recovered.status -ceq 'RECOVERY_STOP_PROCESS_ABSENT' -and
    $recovered.journal_ack_drained -eq $false -and (Test-Path -LiteralPath $req)) 'RECOVERY_STOP_EXACT_ABSENCE_NO_FALSE_DRAIN'
   $idle=Get-V3PaperIdleRecoveryStopRequest $state $ctx $info
   Need ($idle.sha -ceq $recovered.stop_request_sha256 -and $confirmed.stop_request_sha256 -ceq $idle.sha) 'RECOVERY_STOP_PROCESS_FREE_RESUME_BOUND'
   $request.series_id='wrong-series'
   [IO.File]::WriteAllText($req,($request|ConvertTo-Json -Compress))
   Reject {Get-V3PaperIdleRecoveryStopRequest $state $ctx $info} 'V3_ROUTINE_STOP_REQUEST_IDENTITY_HOLD'
   $request.series_id=$ctx.plan.series_id
   [IO.File]::WriteAllText($req,($request|ConvertTo-Json -Compress))
   $fixture.stopPending=$false
   $fixture.stopped=$false;$fixture.kill=0;$fixture.waitFail=$true
   Reject {Stop-V3PaperStalledWriter $task $info $hb $ctx $state $raw} 'V3_AUTO_STALL_PROCESS_EXIT_UNCONFIRMED'
   $fixture.stopped=$false;$fixture.kill=0;$fixture.waitFail=$false;$fixture.single=$true
   Stop-V3PaperStalledWriter $task $info $hb $ctx $state $raw
   Need ($fixture.stopped -and $fixture.kill -eq 1) 'AUTO_STALL_EXACT_ORPHAN_TERMINATION_CONFIRMED'
   $fixture.stopped=$false;$fixture.kill=0;$fixture.noProcess=$true
   Stop-V3PaperStalledWriter $task $info $hb $ctx $state $raw
   Need ($fixture.stopped -and $fixture.kill -eq 0) 'AUTO_STALL_RUNNING_TASK_WITH_NO_NATIVE_PROCESS'
   # The existing Windows CI sandbox additionally exercises the actual kernel
   # handle termination/wait path, using only two disposable sleeping children.
   # All task and authority interactions remain fixtures; never run on host.
   if($env:GITHUB_ACTIONS -eq 'true' -and $env:OS -ceq 'Windows_NT'){
    & {
     $owned=@()
     try{
      $owned+=@(Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile -NonInteractive -Command "Start-Sleep -Seconds 90"' -WindowStyle Hidden -PassThru)
      $owned+=@(Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile -NonInteractive -Command "Start-Sleep -Seconds 90"' -WindowStyle Hidden -PassThru)
      $worker=$owned[0];$proxy=$owned[1]
      $nativeHb=$hb|ConvertTo-Json -Depth 10|ConvertFrom-Json
      $nativeHb.pid=$worker.Id
      $nativeRaw=[Text.Encoding]::UTF8.GetBytes(($nativeHb|ConvertTo-Json -Compress))
      [IO.File]::WriteAllBytes($hbPath,$nativeRaw)
      $fixture.stopped=$false
      function Get-V3PaperNativeWriterProcesses {
       if(-not $proxy.HasExited){[pscustomobject]@{ProcessId=$proxy.Id;ExecutablePath='venv'}}
       if(-not $worker.HasExited){[pscustomobject]@{ProcessId=$worker.Id;ExecutablePath='C:\Users\ADMIN\AppData\Local\Programs\Python\Python313\python.exe'}}
      }
      function Get-V3PaperNativeWriterIdentity {
       return [pscustomobject]@{worker_pid=$worker.Id;launcher_pid=$proxy.Id;
        worker_started_at_utc=$worker.StartTime.ToUniversalTime().ToString('o');
        launcher_started_at_utc=$proxy.StartTime.ToUniversalTime().ToString('o')}
      }
      function Get-Process {param($Id,$ErrorAction);Microsoft.PowerShell.Management\Get-Process -Id $Id -ErrorAction Stop}
      Stop-V3PaperStalledWriter $task $info $nativeHb $ctx $state $nativeRaw
      Need ($worker.HasExited -and $proxy.HasExited -and $fixture.stopped) 'AUTO_STALL_WINDOWS_ACTUAL_HANDLES_EXIT'
      Write-Output 'V3_PAPER_STALLED_WORKER_WINDOWS_KERNEL_EXIT_PASS'
     }finally{
      foreach($child in $owned){if(-not $child.HasExited){$child.Kill();$null=$child.WaitForExit(10000)};$child.Dispose()}
     }
    }
   } 
  }finally{Remove-Item -LiteralPath $hbPath -ErrorAction SilentlyContinue;Remove-Item -LiteralPath (Join-Path $state 'v3-paper-routine-stop-123.json') -ErrorAction SilentlyContinue;[IO.Directory]::Delete($state)}
 }
 Write-Output 'V3_PAPER_STALLED_WORKER_RECOVERY_OFFLINE_PASS'

 $task.State='Ready'
 $task.Settings.Enabled=$false
 Need (-not (Test-V3PaperAutomaticRecoveryCandidate $obs 'NONE' 'CLOUD_COMMITTED' $marker $task $hb $info $now.UtcDateTime)) 'AUTO_DISABLED_TASK_NEVER_CANDIDATE'
 $task.Settings.Enabled=$true
 $savedStatus=$hb.status;$hb.status='STOPPED_BY_OPERATOR'
 Need (-not (Test-V3PaperAutomaticRecoveryCandidate $obs 'NONE' 'CLOUD_COMMITTED' $marker $task $hb $info $now.UtcDateTime)) 'AUTO_STOP_NEVER_CANDIDATE'
 $hb.status=$savedStatus
 & {
 # Scope the fixture reader: earlier operator tests mock the host reader.
 function Read-V3ReleaseLocalBytes([string]$Path,[int]$MaxBytes=65536){return ,([IO.File]::ReadAllBytes($Path))}
 function Read-V3ReleaseJson([byte[]]$Bytes,[switch]$ObjectScopedKeys){return ([Text.Encoding]::UTF8.GetString($Bytes)|ConvertFrom-Json -ErrorAction Stop)}
 $stopDir=Join-Path ([IO.Path]::GetTempPath()) ('v3-stop-intent-'+[guid]::NewGuid().ToString('N'))
 $null=New-Item -ItemType Directory -Path $stopDir
 $stopFile=Join-Path $stopDir 'v3-paper-routine-stop-123.json'
 try {
  Need (-not (Test-V3PaperAutomaticStopPending $stopDir $ctx)) 'AUTO_NO_STOP_INTENT'
  Write-V3PaperReceipt $stopFile @{kind='V3_PAPER_ROUTINE_STOP_REQUEST_V1';runtime_approval_sha256=('e'*64)}
  Need (-not (Test-V3PaperAutomaticStopPending $stopDir $ctx)) 'AUTO_HISTORICAL_STOP_NOT_CURRENT'
  Remove-Item -LiteralPath $stopFile
  Write-V3PaperReceipt $stopFile @{kind='V3_PAPER_ROUTINE_STOP_REQUEST_V1';runtime_approval_sha256=$approval}
  Need (Test-V3PaperAutomaticStopPending $stopDir $ctx) 'AUTO_CURRENT_STOP_INTENT'
 }finally{
  if(Test-Path -LiteralPath $stopFile){Remove-Item -LiteralPath $stopFile}
  Remove-Item -LiteralPath $stopDir
 }
 }
 $info.LastTaskResult=1
 Need ((Get-V3PaperAutomaticExitClass $null $info $ctx $now $null $null) -ceq 'UNEXPECTED_NATIVE_PROCESS_EXIT_WITHOUT_HEARTBEAT') 'AUTO_STARTUP_EXIT'
 $info.LastTaskResult=0
 Reject {Get-V3PaperAutomaticExitClass $null $info $ctx $now $null $null} 'V3_AUTO_RESTART_STOP_INTENT_UNCLEAR'
 $info.LastTaskResult=1
 $release='V3-ONETIME-'+('a'*32)
 $selection=[pscustomobject]@{release_id=$release;release_commit=$commit;request_leaf='PaperActivate.request.json'}
 $done=[pscustomobject]@{kind='V3_ROUTINE_ORIGINALHOST_OPERATION_OBSERVATION_V1';release_id=$release;release_commit=$commit;series_id=$series;
  status='NATIVE_START_AND_CURRENT_HEARTBEAT_OBSERVED';native_start_readback=[pscustomobject]@{runtime_approval_sha256=$approval}}
 Assert-V3PaperAutomaticTransitionComplete $selection $done $release $commit $approval $series $false $false
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $done $release $commit $approval $series $true $false} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $done $release $commit $approval $series $false $true} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $null $release $commit $approval $series $false $false} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $null $release $commit $approval $series $false $false $ctx $hb $now} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 $hb|Add-Member -NotePropertyName work_progress -NotePropertyValue ([pscustomobject]@{
  authorized_cycle_completed_at_utc=$now.AddHours(-2).AddSeconds(-1).ToString('o')
  ack_cycle_completed_at_utc=$now.AddHours(-2).ToString('o')})
 Assert-V3PaperAutomaticTransitionComplete $selection $null $release $commit $approval $series $false $false $ctx $hb $now
 $done.native_start_readback.runtime_approval_sha256='f'*64
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $done $release $commit $approval $series $false $false $ctx $hb $now} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 $done.native_start_readback.runtime_approval_sha256=$approval
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $null $release $commit $approval $series $true $false $ctx $hb $now} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $null $release $commit $approval $series $false $true $ctx $hb $now} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 $hb.runtime_approval_sha256='f'*64
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $null $release $commit $approval $series $false $false $ctx $hb $now} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 $hb.runtime_approval_sha256=$approval
 $hb.work_progress.ack_cycle_completed_at_utc=$null
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $null $release $commit $approval $series $false $false $ctx $hb $now} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 $hb.work_progress.ack_cycle_completed_at_utc=$now.AddHours(-2).ToString('o')
 $selection.request_leaf='PaperSameSeriesRebind.request.json'
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $null $release $commit $approval $series $false $false $ctx $hb $now} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $done $release $commit $approval $series $false $false} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 $selection.request_leaf='PaperActivate.request.json';$done.native_start_readback.runtime_approval_sha256='f'*64
 Reject {Assert-V3PaperAutomaticTransitionComplete $selection $done $release $commit $approval $series $false $false} 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 $info.LastTaskResult=1
 Need ((Get-V3PaperAutomaticExitClass $hb $info $ctx $now $null $null) -ceq 'UNEXPECTED_NATIVE_PROCESS_EXIT') 'AUTO_ABRUPT_PROCESS_LOSS'
 $raw=[Text.Encoding]::UTF8.GetBytes((@{kind='V3_ORIGINALHOST_LOCAL_ERROR_V2';checked_at_utc=$now.AddHours(-1).ToString('o')}|ConvertTo-Json -Compress))
 Need ((Get-V3PaperAutomaticExitClass $hb $info $ctx $now $null $raw) -ceq 'UNEXPECTED_NATIVE_PROCESS_EXIT') 'AUTO_DIAGNOSTIC_NOT_AUTHORITY'
 $raw=[Text.Encoding]::UTF8.GetBytes((@{kind='V3_ORIGINALHOST_LOCAL_ERROR_V2';checked_at_utc=$now.AddDays(-2).ToString('o')}|ConvertTo-Json -Compress))
 Need ((Get-V3PaperAutomaticExitClass $hb $info $ctx $now $null $raw) -ceq 'UNEXPECTED_NATIVE_PROCESS_EXIT') 'AUTO_OLD_ERROR_RECORD_NOT_CURRENT'
 Reject {Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now} 'V3_ROUTINE_UNEXPLAINED_EXIT_HOLD'
 $info.LastTaskResult=0
 $info.LastRunTime=$now.AddHours(-1)
 Reject {Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now} 'V3_ROUTINE_PRIOR_HEALTH_IDENTITY_HOLD'
 $info.LastRunTime=$now.AddDays(-1)
 $hb.status='DEGRADED_SCANNER_INPUT'
 $hb.cycle_status='FOLLOWUP_DEFERRED_MODEL_NOT_FINAL';$hb.operating_level=3
 Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now
 $info.LastTaskResult=267014
 Reject {Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now} 'V3_ROUTINE_UNEXPLAINED_EXIT_HOLD'
 $info.LastTaskResult=0
 $hb.operating_level=2
 Reject {Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now} 'V3_ROUTINE_PRIOR_HEALTH_IDENTITY_HOLD'
 $hb.operating_level=3;$hb.cycle_status='POSITION_PROTECTION_NOT_COMPLETE_INTAKE_HELD'
 Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now
 # Feed the exact stopped heartbeat through the real Supervisor and restart guards.
 $st=$null;$se=$null
 $superAst=[Management.Automation.Language.Parser]::ParseFile((Join-Path $root 'tools/minipc-runtime-supervisor.ps1'),[ref]$st,[ref]$se)
 Need ($se.Count -eq 0) 'ROUTINE_STOP_SUPERVISOR_PARSE_HOLD'
 $observer=@($superAst.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and
  $n.Name -ceq 'Get-V3PaperSuccessorReadOnlyObservation'},$true))
 Need ($observer.Count -eq 1) 'ROUTINE_STOP_SUPERVISOR_OBSERVER_MISSING'
 . ([scriptblock]::Create($observer[0].Extent.Text))
 $hb.status='STOPPED_BY_OPERATOR';$hb.cycle_status='ROUTINE_STOP_JOURNAL_ACK_DRAINED';$hb.operating_level=0
 $marker=[pscustomobject]@{successor_task_name='CryptoMiniPC-V3PaperSingleWriter';proposed_successor_series_id=$series;
  proposed_v3_repo_sha=$commit;proposed_v3_bundle_sha256=$bundle;proposed_v3_strategy_sha256=$strategy;
  paper_only=$true;orders_enabled=$false;real_money_actions=$false}
 $stoppedTask=[pscustomobject]@{TaskName='CryptoMiniPC-V3PaperSingleWriter';State='Ready'}
 $observed=Get-V3PaperSuccessorReadOnlyObservation 'CLOUD_COMMITTED' $marker $stoppedTask $hb $now.UtcDateTime $info
 Need ($observed.status -ceq 'LOCAL_CONTROLLED_STOP_OBSERVED_NOT_RELEASE_PROOF' -and
  $observed.v3_auto_restart_authorized -eq $false -and $observed.native_v3_task_action_invoked -eq $false) 'ROUTINE_STOP_SUPERVISOR_BOUNDARY'
 Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now
 $info.LastTaskResult=267014
 Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now
 Reject {Get-V3PaperAutomaticExitClass $hb $info $ctx $now $null $null} 'V3_AUTO_RESTART_EXIT_IDENTITY_HOLD'
 $info.LastTaskResult=0
 Reject {Get-V3PaperAutomaticExitClass $hb $info $ctx $now $null $null} 'V3_AUTO_RESTART_EXIT_IDENTITY_HOLD'
 $info.LastRunTime=$now.AddHours(-1)
 $drifted=Get-V3PaperSuccessorReadOnlyObservation 'CLOUD_COMMITTED' $marker $stoppedTask $hb $now.UtcDateTime $info
 Need ($drifted.status -ceq 'HOLD_NATIVE_SUCCESSOR_TASK_NOT_RUNNING') 'ROUTINE_STOP_STALE_SUPERVISOR_ACCEPTED'
 Reject {Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now} 'V3_ROUTINE_PRIOR_HEALTH_IDENTITY_HOLD'
 $info.LastRunTime=$now.AddDays(-1)
 $hb.status='DEGRADED_SCANNER_INPUT';$hb.operating_level=3
 $hb.cycle_status='FOLLOWUP_DEFERRED_MODEL_NOT_FINAL';$hb.runtime_approval_sha256='e'*64
 Reject {Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now} 'V3_ROUTINE_PRIOR_HEALTH_IDENTITY_HOLD'
 $hb.runtime_approval_sha256=$approval
 $hb.status='HOLD_CLOUD_RECEIPT_ACK_VALUEERROR'
 Reject {Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now} 'V3_ROUTINE_PRIOR_HEALTH_IDENTITY_HOLD'
 $hb.status='HEALTHY';$hb.operating_level=2;$hb.runtime_approval_sha256='e'*64
 Reject {Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now} 'V3_ROUTINE_PRIOR_HEALTH_IDENTITY_HOLD'
 $hb.runtime_approval_sha256=$approval;$hb.real_money_actions=$true
 Reject {Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now} 'V3_ROUTINE_PRIOR_HEALTH_IDENTITY_HOLD'
 $hb.real_money_actions=$false;$hb.expires_at_utc=$now.AddDays(1).ToString('o')
 Reject {Assert-V3PaperRoutinePriorHealth $hb $info $ctx $now} 'V3_ROUTINE_PRIOR_HEALTH_IDENTITY_HOLD'
 if($env:OS -ceq 'Windows_NT'){
  $stage='C:\Users\ADMIN\Trading\Staging\V3Paper-INACTIVE-'+$commit.Substring(0,12)
  $p='C:\Users\ADMIN\Trading\State\fixture'
  $argsText=(Get-V3PaperNativeActionPrefix $stage)+' --runtime-spec "'+$p+'.spec.json" --approval-json "'+$p+'.approval.json" --approval-cms "'+$p+'.approval.cms" --admission-json "'+$p+'.admission.json" --admission-sha256 "'+('f'*64)+'" --expected-source-sha "'+$commit+'" --host-receipt "'+$p+'.reader.json" --host-cms "'+$p+'.reader.cms"'
  $task=[pscustomobject]@{TaskName='CryptoMiniPC-V3PaperSingleWriter';TaskPath='\';State='Ready';
   Settings=[pscustomobject]@{Enabled=$true;MultipleInstances='IgnoreNew';RestartCount=0;ExecutionTimeLimit='PT0S'};
   Principal=[pscustomobject]@{UserId='SYSTEM'};Actions=@([pscustomobject]@{Execute='C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe';WorkingDirectory=$stage;Arguments=$argsText})}
  $inputPins=Get-V3PaperRoutineTaskInputs $task $stage
  Need ($inputPins['expected-source-sha'] -ceq $commit -and $inputPins['runtime-spec'] -ceq ($p+'.spec.json')) 'ROUTINE_TASK_INPUT_BINDING'
  $task.State='Disabled'
  Reject {Get-V3PaperRoutineTaskInputs $task $stage} 'V3_ROUTINE_ENABLED_IDLE_TASK_REQUIRED'
  $task.State='Ready';$task.Settings.Enabled=$false
  Reject {Get-V3PaperRoutineTaskInputs $task $stage} 'V3_ROUTINE_ENABLED_IDLE_TASK_REQUIRED'
  $task.Settings.Enabled=$true;$task.Actions[0].Arguments=$argsText+' --unexpected "yes"'
  Reject {Get-V3PaperRoutineTaskInputs $task $stage} 'V3_ROUTINE_NATIVE_ARGUMENTS_HOLD'
  $task.Actions[0].Arguments=$argsText.Replace($p+'.spec.json','C:\Users\ADMIN\Trading\..\outside.json')
  Reject {Get-V3PaperRoutineTaskInputs $task $stage} 'V3_ROUTINE_LOCAL_PATH_HOLD'
 }
 $routine=@($ast.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq 'Invoke-V3PaperRoutineRestart'},$true))
 Need ($routine.Count -eq 1) 'ROUTINE_RESTART_DISPATCH_NOT_UNIQUE'
 $source=$routine[0].Extent.Text
 $readbacks=@($routine[0].FindAll({param($n) $n -is [Management.Automation.Language.CommandAst] -and $n.GetCommandName() -ceq 'Get-V3PaperRepeatedHealth'},$true))
 Need ($readbacks.Count -eq 2) 'ROUTINE_FINAL_READBACK_REQUIRED'
 foreach($readback in $readbacks){
  Need (-not $readback.Extent.Text.Contains('-AllowDeferredFollowupStart')) 'HISTORICAL_START_EXCEPTION_REINTRODUCED'
 }
 Need ($source.Contains("Scope 'V3_PAPER_RUNTIME_UNTIL_REVOKED'") -and $source.Contains('Read-V3PaperIndependentReceipt') -and
       $source.Contains('Assert-V3PaperTaskPins') -and $source.Contains('Get-V3PaperRepeatedHealth') -and
       $source.Contains('Stop-V3SameSeriesFailedStart') -and -not $source.Contains('Enable-ScheduledTask') -and
       -not $source.Contains('Set-ScheduledTask') -and -not $source.Contains('Invoke-V3PaperSameSeriesRebind')) 'ROUTINE_RESTART_CHANGED_RELEASE_AUTHORITY'
 Write-Output 'V3_PAPER_ROUTINE_RESTART_OFFLINE_PASS'
}

# Parameter-only approval is bound to the exact runtime and forward version.
& {
 $ctx=[pscustomobject]@{commit=('a'*40);plan=[pscustomobject]@{series_id='PAPER-V3-20261124T140152Z';strategy_sha256=('b'*64)};
  authorization=[pscustomobject]@{approval_sha256=('c'*64);claims=[pscustomobject]@{release_id=('V3-ONETIME-'+('d'*32));scope='V3_PAPER_RUNTIME_UNTIL_REVOKED'}}}
 $p=[pscustomobject]@{kind='V3_PAPER_POSITION_PARAMETER_UPDATE_V1';release_id=$ctx.authorization.claims.release_id;
  runtime_approval_sha256=$ctx.authorization.approval_sha256;release_commit=$ctx.commit;series_id=$ctx.plan.series_id;
  strategy_fingerprint_sha256=$ctx.plan.strategy_sha256;version=1;previous_update_sha256=$null;contract=$null}
 Assert-V3PaperParameterPayload $p $ctx
 $p.version=2
 Reject {Assert-V3PaperParameterPayload $p $ctx} 'V3_PARAMETER_SIGNED_RUNTIME_OR_VERSION_HOLD'
 $p.previous_update_sha256=('e'*64)
 Assert-V3PaperParameterPayload $p $ctx
 $p.runtime_approval_sha256=('f'*64)
 Reject {Assert-V3PaperParameterPayload $p $ctx} 'V3_PARAMETER_SIGNED_RUNTIME_OR_VERSION_HOLD'
 $p.runtime_approval_sha256=$ctx.authorization.approval_sha256
 $p.contract=[pscustomobject]@{kind='V3_POSITION_EXECUTION_CONTRACT_V1';series_id=$p.series_id;
  strategy_fingerprint_sha256=$p.strategy_fingerprint_sha256}
 $p.contract.series_id='PAPER-V3-20261125T140152Z'
 Reject {Assert-V3PaperParameterPayload $p $ctx} 'V3_PARAMETER_CONTRACT_RUNTIME_HOLD'
 $p.contract.series_id=$p.series_id
 Assert-V3PaperParameterPayload $p $ctx
 $origin=Get-V3PaperParameterIdentity $ctx
 $successor=[pscustomobject]@{commit=('1'*40);plan=[pscustomobject]@{
  series_id=$ctx.plan.series_id;strategy_sha256=('2'*64);position_parameter_channel_binding=$origin};
  authorization=[pscustomobject]@{approval_sha256=('3'*64);claims=[pscustomobject]@{
   release_id=('V3-ONETIME-'+('4'*32));scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';
   bindings=[pscustomobject]@{position_parameter_channel_binding=$origin}}}}
 Assert-V3PaperParameterPayload $p $successor
 Need ((Get-V3PaperParameterIdentity $successor).release_id -ceq $origin.release_id) 'PARAMETER_CHANNEL_NOT_RETAINED'
 $successor.plan.position_parameter_channel_binding=[pscustomobject]@{release_id='foreign'}
 Reject {Assert-V3PaperParameterPayload $p $successor} 'V3_PARAMETER_CHANNEL_SIGNED_BINDING_HOLD'
 Write-Output 'V3_PAPER_PARAMETER_PAYLOAD_OFFLINE_PASS'
}

# Automatic request time uses only the native confirmation and signed tail.
& {
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 function Assert-V3PaperParameterAcl([string]$Path){Need (Test-Path -LiteralPath $Path -PathType Leaf) 'TEST_MARKER_MISSING'}
 # Earlier fault-injection mocks return {} for every read; use real fixture bytes here.
 function Read-V3ReleaseLocalBytes([string]$Path,[int]$MaxBytes=65536){
  $raw=[IO.File]::ReadAllBytes($Path)
  Need ($raw.Length -le $MaxBytes) 'TEST_MARKER_SIZE'
  return ,$raw
 }
 $dir=Join-Path ([IO.Path]::GetTempPath()) ('v3-param-auto-'+[guid]::NewGuid().ToString('N'))
 [void][IO.Directory]::CreateDirectory($dir)
 try{
  $ctx=[pscustomobject]@{commit=('a'*40);plan=[pscustomobject]@{series_id='PAPER-V3-20261124T140152Z';strategy_sha256=('b'*64)};
   authorization=[pscustomobject]@{approval_sha256=('c'*64);claims=[pscustomobject]@{release_id=('V3-ONETIME-'+('d'*32));scope='V3_PAPER_RUNTIME_UNTIL_REVOKED'}}}
  $operator=('f'*40)
  $channel=[pscustomobject]@{directory=$dir;active=$null;next=$null;tail_version=7;tail_sha256=('e'*64)}
  $request=[pscustomobject][ordered]@{kind='V3_POSITION_EXECUTION_CONTRACT_V1';series_id=$ctx.plan.series_id;
   strategy_fingerprint_sha256=$ctx.plan.strategy_sha256;initial_budget_eur=800;effective_from_utc='AUTO';
   existing_positions_policy='APPROVED_EXIT_RULES_FROM_CUTOVER';stage2_policy=$null;
   exit_policy=[pscustomobject][ordered]@{break_even_r=0.25;atr_period=20;momentum_period=15;momentum_band_atr=1.5;
    atr_multiples=[pscustomobject][ordered]@{RISING=3;RANGE=2;FALLING=1.5};time_review_minutes=60;
    partial_r=1;partial_fraction=0.3;min_partial_eur=15}}
  $inputBytes=ConvertTo-V3RoutineBytes $request
  $before=[datetimeoffset]::UtcNow.AddSeconds(-1)
  $first=Resolve-V3PaperAutoParameterContract (Read-V3ReleaseJson -ObjectScopedKeys $inputBytes) $channel $ctx $operator
  Need (-not $first.already -and [datetimeoffset]$first.contract.effective_from_utc -ge $before -and
   [datetimeoffset]$first.contract.effective_from_utc -le [datetimeoffset]::UtcNow) 'AUTO_TIME_NOT_CURRENT'
  # Use an earlier confirmed UTC value to prove that a later invocation does not regenerate it.
  $first.contract.effective_from_utc='2026-12-05T08:00:00Z'
  $payload=[ordered]@{kind='V3_PAPER_POSITION_PARAMETER_UPDATE_V1';release_id=$ctx.authorization.claims.release_id;
   runtime_approval_sha256=$ctx.authorization.approval_sha256;release_commit=$ctx.commit;series_id=$ctx.plan.series_id;
   strategy_fingerprint_sha256=$ctx.plan.strategy_sha256;version=8;previous_update_sha256=$channel.tail_sha256;contract=$first.contract}
  $bytes=ConvertTo-V3RoutineBytes $payload
  $digest=Get-V3ReleaseSha256 $bytes
  $contractPin=Get-V3ReleaseSha256 (ConvertTo-V3RoutineBytes $first.contract)
  $id='V3-ONETIME-'+(Get-V3ReleaseSha256 (ConvertTo-V3RoutineBytes @($operator,$contractPin,$digest))).Substring(0,32)
  $marker=Join-Path $dir ($id+'.parameter-payload.json')
  Write-V3RoutineNewBytes $marker $bytes
  $again=Resolve-V3PaperAutoParameterContract (Read-V3ReleaseJson -ObjectScopedKeys $inputBytes) $channel $ctx $operator
  Need (-not $again.already -and $again.payloadPin -ceq $digest -and
   (Get-V3ReleaseSha256 (ConvertTo-V3RoutineBytes $again.contract)) -ceq $contractPin) 'AUTO_RESUME_BYTES_DRIFT'
  Reject {Resolve-V3PaperAutoParameterContract (Read-V3ReleaseJson -ObjectScopedKeys $inputBytes) $channel $ctx ('7'*40)} 'V3_PARAMETER_CONFIRMED_PAYLOAD_DRIFT_HOLD'
  $channel.tail_sha256=('9'*64)
  Reject {Resolve-V3PaperAutoParameterContract (Read-V3ReleaseJson -ObjectScopedKeys $inputBytes) $channel $ctx $operator} 'V3_PARAMETER_CONFIRMED_PAYLOAD_DRIFT_HOLD'
  $channel.tail_sha256=$digest;$channel.tail_version=8
  $channel.next=[pscustomobject]@{payload=(Read-V3ReleaseJson -ObjectScopedKeys $bytes);update_sha256=$digest}
  $staged=Resolve-V3PaperAutoParameterContract (Read-V3ReleaseJson -ObjectScopedKeys $inputBytes) $channel $ctx $operator
  Need ($staged.already -and $staged.payloadPin -ceq $digest) 'AUTO_STAGED_REPLAY'
  Remove-Item -LiteralPath $marker -Force
  $channel.active=$channel.next;$channel.next=$null
  $active=Resolve-V3PaperAutoParameterContract (Read-V3ReleaseJson -ObjectScopedKeys $inputBytes) $channel $ctx $operator
  Need ($active.already -and $active.payloadPin -ceq $digest) 'AUTO_ACTIVE_REPLAY'
  $changed=Read-V3ReleaseJson -ObjectScopedKeys $inputBytes
  $changed.exit_policy.break_even_r=0.5
  $later=Resolve-V3PaperAutoParameterContract $changed $channel $ctx $operator
  Need (-not $later.already -and $null -eq $later.payloadPin) 'AUTO_FUTURE_PROFILE_BLOCKED'
  Write-Output 'V3_PAPER_AUTO_PARAMETER_RESUME_OFFLINE_PASS'
 }finally{Remove-Item -LiteralPath $dir -Recurse -Force}
}

# The corrected target may use the initial STOP CMS as provenance for a
# resolution-only request; its actual Rebind CMS must still sign that intent.
& {
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $id='V3-ONETIME-'+('a'*32);$old=('b'*40);$new=('c'*40)
 $request=[pscustomobject]@{release_id=$id;release_commit=$old;mode='PaperSameSeriesRebind';
  plan_sha256=('d'*64);action_sha256=$null;stop_receipt_sha256=('e'*64);
  prior_approval_sha256=('f'*64);repair_commit=$new;prior_phase='PaperSameSeriesStop';resolve_only=$true}
 $leaf='PaperSameSeriesRebind-'+('f'*32)+'.request.json'
 Need (Test-V3RoutineRebindRequestRepair $request $leaf $new $id $old) 'SUPERSEDED_STOP_REQUEST_REJECTED'
 $request.prior_phase='PaperSameSeriesRebind'
 Need (Test-V3RoutineRebindRequestRepair $request $leaf $new $id $old) 'SUPERSEDED_REFRESH_REQUEST_REJECTED'
 $request.prior_phase='PaperActivate'
 Need (-not (Test-V3RoutineRebindRequestRepair $request $leaf $new $id $old)) 'SUPERSEDED_WRONG_PHASE_ACCEPTED'
 $request.prior_phase='PaperSameSeriesStop';$request.resolve_only='true'
 Need (-not (Test-V3RoutineRebindRequestRepair $request $leaf $new $id $old)) 'SUPERSEDED_UNSIGNED_INTENT_ACCEPTED'
 $request.resolve_only=$true
 Need (-not (Test-V3RoutineRebindRequestRepair $request $leaf $new $id $new)) 'SUPERSEDED_WRONG_COMMIT_ACCEPTED'
 Assert-V3RoutineResolveOnlyBinding ([pscustomobject]@{resolve_only=$true}) $true
 Assert-V3RoutineResolveOnlyBinding ([pscustomobject]@{}) $false
 Reject {Assert-V3RoutineResolveOnlyBinding ([pscustomobject]@{resolve_only=$true}) $false} 'V3_REBIND_RESOLVE_SIGNED_INTENT_HOLD'
 Reject {Assert-V3RoutineResolveOnlyBinding ([pscustomobject]@{}) $true} 'V3_REBIND_RESOLVE_SIGNED_INTENT_HOLD'
 Reject {Assert-V3RoutineResolveOnlyBinding ([pscustomobject]@{resolve_only='true'}) $true} 'V3_REBIND_RESOLVE_SIGNED_INTENT_HOLD'
 Write-Output 'V3_SUPERSEDED_PACKAGE_SIGNED_RESOLUTION_ONLY_PASS'
}

# Shared STOP must retain terminal journal/ACK evidence, not just absence.
& {
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $hb=[pscustomobject]@{status='STOPPED_BY_OPERATOR';cycle_status='ROUTINE_STOP_JOURNAL_ACK_DRAINED';operating_level=0}
 Need (Test-V3RoutineCleanStopHeartbeat $hb) 'CONTROLLED_STOP_TERMINAL_REJECTED'
 $hb.cycle_status='POSITION_PROTECTION_NOT_COMPLETE_INTAKE_HELD'
 Need (-not (Test-V3RoutineCleanStopHeartbeat $hb)) 'INCOMPLETE_STOP_ADMITTED'
 $hb.cycle_status='ROUTINE_STOP_JOURNAL_ACK_DRAINED';$hb.status='HOLD'
 Need (-not (Test-V3RoutineCleanStopHeartbeat $hb)) 'FAILED_STOP_ADMITTED'
 $hb.status='STOPPED_BY_OPERATOR';$hb.operating_level=3
 Need (-not (Test-V3RoutineCleanStopHeartbeat $hb)) 'ACTIVE_STOP_ADMITTED'
 Write-Output 'V3_SHARED_TERMINAL_STOP_STATE_PASS'
}

# Controlled STOP accepts restricted operation but never a merely absent
# process. Exercise the same native helper used by routine and update.
& {
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $dir=Join-Path ([IO.Path]::GetTempPath()) ('r7-stop-'+[guid]::NewGuid().ToString('N'))
 [void][IO.Directory]::CreateDirectory($dir)
 try{
  $now=[datetimeoffset]::UtcNow
  $plan=[pscustomobject]@{series_id='PAPER-V3-20261124T140152Z';repo_sha=('a'*40);bundle_sha256=('b'*64);strategy_sha256=('c'*64)}
  $approval='d'*64;$action=[pscustomobject]@{Execute='fixture-python';Arguments='fixture args';WorkingDirectory=$dir}
  $task=[pscustomobject]@{TaskName='CryptoMiniPC-V3PaperSingleWriter';State='Running';Actions=@($action)}
  $info=[pscustomobject]@{LastRunTime=$now.AddMinutes(-2);LastTaskResult=0}
  $hb=[pscustomobject]@{kind='V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1';status='DEGRADED_SCANNER_INPUT';operating_level=3;
   cycle_status='POSITION_PROTECTION_NOT_COMPLETE_INTAKE_HELD';checked_at_utc=$now.ToString('o');pid=123;
   series_id=$plan.series_id;release_repo_sha=$plan.repo_sha;runtime_bundle_sha256=$plan.bundle_sha256;
   strategy_sha256=$plan.strategy_sha256;runtime_approval_sha256=$approval;runtime_scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';
   expires_at_utc=$null;paper_only=$true;orders=$false;real_money_actions=$false;
   position_parameter_status='ACTIVE';position_parameter_version=1;position_parameter_update_sha256=('e'*64);
   paper_economics=[pscustomobject]@{status='UNAVAILABLE';failure_class='ValueError';last_attempt_at_utc=$now.ToString('o')}}
  $fixture=@{terminal=$true;workerAbsent=$true;requestSeen=$false;expectedRequestSha=$null}
  function Get-V3PaperNativeWriterIdentity {return [pscustomobject]@{worker_pid=123;launcher_pid=122;worker_started_at_utc=$now.AddMinutes(-2).ToString('o')}}
  function Get-V3PaperNativeWriterProcesses {if(-not $fixture.workerAbsent){return @{ProcessId=123}}}
  function Stop-ScheduledTask {throw 'FORCED_STOP_FORBIDDEN'}
  function Disable-ScheduledTask {throw 'DISABLE_BEFORE_DRAIN_FORBIDDEN'}
  function Get-ScheduledTaskInfo {return $info}
  function Read-V3ReleaseLocalBytes {param($Path,$MaxBytes);return ,([IO.File]::ReadAllBytes($Path))}
  function Get-ScheduledTask {
   $req=Join-Path $dir 'v3-paper-routine-stop-123.json'
   if($null -ne $fixture.expectedRequestSha){Need ((Get-V3ReleaseSha256 ([IO.File]::ReadAllBytes($req))) -ceq $fixture.expectedRequestSha) 'ORIGINAL_STOP_REQUEST_REPLACED'}
   $request=[IO.File]::ReadAllText($req)|ConvertFrom-Json
   Need ($request.kind -ceq 'V3_PAPER_ROUTINE_STOP_REQUEST_V1' -and $request.pid -eq 123 -and
    $request.series_id -ceq $plan.series_id -and $request.release_commit -ceq $plan.repo_sha -and
    $request.runtime_approval_sha256 -ceq $approval) 'UNBOUND_STOP_REQUEST'
   $fixture.requestSeen=$true
   $final=$hb.PSObject.Copy();$final.status='STOPPED_BY_OPERATOR';$final.operating_level=0
   $final.cycle_status=if($fixture.terminal){'ROUTINE_STOP_JOURNAL_ACK_DRAINED'}else{'PENDING_TRADE_ACK'}
   $final.checked_at_utc=[datetimeoffset]::UtcNow.ToString('o')
   [IO.File]::WriteAllText((Join-Path $dir 'v3-paper-single-writer-heartbeat.json'),($final|ConvertTo-Json -Depth 8 -Compress))
   Remove-Item -LiteralPath $req
   return [pscustomobject]@{TaskName=$task.TaskName;State='Ready';Actions=@($action)}
  }
  $r=Invoke-V3PaperControlledStop $task $info $hb $plan $approval $dir
  Need ($fixture.requestSeen -and $r.journal_ack_drained -and $r.status -ceq 'STOPPED_BY_OPERATOR' -and -not $r.cloud_rebind_performed) 'SHARED_CONTROLLED_STOP_REJECTED'
  $fixture.terminal=$false
  Reject {Invoke-V3PaperControlledStop $task $info $hb $plan $approval $dir} 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
  $fixture.terminal=$true;$fixture.workerAbsent=$false
  Reject {Invoke-V3PaperControlledStop $task $info $hb $plan $approval $dir} 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
  $fixture.workerAbsent=$true
  $anchor=New-V3PaperStopAnchor (Get-V3PaperNativeWriterIdentity) $info
  $req=Join-Path $dir 'v3-paper-routine-stop-123.json'
  Write-V3PaperReceipt $req @{kind='V3_PAPER_ROUTINE_STOP_REQUEST_V1';pid=123;series_id=$plan.series_id;
   release_commit=$plan.repo_sha;runtime_approval_sha256=$approval;requested_at_utc=$anchor.requested_at_utc}
  $fixture.expectedRequestSha=Get-V3ReleaseSha256 ([IO.File]::ReadAllBytes($req))
  $r=Invoke-V3PaperControlledStop $task $info $hb $plan $approval $dir $anchor
  $fixture.expectedRequestSha=$null
  Need ($r.journal_ack_drained -and -not (Test-Path -LiteralPath $req)) 'ORIGINAL_STOP_RESUME_REJECTED'
  $final=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes (Join-Path $dir 'v3-paper-single-writer-heartbeat.json'))
  Need ($final.position_parameter_version -eq 1 -and $final.position_parameter_update_sha256 -ceq ('e'*64) -and
   $final.paper_economics.status -ceq 'UNAVAILABLE' -and $final.status -ceq 'STOPPED_BY_OPERATOR') 'NESTED_STOP_HEARTBEAT_PARAMETER_BINDING_LOST'
  $ready=[pscustomobject]@{TaskName=$task.TaskName;State='Ready';Actions=@($action)}
  $null=Invoke-V3PaperControlledStop $ready $info $final $plan $approval $dir $anchor
  # The observed scheduler result is not proof by itself. With the exact
  # terminal heartbeat and consumed request, it works in live and Resume.
  $info.LastTaskResult=267014
  $r=Invoke-V3PaperControlledStop $task $info $hb $plan $approval $dir $anchor
  Need ($r.journal_ack_drained -and -not (Test-Path -LiteralPath $req)) 'TERMINATED_RESULT_BOUND_LIVE_STOP'
  $final=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes (Join-Path $dir 'v3-paper-single-writer-heartbeat.json'))
  $r=Invoke-V3PaperControlledStop $ready $info $final $plan $approval $dir $anchor $null ([pscustomobject]@{})
  Need ($r.journal_ack_drained -and -not $r.cloud_rebind_performed -and
   -not (Test-Path -LiteralPath $req)) 'TERMINATED_RESULT_BOUND_RESUME_STOP'
  Need ((Get-V3RoutineObservedWriterState ([pscustomobject]@{State='Ready';Settings=[pscustomobject]@{Enabled=$true}}) $info $final 0) -ceq 'STOPPED') 'TERMINATED_RESULT_IDLE_CLASSIFICATION'
  $final.cycle_status='PENDING_TRADE_ACK'
  Reject {Invoke-V3PaperControlledStop $ready $info $final $plan $approval $dir $anchor $null ([pscustomobject]@{})} 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
  $final.cycle_status='ROUTINE_STOP_JOURNAL_ACK_DRAINED'
  $info.LastTaskResult=1
  Reject {Assert-V3PaperStopCompletion $ready $info $final $plan $approval $dir $anchor} 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
  $info.LastTaskResult=267014
  # The same authentic terminal STOP can be used after the package changes.
  # No task transition or STOP request is created by the reuse proof.
  [IO.File]::WriteAllText((Join-Path $dir 'v3-paper-single-writer-heartbeat.json'),($final|ConvertTo-Json -Depth 8 -Compress))
  $reuseContext=[pscustomobject]@{plan=$plan;fence=(Join-Path $dir 'fence.json')}
  $reusePlan=[pscustomobject]@{previous_runtime_approval_sha256=$approval}
  $reuseLatch=[pscustomobject]@{live_stop=$anchor}
  Assert-V3RoutineReusableDrain $reuseContext $reusePlan $null ([pscustomobject]@{}) $reuseLatch $ready
  Reject {Assert-V3RoutineReusableDrain $reuseContext $reusePlan $null ([pscustomobject]@{journal_ack_drained=$false}) $reuseLatch $ready} 'V3_ROUTINE_STOP_REUSE_DRAIN_HOLD'
  $fixture.workerAbsent=$false
  Reject {Assert-V3RoutineReusableDrain $reuseContext $reusePlan $null ([pscustomobject]@{}) $reuseLatch $ready} 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
  $fixture.workerAbsent=$true
  Write-V3PaperReceipt $req @{kind='V3_PAPER_ROUTINE_STOP_REQUEST_V1';pid=123;series_id=$plan.series_id;
   release_commit=$plan.repo_sha;runtime_approval_sha256=$approval;requested_at_utc=$anchor.requested_at_utc}
  Reject {Assert-V3PaperStopCompletion $ready $info $final $plan $approval $dir $anchor} 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
  Remove-Item -LiteralPath $req
  Reject {Assert-V3PaperStopCompletion $task $info $final $plan $approval $dir $anchor} 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
  $fixture.workerAbsent=$false
  Reject {Assert-V3PaperStopCompletion $ready $info $final $plan $approval $dir $anchor} 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
  $fixture.workerAbsent=$true
  $saved=$final.checked_at_utc;$final.checked_at_utc=$now.AddMinutes(-3).ToString('o')
  Reject {Assert-V3PaperStopCompletion $ready $info $final $plan $approval $dir $anchor} 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
  $final.checked_at_utc=$saved;$final.pid=124
  Reject {Assert-V3PaperStopCompletion $ready $info $final $plan $approval $dir $anchor} 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
  $final.pid=123
  $changed=[pscustomobject]@{LastRunTime=$info.LastRunTime.AddSeconds(1);LastTaskResult=0}
  Reject {Assert-V3PaperStopCompletion $ready $changed $final $plan $approval $dir $anchor} 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
  # Simulate completion after the cooperative timeout, just as recovery
  # attempts to read a request that the original worker has consumed.
  $now=[datetimeoffset]::UtcNow.AddMinutes(-3)
  $info.LastRunTime=$now.AddMinutes(-2)
  $anchor=New-V3PaperStopAnchor (Get-V3PaperNativeWriterIdentity) $info
  $anchor.requested_at_utc=[datetimeoffset]::UtcNow.AddSeconds(-130).ToString('o')
  Write-V3PaperReceipt $req @{kind='V3_PAPER_ROUTINE_STOP_REQUEST_V1';pid=123;series_id=$plan.series_id;
   release_commit=$plan.repo_sha;runtime_approval_sha256=$approval;requested_at_utc=$anchor.requested_at_utc}
  $fixture.raceCompleted=$false
  function Get-ScheduledTask {
   if($fixture.raceCompleted){return $ready}
   return $task
  }
  function Stop-V3PaperStalledWriter {
   $final.checked_at_utc=[datetimeoffset]::UtcNow.ToString('o')
   [IO.File]::WriteAllText((Join-Path $dir 'v3-paper-single-writer-heartbeat.json'),($final|ConvertTo-Json -Depth 8 -Compress))
   Remove-Item -LiteralPath $req
   $fixture.raceCompleted=$true
   throw 'FIXTURE_REQUEST_CONSUMED_AT_TIMEOUT'
  }
  function Start-Sleep {}
  $r=Invoke-V3PaperControlledStop $task $info $hb $plan $approval $dir $anchor (Get-V3PaperNativeWriterIdentity) ([pscustomobject]@{})
  Need ($fixture.raceCompleted -and $r.journal_ack_drained -and -not (Test-Path -LiteralPath $req)) 'STOP_COMPLETION_AT_TIMEOUT_RECOVERY_RACE'
  Write-Output 'V3_ORIGINAL_STOP_RESUME_AND_TERMINAL_NEGATIVES_PASS'
  Write-Output 'V3_SHARED_CONTROLLED_STOP_DRAIN_AND_PROCESS_ABSENCE_PASS'
 }finally{Remove-Item -LiteralPath $dir -Recurse -Force}
}

# The existing same-series path cannot erase an authenticated parameter
# channel. Baseline remains eligible; active and pending versions do not.
& {
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $dir=Join-Path ([IO.Path]::GetTempPath()) ('r7-parameter-continuity-'+[guid]::NewGuid().ToString('N'))
 [void][IO.Directory]::CreateDirectory($dir)
 try{
  $fixture=@{version=0;tail=0;bad=$false;reads=0}
  $context=[pscustomobject]@{approval='original'}
  function Get-V3RoutineOriginalPredecessor {return @{context=$context;pin=('a'*64)}}
  function Get-V3PaperParameterDirectory {return $dir}
  function Read-V3PaperParameterHead($Context,$Pin){
   Need ($Context.approval -ceq 'original' -and $Pin -ceq ('a'*64)) 'WRONG_PARAMETER_PREDECESSOR'
   $fixture.reads++
   if($fixture.bad){throw 'V3_PARAMETER_ACTIVE_HEAD_DRIFT_HOLD'}
   return @{head=@{version=$fixture.version};tail_version=$fixture.tail}
  }
  $transition=[pscustomobject]@{previous=[pscustomobject]@{repo_sha=('b'*40)}}
  $heartbeat=[pscustomobject]@{position_parameter_version=0}
  Assert-V3SameSeriesParameterContinuity $null $transition (Join-Path $dir 'next') $heartbeat
  $fixture.version=1;$fixture.tail=1;$heartbeat.position_parameter_version=1
  Reject {Assert-V3SameSeriesParameterContinuity $null $transition (Join-Path $dir 'next') $heartbeat} 'V3_PARAMETER_RUNTIME_CONTINUITY_REQUIRED_BEFORE_REBIND'
  $fixture.version=0;$heartbeat.position_parameter_version=0
  Reject {Assert-V3SameSeriesParameterContinuity $null $transition (Join-Path $dir 'next') $heartbeat} 'V3_PARAMETER_RUNTIME_CONTINUITY_REQUIRED_BEFORE_REBIND'
  $fixture.tail=0;$heartbeat.position_parameter_version=1
  Reject {Assert-V3SameSeriesParameterContinuity $null $transition (Join-Path $dir 'next') $heartbeat} 'V3_PARAMETER_RUNTIME_CONTINUITY_REQUIRED_BEFORE_REBIND'
  $fixture.bad=$true
  Reject {Assert-V3SameSeriesParameterContinuity $null $transition (Join-Path $dir 'next') $heartbeat} 'V3_PARAMETER_ACTIVE_HEAD_DRIFT_HOLD'
  Need ($fixture.reads -eq 5) 'PARAMETER_CONTINUITY_EVIDENCE_NOT_READ'
  Write-Output 'V3_SAME_SERIES_PARAMETER_CONTINUITY_FAIL_CLOSED_PASS'
 }finally{Remove-Item -LiteralPath $dir -Recurse -Force}
}

# Derive future plans only from exact original stop/CAS/prepare receipts.
# The historical CMS validation is isolated in the fixture; no host, key
# store, GitHub or Cloud is contacted.
& {
 Microsoft.PowerShell.Core\Import-Module -Name (Join-Path $root 'tools/v3-one-time-release-authorization.psm1') -Force -Scope Local -ErrorAction Stop
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $dir=Join-Path ([IO.Path]::GetTempPath()) ('routine-handoff-'+[guid]::NewGuid().ToString('N'))
 [void][IO.Directory]::CreateDirectory($dir)
 try{
  $id='V3-ONETIME-'+('a'*32);$series='PAPER-V3-20261124T140152Z';$commit='b'*40
  $old=[ordered]@{kind='V3_ONE_TIME_PAPER_RELEASE_PLAN_V1';series_id=$series;repo_sha=('a'*40);
   bundle_sha256=('c'*64);strategy_sha256=('d'*64);cas_epoch=@{epoch_id=('V3CAS-AUDIT-'+('a'*32))};
   tasks=@(@{name='CryptoMiniPC-V3PaperSingleWriter';xml_path='retained';xml_sha256=('e'*64)});
   intake_processes=@(@{pid=1});runtime_bootstrap=@{approval_json='old-runtime'}}
  $spec=[ordered]@{kind='V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1';phase='REPEATED_PAPER';candidate=$null;preflight=$null;
   series_id=$series;repo_sha=$old.repo_sha;bundle_sha256=$old.bundle_sha256;strategy_sha256=$old.strategy_sha256;
   release_root='old';release_packet='old';paper_plan='old';journal='original-journal';ack_file='original-ack'}
  $transition=[pscustomobject]@{kind='V3_SAME_SERIES_RUNTIME_TRANSITION_V1';series_id=$series;
   previous=[pscustomobject]@{repo_sha=$old.repo_sha;bundle_sha256=$old.bundle_sha256;strategy_sha256=$old.strategy_sha256;manifest_sha256=('1'*64)};
   next=[pscustomobject]@{repo_sha=$commit;bundle_sha256=('f'*64);strategy_sha256=('2'*64);manifest_sha256=('3'*64)}}
  $pre=[pscustomobject]@{transition_sha256=('4'*64);release_packet_sha256=('5'*64);release_packet_file_sha256=('6'*64);
   previous_fence_sha256=('7'*64);previous_writer_action_sha256=('8'*64);historical_cas_commit=('c'*40);
   release_packet_path=(Join-Path $dir 'release-packet.json')}
  $c=[pscustomobject]@{id=$id;series=$series;commit=$commit;pre=$pre;prepin=('9'*64);readerpin=('a'*64);pin=('b'*64);
   admissionpin=('0'*64);
   raw=@{pre=(ConvertTo-V3RoutineBytes $pre);oldplan=(ConvertTo-V3RoutineBytes $old);oldspec=(ConvertTo-V3RoutineBytes $spec)};
   old=(Read-V3ReleaseJson -ObjectScopedKeys (ConvertTo-V3RoutineBytes $old));transition=$transition;share=$dir;local=$dir;
   inventory=@{'paper_evaluator/v3_paper_minipc_native_launcher_v1.py'=('c'*64)}}
  function Get-V3PaperStateBase([string]$ReleaseId){Join-Path $dir $ReleaseId}
  $signatures=@{}
  function Assert-V3RoutinePriorPhaseSignature($C,[string]$Mode,[string]$ExpectedSha,[string]$Scope){
   $x=$signatures[$Mode]
   if($null -eq $x -or $x.sha -cne $ExpectedSha -or $x.scope -cne $Scope){throw 'FIXTURE_PRIOR_PHASE_HOLD'}
   return $x
  }
  $stop=[ordered]@{kind='V3_SAME_SERIES_STOP_ORIGINALHOST_V1';state='DISABLED_NO_WRITER_PROCESS';release_id=$id;series_id=$series;
   stop_approval_sha256=('d'*64);cloud_cas_performed=$false;writer_started=$false;real_money_actions=$false}
  foreach($key in @('transition_sha256','release_packet_sha256','previous_fence_sha256','previous_writer_action_sha256')){$stop[$key]=$pre.$key}
  $stopBytes=ConvertTo-V3RoutineBytes $stop;$stopSha=Get-V3ReleaseSha256 $stopBytes
  Write-V3RoutineNewBytes (Join-Path $dir 'stop.completed.json') $stopBytes
  Need ((Get-V3ReleaseSha256 (Read-V3RoutineSharedBytes $dir 'stop.completed.json' 65536 $stopSha)) -ceq $stopSha) 'ROUTINE_TRANSFER_BYTES_CHANGED'
  Reject {Read-V3RoutineSharedBytes $dir 'stop.completed.json' 65536 ('0'*64)} 'V3_ROUTINE_HANDOFF_DIGEST_HOLD'
  Reject {Read-V3RoutineSharedBytes $dir '..'} 'V3_ROUTINE_HANDOFF_NAME_HOLD'
  $overwrote=$true;try{Write-V3RoutineNewBytes (Join-Path $dir 'stop.completed.json') ([byte[]]@(1))}catch{$overwrote=$false}
  Need (-not $overwrote) 'ROUTINE_ORIGINAL_RECEIPT_OVERWRITTEN'
  $signatures['PaperSameSeriesStop']=[pscustomobject]@{sha=$stop.stop_approval_sha256;scope='V3_PAPER_SAME_SERIES_STOP';bindings=[pscustomobject]@{plan_sha256=$c.prepin}}
  # Recover an interrupted copy without trusting or overwriting local drift.
  $row=[pscustomobject]@{mode='PaperSameSeriesRebind';
   approval_json=(Join-Path $dir 'local.approval.json');approval_cms=(Join-Path $dir 'local.approval.cms');
   reader_json=(Join-Path $dir 'local.reader.json');reader_cms=(Join-Path $dir 'local.reader.cms')}
  $transfer=@{release_id=$id;mode=$row.mode;files=@{}}
  foreach($name in @('approval.json','approval.cms','reader.json','reader.cms')){
   $bytes=[Text.Encoding]::ASCII.GetBytes($name)
   $transfer.files[$name]=Get-V3ReleaseSha256 $bytes
   Write-V3RoutineNewBytes (Join-Path $dir ($row.mode+'.'+$name)) $bytes
  }
  Copy-V3RoutineSignedPhase $dir $dir $id $row ([pscustomobject]$transfer)
  [IO.File]::Delete($row.reader_cms)
  Copy-V3RoutineSignedPhase $dir $dir $id $row ([pscustomobject]$transfer)
  Need ((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $row.reader_cms)) -ceq
   $transfer.files['reader.cms']) 'ROUTINE_INTERRUPTED_PHASE_COPY_NOT_RECOVERED'
  [IO.File]::WriteAllText($row.approval_json,'different bytes')
  Reject {Copy-V3RoutineSignedPhase $dir $dir $id $row ([pscustomobject]$transfer)} 'V3_ROUTINE_LOCAL_SIGNED_FILE_DRIFT_HOLD'
  $rb=Get-V3RoutinePhaseData $c 'PaperSameSeriesRebind'
  Need ($rb.bindings.stop_receipt_sha256 -ceq $stopSha) 'ROUTINE_REBIND_NOT_BOUND_TO_ORIGINAL_STOP'
  Need ($rb.bindings.same_series_package_binding_sha256 -ceq $c.admissionpin) 'ROUTINE_REBIND_PACKAGE_BINDING_HOLD'

  Need ((Get-V3RoutinePredecessorTaskState $pre) -ceq 'Running') 'ROUTINE_NORMAL_PREDECESSOR_CHANGED'
  $pre|Add-Member NoteProperty previous_failed_writer ([pscustomobject]@{
   kind='V3_ORIGINAL_BOUND_FAILED_PREDECESSOR_V1';heartbeat_sha256=('1'*64);
   last_run_utc='2026-12-01T19:00:00Z';last_task_result=1;readback_error_sha256=('2'*64);observation_sha256=('3'*64)})
  Need ((Get-V3RoutinePredecessorTaskState $pre) -ceq 'Ready') 'ROUTINE_FORWARD_ONLY_RECOVERY_NOT_SELECTED'
  Reject {Get-V3RoutineStop $c} 'V3_ROUTINE_STOP_FORWARD_ONLY_BINDING_HOLD'
  $stop['failed_writer_no_restart']=$true
  [IO.File]::WriteAllBytes((Join-Path $dir 'stop.completed.json'),(ConvertTo-V3RoutineBytes $stop))
  $failedStop=Get-V3RoutineStop $c
  Need ($failedStop.value.failed_writer_no_restart -and $failedStop.sha -cne $stopSha) 'ROUTINE_FORWARD_ONLY_RECEIPT_NOT_BOUND'
  $pre.previous_failed_writer.kind='GENERIC_HOLD'
  Reject {Get-V3RoutinePredecessorTaskState $pre} 'V3_ROUTINE_UNSUPPORTED_FAILED_PREDECESSOR_HOLD'
  $pre.PSObject.Properties.Remove('previous_failed_writer')
  Reject {Get-V3RoutineStop $c} 'V3_ROUTINE_STOP_FORWARD_ONLY_BINDING_HOLD'
  $pre|Add-Member NoteProperty previous_failed_activation ([pscustomobject]@{kind='OTHER_FAILURE'})
  Reject {Get-V3RoutinePredecessorTaskState $pre} 'V3_ROUTINE_UNSUPPORTED_FAILED_PREDECESSOR_HOLD'
  $pre.PSObject.Properties.Remove('previous_failed_activation')
  $stop.Remove('failed_writer_no_restart')
  [IO.File]::WriteAllBytes((Join-Path $dir 'stop.completed.json'),$stopBytes)
  Need ((Get-V3RoutineStop $c).sha -ceq $stopSha) 'ROUTINE_NORMAL_STOP_BINDING_CHANGED'
  $cas=[ordered]@{kind='V3_SAME_SERIES_RUNTIME_REBIND_V1';series_id=$series;epoch_id=$old.cas_epoch.epoch_id;
   approval_sha256=('e'*64);stop_receipt_sha256=$stopSha;transition_sha256=$pre.transition_sha256;
   release_packet_sha256=$pre.release_packet_sha256;previous=$transition.previous;next=$transition.next}
  Write-V3RoutineNewBytes (Join-Path $dir 'cas.returned.json') (ConvertTo-V3RoutineBytes $cas)
  $signatures['PaperSameSeriesRebind']=[pscustomobject]@{sha=$cas.approval_sha256;scope='V3_PAPER_SAME_SERIES_REBIND';
   bindings=[pscustomobject]@{plan_sha256=$c.prepin;stop_receipt_sha256=$stopSha}}
  $prep=Get-V3RoutinePhaseData $c 'PaperSameSeriesPrepareStart'
  Need ($prep.post.plan.repo_sha -ceq $commit -and $prep.post.spec.journal -ceq 'original-journal' -and
   $prep.post.spec.ack_file -ceq 'original-ack' -and $prep.post.binding.stop_receipt_sha256 -ceq $stopSha) 'ROUTINE_CHANGED_ORIGINAL_POSITION_OR_ACK_PATH'
  $prepared=[ordered]@{kind='V3_SAME_SERIES_DISABLED_START_PREPARED_V1';release_id=$id;series_id=$series;repo_sha=$commit;
   bundle_sha256=$transition.next.bundle_sha256;strategy_sha256=$transition.next.strategy_sha256;
   runtime_spec_sha256=$prep.bindings.runtime_spec_sha256;disabled_writer_xml_path=((Get-V3PaperStateBase $id)+'.same-series.v3-disabled.xml');
   disabled_writer_xml_sha256=('f'*64);native_task_action_sha256=('1'*64);preparation_approval_sha256=('2'*64);
   writer_started=$false;real_money_actions=$false}
  foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){$prepared[$key]=$prep.post.binding[$key]}
  $preparedBytes=ConvertTo-V3RoutineBytes $prepared
  Write-V3RoutineNewBytes (Join-Path $dir 'prepared.completed.json') $preparedBytes
  $signatures['PaperSameSeriesPrepareStart']=[pscustomobject]@{sha=$prepared.preparation_approval_sha256;scope='V3_PAPER_SAME_SERIES_PREPARE_START';
   bindings=[pscustomobject]@{plan_sha256=$prep.bindings.plan_sha256;runtime_spec_sha256=$prep.bindings.runtime_spec_sha256;expected_native_task_action_sha256=$prepared.native_task_action_sha256}}
  $final=Get-V3RoutinePhaseData $c 'PaperActivate'
  Need ($final.bindings.same_series_prepared_receipt_sha256 -ceq (Get-V3ReleaseSha256 $preparedBytes) -and
   $final.post.plan.tasks[0].xml_sha256 -ceq $prepared.disabled_writer_xml_sha256 -and
   $final.post.plan.tasks[0].xml_path -ceq $prepared.disabled_writer_xml_path -and
   $final.bindings.plan_sha256 -cne $prep.bindings.plan_sha256) 'ROUTINE_ACTIVATION_NOT_BOUND_TO_ACTUAL_PREPARED_XML'
  $signatures['PaperSameSeriesPrepareStart'].bindings.expected_native_task_action_sha256=('0'*64)
  Reject {Get-V3RoutinePhaseData $c 'PaperActivate'} 'V3_ROUTINE_PREPARED_SIGNED_BINDING_HOLD'
  Write-V3RoutineNewBytes (Join-Path $dir 'notebook.hold.json') (ConvertTo-V3RoutineBytes @{status='HOLD'})
  Reject {Wait-V3RoutineMarker $dir 'prepared.completed.json' 1} 'V3_ROUTINE_PEER_HOLD_NO_REPLAY'
  if($env:OS -ceq 'Windows_NT'){
   $chain=Get-V3RoutinePhaseRows ('C:\Users\ADMIN\Trading\Staging\V3Routine-'+$id) $commit $id $series
   Need ($chain.phases.Count -eq 4 -and $chain.phases[3].reader_json.EndsWith('postcas-reader.json') -and
    $chain.phases[3].runtime_spec_json -ceq $chain.phases[2].runtime_spec_json) 'ROUTINE_DETERMINISTIC_PHASE_PATHS_HOLD'
  }
  Write-Output 'V3_ROUTINE_ORIGINAL_RECEIPT_CHAIN_OFFLINE_PASS'
 }finally{Remove-Item -LiteralPath $dir -Recurse -Force}
}
# Regression: parameter-only stage validates the same pinned interpreter as
# the already tested original native writer identity check.
$source=[IO.File]::ReadAllText((Join-Path $root 'tools/v3-one-time-paper-release.ps1'))
# Avoid PowerShell interpolation in a regex of the source variable.
$match=[regex]::Match($source,'(?m)^ if\(\(Get-FileHash -LiteralPath \$python -Algorithm SHA256 -ErrorAction Stop\).Hash -ine ''([a-f0-9]+)''\)\{throw ''V3_PARAMETER_VALIDATOR_PYTHON_PIN_HOLD''\}')
Need ($match.Success -and $match.Groups[1].Value -ceq '72b29481593c5da37c99248c82777fbfb56217ea7809b771bc760d0a9ecb179b') 'PARAMETER_VALIDATOR_NATIVE_INTERPRETER_PIN_DRIFT'


# Observation time is intentionally distinct from the 90-second live proof
# and 15-minute signed effectful authorization. Both start paths reuse it.
& {
 . (Join-Path $root 'tools/v3-one-time-paper-release.ps1')
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 Need ((Get-V3PaperStartObservationSeconds) -eq 600) 'V3_START_OBSERVATION_BUDGET_HOLD'
 foreach($path in @('tools/v3-one-time-release.ps1','tools/v3-one-time-paper-release.ps1')){
  $raw=[IO.File]::ReadAllText((Join-Path $root $path))
  Need ($raw.Contains('$observationSeconds=Get-V3PaperStartObservationSeconds') -and
   $raw.Contains('$startObservation.Elapsed.TotalSeconds -lt $observationSeconds')) 'V3_START_OBSERVATION_DIVERGED'
 }
 Write-Output 'V3_COORDINATED_TIMING_OFFLINE_PASS'
}


# The standard stage must contain the complete existing same-series pair,
# including its immutable SQL bytes. Do not repair a staged manifest by hand.
& {
 $stageSource=[IO.File]::ReadAllText((Join-Path $root 'tools/stage-minipc-v3-paper-inactive.ps1'))
 $inventoryMatch=[regex]::Match($stageSource,'(?ms)^\$operatorSource=@\(\s*(.*?)^\)')
 Need $inventoryMatch.Success 'V3_STANDARD_STAGE_OPERATOR_INVENTORY_MISSING'
 foreach($path in @('tools/v3-one-time-paper-same-series.ps1','supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql')){
  Need ($inventoryMatch.Groups[1].Value.Contains("'"+$path+"'") -and (Test-Path -LiteralPath (Join-Path $root $path) -PathType Leaf)) 'V3_STANDARD_STAGE_SAME_SERIES_PAIR_MISSING'
 }
 Need ($stageSource.Contains('+ $operatorSource')) 'V3_STANDARD_STAGE_REQUIRED_INVENTORY_CHANGED'
 Write-Output 'V3_STANDARD_STAGE_SAME_SERIES_PAIR_PASS'
}


# Pure authorization fixtures: package identity is signed by the existing
# Notebook CMS key; no owner comment, GitHub lookup or duplicate approval.
& {
 Microsoft.PowerShell.Core\Import-Module -Name (Join-Path $root 'tools/v3-one-time-release-authorization.psm1') -Force -Scope Local -ErrorAction Stop
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $cert='a'*64;$commit='b'*40;$id='V3-ONETIME-'+('c'*32)
 $series='PAPER-V3-20261124T140152Z';$prepin='d'*64
 $pre=[pscustomobject]@{series_id=$series;transition_sha256=('1'*64);release_packet_sha256=('2'*64)}
 $t=[pscustomobject]@{next=[pscustomobject]@{manifest_sha256=('3'*64);bundle_sha256=('4'*64);strategy_sha256=('5'*64)}}
 $expected=Get-V3RoutinePreapprovalFields $pre $t $prepin $commit $id $cert
 $bytes=ConvertTo-V3RoutineBytes $expected
 $a=Read-V3ReleaseJson $bytes
 $hash=Get-V3ReleaseSha256 $bytes
 Assert-V3RoutinePreapproval $a $pre $t $prepin $commit $id $cert
 Need ($a.kind -ceq 'V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1' -and
       -not $a.PSObject.Properties['signer_admission_url'] -and
       -not $a.PSObject.Properties['original_approval_url']) 'ROUTINE_PACKAGE_GITHUB_FIELDS_REMAIN'
 Need ((Assert-V3ReleaseAuthorityAdmission $bytes $hash $commit -AllowPaperRoutineAdmission) -ceq $cert) 'ROUTINE_PACKAGE_STATIC_IDENTITY_HOLD'
 $a.paper_only=$false
 Reject {Get-V3PaperRoutinePackageDecision $a $commit} 'V3_RELEASE_ROUTINE_PACKAGE_ADMISSION_HOLD'
 $a.paper_only=$true;$a.real_money_actions=$true
 Reject {Get-V3PaperRoutinePackageDecision $a $commit} 'V3_RELEASE_ROUTINE_PACKAGE_ADMISSION_HOLD'
 $a.real_money_actions=$false
 $a|Add-Member NoteProperty original_approval_url 'https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/99#issuecomment-456'
 Reject {Get-V3PaperRoutinePackageDecision $a $commit} 'V3_RELEASE_ROUTINE_PACKAGE_ADMISSION_HOLD'
 $a.PSObject.Properties.Remove('original_approval_url')
 $auth=[pscustomobject]@{claims=[pscustomobject]@{release_id=$id;release_commit=$commit;scope='V3_PAPER_SAME_SERIES_STOP';
  bindings=[pscustomobject]@{plan_sha256=$prepin;same_series_package_binding_sha256=$hash}}}
 Assert-V3PaperRoutineAdmissionCmsBinding $a $auth $hash
 $auth.claims.bindings.same_series_package_binding_sha256='0'*64
 Reject {Assert-V3PaperRoutineAdmissionCmsBinding $a $auth $hash} 'V3_RELEASE_ROUTINE_CMS_PACKAGE_BINDING_HOLD'
 $auth.claims.bindings.same_series_package_binding_sha256=$hash
 $auth.claims.bindings.plan_sha256='0'*64
 Reject {Assert-V3PaperRoutineAdmissionCmsBinding $a $auth $hash} 'V3_RELEASE_ROUTINE_CMS_PRECOMMIT_HOLD'
 $auth.claims.bindings.plan_sha256=$prepin;$auth.claims.scope='CLOUD_ABORT_INSTALL'
 Reject {Assert-V3PaperRoutineAdmissionCmsBinding $a $auth $hash} 'V3_RELEASE_ROUTINE_CMS_TRANSITION_HOLD'
 $auth.claims.scope='V3_PAPER_ACTIVATE'
 $auth.claims.bindings=[pscustomobject]@{same_series_package_binding_sha256=$hash;same_series_precommit_plan_sha256=$prepin;
  same_series_runtime_transition_binding=[pscustomobject]@{transition_sha256=$pre.transition_sha256;release_packet_sha256=$pre.release_packet_sha256};
  same_series_prepared_receipt_sha256=('7'*64)}
 Assert-V3PaperRoutineAdmissionCmsBinding $a $auth $hash
 $auth.claims.bindings.same_series_prepared_receipt_sha256=''
 Reject {Assert-V3PaperRoutineAdmissionCmsBinding $a $auth $hash} 'V3_RELEASE_ROUTINE_CMS_PREPARED_RECEIPT_HOLD'
 $auth.claims.bindings.same_series_prepared_receipt_sha256='7'*64
 $auth.claims.scope='V3_PAPER_RUNTIME_UNTIL_REVOKED'
 $auth.claims.bindings|Add-Member NoteProperty start_authority ([pscustomobject]@{runtime_release_packet_file_sha256=$pre.release_packet_sha256;
  successor_series_assignment=[pscustomobject]@{successor_series_id=$series;
   repo_sha=$commit;code_fingerprint_sha256=$t.next.bundle_sha256;strategy_fingerprint_sha256=$t.next.strategy_sha256}})
 Assert-V3PaperRoutineAdmissionCmsBinding $a $auth $hash
 $auth.claims.bindings.start_authority.successor_series_assignment.strategy_fingerprint_sha256='0'*64
 Reject {Assert-V3PaperRoutineAdmissionCmsBinding $a $auth $hash} 'V3_RELEASE_ROUTINE_CMS_START_AUTHORITY_HOLD'
 $src=[IO.File]::ReadAllText((Join-Path $root 'tools/v3-one-time-paper-same-series.ps1'))
 Need (-not $src.Contains('Read-V3RoutinePersonalComment') -and -not $src.Contains('owner.ready.json') -and
       $src.Contains('same_series_package_binding_sha256=$C.admissionpin')) 'ROUTINE_NOTEBOOK_CMS_PACKAGE_BINDING_PATH_HOLD'
 Write-Output 'V3_ROUTINE_CMS_PACKAGE_BINDING_OFFLINE_PASS'
}


# Bounded offline package transport fixture, no real share or owner request.
& {
 Microsoft.PowerShell.Core\Import-Module -Name (Join-Path $root 'tools/v3-one-time-release-authorization.psm1') -Force -Scope Local -ErrorAction Stop
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $dir=Join-Path ([IO.Path]::GetTempPath()) ('routine-package-'+[guid]::NewGuid().ToString('N'))
 [void][IO.Directory]::CreateDirectory($dir)
 $oldProfile=$env:USERPROFILE
 try{
  $source=Join-Path $dir 'source';$share=Join-Path $dir 'share'
  [void][IO.Directory]::CreateDirectory((Join-Path $source 'tools'))
  [void][IO.Directory]::CreateDirectory($share)
  [void][IO.Directory]::CreateDirectory((Join-Path $dir 'Downloads'))
  $env:USERPROFILE=$dir
  $commit='a'*40;$id='V3-ONETIME-'+('b'*32);$prepin='c'*64
  $payload=[Text.Encoding]::UTF8.GetBytes('offline fixture')
  $rel='tools/v3-one-time-release.ps1'
  [IO.File]::WriteAllBytes((Join-Path $source $rel),$payload)
  $manifest=ConvertTo-V3RoutineBytes @{source_git_sha=$commit;source_manifest=@(@{relative_path=$rel;sha256=(Get-V3ReleaseSha256 $payload)})}
  [IO.File]::WriteAllBytes((Join-Path $source 'v3-paper-inactive-source-manifest.json'),$manifest)
  $manifestPin=Get-V3ReleaseSha256 $manifest
  $a=[pscustomobject]@{kind='V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1';release_id=$id;precommit_plan_sha256=$prepin;manifest_sha256=$manifestPin}
  $c=[pscustomobject]@{admission=$a;share=$share;transition=[pscustomobject]@{next=[pscustomobject]@{repo_sha=$commit;manifest_sha256=$manifestPin}}}
  Publish-V3RoutinePackage $c $source
  $bytes=ConvertTo-V3RoutineBytes $a;$admissionPin=Get-V3ReleaseSha256 $bytes
  Write-V3RoutineNewBytes (Join-Path $share 'admission.bin') $bytes
  Write-V3RoutineNewBytes (Join-Path $share 'handoff.ready.json') (ConvertTo-V3RoutineBytes @{release_id=$id;release_commit=$commit;precommit_sha256=$prepin;admission_sha256=$admissionPin})
  function Get-V3RoutineHandoffDirectory {return $share}
  function Assert-V3ReleaseAuthorityAdmission {return 'd'*64}
  $got=Import-V3RoutineNotebookPackage $commit $id '' '' 1
  Need ($got.prepin -ceq $prepin -and $got.admissionpin -ceq $admissionPin) 'ROUTINE_NOTEBOOK_AUTOMATIC_PINS_HOLD'
  Need ((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $got.root $rel))) -ceq (Get-V3ReleaseSha256 $payload)) 'ROUTINE_NOTEBOOK_PACKAGE_BYTES_HOLD'
  $again=Import-V3RoutineNotebookPackage $commit $id $prepin $admissionPin 1
  Need ($again.root -ceq $got.root) 'ROUTINE_NOTEBOOK_EXACT_EXISTING_PACKAGE_NOT_REUSED'
  Reject {Get-V3RoutineSafePackageTarget $got.root 'tools/../wrong'} 'V3_ROUTINE_PACKAGE_RELATIVE_PATH_HOLD'
  Reject {Import-V3RoutineNotebookPackage $commit $id ('0'*64) $admissionPin 1} 'V3_ROUTINE_NOTEBOOK_PACKAGE_HANDOFF_HOLD'
  [IO.File]::WriteAllBytes((Join-Path $got.root $rel),[byte[]]@(1))
  Reject {Import-V3RoutineNotebookPackage $commit $id $prepin $admissionPin 1} 'V3_ROUTINE_NOTEBOOK_EXISTING_PACKAGE_DRIFT_HOLD'
  Write-Output 'V3_ROUTINE_EXACT_PACKAGE_AUTOMATIC_TRANSPORT_OFFLINE_PASS'
 }finally{
  $env:USERPROFILE=$oldProfile
  Remove-Item -LiteralPath $dir -Recurse -Force
 }
}


# Actual observation logic with bounded disposable local evidence, never a
# live query or a new journal event. A real release still needs original IO.
& {
 Microsoft.PowerShell.Core\Import-Module -Name (Join-Path $root 'tools/v3-one-time-release-authorization.psm1') -Force -Scope Local -ErrorAction Stop
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $dir=Join-Path ([IO.Path]::GetTempPath()) ('routine-observe-'+[guid]::NewGuid().ToString('N'))
 [void][IO.Directory]::CreateDirectory($dir)
 try{
  $series='PAPER-V3-20261124T140152Z';$revision='V3-EXPERIMENTAL-PAPER-20261011-ALL-LESSONS-001'
  $now=[datetimeoffset]::UtcNow
  $started=$now.AddMinutes(-2)
  $heartbeat=[pscustomobject]@{pid=123;work_progress=[pscustomobject]@{}}
  $empty=Get-V3RoutineNativeWorkProgress $heartbeat $started $now
  Need (-not $empty.relay_ack_batch_verified -and -not $empty.authorized_cycle_completed) 'NO_WORK_FALSE_CLOUD_PASS'
  $heartbeat.work_progress=[pscustomobject]@{authorized_cycle_completed_at_utc=$now.AddSeconds(-1).ToString('o');
   ack_cycle_completed_at_utc=$now.AddSeconds(-2).ToString('o')}
  $empty=Get-V3RoutineNativeWorkProgress $heartbeat $started $now
  Need ($empty.authorized_cycle_completed -and -not $empty.relay_ack_batch_verified) 'EMPTY_ACK_CYCLE_FALSE_BATCH_PASS'
  $heartbeat.work_progress | Add-Member NoteProperty ack_batch_verified_at_utc ($now.AddSeconds(-3).ToString('o'))
  $proof=Get-V3RoutineNativeWorkProgress $heartbeat $started $now
  Need ($proof.relay_ack_batch_verified -and $proof.writer_pid -eq 123) 'CURRENT_NATIVE_ACK_BATCH_MISSING'
  $heartbeat.work_progress.ack_batch_verified_at_utc=$started.AddSeconds(-1).ToString('o')
  Reject {Get-V3RoutineNativeWorkProgress $heartbeat $started $now} 'V3_ROUTINE_WORK_PROGRESS_CLOCK_HOLD'
  $heartbeat.work_progress.ack_batch_verified_at_utc=$now.AddSeconds(1).ToString('o')
  Reject {Get-V3RoutineNativeWorkProgress $heartbeat $started $now} 'V3_ROUTINE_WORK_PROGRESS_CLOCK_HOLD'
  $heartbeat.work_progress.ack_batch_verified_at_utc=$now.AddSeconds(-0.5).ToString('o')
  $heartbeat.work_progress.ack_cycle_completed_at_utc=$now.AddSeconds(-0.5).ToString('o')
  $unfinished=Get-V3RoutineNativeWorkProgress $heartbeat $started $now
  Need (-not $unfinished.relay_ack_batch_verified) 'UNFINISHED_CYCLE_FALSE_PASS'
  $identity=[pscustomobject]@{repo_sha=('a'*40);bundle_sha256=('b'*64);strategy_sha256=('c'*64)}
  $ctx=[pscustomobject]@{id=('V3-ONETIME-'+('d'*32));series=$series;readerpin=('e'*64)}
  $plan=[byte[]](123,125);$fakeCms=[byte[]](1)
  # Mock only the cryptographic primitive here; original CMS negative tests
  # remain in the existing separate authorization suite.
  function Assert-V3ReleaseCms([byte[]]$Raw,[byte[]]$Cms,[string]$Pin){Need ($Pin -ceq $ctx.readerpin) 'READER_WRONG_CERT_PIN'}
  $reader=[ordered]@{kind='V3_PAPER_RELEASE_EPOCH_READER_V1';release_id=$ctx.id;plan_sha256=(Get-V3ReleaseSha256 $plan);
   state='CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE';successor_series_id=$series;repo_sha=$identity.repo_sha;
   bundle_sha256=$identity.bundle_sha256;strategy_sha256=$identity.strategy_sha256;observed_at_utc=[datetimeoffset]::UtcNow.AddSeconds(-1).ToString('o')}
  $null=Assert-V3RoutineObservationReader $ctx (ConvertTo-V3RoutineBytes $reader) $fakeCms $plan $identity
  $reader.repo_sha='f'*40
  Reject {Assert-V3RoutineObservationReader $ctx (ConvertTo-V3RoutineBytes $reader) $fakeCms $plan $identity} 'V3_ROUTINE_OBSERVATION_READER_RUNTIME_HOLD'
  $reader.repo_sha=$identity.repo_sha;$reader.observed_at_utc=[datetimeoffset]::UtcNow.AddMinutes(-3).ToString('o')
 $null=Assert-V3RoutineObservationReader $ctx (ConvertTo-V3RoutineBytes $reader) $fakeCms $plan $identity
 $reader.observed_at_utc=[datetimeoffset]::UtcNow.AddMinutes(3).ToString('o')
  Reject {Assert-V3RoutineObservationReader $ctx (ConvertTo-V3RoutineBytes $reader) $fakeCms $plan $identity} 'V3_ROUTINE_OBSERVATION_READER_IDENTITY_HOLD'
  # Execute the real observation composition. Only the external host and
  # authenticated reader boundaries are replaced by disposable fixtures.
  $ctx | Add-Member NoteProperty commit $identity.repo_sha
  $ctx | Add-Member NoteProperty transition ([pscustomobject]@{next=$identity})
  $ctx | Add-Member NoteProperty local $dir
  $ctx | Add-Member NoteProperty share $dir
  $nativeAction=[pscustomobject]@{Execute='fixture-python';Arguments='fixture args';WorkingDirectory=$dir}
  $nativeResult=[pscustomobject]@{kind='V3_PAPER_ORIGINALHOST_RUNTIME_READBACK_V1';series_id=$series;
   release_commit=$ctx.commit;writer_pid=123;heartbeat_at_utc=$now.AddSeconds(-4).ToString('o');
   runtime_approval_sha256=('9'*64);task_action_sha256=(Get-V3PaperTaskActionSha256 $nativeAction)}
  $nativeHb=[pscustomobject]@{kind='V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1';status='HEALTHY';operating_level=2;runtime_scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';expires_at_utc=$null;series_id=$series;
   release_repo_sha=$ctx.commit;runtime_bundle_sha256=$identity.bundle_sha256;strategy_sha256=$identity.strategy_sha256;
   runtime_approval_sha256=$nativeResult.runtime_approval_sha256;pid=123;checked_at_utc=$now.ToString('o');
   paper_only=$true;orders=$false;real_money_actions=$false;work_progress=[pscustomobject]@{
    authorized_cycle_completed_at_utc=$now.AddSeconds(-1).ToString('o');ack_cycle_completed_at_utc=$now.AddSeconds(-2).ToString('o');
    ack_batch_verified_at_utc=$now.AddSeconds(-3).ToString('o')}}
  $roundTrip=Read-V3ReleaseJson -ObjectScopedKeys (ConvertTo-V3RoutineBytes $nativeHb)
  Need ($roundTrip.work_progress.ack_batch_verified_at_utc -is [string] -and
    $roundTrip.work_progress.ack_batch_verified_at_utc -ceq $nativeHb.work_progress.ack_batch_verified_at_utc) 'ACK_WIRE_TIMESTAMP_STRING_CHANGED'
  $fixture=[pscustomobject]@{started=$started;readerAt=$now;taskState='Running'}
  function Read-V3ReleaseLocalBytes([string]$Path,[int]$MaxBytes=65536){
   Need ($Path -ceq 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json') 'OBSERVATION_FIXTURE_UNEXPECTED_PATH'
   return ,(ConvertTo-V3RoutineBytes $nativeHb)
  }
  function Receive-V3RoutinePostActivationReader($C){return [pscustomobject]@{receipt=[pscustomobject]@{observed_at_utc=$fixture.readerAt.ToString('o')};reader_sha256=('1'*64);cms_sha256=('2'*64)}}
  function Get-ScheduledTask {return [pscustomobject]@{State=$fixture.taskState;Actions=@($nativeAction)}}
  function Get-V3PaperNativeWriterIdentity {return [pscustomobject]@{worker_pid=123;launcher_pid=122;worker_started_at_utc=$fixture.started.ToString('o')}}
  function Write-V3RoutineNewBytes([string]$Path,[byte[]]$Bytes){Need ((Split-Path $Path -Parent) -ceq $dir) 'OBSERVATION_FIXTURE_WRITE_BOUNDARY'}
  $proof=Publish-V3RoutineOperationObservation $ctx $nativeResult @()
  Need ($proof.cloud_ack_cycle_verified -and -not $proof.cloud_operation_proof_pending -and -not $proof.paper_operational_claimed) 'CORRELATED_NATIVE_ACK_NOT_VERIFIED'
  $fixture.readerAt=$started
  $proof=Publish-V3RoutineOperationObservation $ctx $nativeResult @()
  Need (-not $proof.cloud_ack_cycle_verified -and $proof.cloud_operation_proof_pending) 'PREACTIVATION_READER_FALSE_ACK_PASS'
  $fixture.readerAt=$now;$fixture.started=$now.AddSeconds(-2)
  $proof=Publish-V3RoutineOperationObservation $ctx $nativeResult @()
  Need (-not $proof.cloud_ack_cycle_verified -and $proof.native_observation_reason -ceq 'V3_ROUTINE_OBSERVATION_PROCESS_REPLACED_HOLD') 'REUSED_PID_FALSE_ACK_PASS'
  $fixture.started=$started;$fixture.taskState='Ready'
  $proof=Publish-V3RoutineOperationObservation $ctx $nativeResult @()
  Need (-not $proof.cloud_ack_cycle_verified -and $proof.native_observation_reason -ceq 'V3_ROUTINE_OBSERVATION_TASK_IDENTITY_HOLD') 'STOPPED_WRITER_FALSE_ACK_PASS'
  Write-Output 'V3_ROUTINE_OBSERVATION_ACK_AND_READER_OFFLINE_PASS'
 }finally{Remove-Item -LiteralPath $dir -Recurse -Force}
}


# Recovered transient readback exit: exact terminal bytes, no actual host task.
& {
 # Match the real routine operator: load the existing signed same-series helpers
 # in this isolated scope before extracting the restart guards.
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $tokens=$null;$errors=$null
 $ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $root 'tools/v3-one-time-release.ps1'),[ref]$tokens,[ref]$errors)
 Need ($errors.Count -eq 0) 'RECOVERED_RESTART_PARSE_FAILURE'
 foreach($name in @('Get-V3PaperRoutineRecoveredReadFailure','Assert-V3PaperRoutinePriorHealth','Get-V3PaperAutomaticExitClass')){
  $definition=@($ast.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq $name},$true))
  Need ($definition.Count -eq 1) 'RECOVERED_RESTART_FUNCTION_NOT_UNIQUE'
  . ([scriptblock]::Create($definition[0].Extent.Text))
 }
 $now=[datetimeoffset]::Parse('2026-12-02T17:17:00Z')
 $ctx=[pscustomobject]@{commit=('a'*40);plan=[pscustomobject]@{series_id='PAPER-V3-20261124T140152Z';bundle_sha256=('b'*64);strategy_sha256=('c'*64)};
  authorization=[pscustomobject]@{approval_sha256=('d'*64);not_before=$now.AddHours(-2)}}
 $info=[pscustomobject]@{LastTaskResult=1;LastRunTime=$now.AddMinutes(-11)}
 $h=[ordered]@{kind='V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1';status='HOLD';operating_level=4;
  cycle_status='HOLD_FOLLOWUP_6H24H72H_VALUEERROR';checked_at_utc=$now.AddMinutes(-6).ToString('o');
  failure_site=@{file='v3_paper_minipc_native_launcher_v1.py';function='authenticated_originalhost_release_provider';line=2177};
  pid=19316;series_id=$ctx.plan.series_id;release_repo_sha=$ctx.commit;runtime_bundle_sha256=$ctx.plan.bundle_sha256;
  strategy_sha256=$ctx.plan.strategy_sha256;runtime_approval_sha256=$ctx.authorization.approval_sha256;
  runtime_scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';expires_at_utc=$null;paper_only=$true;orders=$false;real_money_actions=$false}
 $utf8=[Text.UTF8Encoding]::new($false)
 function Verify-R7Recovered($failure,$native,[string]$expected,[string]$bad=''){
  $h.failure_detail=$failure
  $hb=$utf8.GetBytes(($h|ConvertTo-Json -Depth 10 -Compress))
  $e=[ordered]@{kind='V3_ORIGINALHOST_LOCAL_ERROR_V2';checked_at_utc=$now.AddMinutes(-6).AddSeconds(1).ToString('o');
   terminal_heartbeat_sha256=(Get-V3ReleaseSha256 $hb);phase='FOLLOWUP_6H24H72H';pid=$h.pid;
   series_id=$h.series_id;release_repo_sha=$h.release_repo_sha;runtime_bundle_sha256=$h.runtime_bundle_sha256;
   strategy_sha256=$h.strategy_sha256;runtime_approval_sha256=$h.runtime_approval_sha256;
   paper_only=$true;orders=$false;real_money_actions=$false;retry_at_utc=$null;failure=$failure;native=$native}
  switch($bad){
   pin{$e.terminal_heartbeat_sha256='e'*64}
   pid{$e.pid=12}
   series{$e.series_id='PAPER-V3-20990101T000000Z'}
   future{$e.checked_at_utc=$now.AddSeconds(1).ToString('o')}
   real{$e.real_money_actions=$true}
  }
  $raw=$utf8.GetBytes(($e|ConvertTo-Json -Depth 10 -Compress))
  $parsed=Read-V3ReleaseJson $hb
  if($expected){
   Need ((Assert-V3PaperRoutinePriorHealth $parsed $info $ctx $now $hb $raw) -ceq $expected) 'RECOVERED_RESTART_CLASSIFICATION'

  }else{
   Reject {Assert-V3PaperRoutinePriorHealth $parsed $info $ctx $now $hb $raw} 'V3_ROUTINE_'

  }
  Need ((Get-V3PaperAutomaticExitClass $parsed $info $ctx $now $hb $raw) -ceq 'UNEXPECTED_NATIVE_PROCESS_EXIT') 'AUTO_DIAG_NOT_START_AUTHORITY'
 }
 $fixed=[ordered]@{kind='ORIGINALHOST_READBACK_FAILURE_V1';category='POWERSHELL_REPORTED_FIXED_CODE';reported_code='V3_PAPER_ACTUAL_NATIVE_TASK_PROCESS_SOURCE_HOLD';returncode=1}
 $after=[ordered]@{native_guard_failure=@{inventory_status='COMPLETE';failed_checks=@('AFTERCARE_READY');read_failure=$null};
  aftercare_diagnostic=@{lifecycle='RESTART_EVIDENCE_EXPIRED';cloudsync='READY'}}
 Verify-R7Recovered $fixed $after 'AFTERCARE_RESTART'
 foreach($bad in @('pin','pid','series','future','real')){Verify-R7Recovered $fixed $after '' $bad}
 $after.aftercare_diagnostic.lifecycle='HEARTBEAT_HOLD';Verify-R7Recovered $fixed $after 'AFTERCARE_HEARTBEAT_RECOVERED'
 $after.aftercare_diagnostic.cloudsync='RESTART_EVIDENCE_EXPIRED';Verify-R7Recovered $fixed $after 'AFTERCARE_HEARTBEAT_RECOVERED'
 foreach($bad in @('pin','pid','series','future','real')){Verify-R7Recovered $fixed $after '' $bad}
 $after.aftercare_diagnostic.cloudsync='IDENTITY_HOLD';Verify-R7Recovered $fixed $after ''
 $after.aftercare_diagnostic.cloudsync='READY'
 $after.aftercare_diagnostic.lifecycle='HEARTBEAT_WAIT';Verify-R7Recovered $fixed $after 'AFTERCARE_HEARTBEAT_RECOVERED'
 $after.aftercare_diagnostic.lifecycle='IDENTITY_HOLD';Verify-R7Recovered $fixed $after ''
 $after.aftercare_diagnostic.lifecycle='RESTART_WAIT';$after.native_guard_failure.failed_checks=@('AFTERCARE_READY','LAUNCHER_PIN')
 Verify-R7Recovered $fixed $after ''
 $cim=@{native_guard_failure=@{inventory_status='COMPLETE';failed_checks=@('PARENT_PROCESS','SYSTEM_TOKEN');read_failure='CIM_RPC_BUSY'}}
 Verify-R7Recovered $fixed $cim 'NATIVE_READ_UNAVAILABLE'
 $cim.native_guard_failure.read_failure=$null;Verify-R7Recovered $fixed $cim ''
 $http=[ordered]@{kind='ORIGINALHOST_READBACK_FAILURE_V1';category='POWERSHELL_UNCLASSIFIED_ERROR';returncode=1}
 $transport=@{owner_http_failure=@{status=503;remaining=$null;reset_epoch=$null;retry_after_sec=$null;web_status='ProtocolError'}}
 Verify-R7Recovered $http $transport 'OWNER_READ_UNAVAILABLE'
 $transport.owner_http_failure.status=403;$transport.owner_http_failure.remaining=0
 Verify-R7Recovered $http $transport 'OWNER_READ_UNAVAILABLE'
 $transport.owner_http_failure.remaining=1;Verify-R7Recovered $http $transport ''
 $transport.owner_http_failure.status=401;Verify-R7Recovered $http $transport ''
 Verify-R7Recovered ([ordered]@{kind='ORIGINALHOST_READBACK_FAILURE_V1';category='POWERSHELL_TIMEOUT'}) @{} 'READBACK_TIMEOUT'
 Verify-R7Recovered ([ordered]@{kind='ORIGINALHOST_READBACK_FAILURE_V1';category='UNKNOWN'}) @{} ''
 $h.failure_site.function='read_originalhost_readonly'
 Verify-R7Recovered ([ordered]@{kind='ORIGINALHOST_READBACK_FAILURE_V1';category='POWERSHELL_TIMEOUT'}) @{} 'READBACK_TIMEOUT'
 Verify-R7Recovered $fixed $cim ''
 $h.failure_site.function='authenticated_originalhost_release_provider'
 Write-Output 'V3_RECOVERED_RUNTIME_RESTART_OFFLINE_PASS'
}

# Local proof for a committed but never-prepared successor. The native host
# and Cloud admission are separate; no scheduler or Cloud write is invoked.
& {
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $dir=Join-Path ([IO.Path]::GetTempPath()) ('r7-unstarted-'+[guid]::NewGuid().ToString('N'))
 [void](New-Item -ItemType Directory -Path $dir)
 try {
  $id='V3-ONETIME-'+('a'*32)
  $prefix=Join-Path $dir $id
  $fixture=[pscustomobject]@{release_id=$id;release_commit=('b'*40)}
  function Get-V3RoutineCurrentSelection($State){return $fixture}
  function Read-V3RoutineBoundStopContext($State,$Id,$Wait){
   return [pscustomobject]@{base=$prefix;context=[pscustomobject]@{commit=('b'*40)}}
  }
  function Read-V3RoutineSelectedRequest($Current,$Base){throw 'UNEXPECTED_REQUEST_READ'}
  $fixture.release_id='V3-ONETIME-'+('c'*32)
  Reject {Get-V3RoutineCommittedUnstartedBinding $dir $id} 'V3_ROUTINE_UNSTARTED_CURRENT_OPERATION_HOLD'
  $fixture.release_id=$id
  $fixture.release_commit='c'*40
  Reject {Get-V3RoutineCommittedUnstartedBinding $dir $id} 'V3_ROUTINE_UNSTARTED_CURRENT_OPERATION_HOLD'
  $fixture.release_commit='b'*40
  foreach($phase in @('same-series.prepare.attempted','same-series.prepare.completed',
      'activate.attempted','rollback.attempted','same-series.restore.attempted','same-series.restore.completed')){
   $marker=$prefix+'.'+$phase+'.json'
   [IO.File]::WriteAllText($marker,'{}')
   try{Reject {Get-V3RoutineCommittedUnstartedBinding $dir $id} 'V3_ROUTINE_UNSTARTED_EFFECT_HOLD'}
   finally{Remove-Item -LiteralPath $marker}
  }
  Write-Output 'V3_COMMITTED_UNSTARTED_EFFECT_REJECTION_OFFLINE_PASS'
 }finally{Remove-Item -LiteralPath $dir -Recurse -Force}
}

& {
 . (Join-Path $root 'tools/v3-one-time-paper-same-series.ps1')
 $old=[pscustomobject]@{repo_sha=('a'*40);bundle_sha256=('a'*64);strategy_sha256=('b'*64);manifest_sha256=('c'*64)}
 $cloud=[pscustomobject]@{repo_sha=('d'*40);bundle_sha256=('d'*64);strategy_sha256=('e'*64);manifest_sha256=('f'*64)}
 $link=[pscustomobject]@{transition_sha256=('1'*64);approval_sha256=('2'*64);stop_receipt_sha256=('3'*64);release_packet_sha256=('4'*64);identity=$cloud}
 $t=[pscustomobject]@{previous=$old;previous_release_packet_sha256=('5'*64);committed_predecessor=$link}
 $r=[pscustomobject]@{same_series_runtime_transition=[pscustomobject]@{previous=$old;next=$cloud;previous_release_packet_sha256=('5'*64)};
  rebind_resolution=[pscustomobject]@{outcome='COMMITTED';transition_sha256=('1'*64);approval_sha256=('2'*64);stop_receipt_sha256=('3'*64);release_packet_sha256=('4'*64)}}
 Need ((Get-V3RoutineCloudPrevious $t).repo_sha -ceq $cloud.repo_sha) 'CORRECTIVE_CLOUD_IDENTITY'
 Assert-V3RoutineCommittedReader $r $t
 $r.rebind_resolution.outcome='NOT_EXECUTED'
 Reject {Assert-V3RoutineCommittedReader $r $t} 'V3_ROUTINE_COMMITTED_PREDECESSOR_READER_HOLD'
 $r.rebind_resolution.outcome='COMMITTED'
 $r.rebind_resolution.release_packet_sha256='9'*64
 Reject {Assert-V3RoutineCommittedReader $r $t} 'V3_ROUTINE_COMMITTED_PREDECESSOR_READER_HOLD'
 $r.rebind_resolution.release_packet_sha256='4'*64
 $r.same_series_runtime_transition.previous=$cloud
 Reject {Assert-V3RoutineCommittedReader $r $t} 'V3_ROUTINE_COMMITTED_PREDECESSOR_READER_HOLD'
 Need ((Get-V3RoutineCloudPrevious ([pscustomobject]@{previous=$old})).repo_sha -ceq $old.repo_sha) 'NORMAL_CLOUD_IDENTITY'
 Write-Output 'V3_COMMITTED_UNSTARTED_CLOUD_BINDING_OFFLINE_PASS'
}
