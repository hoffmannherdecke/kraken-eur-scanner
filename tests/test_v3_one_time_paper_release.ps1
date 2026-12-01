# Offline operator fault injection; never contacts a host, Cloud or task.
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$root=Split-Path $PSScriptRoot -Parent
Import-Module (Join-Path $root 'tools/v3-one-time-release-authorization.psm1') -Force
. (Join-Path $root 'tools/v3-one-time-paper-release.ps1')
function Need($x,$why){if(-not $x){throw $why}}
function Reject([scriptblock]$f,[string]$message){
 try{& $f;throw 'EXPECTED_REJECTION_MISSING'}catch{
  if($_.Exception.Message -notlike ('*'+$message+'*')){throw}
 }
}
foreach($file in @('tools/v3-one-time-paper-release.ps1','tools/v3-one-time-release.ps1')){
 $t=$null;$e=$null
 $null=[Management.Automation.Language.Parser]::ParseFile((Join-Path $root $file),[ref]$t,[ref]$e)
 Need ($e.Count -eq 0) 'PAPER_PARSE_FAILURE'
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
 Need ($null -ne $id -and $id.launcher_pid -eq 8008 -and $id.worker_pid -eq 16204) 'PINNED_VENV_WRITER_PAIR_NOT_ACCEPTED'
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
 $heartbeatBytes=[Text.Encoding]::UTF8.GetBytes((@{pid=16204;checked_at_utc=$now.ToString('o')}|ConvertTo-Json -Compress))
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
 $ctx=[pscustomobject]@{plan=@{};fence='fixture-fence'}
 $plan=[pscustomobject]@{previous_fence_sha256=(Get-V3ReleaseSha256 $fenceBytes);
  previous_writer_action_sha256=(Get-V3PaperTaskActionSha256 $action)}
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
 $plan|Add-Member -NotePropertyName previous_runtime_approval_sha256 -NotePropertyValue ('d'*64)
 $failureDetail=@{kind='ORIGINALHOST_READBACK_FAILURE_V1';category='POWERSHELL_REPORTED_FIXED_CODE';
  reported_code='V3_PAPER_ACTUAL_NATIVE_TASK_PROCESS_SOURCE_HOLD';returncode=1}
 $failedAt=[datetimeoffset]::UtcNow.AddHours(-1)
 $heartbeat=@{kind='V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1';status='HOLD';cycle_status='HOLD_FOLLOWUP_6H24H72H_VALUEERROR';
  pid=16204;series_id=$series;release_repo_sha=$t.previous.repo_sha;
  runtime_bundle_sha256=$t.previous.bundle_sha256;strategy_sha256=$t.previous.strategy_sha256;
  runtime_approval_sha256=$plan.previous_runtime_approval_sha256;runtime_scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';
  expires_at_utc=$null;paper_only=$true;orders=$false;real_money_actions=$false;
  checked_at_utc=$failedAt.ToString('o');failure_detail=$failureDetail}
 $err=@{kind='V3_ORIGINALHOST_LOCAL_ERROR_V2';pid=16204;series_id=$series;
  runtime_bundle_sha256=$t.previous.bundle_sha256;runtime_approval_sha256=$plan.previous_runtime_approval_sha256;
  phase='FOLLOWUP_6H24H72H';retry_at_utc=$null;checked_at_utc=$failedAt.AddMilliseconds(5).ToString('o');
  failure=$failureDetail;native=@{native_guard_failure=@{inventory_status='COMPLETE';read_failure=$null;failed_checks=@('AFTERCARE_READY')}}}
 $heartbeatBytes=[Text.Encoding]::UTF8.GetBytes(($heartbeat|ConvertTo-Json -Depth 10 -Compress))
 $readbackBytes=[Text.Encoding]::UTF8.GetBytes(($err|ConvertTo-Json -Depth 10 -Compress))
 $signedFailure=[pscustomobject]@{kind='V3_AFTERCARE_READY_FAILED_PREDECESSOR_V1';
  heartbeat_sha256=(Get-V3ReleaseSha256 $heartbeatBytes);readback_error_sha256=(Get-V3ReleaseSha256 $readbackBytes);
  last_task_result=1;last_run_utc=$fixture.lastRun.ToString('o')}
 $plan|Add-Member -NotePropertyName previous_failed_writer -NotePropertyValue $signedFailure
 Assert-V3SameSeriesFailedPredecessor $plan $t $writer $heartbeatBytes
 $fixture.lastResult=0
 Reject {Assert-V3SameSeriesFailedPredecessor $plan $t $writer $heartbeatBytes} 'V3_REBIND_FAILED_PREDECESSOR_NOT_ABSENT_HOLD'
 $fixture.lastResult=1
 $fixture.rows=@($child)
 Reject {Assert-V3SameSeriesFailedPredecessor $plan $t $writer $heartbeatBytes} 'V3_REBIND_FAILED_PREDECESSOR_NOT_ABSENT_HOLD'
 $fixture.rows=@()
 $pin=$signedFailure.heartbeat_sha256;$signedFailure.heartbeat_sha256=('0'*64)
 Reject {Assert-V3SameSeriesFailedPredecessor $plan $t $writer $heartbeatBytes} 'V3_REBIND_FAILED_PREDECESSOR_RECEIPT_DRIFT_HOLD'
 $signedFailure.heartbeat_sha256=$pin
 $err.native.native_guard_failure.failed_checks=@('AFTERCARE_READY','UNKNOWN_WORKER')
 $readbackBytes=[Text.Encoding]::UTF8.GetBytes(($err|ConvertTo-Json -Depth 10 -Compress))
 $signedFailure.readback_error_sha256=Get-V3ReleaseSha256 $readbackBytes
 Reject {Assert-V3SameSeriesFailedPredecessor $plan $t $writer $heartbeatBytes} 'V3_REBIND_FAILED_PREDECESSOR_CAUSE_OR_IDENTITY_HOLD'
 $err.native.native_guard_failure.failed_checks=@('AFTERCARE_READY')
 $err.checked_at_utc=$failedAt.AddSeconds(6).ToString('o')
 $readbackBytes=[Text.Encoding]::UTF8.GetBytes(($err|ConvertTo-Json -Depth 10 -Compress))
 $signedFailure.readback_error_sha256=Get-V3ReleaseSha256 $readbackBytes
 Reject {Assert-V3SameSeriesFailedPredecessor $plan $t $writer $heartbeatBytes} 'V3_REBIND_FAILED_PREDECESSOR_CHRONOLOGY_HOLD'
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
   if($Filter -cnotmatch '^ProcessId=([1-9][0-9]*)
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
 Need ($release.Contains('if($repeated -and -not $aftercareReady)') -and $release.Contains('Assert-V3PaperTaskPins $plan -AllowDisabledIntake -AllowRunningWriter') -and $release.Contains('Assert-V3PaperProcesses $plan -Absent') -and $release.Contains("Assert-V3PaperFence " + '$ctx' + " @('CLOUD_COMMITTED')")) 'HISTORICAL_DELAY_SAFETY_CONTEXT_LOST'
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
$expectedPaths=@($legacyPaths+$rbPaths)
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
 foreach($rel in $expectedPaths){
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
 $ctx=[pscustomobject]@{commit=('a'*40);authorization=@{claims=@{release_id='V3-ONETIME-test';bindings=@{reader_certificate_sha256=$pin;plan_sha256=('b'*64)}}}}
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
  approved_six_proof_release_packet_sha256=('a'*64);runtime_release_packet_file_sha256=(Get-V3ReleaseSha256 $packetBytes);
  six_external_original_e2e_proofs_approved=$true;
  successor_series_assignment=@{release_owner='https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/99';
   decision='ISSUED_FOR_EXACT_RUNTIME_RELEASE';independent_decision_reference='https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/99#issuecomment-1';
   successor_series_id=$sid;repo_sha=$commit;code_fingerprint_sha256=$plan.bundle_sha256;strategy_fingerprint_sha256=$plan.strategy_sha256};
  maintenance_release_repo_sha=$commit;maintenance_receipt_kind='V3_EXISTING_MINIPC_MAINTENANCE_ORIGINALHOST_ACK_V1';
  maintenance_receipt_sha256=('c'*64);maintenance_completed_at_utc=[datetimeoffset]::UtcNow.AddDays(-1).ToString('o');
  maintenance_cpu_bios_boot_thermal_originalhost_pass=$true;maintenance_windows_drivers_reboots_originalhost_pass=$true;
  maintenance_scripts_originalhost_source_ack_pass=$true;maintenance_v2r4_restart_and_aftercare_originalhost_pass=$true;
  paper_only=$true;real_money_actions=$false}
 $artifacts=@{'tools/a.ps1'=('a'*64);'tools/b.ps1'=('b'*64)}
 $claims=[ordered]@{kind='V3_ONE_TIME_RELEASE_AUTHORIZATION_V1';release_id=$id;scope='V3_PAPER_RUNTIME_REPEATED';
  base_commit='5b1789e349b157d06d3109c5f0ff10d95154bf81';release_commit=$commit;
  not_before_utc=[datetime]::UtcNow.AddSeconds(-5).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'");
  expires_at_utc=[datetime]::UtcNow.AddMinutes(5).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'");
  project_ref='nlgzjmqgwueojlyqmoru';computer_name='MINI-PC';trading_root='C:\Users\ADMIN\Trading';artifacts=$artifacts;
  bindings=@{reader_certificate_sha256=$pin;plan_sha256=$cloud.plan_sha256;
   host_receipt_sha256=(Get-V3ReleaseSha256 ([IO.File]::ReadAllBytes($cloudJson)));start_authority=$static}}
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
 Reject {Write-V3PaperReceipt (Join-Path $tmp 'attempt.json') @{state='RETRY'}} 'already exists'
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
 $request.new_v3_config=@{attack="'; DROP TABLE public.paper_series; --";unicode='ü'}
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
 function Read-V3ReleaseLocalBytes {return ,[byte[]](123,125)}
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
 $common=@{PackageRoot=$root;ExpectedReleaseCommit=('a'*40)}
 $oldPlan=$script:plan
 $script:plan=[pscustomobject]($script:plan.Clone())
 $script:plan | Add-Member NoteProperty supersession ([pscustomobject]@{
  prior_epoch_id='V3CAS-AUDIT-'+('8'*32);prior_commit=('a'*40);prior_source_sha256=('9'*64);prior_terminal_sha256=('1'*64);
  installed_cas_sha256=('2'*64);installed_issuer_sha256=('3'*64);installed_reader_sha256=('4'*64)})
 $script:plan.series_id='PAPER-V3-'+[datetimeoffset]::UtcNow.AddMinutes(-11).ToString("yyyyMMdd'T'HHmmss'Z'")
 $openPw=ConvertTo-SecureString 'OFFLINE-NOT-A-CREDENTIAL' -AsPlainText -Force
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperOpenEpoch -PostgresPassword $openPw @common} 'SUCCESSOR_SERIES_OUTSIDE_CAS_WINDOW'
 Need (@(Get-ChildItem -LiteralPath $tmp -Filter 'run*.epoch.attempted.json').Count -eq 0) 'EXPIRED_EPOCH_CREATED_DISPATCH_LATCH'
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
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperStop @common} 'already exists'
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
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperCas -PostgresPassword $pw @common} 'already exists'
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
 $script:runtime=@{claims=@{release_id='test';bindings=$runtimeBindings};approval_sha256=('9'*64);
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
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperActivate @common} 'already exists'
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
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperRollback @common} 'already exists'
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
 $l.state='Running';$l.heartbeat_fresh_for_role=$true
 $c.last_run_utc=$now.AddSeconds(-45).ToString('o');$c.heartbeat_fresh_for_role=$false
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 10) (R7Sync 60) $series $now
 Need ($d.lifecycle -ceq 'READY' -and $d.cloudsync -ceq 'RESTART_WAIT') 'R7_STAGGERED_CLOUDSYNC_RESTART_NOT_ISOLATED'
 $c.heartbeat_fresh_for_role=$true
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 10) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'READY' -and $d.cloudsync -ceq 'READY') 'R7_FRESH_AFTERCARE_NOT_RECOGNIZED'
 # Previous execution heartbeat is not current, even if its age is below 180 seconds.
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 125) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'RESTART_WAIT') 'R7_PRE_RESTART_HEARTBEAT_TREATED_AS_CURRENT'
 $l.last_run_utc=$now.AddSeconds(-181).ToString('o');$l.heartbeat_fresh_for_role=$false
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 200) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'RESTART_EVIDENCE_EXPIRED') 'R7_UNBOUNDED_RESTART_ACCEPTED'
 $l.last_run_utc=$now.AddSeconds(-900).ToString('o')
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 200) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'HISTORICAL_DELAY') 'R7_HISTORICAL_CURRENT_EXECUTION_CLASSIFICATION_LOST'
 $l.last_run_utc=$now.AddSeconds(-92).ToString('o')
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
   old{$life.checked_at_utc=$now.AddSeconds(-400).ToString('o')}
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
 Write-Output 'V3_R7_AFTERCARE_RESTART_CLASSIFICATION_OFFLINE_PASS'
}
){throw 'UNEXPECTED_PID_RECHECK_FILTER'}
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
 Need ($release.Contains('if($repeated -and -not $aftercareReady)') -and $release.Contains('Assert-V3PaperTaskPins $plan -AllowDisabledIntake -AllowRunningWriter') -and $release.Contains('Assert-V3PaperProcesses $plan -Absent') -and $release.Contains("Assert-V3PaperFence " + '$ctx' + " @('CLOUD_COMMITTED')")) 'HISTORICAL_DELAY_SAFETY_CONTEXT_LOST'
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
$expectedPaths=@($legacyPaths+$rbPaths)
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
 foreach($rel in $expectedPaths){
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
 $ctx=[pscustomobject]@{commit=('a'*40);authorization=@{claims=@{release_id='V3-ONETIME-test';bindings=@{reader_certificate_sha256=$pin;plan_sha256=('b'*64)}}}}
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
  approved_six_proof_release_packet_sha256=('a'*64);runtime_release_packet_file_sha256=(Get-V3ReleaseSha256 $packetBytes);
  six_external_original_e2e_proofs_approved=$true;
  successor_series_assignment=@{release_owner='https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/99';
   decision='ISSUED_FOR_EXACT_RUNTIME_RELEASE';independent_decision_reference='https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/99#issuecomment-1';
   successor_series_id=$sid;repo_sha=$commit;code_fingerprint_sha256=$plan.bundle_sha256;strategy_fingerprint_sha256=$plan.strategy_sha256};
  maintenance_release_repo_sha=$commit;maintenance_receipt_kind='V3_EXISTING_MINIPC_MAINTENANCE_ORIGINALHOST_ACK_V1';
  maintenance_receipt_sha256=('c'*64);maintenance_completed_at_utc=[datetimeoffset]::UtcNow.AddDays(-1).ToString('o');
  maintenance_cpu_bios_boot_thermal_originalhost_pass=$true;maintenance_windows_drivers_reboots_originalhost_pass=$true;
  maintenance_scripts_originalhost_source_ack_pass=$true;maintenance_v2r4_restart_and_aftercare_originalhost_pass=$true;
  paper_only=$true;real_money_actions=$false}
 $artifacts=@{'tools/a.ps1'=('a'*64);'tools/b.ps1'=('b'*64)}
 $claims=[ordered]@{kind='V3_ONE_TIME_RELEASE_AUTHORIZATION_V1';release_id=$id;scope='V3_PAPER_RUNTIME_REPEATED';
  base_commit='5b1789e349b157d06d3109c5f0ff10d95154bf81';release_commit=$commit;
  not_before_utc=[datetime]::UtcNow.AddSeconds(-5).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'");
  expires_at_utc=[datetime]::UtcNow.AddMinutes(5).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'");
  project_ref='nlgzjmqgwueojlyqmoru';computer_name='MINI-PC';trading_root='C:\Users\ADMIN\Trading';artifacts=$artifacts;
  bindings=@{reader_certificate_sha256=$pin;plan_sha256=$cloud.plan_sha256;
   host_receipt_sha256=(Get-V3ReleaseSha256 ([IO.File]::ReadAllBytes($cloudJson)));start_authority=$static}}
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
 Reject {Write-V3PaperReceipt (Join-Path $tmp 'attempt.json') @{state='RETRY'}} 'already exists'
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
 $request.new_v3_config=@{attack="'; DROP TABLE public.paper_series; --";unicode='ü'}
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
 function Read-V3ReleaseLocalBytes {return ,[byte[]](123,125)}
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
 $common=@{PackageRoot=$root;ExpectedReleaseCommit=('a'*40)}
 $oldPlan=$script:plan
 $script:plan=[pscustomobject]($script:plan.Clone())
 $script:plan | Add-Member NoteProperty supersession ([pscustomobject]@{
  prior_epoch_id='V3CAS-AUDIT-'+('8'*32);prior_commit=('a'*40);prior_source_sha256=('9'*64);prior_terminal_sha256=('1'*64);
  installed_cas_sha256=('2'*64);installed_issuer_sha256=('3'*64);installed_reader_sha256=('4'*64)})
 $script:plan.series_id='PAPER-V3-'+[datetimeoffset]::UtcNow.AddMinutes(-11).ToString("yyyyMMdd'T'HHmmss'Z'")
 $openPw=ConvertTo-SecureString 'OFFLINE-NOT-A-CREDENTIAL' -AsPlainText -Force
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperOpenEpoch -PostgresPassword $openPw @common} 'SUCCESSOR_SERIES_OUTSIDE_CAS_WINDOW'
 Need (@(Get-ChildItem -LiteralPath $tmp -Filter 'run*.epoch.attempted.json').Count -eq 0) 'EXPIRED_EPOCH_CREATED_DISPATCH_LATCH'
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
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperStop @common} 'already exists'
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
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperCas -PostgresPassword $pw @common} 'already exists'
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
 $script:runtime=@{claims=@{release_id='test';bindings=$runtimeBindings};approval_sha256=('9'*64);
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
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperActivate @common} 'already exists'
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
 Reject {Invoke-V3OneTimePaperRelease -Mode PaperRollback @common} 'already exists'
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
 $l.state='Running';$l.heartbeat_fresh_for_role=$true
 $c.last_run_utc=$now.AddSeconds(-45).ToString('o');$c.heartbeat_fresh_for_role=$false
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 10) (R7Sync 60) $series $now
 Need ($d.lifecycle -ceq 'READY' -and $d.cloudsync -ceq 'RESTART_WAIT') 'R7_STAGGERED_CLOUDSYNC_RESTART_NOT_ISOLATED'
 $c.heartbeat_fresh_for_role=$true
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 10) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'READY' -and $d.cloudsync -ceq 'READY') 'R7_FRESH_AFTERCARE_NOT_RECOGNIZED'
 # Previous execution heartbeat is not current, even if its age is below 180 seconds.
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 125) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'RESTART_WAIT') 'R7_PRE_RESTART_HEARTBEAT_TREATED_AS_CURRENT'
 $l.last_run_utc=$now.AddSeconds(-181).ToString('o');$l.heartbeat_fresh_for_role=$false
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 200) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'RESTART_EVIDENCE_EXPIRED') 'R7_UNBOUNDED_RESTART_ACCEPTED'
 $l.last_run_utc=$now.AddSeconds(-900).ToString('o')
 $d=Get-V3PaperAftercareRestartDiagnostic $observed (R7Life 200) (R7Sync 20) $series $now
 Need ($d.lifecycle -ceq 'HISTORICAL_DELAY') 'R7_HISTORICAL_CURRENT_EXECUTION_CLASSIFICATION_LOST'
 $l.last_run_utc=$now.AddSeconds(-92).ToString('o')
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
   old{$life.checked_at_utc=$now.AddSeconds(-400).ToString('o')}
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
 Write-Output 'V3_R7_AFTERCARE_RESTART_CLASSIFICATION_OFFLINE_PASS'
}
