# Same-series extension of the existing signed #99 Paper operator.
# Dot-source only after originalhost, CMS, admission, inventory and lease checks.
# No entry point, new task, credential, service or automatic retry.
# The verified native installation already owns the inventory and manifest.
# Publish only the fixed invocation, never a second operation or recovery state.
function Set-V3RoutineFixedEntry([string]$Root,[hashtable]$Inventory,[string]$ManifestPin='', [switch]$Initialize) {
 $entry=Join-Path (Join-Path $env:USERPROFILE 'Downloads') 'R7.ps1'
 $marker='# R7 installed operator convenience entry'
 if(Test-Path -LiteralPath $entry){
  $old=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes $entry)).TrimStart([char]0xfeff)
  if(($old -split '\r?\n',2)[0] -cne $marker){throw 'V3_ENTRY_INSTALLED_OPERATOR_HOLD'}
 }elseif(-not $Initialize){return}
 $tokens=$null;$errors=$null
 $ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $Root 'tools/v3-paper-operation.ps1'),[ref]$tokens,[ref]$errors)
 if(@($errors).Count -or 'FixedEntry' -cnotin @($ast.ParamBlock.Parameters|ForEach-Object {$_.Name.VariablePath.UserPath})){return}
 $body=@($marker,
  'param([Parameter(Mandatory=$true)][string]$Mode,[string]$ParameterContractJson,[string]$CaFile,[switch]$RollbackReadOnly)',
  '$ErrorActionPreference=''Stop''',
  ('$root='''+$Root.Replace("'","''")+'''' ))
 # Only bootstrap pins before execution; the native entry verifies the whole package.
 $pins=@{}
 foreach($rel in @('tools/v3-paper-operation.ps1','tools/v3-one-time-release-authorization.psm1','tools/v3-one-time-paper-same-series.ps1','tools/v3-one-time-paper-release.ps1','tools/v3-one-time-release.ps1')){
  $pins[$rel]=[string]$Inventory[$rel]
 }
 if($ManifestPin){
  if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $Root 'v3-paper-inactive-source-manifest.json') 131072)) -cne $ManifestPin){throw 'V3_ENTRY_INSTALLED_OPERATOR_HOLD'}
  $pins['v3-paper-inactive-source-manifest.json']=$ManifestPin
 }elseif(-not $Initialize){throw 'V3_ENTRY_INSTALLED_OPERATOR_HOLD'}
 foreach($rel in $pins.Keys|Sort-Object){
  if($pins[$rel] -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ENTRY_INSTALLED_OPERATOR_HOLD'}
  $body+=('if((Get-FileHash -LiteralPath (Join-Path $root '''+$rel+''') -Algorithm SHA256).Hash -ine '''+$pins[$rel]+'''){throw ''V3_ENTRY_INSTALLED_OPERATOR_HOLD''}')
 }
 $body+='& (Join-Path $root ''tools/v3-paper-operation.ps1'') @PSBoundParameters -FixedEntry'
 $bytes=[Text.UTF8Encoding]::new($false).GetBytes(($body -join [Environment]::NewLine)+[Environment]::NewLine)
 if(-not (Test-Path -LiteralPath $entry)){Write-V3RoutineNewBytes $entry $bytes;return}
 if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $entry)) -ceq (Get-V3ReleaseSha256 $bytes)){return}
 $tmp=$entry+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
 try{Write-V3RoutineNewBytes $tmp $bytes;[IO.File]::Replace($tmp,$entry,[NullString]::Value)}
 finally{if([IO.File]::Exists($tmp)){[IO.File]::Delete($tmp)}}
}
function Read-V3SameSeriesStage([string]$Root,$Identity) {
 $raw=Read-V3ReleaseLocalBytes (Join-Path $Root 'v3-paper-inactive-source-manifest.json') 131072
 if((Get-V3ReleaseSha256 $raw) -cne [string]$Identity.manifest_sha256){throw 'V3_REBIND_MANIFEST_HOLD'}
 $m=[Text.UTF8Encoding]::new($false,$true).GetString($raw)|ConvertFrom-Json -ErrorAction Stop
 if([string]$m.source_git_sha -cne [string]$Identity.repo_sha -or
    @($m.source_manifest).Count -lt 1 -or @($m.source_manifest).Count -gt 256){throw 'V3_REBIND_INVENTORY_HOLD'}
 $seen=@{}
 foreach($row in $m.source_manifest){
  $rel=[string]$row.relative_path
  if($rel -cnotmatch '^[A-Za-z0-9_./-]+$' -or $rel.StartsWith('/') -or
     ($rel.Split('/') -contains '..') -or $seen.ContainsKey($rel) -or
     [string]$row.sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_INVENTORY_PATH_HOLD'}
  $seen[$rel]=[string]$row.sha256
  if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $Root $rel) 1048576)) -cne [string]$row.sha256){
   throw 'V3_REBIND_INVENTORY_BYTES_HOLD'
  }
 }
 return $seen
}
function Read-V3SameSeriesTradingBytes([string]$Path,[int]$Limit=65536) {
 if(-not $Path.StartsWith('C:\Users\ADMIN\Trading\',[StringComparison]::OrdinalIgnoreCase) -or
    $Path -cne [IO.Path]::GetFullPath($Path)){throw 'V3_REBIND_LOCAL_TRADING_PATH_HOLD'}
 return ,(Read-V3ReleaseLocalBytes $Path $Limit)
}
function Get-V3SameSeriesWriterProcesses {
 Get-V3PaperNativeWriterProcesses
}
function Assert-V3SameSeriesHost($OldContext,$Plan,[switch]$Stopped,[switch]$AlreadyFailed,$Heartbeat=$null,[switch]$IncludeLiveIdentity) {
 if($Stopped -and $AlreadyFailed){throw 'V3_REBIND_STOP_MODE_HOLD'}
 $identity=$null
 Assert-V3PaperTaskPins $OldContext.plan -AllowDisabledIntake -AllowRunningWriter:(-not $Stopped)
 Assert-V3PaperProcesses $OldContext.plan -Absent
 Assert-V3PaperNoCompetingTasks
 $null=Assert-V3PaperFence $OldContext @('CLOUD_COMMITTED')
 if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $OldContext.fence)) -cne [string]$Plan.previous_fence_sha256){
  throw 'V3_REBIND_ORIGINAL_FENCE_BYTES_HOLD'
 }
 foreach($name in @('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')){
  $task=Get-ScheduledTask -TaskPath '\' -TaskName $name
  if($task.State -cne 'Disabled' -or $task.Settings.Enabled -ne $false){throw 'V3_REBIND_OLD_INTAKE_HOLD'}
 }
 $writer=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
 if(@($writer.Actions).Count -ne 1 -or $writer.Settings.RestartCount -ne 0 -or
    [string]$writer.Settings.MultipleInstances -cne 'IgnoreNew' -or
    [string]$writer.Settings.ExecutionTimeLimit -cne 'PT0S' -or
    (Get-V3PaperTaskActionSha256 $writer.Actions[0]) -cne [string]$Plan.previous_writer_action_sha256){
  throw 'V3_REBIND_WRITER_TASK_HOLD'
 }
 if($Stopped){
  $workers=@(Get-V3SameSeriesWriterProcesses)
  if($writer.State -cne 'Disabled' -or $writer.Settings.Enabled -ne $false -or $workers.Count){
   throw 'V3_REBIND_STOP_NOT_CONFIRMED_HOLD'
  }
 }elseif($AlreadyFailed){
  if($writer.State -cne 'Ready' -or $writer.Settings.Enabled -ne $true -or
     @(Get-V3SameSeriesWriterProcesses).Count -ne 0){
   throw 'V3_REBIND_FAILED_PREDECESSOR_NOT_ABSENT_HOLD'
  }
 }else{
  if($writer.State -cne 'Running' -or $writer.Settings.Enabled -ne $true){
   throw 'V3_REBIND_RUNNING_WRITER_IDENTITY_HOLD'
  }
  if($null -eq $Heartbeat){$Heartbeat=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json')}
  $identity=if($IncludeLiveIdentity){
   Get-V3PaperBoundStopIdentity $writer.Actions[0] $Heartbeat $OldContext.plan ([string]$Plan.previous_runtime_approval_sha256) (Get-ScheduledTaskInfo -TaskName $writer.TaskName -TaskPath '\' -ErrorAction Stop)
  }else{Get-V3PaperLiveWriterIdentity $writer.Actions[0] $Heartbeat $OldContext.plan ([string]$OldContext.commit) ([string]$Plan.previous_runtime_approval_sha256) $null}
  if($null -eq $identity){throw 'V3_REBIND_RUNNING_WRITER_IDENTITY_HOLD'}
 }
 if($IncludeLiveIdentity){return [pscustomobject]@{task=$writer;identity=$identity}}
 return $writer
}
# Historical HOLD is evidence, never authority or current health.
# Only the exact original-bound predecessor in a new signed plan qualifies.
function Convert-V3SameSeriesFailureUtc($Value) {
 # Windows PowerShell returns ISO strings; newer PowerShell may deserialize
 # timezone-qualified JSON timestamps as DateTime. Neither admits a
 # timezone-less value.
 if($Value -is [datetimeoffset]){return $Value.ToUniversalTime()}
 if($Value -is [datetime] -and $Value.Kind -ne [DateTimeKind]::Unspecified){
  return ([datetimeoffset]$Value).ToUniversalTime()
 }
 if($Value -is [string] -and $Value -cmatch '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,7})?(?:Z|\+00:00)$'){
  return [datetimeoffset]::Parse($Value)
 }
 throw 'V3_REBIND_FAILED_PREDECESSOR_CHRONOLOGY_HOLD'
}
# General forward-only recovery: exact signed original binding; never
# approve a failure merely because the writer is absent.
function Assert-V3OriginalBoundFailurePlan($Failure) {
 if($null -eq $Failure -or
    (@($Failure.PSObject.Properties.Name|Sort-Object)-join '|') -cne 'heartbeat_sha256|kind|last_run_utc|last_task_result|observation_sha256|readback_error_sha256' -or
    [string]$Failure.kind -cnotin @('V3_ORIGINAL_BOUND_FAILED_PREDECESSOR_V1','V3_ORIGINAL_BOUND_STOPPED_PREDECESSOR_V1') -or
    [string]$Failure.heartbeat_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$Failure.observation_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    ($null -ne $Failure.readback_error_sha256 -and [string]$Failure.readback_error_sha256 -cnotmatch '^[a-f0-9]{64}$') -or
    ($Failure.last_task_result -isnot [int] -and $Failure.last_task_result -isnot [long]) -or
    [long]$Failure.last_task_result -lt 0 -or [long]$Failure.last_task_result -gt 4294967295 -or
    ((([string]$Failure.kind -ceq 'V3_ORIGINAL_BOUND_STOPPED_PREDECESSOR_V1') -and $Failure.last_task_result -notin @(0,267014)) -or
     (([string]$Failure.kind -ceq 'V3_ORIGINAL_BOUND_FAILED_PREDECESSOR_V1') -and $Failure.last_task_result -eq 0))){
  throw 'V3_ORIGINAL_BOUND_FAILED_PLAN_HOLD'
 }
 $null=Convert-V3SameSeriesFailureUtc $Failure.last_run_utc
}
function Assert-V3OriginalBoundFailurePacket($Failure,$PacketFailure) {
 Assert-V3OriginalBoundFailurePlan $Failure
 Assert-V3OriginalBoundFailurePlan $PacketFailure
 foreach($key in @('kind','heartbeat_sha256','readback_error_sha256','observation_sha256','last_run_utc','last_task_result')){
  if([string]$Failure.$key -cne [string]$PacketFailure.$key){throw 'V3_ORIGINAL_BOUND_FAILED_PACKET_PLAN_MISMATCH_HOLD'}
 }
}
function Assert-V3SameSeriesFailedPredecessor($Plan,$Transition,$Writer,[byte[]]$HeartbeatBytes,[switch]$Stopped) {
 $failure=$Plan.previous_failed_writer
 Assert-V3OriginalBoundFailurePlan $failure
 $clean=[string]$failure.kind -ceq 'V3_ORIGINAL_BOUND_STOPPED_PREDECESSOR_V1'
 $last=Convert-V3SameSeriesFailureUtc $failure.last_run_utc
 $info=Get-ScheduledTaskInfo -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
 $state=if($Stopped){'Disabled'}else{'Ready'}
 if($Writer.State -cne $state -or $Writer.Settings.Enabled -ne (-not $Stopped) -or
    [long]$info.LastTaskResult -ne [long]$failure.last_task_result -or
    ([datetimeoffset]$info.LastRunTime).ToUniversalTime() -ne $last -or
    @(Get-V3SameSeriesWriterProcesses).Count){
  throw 'V3_ORIGINAL_BOUND_FAILED_TASK_DRIFT_HOLD'
 }
 if((Get-V3ReleaseSha256 $HeartbeatBytes) -cne [string]$failure.heartbeat_sha256){throw 'V3_ORIGINAL_BOUND_FAILED_HEARTBEAT_DRIFT_HOLD'}
 $hb=Read-V3ReleaseJson -ObjectScopedKeys $HeartbeatBytes
 $null=Assert-V3RoutineFailedObservationIdentity $hb $Transition $Plan $last ([datetimeoffset]::UtcNow)
 if($clean){
  if(-not (Test-V3PaperCleanStopResult $info $hb) -or
     (Test-Path -LiteralPath (Join-Path 'C:\Users\ADMIN\Trading\State' ('v3-paper-routine-stop-'+[int]$hb.pid+'.json')))){throw 'V3_ORIGINAL_BOUND_CLEAN_STOP_HEARTBEAT_HOLD'}
 }elseif([string]$hb.status -cne 'HOLD' -or $hb.operating_level -ne 4 -or [string]$hb.cycle_status -cnotmatch '^HOLD_'){
  throw 'V3_ORIGINAL_BOUND_FAILED_TERMINAL_HEARTBEAT_HOLD'
 }
 $errorPath='C:\Users\ADMIN\Trading\State\v3-paper-originalhost-readback-error.json'
 if($null -eq $failure.readback_error_sha256){
  if(Test-Path -LiteralPath $errorPath){throw 'V3_ORIGINAL_BOUND_FAILED_ERROR_APPEARED_HOLD'}
 }elseif((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $errorPath)) -cne [string]$failure.readback_error_sha256){
  throw 'V3_ORIGINAL_BOUND_FAILED_ERROR_DRIFT_HOLD'
 }
 $root=Split-Path ([string]$Plan.release_packet_path) -Parent
 $path=Join-Path $root ('failed-predecessor-observation-'+[string]$failure.observation_sha256+'.json')
 $raw=Read-V3SameSeriesTradingBytes $path 16384
 if((Get-V3ReleaseSha256 $raw) -cne [string]$failure.observation_sha256){throw 'V3_ORIGINAL_BOUND_FAILED_OBSERVATION_DRIFT_HOLD'}
 $obs=Read-V3ReleaseJson -ObjectScopedKeys $raw
 if([string]$obs.kind -cne 'V3_ROUTINE_FAILED_PREDECESSOR_ORIGINAL_OBSERVATION_V1' -or
    [string]$obs.status -cne $(if($clean){'STOPPED_PREDECESSOR_ORIGINALS_READY_NOT_AUTHORIZED'}else{'FAILED_PREDECESSOR_ORIGINALS_READY_NOT_AUTHORIZED'}) -or
    [string]$obs.last_heartbeat_status -cne [string]$hb.status -or
    ($clean -and ($obs.current_error_correlated -isnot [bool] -or $obs.current_error_correlated)) -or
    [string]$obs.proposed_release_commit -cne [string]$Plan.repo_sha -or
    [string]$obs.series_id -cne [string]$Plan.series_id -or
    [string]$obs.previous_release_packet_sha256 -cne [string]$Transition.previous_release_packet_sha256 -or
    [string]$obs.heartbeat_sha256 -cne [string]$failure.heartbeat_sha256 -or
    [string]$obs.error_sha256 -cne [string]$failure.readback_error_sha256 -or
    [string]$obs.last_run_utc -cne [string]$failure.last_run_utc -or
    [long]$obs.last_task_result -ne [long]$failure.last_task_result -or
    $obs.native_writer_absent -isnot [bool] -or -not $obs.native_writer_absent -or
    $obs.recovery_authorized -isnot [bool] -or $obs.recovery_authorized){
  throw 'V3_ORIGINAL_BOUND_FAILED_OBSERVATION_BINDING_HOLD'
 }
 foreach($key in @('previous_plan_sha256','previous_runtime_spec_sha256','previous_runtime_approval_sha256',
  'previous_admission_sha256','previous_fence_sha256','previous_writer_action_sha256')){
  if([string]$obs.$key -cne [string]$Plan.$key){throw 'V3_ORIGINAL_BOUND_FAILED_ORIGINAL_PIN_HOLD'}
 }
}

# A completed previous same-series CAS followed by a failed pre-heartbeat
# activation is forward-only. The previous activation/prepare/CAS receipts
# remain immutable. A new signed plan may attest the already-disabled task;
# it must never enable the failed predecessor just to satisfy STOP.
function Assert-V3SameSeriesFailedActivation($Context,$Plan,$Transition,$Reader,[string]$PackageRoot,$Writer) {
 $failure=$Plan.previous_failed_activation
 $keys=@('kind','previous_release_id','activation_sha256','prepared_sha256','heartbeat_sha256','readback_error_sha256','last_run_utc','last_task_result')
 if($null -eq $failure -or @($failure.PSObject.Properties).Count -ne $keys.Count -or
    @($failure.PSObject.Properties.Name|Where-Object {$_ -cnotin $keys}).Count -or
    [string]$failure.kind -cne 'V3_SAME_SERIES_FAILED_ACTIVATION_DISABLED_V1' -or
    [string]$failure.previous_release_id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or
    [string]$failure.previous_release_id -ceq [string]$Context.authorization.claims.release_id -or
    ($failure.last_task_result -isnot [int] -and $failure.last_task_result -isnot [long]) -or
    $failure.last_task_result -notin @(1,267014) -or $null -ne $Plan.PSObject.Properties['previous_failed_writer']){
  throw 'V3_REBIND_FAILED_ACTIVATION_SIGNED_EVIDENCE_HOLD'
 }
 foreach($key in @('activation_sha256','prepared_sha256','heartbeat_sha256','readback_error_sha256')){
  if([string]$failure.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_FAILED_ACTIVATION_PIN_HOLD'}
 }
 foreach($key in @('previous_admission_sha256','previous_runtime_spec_sha256')){
  if([string]$Plan.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_FAILED_ACTIVATION_PIN_HOLD'}
 }
 $lastRun=Convert-V3SameSeriesFailureUtc $failure.last_run_utc
 $info=Get-ScheduledTaskInfo -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
 if($Writer.State -cne 'Disabled' -or $Writer.Settings.Enabled -ne $false -or
    [long]$info.LastTaskResult -ne [long]$failure.last_task_result -or
    ([datetimeoffset]$info.LastRunTime).ToUniversalTime() -ne $lastRun -or
    $lastRun -gt [datetimeoffset]::UtcNow -or @(Get-V3SameSeriesWriterProcesses).Count){
  throw 'V3_REBIND_FAILED_ACTIVATION_NOT_ABSENT_HOLD'
 }
 $old=$Context.plan;$boot=$old.runtime_bootstrap
 $oldRb=$old.same_series_runtime_transition_binding
 if($null -eq $oldRb -or
    [string]$oldRb.release_packet_sha256 -cne [string]$Transition.previous_release_packet_sha256 -or
    [string]$Reader.runtime_transition_release_packet_sha256 -cne [string]$oldRb.release_packet_sha256){
  throw 'V3_REBIND_FAILED_ACTIVATION_PREVIOUS_CAS_HOLD'
 }
 foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
  $wireKey=if($key -ceq 'transition_sha256'){'runtime_transition_sha256'}else{'runtime_transition_'+$key}
  if([string]$oldRb.$key -cnotmatch '^[a-f0-9]{64}$' -or [string]$Reader.$wireKey -cne [string]$oldRb.$key){
   throw 'V3_REBIND_FAILED_ACTIVATION_PREVIOUS_CAS_HOLD'
  }
 }
 $oldRoot=Join-Path (Split-Path $PackageRoot -Parent) ('V3Paper-INACTIVE-'+([string]$Transition.previous.repo_sha).Substring(0,12))
 $inv=Get-V3PaperReleaseInventory $oldRoot
 $files=Read-V3SameSeriesStage $oldRoot $Transition.previous
 foreach($rel in $inv.Keys){
  if(-not $files.ContainsKey($rel) -or $files[$rel] -cne $inv[$rel]){throw 'V3_REBIND_FAILED_ACTIVATION_ARTIFACT_HOLD'}
 }
 $leases=Open-V3ReleasePackageReadLease $oldRoot $inv
 try{
  # Reauthenticate the retained prior unbounded authority, not a fresh start.
  $admission=Read-V3SameSeriesTradingBytes $boot.admission_json
  $pin=Assert-V3ReleaseAuthorityAdmission $admission $Plan.previous_admission_sha256 $old.repo_sha -AllowPaperRoutineAdmission
  $raw=Read-V3SameSeriesTradingBytes $boot.approval_json
  if((Get-V3ReleaseSha256 $raw) -cne [string]$Plan.previous_runtime_approval_sha256){throw 'V3_REBIND_FAILED_ACTIVATION_PRIOR_AUTHORITY_HOLD'}
  $runtime=Assert-V3OneTimeReleaseAuthorization -Payload $raw -Cms (Read-V3SameSeriesTradingBytes $boot.approval_cms 32768) -ReviewedAuthorityCertificateSha256 $pin -Scope 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -ExpectedReleaseCommit $old.repo_sha -ExpectedArtifacts $inv
  $b=$runtime.claims.bindings
  if([string]$runtime.claims.release_id -cne [string]$failure.previous_release_id -or
     [string]$b.plan_sha256 -cne [string]$Plan.previous_plan_sha256 -or
     [string]$b.runtime_spec_sha256 -cne [string]$Plan.previous_runtime_spec_sha256 -or
     [string]$b.same_series_prepared_receipt_sha256 -cne [string]$failure.prepared_sha256){
   throw 'V3_REBIND_FAILED_ACTIVATION_PRIOR_AUTHORITY_HOLD'
  }
  $spec=Read-V3PaperPinnedJson $Plan.previous_runtime_spec_path $Plan.previous_runtime_spec_sha256
  Assert-V3PaperRuntimeSpec $spec $old
  if([string]$spec.kind -cne 'V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1' -or
     [string]$spec.paper_plan -cne [string]$Plan.previous_plan_path){throw 'V3_REBIND_FAILED_ACTIVATION_PRIOR_SPEC_HOLD'}
  $priorCtx=[pscustomobject]@{authorization=$runtime;commit=$old.repo_sha;plan=$old;fence=$Context.fence}
  $prior=Read-V3PaperIndependentReceipt $priorCtx $boot.host_receipt $boot.host_cms $b.host_receipt_sha256
  $null=Get-V3PaperRepeatedStart $priorCtx $spec $prior
  # The existing preparation guard checks both durable CAS latches, the
  # prepared receipt, the actual disabled XML, action and committed fence.
  $a=Assert-V3SameSeriesActivationPrepared $priorCtx $Reader
  $activationPath=$a.base+'.activate.attempted.json'
  $activationRaw=Read-V3ReleaseLocalBytes $activationPath
  if((Get-V3ReleaseSha256 $activationRaw) -cne [string]$failure.activation_sha256){throw 'V3_REBIND_FAILED_ACTIVATION_LATCH_HOLD'}
  $activation=Read-V3ReleaseJson -ObjectScopedKeys $activationRaw
  if([string]$activation.approval_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
     [string]$activation.runtime_approval_sha256 -cne [string]$runtime.approval_sha256 -or
     [string]$activation.post_cas_receipt_sha256 -cne [string]$b.host_receipt_sha256){
   throw 'V3_REBIND_FAILED_ACTIVATION_LATCH_HOLD'
  }
  $hbRaw=Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json'
  $errRaw=Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-originalhost-readback-error.json'
  if((Get-V3ReleaseSha256 $hbRaw) -cne [string]$failure.heartbeat_sha256 -or
     (Get-V3ReleaseSha256 $errRaw) -cne [string]$failure.readback_error_sha256){
   throw 'V3_REBIND_FAILED_ACTIVATION_HISTORICAL_RECEIPT_DRIFT_HOLD'
  }
  $hb=Read-V3ReleaseJson -ObjectScopedKeys $hbRaw
  $err=Read-V3ReleaseJson -ObjectScopedKeys $errRaw
  $h=Convert-V3SameSeriesFailureUtc $hb.checked_at_utc
  $e=Convert-V3SameSeriesFailureUtc $err.checked_at_utc
  $ancestor=$Reader.same_series_runtime_transition.previous
  $historicalIdentityMatches=(
     [string]$hb.release_repo_sha -ceq [string]$ancestor.repo_sha -and
     [string]$hb.runtime_bundle_sha256 -ceq [string]$ancestor.bundle_sha256 -and
     [string]$hb.strategy_sha256 -ceq [string]$ancestor.strategy_sha256)
  # If an intervening released writer also failed before any heartbeat, the
  # previously CMS-bound plan and committed STOP receipt already attest the
  # original historical bytes. Never count them as the new writer's health.
  if(-not $historicalIdentityMatches -and $null -ne $a.PSObject.Properties['pre'] -and
     $null -ne $a.PSObject.Properties['stop'] -and
     $null -ne $a.pre.PSObject.Properties['previous_failed_activation'] -and
     $null -ne $a.stop.PSObject.Properties['failed_activation_no_restart'] -and
     $a.stop.failed_activation_no_restart -eq $true){
   $priorFailure=$a.pre.previous_failed_activation
   if($null -ne $priorFailure -and
      [string]$priorFailure.kind -ceq 'V3_SAME_SERIES_FAILED_ACTIVATION_DISABLED_V1' -and
      [string]$priorFailure.previous_release_id -cne [string]$failure.previous_release_id -and
      [string]$priorFailure.heartbeat_sha256 -ceq [string]$failure.heartbeat_sha256 -and
      [string]$priorFailure.readback_error_sha256 -ceq [string]$failure.readback_error_sha256){
    $priorRun=Convert-V3SameSeriesFailureUtc $priorFailure.last_run_utc
    $historicalIdentityMatches=($h -lt $priorRun -and $e -lt $priorRun -and $priorRun -lt $lastRun)
   }
  }
  # A released writer can fail after publishing its own HOLD heartbeat.
  # Authenticate that exact failed runtime and error, never a healthy heartbeat
  # or an unrelated process. The signed prior authority, disabled task and
  # immutable activation latch were already checked above.
  $currentFailedHeartbeatMatches=(
     $null -ne $hb.PSObject.Properties['status'] -and
     [string]$hb.status -ceq 'HOLD' -and
     [string]$hb.release_repo_sha -ceq [string]$Transition.previous.repo_sha -and
     [string]$hb.runtime_bundle_sha256 -ceq [string]$Transition.previous.bundle_sha256 -and
     [string]$hb.strategy_sha256 -ceq [string]$Transition.previous.strategy_sha256 -and
     [string]$hb.runtime_approval_sha256 -ceq [string]$runtime.approval_sha256 -and
     $null -ne $hb.PSObject.Properties['pid'] -and
     $null -ne $err.PSObject.Properties['pid'] -and
     $null -ne $err.PSObject.Properties['phase'] -and
     $null -ne $err.PSObject.Properties['failure'] -and
     $null -ne $err.failure -and
     $null -ne $err.failure.PSObject.Properties['reported_code'] -and
     $null -ne $err.PSObject.Properties['retry_at_utc'] -and
     [int]$hb.pid -gt 0 -and [int]$err.pid -eq [int]$hb.pid -and
     [string]$err.phase -ceq 'FOLLOWUP_6H24H72H' -and
     [string]$err.failure.reported_code -ceq 'V3_PAPER_PROCESS_IDENTITY_HOLD' -and
     $null -eq $err.retry_at_utc -and
     $h -ge $lastRun -and $e -ge $h -and $e -le [datetimeoffset]::UtcNow)
  # PR813 actually started but its activation operator terminated it at
  # the 150s HEALTHY-only timeout. Preserve the unchanged PR812 error;
  # never describe it as a new PR813 writer error.
  if($failure.last_task_result -eq 267014){
   if([string]$Transition.previous.repo_sha -cne '3e305a63e3d64453674220550a924dd576de89fd' -or
      [string]$Transition.previous_release_packet_sha256 -cne '8028448c1456ca7d684006e8bea32eb48acc2e8916c91a73fc7de1f2ae6205e0' -or
      [string]$failure.previous_release_id -cne 'V3-ONETIME-a46b50951c7144d5876ccbbd7f78a07e' -or
      -not (Test-V3PaperDeferredFollowupStartHeartbeat $hb) -or
      [string]$hb.kind -cne 'V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1' -or
      [string]$hb.series_id -cne [string]$Transition.series_id -or
      [string]$hb.release_repo_sha -cne [string]$Transition.previous.repo_sha -or
      [string]$hb.runtime_bundle_sha256 -cne [string]$Transition.previous.bundle_sha256 -or
      [string]$hb.strategy_sha256 -cne [string]$Transition.previous.strategy_sha256 -or
      [string]$hb.runtime_approval_sha256 -cne [string]$runtime.approval_sha256 -or
      $hb.paper_only -ne $true -or $hb.orders -ne $false -or $hb.real_money_actions -ne $false -or
      $null -ne $hb.expires_at_utc -or [int]$hb.pid -le 0 -or
      $h -lt $lastRun -or $h -gt $lastRun.AddSeconds(150) -or $h -gt [datetimeoffset]::UtcNow -or
      $null -eq $a.PSObject.Properties['pre'] -or
      $null -eq $a.pre.PSObject.Properties['previous_failed_activation'] -or
      $null -eq $a.pre.PSObject.Properties['previous_runtime_approval_sha256']){
    throw 'V3_REBIND_OPERATOR_TERMINATED_RESTRICTED_START_HOLD'
   }
   $priorFailure=$a.pre.previous_failed_activation
   if($null -eq $priorFailure -or
      [string]$priorFailure.kind -cne 'V3_SAME_SERIES_FAILED_ACTIVATION_DISABLED_V1' -or
      [string]$priorFailure.previous_release_id -ceq [string]$failure.previous_release_id -or
      [string]$priorFailure.readback_error_sha256 -cne [string]$failure.readback_error_sha256 -or
      [string]$err.kind -cne 'V3_ORIGINALHOST_LOCAL_ERROR_V2' -or
      [string]$err.series_id -cne [string]$hb.series_id -or
      [string]$err.runtime_bundle_sha256 -cne [string]$ancestor.bundle_sha256 -or
      [string]$err.runtime_approval_sha256 -cne [string]$a.pre.previous_runtime_approval_sha256 -or
      $e -lt (Convert-V3SameSeriesFailureUtc $priorFailure.last_run_utc) -or $e -ge $lastRun){
    throw 'V3_REBIND_OPERATOR_TERMINATED_HISTORICAL_ERROR_HOLD'
   }
  }else{
   if([string]$hb.kind -cne 'V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1' -or
      [string]$hb.series_id -cne [string]$Transition.series_id -or
      -not ($historicalIdentityMatches -or $currentFailedHeartbeatMatches) -or
      $hb.paper_only -ne $true -or $hb.orders -ne $false -or $hb.real_money_actions -ne $false -or
      [string]$err.kind -cne 'V3_ORIGINALHOST_LOCAL_ERROR_V2' -or
      [string]$err.series_id -cne [string]$hb.series_id -or
      [string]$err.runtime_bundle_sha256 -cne [string]$hb.runtime_bundle_sha256 -or
      [string]$err.runtime_approval_sha256 -cne [string]$hb.runtime_approval_sha256 -or
      $e -lt $h -or (-not $currentFailedHeartbeatMatches -and ($h -ge $lastRun -or $e -ge $lastRun))){
    throw 'V3_REBIND_FAILED_ACTIVATION_HISTORICAL_RECEIPT_HOLD'
   }
  }
  # The unchanged prior heartbeat is NOT credited as current health.
  if((Get-Item -LiteralPath $activationPath).LastWriteTimeUtc -gt $lastRun.UtcDateTime -or
     @(Get-V3SameSeriesWriterProcesses).Count){throw 'V3_REBIND_FAILED_ACTIVATION_CHRONOLOGY_HOLD'}
 }finally{foreach($stream in $leases){$stream.Dispose()}}
}

# Routine retention authenticates the actual prior signed runtime, not a
# copied proof packet merely labelled "previous". The existing current
# physical/Cloud/review witness and all native effect gates remain mandatory.
function Get-V3RoutineCloudPrevious($Transition) {
 if($Transition.PSObject.Properties['committed_predecessor']){
  return $Transition.committed_predecessor.identity
 }
 return $Transition.previous
}
function Assert-V3RoutineCommittedReader($Reader,$Transition) {
 $link=$Transition.PSObject.Properties['committed_predecessor']
 if($null -eq $link){return}
 $b=$link.Value
 if($Reader.rebind_resolution.outcome -cne 'COMMITTED' -or
    [string]$Reader.same_series_runtime_transition.previous_release_packet_sha256 -cne [string]$Transition.previous_release_packet_sha256){
  throw 'V3_ROUTINE_COMMITTED_PREDECESSOR_READER_HOLD'
 }
 foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
  if([string]$b.$key -cnotmatch '^[a-f0-9]{64}$' -or
     [string]$Reader.rebind_resolution.$key -cne [string]$b.$key){throw 'V3_ROUTINE_COMMITTED_PREDECESSOR_READER_HOLD'}
 }
 foreach($key in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
  if([string]$Reader.same_series_runtime_transition.previous.$key -cne [string]$Transition.previous.$key -or
     [string]$Reader.same_series_runtime_transition.next.$key -cne [string]$b.identity.$key){throw 'V3_ROUTINE_COMMITTED_PREDECESSOR_READER_HOLD'}
 }
}

function Get-V3RoutineOriginalPredecessor($Plan,$Transition,[string]$OldRoot) {
 $oldRaw=Read-V3SameSeriesTradingBytes $Plan.previous_plan_path
 if((Get-V3ReleaseSha256 $oldRaw) -cne [string]$Plan.previous_plan_sha256){throw 'V3_ROUTINE_PRIOR_PLAN_PIN_HOLD'}
 $old=Read-V3ReleaseJson -ObjectScopedKeys $oldRaw
 $boot=$old.runtime_bootstrap
 $inv=Get-V3PaperReleaseInventory $OldRoot
 $files=Read-V3SameSeriesStage $OldRoot $Transition.previous
 foreach($rel in $inv.Keys){
  if(-not $files.ContainsKey($rel) -or $files[$rel] -cne $inv[$rel]){throw 'V3_ROUTINE_PRIOR_ARTIFACT_HOLD'}
 }
 $leases=Open-V3ReleasePackageReadLease $OldRoot $inv
 try{
  $admission=Read-V3SameSeriesTradingBytes $boot.admission_json
  $pin=Assert-V3ReleaseAuthorityAdmission $admission $Plan.previous_admission_sha256 $old.repo_sha -AllowPaperRoutineAdmission
  $raw=Read-V3SameSeriesTradingBytes $boot.approval_json
  if((Get-V3ReleaseSha256 $raw) -cne [string]$Plan.previous_runtime_approval_sha256){throw 'V3_ROUTINE_PRIOR_CMS_PAYLOAD_HOLD'}
  $auth=Assert-V3OneTimeReleaseAuthorization -Payload $raw -Cms (Read-V3SameSeriesTradingBytes $boot.approval_cms 32768) -ReviewedAuthorityCertificateSha256 $pin -Scope 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -ExpectedReleaseCommit $old.repo_sha -ExpectedArtifacts $inv
  Assert-V3PaperRoutineAdmissionCmsBinding (Read-V3ReleaseJson $admission) $auth ([string]$Plan.previous_admission_sha256)
  $b=$auth.claims.bindings
  if([string]$b.plan_sha256 -cne [string]$Plan.previous_plan_sha256 -or
     [string]$b.runtime_spec_sha256 -cne [string]$Plan.previous_runtime_spec_sha256){throw 'V3_ROUTINE_PRIOR_SIGNED_PLAN_HOLD'}
  $spec=Read-V3PaperPinnedJson $Plan.previous_runtime_spec_path $Plan.previous_runtime_spec_sha256
  Assert-V3PaperRuntimeSpec $spec $old
  if([string]$spec.kind -cne 'V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1' -or
     [string]$spec.paper_plan -cne [string]$Plan.previous_plan_path -or
     [string]$old.repo_sha -cne [string]$Transition.previous.repo_sha -or
     [string]$old.bundle_sha256 -cne [string]$Transition.previous.bundle_sha256 -or
     [string]$old.strategy_sha256 -cne [string]$Transition.previous.strategy_sha256 -or
     [string]$old.series_id -cne [string]$Transition.series_id){throw 'V3_ROUTINE_PRIOR_RUNTIME_HOLD'}
  $ctx=[pscustomobject]@{authorization=$auth;commit=$old.repo_sha;plan=$old;fence=(Get-V3PaperFencePath)}
  $receipt=Read-V3PaperIndependentReceipt $ctx $boot.host_receipt $boot.host_cms $b.host_receipt_sha256
  $null=Get-V3PaperRepeatedStart $ctx $spec $receipt
  $activation=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ((Get-V3PaperStateBase $auth.claims.release_id)+'.activate.attempted.json'))
  if([string]$activation.runtime_approval_sha256 -cne $auth.approval_sha256 -or
     [string]$activation.post_cas_receipt_sha256 -cne [string]$b.host_receipt_sha256){throw 'V3_ROUTINE_PRIOR_ACTIVATION_HOLD'}
  $packet=Read-V3SameSeriesTradingBytes $spec.release_packet
  $sha=Get-V3ReleaseSha256 $packet
  if($sha -cne [string]$Transition.previous_release_packet_sha256 -or
     $sha -cne [string]$b.start_authority.runtime_release_packet_file_sha256){throw 'V3_ROUTINE_PRIOR_SIGNED_PACKET_HOLD'}
  return [pscustomobject]@{plan=$old;spec=$spec;auth=$auth;context=$ctx;packet=$packet;pin=$pin;admission=$admission}
 }finally{foreach($lease in $leases){$lease.Dispose()}}
}

function Assert-V3SameSeriesPreflightPacket([string]$PackageRoot,$Plan,$Transition,[hashtable]$Inventory) {
 $gate='tools/v3_experimental_paper_technical_gate.py'
 $newFiles=Read-V3SameSeriesStage $PackageRoot $Transition.next
 $oldRoot=Join-Path (Split-Path $PackageRoot -Parent) ('V3Paper-INACTIVE-'+([string]$Transition.previous.repo_sha).Substring(0,12))
 $null=Read-V3SameSeriesStage $oldRoot $Transition.previous
 foreach($rel in $Inventory.Keys){
  if(-not $newFiles.ContainsKey($rel) -or $newFiles[$rel] -cne $Inventory[$rel]){
   throw 'V3_REBIND_SIGNED_ARTIFACT_MANIFEST_HOLD'
  }
 }
 if(-not $newFiles.ContainsKey($gate) -or $newFiles[$gate] -cne $Inventory[$gate]){
  throw 'V3_REBIND_TECHNICAL_GATE_PIN_HOLD'
 }
 $py='C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe'
 if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $py 104857600)) -cne [string]$Plan.python_executable_sha256){
  throw 'V3_REBIND_INTERPRETER_HOLD'
 }
 $packet=Read-V3SameSeriesTradingBytes $Plan.release_packet_path
 $transitionBytes=Read-V3SameSeriesTradingBytes $Plan.transition_path 16384
 if((Get-V3ReleaseSha256 $packet) -cne [string]$Plan.release_packet_file_sha256 -or
    (Get-V3ReleaseSha256 $transitionBytes) -cne [string]$Plan.transition_sha256){
  throw 'V3_REBIND_PROOF_FILE_BINDING_HOLD'
 }
 $packetObject=Read-V3ReleaseJson -ObjectScopedKeys $packet
 $generalFailed=$null -ne $Plan.PSObject.Properties['previous_failed_writer']
 if($generalFailed){Assert-V3OriginalBoundFailurePlan $Plan.previous_failed_writer}
 $packetFailed=$null -ne $packetObject.PSObject.Properties['failed_predecessor_recovery']
 if($generalFailed -ne $packetFailed){throw 'V3_ORIGINAL_BOUND_FAILED_PACKET_REQUIRED'}
 if($generalFailed){
  if([string]$packetObject.routine_original_scope_reuse -cne 'V3_R7_ROUTINE_ORIGINAL_SCOPE_REUSE_V1'){throw 'V3_ORIGINAL_BOUND_FAILED_INDEPENDENT_SCOPE_REQUIRED'}
  Assert-V3OriginalBoundFailurePacket $Plan.previous_failed_writer $packetObject.failed_predecessor_recovery
 }
 if($null -ne $packetObject.PSObject.Properties['routine_original_scope_reuse']){
  if([string]$packetObject.routine_original_scope_reuse -cne 'V3_R7_ROUTINE_ORIGINAL_SCOPE_REUSE_V1' -or
     $null -ne $Plan.PSObject.Properties['previous_failed_activation']){throw 'V3_ROUTINE_NORMAL_OR_ORIGINAL_BOUND_FAILED_TRANSITION_REQUIRED'}
  $original=Get-V3RoutineOriginalPredecessor $Plan $Transition $oldRoot
  $retained=Read-V3SameSeriesTradingBytes (Join-Path (Split-Path $Plan.release_packet_path -Parent) 'research\same-series-previous-release-packet.json')
  if((Get-V3ReleaseSha256 $retained) -cne (Get-V3ReleaseSha256 $original.packet)){throw 'V3_ROUTINE_PRIOR_ORIGINAL_PACKET_COPY_HOLD'}
  $research=Join-Path (Split-Path $Plan.release_packet_path -Parent) 'research'
  $requestName='routine-current-transition-originals.json'
  $componentScoped=$null -ne $packetObject.PSObject.Properties['affected_component_evidence'] -or
   $null -ne $packetObject.PSObject.Properties['routine_transition_originals_sha256']
  if($componentScoped){
   $originalsPin=$packetObject.PSObject.Properties['routine_transition_originals_sha256']
   if($null -eq $originalsPin){$originalsPin=$packetObject.PSObject.Properties['routine_review_request_sha256']}
   $rp=if($null -ne $originalsPin){[string]$originalsPin.Value}else{''}
   if($rp -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_COMPONENT_SCOPE_REVIEW_REQUEST_PIN_HOLD'}
   $requestName='routine-current-transition-originals-'+$rp+'.json'
  }
  $requestRaw=Read-V3SameSeriesTradingBytes (Join-Path $research $requestName) 65536
  $requestPin=Get-V3ReleaseSha256 $requestRaw
  if($componentScoped -and $requestPin -cne $rp){throw 'V3_COMPONENT_SCOPE_REVIEW_REQUEST_DRIFT_HOLD'}
  $request=Read-V3ReleaseJson -ObjectScopedKeys $requestRaw
  if(-not $packetObject.PSObject.Properties['experimental_paper_technical_proofs']){
   $native=Read-V3ReleaseJson -ObjectScopedKeys ([Convert]::FromBase64String([string]$request.current_native_original_b64))
   foreach($key in @('previous_plan_sha256','previous_runtime_approval_sha256','previous_fence_sha256','previous_writer_action_sha256')){
    if([string]$native.$key -cne [string]$Plan.$key){throw 'V3_ROUTINE_NATIVE_ORIGINAL_PLAN_DRIFT_HOLD'}
   }
  }
  $readerBytes=[Convert]::FromBase64String([string]$request.current_reader_original_b64)
  $readerCms=[Convert]::FromBase64String([string]$request.current_reader_cms_original_b64)
  if($readerBytes.Length -lt 1 -or $readerBytes.Length -gt 4096 -or $readerCms.Length -lt 1 -or $readerCms.Length -gt 32768){throw 'V3_ROUTINE_ORIGINAL_READER_SIZE_HOLD'}
  Assert-V3ReleaseCms $readerBytes $readerCms ([string]$original.auth.claims.bindings.reader_certificate_sha256)
  $reader=Read-V3ReleaseJson -ObjectScopedKeys $readerBytes
  if([string]$reader.kind -cne 'V3_PAPER_RELEASE_EPOCH_READER_V1' -or
     [string]$reader.plan_sha256 -cne [string]$Plan.previous_plan_sha256 -or
     [string]$reader.successor_series_id -cne [string]$Transition.series_id -or
     [string]$reader.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE'){
   throw 'V3_ROUTINE_ORIGINAL_READER_BINDING_HOLD'
  }
  foreach($key in @('repo_sha','bundle_sha256','strategy_sha256')){
   if([string]$reader.$key -cne [string](Get-V3RoutineCloudPrevious $Transition).$key){throw 'V3_ROUTINE_ORIGINAL_READER_RUNTIME_HOLD'}
  }
  Assert-V3RoutineCommittedReader $reader $Transition
 }
 # Validate the exact packet and current transition originals before native dispatch.
 $code="import sys,json,hashlib; from pathlib import Path; r=Path(sys.argv[1]); sys.path.insert(0,str(r)); from tools import v3_experimental_paper_technical_gate as g; p=Path(sys.argv[2]); t=Path(sys.argv[3]); pb=p.read_bytes(); tb=t.read_bytes(); o=json.loads(pb); v=json.loads(tb); c=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8'); assert sys.flags.optimize==0 and Path(g.__file__).resolve()==(r/'tools/v3_experimental_paper_technical_gate.py').resolve() and hashlib.sha256(pb).hexdigest()==sys.argv[4] and hashlib.sha256(tb).hexdigest()==sys.argv[5] and tb==c(v) and hashlib.sha256(c(o)).hexdigest()==sys.argv[6] and o['same_series_runtime_transition']==v and 'historical_proof_reuse' not in o; e=g.validate_experimental_paper_packet(p.parent,'V3-EXPERIMENTAL-PAPER-20261011-ALL-LESSONS-001',o,postcas_runtime_series=v['series_id']); print(json.dumps({'errors':e})); sys.exit(2 if e else 0)"
 $wire=@(& $py -I -B -c $code $PackageRoot $Plan.release_packet_path $Plan.transition_path $Plan.release_packet_file_sha256 $Plan.transition_sha256 $Plan.release_packet_sha256)
 if($LASTEXITCODE -ne 0 -or $wire.Count -ne 1){throw 'V3_REBIND_RELEASE_PACKET_VALIDATION_HOLD'}
 $result=$wire[0]|ConvertFrom-Json -ErrorAction Stop
 if($null -eq $result.errors -or @($result.errors).Count -ne 0){throw 'V3_REBIND_RELEASE_PACKET_VALIDATION_HOLD'}
 if((Get-V3ReleaseSha256 (Read-V3SameSeriesTradingBytes $Plan.release_packet_path)) -cne [string]$Plan.release_packet_file_sha256 -or
    (Get-V3ReleaseSha256 (Read-V3SameSeriesTradingBytes $Plan.transition_path 16384)) -cne [string]$Plan.transition_sha256){
  throw 'V3_REBIND_PROOF_DRIFT_HOLD'
 }
}
# The repair source is the calling operator's exact checkout. No Writer
# package file, local receipt, or phase input can select the SQL path.
function Get-V3RoutineRebindRepairBodySha256([string]$Sql) {
 $definition=[regex]::Matches($Sql,'(?s)AS [$]rebind[$](?<body>.*?)END [$]rebind[$];')
 if($definition.Count -ne 1){throw 'V3_ENTRY_RESUME_REBIND_DEFINITION_HOLD'}
 $body=$definition[0].Groups['body'].Value.Replace([string][char]13,'')+'END '
 return Get-V3ReleaseSha256 ([Text.Encoding]::UTF8.GetBytes($body))
}
function Read-V3RoutineRepairSql([string]$Commit,[hashtable]$InstalledPins) {
 if($Commit -cnotmatch '^[a-f0-9]{40}$' -or
    -not $PSCommandPath){throw 'V3_REBIND_REPAIR_SOURCE_HOLD'}
 $root=Split-Path $PSScriptRoot -Parent
 $rel='supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql'
 $path=Join-Path $root $rel
 $bytes=Read-V3ReleaseLocalBytes $path 1048576
 if($null -ne $InstalledPins){
  if(-not $InstalledPins.ContainsKey($rel) -or
     (Get-V3ReleaseSha256 $bytes) -cne $InstalledPins[$rel]){
   throw 'V3_REBIND_REPAIR_SQL_PIN_HOLD'
  }
  return ,$bytes
 }
 $head=@(& git -C $root rev-parse HEAD)
 if($LASTEXITCODE -ne 0 -or $head.Count -ne 1 -or [string]$head[0] -cne $Commit){
  throw 'V3_REBIND_REPAIR_SOURCE_HOLD'
 }
 $expected=@(& git -C $root rev-parse (${Commit}+':'+$rel))
 if($LASTEXITCODE -ne 0 -or $expected.Count -ne 1 -or [string]$expected[0] -cnotmatch '^[a-f0-9]{40}$'){
  throw 'V3_REBIND_REPAIR_SQL_PIN_HOLD'
 }
 # Use the same Git blob identity for the exact bytes that will be used.
 # Text conversion for SQL execution occurs only after this comparison.
 $prefix=[Text.Encoding]::ASCII.GetBytes(('blob '+$bytes.Length+[char]0))
 $sha=[Security.Cryptography.SHA1]::Create()
 try{
  $actual=([BitConverter]::ToString($sha.ComputeHash([byte[]]($prefix+$bytes)))).Replace('-','').ToLowerInvariant()
 }finally{$sha.Dispose()}
 # Windows checkouts may use CRLF. Canonicalize only that known Git text
 # conversion, then ensure the verifier receives precisely the pinned bytes.
 if($actual -cne [string]$expected[0]){
  $text=[Text.UTF8Encoding]::new($false,$true).GetString($bytes)
  $bytes=[Text.Encoding]::UTF8.GetBytes($text.Replace(([string][char]13+[char]10),[string][char]10))
  $prefix=[Text.Encoding]::ASCII.GetBytes(('blob '+$bytes.Length+[char]0))
  $sha=[Security.Cryptography.SHA1]::Create()
  try{$actual=([BitConverter]::ToString($sha.ComputeHash([byte[]]($prefix+$bytes)))).Replace('-','').ToLowerInvariant()}
  finally{$sha.Dispose()}
 }
 if($actual -cne [string]$expected[0]){throw 'V3_REBIND_REPAIR_SQL_PIN_HOLD'}
 return ,$bytes
}

# Only a bound terminal database receipt establishes a terminal outcome.
# Callers supply the independently authenticated operation/transition and the
# result of the existing locked SQL dispatch/resolution (or its original receipt).
# Missing audit/receipt is deliberately not a negative result.
function Get-V3SameSeriesCasOutcome($Binding,$Result,$Transition,[string]$Epoch) {
 $fields=@('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')
 if($null -eq $Binding -or $Transition -isnot [pscustomobject] -or
    $Epoch -cnotmatch '^V3CAS-AUDIT-[a-f0-9]{32}$' -or
    $null -eq $Transition.PSObject.Properties['kind'] -or
    $null -eq $Transition.PSObject.Properties['series_id'] -or
    [string]$Transition.kind -cne 'V3_SAME_SERIES_RUNTIME_TRANSITION_V1' -or
    [string]$Transition.series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$'){
  throw 'V3_REBIND_OUTCOME_CONTEXT_HOLD'
 }
 foreach($field in $fields){
  if(($Binding -isnot [Collections.IDictionary] -and $null -eq $Binding.PSObject.Properties[$field]) -or
     [string]$Binding.$field -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_OUTCOME_BINDING_HOLD'}
 }
 foreach($side in @('previous','next')){
  if($null -eq $Transition.PSObject.Properties[$side] -or $Transition.$side -isnot [pscustomobject]){throw 'V3_REBIND_OUTCOME_RUNTIME_HOLD'}
  foreach($field in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
   $pattern=if($field -ceq 'repo_sha'){'^[a-f0-9]{40}$'}else{'^[a-f0-9]{64}$'}
   if($null -eq $Transition.$side.PSObject.Properties[$field] -or [string]$Transition.$side.$field -cnotmatch $pattern){throw 'V3_REBIND_OUTCOME_RUNTIME_HOLD'}
  }
 }
 if($null -eq $Result){return 'DISPATCH_UNKNOWN'}
 if($Result -isnot [pscustomobject] -or $null -eq $Result.PSObject.Properties['kind']){throw 'V3_REBIND_OUTCOME_KIND_HOLD'}
 $outcome=switch -CaseSensitive ([string]$Result.kind){
  'V3_SAME_SERIES_RUNTIME_REBIND_V1' {'COMMITTED'}
  'V3_SAME_SERIES_REBIND_NOT_EXECUTED_V1' {'NOT_EXECUTED'}
  default {throw 'V3_REBIND_OUTCOME_KIND_HOLD'}
 }
 if($null -eq $Result.PSObject.Properties['epoch_id'] -or $null -eq $Result.PSObject.Properties['series_id'] -or
    [string]$Result.epoch_id -cne $Epoch -or [string]$Result.series_id -cne [string]$Transition.series_id){
  throw 'V3_REBIND_OUTCOME_CONTEXT_HOLD'
 }
 foreach($field in $fields){
  if($null -eq $Result.PSObject.Properties[$field] -or [string]$Result.$field -cne [string]$Binding.$field){throw 'V3_REBIND_OUTCOME_BINDING_HOLD'}
 }
 foreach($side in @('previous','next')){
  if($null -eq $Result.PSObject.Properties[$side] -or $Result.$side -isnot [pscustomobject]){throw 'V3_REBIND_OUTCOME_RUNTIME_HOLD'}
  foreach($field in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
   if($null -eq $Result.$side.PSObject.Properties[$field] -or [string]$Result.$side.$field -cne [string]$Transition.$side.$field){throw 'V3_REBIND_OUTCOME_RUNTIME_HOLD'}
  }
 }
 return $outcome
}

# Read the exact local attempt and at most one terminal receipt. The locked
# resolver is the only writer of a NOT_EXECUTED terminal after dispatch.
function Get-V3SameSeriesRecordedCas([string]$Base,$Binding,$Transition,[string]$Epoch) {
 $attemptPath=$Base+'.cas.attempted.json'
 $returned=$Base+'.cas.returned.json'
 $negative=$Base+'.cas.not-executed.json'
 $hasAttempt=Test-Path -LiteralPath $attemptPath -PathType Leaf
 $hasReturned=Test-Path -LiteralPath $returned -PathType Leaf
 $hasNegative=Test-Path -LiteralPath $negative -PathType Leaf
 foreach($file in @($attemptPath,$returned,$negative)){
  if((Test-Path -LiteralPath $file) -and -not (Test-Path -LiteralPath $file -PathType Leaf)){throw 'V3_REBIND_RECORDED_CAS_PATH_HOLD'}
 }
 if(($hasReturned -and $hasNegative) -or (-not $hasAttempt -and ($hasReturned -or $hasNegative))){throw 'V3_REBIND_RECORDED_CAS_CONFLICT_HOLD'}
 if(-not $hasAttempt){return [pscustomobject]@{outcome='NO_ATTEMPT';result=$null;path=''}}
 $attempt=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $attemptPath)
 if([string]$attempt.state -cne 'DISPATCH_UNKNOWN'){throw 'V3_REBIND_RECORDED_CAS_ATTEMPT_HOLD'}
 foreach($field in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
  if([string]$attempt.$field -cne [string]$Binding.$field){throw 'V3_REBIND_RECORDED_CAS_BINDING_HOLD'}
 }
 $path=if($hasReturned){$returned}elseif($hasNegative){$negative}else{''}
 $result=if($path){Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $path)}
 $outcome=Get-V3SameSeriesCasOutcome $Binding $result $Transition $Epoch
 if(($hasReturned -and $outcome -cne 'COMMITTED') -or ($hasNegative -and $outcome -cne 'NOT_EXECUTED')){throw 'V3_REBIND_RECORDED_CAS_PATH_HOLD'}
 return [pscustomobject]@{outcome=$outcome;result=$result;path=$path}
}

function Assert-V3SameSeriesParameterContinuity($Plan,$Transition,[string]$PackageRoot,$Heartbeat,[string]$AuthorityPin,[switch]$CheckContract) {
 # Authenticate the original channel, not the next release's genesis.
 $oldRoot=Join-Path (Split-Path $PackageRoot -Parent) ('V3Paper-INACTIVE-'+([string]$Transition.previous.repo_sha).Substring(0,12))
 $prior=Get-V3RoutineOriginalPredecessor $Plan $Transition $oldRoot
 $directory=Get-V3PaperParameterDirectory $prior.context
 if(-not [IO.Directory]::Exists($directory) -and -not $Heartbeat.PSObject.Properties['position_parameter_version']){
  if($Plan -and $Plan.PSObject.Properties['position_parameter_channel_binding']){throw 'V3_PARAMETER_ORIGINAL_CHANNEL_MISSING'}
  return
 }
 $channel=Read-V3PaperParameterHead $prior.context $prior.pin
 # Already-signed old plans may proceed only with a verified empty channel.
 # New plans bind the exact original channel for every compatible successor.
 if(-not $Plan -or -not $Plan.PSObject.Properties['position_parameter_channel_binding']){
  if($channel.head.version -ne 0 -or $channel.tail_version -ne 0 -or
     ($Heartbeat.PSObject.Properties['position_parameter_version'] -and $Heartbeat.position_parameter_version -ne 0)){
   throw 'V3_PARAMETER_RUNTIME_CONTINUITY_REQUIRED_BEFORE_REBIND'
  }
  return
 }
 if($Heartbeat.PSObject.Properties['position_parameter_version'] -and
    $null -ne $Heartbeat.position_parameter_version -and
    ($channel.head.version -lt $Heartbeat.position_parameter_version -or
     ($channel.head.version -eq $Heartbeat.position_parameter_version -and $channel.head.version -gt 0 -and
      [string]$channel.head.update_sha256 -cne [string]$Heartbeat.position_parameter_update_sha256))){
  throw 'V3_PARAMETER_ACTIVE_HEAD_DRIFT_HOLD'
 }
 $identity=Get-V3PaperParameterIdentity $prior.context
 $bound=$Plan.position_parameter_channel_binding
 if($bound -isnot [pscustomobject] -or
    (($bound.PSObject.Properties.Name|Sort-Object)-join '|') -cne (($identity.PSObject.Properties.Name|Sort-Object)-join '|') -or
    $AuthorityPin -cne $prior.pin){throw 'V3_PARAMETER_CHANNEL_SIGNED_BINDING_HOLD'}
 foreach($key in $identity.PSObject.Properties.Name){
  if([string]$bound.$key -cne [string]$identity.$key){throw 'V3_PARAMETER_CHANNEL_SIGNED_BINDING_HOLD'}
 }
 # The successor's actual isolated validator must support every active or
 # pending contract before STOP. Historical bytes and their CMS are untouched.
 $target=[pscustomobject]@{commit=[string]$Transition.next.repo_sha;plan=[pscustomobject]@{
  series_id=[string]$Transition.series_id;strategy_sha256=[string]$Transition.next.strategy_sha256}}
 for($v=[math]::Max(1,[int]$channel.head.version);$CheckContract -and $v -le $channel.tail_version;$v++){
  $path=Join-Path $directory ('{0:D8}.json' -f $v)
  Assert-V3PaperParameterAcl $path
  $update=Read-V3PaperParameterEnvelope (Read-V3ReleaseLocalBytes $path) $prior.context $prior.pin
  Assert-V3PaperParameterContractCompatible $target $identity $path $update.update_sha256 $PackageRoot
 }
 return $channel
}

function Invoke-V3PaperSameSeries([string]$Mode,$Auth,[string]$PackageRoot,[string]$PlanJson,
 [string]$HostReceiptJson,[string]$HostReceiptCms,[hashtable]$Inventory,
 [Security.SecureString]$PostgresPassword,[string]$CaFile,[string]$AuthorityPin,[switch]$ResolveOnly) {
 if($ResolveOnly -and $Mode -cne 'PaperSameSeriesRebind'){throw 'V3_REBIND_RESOLVE_MODE_HOLD'}
 $scope=@{PaperSameSeriesStop='V3_PAPER_SAME_SERIES_STOP';PaperSameSeriesRebind='V3_PAPER_SAME_SERIES_REBIND';PaperSameSeriesRestore='V3_PAPER_SAME_SERIES_PRECOMMIT_RESTORE'}[$Mode]
 if($ResolveOnly){$scope='V3_PAPER_SAME_SERIES_REBIND_RESOLVE'}
 if(-not $scope -or [string]$Auth.claims.scope -cne $scope){throw 'V3_REBIND_AUTHORITY_SCOPE_HOLD'}
 $b=$Auth.claims.bindings
 Assert-V3RoutineResolveOnlyBinding $b ([bool]$ResolveOnly)
 $planRaw=Read-V3SameSeriesTradingBytes $PlanJson
 if((Get-V3ReleaseSha256 $planRaw) -cne [string]$b.plan_sha256){throw 'V3_REBIND_SIGNED_PLAN_HOLD'}
 $plan=Read-V3ReleaseJson -ObjectScopedKeys $planRaw
 if([string]$plan.kind -cne 'V3_PAPER_SAME_SERIES_TRANSITION_PLAN_V1' -or
    [string]$plan.repo_sha -cne [string]$Auth.claims.release_commit -or
    [string]$plan.series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$' -or
    [string]$plan.historical_cas_commit -cnotmatch '^[a-f0-9]{40}$' -or
    $plan.cloud_install_required -isnot [bool]){throw 'V3_REBIND_PLAN_IDENTITY_HOLD'}
 foreach($key in @('previous_plan_sha256','transition_sha256','release_packet_file_sha256',
   'release_packet_sha256','previous_fence_sha256','previous_writer_action_sha256',
   'previous_runtime_approval_sha256','python_executable_sha256')){
  if([string]$plan.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_SIGNED_PLAN_PIN_HOLD'}
 }
 $raw=Read-V3SameSeriesTradingBytes $plan.transition_path 16384
 if((Get-V3ReleaseSha256 $raw) -cne [string]$plan.transition_sha256){throw 'V3_REBIND_TRANSITION_BYTES_HOLD'}
 $t=Read-V3ReleaseJson -ObjectScopedKeys $raw
 if([string]$t.kind -cne 'V3_SAME_SERIES_RUNTIME_TRANSITION_V1' -or
    [string]$t.series_id -cne [string]$plan.series_id -or
    [string]$t.next.repo_sha -cne [string]$plan.repo_sha){throw 'V3_REBIND_TRANSITION_SCOPE_HOLD'}
 foreach($side in @('previous','next')){
  if([string]$t.$side.repo_sha -cnotmatch '^[a-f0-9]{40}$'){throw 'V3_REBIND_SOURCE_PIN_HOLD'}
  foreach($key in @('bundle_sha256','strategy_sha256','manifest_sha256')){
   if([string]$t.$side.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_RUNTIME_PIN_HOLD'}
  }
 }
 # An unchanged runtime has nothing to rebind in the Cloud. Reject
 # before disabling the Writer, even if a different manifest was supplied.
 if($Mode -ne 'PaperSameSeriesRestore' -and
    [string]$t.previous.repo_sha -ceq [string]$t.next.repo_sha -and
    [string]$t.previous.bundle_sha256 -ceq [string]$t.next.bundle_sha256 -and
    [string]$t.previous.strategy_sha256 -ceq [string]$t.next.strategy_sha256){
  throw 'V3_REBIND_UNCHANGED_RUNTIME_USE_EXISTING_START_OR_RESTART'
 }
 $oldRaw=Read-V3SameSeriesTradingBytes $plan.previous_plan_path
 if((Get-V3ReleaseSha256 $oldRaw) -cne [string]$plan.previous_plan_sha256){throw 'V3_REBIND_PREVIOUS_PLAN_HOLD'}
 $old=Read-V3ReleaseJson -ObjectScopedKeys $oldRaw
 if([string]$old.kind -cne 'V3_ONE_TIME_PAPER_RELEASE_PLAN_V1' -or
    [string]$old.series_id -cne [string]$t.series_id -or
    [string]$old.cas_epoch.epoch_id -cnotmatch '^V3CAS-AUDIT-[a-f0-9]{32}$'){throw 'V3_REBIND_PREVIOUS_EPOCH_HOLD'}
 foreach($key in @('repo_sha','bundle_sha256','strategy_sha256')){
  if([string]$old.$key -cne [string]$t.previous.$key){throw 'V3_REBIND_PREVIOUS_RUNTIME_HOLD'}
 }
 $readerRaw=Read-V3SameSeriesTradingBytes $HostReceiptJson
 if([string]$b.reader_certificate_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    (Get-V3ReleaseSha256 $readerRaw) -cne [string]$b.host_receipt_sha256){throw 'V3_REBIND_INDEPENDENT_READER_PIN_HOLD'}
 Assert-V3ReleaseCms $readerRaw (Read-V3SameSeriesTradingBytes $HostReceiptCms 32768) $b.reader_certificate_sha256
 $reader=Read-V3ReleaseJson -ObjectScopedKeys $readerRaw
 # Authenticate the reader here. STOP and Restore check freshness at their
 # native action boundary; Rebind compares the current Cloud row under CAS.
 if([string]$reader.kind -cne 'V3_PAPER_RELEASE_EPOCH_READER_V1' -or
    [string]$reader.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' -or
    [string]$reader.release_commit -cne [string]$plan.historical_cas_commit -or
    [string]$reader.successor_series_id -cne [string]$t.series_id -or
    [string]$reader.plan_sha256 -cne [string]$plan.previous_plan_sha256){
  throw 'V3_REBIND_INDEPENDENT_PREVIOUS_READER_HOLD'
 }
 foreach($key in @('repo_sha','bundle_sha256','strategy_sha256')){
  if([string]$reader.$key -cne [string](Get-V3RoutineCloudPrevious $t).$key){throw 'V3_REBIND_READER_PREVIOUS_IDENTITY_HOLD'}
 }
 Assert-V3RoutineCommittedReader $reader $t
 Assert-V3PaperEpochReceipt $reader $old.cas_epoch
 foreach($key in @('preinvoke_epoch_id','preinvoke_intent_id','preinvoke_request_sha256',
    'preinvoke_source_sha256','preinvoke_fence_sha256','preinvoke_inhibit_receipt_sha256')){
  if(-not [string]$old.cas_request.new_v3_config.$key -or
     [string]$reader.$key -cne [string]$old.cas_request.new_v3_config.$key){throw 'V3_REBIND_HISTORICAL_CAS_BINDING_HOLD'}
 }
 $ctx=[pscustomobject]@{authorization=$Auth;commit=$old.repo_sha;plan=$old;fence=(Get-V3PaperFencePath)}
 Import-Module (Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1') -Force
 Import-Module (Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1') -Scope Local
 $mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
 $held=$false;$intakePair=$null
 try{
  try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{throw 'V3_REBIND_ABANDONED_OPERATOR_HOLD'}
  if(-not $held){throw 'V3_REBIND_CONCURRENT_OPERATOR_HOLD'}
  $base=Get-V3PaperStateBase $Auth.claims.release_id
  $stopPath=$base+'.same-series.stop.completed.json'
  $casLatch=$base+'.cas.attempted.json'
  Assert-V3PaperDeadline $ctx
  if($Mode -ceq 'PaperSameSeriesRestore' -and $t.PSObject.Properties['committed_predecessor']){throw 'V3_CURRENT_OPERATION_FORWARD_ONLY_HOLD'}
  if($Mode -ceq 'PaperSameSeriesRestore'){
   $oldRoot=Join-Path (Split-Path $PackageRoot -Parent) ('V3Paper-INACTIVE-'+([string]$t.previous.repo_sha).Substring(0,12))
   $null=Read-V3SameSeriesStage $oldRoot $t.previous
  }else{Assert-V3SameSeriesPreflightPacket $PackageRoot $plan $t $Inventory}
  $intakePair=Open-V3PaperIntakePair
  if([IO.File]::Exists($base+'.same-series.restore.attempted.json')){throw 'V3_REBIND_RESTORE_ATTEMPTED_NO_RETRY'}
  if($Mode -ceq 'PaperSameSeriesStop'){
   if([IO.File]::Exists($casLatch)){throw 'V3_REBIND_CAS_ALREADY_ATTEMPTED_HOLD'}
   $failedMode=$null -ne $plan.PSObject.Properties['previous_failed_writer']
   $failedActivation=$null -ne $plan.PSObject.Properties['previous_failed_activation']
   if($failedActivation -and $failedMode){throw 'V3_REBIND_STOP_MODE_HOLD'}
   $failedRuntime=($failedMode -and [string]$plan.previous_failed_writer.kind -ceq 'V3_ORIGINAL_BOUND_FAILED_PREDECESSOR_V1')
   $cleanStop=($failedMode -and [string]$plan.previous_failed_writer.kind -ceq 'V3_ORIGINAL_BOUND_STOPPED_PREDECESSOR_V1')
   $reuseStop=$null -ne $plan.PSObject.Properties['previous_stop_reuse']
   if($reuseStop){
    if((-not $failedRuntime -and -not $cleanStop) -or $failedActivation -or
       [string]$plan.previous_stop_reuse.release_id -ceq [string]$Auth.claims.release_id){
     throw 'V3_ROUTINE_STOP_REUSE_SCOPE_HOLD'
    }
    $originalStop=Get-V3RoutineStoppedPredecessorBinding $ctx $plan $t ([string]$plan.previous_stop_reuse.release_id)
    foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
     if([string]$originalStop.$key -cne [string]$plan.previous_stop_reuse.$key){throw 'V3_ROUTINE_STOP_REUSE_BINDING_HOLD'}
    }
    Assert-V3RoutineStoppedPredecessorAudit $reader $originalStop $(if($t.PSObject.Properties['committed_predecessor']){'COMMITTED'}else{'NOT_EXECUTED'})
   }
   $attemptPath=$base+'.same-series.stop.attempted.json'
   if(Test-Path -LiteralPath $stopPath){throw 'V3_REBIND_STOP_COMPLETED_NO_REPLAY'}
   $attempt=[ordered]@{
    approval_sha256=$Auth.approval_sha256;transition_sha256=$plan.transition_sha256;
    release_packet_sha256=$plan.release_packet_sha256;
    operation_commit=[string]$Auth.claims.release_commit;
    operation_precommit_sha256=[string]$b.plan_sha256;
    operation_package_sha256=if($b.PSObject.Properties['same_series_package_binding_sha256']){
     [string]$b.same_series_package_binding_sha256
    }else{''}}
   $continuing=Test-Path -LiteralPath $attemptPath -PathType Leaf
   $anchor=$null
   if($continuing){
    $originalAttempt=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $attemptPath)
    foreach($key in $attempt.Keys){
     if([string]$originalAttempt.$key -cne [string]$attempt[$key]){throw 'V3_REBIND_STOP_ORIGINAL_ATTEMPT_HOLD'}
    }
    if($failedActivation -or ($failedMode -eq [bool]$originalAttempt.PSObject.Properties['live_stop'])){throw 'V3_REBIND_STOP_ORIGINAL_ATTEMPT_HOLD'}
    if(-not $failedMode){
    $anchor=$originalAttempt.live_stop
    if($null -eq $anchor -or (($anchor.PSObject.Properties.Name|Sort-Object)-join '|') -cne 'last_run_utc|pid|requested_at_utc|worker_started_at_utc' -or
       ($anchor.pid -isnot [int] -and $anchor.pid -isnot [long]) -or $anchor.pid -le 0 -or
       [datetimeoffset]$anchor.worker_started_at_utc -lt ([datetimeoffset]$anchor.last_run_utc).AddSeconds(-2) -or
       [datetimeoffset]$anchor.requested_at_utc -lt [datetimeoffset]$anchor.worker_started_at_utc -or
       [datetimeoffset]$anchor.requested_at_utc -gt [datetimeoffset]::UtcNow){throw 'V3_REBIND_STOP_ORIGINAL_ATTEMPT_HOLD'}
    }
   }
   $hbRaw=Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json'
   $hb=Read-V3ReleaseJson -ObjectScopedKeys $hbRaw
   $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
   $continuingIdle=$continuing -and $task.State -ceq 'Ready'
   $continuingDisabled=$continuing -and $task.State -ceq 'Disabled'
   $hostState=Assert-V3SameSeriesHost $ctx $plan -AlreadyFailed:((($failedMode -and -not $reuseStop) -or $continuingIdle) -and -not $continuingDisabled) -Stopped:($failedActivation -or $reuseStop -or $continuingDisabled) -Heartbeat $hb -IncludeLiveIdentity
   $writer=$hostState.task;$identity=$hostState.identity
   if($failedActivation){Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $PackageRoot $writer}
   if($failedMode){Assert-V3SameSeriesFailedPredecessor $plan $t $writer $hbRaw -Stopped:($reuseStop -or $continuingDisabled)}
   Assert-V3PaperDeadline $ctx
   $info=Get-ScheduledTaskInfo -TaskName $writer.TaskName -TaskPath '\' -ErrorAction Stop
   if(-not $continuing){
    # Verify the exact retained channel and successor contract before STOP.
    $null=Assert-V3SameSeriesParameterContinuity $plan $t $PackageRoot $hb $AuthorityPin -CheckContract
    if(-not (Test-V3SameSeriesReaderCurrent $reader)){throw 'V3_REBIND_READER_STALE_BEFORE_STOP_HOLD'}
    if(-not $failedActivation -and -not $failedMode){
     if($null -eq $identity -or [datetimeoffset]$identity.worker_started_at_utc -lt ([datetimeoffset]$info.LastRunTime).AddSeconds(-2)){throw 'V3_ROUTINE_STOP_WRITER_IDENTITY_HOLD'}
     $anchor=New-V3PaperStopAnchor $identity $info
     $attempt['live_stop']=$anchor
    }
    Write-V3PaperReceipt $attemptPath $attempt
   }
   $stopReadback=$null
   if(-not $failedActivation -and -not $failedMode){
    $stopReadback=Invoke-V3PaperControlledStop $writer $info $hb $old $plan.previous_runtime_approval_sha256 (Split-Path $ctx.fence -Parent) $anchor $identity $ctx
   }
   Assert-V3PaperDeadline $ctx
   if(-not $failedActivation -and -not $reuseStop -and -not $continuingDisabled){Disable-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop|Out-Null}
   $until=[datetimeoffset]::UtcNow.AddSeconds(40)
   do{
    $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
    if($task.State -ceq 'Disabled' -and -not $task.Settings.Enabled -and @(Get-V3SameSeriesWriterProcesses).Count -eq 0){break}
    Start-Sleep -Seconds 1
   }while([datetimeoffset]::UtcNow -lt $until)
   $disabled=Assert-V3SameSeriesHost $ctx $plan -Stopped
   if($null -ne $anchor){
    $finalInfo=Get-ScheduledTaskInfo -TaskName $disabled.TaskName -TaskPath '\' -ErrorAction Stop
    if($null -ne $stopReadback -and $stopReadback.journal_ack_drained -eq $false){
     $recovery=Assert-V3PaperRecoveryStopCompletion $disabled $finalInfo $old $plan.previous_runtime_approval_sha256 (Split-Path $ctx.fence -Parent) $anchor
     if($recovery.stop_request_sha256 -cne $stopReadback.stop_request_sha256){throw 'V3_RECOVERY_STOP_REQUEST_DRIFT'}
    }else{
     $final=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json')
     Assert-V3PaperStopCompletion $disabled $finalInfo $final $old $plan.previous_runtime_approval_sha256 (Split-Path $ctx.fence -Parent) $anchor
    }
   }
   $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'))
   $stopReceipt=[ordered]@{
    kind='V3_SAME_SERIES_STOP_ORIGINALHOST_V1';state='DISABLED_NO_WRITER_PROCESS';
    release_id=$Auth.claims.release_id;series_id=$t.series_id;transition_sha256=$plan.transition_sha256;
    release_packet_sha256=$plan.release_packet_sha256;stop_approval_sha256=$Auth.approval_sha256;
    previous_fence_sha256=$plan.previous_fence_sha256;previous_writer_action_sha256=$plan.previous_writer_action_sha256;
    disabled_writer_xml_sha256=(Get-V3ReleaseSha256 $xml);observed_at_utc=[datetimeoffset]::UtcNow.ToString('o');
    cloud_cas_performed=$false;writer_started=$false;real_money_actions=$false}
   if($plan.PSObject.Properties['position_parameter_channel_binding']){
    $finalHb=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json')
    $channel=Assert-V3SameSeriesParameterContinuity $plan $t $PackageRoot $finalHb $AuthorityPin
    $stopReceipt['position_parameter_head_sha256']=[string]$channel.head_sha256
    $stopReceipt['position_parameter_tail_version']=[int]$channel.tail_version
    $stopReceipt['position_parameter_tail_sha256']=$channel.tail_sha256
   }
   if($failedActivation){$stopReceipt['failed_activation_no_restart']=$true}
   if($failedRuntime){$stopReceipt['failed_writer_no_restart']=$true}
   if($cleanStop){$stopReceipt['stopped_writer_no_restart']=$true}
   if($null -ne $stopReadback -and $stopReadback.journal_ack_drained -eq $false){
    # This receipt proves process absence only, never a cooperative drain.
    # The successor's existing authenticated journal/ACK reconciliation is mandatory.
    $stopReceipt['journal_ack_drained']=$false
    $stopReceipt['recovery_stop_request_sha256']=$stopReadback.stop_request_sha256
   }
   Write-V3PaperReceipt $stopPath $stopReceipt
   return @{kind='V3_SAME_SERIES_STOP_RETURNED';stop_receipt_path=$stopPath;
    stop_receipt_sha256=(Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $stopPath));cloud_cas_performed=$false;writer_started=$false}
  }
  if($Mode -cnotin @('PaperSameSeriesRebind','PaperSameSeriesRestore')){throw 'V3_REBIND_UNKNOWN_MODE'}
  $stopRaw=Read-V3ReleaseLocalBytes $stopPath
  $stopSha=Get-V3ReleaseSha256 $stopRaw
  if($stopSha -cne [string]$b.stop_receipt_sha256){throw 'V3_REBIND_SIGNED_STOP_RECEIPT_HOLD'}
  $stop=Read-V3ReleaseJson -ObjectScopedKeys $stopRaw
  if([string]$stop.kind -cne 'V3_SAME_SERIES_STOP_ORIGINALHOST_V1' -or
     [string]$stop.state -cne 'DISABLED_NO_WRITER_PROCESS' -or
     [string]$stop.release_id -cne [string]$Auth.claims.release_id -or
     [string]$stop.series_id -cne [string]$t.series_id -or
     $stop.cloud_cas_performed -ne $false -or $stop.writer_started -ne $false -or $stop.real_money_actions -ne $false){
   throw 'V3_REBIND_STOP_RECEIPT_SCOPE_HOLD'
  }
  foreach($key in @('transition_sha256','release_packet_sha256','previous_fence_sha256','previous_writer_action_sha256')){
   if([string]$stop.$key -cne [string]$plan.$key){throw 'V3_REBIND_STOP_RECEIPT_BINDING_HOLD'}
  }
  $failedActivation=$null -ne $plan.PSObject.Properties['previous_failed_activation']
  $receiptFailedActivation=($null -ne $stop.PSObject.Properties['failed_activation_no_restart'] -and $stop.failed_activation_no_restart -eq $true)
  if($failedActivation -ne $receiptFailedActivation){throw 'V3_REBIND_FAILED_ACTIVATION_STOP_BINDING_HOLD'}
  $failedRuntime=($null -ne $plan.PSObject.Properties['previous_failed_writer'] -and
    [string]$plan.previous_failed_writer.kind -ceq 'V3_ORIGINAL_BOUND_FAILED_PREDECESSOR_V1')
  $receiptFailedWriter=($null -ne $stop.PSObject.Properties['failed_writer_no_restart'] -and $stop.failed_writer_no_restart -eq $true)
  if($failedRuntime -ne $receiptFailedWriter){throw 'V3_REBIND_FAILED_WRITER_STOP_BINDING_HOLD'}
  $cleanStop=($null -ne $plan.PSObject.Properties['previous_failed_writer'] -and
   [string]$plan.previous_failed_writer.kind -ceq 'V3_ORIGINAL_BOUND_STOPPED_PREDECESSOR_V1')
  $receiptCleanStop=($null -ne $stop.PSObject.Properties['stopped_writer_no_restart'] -and $stop.stopped_writer_no_restart -eq $true)
  if($cleanStop -ne $receiptCleanStop){throw 'V3_REBIND_CLEAN_STOP_BINDING_HOLD'}
  if(($receiptFailedActivation -or $receiptFailedWriter -or $receiptCleanStop) -and $Mode -ceq 'PaperSameSeriesRestore'){
   throw 'V3_REBIND_FAILED_ACTIVATION_FORWARD_ONLY_HOLD'
  }
  $writer=Assert-V3SameSeriesHost $ctx $plan -Stopped
  if($t.PSObject.Properties['committed_predecessor']){
   if(-not $plan.PSObject.Properties['previous_stop_reuse']){throw 'V3_ROUTINE_STOP_REUSE_ORIGINAL_HOLD'}
   $originalStop=Get-V3RoutineStoppedPredecessorBinding $ctx $plan $t ([string]$plan.previous_stop_reuse.release_id)
   foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
    if([string]$originalStop.$key -cne [string]$plan.previous_stop_reuse.$key){throw 'V3_ROUTINE_STOP_REUSE_BINDING_HOLD'}
   }
  }
  if($failedRuntime -or $cleanStop){
   Assert-V3SameSeriesFailedPredecessor $plan $t $writer (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json') -Stopped
  }
  if($failedActivation){Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $PackageRoot $writer}
  $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'))
  if((Get-V3ReleaseSha256 $xml) -cne [string]$stop.disabled_writer_xml_sha256){throw 'V3_REBIND_DISABLED_TASK_DRIFT_HOLD'}
  if($Mode -ceq 'PaperSameSeriesRestore'){
   return Invoke-V3SameSeriesPrecommitRestore $ctx $plan $t $reader $PackageRoot $base $stopSha
  }
  $priorHeartbeat=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json')
  $channel=Assert-V3SameSeriesParameterContinuity $plan $t $PackageRoot $priorHeartbeat $AuthorityPin
  if($plan.PSObject.Properties['position_parameter_channel_binding'] -and
     ([string]$stop.position_parameter_head_sha256 -cne [string]$channel.head_sha256 -or
      $stop.position_parameter_tail_version -ne $channel.tail_version -or
      [string]$stop.position_parameter_tail_sha256 -cne [string]$channel.tail_sha256)){
   throw 'V3_PARAMETER_STOP_CHANNEL_DRIFT_HOLD'
  }
  if($plan.cloud_install_required -or $t.PSObject.Properties['committed_predecessor']){
   $sqlRel='supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql'
   $sqlBytes=Read-V3ReleaseLocalBytes (Join-Path $PackageRoot $sqlRel) 1048576
   if((Get-V3ReleaseSha256 $sqlBytes) -cne $Inventory[$sqlRel]){throw 'V3_REBIND_SQL_ARTIFACT_HOLD'}
   $sql=[Text.UTF8Encoding]::new($false,$true).GetString($sqlBytes)
   $lock="RAISE EXCEPTION 'V3_SAME_SERIES_SOURCE_INACTIVE_SIGNED_OPERATOR_REQUIRED';"
   if(([regex]::Matches($sql,[regex]::Escape($lock))).Count -ne 1 -or
      ([regex]::Matches($sql,'(?m)^BEGIN;\s*$')).Count -ne 1 -or
      -not $sql.TrimEnd().EndsWith('COMMIT;')){throw 'V3_REBIND_INACTIVE_SQL_ANCHOR_HOLD'}
   $sql=$sql.Replace($lock,'-- Exact signed same-series installation admitted by existing operator.')
   $sql=$sql.Replace('BEGIN;','BEGIN;'+[char]10+"SET LOCAL v3_same_series.scope='V3_PAPER_SAME_SERIES_INSTALL';")
   if($t.PSObject.Properties['committed_predecessor']){
    $sql=$sql.Replace("SET LOCAL v3_same_series.scope='V3_PAPER_SAME_SERIES_INSTALL';",
     "SET LOCAL v3_same_series.scope='V3_PAPER_SAME_SERIES_INSTALL';"+[char]10+
     "SET LOCAL v3_same_series.repair_body_sha256='"+(Get-V3RoutineRebindRepairBodySha256 $sql)+"';"+[char]10+
     "SET LOCAL v3_same_series.predecessor_reader_sha256='"+[string]$plan.reader_definition_sha256+"';"+[char]10+
     "SET LOCAL v3_same_series.committed_package_correction='on';")
   }
   $sql=$sql.TrimEnd().Substring(0,$sql.TrimEnd().Length-7)
  }else{
   foreach($key in @('rebind_definition_sha256','reader_definition_sha256')){
    if([string]$plan.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_INSTALLED_DEFINITION_PIN_HOLD'}
   }
   $sql=@'
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';
DO $installed$
BEGIN
 IF NOT pg_try_advisory_xact_lock(82314,4) THEN
  RAISE EXCEPTION 'V3_REBIND_INSTALLED_LOCK_HOLD'; END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure('v3_cas_audit.rebind_paper_runtime_v1(text,text,text,text,text,text)')
   AND pg_get_userbyid(p.proowner)='postgres' AND NOT p.prosecdef
   AND (
    encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')='__REBIND_PIN__'
    OR (__REBIND_REPAIR_DEFINITION__)
   )
 ) THEN RAISE EXCEPTION 'V3_REBIND_INSTALLED_DEFINITION_HOLD'; END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure('v3_cas_audit.rebind_paper_runtime_v1(text,text,text,text,text,text)')
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee<>p.proowner)
 ) THEN RAISE EXCEPTION 'V3_REBIND_INSTALLED_EXECUTE_ACL_HOLD'; END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure('v3_cas_audit.read_paper_release_epoch_v1(text)')
   AND pg_get_userbyid(p.proowner)='postgres' AND p.prosecdef AND p.provolatile='s'
   AND p.proacl::text='{postgres=X/postgres,v3_cas_audit_reader=X/postgres}'
   AND encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')='__READER_PIN__'
 ) THEN RAISE EXCEPTION 'V3_REBIND_INSTALLED_READER_CONTRACT_HOLD'; END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_class c WHERE c.oid=to_regclass('v3_cas_audit.runtime_rebind_v1')
   AND pg_get_userbyid(c.relowner)='postgres' AND c.relrowsecurity
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a WHERE a.grantee<>c.relowner)
 ) THEN RAISE EXCEPTION 'V3_REBIND_INSTALLED_AUDIT_CONTRACT_HOLD'; END IF;
END $installed$;
'@
   $sql=$sql.Replace('__REBIND_PIN__',[string]$plan.rebind_definition_sha256).Replace('__READER_PIN__',[string]$plan.reader_definition_sha256)
   $sqlRel='supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql'
   $repair=Get-Variable -Name 'V3NativeReaderRepair' -ValueOnly -ErrorAction SilentlyContinue
   $source=$null
   if($null -ne $repair){
    if([string]$repair.release_id -cne [string]$Auth.claims.release_id -or
       [string]$repair.writer_commit -cne [string]$Auth.claims.release_commit -or
       [string]$repair.stop_receipt_sha256 -cne $stopSha -or
       [string]$repair.reader_sha256 -cne [string]$plan.reader_definition_sha256){
     throw 'V3_REBIND_REPAIR_CONTEXT_HOLD'
    }
    $source=Read-V3RoutineRepairSql ([string]$repair.repair_commit) $repair.installed_pins
    if((Get-V3ReleaseSha256 $source) -cne [string]$repair.sql_sha256){
     throw 'V3_REBIND_REPAIR_SQL_PIN_HOLD'
    }
   }elseif($Inventory.ContainsKey($sqlRel)){
    $source=Read-V3ReleaseLocalBytes (Join-Path $PackageRoot $sqlRel) 1048576
    if((Get-V3ReleaseSha256 $source) -cne $Inventory[$sqlRel]){throw 'V3_REBIND_SQL_ARTIFACT_HOLD'}
   }
   # Both the new-transition inventory and the resume repair context verify these bytes.
   if($null -eq $source){throw 'V3_REBIND_SQL_ARTIFACT_HOLD'}
   $repairBodyPin=Get-V3RoutineRebindRepairBodySha256 ([Text.UTF8Encoding]::new($false,$true).GetString($source))
   $repairDefinition=@"
p.provolatile='v'
    AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
    AND p.prorettype='jsonb'::regtype AND NOT p.proretset
    AND p.proconfig=ARRAY['search_path=pg_catalog']
    AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='$repairBodyPin'
"@
   $sql=$sql.Replace('__REBIND_REPAIR_DEFINITION__',$repairDefinition)
   if($null -ne $source){
    $text=[Text.UTF8Encoding]::new($false,$true).GetString($source)
    if($text.Contains('v3_same_series.reader_verify_only')){
     $blocks=[regex]::Matches($text,'(?ms)^DO \$reader_patch\$\r?\n.*?^END \$reader_patch\$;')
     if($blocks.Count -ne 1){throw 'V3_REBIND_READER_VERIFIER_SOURCE_HOLD'}
     $strictReaderHash="   AND encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')='"+[string]$plan.reader_definition_sha256+"'"
     $sql=$sql.Replace([string][char]13,'')
     $readerAcl="   AND p.proacl::text='{postgres=X/postgres,v3_cas_audit_reader=X/postgres}'"
     $readerClause=$readerAcl+[char]10+$strictReaderHash
     if(([regex]::Matches($sql,[regex]::Escape($readerClause))).Count -ne 1){
      throw 'V3_REBIND_READER_VERIFIER_SQL_HOLD'
     }
     $sql=$sql.Replace($readerClause,$readerAcl)
     $sql += [char]10+"SET LOCAL v3_same_series.reader_verify_only='on';"+[char]10+
      "SET LOCAL v3_same_series.predecessor_reader_sha256='"+[string]$plan.reader_definition_sha256+"';"+[char]10+
      $blocks[0].Value+[char]10
    }
   }
  }
  if($ResolveOnly){
   # A new signed rebind phase may close, but must never activate, a superseded target.
   if(-not $reader.PSObject.Properties['rebind_attempt_state'] -or
      [string]$reader.rebind_attempt_state -cne 'NO_ATTEMPT' -or
      -not (Test-V3SameSeriesReaderCurrent $reader)){throw 'V3_REBIND_RESOLVE_FRESH_NO_ATTEMPT_HOLD'}
   $anchor=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($base+'.same-series.stop.attempted.json'))
   Assert-V3RoutineReusableDrain $ctx $plan $t $stop $anchor $writer
  }
  $encoded=[Convert]::ToBase64String($raw)
  $expiry=if($null -ne $Auth.expires_at){$Auth.expires_at.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")}else{''}
  $epoch=[string]$old.cas_epoch.epoch_id
  $tail=@'

SET LOCAL v3_same_series.scope='__SCOPE__';
DO $deadline$ BEGIN IF clock_timestamp()>=NULLIF('__EXPIRY__','')::timestamptz THEN RAISE EXCEPTION 'V3_REBIND_EXPIRED'; END IF; END $deadline$;
SELECT v3_cas_audit.rebind_paper_runtime_v1('__EPOCH__',convert_from(decode('__ENCODED__','base64'),'UTF8'),'__TRANSITION__','__APPROVAL__','__STOP__','__PACKET__')::text;
DO $deadline$ BEGIN IF clock_timestamp()>=NULLIF('__EXPIRY__','')::timestamptz THEN RAISE EXCEPTION 'V3_REBIND_EXPIRED'; END IF; END $deadline$;
COMMIT;
'@
  $tail=$tail.Replace('__SCOPE__',$(if($ResolveOnly){'V3_PAPER_SAME_SERIES_REBIND_RESOLVE'}else{'V3_PAPER_SAME_SERIES_REBIND'})).Replace('__EXPIRY__',$expiry).Replace('__EPOCH__',$epoch).Replace('__ENCODED__',$encoded)
  $tail=$tail.Replace('__TRANSITION__',[string]$plan.transition_sha256).Replace('__APPROVAL__',[string]$Auth.approval_sha256)
  $sql += $tail.Replace('__STOP__',$stopSha).Replace('__PACKET__',[string]$plan.release_packet_sha256)
  if(-not $CaFile){
   $projectCa=Join-Path $env:USERPROFILE 'Downloads\prod-ca-2021.crt'
   if(Test-Path -LiteralPath $projectCa -PathType Leaf -ErrorAction Stop){$CaFile=$projectCa}
  }
  if($CaFile){$null=Read-V3ReleaseLocalBytes -Path $CaFile -MaxBytes 65536}
  $ownedPassword=$null
  try{
   if($null -eq $PostgresPassword){
    $ownedPassword=Read-Host 'Bestehendes Postgres-Passwort (wird nicht gespeichert)' -AsSecureString
    $PostgresPassword=$ownedPassword
   }
   Assert-V3PaperDeadline $ctx
   $null=Assert-V3SameSeriesHost $ctx $plan -Stopped
   $attempt=[ordered]@{state='DISPATCH_UNKNOWN';approval_sha256=$Auth.approval_sha256;
    transition_sha256=$plan.transition_sha256;stop_receipt_sha256=$stopSha;release_packet_sha256=$plan.release_packet_sha256}
   if($ResolveOnly){$attempt['resolve_only']=$true}
   Write-V3PaperReceipt $casLatch $attempt
   $wire=Invoke-V3ReleasePg -Sql $sql -Password $PostgresPassword -Ca $CaFile
  }finally{if($null -ne $ownedPassword){$ownedPassword.Dispose()}}
  $row=$wire|ConvertFrom-Json -ErrorAction Stop
  $binding=@{transition_sha256=[string]$plan.transition_sha256;approval_sha256=[string]$Auth.approval_sha256;
   stop_receipt_sha256=$stopSha;release_packet_sha256=[string]$plan.release_packet_sha256}
  $outcome=Get-V3SameSeriesCasOutcome $binding $row $t $epoch
  if($ResolveOnly -and $outcome -ceq 'NOT_EXECUTED'){
   Write-V3PaperReceipt ($base+'.cas.not-executed.json') $row
   return @{kind='V3_SAME_SERIES_REBIND_RESOLVED_WITHOUT_ACTIVATION';writer_started=$false;retry_authorized=$false}
  }
  if($ResolveOnly -or $outcome -cne 'COMMITTED'){
   throw 'V3_REBIND_RESULT_UNKNOWN_NO_RETRY'
  }
  Write-V3PaperReceipt ($base+'.cas.returned.json') $row
  return @{kind='V3_SAME_SERIES_CAS_RETURNED_INDEPENDENT_READER_REQUIRED';writer_started=$false;retry_authorized=$false}
 }finally{
  if($null -ne $intakePair){foreach($lease in $intakePair.leases){$lease.readonly_definition_handle.Dispose()}}
  if($held){$mutex.ReleaseMutex()};$mutex.Dispose()
 }
}

# The post-commit phases must correlate the real private-audit reader with
# both durable local latches; a caller-supplied committed flag is insufficient.
function Get-V3SameSeriesAuditContext($Context,$Reader) {
 $p=$Context.plan;$b=$Context.authorization.claims.bindings
 $rb=$p.same_series_runtime_transition_binding
 foreach($key in @('historical_cas_commit','transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
  $pattern=if($key -ceq 'historical_cas_commit'){'^[a-f0-9]{40}$'}else{'^[a-f0-9]{64}$'}
  if([string]$rb.$key -cnotmatch $pattern -or
     [string]$rb.$key -cne [string]$b.same_series_runtime_transition_binding.$key){throw 'V3_REBIND_POSTCOMMIT_BINDING_HOLD'}
 }
 $preRaw=Read-V3SameSeriesTradingBytes $p.same_series_precommit_plan_path
 if((Get-V3ReleaseSha256 $preRaw) -cne [string]$b.same_series_precommit_plan_sha256){throw 'V3_REBIND_PRECOMMIT_PLAN_PIN_HOLD'}
 $pre=Read-V3ReleaseJson -ObjectScopedKeys $preRaw
 if([string]$pre.kind -cne 'V3_PAPER_SAME_SERIES_TRANSITION_PLAN_V1' -or
    [string]$pre.repo_sha -cne $Context.commit -or [string]$pre.series_id -cne [string]$p.series_id -or
    [string]$pre.historical_cas_commit -cne [string]$rb.historical_cas_commit -or
    [string]$pre.transition_sha256 -cne [string]$rb.transition_sha256 -or
    [string]$pre.release_packet_sha256 -cne [string]$rb.release_packet_sha256){throw 'V3_REBIND_PRECOMMIT_PLAN_SCOPE_HOLD'}
 $tRaw=Read-V3SameSeriesTradingBytes $pre.transition_path 16384
 if((Get-V3ReleaseSha256 $tRaw) -cne [string]$rb.transition_sha256){throw 'V3_REBIND_POSTCOMMIT_TRANSITION_PIN_HOLD'}
 $t=Read-V3ReleaseJson -ObjectScopedKeys $tRaw
 $ct=$Reader.same_series_runtime_transition
 foreach($key in @('kind','series_id','previous_release_packet_sha256','rollback_bundle_sha256')){
  if(-not [string]$t.$key -or [string]$ct.$key -cne [string]$t.$key){throw 'V3_REBIND_POSTCOMMIT_TRANSITION_HOLD'}
 }
 foreach($side in @('previous','next')){
  foreach($key in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
   if(-not [string]$t.$side.$key -or [string]$ct.$side.$key -cne [string]$t.$side.$key){
    throw 'V3_REBIND_POSTCOMMIT_RUNTIME_HOLD'
   }
  }
 }
 if([string]$t.kind -cne 'V3_SAME_SERIES_RUNTIME_TRANSITION_V1' -or [string]$t.series_id -cne [string]$p.series_id){
  throw 'V3_REBIND_POSTCOMMIT_TRANSITION_KIND_HOLD'
 }
 $tc=$t.PSObject.Properties['committed_predecessor'];$cc=$ct.PSObject.Properties['committed_predecessor']
 if(($null -eq $tc) -ne ($null -eq $cc)){throw 'V3_REBIND_POSTCOMMIT_TRANSITION_HOLD'}
 if($null -ne $tc){
  foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   if([string]$tc.Value.$key -cne [string]$cc.Value.$key){throw 'V3_REBIND_POSTCOMMIT_TRANSITION_HOLD'}
  }
  foreach($key in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
   if([string]$tc.Value.identity.$key -cne [string]$cc.Value.identity.$key){throw 'V3_REBIND_POSTCOMMIT_TRANSITION_HOLD'}
  }
 }
 $oldRaw=Read-V3SameSeriesTradingBytes $pre.previous_plan_path
 if((Get-V3ReleaseSha256 $oldRaw) -cne [string]$pre.previous_plan_sha256){throw 'V3_REBIND_POSTCOMMIT_PREVIOUS_PLAN_HOLD'}
 $old=Read-V3ReleaseJson -ObjectScopedKeys $oldRaw
 foreach($key in @('repo_sha','bundle_sha256','strategy_sha256')){
  if([string]$old.$key -cne [string]$t.previous.$key -or
     [string]$p.$key -cne [string]$t.next.$key -or
     [string]$Reader.$key -cne [string]$t.next.$key){throw 'V3_REBIND_POSTCOMMIT_IDENTITY_HOLD'}
 }
 if([string]$old.kind -cne 'V3_ONE_TIME_PAPER_RELEASE_PLAN_V1' -or
    [string]$old.series_id -cne [string]$p.series_id -or
    [string]$Reader.successor_series_id -cne [string]$p.series_id -or
    [string]$Reader.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' -or
    [string]$Reader.release_commit -cne [string]$rb.historical_cas_commit){throw 'V3_REBIND_POSTCOMMIT_READER_HOLD'}
 Assert-V3PaperEpochReceipt $Reader $old.cas_epoch
 Assert-V3PaperEpochReceipt $Reader $p.cas_epoch
 foreach($key in @('preinvoke_epoch_id','preinvoke_intent_id','preinvoke_request_sha256',
   'preinvoke_source_sha256','preinvoke_fence_sha256','preinvoke_inhibit_receipt_sha256')){
  if(-not [string]$old.cas_request.new_v3_config.$key -or
     [string]$Reader.$key -cne [string]$old.cas_request.new_v3_config.$key -or
     [string]$Reader.$key -cne [string]$p.cas_request.new_v3_config.$key){throw 'V3_REBIND_POSTCOMMIT_ORIGINAL_CAS_HOLD'}
 }
 $base=Get-V3PaperStateBase $Context.authorization.claims.release_id
 $stopRaw=Read-V3ReleaseLocalBytes ($base+'.same-series.stop.completed.json')
 if((Get-V3ReleaseSha256 $stopRaw) -cne [string]$rb.stop_receipt_sha256){throw 'V3_REBIND_POSTCOMMIT_STOP_PIN_HOLD'}
 $stop=Read-V3ReleaseJson -ObjectScopedKeys $stopRaw
 if([string]$stop.kind -cne 'V3_SAME_SERIES_STOP_ORIGINALHOST_V1' -or
    [string]$stop.state -cne 'DISABLED_NO_WRITER_PROCESS' -or
    [string]$stop.release_id -cne [string]$Context.authorization.claims.release_id -or
    [string]$stop.series_id -cne [string]$p.series_id -or
    $stop.cloud_cas_performed -ne $false -or $stop.writer_started -ne $false -or $stop.real_money_actions -ne $false){
  throw 'V3_REBIND_POSTCOMMIT_STOP_SCOPE_HOLD'
 }
 foreach($key in @('transition_sha256','release_packet_sha256','previous_fence_sha256','previous_writer_action_sha256')){
  if([string]$stop.$key -cne [string]$pre.$key){throw 'V3_REBIND_POSTCOMMIT_STOP_BINDING_HOLD'}
 }
 if((Get-V3SameSeriesRecordedCas $base $rb $t ([string]$old.cas_epoch.epoch_id)).outcome -cne 'COMMITTED'){throw 'V3_REBIND_POSTCOMMIT_CAS_LATCH_HOLD'}
 return [pscustomobject]@{pre=$pre;transition=$t;previous_plan=$old;base=$base;stop=$stop;binding=$rb}
}
function Assert-V3SameSeriesWriterDisabled {
 $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
 if($task.State -cne 'Disabled' -or $task.Settings.Enabled -ne $false -or
    @($task.Actions).Count -ne 1 -or $task.Settings.RestartCount -ne 0 -or
    [string]$task.Settings.MultipleInstances -cne 'IgnoreNew' -or [string]$task.Settings.ExecutionTimeLimit -cne 'PT0S' -or
    @(Get-V3SameSeriesWriterProcesses).Count){throw 'V3_REBIND_DISABLED_SINGLE_WRITER_HOLD'}
 Assert-V3PaperNoCompetingTasks
 return $task
}
function Invoke-V3PaperSameSeriesPrepareStart($Context,$Reader,[string]$PackageRoot,
 [string]$RuntimeSpecJson,[string]$AdmissionSha,[hashtable]$Inventory) {
 if([string]$Context.authorization.claims.scope -cne 'V3_PAPER_SAME_SERIES_PREPARE_START'){
  throw 'V3_REBIND_PREPARE_AUTHORITY_HOLD'
 }
 $p=$Context.plan;$b=$Context.authorization.claims.bindings
 $a=Get-V3SameSeriesAuditContext $Context $Reader
 $oldContext=[pscustomobject]@{authorization=$Context.authorization;commit=$a.previous_plan.repo_sha;
  plan=$a.previous_plan;fence=$Context.fence}
 Assert-V3SameSeriesPreflightPacket $PackageRoot $a.pre $a.transition $Inventory
 $null=Assert-V3SameSeriesHost $oldContext $a.pre -Stopped
 $spec=Read-V3PaperPinnedJson $RuntimeSpecJson $b.runtime_spec_sha256
 Assert-V3PaperRuntimeSpec $spec $p
 if([string]$spec.kind -cne 'V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1' -or
    [string]$spec.release_packet -cne [string]$a.pre.release_packet_path){
  throw 'V3_REBIND_PREPARE_RUNTIME_SPEC_HOLD'
 }
 $args=Get-V3PaperNativeActionArguments $p $PackageRoot $RuntimeSpecJson $AdmissionSha $Context.commit -PrepareDisabledAction
 $action=New-ScheduledTaskAction -Execute 'C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe' -Argument $args -WorkingDirectory $PackageRoot
 $actionSha=Get-V3PaperTaskActionSha256 $action
 if($actionSha -cne [string]$b.expected_native_task_action_sha256){throw 'V3_REBIND_PREPARE_SIGNED_ACTION_HOLD'}
 $before=[string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter')
 if((Get-V3ReleaseSha256 ([Text.Encoding]::UTF8.GetBytes($before))) -cne [string]$a.stop.disabled_writer_xml_sha256){
  throw 'V3_REBIND_PREPARE_STOPPED_TASK_DRIFT'
 }
 Assert-V3PaperDeadline $Context
 $attemptPath=$a.base+'.same-series.prepare.attempted.json'
 $attempt=@{approval_sha256=$Context.authorization.approval_sha256;transition_sha256=$a.binding.transition_sha256}
 if(Test-Path -LiteralPath $attemptPath -PathType Leaf){
  # Only the preceding original disabled Task/Fence checks establish that
  # this interrupted Prepare had no effects. Reuse its exact signed latch.
  $existing=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $attemptPath)
  if([string]$existing.approval_sha256 -cne [string]$attempt.approval_sha256 -or
     [string]$existing.transition_sha256 -cne [string]$attempt.transition_sha256 -or
     (Test-Path -LiteralPath ($a.base+'.same-series.prepare.completed.json')) -or
     (Test-Path -LiteralPath ($a.base+'.same-series.v3-disabled.xml')) -or
     (Test-Path -LiteralPath ($a.base+'.same-series.previous-fence.json'))){throw 'V3_REBIND_PREPARE_ATTEMPT_CONFLICT_HOLD'}
 }else{Write-V3PaperReceipt $attemptPath $attempt}
 Set-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -Action $action -ErrorAction Stop|Out-Null
 $task=Assert-V3SameSeriesWriterDisabled
 if((Get-V3PaperTaskActionSha256 $task.Actions[0]) -cne $actionSha){throw 'V3_REBIND_PREPARE_ACTION_READBACK_HOLD'}
 $after=[string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter')
 # Verify the only XML delta is the explicitly signed action.
 [xml]$x=$before;[xml]$y=$after
 $n1=$x.SelectSingleNode('/*[local-name()="Task"]/*[local-name()="Actions"]')
 $n2=$y.SelectSingleNode('/*[local-name()="Task"]/*[local-name()="Actions"]')
 if($null -eq $n1 -or $null -eq $n2){throw 'V3_REBIND_PREPARE_XML_ACTION_HOLD'}
 if($n1.Attributes.Count -ne $n2.Attributes.Count){throw 'V3_REBIND_PREPARE_XML_ACTION_SCOPE_HOLD'}
 foreach($attribute in $n1.Attributes){
  if($null -eq $n2.Attributes[$attribute.Name] -or $n2.Attributes[$attribute.Name].Value -cne $attribute.Value){
   throw 'V3_REBIND_PREPARE_XML_ACTION_SCOPE_HOLD'
  }
 }
 $null=$n1.ParentNode.RemoveChild($n1);$null=$n2.ParentNode.RemoveChild($n2)
 if($x.DocumentElement.OuterXml -cne $y.DocumentElement.OuterXml){throw 'V3_REBIND_PREPARE_NON_ACTION_XML_DRIFT'}
 $xmlPath=$a.base+'.same-series.v3-disabled.xml'
 $xmlBytes=[Text.Encoding]::UTF8.GetBytes($after)
 $stream=[IO.File]::Open($xmlPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::Read)
 try{$stream.Write($xmlBytes,0,$xmlBytes.Length);$stream.Flush($true)}finally{$stream.Dispose()}
 $xmlSha=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $xmlPath 1048576)
 if($xmlSha -cne (Get-V3ReleaseSha256 $xmlBytes)){throw 'V3_REBIND_PREPARE_XML_BACKUP_HOLD'}
 # Preserve the committed old-intake fence and its ACL. Change only the
 # three runtime identity fields after the independently observed Cloud commit.
 $f=Assert-V3PaperFence $oldContext @('CLOUD_COMMITTED')
 if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $Context.fence)) -cne [string]$a.pre.previous_fence_sha256){
  throw 'V3_REBIND_PREPARE_ORIGINAL_FENCE_DRIFT'
 }
 $acl=Get-Acl -LiteralPath $Context.fence
 $f.proposed_v3_repo_sha=$p.repo_sha
 $f.proposed_v3_bundle_sha256=$p.bundle_sha256
 $f.proposed_v3_strategy_sha256=$p.strategy_sha256
 $tmp=$Context.fence+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
 $backup=$a.base+'.same-series.previous-fence.json'
 Write-V3PaperReceipt $tmp $f
 Set-Acl -LiteralPath $tmp -AclObject $acl
 Assert-V3PaperDeadline $Context
 $null=Assert-V3SameSeriesWriterDisabled
 if([IO.File]::Exists($backup) -or
    (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $Context.fence)) -cne [string]$a.pre.previous_fence_sha256){
  throw 'V3_REBIND_PREPARE_FENCE_REPLACE_HOLD'
 }
 [IO.File]::Replace($tmp,$Context.fence,$backup)
 if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $backup)) -cne [string]$a.pre.previous_fence_sha256 -or
    (Get-Acl -LiteralPath $Context.fence).Sddl -cne $acl.Sddl){throw 'V3_REBIND_PREPARE_FENCE_BACKUP_OR_ACL_HOLD'}
 $null=Assert-V3PaperFence $Context @('CLOUD_COMMITTED')
 $null=Assert-V3SameSeriesWriterDisabled
 $result=[ordered]@{kind='V3_SAME_SERIES_DISABLED_START_PREPARED_V1';release_id=$Context.authorization.claims.release_id;
  series_id=$p.series_id;repo_sha=$p.repo_sha;bundle_sha256=$p.bundle_sha256;strategy_sha256=$p.strategy_sha256;
  transition_sha256=$a.binding.transition_sha256;approval_sha256=$a.binding.approval_sha256;
  stop_receipt_sha256=$a.binding.stop_receipt_sha256;release_packet_sha256=$a.binding.release_packet_sha256;
  preparation_approval_sha256=$Context.authorization.approval_sha256;native_task_action_sha256=$actionSha;
  disabled_writer_xml_path=$xmlPath;disabled_writer_xml_sha256=$xmlSha;
  fence_sha256=(Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $Context.fence));
  runtime_spec_sha256=$b.runtime_spec_sha256;observed_at_utc=[datetimeoffset]::UtcNow.ToString('o');
  writer_started=$false;real_money_actions=$false}
 $path=$a.base+'.same-series.prepare.completed.json'
 Write-V3PaperReceipt $path $result
 return @{kind=$result.kind;receipt_path=$path;receipt_sha256=(Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $path));
  disabled_writer_xml_path=$xmlPath;disabled_writer_xml_sha256=$xmlSha;writer_started=$false}
}
function Assert-V3SameSeriesActivationPrepared($Context,$Reader) {
 $a=Get-V3SameSeriesAuditContext $Context $Reader
 $b=$Context.authorization.claims.bindings
 $raw=Read-V3ReleaseLocalBytes ($a.base+'.same-series.prepare.completed.json')
 if((Get-V3ReleaseSha256 $raw) -cne [string]$b.same_series_prepared_receipt_sha256){throw 'V3_REBIND_ACTIVATION_PREPARE_RECEIPT_HOLD'}
 $r=Read-V3ReleaseJson -ObjectScopedKeys $raw
 if([string]$r.kind -cne 'V3_SAME_SERIES_DISABLED_START_PREPARED_V1' -or
    [string]$r.release_id -cne [string]$Context.authorization.claims.release_id -or
    $r.writer_started -ne $false -or $r.real_money_actions -ne $false){throw 'V3_REBIND_ACTIVATION_PREPARE_SCOPE_HOLD'}
 foreach($key in @('series_id','repo_sha','bundle_sha256','strategy_sha256')){
  if([string]$r.$key -cne [string]$Context.plan.$key){throw 'V3_REBIND_ACTIVATION_PREPARE_IDENTITY_HOLD'}
 }
 foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
  if([string]$r.$key -cne [string]$a.binding.$key){throw 'V3_REBIND_ACTIVATION_PREPARE_CAS_HOLD'}
 }
 $task=Assert-V3SameSeriesWriterDisabled
 $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'))
 if((Get-V3PaperTaskActionSha256 $task.Actions[0]) -cne [string]$r.native_task_action_sha256 -or
    (Get-V3ReleaseSha256 $xml) -cne [string]$r.disabled_writer_xml_sha256 -or
    (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $Context.fence)) -cne [string]$r.fence_sha256 -or
    [string]$r.runtime_spec_sha256 -cne [string]$b.runtime_spec_sha256){throw 'V3_REBIND_ACTIVATION_PREPARE_DRIFT_HOLD'}
 $taskPins=@($Context.plan.tasks|Where-Object {$_.name -ceq 'CryptoMiniPC-V3PaperSingleWriter'})
 if($taskPins.Count -ne 1 -or [string]$taskPins[0].xml_path -cne [string]$r.disabled_writer_xml_path -or
    [string]$taskPins[0].xml_sha256 -cne [string]$r.disabled_writer_xml_sha256){throw 'V3_REBIND_ACTIVATION_TASK_PLAN_HOLD'}
 $null=Assert-V3PaperFence $Context @('CLOUD_COMMITTED')
 return $a
}
function Stop-V3SameSeriesFailedStart {
 Disable-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop|Out-Null
 $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
 if($task.State -ceq 'Running' -or @(Get-V3SameSeriesWriterProcesses).Count){
  Stop-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
 }
 $until=[datetimeoffset]::UtcNow.AddSeconds(40)
 do{
  $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
  if($task.State -ceq 'Disabled' -and -not $task.Settings.Enabled -and @(Get-V3SameSeriesWriterProcesses).Count -eq 0){break}
  Start-Sleep -Seconds 1
 }while([datetimeoffset]::UtcNow -lt $until)
 $null=Assert-V3SameSeriesWriterDisabled
}

# Restore is strictly before any CAS dispatch. It does not repair or undo
# a committed or ambiguous Cloud transition and never starts the new runtime.
function Invoke-V3SameSeriesPrecommitRestore($Context,$Plan,$Transition,$Reader,
 [string]$PackageRoot,[string]$Base,[string]$StopSha) {
 if($null -ne $Plan.PSObject.Properties['previous_failed_activation'] -or
    $null -ne $Plan.PSObject.Properties['previous_failed_writer']){
  throw 'V3_REBIND_FAILED_ACTIVATION_FORWARD_ONLY_HOLD'
 }
 if([string]$Context.authorization.claims.scope -cne 'V3_PAPER_SAME_SERIES_PRECOMMIT_RESTORE' -or
    [IO.File]::Exists($Base+'.cas.returned.json') -or
    [IO.File]::Exists($Base+'.same-series.prepare.attempted.json') -or
    [IO.File]::Exists($Base+'.activate.attempted.json')){throw 'V3_RESTORE_PRECOMMIT_ONLY_HOLD'}
 $casAttemptPath=$Base+'.cas.attempted.json'
 $resolvedAttempt=$null
 if([IO.File]::Exists($casAttemptPath)){
  # The caller already authenticated the current Reader envelope and its old
  # runtime/epoch binding. Only that envelope can prove terminal non-execution.
  $resolved=$Reader.PSObject.Properties['rebind_resolution']
  $attemptBytes=Read-V3ReleaseLocalBytes $casAttemptPath
  $attempt=Read-V3ReleaseJson -ObjectScopedKeys $attemptBytes
  if($null -eq $resolved -or $resolved.Value -isnot [pscustomobject] -or
     [string]$resolved.Value.outcome -cne 'NOT_EXECUTED' -or
     [string]$Reader.release_id -cne [string]$Context.authorization.claims.release_id -or
     [string]$attempt.state -cne 'DISPATCH_UNKNOWN' -or
     [string]$attempt.transition_sha256 -cne [string]$Plan.transition_sha256 -or
     [string]$attempt.release_packet_sha256 -cne [string]$Plan.release_packet_sha256 -or
     [string]$attempt.stop_receipt_sha256 -cne $StopSha){throw 'V3_RESTORE_REBIND_RESOLUTION_HOLD'}
  foreach($field in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   if([string]$attempt.$field -cnotmatch '^[a-f0-9]{64}$' -or
      [string]$resolved.Value.$field -cne [string]$attempt.$field){throw 'V3_RESTORE_REBIND_RESOLUTION_HOLD'}
  }
  $recorded=Get-V3SameSeriesRecordedCas $Base $attempt $Transition ([string]$Context.plan.cas_epoch.epoch_id)
  if($recorded.outcome -cne 'NOT_EXECUTED'){throw 'V3_RESTORE_REBIND_RESOLUTION_HOLD'}
  $resolvedAttempt=Get-V3ReleaseSha256 $attemptBytes
 }elseif($Reader.PSObject.Properties['rebind_resolution'] -or [IO.File]::Exists($Base+'.cas.not-executed.json')){
  throw 'V3_RESTORE_REBIND_RESOLUTION_HOLD'
 }
 foreach($key in @('previous_runtime_spec_sha256','previous_admission_sha256')){
  if([string]$Plan.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_RESTORE_ORIGINAL_AUTHORITY_PIN_HOLD'}
 }
 $old=$Context.plan;$boot=$old.runtime_bootstrap
 $oldRoot=Join-Path (Split-Path $PackageRoot -Parent) ('V3Paper-INACTIVE-'+([string]$Transition.previous.repo_sha).Substring(0,12))
 $files=Read-V3SameSeriesStage $oldRoot $Transition.previous
 $inv=Get-V3PaperReleaseInventory $oldRoot
 foreach($rel in $inv.Keys){
  if(-not $files.ContainsKey($rel) -or $files[$rel] -cne $inv[$rel]){throw 'V3_RESTORE_ORIGINAL_ARTIFACT_HOLD'}
 }
 $leases=Open-V3ReleasePackageReadLease $oldRoot $inv
 try{
  $admission=Read-V3SameSeriesTradingBytes $boot.admission_json
  $pin=Assert-V3ReleaseAuthorityAdmission $admission $Plan.previous_admission_sha256 $old.repo_sha -AllowPaperRoutineAdmission
  $raw=Read-V3SameSeriesTradingBytes $boot.approval_json
  if((Get-V3ReleaseSha256 $raw) -cne [string]$Plan.previous_runtime_approval_sha256){throw 'V3_RESTORE_ORIGINAL_RUNTIME_APPROVAL_HOLD'}
  $params=@{Payload=$raw;Cms=(Read-V3SameSeriesTradingBytes $boot.approval_cms 32768);
   ReviewedAuthorityCertificateSha256=$pin;Scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';
   ExpectedReleaseCommit=$old.repo_sha;ExpectedArtifacts=$inv}
  $runtime=Assert-V3OneTimeReleaseAuthorization @params
  $b=$runtime.claims.bindings
  if([string]$b.plan_sha256 -cne [string]$Plan.previous_plan_sha256 -or
     [string]$b.runtime_spec_sha256 -cne [string]$Plan.previous_runtime_spec_sha256){
   throw 'V3_RESTORE_ORIGINAL_RUNTIME_PLAN_HOLD'
  }
  $spec=Read-V3PaperPinnedJson $Plan.previous_runtime_spec_path $Plan.previous_runtime_spec_sha256
  Assert-V3PaperRuntimeSpec $spec $old
  if([string]$spec.kind -cne 'V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1' -or
     [string]$spec.paper_plan -cne [string]$Plan.previous_plan_path){throw 'V3_RESTORE_ORIGINAL_SPEC_HOLD'}
  $oldCtx=[pscustomobject]@{authorization=$runtime;commit=$old.repo_sha;plan=$old;fence=$Context.fence}
  $prior=Read-V3PaperIndependentReceipt $oldCtx $boot.host_receipt $boot.host_cms $b.host_receipt_sha256
  $null=Get-V3PaperRepeatedStart $oldCtx $spec $prior
  $priorActivation=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ((Get-V3PaperStateBase $runtime.claims.release_id)+'.activate.attempted.json'))
  if([string]$priorActivation.runtime_approval_sha256 -cne [string]$runtime.approval_sha256 -or
     [string]$priorActivation.post_cas_receipt_sha256 -cne [string]$b.host_receipt_sha256){
   throw 'V3_RESTORE_ORIGINAL_ACTIVATION_LATCH_HOLD'
  }
  $task=Assert-V3SameSeriesHost $Context $Plan -Stopped
  if([string]$task.Actions[0].Arguments -cne (Get-V3PaperNativeActionArguments $old $oldRoot $Plan.previous_runtime_spec_path $Plan.previous_admission_sha256 $old.repo_sha) -or
     (Get-V3PaperTaskActionSha256 $task.Actions[0]) -cne [string]$b.start_authority.native_task_action_sha256 -or
     [string]$b.start_authority.native_task_launcher_file_sha256 -cne $inv['paper_evaluator/v3_paper_minipc_native_launcher_v1.py']){
   throw 'V3_RESTORE_ORIGINAL_ACTION_BINDING_HOLD'
  }
  Assert-V3PaperDeadline $Context
  Assert-V3PaperDeadline $oldCtx
  if(-not (Test-V3SameSeriesReaderCurrent $Reader) -or
     [IO.File]::Exists($Base+'.cas.returned.json') -or
     [IO.File]::Exists($Base+'.same-series.prepare.attempted.json') -or
     [IO.File]::Exists($Base+'.activate.attempted.json') -or
     ($resolvedAttempt -and ((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $casAttemptPath)) -cne $resolvedAttempt -or
      (Get-V3SameSeriesRecordedCas $Base $attempt $Transition ([string]$Context.plan.cas_epoch.epoch_id)).outcome -cne 'NOT_EXECUTED')) -or
     (-not $resolvedAttempt -and [IO.File]::Exists($casAttemptPath))){
   throw 'V3_RESTORE_CURRENT_PRECOMMIT_READER_HOLD'
  }
  Write-V3PaperReceipt ($Base+'.same-series.restore.attempted.json') @{
   approval_sha256=$Context.authorization.approval_sha256;stop_receipt_sha256=$StopSha;
   transition_sha256=$Plan.transition_sha256;original_runtime_approval_sha256=$runtime.approval_sha256}
  try{
   Assert-V3PaperDeadline $Context
   Enable-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop|Out-Null
   $startedAt=[datetimeoffset]::UtcNow
   Start-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
   $until=$startedAt.AddSeconds((Get-V3PaperStartObservationSeconds))
   do{
    $health=Get-V3PaperRepeatedHealth $oldCtx $runtime $task.Actions[0] $startedAt
    if($null -ne $health){
     $result=[ordered]@{kind='V3_SAME_SERIES_PRECOMMIT_ORIGINAL_RUNTIME_RESTORED_V1';
      series_id=$old.series_id;repo_sha=$old.repo_sha;bundle_sha256=$old.bundle_sha256;
      strategy_sha256=$old.strategy_sha256;cloud_cas_performed=$false;new_writer_started=$false;
      original_runtime_readback=$health}
     Write-V3PaperReceipt ($Base+'.same-series.restore.completed.json') $result
     return $result
    }
    Start-Sleep -Seconds 2
   }while([datetimeoffset]::UtcNow -lt $until)
   throw 'V3_RESTORE_ORIGINAL_HEALTH_HOLD_NO_RETRY'
  }catch{
   Stop-V3SameSeriesFailedStart
   throw
  }
 }finally{foreach($stream in $leases){$stream.Dispose()}}
}


# Routine release coordination: foreground only, existing Mistral transport.
# The shared directory is NOT authority. All effects still run exclusively
# through the exact CMS-bound native phase operator.
function Get-V3RoutineHandoffDirectory([string]$Role,[string]$Id) {
 if($Id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or
    $env:OS -cne 'Windows_NT' -or -not [Environment]::UserInteractive -or
    $env:GITHUB_ACTIONS -eq 'true' -or $PSVersionTable.PSEdition -cne 'Desktop'){
  throw 'V3_ROUTINE_HANDOFF_ORIGINAL_INTERACTIVE_WINDOWS_REQUIRED'
 }
 if($Role -ceq 'MiniPC'){
  Assert-V3OriginalInteractiveOwner
  $mapping=@(Get-SmbShare -Name 'Mistral_450' -ErrorAction Stop)
  if($mapping.Count -ne 1 -or ([string]$mapping[0].Path).TrimEnd('\') -ine 'D:'){throw 'V3_ROUTINE_EXISTING_MISTRAL_MAPPING_HOLD'}
  $base=Join-Path ([string]$mapping[0].Path) 'V3-PR682-Authority-Handoff'
 }elseif($Role -ceq 'Notebook'){
  if($env:COMPUTERNAME -ieq 'MINI-PC'){throw 'V3_ROUTINE_INDEPENDENT_NOTEBOOK_REQUIRED'}
  $mapping=@(Get-PSDrive -Name M -PSProvider FileSystem -ErrorAction Stop)
  if($mapping.Count -ne 1 -or ([string]$mapping[0].DisplayRoot).TrimEnd('\') -ine '\\192.168.178.179\Mistral_450'){
   throw 'V3_ROUTINE_EXISTING_MISTRAL_MAPPING_HOLD'
  }
  $base='M:\V3-PR682-Authority-Handoff'
 }else{throw 'V3_ROUTINE_ROLE_HOLD'}
 $item=Get-Item -LiteralPath $base -Force -ErrorAction Stop
 if(-not $item.PSIsContainer -or [bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint)){
  throw 'V3_ROUTINE_HANDOFF_BASE_HOLD'
 }
 return (Join-Path $base $Id)
}
function Get-V3RoutineRestoreRequestStem([string]$Share,
 [ValidateSet('PaperSameSeriesRestore','PaperSameSeriesReadOnly','PaperSameSeriesRebind','PaperActivate')][string]$Phase='PaperSameSeriesRestore',[string]$ExpectedCommit='', [switch]$IncludeReady) {
 if(-not (Test-Path -LiteralPath $Share -ErrorAction Stop)){return}
 $base=Split-Path $Share -Parent
 $id=Split-Path $Share -Leaf
 # Local authority selects a mutating recovery; the peer reads the exact
 # published locator. Read-only auxiliary requests never replace local authority.
 $current=if($env:COMPUTERNAME -ceq 'MINI-PC' -and $Phase -cne 'PaperSameSeriesReadOnly'){
  Get-V3RoutineCurrentSelection 'C:\Users\ADMIN\Trading\State'
 }elseif(Test-Path -LiteralPath (Join-Path $base 'current-operation.json') -PathType Leaf){
  Read-V3RoutineCurrentSelectionBytes (Read-V3RoutineSharedBytes $base 'current-operation.json' 16384)
 }
 if($null -eq $current -or [string]$current.release_id -cne $id -or [string]$current.directory_leaf -cne $id){return}
 $suffix=if($Phase -ceq 'PaperSameSeriesRebind'){'-[a-f0-9]{32}'}else{'(?:-[a-f0-9]{32})?'}
 if([string]$current.request_leaf -cnotmatch ('^('+[regex]::Escape($Phase)+$suffix+')[.]request[.]json$')){return}
 $stem=$Matches[1]
 $null=Read-V3RoutineSelectedRequest $current $base
 if($ExpectedCommit -and [string]$current.release_commit -cne $ExpectedCommit){return}
 if($IncludeReady -or -not (Test-Path -LiteralPath (Join-Path $Share ($stem+'.ready.json')))){return $stem}
}
function Test-V3RoutineRebindRequestRepair($Request,[string]$Leaf,[string]$RepairCommit,[string]$ExpectedId,[string]$ExpectedReleaseCommit) {
 # repair_commit is provenance of the published request, not operating
 # authority. Both sides authenticate the exact original plan/STOP/CMS;
 # the current repair implementation has its own verified package identity.
 $fields=if($null -ne $Request){(@($Request.PSObject.Properties.Name | Sort-Object)-join '|')}else{''}
 $initial=$fields -ceq 'action_sha256|mode|plan_sha256|prior_approval_sha256|prior_phase|release_commit|release_id|repair_commit|resolve_only|stop_receipt_sha256'
 if($null -eq $Request -or $RepairCommit -cnotmatch '^[a-f0-9]{40}$' -or
    ($fields -cne 'action_sha256|mode|plan_sha256|prior_approval_sha256|release_commit|release_id|repair_commit|stop_receipt_sha256' -and -not $initial) -or
    ($initial -and ($Request.prior_phase -cnotin @('PaperSameSeriesStop','PaperSameSeriesRebind') -or $Request.resolve_only -isnot [bool] -or -not $Request.resolve_only)) -or
    [string]$Request.repair_commit -cnotmatch '^[a-f0-9]{40}$' -or
    [string]$Request.release_id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or
    [string]$Request.release_commit -cnotmatch '^[a-f0-9]{40}$' -or
    [string]$Request.release_id -cne $ExpectedId -or [string]$Request.release_commit -cne $ExpectedReleaseCommit -or
    [string]$Request.mode -cne 'PaperSameSeriesRebind' -or
    $null -ne $Request.action_sha256){return $false}
 foreach($field in @('plan_sha256','prior_approval_sha256','stop_receipt_sha256')){
  if([string]$Request.$field -cnotmatch '^[a-f0-9]{64}$'){return $false}
 }
 return ($Leaf -ceq ('PaperSameSeriesRebind-'+([string]$Request.prior_approval_sha256).Substring(0,32)+'.request.json'))
}
# One durable Mini-PC operation selection. Mistral carries an exact copy as a
# locator, never as signing/dispatch authority. All existing CMS, plan, STOP,
# independent Cloud reader and native no-replay guards still apply.
function Read-V3RoutineCurrentSelectionBytes([byte[]]$Bytes) {
 $current=Read-V3ReleaseJson -ObjectScopedKeys $Bytes
 if((@($current.PSObject.Properties.Name | Sort-Object)-join '|') -cne
    'directory_leaf|kind|release_commit|release_id|request_leaf|request_sha256|stop_reuse' -or
    [string]$current.kind -cne 'V3_ROUTINE_CURRENT_OPERATION_V1' -or
    [string]$current.release_id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or
    [string]$current.release_commit -cnotmatch '^[a-f0-9]{40}$' -or
    [string]$current.request_sha256 -cnotmatch '^[a-f0-9]{64}$'){
  throw 'V3_CURRENT_OPERATION_IDENTITY_HOLD'
 }
 $id=[string]$current.release_id
 if([string]$current.directory_leaf -ceq ($id+'-READONLY-PREPARATION')){
  if([string]$current.request_leaf -cne 'preparation.request.json'){throw 'V3_CURRENT_OPERATION_REQUEST_HOLD'}
 }elseif([string]$current.directory_leaf -cne $id -or
    [string]$current.request_leaf -cnotmatch '^(?:handoff[.]ready[.]json|Paper(?:SameSeriesStop|SameSeriesRebind|SameSeriesPrepareStart|Activate|StagePositionParameters|SameSeriesRestore|SameSeriesReadOnly|Rollback)(?:-[a-f0-9]{32})?[.]request[.]json)$' -or
    $null -ne $current.stop_reuse){throw 'V3_CURRENT_OPERATION_REQUEST_HOLD'}
 if($null -ne $current.stop_reuse){
  if((@($current.stop_reuse.PSObject.Properties.Name | Sort-Object)-join '|') -cne
     'approval_sha256|release_id|release_packet_sha256|stop_receipt_sha256|transition_sha256' -or
     [string]$current.stop_reuse.release_id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or
     [string]$current.stop_reuse.release_id -ceq $id){throw 'V3_CURRENT_OPERATION_STOP_LINK_HOLD'}
  foreach($field in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   if([string]$current.stop_reuse.$field -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_CURRENT_OPERATION_STOP_LINK_HOLD'}
  }
 }
 return $current
}
function Get-V3RoutineCurrentSelection([string]$State) {
 $path=Join-Path $State 'v3-paper-current-operation.json'
 if(-not (Test-Path -LiteralPath $path -ErrorAction Stop)){return $null}
 return Read-V3RoutineCurrentSelectionBytes (Read-V3ReleaseLocalBytes $path 16384)
}
function Read-V3RoutineSelectedRequest($Current,[string]$Base) {
 $dir=Join-Path $Base ([string]$Current.directory_leaf)
 $request=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $dir ([string]$Current.request_leaf) 16384 ([string]$Current.request_sha256))
 if([string]$request.release_id -cne [string]$Current.release_id -or
    [string]$request.release_commit -cne [string]$Current.release_commit){throw 'V3_CURRENT_OPERATION_REQUEST_BINDING_HOLD'}
 $link=if($request.PSObject.Properties['stop_reuse']){$request.stop_reuse}
 if(($null -eq $link) -ne ($null -eq $Current.stop_reuse)){throw 'V3_CURRENT_OPERATION_STOP_LINK_HOLD'}
 if($null -ne $link){
  foreach($field in @('release_id','transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   if([string]$link.$field -cne [string]$Current.stop_reuse.$field){throw 'V3_CURRENT_OPERATION_STOP_LINK_HOLD'}
  }
 }
 return $request
}
function Write-V3RoutineCurrentSelectionBytes([string]$Path,[byte[]]$Bytes) {
 $null=Read-V3RoutineCurrentSelectionBytes $Bytes
 if(-not (Test-Path -LiteralPath $Path -ErrorAction Stop)){
  Write-V3RoutineNewBytes $Path $Bytes
  return
 }
 # Replace a complete validated record, never truncate it. A crash leaves
 # either the old or the new whole record; the immutable originals stay put.
 $old=Read-V3ReleaseLocalBytes $Path 16384
 $null=Read-V3RoutineCurrentSelectionBytes $old
 if((Get-V3ReleaseSha256 $old) -ceq (Get-V3ReleaseSha256 $Bytes)){return}
 $tmp=Join-Path (Split-Path $Path -Parent) ([guid]::NewGuid().ToString('N')+'.tmp')
 try{
  Write-V3RoutineNewBytes $tmp $Bytes
  [IO.File]::Replace($tmp,$Path,[NullString]::Value)
 }finally{if([IO.File]::Exists($tmp)){[IO.File]::Delete($tmp)}}
}
function Assert-V3RoutineCurrentSelectionSuccessor($Previous,$Next,[string]$State,[string]$Base) {
 if($null -eq $Previous){return}
 if([string]$Previous.release_id -ceq [string]$Next.release_id){
  if([string]$Previous.release_commit -cne [string]$Next.release_commit){throw 'V3_CURRENT_OPERATION_COMMIT_HOLD'}
  return
 }
 $prefix=Join-Path $State ([string]$Previous.release_id)
 if([string]$Previous.request_leaf -ceq 'preparation.request.json'){
  $local=Join-Path (Split-Path $State -Parent) ('Staging/V3Routine-'+[string]$Previous.release_id)
  $terminalPath=Join-Path (Join-Path $Base ([string]$Previous.directory_leaf)) 'preparation.completed.json'
  if(-not (Test-Path -LiteralPath $local) -and
     -not (Test-Path -LiteralPath (Join-Path $Base ([string]$Previous.release_id))) -and
     -not (Test-Path -LiteralPath ($prefix+'.cas.attempted.json')) -and
     -not (Test-Path -LiteralPath ($prefix+'.same-series.stop.attempted.json')) -and
     (Test-Path -LiteralPath $terminalPath -PathType Leaf)){
   $done=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $terminalPath 16384)
   if([string]$done.release_id -ceq [string]$Previous.release_id -and
      [string]$done.release_commit -ceq [string]$Previous.release_commit -and
      [string]$done.status -ceq 'PREPARATION_READONLY_FAILED'){
    if(($null -eq $Previous.stop_reuse) -ne ($null -eq $Next.stop_reuse)){throw 'V3_CURRENT_OPERATION_STOP_LINK_HOLD'}
    if($null -ne $Previous.stop_reuse){
     foreach($field in @('release_id','transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
      if([string]$Previous.stop_reuse.$field -cne [string]$Next.stop_reuse.$field){throw 'V3_CURRENT_OPERATION_STOP_LINK_HOLD'}
     }
    }
    return
   }
  }
  throw 'V3_CURRENT_OPERATION_UNRESOLVED_HOLD'
 }
 $base=$prefix
 $committed=Test-Path -LiteralPath ($base+'.cas.returned.json') -PathType Leaf
 $notExecuted=Test-Path -LiteralPath ($base+'.cas.not-executed.json') -PathType Leaf
 if($committed -and $notExecuted){throw 'V3_CURRENT_OPERATION_CAS_CONFLICT_HOLD'}
 # A new stopped-predecessor preparation is possible only after the locked
 # resolver has persisted terminal NOT_EXECUTED for this exact old operation.
 if($null -ne $Next.stop_reuse -and [string]$Next.stop_reuse.release_id -ceq [string]$Previous.release_id){
  if($committed){
   $proof=Get-V3RoutineCommittedUnstartedBinding $State ([string]$Previous.release_id)
   $terminal=$proof.recorded.result
  }else{
   if(-not $notExecuted){throw 'V3_CURRENT_OPERATION_UNRESOLVED_HOLD'}
   $terminal=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($base+'.cas.not-executed.json'))
   if([string]$terminal.kind -cne 'V3_SAME_SERIES_REBIND_NOT_EXECUTED_V1'){throw 'V3_CURRENT_OPERATION_CAS_CONFLICT_HOLD'}
  }
  foreach($field in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   if([string]$terminal.$field -cne [string]$Next.stop_reuse.$field){throw 'V3_CURRENT_OPERATION_STOP_LINK_HOLD'}
  }
  return
 }
 # A completed activation/restore is no longer an in-flight transition.
 # This only retires the selection; the next preparation still proves the
 # actual live task, fence, CMS and Cloud independently before any effect.
 $local=Join-Path (Split-Path $State -Parent) ('Staging/V3Routine-'+[string]$Previous.release_id)
 $observation=Join-Path $local 'operation-observation.json'
 if($committed -and (Test-Path -LiteralPath $observation -PathType Leaf)){
  $done=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $observation)
  if([string]$done.kind -ceq 'V3_ROUTINE_ORIGINALHOST_OPERATION_OBSERVATION_V1' -and
     [string]$done.release_id -ceq [string]$Previous.release_id -and
     [string]$done.release_commit -ceq [string]$Previous.release_commit -and
     [string]$done.status -ceq 'NATIVE_START_AND_CURRENT_HEARTBEAT_OBSERVED'){return}
 }
 $restored=$base+'.same-series.restore.completed.json'
 if(-not $committed -and (Test-Path -LiteralPath $restored -PathType Leaf)){
  $done=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $restored)
  if([string]$done.kind -ceq 'V3_SAME_SERIES_PRECOMMIT_ORIGINAL_RUNTIME_RESTORED_V1' -and
     $done.cloud_cas_performed -eq $false -and $done.new_writer_started -eq $false){return}
 }
 throw 'V3_CURRENT_OPERATION_UNRESOLVED_HOLD'
}
function Publish-V3RoutineCurrentSelection([string]$State,[string]$Base,[string]$Dir,[string]$Leaf,[switch]$MigrationOnly) {
 $dirLeaf=Split-Path $Dir -Leaf
 if([IO.Path]::GetFullPath($Dir) -cne [IO.Path]::GetFullPath((Join-Path $Base $dirLeaf))){throw 'V3_CURRENT_OPERATION_DIRECTORY_HOLD'}
 $raw=Read-V3RoutineSharedBytes $Dir $Leaf 16384
 $request=Read-V3ReleaseJson -ObjectScopedKeys $raw
 # Windows PowerShell 5.1 must serialize an absent link as JSON null,
 # not the empty pipeline result of a subexpression inside a hashtable.
 $stopReuse=$null
 if($request.PSObject.Properties['stop_reuse']){$stopReuse=$request.stop_reuse}
 $current=[ordered]@{kind='V3_ROUTINE_CURRENT_OPERATION_V1';release_id=[string]$request.release_id;
  release_commit=[string]$request.release_commit;directory_leaf=$dirLeaf;request_leaf=$Leaf;
  request_sha256=(Get-V3ReleaseSha256 $raw);stop_reuse=$stopReuse}
 $bytes=ConvertTo-V3RoutineBytes $current
 $next=Read-V3RoutineCurrentSelectionBytes $bytes
 $null=Read-V3RoutineSelectedRequest $next $Base
 $mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
 $held=$false
 try{
  try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{$held=$true;throw 'V3_CURRENT_OPERATION_ABANDONED_HOLD'}
  if(-not $held){throw 'V3_CURRENT_OPERATION_CONCURRENT_HOLD'}
  $previous=Get-V3RoutineCurrentSelection $State
  # An operation selected while legacy originals were verified wins.
  # Never let a migration overwrite an existing current record or peer locator.
  if($MigrationOnly -and $null -ne $previous){throw 'V3_LEGACY_MIGRATION_ALREADY_BOUND_HOLD'}
  # Auxiliary parameter/read-only requests route the independent Notebook,
  # but do not replace the identity of an unfinished runtime transition.
  if($Leaf -cnotmatch '^Paper(?:StagePositionParameters|SameSeriesReadOnly)(?:-[a-f0-9]{32})?[.]request[.]json$'){
   Assert-V3RoutineCurrentSelectionSuccessor $previous $next $State $Base
   Write-V3RoutineCurrentSelectionBytes (Join-Path $State 'v3-paper-current-operation.json') $bytes
  }
  # Local selection is authoritative. Re-publishing the same bytes after a
  # lost mirror write is safe; no original request or receipt is overwritten.
  Write-V3RoutineCurrentSelectionBytes (Join-Path $Base 'current-operation.json') $bytes
 }finally{if($held){$mutex.ReleaseMutex()};$mutex.Dispose()}
}
function Get-V3RoutineSelectedNotebookRelease($Current,[string]$Base,[string]$Commit,[switch]$InstalledOperator,[switch]$IncludeRebindRecovery) {
 $request=Read-V3RoutineSelectedRequest $Current $Base
 $id=[string]$Current.release_id
 $candidateCommit=[string]$Current.release_commit
 $leaf=[string]$Current.request_leaf
 $resolution=if($IncludeRebindRecovery -and $leaf -cmatch '^(?:Paper(?:SameSeriesRestore|SameSeriesPrepareStart)|PaperActivate(?:-[a-f0-9]{32})?)[.]request[.]json$' -and
    $request.PSObject.Properties['rebind_resolution']){$request.rebind_resolution}
 $repair=$null -ne $resolution -and [string]$resolution.repair_commit -ceq $Commit
 $refresh=$IncludeRebindRecovery -and $leaf -cmatch '^PaperSameSeriesRebind-[a-f0-9]{32}[.]request[.]json$' -and
   (Test-V3RoutineRebindRequestRepair $request $leaf $Commit $id $candidateCommit)
 $restore=$IncludeRebindRecovery -and $leaf -cmatch '^PaperSameSeriesRestore(?:-[a-f0-9]{32})?[.]request[.]json$' -and
   [string]$request.mode -ceq 'PaperSameSeriesRestore' -and [string]$request.plan_sha256 -cmatch '^[a-f0-9]{64}$' -and
   -not $request.PSObject.Properties['rebind_resolution']
 if(-not ($repair -or $refresh -or $restore -or $InstalledOperator -or $candidateCommit -ceq $Commit)){
  throw 'V3_CURRENT_OPERATION_NOTEBOOK_COMMIT_HOLD'
 }
 if($InstalledOperator -or $IncludeRebindRecovery){return [pscustomobject]@{id=$id;commit=$candidateCommit;resolution=$resolution;precas_refresh=[bool]$refresh;precas_restore=[bool]$restore}}
 return $id
}
function Find-V3RoutineNotebookReleaseId([string]$Commit,[int]$Wait,[switch]$InstalledOperator,[switch]$IncludeRebindRecovery) {
 # Use the same device, drive and directory checks as an explicit handoff.
 $base=Split-Path (Get-V3RoutineHandoffDirectory 'Notebook' ('V3-ONETIME-'+('0'*32))) -Parent
 # The Mini-PC publishes the exact request. Never choose by historical
 # directory count, file age or enumeration order on the Notebook.
 if(-not (Test-Path -LiteralPath (Join-Path $base 'current-operation.json') -PathType Leaf -ErrorAction Stop)){
  throw 'V3_CURRENT_OPERATION_NOT_PUBLISHED_HOLD'
 }
 $current=Read-V3RoutineCurrentSelectionBytes (Read-V3RoutineSharedBytes $base 'current-operation.json' 16384)
 return Get-V3RoutineSelectedNotebookRelease $current $base $Commit -InstalledOperator:$InstalledOperator -IncludeRebindRecovery:$IncludeRebindRecovery
}
function ConvertTo-V3RoutineBytes($Object) {
 return ,([Text.UTF8Encoding]::new($false,$true).GetBytes(($Object|ConvertTo-Json -Depth 24 -Compress)))
}
function Write-V3RoutineNewBytes([string]$Path,[byte[]]$Bytes) {
 if($Bytes.Length -lt 1 -or $Bytes.Length -gt 1048576){throw 'V3_ROUTINE_HANDOFF_SIZE_HOLD'}
 $parent=Split-Path $Path -Parent
 $item=Get-Item -LiteralPath $parent -Force -ErrorAction Stop
 if(-not $item.PSIsContainer -or [bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint)){
  throw 'V3_ROUTINE_HANDOFF_PARENT_HOLD'
 }
 $tmp=Join-Path $parent ([guid]::NewGuid().ToString('N')+'.tmp')
 try{
  $stream=[IO.File]::Open($tmp,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
  try{$stream.Write($Bytes,0,$Bytes.Length);$stream.Flush($true)}finally{$stream.Dispose()}
  [IO.File]::Move($tmp,$Path)
 }finally{if([IO.File]::Exists($tmp)){[IO.File]::Delete($tmp)}}
}
function Read-V3RoutineSharedBytes([string]$Dir,[string]$Name,[int]$Max=65536,[string]$Pin='') {
 if($Name -cnotmatch '^[a-zA-Z0-9.-]{1,90}$' -or $Name.Contains('..')){throw 'V3_ROUTINE_HANDOFF_NAME_HOLD'}
 $folder=Get-Item -LiteralPath $Dir -Force -ErrorAction Stop
 $file=Get-Item -LiteralPath (Join-Path $Dir $Name) -Force -ErrorAction Stop
 if(-not $folder.PSIsContainer -or $file.PSIsContainer -or
    [bool](($folder.Attributes -bor $file.Attributes) -band [IO.FileAttributes]::ReparsePoint)){
  throw 'V3_ROUTINE_HANDOFF_PATH_HOLD'
 }
 # SMB or a local scanner can briefly hold an already-published marker.
 # Retry only opening the exact file; no operation or phase is replayed.
 $openWait=[Diagnostics.Stopwatch]::StartNew()
 while($true){
  try{
   $s=[IO.File]::Open($file.FullName,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
   break
  }catch{
   $cause=$_.Exception
   while($null -ne $cause.InnerException){$cause=$cause.InnerException}
   if($cause -isnot [IO.IOException] -or ($cause.HResult -band 0xffff) -notin @(32,33) -or
      $openWait.ElapsedMilliseconds -ge 2000){throw}
   Start-Sleep -Milliseconds 100
  }
 }
 try{
  if($s.Length -lt 1 -or $s.Length -gt $Max){throw 'V3_ROUTINE_HANDOFF_SIZE_HOLD'}
  $b=New-Object byte[] ([int]$s.Length)
  $n=0;while($n -lt $b.Length){$k=$s.Read($b,$n,$b.Length-$n);if($k -le 0){throw 'V3_ROUTINE_HANDOFF_SHORT_READ'};$n+=$k}
 }finally{$s.Dispose()}
 if($Pin -and ($Pin -cnotmatch '^[a-f0-9]{64}$' -or (Get-V3ReleaseSha256 $b) -cne $Pin)){throw 'V3_ROUTINE_HANDOFF_DIGEST_HOLD'}
 return ,$b
}
# Advisory GET wait metadata only, in the existing per-release Mistral handoff.
# This does not confer authority, change signed evidence or extend phase deadlines.
function Wait-V3RoutineMarker([string]$Dir,[string]$Name,[int]$Seconds,$RebindResolution,$VerifiedPreCasResume,$PreCasNotebookRequest,
 [switch]$AsBytes,[switch]$ActivationRefresh) {
 # A new recovery request pins the historical marker bytes. It does not
 # attribute a cause to the marker or make the request execution authority.
 $resolutionFields=@('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')
 $expectedMode=if($null -ne $RebindResolution){
  if([string]$RebindResolution.outcome -ceq 'NOT_EXECUTED'){'PaperSameSeriesRestore'}
  elseif([string]$RebindResolution.outcome -ceq 'COMMITTED'){'PaperSameSeriesPrepareStart'}
 }
 $recoveryWait=$expectedMode -and ($Name -cmatch ('^'+$expectedMode+
  $(if($expectedMode -ceq 'PaperSameSeriesRestore'){'(?:-[a-f0-9]{32})?'})+'[.](?:request|ready)[.]json$') -or
  ($expectedMode -ceq 'PaperSameSeriesPrepareStart' -and
   ($Name -cmatch '^PaperActivate(?:-[a-f0-9]{32})?[.](?:request|ready)[.]json$' -or
    $Name -cin @('prepared.completed.json','activation.completed.json','operation.reader.ready.json'))))
 $preCasWait=$false
 $preCasContext=$VerifiedPreCasResume
 if($null -ne $PreCasNotebookRequest){
  if($null -ne $RebindResolution -or $null -ne $VerifiedPreCasResume -or
     [string]$PreCasNotebookRequest.share -cne $Dir -or
     [string]$PreCasNotebookRequest.ready_leaf -cne $Name -or
     [string]$PreCasNotebookRequest.release_id -cne (Split-Path $Dir -Leaf) -or
     [string]$PreCasNotebookRequest.request_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
     ($Name -cnotmatch '^PaperSameSeriesRebind-[a-f0-9]{32}[.]ready[.]json$' -and
      -not ($Name -ceq 'cas.returned.json' -and $PreCasNotebookRequest.PSObject.Properties['request_leaf'] -and
            [string]$PreCasNotebookRequest.request_leaf -cmatch '^PaperSameSeriesRebind-[a-f0-9]{32}[.]request[.]json$'))){
   throw 'V3_ROUTINE_PRECAS_WAIT_CONTEXT_HOLD'
  }
  $requestLeaf=if($Name -ceq 'cas.returned.json'){[string]$PreCasNotebookRequest.request_leaf}
   else{$Name -creplace '[.]ready[.]json$','.request.json'}
  $null=Read-V3RoutineSharedBytes $Dir $requestLeaf 16384 ([string]$PreCasNotebookRequest.request_sha256)
  $preCasContext=$PreCasNotebookRequest
  $preCasWait=$true
 }
 if($null -ne $VerifiedPreCasResume){
  if($null -ne $RebindResolution -or $VerifiedPreCasResume.predecessor_verified -ne $true -or
     [string]$VerifiedPreCasResume.share -cne $Dir -or
     [string]$VerifiedPreCasResume.ready_leaf -cne $Name -or
     $Name -cnotmatch '^PaperSameSeries(?:Rebind|Restore)(?:-[a-f0-9]{32})?[.]ready[.]json$' -or
     [string]$VerifiedPreCasResume.release_id -cne (Split-Path $Dir -Leaf)){
   throw 'V3_ROUTINE_PRECAS_WAIT_CONTEXT_HOLD'
  }
  $preCasWait=$true
 }
 if($env:COMPUTERNAME -ceq 'MINI-PC' -and $env:OS -ceq 'Windows_NT' -and
    $env:GITHUB_ACTIONS -ne 'true' -and $PSVersionTable.PSEdition -ceq 'Desktop'){
  $dirLeaf=Split-Path $Dir -Leaf
  if($dirLeaf -cmatch '^(V3-ONETIME-[a-f0-9]{32})(-READONLY-PREPARATION)?$'){
   $id=$Matches[1];$suffix=$Matches[2]
   $expected=(Get-V3RoutineHandoffDirectory 'MiniPC' $id)+$suffix
   if([IO.Path]::GetFullPath($Dir) -ceq [IO.Path]::GetFullPath($expected)){
    $selectedLeaf=if($suffix -and $Name -ceq 'reader.ready.json'){'preparation.request.json'}
     elseif($Name -cmatch '^Paper.*[.]ready[.]json$'){$Name -creplace '[.]ready[.]json$','.request.json'}
    if($selectedLeaf -and (Test-Path -LiteralPath (Join-Path $Dir $selectedLeaf) -PathType Leaf)){
     Publish-V3RoutineCurrentSelection 'C:\Users\ADMIN\Trading\State' (Split-Path $Dir -Parent) $Dir $selectedLeaf
    }
   }
  }
 }
 $waitingFor=if($Name -cmatch '^Paper.*[.]ready[.]json$'){
  'Warte auf die Notebook-Antwort. Falls der Notebook-Operator noch nicht laeuft, dort im Notebook-Modus starten.'
 }elseif($Name -cmatch '[.]request[.]json$'){
  'Warte auf die Phasenanforderung vom Mini-PC. Bitte warten.'
 }elseif($Name -ceq 'operation.reader.ready.json'){
  'Warte auf die unabhaengige Cloud-Bestaetigung vom Notebook. Bitte warten.'
 }else{
  'Warte auf den Abschluss der laufenden Phase. Bitte warten.'
 }
 $nextStatusSecond=0
 $watch=[Diagnostics.Stopwatch]::StartNew()
 do{
  foreach($hold in @('minipc.hold.json','notebook.hold.json')){
   $present=[IO.File]::Exists((Join-Path $Dir $hold)) -or (Test-Path -LiteralPath (Join-Path $Dir $hold))
   if($preCasWait){
    $pin=$preCasContext.hold_pins.PSObject.Properties[$hold]
    if($present -ne ($null -ne $pin)){throw 'V3_ROUTINE_PEER_HOLD_NO_REPLAY'}
    if(-not $present){continue}
    $heldBytes=Read-V3RoutineSharedBytes $Dir $hold 16384
    $held=Read-V3ReleaseJson -ObjectScopedKeys $heldBytes
    if([string]$pin.Value -cne (Get-V3ReleaseSha256 $heldBytes) -or
       (@($held.PSObject.Properties.Name | Sort-Object) -join '|') -cne
        'automatic_retry|production_effects_not_assumed_absent|release_id|status' -or
       [string]$held.release_id -cne [string]$preCasContext.release_id -or
       [string]$held.status -cne 'HOLD_NO_REPLAY' -or
       $held.automatic_retry -isnot [bool] -or $held.automatic_retry -or
       $held.production_effects_not_assumed_absent -isnot [bool] -or -not $held.production_effects_not_assumed_absent){
     throw 'V3_ROUTINE_PEER_HOLD_NO_REPLAY'
    }
    continue
   }
   if($present){
    if(-not $recoveryWait){throw 'V3_ROUTINE_PEER_HOLD_NO_REPLAY'}
    $heldBytes=Read-V3RoutineSharedBytes $Dir $hold 16384
    $held=Read-V3ReleaseJson -ObjectScopedKeys $heldBytes
    $pins=$RebindResolution.PSObject.Properties['hold_pins']
    if($null -ne $pins){
     $pin=$pins.Value.PSObject.Properties[$hold]
     if($null -eq $pin -or [string]$pin.Value -cne (Get-V3ReleaseSha256 $heldBytes)){
      throw 'V3_ROUTINE_PEER_HOLD_NO_REPLAY'
     }
     if((@($held.PSObject.Properties.Name | Sort-Object) -join '|') -ceq
        'automatic_retry|production_effects_not_assumed_absent|release_id|status' -and
        [string]$held.release_id -ceq [string]$RebindResolution.release_id -and
        [string]$held.status -ceq 'HOLD_NO_REPLAY' -and
        $held.automatic_retry -is [bool] -and -not $held.automatic_retry -and
        $held.production_effects_not_assumed_absent -is [bool] -and $held.production_effects_not_assumed_absent){continue}
    }
    if(-not $held.PSObject.Properties['status'] -or -not $held.PSObject.Properties['phase'] -or
       -not $held.PSObject.Properties['release_id'] -or
       [string]$held.status -cne 'HOLD_NO_REPLAY' -or
       [string]$held.phase -cne 'PaperSameSeriesRebind' -or
       [string]$held.release_id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or
       [string]$held.release_id -cne [string]$RebindResolution.release_id){
     throw 'V3_ROUTINE_PEER_HOLD_NO_REPLAY'
    }
    foreach($field in $resolutionFields){
     if(-not $held.PSObject.Properties[$field] -or -not $RebindResolution.PSObject.Properties[$field] -or
        [string]$held.$field -cnotmatch '^[a-f0-9]{64}$' -or
        [string]$held.$field -cne [string]$RebindResolution.$field){
      throw 'V3_ROUTINE_PEER_HOLD_NO_REPLAY'
     }
    }
   }
  }
  if(Test-Path -LiteralPath (Join-Path $Dir $Name) -PathType Leaf){
   $responsePin=if($null -ne $VerifiedPreCasResume -and $VerifiedPreCasResume.PSObject.Properties['response_sha256']){
    [string]$VerifiedPreCasResume.response_sha256
   }else{''}
   $replyBytes=Read-V3RoutineSharedBytes $Dir $Name 16384 $responsePin
   $reply=Read-V3ReleaseJson -ObjectScopedKeys $replyBytes
   if($null -ne $PreCasNotebookRequest){
    $null=Read-V3RoutineSharedBytes $Dir $requestLeaf 16384 ([string]$PreCasNotebookRequest.request_sha256)
    if($Name -ceq 'cas.returned.json'){return $reply}
    if([string]$reply.release_id -cne [string]$PreCasNotebookRequest.release_id -or
       [string]$reply.mode -cne 'PaperSameSeriesRebind' -or
       [string]$reply.request_sha256 -cne [string]$PreCasNotebookRequest.request_sha256){
     throw 'V3_ENTRY_RESUME_REBIND_RESPONSE_BINDING_HOLD'
    }
    if([string]$reply.status -cne 'READY'){throw 'V3_ENTRY_RESUME_NOTEBOOK_REFRESH_HOLD_NO_REPLAY'}
   }
   if($AsBytes){return ,$replyBytes}
   return $reply
  }
  $elapsed=[int][Math]::Floor($watch.Elapsed.TotalSeconds)
  if($elapsed -ge $nextStatusSecond){
   if($ActivationRefresh -and $Name -ceq 'activation.completed.json'){
    $pendingActivation=Get-V3RoutineRestoreRequestStem $Dir 'PaperActivate'
    if($pendingActivation -cmatch '^PaperActivate-[a-f0-9]{32}$'){
     return [pscustomobject]@{kind='V3_ROUTINE_ACTIVATION_REFRESH_PENDING'}
    }
   }
   Write-Host ($waitingFor+' ['+$Name+'; '+$elapsed+' s]')
   $nextStatusSecond=$elapsed+30
  }
  Start-Sleep -Milliseconds 500
 }while($watch.Elapsed.TotalSeconds -lt $Seconds)
 throw 'V3_ROUTINE_HANDOFF_TIMEOUT_NO_REPLAY'
}
function Set-V3RoutineField($Object,[string]$Name,$Value) {
 $Object|Add-Member -NotePropertyName $Name -NotePropertyValue $Value -Force
}
function Get-V3RoutinePhaseRows([string]$Local,[string]$Commit,[string]$Id,[string]$Series) {
 $phases=@()
 foreach($mode in @('PaperSameSeriesStop','PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperActivate')){
  $prefix=Join-Path $Local $mode
  $plan=Join-Path $Local 'precommit.json';$spec=''
  if($mode -ceq 'PaperSameSeriesPrepareStart'){$plan=Join-Path $Local 'prepare-plan.json';$spec=Join-Path $Local 'runtime-spec.json'}
  if($mode -ceq 'PaperActivate'){$plan=Join-Path $Local 'runtime-plan.json';$spec=Join-Path $Local 'runtime-spec.json'}
  $reader=$prefix+'.reader.json';$cms=$prefix+'.reader.cms'
  if($mode -ceq 'PaperActivate'){$reader=Join-Path $Local 'postcas-reader.json';$cms=Join-Path $Local 'postcas-reader.cms'}
  $phases+= [pscustomobject]@{mode=$mode;plan_json=$plan;runtime_spec_json=$spec;approval_json=$prefix+'.approval.json';
   approval_cms=$prefix+'.approval.cms';reader_json=$reader;reader_cms=$cms;ready_json=$prefix+'.ready.json'}
 }
 return [pscustomobject]@{kind='V3_PAPER_SIGNED_PHASE_CHAIN_V1';release_commit=$Commit;release_id=$Id;series_id=$Series;phases=$phases}
}
# Current original-bound recovery only; the native guard authenticates the
# evidence. Historic special-case contracts are retained in old source only.
function Get-V3RoutinePredecessorTaskState($Plan) {
 if($null -ne $Plan.PSObject.Properties['previous_failed_activation']){
  throw 'V3_ROUTINE_UNSUPPORTED_FAILED_PREDECESSOR_HOLD'
 }
 if($null -eq $Plan.PSObject.Properties['previous_failed_writer']){return 'Running'}
 $failure=$Plan.previous_failed_writer
 if($null -eq $failure -or [string]$failure.kind -cnotin @('V3_ORIGINAL_BOUND_FAILED_PREDECESSOR_V1','V3_ORIGINAL_BOUND_STOPPED_PREDECESSOR_V1')){
  throw 'V3_ROUTINE_UNSUPPORTED_FAILED_PREDECESSOR_HOLD'
 }
 Assert-V3OriginalBoundFailurePlan $failure
 if($Plan.PSObject.Properties['previous_stop_reuse']){return 'Disabled'}
 return 'Ready'
}
# The personal package decision is fixed before any STOP. The later
# prepared receipt remains bound by the exact CMS and original native guard.
function Get-V3RoutinePreapprovalFields($Pre,$Transition,[string]$PrePin,[string]$Commit,[string]$Id,[string]$Pin) {
 return [ordered]@{
  kind='V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1';release_commit=$Commit;certificate_sha256=$Pin;
  release_id=$Id;series_id=[string]$Pre.series_id;precommit_plan_sha256=$PrePin;
  transition_sha256=[string]$Pre.transition_sha256;release_packet_sha256=[string]$Pre.release_packet_sha256;
  manifest_sha256=[string]$Transition.next.manifest_sha256;bundle_sha256=[string]$Transition.next.bundle_sha256;
  strategy_sha256=[string]$Transition.next.strategy_sha256;
  runtime_scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';expires_at_utc=$null;
  paper_only=$true;real_money_actions=$false
 }
}
function Assert-V3RoutinePreapproval($Admission,$Pre,$Transition,[string]$PrePin,[string]$Commit,[string]$Id,[string]$Pin) {
 if([string]$Admission.kind -cnotin @('V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2','V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1')){return}
 $actual=Read-V3ReleaseJson (ConvertTo-V3RoutineBytes (Get-V3PaperRoutinePackageDecision $Admission $Commit))
 $expected=Get-V3RoutinePreapprovalFields $Pre $Transition $PrePin $Commit $Id $Pin
 # Compare the same technical identity for already issued V2 handoffs.
 $expected['kind']=[string]$Admission.kind
 Assert-V3ReleaseExactAdmissionFields $actual $expected
}
function New-V3RoutineReleaseContext($Raw,[string]$PrePin,[string]$Commit,[string]$Id,[string]$Root,[string]$AdmissionPin,[string]$Share,[int]$Wait,
 [ValidateSet('PaperSameSeriesRebind','PaperRollback')][string]$Mode='PaperSameSeriesRebind') {
 # All inputs are exact original bytes; Notebook re-derives successor
 # plans rather than signing arbitrary plans or bindings received over SMB.
 if($PrePin -cnotmatch '^[a-f0-9]{64}$' -or $Commit -cnotmatch '^[a-f0-9]{40}$' -or
    $Id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or (Get-V3ReleaseSha256 $Raw.pre) -cne $PrePin){
  throw 'V3_ROUTINE_PRECOMMIT_PIN_HOLD'
 }
 $pre=Read-V3ReleaseJson -ObjectScopedKeys $Raw.pre
 if($Mode -ceq 'PaperRollback'){
  if([string]$pre.kind -cne 'V3_ONE_TIME_PAPER_RELEASE_PLAN_V1' -or
     [string]$pre.repo_sha -cne $Commit -or [string]$pre.series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$' -or
     [string]$pre.cas_epoch.epoch_id -cnotmatch '^V3CAS-AUDIT-[a-f0-9]{32}$'){
   throw 'V3_ROUTINE_ROLLBACK_ORIGINAL_EPOCH_HOLD'
  }
  $pin=Assert-V3ReleaseAuthorityAdmission $Raw.admission $AdmissionPin $Commit
  $inventory=Get-V3PaperReleaseInventory $Root
  # The prior prepare signature is historical provenance. It does not
  # authorize rollback and its original execution deadline is not reused.
  Assert-V3ReleaseCms $Raw.prepareapproval $Raw.preparecms $pin
  $prepared=Read-V3ReleaseJson $Raw.prepareapproval
  if([string]$prepared.scope -cne 'V3_PAPER_PREPARE' -or
     [string]$prepared.release_id -cne $Id -or [string]$prepared.release_commit -cne $Commit -or
     [string]$prepared.bindings.plan_sha256 -cne $PrePin -or
     [string]$prepared.bindings.reader_certificate_sha256 -cnotmatch '^[a-f0-9]{64}$'){
   throw 'V3_ROUTINE_ROLLBACK_PREPARE_BINDING_HOLD'
  }
  return [pscustomobject]@{mode=$Mode;id=$Id;commit=$Commit;series=[string]$pre.series_id;
   pre=$pre;prepin=$PrePin;raw=$Raw;pin=$pin;readerpin=[string]$prepared.bindings.reader_certificate_sha256;
   inventory=$inventory;share=$Share;wait=$Wait;admissionpin=$AdmissionPin}
 }
 $t=Read-V3ReleaseJson -ObjectScopedKeys $Raw.transition
 $old=Read-V3ReleaseJson -ObjectScopedKeys $Raw.oldplan
 $spec=Read-V3ReleaseJson -ObjectScopedKeys $Raw.oldspec
 $null=Get-V3RoutinePredecessorTaskState $pre
 if([string]$pre.kind -cne 'V3_PAPER_SAME_SERIES_TRANSITION_PLAN_V1' -or
    [string]$pre.repo_sha -cne $Commit -or [string]$pre.series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$' -or
    (Get-V3ReleaseSha256 $Raw.transition) -cne [string]$pre.transition_sha256 -or
    (Get-V3ReleaseSha256 $Raw.oldplan) -cne [string]$pre.previous_plan_sha256 -or
    (Get-V3ReleaseSha256 $Raw.oldapproval) -cne [string]$pre.previous_runtime_approval_sha256 -or
    [string]$t.kind -cne 'V3_SAME_SERIES_RUNTIME_TRANSITION_V1' -or [string]$t.series_id -cne [string]$pre.series_id -or
    [string]$t.next.repo_sha -cne $Commit -or [string]$old.series_id -cne [string]$pre.series_id){
  throw 'V3_ROUTINE_PREVIOUS_OR_SUCCESSOR_IDENTITY_HOLD'
 }
 foreach($key in @('repo_sha','bundle_sha256','strategy_sha256')){
  if([string]$old.$key -cne [string]$t.previous.$key){throw 'V3_ROUTINE_OLD_PLAN_IDENTITY_HOLD'}
 }
 $admission=Read-V3ReleaseJson $Raw.admission
 $pin=Assert-V3ReleaseAuthorityAdmission $Raw.admission $AdmissionPin $Commit -AllowPaperRoutineAdmission
 # The successor must retain the existing Notebook signing authority.
 # A changed certificate follows the separately reviewed existing release path.
 $oldHeader=Read-V3ReleaseJson $Raw.oldapproval
 $oldInventory=@{}
 foreach($field in $oldHeader.artifacts.PSObject.Properties){$oldInventory[$field.Name]=[string]$field.Value}
 $oldAuth=Assert-V3OneTimeReleaseAuthorization -Payload $Raw.oldapproval -Cms $Raw.oldcms -ReviewedAuthorityCertificateSha256 $pin -Scope 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -ExpectedReleaseCommit $old.repo_sha -ExpectedArtifacts $oldInventory
 if([string]$oldAuth.claims.bindings.plan_sha256 -cne [string]$pre.previous_plan_sha256 -or
    [string]$oldAuth.claims.bindings.runtime_spec_sha256 -cne (Get-V3ReleaseSha256 $Raw.oldspec) -or
    [string]$oldAuth.claims.bindings.reader_certificate_sha256 -cnotmatch '^[a-f0-9]{64}$'){
  throw 'V3_ROUTINE_OLD_SIGNED_SPEC_HOLD'
 }
 Assert-V3RoutinePreapproval $admission $pre $t $PrePin $Commit $Id $pin
 Assert-V3PaperRuntimeSpec $spec $old
 if([string]$spec.kind -cne 'V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1'){throw 'V3_ROUTINE_OLD_RUNTIME_SCOPE_HOLD'}
 $manifest=Read-V3SameSeriesStage $Root $t.next
 $inventory=Get-V3PaperReleaseInventory $Root
 foreach($rel in $inventory.Keys){if(-not $manifest.ContainsKey($rel) -or $manifest[$rel] -cne $inventory[$rel]){throw 'V3_ROUTINE_NEW_SIGNED_INVENTORY_HOLD'}}
 $local='C:\Users\ADMIN\Trading\Staging\V3Routine-'+$Id
 $stage='C:\Users\ADMIN\Trading\Staging\V3Paper-INACTIVE-'+$Commit.Substring(0,12)
 return [pscustomobject]@{id=$Id;commit=$Commit;series=[string]$pre.series_id;pre=$pre;prepin=$PrePin;transition=$t;
  raw=$Raw;old=$old;oldauth=$oldAuth;admission=$admission;pin=$pin;readerpin=[string]$oldAuth.claims.bindings.reader_certificate_sha256;
  inventory=$inventory;local=$local;stage=$stage;share=$Share;wait=$Wait;admissionpin=$AdmissionPin;
  chain=(Get-V3RoutinePhaseRows $local $Commit $Id $pre.series_id)}
}
function Assert-V3RoutinePriorPhaseSignature($C,[string]$Mode,[string]$ExpectedSha,[string]$Scope,[switch]$AllowResolutionOnly) {
 if($ExpectedSha -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_PRIOR_PHASE_PIN_HOLD'}
 $stem=$Mode
 $set=$null
 if($Mode -ceq 'PaperSameSeriesRebind'){
  $address='rb-'+$ExpectedSha
  if(Test-Path -LiteralPath (Join-Path $C.share ($address+'.ready.json')) -PathType Leaf){
   $stem=$address
   $set=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $C.share ($stem+'.ready.json') 16384)
   if([string]$set.release_id -cne $C.id -or [string]$set.mode -cne $Mode -or
      [string]$set.files.'approval.json' -cne $ExpectedSha){throw 'V3_ROUTINE_REBIND_DATASET_PIN_HOLD'}
   foreach($name in @('approval.cms','reader.json','reader.cms')){
    if([string]$set.files.$name -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_REBIND_DATASET_PIN_HOLD'}
   }
  }
 }
 $raw=Read-V3RoutineSharedBytes $C.share ($stem+'.approval.json') 65536 $ExpectedSha
 $cmsPin=if($null -ne $set){[string]$set.files.'approval.cms'}else{''}
 $cms=Read-V3RoutineSharedBytes $C.share ($stem+'.approval.cms') 32768 $cmsPin
 Assert-V3ReleaseCms $raw $cms $C.pin
 $a=Read-V3ReleaseJson $raw
 if($AllowResolutionOnly -and $Mode -ceq 'PaperSameSeriesRebind' -and
    $Scope -ceq 'V3_PAPER_SAME_SERIES_REBIND' -and [string]$a.scope -ceq 'V3_PAPER_SAME_SERIES_REBIND_RESOLVE'){
  $Scope='V3_PAPER_SAME_SERIES_REBIND_RESOLVE'
  Assert-V3RoutineResolveOnlyBinding $a.bindings $true
 }
 if([string]$a.release_id -cne $C.id -or [string]$a.release_commit -cne $C.commit -or
    [string]$a.scope -cne $Scope){throw 'V3_ROUTINE_PRIOR_PHASE_SCOPE_HOLD'}
 if([string]$C.admission.kind -ceq 'V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1' -and
    [string]$a.bindings.same_series_package_binding_sha256 -cne [string]$C.admissionpin){
  throw 'V3_ROUTINE_PHASE_PACKAGE_BINDING_HOLD'
 }
 if($null -ne $set){
  if([string]$a.bindings.host_receipt_sha256 -cne [string]$set.files.'reader.json' -or
     [string]$a.bindings.reader_certificate_sha256 -cne [string]$C.readerpin){
   throw 'V3_ROUTINE_REBIND_DATASET_READER_BINDING_HOLD'
  }
  $read=Read-V3RoutineSharedBytes $C.share ($stem+'.reader.json') 65536 ([string]$set.files.'reader.json')
  $readCms=Read-V3RoutineSharedBytes $C.share ($stem+'.reader.cms') 32768 ([string]$set.files.'reader.cms')
  $observed=Assert-V3RoutineObservationReader $C $read $readCms $C.raw.oldplan (Get-V3RoutineCloudPrevious $C.transition)
  Assert-V3RoutineCommittedReader $observed $C.transition
 }
 # A completed phase's CMS is historical provenance, not renewed authority.
 return $a
}
function Get-V3RoutineStop($C,[byte[]]$OriginalBytes) {
 $bytes=if($null -ne $OriginalBytes){,$OriginalBytes}else{,(Read-V3RoutineSharedBytes $C.share 'stop.completed.json')}
 $s=Read-V3ReleaseJson -ObjectScopedKeys $bytes
 if([string]$s.kind -cne 'V3_SAME_SERIES_STOP_ORIGINALHOST_V1' -or [string]$s.state -cne 'DISABLED_NO_WRITER_PROCESS' -or
    [string]$s.release_id -cne $C.id -or [string]$s.series_id -cne $C.series -or
    [string]$s.stop_approval_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    $s.cloud_cas_performed -ne $false -or $s.writer_started -ne $false -or $s.real_money_actions -ne $false){
  throw 'V3_ROUTINE_STOP_RECEIPT_HOLD'
 }
 foreach($key in @('transition_sha256','release_packet_sha256','previous_fence_sha256','previous_writer_action_sha256')){
  if([string]$s.$key -cne [string]$C.pre.$key){throw 'V3_ROUTINE_STOP_RECEIPT_BINDING_HOLD'}
 }
 $failed=(Get-V3RoutinePredecessorTaskState $C.pre) -cin @('Ready','Disabled')
 $forward=Test-V3RoutineNoRestartStop $s
 if($forward -and $failed){
  $clean=[string]$C.pre.previous_failed_writer.kind -ceq 'V3_ORIGINAL_BOUND_STOPPED_PREDECESSOR_V1'
  if($clean -ne ($null -ne $s.PSObject.Properties['stopped_writer_no_restart'] -and $s.stopped_writer_no_restart -eq $true)){throw 'V3_ROUTINE_STOP_REASON_BINDING_HOLD'}
 }
 if($failed -ne $forward -or $null -ne $s.PSObject.Properties['failed_activation_no_restart']){
  throw 'V3_ROUTINE_STOP_FORWARD_ONLY_BINDING_HOLD'
 }
 $a=Assert-V3RoutinePriorPhaseSignature $C 'PaperSameSeriesStop' ([string]$s.stop_approval_sha256) 'V3_PAPER_SAME_SERIES_STOP'
 if([string]$a.bindings.plan_sha256 -cne $C.prepin){throw 'V3_ROUTINE_STOP_SIGNED_PLAN_HOLD'}
 return [pscustomobject]@{value=$s;sha=(Get-V3ReleaseSha256 $bytes)}
}
function Get-V3RoutinePostcommit($C) {
 $stop=Get-V3RoutineStop $C
 $cas=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $C.share 'cas.returned.json')
 $binding=@{transition_sha256=[string]$C.pre.transition_sha256;approval_sha256=[string]$cas.approval_sha256;
  stop_receipt_sha256=$stop.sha;release_packet_sha256=[string]$C.pre.release_packet_sha256}
 if((Get-V3SameSeriesCasOutcome $binding $cas $C.transition ([string]$C.old.cas_epoch.epoch_id)) -cne 'COMMITTED'){
  throw 'V3_ROUTINE_CAS_RECEIPT_HOLD'
 }
 $a=Assert-V3RoutinePriorPhaseSignature $C 'PaperSameSeriesRebind' ([string]$cas.approval_sha256) 'V3_PAPER_SAME_SERIES_REBIND'
 if([string]$a.bindings.plan_sha256 -cne $C.prepin -or [string]$a.bindings.stop_receipt_sha256 -cne $stop.sha){throw 'V3_ROUTINE_CAS_SIGNED_BINDING_HOLD'}
 $rb=[ordered]@{historical_cas_commit=[string]$C.pre.historical_cas_commit;transition_sha256=[string]$cas.transition_sha256;
  approval_sha256=[string]$cas.approval_sha256;stop_receipt_sha256=$stop.sha;release_packet_sha256=[string]$cas.release_packet_sha256}
 $p=Read-V3ReleaseJson -ObjectScopedKeys $C.raw.oldplan
 $s=Read-V3ReleaseJson -ObjectScopedKeys $C.raw.oldspec
 foreach($key in @('repo_sha','bundle_sha256','strategy_sha256')){
  Set-V3RoutineField $p $key ([string]$C.transition.next.$key)
  Set-V3RoutineField $s $key ([string]$C.transition.next.$key)
 }
 Set-V3RoutineField $p 'same_series_runtime_transition_binding' ([pscustomobject]$rb)
 if($C.pre.PSObject.Properties['position_parameter_channel_binding']){
  Set-V3RoutineField $p 'position_parameter_channel_binding' $C.pre.position_parameter_channel_binding
 }
 Set-V3RoutineField $p 'same_series_precommit_plan_path' (Join-Path $C.local 'precommit.json')
 Set-V3RoutineField $p 'runtime_bootstrap' ([pscustomobject][ordered]@{
  approval_json=(Join-Path $C.local 'runtime-approval.json');approval_cms=(Join-Path $C.local 'runtime-approval.cms');
  admission_json=(Join-Path $C.local 'authority-admission.json');host_receipt=(Join-Path $C.local 'postcas-reader.json');
  host_cms=(Join-Path $C.local 'postcas-reader.cms')})
 Set-V3RoutineField $s 'release_root' (Split-Path ([string]$C.pre.release_packet_path) -Parent)
 Set-V3RoutineField $s 'release_packet' ([string]$C.pre.release_packet_path)
 Set-V3RoutineField $s 'paper_plan' (Join-Path $C.local 'runtime-plan.json')
 Assert-V3PaperRuntimeSpec $s $p
 return [pscustomobject]@{plan=$p;spec=$s;binding=$rb;planbytes=(ConvertTo-V3RoutineBytes $p);specbytes=(ConvertTo-V3RoutineBytes $s)}
}
function Get-V3RoutinePrepared($C,$Post) {
 $raw=Read-V3RoutineSharedBytes $C.share 'prepared.completed.json'
 $p=Read-V3ReleaseJson -ObjectScopedKeys $raw
 if([string]$p.kind -cne 'V3_SAME_SERIES_DISABLED_START_PREPARED_V1' -or [string]$p.release_id -cne $C.id -or
    [string]$p.series_id -cne $C.series -or [string]$p.repo_sha -cne $C.commit -or
    [string]$p.bundle_sha256 -cne [string]$C.transition.next.bundle_sha256 -or
    [string]$p.strategy_sha256 -cne [string]$C.transition.next.strategy_sha256 -or
    [string]$p.runtime_spec_sha256 -cne (Get-V3ReleaseSha256 $Post.specbytes) -or
    [string]$p.disabled_writer_xml_path -cne ((Get-V3PaperStateBase $C.id)+'.same-series.v3-disabled.xml') -or
    [string]$p.disabled_writer_xml_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$p.native_task_action_sha256 -cnotmatch '^[a-f0-9]{64}$' -or $p.writer_started -ne $false -or $p.real_money_actions -ne $false){
  throw 'V3_ROUTINE_PREPARED_RECEIPT_HOLD'
 }
 foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
  if([string]$p.$key -cne [string]$Post.binding[$key]){throw 'V3_ROUTINE_PREPARED_CAS_BINDING_HOLD'}
 }
 $a=Assert-V3RoutinePriorPhaseSignature $C 'PaperSameSeriesPrepareStart' ([string]$p.preparation_approval_sha256) 'V3_PAPER_SAME_SERIES_PREPARE_START'
 if([string]$a.bindings.plan_sha256 -cne (Get-V3ReleaseSha256 $Post.planbytes) -or
    [string]$a.bindings.runtime_spec_sha256 -cne [string]$p.runtime_spec_sha256 -or
    [string]$a.bindings.expected_native_task_action_sha256 -cne [string]$p.native_task_action_sha256){
  throw 'V3_ROUTINE_PREPARED_SIGNED_BINDING_HOLD'
 }
 $writer=@($Post.plan.tasks|Where-Object {$_.name -ceq 'CryptoMiniPC-V3PaperSingleWriter'})
 if($writer.Count -ne 1){throw 'V3_ROUTINE_WRITER_PLAN_ROW_HOLD'}
 Set-V3RoutineField $writer[0] 'xml_path' ([string]$p.disabled_writer_xml_path)
 Set-V3RoutineField $writer[0] 'xml_sha256' ([string]$p.disabled_writer_xml_sha256)
 return [pscustomobject]@{receipt=$p;sha=(Get-V3ReleaseSha256 $raw);planbytes=(ConvertTo-V3RoutineBytes $Post.plan)}
}
function Get-V3RoutineStartAuthority($C,$Prepared) {
 return [ordered]@{native_task_action_sha256=[string]$Prepared.receipt.native_task_action_sha256;
  native_task_launcher_file_sha256=$C.inventory['paper_evaluator/v3_paper_minipc_native_launcher_v1.py'];
  runtime_release_packet_file_sha256=[string]$C.pre.release_packet_file_sha256;
  successor_series_assignment=[ordered]@{successor_series_id=$C.series;
   repo_sha=$C.commit;code_fingerprint_sha256=[string]$C.transition.next.bundle_sha256;strategy_fingerprint_sha256=[string]$C.transition.next.strategy_sha256};
  paper_only=$true;real_money_actions=$false}
}
function New-V3RoutineCms($C,[string]$Scope,$Bindings,$Cert) {
 $now=[datetime]::UtcNow
 $raw=ConvertTo-V3RoutineBytes ([ordered]@{kind='V3_ONE_TIME_RELEASE_AUTHORIZATION_V1';release_id=$C.id;scope=$Scope;
  base_commit='5b1789e349b157d06d3109c5f0ff10d95154bf81';release_commit=$C.commit;
  not_before_utc=$now.AddSeconds(-5).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'");expires_at_utc=$null;
  project_ref='nlgzjmqgwueojlyqmoru';computer_name='MINI-PC';trading_root='C:\Users\ADMIN\Trading';
  artifacts=$C.inventory;bindings=$Bindings})
 $signed=[Security.Cryptography.Pkcs.SignedCms]::new([Security.Cryptography.Pkcs.ContentInfo]::new($raw),$true)
 $signer=[Security.Cryptography.Pkcs.CmsSigner]::new([Security.Cryptography.Pkcs.SubjectIdentifierType]::IssuerAndSerialNumber,$Cert)
 $signer.DigestAlgorithm=[Security.Cryptography.Oid]::new('2.16.840.1.101.3.4.2.1')
 $signer.IncludeOption=[Security.Cryptography.X509Certificates.X509IncludeOption]::EndCertOnly
 $signed.ComputeSignature($signer,$false)
 $cms=$signed.Encode()
 $null=Assert-V3OneTimeReleaseAuthorization -Payload $raw -Cms $cms -ReviewedAuthorityCertificateSha256 $C.pin -Scope $Scope -ExpectedReleaseCommit $C.commit -ExpectedArtifacts $C.inventory
 return [pscustomobject]@{raw=$raw;cms=$cms}
}
function Get-V3RoutinePhaseData($C,[string]$Mode) {
 if($Mode -ceq 'PaperRollback'){
  if($C.PSObject.Properties['mode'].Value -cne 'PaperRollback'){throw 'V3_ROUTINE_ROLLBACK_CONTEXT_HOLD'}
  return [pscustomobject]@{scope='V3_PAPER_ROLLBACK';
   bindings=[ordered]@{plan_sha256=$C.prepin;reader_certificate_sha256=$C.readerpin};
   planbytes=$C.raw.pre;readbytes=$C.raw.pre}
 }
 $bindings=[ordered]@{plan_sha256=$C.prepin;reader_certificate_sha256=$C.readerpin;
  same_series_package_binding_sha256=$C.admissionpin}
 $planbytes=$C.raw.pre;$readbytes=$C.raw.oldplan;$post=$null;$prepared=$null
 $scopes=@{PaperSameSeriesStop='V3_PAPER_SAME_SERIES_STOP';PaperSameSeriesRebind='V3_PAPER_SAME_SERIES_REBIND';
  PaperSameSeriesPrepareStart='V3_PAPER_SAME_SERIES_PREPARE_START';PaperActivate='V3_PAPER_ACTIVATE';
  PaperSameSeriesRestore='V3_PAPER_SAME_SERIES_PRECOMMIT_RESTORE'}
 if(-not $scopes.ContainsKey($Mode)){throw 'V3_ROUTINE_PHASE_SCOPE_HOLD'}
 if($Mode -cin @('PaperSameSeriesRebind','PaperSameSeriesRestore')){
  $bindings['stop_receipt_sha256']=(Get-V3RoutineStop $C).sha
 }
 if($Mode -cin @('PaperSameSeriesPrepareStart','PaperActivate')){
  $post=Get-V3RoutinePostcommit $C;$planbytes=$post.planbytes;$readbytes=$planbytes
  $bindings['same_series_runtime_transition_binding']=[pscustomobject]$post.binding
  if($C.pre.PSObject.Properties['position_parameter_channel_binding']){
   $bindings['position_parameter_channel_binding']=$C.pre.position_parameter_channel_binding
  }
  $bindings['same_series_precommit_plan_sha256']=$C.prepin
  $bindings['runtime_spec_sha256']=Get-V3ReleaseSha256 $post.specbytes
  if($Mode -ceq 'PaperActivate'){
   $prepared=Get-V3RoutinePrepared $C $post;$planbytes=$prepared.planbytes;$readbytes=$planbytes
   $bindings['same_series_prepared_receipt_sha256']=$prepared.sha
  }
  $bindings['plan_sha256']=Get-V3ReleaseSha256 $planbytes
 }
 return [pscustomobject]@{scope=$scopes[$Mode];bindings=$bindings;planbytes=$planbytes;readbytes=$readbytes;post=$post;prepared=$prepared}
}
function Publish-V3RoutineOriginalReceipt($C,[string]$Mode,$Result) {
 $name=switch($Mode){
  'PaperSameSeriesStop'{'stop.completed.json'}
  'PaperSameSeriesRebind'{'cas.returned.json'}
  'PaperSameSeriesPrepareStart'{'prepared.completed.json'}
  'PaperActivate'{'activation.completed.json'}
 }
 if($Mode -ceq 'PaperActivate'){
  $bytes=ConvertTo-V3RoutineBytes $Result
 }else{
  $suffix=switch($Mode){'PaperSameSeriesStop'{'.same-series.stop.completed.json'};'PaperSameSeriesRebind'{'.cas.returned.json'};'PaperSameSeriesPrepareStart'{'.same-series.prepare.completed.json'}}
  $bytes=Read-V3ReleaseLocalBytes ((Get-V3PaperStateBase $C.id)+$suffix)
  if($Mode -ceq 'PaperSameSeriesStop' -and (Get-V3ReleaseSha256 $bytes) -cne [string]$Result.stop_receipt_sha256){throw 'V3_ROUTINE_ORIGINAL_STOP_RESULT_HOLD'}
  if($Mode -ceq 'PaperSameSeriesPrepareStart' -and (Get-V3ReleaseSha256 $bytes) -cne [string]$Result.receipt_sha256){throw 'V3_ROUTINE_ORIGINAL_PREPARE_RESULT_HOLD'}
 }
 $path=Join-Path $C.share $name
 if(Test-Path -LiteralPath $path -PathType Leaf){
  $null=Read-V3RoutineSharedBytes $C.share $name 65536 (Get-V3ReleaseSha256 $bytes)
 }else{Write-V3RoutineNewBytes $path $bytes}
}
# An immutable request belongs to its original phase and signed package,
# regardless of the coordinating operator's version or JSON field order.
function Resolve-V3RoutineExistingPhaseRequest($Existing,$Expected,$Resolution) {
 foreach($key in @('release_id','release_commit','mode','plan_sha256','action_sha256')){
  $actual=$Existing.PSObject.Properties[$key]
  if(($null -eq $actual -and $key -cne 'action_sha256') -or
     [string]$(if($null -ne $actual){$actual.Value}) -cne [string]$Expected[$key]){
   throw 'V3_ROUTINE_PHASE_REQUEST_BINDING_HOLD'
  }
 }
 $prior=$Existing.PSObject.Properties['rebind_resolution']
 if($null -eq $prior){
  # Ordinary confirmed commits need no redundant resolution envelope.
  if($null -ne $Resolution -and [string]$Resolution.outcome -cne 'COMMITTED'){
   throw 'V3_ROUTINE_PHASE_REQUEST_RESOLUTION_HOLD'
  }
  return $Resolution
 }
 if($null -eq $Resolution -or $null -eq $prior.Value -or
    [string]$prior.Value.repair_commit -cnotmatch '^[a-f0-9]{40}$'){
  throw 'V3_ROUTINE_PHASE_REQUEST_RESOLUTION_HOLD'
 }
 foreach($key in @('release_id','outcome','transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
  $actual=$prior.Value.PSObject.Properties[$key]
  if($null -eq $actual -or [string]$actual.Value -cne [string]$Resolution.$key){
   throw 'V3_ROUTINE_PHASE_REQUEST_RESOLUTION_HOLD'
  }
 }
 # Keep the original request and its historical hold pins; the waiter must
 # still reject any new/unmatched hold. Never rebind an old request to a new one.
 return $prior.Value
}
function Assert-V3RoutineResumeReader($Reader,[string]$Id,[string]$Epoch,[string]$Commit,[string]$Outcome,$Result,[string]$Mode,[switch]$HistoricalObservation) {
 $at=[datetimeoffset]::Parse([string]$Reader.observed_at_utc)
 $fresh=if($Mode -ceq 'PaperSameSeriesPrepareStart' -or $HistoricalObservation){$at -le [datetimeoffset]::UtcNow}else{Test-V3SameSeriesReaderCurrent $Reader}
 if([string]$Reader.release_id -cne $Id -or [string]$Reader.epoch_id -cne $Epoch -or -not $fresh){
  throw 'V3_ENTRY_RESUME_SIGNED_RESOLUTION_HOLD'
 }
 $nested=$Reader.PSObject.Properties['rebind_resolution']
 if($Outcome -ceq 'COMMITTED'){
  # Both ordinary and explicit-resolution signed readers prove the same
  # four CAS pins in the native wire contract. Neither optional envelope
  # nor a fresh heartbeat substitutes for these bindings.
  if([string]$Reader.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' -or
     [string]$Reader.repo_sha -cne $Commit){throw 'V3_ENTRY_RESUME_SIGNED_RESOLUTION_HOLD'}
  foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   $wireKey=if($key -ceq 'transition_sha256'){'runtime_transition_sha256'}else{'runtime_transition_'+$key}
   $value=$Reader.PSObject.Properties[$wireKey]
   if($null -eq $value -or [string]$Result.$key -cnotmatch '^[a-f0-9]{64}$' -or
      [string]$value.Value -cne [string]$Result.$key){throw 'V3_ENTRY_RESUME_SIGNED_RESOLUTION_BINDING_HOLD'}
  }
 }elseif($Outcome -cne 'NOT_EXECUTED' -or $null -eq $nested){throw 'V3_ENTRY_RESUME_SIGNED_RESOLUTION_HOLD'}
 if($null -ne $nested){
  if($null -eq $nested.Value -or [string]$nested.Value.outcome -cne $Outcome){throw 'V3_ENTRY_RESUME_SIGNED_RESOLUTION_HOLD'}
  foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   $value=$nested.Value.PSObject.Properties[$key]
   if($null -eq $value -or [string]$value.Value -cne [string]$Result.$key){throw 'V3_ENTRY_RESUME_SIGNED_RESOLUTION_BINDING_HOLD'}
  }
 }
}
function Assert-V3RoutineUnstartedActivation($C,$Prepared) {
 $base=Get-V3PaperStateBase $C.id
 foreach($suffix in @('activate.attempted','rollback.attempted','same-series.restore.attempted')){
  if(Test-Path -LiteralPath ($base+'.'+$suffix+'.json') -ErrorAction Stop){throw 'V3_ROUTINE_ACTIVATION_EFFECT_UNKNOWN_HOLD'}
 }
 if((Test-Path -LiteralPath (Join-Path $C.share 'activation.completed.json') -ErrorAction Stop) -or
    (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes ($base+'.same-series.prepare.completed.json'))) -cne $Prepared.sha){
  throw 'V3_ROUTINE_ACTIVATION_EFFECT_UNKNOWN_HOLD'
 }
 $task=Assert-V3SameSeriesWriterDisabled
 $p=$Prepared.receipt
 $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'))
 if((Get-V3ReleaseSha256 $xml) -cne [string]$p.disabled_writer_xml_sha256 -or
    (Get-V3PaperTaskActionSha256 $task.Actions[0]) -cne [string]$p.native_task_action_sha256 -or
    (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Get-V3PaperFencePath))) -cne [string]$p.fence_sha256){throw 'V3_ROUTINE_PREPARED_ORIGINAL_DRIFT_HOLD'}
}
function Receive-V3RoutinePhase($C,$Row) {
 $mode=[string]$Row.mode;$data=Get-V3RoutinePhaseData $C $mode
 if($mode -cin @('PaperSameSeriesPrepareStart','PaperActivate')){
  $originals=@(@{path=$Row.plan_json;bytes=$data.planbytes})
  if($mode -ceq 'PaperSameSeriesPrepareStart'){$originals+=@{path=$Row.runtime_spec_json;bytes=$data.post.specbytes}}
  foreach($original in $originals){
   if(Test-Path -LiteralPath $original.path -PathType Leaf){
    if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $original.path)) -cne (Get-V3ReleaseSha256 $original.bytes)){
     throw 'V3_ROUTINE_LOCAL_PHASE_INPUT_DRIFT_HOLD'
    }
   }else{Write-V3RoutineNewBytes $original.path $original.bytes}
  }
 }
 if($mode -ceq 'PaperSameSeriesPrepareStart'){
  $args=Get-V3PaperNativeActionArguments $data.post.plan $C.stage $Row.runtime_spec_json $C.admissionpin $C.commit -PrepareDisabledAction
  $action=[pscustomobject]@{Execute='C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe';Arguments=$args;WorkingDirectory=$C.stage}
  $data.bindings['expected_native_task_action_sha256']=Get-V3PaperTaskActionSha256 $action
 }
 if($mode -ceq 'PaperActivate'){
  Assert-V3RoutineUnstartedActivation $C $data.prepared
 }
 $request=[ordered]@{release_id=$C.id;release_commit=$C.commit;mode=$mode;plan_sha256=$data.bindings.plan_sha256;
  action_sha256=$null}
 if($mode -ceq 'PaperSameSeriesPrepareStart'){$request.action_sha256=$data.bindings.expected_native_task_action_sha256}
 $resolution=if($C.PSObject.Properties['rebind_resolution']){$C.rebind_resolution}
 if($null -ne $resolution -and $mode -cin @('PaperSameSeriesRestore','PaperSameSeriesPrepareStart','PaperActivate')){
  $request['rebind_resolution']=$resolution
 }
 $stem=$mode
 if($mode -ceq 'PaperActivate'){
  $selected=Get-V3RoutineRestoreRequestStem $C.share $mode $C.commit -IncludeReady
  if($selected){$stem=$selected}
 }
 do{
  $leaf=$stem+'.request.json'
  if(Test-Path -LiteralPath (Join-Path $C.share $leaf) -PathType Leaf){
   $existing=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $C.share $leaf 16384)
   $resolution=Resolve-V3RoutineExistingPhaseRequest $existing $request $resolution
   if($null -ne $resolution){Set-V3RoutineField $C 'rebind_resolution' $resolution}
  }else{Write-V3RoutineNewBytes (Join-Path $C.share $leaf) (ConvertTo-V3RoutineBytes $request)}
  $marker=Wait-V3RoutineMarker $C.share ($stem+'.ready.json') $C.wait $resolution
  if($mode -cne 'PaperActivate'){break}
  if([string]$marker.release_id -cne $C.id -or [string]$marker.mode -cne $mode){throw 'V3_ROUTINE_SIGNED_MARKER_HOLD'}
  $readerPin=[string]$marker.files.'reader.json'
  if($readerPin -cnotmatch '^[a-f0-9]{64}$' -or [string]$marker.files.'reader.cms' -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_SIGNED_FILE_PIN_HOLD'}
  $raw=Read-V3RoutineSharedBytes $C.share ($stem+'.reader.json') 65536 $readerPin
  $cms=Read-V3RoutineSharedBytes $C.share ($stem+'.reader.cms') 32768 ([string]$marker.files.'reader.cms')
  $observed=Assert-V3RoutineObservationReader $C $raw $cms $data.readbytes $C.transition.next
  # Authenticate the old CAS/plan even when its time window has elapsed.
  Assert-V3RoutineResumeReader $observed $C.id ([string]$C.old.cas_epoch.epoch_id) $C.commit 'COMMITTED' ([pscustomobject]$data.post.binding) $mode -HistoricalObservation
  if(Test-V3SameSeriesReaderCurrent $observed){break}
  Assert-V3RoutineUnstartedActivation $C $data.prepared
  $next=$mode+'-'+$readerPin.Substring(0,32)
  if($next -ceq $stem){throw 'V3_ROUTINE_ACTIVATION_READER_NOT_RENEWED'}
  $stem=$next
  Write-Host 'MINIPC: Aktivierungsnachweis abgelaufen, Writer noch nicht aktiviert. Fordere aktuelle Notebook-Bestaetigung an.'
 }while($true)
 $renewed=$mode -ceq 'PaperActivate' -and $stem -cne $mode
 if($renewed){Assert-V3RoutineUnstartedActivation $C $data.prepared}
 Copy-V3RoutineSignedPhase $C.share $C.local $C.id $Row $marker $stem -RenewUnstartedActivation:$renewed
 # The original native dispatcher rechecks CMS, freshness, latches, plan and scope.
 $ready=ConvertTo-V3RoutineBytes @{release_id=$C.id}
 if(Test-Path -LiteralPath $Row.ready_json -PathType Leaf){
  if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $Row.ready_json 16384)) -cne (Get-V3ReleaseSha256 $ready)){
   throw 'V3_ROUTINE_LOCAL_PHASE_INPUT_DRIFT_HOLD'
  }
 }else{Write-V3RoutineNewBytes $Row.ready_json $ready}
}
# Same eligibility window used at the native state-changing boundary.
function Test-V3SameSeriesReaderCurrent($Reader,[datetimeoffset]$Now=[datetimeoffset]::UtcNow) {
 $age=($Now-[datetimeoffset]::Parse([string]$Reader.observed_at_utc)).TotalSeconds
 return ($age -ge 0 -and $age -le 90)
}
function Test-V3RoutineRestoreHandoffFresh([string]$Share,[string]$Stem,[string]$Id,[datetimeoffset]$Now=[datetimeoffset]::UtcNow) {
 $ready=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $Share ($Stem+'.ready.json') 16384)
 if([string]$ready.release_id -cne $Id -or [string]$ready.mode -cne 'PaperSameSeriesRestore' -or
    [string]$ready.files.'reader.json' -cnotmatch '^[a-f0-9]{64}$'){
  throw 'V3_ROUTINE_SIGNED_MARKER_HOLD'
 }
 $reader=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $Share ($Stem+'.reader.json') 65536 ([string]$ready.files.'reader.json'))
 if([string]$reader.release_id -cne $Id){throw 'V3_ROUTINE_RESTORE_READER_IDENTITY_HOLD'}
 $age=($Now-[datetimeoffset]$reader.observed_at_utc).TotalSeconds
 if($age -lt 0){throw 'V3_ROUTINE_RESTORE_READER_CLOCK_HOLD'}
 return (Test-V3SameSeriesReaderCurrent $reader $Now)
}
function Copy-V3RoutineSignedPhase([string]$Share,[string]$Local,[string]$Id,$Row,$Marker,[string]$Stem='', [switch]$RenewUnstartedActivation) {
 $mode=[string]$Row.mode
 if(-not $Stem){$Stem=$mode}
 if($Stem -cne $mode -and
    -not ($mode -ceq 'PaperSameSeriesRestore' -and $Stem -cmatch '^PaperSameSeriesRestore-[a-f0-9]{32}$') -and
    -not ($mode -ceq 'PaperSameSeriesRebind' -and $Stem -ceq ('rb-'+[string]$Marker.files.'approval.json')) -and
    -not ($RenewUnstartedActivation -and $mode -ceq 'PaperActivate' -and $Stem -cmatch '^PaperActivate-[a-f0-9]{32}$')){
  throw 'V3_ROUTINE_SIGNED_MARKER_HOLD'
 }
 if([string]$Marker.release_id -cne $Id -or [string]$Marker.mode -cne $mode){throw 'V3_ROUTINE_SIGNED_MARKER_HOLD'}
 $files=[ordered]@{'approval.json'=$Row.approval_json;'approval.cms'=$Row.approval_cms;'reader.json'=$Row.reader_json;'reader.cms'=$Row.reader_cms}
 if($mode -ceq 'PaperActivate'){
  $files['runtime-approval.json']=Join-Path $Local 'runtime-approval.json'
  $files['runtime-approval.cms']=Join-Path $Local 'runtime-approval.cms'
 }
 foreach($name in $files.Keys){
  $pin=[string]$Marker.files.$name
  if($pin -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_SIGNED_FILE_PIN_HOLD'}
  $path=$files[$name]
  if(Test-Path -LiteralPath $path){
   $localBytes=Read-V3ReleaseLocalBytes $path 65536
   $oldPin=Get-V3ReleaseSha256 $localBytes
   if($oldPin -cne $pin){
    if(-not ($RenewUnstartedActivation -and $mode -ceq 'PaperActivate' -and $Stem -cmatch '^PaperActivate-[a-f0-9]{32}$')){throw 'V3_ROUTINE_LOCAL_SIGNED_FILE_DRIFT_HOLD'}
    # These are the fixed paths in the signed runtime plan. Preserve every
    # prior byte before replacing only the unused local projection.
    $bytes=Read-V3RoutineSharedBytes $Share ($Stem+'.'+$name) 65536 $pin
    $archive=$path+'.prior-'+$oldPin
    if(Test-Path -LiteralPath $archive){
     if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $archive 65536)) -cne $oldPin){throw 'V3_ROUTINE_LOCAL_SIGNED_FILE_DRIFT_HOLD'}
    }else{Write-V3RoutineNewBytes $archive $localBytes}
    $tmp=$path+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
    try{Write-V3RoutineNewBytes $tmp $bytes;[IO.File]::Replace($tmp,$path,[NullString]::Value)}
    finally{if([IO.File]::Exists($tmp)){[IO.File]::Delete($tmp)}}
   }
  }else{
   Write-V3RoutineNewBytes $path (Read-V3RoutineSharedBytes $Share ($Stem+'.'+$name) 65536 $pin)
  }
 }
}
# Observation-only signed reader; distinct from any phase authorization.
# Never sign arbitrary host JSON as an independent Cloud readback.
function Get-V3RoutineCurrentCloudObservation($C,[string]$ReaderPath,[string]$PlanPath,[byte[]]$PlanBytes,[string]$Ca,$Identity,$StopReuse) {
 if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $PlanPath)) -cne (Get-V3ReleaseSha256 $PlanBytes)){throw 'V3_ROUTINE_OBSERVATION_READER_PLAN_HOLD'}
 $readerArgs=@{PaperReleaseSignedCurrent=$true;ReviewedNotebookCertificateSha256=$C.readerpin;
  PaperPlanJson=$PlanPath;PaperReleaseId=$C.id;CaFile=$Ca}
 if($StopReuse){
  $readerArgs.RebindResolution=@{}
  foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   $readerArgs.RebindResolution[$key]=[string]$StopReuse.$key
  }
 }
 $wire=@(& $ReaderPath @readerArgs)
 $rows=@(foreach($line in $wire){try{$obj=([string]$line|ConvertFrom-Json -ErrorAction Stop);if($obj.kind -ceq 'V3_NOTEBOOK_SIGNED_PRECOMMIT_READER_TRANSFER_V1'){$obj}}catch{}})
 if($rows.Count -ne 1 -or [string]$rows[0].certificate_sha256 -cne $C.readerpin -or
    [string]::IsNullOrWhiteSpace([string]$rows[0].local_directory)){
  $holds=@($wire | Where-Object {([string]$_) -cmatch '^READER_PAPER_RELEASE_HOLD_CLASS=[A-Z0-9_]{1,80};REASON=[A-Z0-9_]{1,120}$'})
  if($holds.Count -eq 1){throw ([string]$holds[0])}
  throw 'V3_ROUTINE_OBSERVATION_READER_OUTPUT_HOLD'
 }
 $rr=Read-V3ReleaseLocalBytes (Join-Path $rows[0].local_directory 'reader.json') 4096
 $rc=Read-V3ReleaseLocalBytes (Join-Path $rows[0].local_directory 'reader.cms') 32768
 $observed=Read-V3ReleaseJson -ObjectScopedKeys $rr
 if($StopReuse -and $observed.PSObject.Properties['rebind_resolution'] -and $observed.rebind_resolution.outcome -ceq 'COMMITTED'){
  Assert-V3RoutineStoppedPredecessorAudit $observed $StopReuse 'COMMITTED'
  foreach($key in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
   if([string]$observed.same_series_runtime_transition.previous.$key -cne [string]$Identity.$key){throw 'V3_ROUTINE_COMMITTED_PREDECESSOR_READER_HOLD'}
  }
  $Identity=$observed.same_series_runtime_transition.next
 }
 $receipt=Assert-V3RoutineObservationReader $C $rr $rc $PlanBytes $Identity
 return [pscustomobject]@{raw=$rr;cms=$rc;receipt=$receipt}
}
function Assert-V3RoutineObservationReader($C,[byte[]]$Raw,[byte[]]$Cms,[byte[]]$PlanBytes,$Identity) {
 Assert-V3ReleaseCms $Raw $Cms $C.readerpin
 $r=Read-V3ReleaseJson -ObjectScopedKeys $Raw
 $age=([datetimeoffset]::UtcNow-[datetimeoffset]$r.observed_at_utc).TotalSeconds
 if([string]$r.kind -cne 'V3_PAPER_RELEASE_EPOCH_READER_V1' -or
    [string]$r.release_id -cne $C.id -or [string]$r.plan_sha256 -cne (Get-V3ReleaseSha256 $PlanBytes) -or
    [string]$r.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' -or
    [string]$r.successor_series_id -cne $C.series -or $age -lt 0){throw 'V3_ROUTINE_OBSERVATION_READER_IDENTITY_HOLD'}
 foreach($key in @('repo_sha','bundle_sha256','strategy_sha256')){
  if([string]$r.$key -cne [string]$Identity.$key){throw 'V3_ROUTINE_OBSERVATION_READER_RUNTIME_HOLD'}
 }
 return $r
}
function Publish-V3RoutinePostActivationReader($C,[string]$ReaderPath,[string]$Dir,[string]$Ca) {
 # Activation already returned. Only the existing read-only evidence can
 # be reused or completed here; no signed effectful phase is replayed.
 try{
  $data=Get-V3RoutinePhaseData $C 'PaperActivate'
  $readyPath=Join-Path $C.share 'operation.reader.ready.json'
  $ready=$null
  if(Test-Path -LiteralPath $readyPath -PathType Leaf){
   $ready=Read-V3ReleaseJson (Read-V3RoutineSharedBytes $C.share 'operation.reader.ready.json' 16384)
   if([string]$ready.release_id -cne $C.id){throw 'V3_ROUTINE_OBSERVATION_READER_IDENTITY_HOLD'}
   if([string]$ready.status -ceq 'CURRENT_SIGNED_CLOUD_IDENTITY'){
    $rr=Read-V3RoutineSharedBytes $C.share 'operation.reader.json' 4096 ([string]$ready.reader_sha256)
    $rc=Read-V3RoutineSharedBytes $C.share 'operation.reader.cms' 32768 ([string]$ready.cms_sha256)
    $null=Assert-V3RoutineObservationReader $C $rr $rc $data.readbytes $C.transition.next
    return 'CURRENT_SIGNED_CLOUD_IDENTITY'
   }
   if([string]$ready.status -cne 'CURRENT_CLOUD_READBACK_PENDING' -or $ready.retry_authorized -ne $false){throw 'V3_ROUTINE_OBSERVATION_READER_IDENTITY_HOLD'}
  }
  $path=Join-Path $Dir 'operation.reader-plan.json'
  if(-not (Test-Path -LiteralPath $path)){Write-V3RoutineNewBytes $path $data.readbytes}
  if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $path)) -cne (Get-V3ReleaseSha256 $data.readbytes)){throw 'V3_ROUTINE_OBSERVATION_READER_PLAN_HOLD'}
  $hasReader=Test-Path -LiteralPath (Join-Path $C.share 'operation.reader.json') -PathType Leaf
  $hasCms=Test-Path -LiteralPath (Join-Path $C.share 'operation.reader.cms') -PathType Leaf
  if($hasReader -ne $hasCms){throw 'V3_ROUTINE_OBSERVATION_READER_PENDING'}
  if($hasReader){
   $rr=Read-V3RoutineSharedBytes $C.share 'operation.reader.json' 4096
   $rc=Read-V3RoutineSharedBytes $C.share 'operation.reader.cms' 32768
   $null=Assert-V3RoutineObservationReader $C $rr $rc $data.readbytes $C.transition.next
   $proof=@{raw=$rr;cms=$rc}
  }else{
   Write-Host 'NOTEBOOK: unabhaengiger Cloud-Readback nach Aktivierung'
   $proof=Get-V3RoutineCurrentCloudObservation $C $ReaderPath $path $data.readbytes $Ca $C.transition.next
   Write-V3RoutineNewBytes (Join-Path $C.share 'operation.reader.json') $proof.raw
   Write-V3RoutineNewBytes (Join-Path $C.share 'operation.reader.cms') $proof.cms
  }
  $bytes=ConvertTo-V3RoutineBytes @{
   release_id=$C.id;status='CURRENT_SIGNED_CLOUD_IDENTITY';reader_sha256=(Get-V3ReleaseSha256 $proof.raw);
   cms_sha256=(Get-V3ReleaseSha256 $proof.cms)}
  if($null -eq $ready){Write-V3RoutineNewBytes $readyPath $bytes}
  else{
   # Only a previously pending observation may be replaced by proven data.
   $tmp=$readyPath+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
   try{Write-V3RoutineNewBytes $tmp $bytes;[IO.File]::Replace($tmp,$readyPath,[NullString]::Value)}
   finally{if([IO.File]::Exists($tmp)){[IO.File]::Delete($tmp)}}
  }
  return 'CURRENT_SIGNED_CLOUD_IDENTITY'
 }catch{
  try{Write-V3RoutineNewBytes (Join-Path $C.share 'operation.reader.ready.json') (ConvertTo-V3RoutineBytes @{
   release_id=$C.id;status='CURRENT_CLOUD_READBACK_PENDING';retry_authorized=$false})}catch{}
  Write-Warning 'V3_ROUTINE_POSTACTIVATION_READER_PENDING_NO_REPLAY' -WarningAction Continue
  return 'CURRENT_CLOUD_READBACK_PENDING'
 }
}
function Get-V3RoutineNotebookPhaseResolution($C,$Request,[string]$Mode) {
 if($Mode -cnotin @('PaperSameSeriesRestore','PaperSameSeriesPrepareStart','PaperActivate') -or
    -not $Request.PSObject.Properties['rebind_resolution']){return}
 $resolution=$Request.rebind_resolution
 $expected=if($Mode -ceq 'PaperSameSeriesRestore'){'NOT_EXECUTED'}else{'COMMITTED'}
 $stop=Get-V3RoutineStop $C
 if($null -eq $resolution -or [string]$Request.release_id -cne $C.id -or
    [string]$Request.release_commit -cne $C.commit -or [string]$Request.mode -cne $Mode -or
    [string]$resolution.release_id -cne $C.id -or [string]$resolution.outcome -cne $expected -or
    [string]$resolution.transition_sha256 -cne [string]$C.pre.transition_sha256 -or
    [string]$resolution.release_packet_sha256 -cne [string]$C.pre.release_packet_sha256 -or
    [string]$resolution.stop_receipt_sha256 -cne $stop.sha){throw 'V3_ROUTINE_REBIND_RESOLUTION_REQUEST_HOLD'}
 $prior=Assert-V3RoutinePriorPhaseSignature $C 'PaperSameSeriesRebind' ([string]$resolution.approval_sha256) 'V3_PAPER_SAME_SERIES_REBIND'
 if([string]$prior.bindings.plan_sha256 -cne $C.prepin -or
    [string]$prior.bindings.stop_receipt_sha256 -cne $stop.sha){throw 'V3_ROUTINE_REBIND_RESOLUTION_ORIGINAL_APPROVAL_HOLD'}
 return $resolution
}
function Invoke-V3RoutineNotebook($C,[string]$Ca) {
 Add-Type -AssemblyName System.Security -ErrorAction Stop
 $certs=@(Get-ChildItem Cert:\CurrentUser\My -ErrorAction Stop|Where-Object {$_.HasPrivateKey -and (Get-V3ReleaseSha256 $_.RawData) -ceq $C.pin})
 if($certs.Count -ne 1){throw 'V3_ROUTINE_NOTEBOOK_EXISTING_KEY_REQUIRED'}
 $actor=Join-Path $env:LOCALAPPDATA 'V3CasAuditActors'
 $dir=Join-Path $actor ('Routine-'+$C.id)
 do{
 $resolution=if($C.PSObject.Properties['rebind_resolution']){$C.rebind_resolution}
 $restoreMode='PaperSameSeriesRestore'
 $restoreStem=Get-V3RoutineRestoreRequestStem $C.share
 $restoreRequested=[bool]$restoreStem
 $rebindStem=Get-V3RoutineRestoreRequestStem $C.share 'PaperSameSeriesRebind' $C.commit
 $activationStem=Get-V3RoutineRestoreRequestStem $C.share 'PaperActivate' $C.commit
 if($activationStem -cnotmatch '^PaperActivate-[a-f0-9]{32}$'){$activationStem=$null}
 $rollbackRequested=$C.PSObject.Properties['mode'] -and [string]$C.mode -ceq 'PaperRollback'
 if(($rollbackRequested -and ($restoreRequested -or $rebindStem)) -or ($restoreRequested -and $rebindStem)){
  throw 'V3_ROUTINE_RECOVERY_REQUEST_AMBIGUOUS'
 }
 if(-not (Test-Path -LiteralPath $actor -PathType Container)){throw 'V3_ROUTINE_NOTEBOOK_CUSTODY_OR_REPLAY_HOLD'}
 if($restoreRequested){
  # Use the original notebook custody directory and a phase-specific
  # input file. Existing results are immutable and never re-signed here.
  $null=Get-V3RoutineStop $C
  if(Test-Path -LiteralPath (Join-Path $C.share ($restoreStem+'.ready.json'))){
   throw 'V3_ROUTINE_NOTEBOOK_CUSTODY_OR_REPLAY_HOLD'
  }
  $modes=@($restoreMode)
 }elseif($rebindStem){
  if(Test-Path -LiteralPath (Join-Path $C.share 'cas.returned.json') -PathType Leaf){
   throw 'V3_ROUTINE_REBIND_REFRESH_AFTER_CAS_HOLD'
  }
  $null=Get-V3RoutineStop $C
  $modes=@('PaperSameSeriesRebind')
  $modes+=@($C.chain.phases | Where-Object {
   $_.mode -cin @('PaperSameSeriesPrepareStart','PaperActivate') -and
   -not (Test-Path -LiteralPath (Join-Path $C.share ($_.mode+'.ready.json')) -PathType Leaf)
  } | ForEach-Object {$_.mode})
 }elseif($activationStem){
  $modes=@('PaperActivate')
 }elseif($rollbackRequested){
  $modes=@('PaperRollback')
 }else{
  $modes=@(foreach($row in $C.chain.phases){
   if(-not (Test-Path -LiteralPath (Join-Path $C.share ($row.mode+'.ready.json')) -PathType Leaf)){
    [string]$row.mode
   }
  })
 }
 if(-not (Test-Path -LiteralPath $dir)){
  [void](New-Item -ItemType Directory -Path $dir -ErrorAction Stop)
 }
 $custody=Get-Item -LiteralPath $dir -Force -ErrorAction Stop
 if(-not $custody.PSIsContainer -or [bool]($custody.Attributes -band [IO.FileAttributes]::ReparsePoint)){
  throw 'V3_ROUTINE_NOTEBOOK_CUSTODY_OR_REPLAY_HOLD'
 }
 Write-Host ('PAPER only: '+$C.series+' / '+$C.commit+' / exact precommit '+$C.prepin)
 $readerPath=Join-Path $PSScriptRoot 'v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1'
 foreach($mode in $modes){
  $refreshing=$rebindStem -and $mode -ceq 'PaperSameSeriesRebind'
  $stem=if($restoreRequested){$restoreStem}elseif($refreshing){$rebindStem}elseif($activationStem -and $mode -ceq 'PaperActivate'){$activationStem}else{$mode}
  $refreshRequestPin=$null
  if($refreshing){
   $refreshRequest=Read-V3RoutineSharedBytes $C.share ($stem+'.request.json') 16384
   $refreshRequestPin=Get-V3ReleaseSha256 $refreshRequest
   $refreshHoldPins=[ordered]@{}
   foreach($holdLeaf in @('minipc.hold.json','notebook.hold.json')){
    if(Test-Path -LiteralPath (Join-Path $C.share $holdLeaf) -PathType Leaf){
     $refreshHoldPins[$holdLeaf]=Get-V3ReleaseSha256 (Read-V3RoutineSharedBytes $C.share $holdLeaf 16384)
    }
   }
  }
  try{
  $phaseClock=[Diagnostics.Stopwatch]::StartNew()
  Write-Host ('NOTEBOOK '+$mode+': warte auf Originalbelege/Anforderung')
  $resolution=if($C.PSObject.Properties['rebind_resolution']){$C.rebind_resolution}
  if($mode -ceq 'PaperActivate'){
   $null=Wait-V3RoutineMarker $C.share 'prepared.completed.json' $C.wait $resolution
   $data=Get-V3RoutinePhaseData $C $mode
   Write-Host 'NOTEBOOK: Signatur der Aktivierungsdaten bindet Paket, vorbereiteten Writer und Runtime.'
  }
  $requestLeaf=$stem+'.request.json'
  if($mode -cin @('PaperSameSeriesRestore','PaperSameSeriesPrepareStart','PaperActivate') -and
     (Test-Path -LiteralPath (Join-Path $C.share $requestLeaf) -PathType Leaf)){
   # This preliminary read does not grant authority to sign. It only supplies
   # the binding needed by the waiter and by the independent Cloud Reader.
   $pending=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $C.share $requestLeaf 16384)
   $requestResolution=Get-V3RoutineNotebookPhaseResolution $C $pending $mode
   if($null -ne $requestResolution){$resolution=$requestResolution}
  }
  $request=if($refreshing){
   Read-V3ReleaseJson -ObjectScopedKeys $refreshRequest
  }elseif($restoreRequested -and -not $resolution){
   # The selected immutable Restore request is not a replay of the failed
   # forward phase. The original STOP CMS and fresh independent reader remain mandatory.
   $selected=Read-V3RoutineCurrentSelectionBytes (Read-V3RoutineSharedBytes (Split-Path $C.share -Parent) 'current-operation.json' 16384)
   if([string]$selected.request_leaf -cne $requestLeaf -or [string]$selected.release_id -cne $C.id -or
      [string]$selected.release_commit -cne $C.commit){throw 'V3_ROUTINE_REQUEST_PLAN_BINDING_HOLD'}
   Read-V3RoutineSelectedRequest $selected (Split-Path $C.share -Parent)
  }else{Wait-V3RoutineMarker $C.share $requestLeaf $C.wait $resolution}
  $data=Get-V3RoutinePhaseData $C $mode
  if([string]$request.release_id -cne $C.id -or [string]$request.release_commit -cne $C.commit -or
     [string]$request.mode -cne $mode -or [string]$request.plan_sha256 -cne [string]$data.bindings.plan_sha256){throw 'V3_ROUTINE_REQUEST_PLAN_BINDING_HOLD'}
  # A request can arrive while the waiter is running. Adopt and verify the
  # actual immutable request, not the optional context captured before waiting.
  $requestResolution=Get-V3RoutineNotebookPhaseResolution $C $request $mode
  if($null -ne $requestResolution){
   $resolution=$requestResolution
   Set-V3RoutineField $C 'rebind_resolution' $resolution
  }
  if($mode -ceq 'PaperSameSeriesPrepareStart'){
   if([string]$request.action_sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_REQUEST_ACTION_PIN_HOLD'}
   $data.bindings['expected_native_task_action_sha256']=[string]$request.action_sha256
  }
  $readerPlan=Join-Path $dir ($stem+'.reader-plan.json')
  if(Test-Path -LiteralPath $readerPlan -PathType Leaf){
   if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $readerPlan)) -cne (Get-V3ReleaseSha256 $data.readbytes)){
    throw 'V3_ROUTINE_NOTEBOOK_READER_PLAN_DRIFT_HOLD'
   }
  }else{Write-V3RoutineNewBytes $readerPlan $data.readbytes}
  Write-Host ('NOTEBOOK '+$mode+': unabhaengige Cloud-Lesung')
  $readerArgs=@{PaperReleaseSignedCurrent=$true;ReviewedNotebookCertificateSha256=$C.readerpin;
   PaperPlanJson=$readerPlan;PaperReleaseId=$C.id;CaFile=$Ca}
  if(($mode -ceq 'PaperSameSeriesStop' -or ($mode -ceq 'PaperSameSeriesRebind' -and $C.transition.PSObject.Properties['committed_predecessor'])) -and $C.pre.PSObject.Properties['previous_stop_reuse']){
   $readerArgs.RebindResolution=@{}
   foreach($field in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
    $readerArgs.RebindResolution[$field]=[string]$C.pre.previous_stop_reuse.$field
   }
  }
  if($refreshing){
   $readerArgs.RebindAttemptState=$true
   $readerArgs.RebindResolution=@{
    transition_sha256=[string]$C.pre.transition_sha256;
    approval_sha256=[string]$request.prior_approval_sha256;
    stop_receipt_sha256=[string]$data.bindings.stop_receipt_sha256;
    release_packet_sha256=[string]$C.pre.release_packet_sha256}
   if([string]$request.stop_receipt_sha256 -cne [string]$data.bindings.stop_receipt_sha256){
    throw 'V3_ROUTINE_REBIND_REFRESH_REQUEST_BINDING_HOLD'
   }
   $first=$request.PSObject.Properties['prior_phase'] -and $request.prior_phase -ceq 'PaperSameSeriesStop'
   if($first){
    $originalStop=Get-V3RoutineStop $C
    if([string]$request.prior_approval_sha256 -cne [string]$originalStop.value.stop_approval_sha256){throw 'V3_ROUTINE_REBIND_INITIAL_STOP_PIN_HOLD'}
    $prior=Assert-V3RoutinePriorPhaseSignature $C 'PaperSameSeriesStop' ([string]$request.prior_approval_sha256) 'V3_PAPER_SAME_SERIES_STOP'
   }else{$prior=Assert-V3RoutinePriorPhaseSignature $C $mode ([string]$request.prior_approval_sha256) $data.scope -AllowResolutionOnly:([bool]($request.PSObject.Properties['resolve_only'] -and $request.resolve_only -eq $true))}
   if([string]$prior.bindings.plan_sha256 -cne $C.prepin -or
      (-not $first -and [string]$prior.bindings.stop_receipt_sha256 -cne [string]$data.bindings.stop_receipt_sha256)){
    throw 'V3_ROUTINE_REBIND_REFRESH_REQUEST_BINDING_HOLD'
   }
  }
  $expectedOutcome=if($C.transition.PSObject.Properties['committed_predecessor'] -and $mode -cin @('PaperSameSeriesStop','PaperSameSeriesRebind') -and -not $refreshing){'COMMITTED'}elseif(($readerArgs.ContainsKey('RebindResolution') -and -not $refreshing) -or $mode -ceq 'PaperSameSeriesRestore'){'NOT_EXECUTED'}
   elseif($mode -cin @('PaperSameSeriesPrepareStart','PaperActivate')){'COMMITTED'}
  if($resolution -and $expectedOutcome){
   if([string]$resolution.release_id -cne $C.id -or [string]$resolution.outcome -cne $expectedOutcome){
    throw 'V3_ROUTINE_REBIND_RESOLUTION_PHASE_HOLD'
   }
   $readerArgs.RebindResolution=@{}
   foreach($field in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
    $readerArgs.RebindResolution[$field]=[string]$resolution.$field
   }
  }
  $phaseFiles=@('reader.json','reader.cms','approval.json','approval.cms')
  if($mode -ceq 'PaperActivate'){$phaseFiles+=@('runtime-approval.json','runtime-approval.cms')}
  $existingFiles=@($phaseFiles | Where-Object {Test-Path -LiteralPath (Join-Path $C.share ($stem+'.'+$_))})
  if($existingFiles.Count -and $existingFiles.Count -ne $phaseFiles.Count){
   throw 'V3_ROUTINE_RESUME_INCOMPLETE_SIGNED_PHASE_HOLD'
  }
  if($existingFiles.Count){
   $rr=Read-V3RoutineSharedBytes $C.share ($stem+'.reader.json') 4096
   $rc=Read-V3RoutineSharedBytes $C.share ($stem+'.reader.cms') 32768
  }else{
   $wire=@(& $readerPath @readerArgs)
   $rows=@(foreach($line in $wire){try{$obj=([string]$line|ConvertFrom-Json -ErrorAction Stop);if($obj.kind -ceq 'V3_NOTEBOOK_SIGNED_PRECOMMIT_READER_TRANSFER_V1'){$obj}}catch{}})
   if($rows.Count -ne 1 -or [string]$rows[0].certificate_sha256 -cne $C.readerpin){throw 'V3_ROUTINE_NATIVE_READER_OUTPUT_HOLD'}
   $rr=Read-V3ReleaseLocalBytes (Join-Path $rows[0].local_directory 'reader.json') 4096
   $rc=Read-V3ReleaseLocalBytes (Join-Path $rows[0].local_directory 'reader.cms') 32768
  }
  Assert-V3ReleaseCms $rr $rc $C.readerpin
  $receipt=Read-V3ReleaseJson -ObjectScopedKeys $rr
  if($refreshing){
   if(-not $receipt.PSObject.Properties['rebind_attempt_state'] -or
      [string]$receipt.rebind_attempt_state -cne 'NO_ATTEMPT'){
    throw 'V3_ROUTINE_REBIND_REFRESH_ATTEMPT_STATE_HOLD'
   }
  }elseif($mode -cin @('PaperSameSeriesPrepareStart','PaperActivate')){
   # Standard readers produced by a previous coordinator remain valid for
   # the exact recorded committed CAS. The native dispatcher still checks CMS,
   # plan, runtime scope, task/fence and the required activation freshness.
   Assert-V3RoutineResumeReader $receipt $C.id ([string]$C.old.cas_epoch.epoch_id) $C.commit 'COMMITTED' ([pscustomobject]$data.post.binding) $mode
  }elseif($readerArgs.ContainsKey('RebindResolution')){
   $observed=$receipt.PSObject.Properties['rebind_resolution']
   if($null -eq $observed -or [string]$observed.Value.outcome -cne $expectedOutcome){
    throw 'V3_ROUTINE_REBIND_RESOLUTION_OUTCOME_HOLD'
   }
   foreach($field in $readerArgs.RebindResolution.Keys){
    if([string]$observed.Value.$field -cne $readerArgs.RebindResolution[$field]){
     throw 'V3_ROUTINE_REBIND_RESOLUTION_BINDING_HOLD'
    }
   }
  }
  $age=([datetimeoffset]::UtcNow-[datetimeoffset]$receipt.observed_at_utc).TotalSeconds
  $allowedStates=@('CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE')
  if($rollbackRequested){$allowedStates+='PRECAS_ABORT_SEALED_OLD_ONLY_ZERO_ATTEMPTS'}
  if([string]$receipt.release_id -cne $C.id -or [string]$receipt.plan_sha256 -cne (Get-V3ReleaseSha256 $data.readbytes) -or
     [string]$receipt.state -cnotin $allowedStates -or $age -lt 0 -or
     ($age -gt 60 -and -not ($existingFiles.Count -and $mode -ceq 'PaperSameSeriesPrepareStart'))){throw 'V3_ROUTINE_FRESH_INDEPENDENT_READER_HOLD'}
  if($rollbackRequested){
   Assert-V3PaperEpochReceipt $receipt $C.pre.cas_epoch
   $data.bindings['host_receipt_sha256']=Get-V3ReleaseSha256 $rr
  }
  $data.bindings['host_receipt_sha256']=Get-V3ReleaseSha256 $rr
  if($refreshing -and $request.PSObject.Properties['resolve_only'] -and $request.resolve_only -eq $true){
   $data.scope='V3_PAPER_SAME_SERIES_REBIND_RESOLVE'
   $data.bindings['resolve_only']=$true
  }
  $files=[ordered]@{'reader.json'=$rr;'reader.cms'=$rc}
  if($mode -ceq 'PaperActivate'){
   $runtime=[ordered]@{};foreach($key in $data.bindings.Keys){$runtime[$key]=$data.bindings[$key]}
   $runtime['start_authority']=Get-V3RoutineStartAuthority $C $data.prepared
  }
  Write-Host ('NOTEBOOK '+$mode+': CMS und gepruefte Uebergabe')
  $approvals=@(@{name='approval';scope=$data.scope;bindings=$data.bindings})
  if($mode -ceq 'PaperActivate'){$approvals+=@{name='runtime-approval';scope='V3_PAPER_RUNTIME_UNTIL_REVOKED';bindings=$runtime}}
  foreach($approval in $approvals){
   $jsonName=$approval.name+'.json';$cmsName=$approval.name+'.cms'
   if($existingFiles.Count){
    $files[$jsonName]=Read-V3RoutineSharedBytes $C.share ($stem+'.'+$jsonName)
    $files[$cmsName]=Read-V3RoutineSharedBytes $C.share ($stem+'.'+$cmsName) 32768
    $existing=Assert-V3OneTimeReleaseAuthorization -Payload $files[$jsonName] -Cms $files[$cmsName] -Scope $approval.scope -ReviewedAuthorityCertificateSha256 $C.pin -ExpectedReleaseCommit $C.commit -ExpectedArtifacts $C.inventory
    Assert-V3PaperRoutineAdmissionCmsBinding $C.admission $existing $C.admissionpin
    if([string]$existing.claims.release_id -cne $C.id -or
       (ConvertTo-Json -InputObject $existing.claims.bindings -Depth 24 -Compress) -cne
       (ConvertTo-Json -InputObject $approval.bindings -Depth 24 -Compress)){
     throw 'V3_ROUTINE_RESUME_SIGNED_PHASE_DRIFT_HOLD'
    }
   }else{
    $signed=New-V3RoutineCms $C $approval.scope $approval.bindings $certs[0]
    $files[$jsonName]=$signed.raw;$files[$cmsName]=$signed.cms
   }
  }
  $pins=[ordered]@{}
  foreach($name in $files.Keys){
   if(-not $existingFiles.Count){Write-V3RoutineNewBytes (Join-Path $C.share ($stem+'.'+$name)) $files[$name]}
   $pins[$name]=Get-V3ReleaseSha256 $files[$name]
  }
  $readyBytes=ConvertTo-V3RoutineBytes @{release_id=$C.id;mode=$mode;files=$pins}
  if($mode -ceq 'PaperSameSeriesRebind'){
   # Publish the exact set indexed by the hash used by the CAS latch.
   $address='rb-'+[string]$pins['approval.json']
   foreach($name in $files.Keys){
    $leaf=$address+'.'+$name
    if(Test-Path -LiteralPath (Join-Path $C.share $leaf) -PathType Leaf){
     $null=Read-V3RoutineSharedBytes $C.share $leaf 65536 ([string]$pins[$name])
    }else{Write-V3RoutineNewBytes (Join-Path $C.share $leaf) $files[$name]}
   }
   $leaf=$address+'.ready.json'
   if(Test-Path -LiteralPath (Join-Path $C.share $leaf) -PathType Leaf){
    $null=Read-V3RoutineSharedBytes $C.share $leaf 16384 (Get-V3ReleaseSha256 $readyBytes)
   }else{Write-V3RoutineNewBytes (Join-Path $C.share $leaf) $readyBytes}
   $null=Assert-V3RoutinePriorPhaseSignature $C $mode ([string]$pins['approval.json']) $data.scope
  }
  $responseBytes=$readyBytes
  if($refreshRequestPin){
   $responseBytes=ConvertTo-V3RoutineBytes @{release_id=$C.id;mode=$mode;files=$pins;
    request_sha256=$refreshRequestPin;status='READY'}
  }
  Write-V3RoutineNewBytes (Join-Path $C.share ($stem+'.ready.json')) $responseBytes
  Write-Host ('NOTEBOOK '+$mode+' uebergeben nach '+[math]::Round($phaseClock.Elapsed.TotalSeconds,1)+' s')
  if($refreshing -and $request.PSObject.Properties['resolve_only'] -and $request.resolve_only -eq $true){
   # Only the exact old rebind is signed; no PrepareStart or activation of it.
   return @{kind='V3_ROUTINE_SUPERSEDED_REBIND_SIGNED_V1';release_id=$C.id;paper_operational_claimed=$false}
  }
  if($refreshing){
   $returnWait=[pscustomobject]@{share=$C.share;ready_leaf='cas.returned.json';release_id=$C.id;
    request_leaf=$stem+'.request.json';request_sha256=$refreshRequestPin;hold_pins=[pscustomobject]$refreshHoldPins}
   $null=Wait-V3RoutineMarker $C.share 'cas.returned.json' $C.wait $null $null $returnWait
   $post=Get-V3RoutinePostcommit $C
   if([string]$post.binding.approval_sha256 -cne [string]$pins['approval.json']){
    throw 'V3_ROUTINE_REBIND_REFRESH_CAS_BINDING_HOLD'
   }
   Set-V3RoutineField $C 'rebind_resolution' ([pscustomobject]@{
    release_id=$C.id;outcome='COMMITTED';repair_commit=[string]$request.repair_commit;
    transition_sha256=[string]$post.binding.transition_sha256;approval_sha256=[string]$post.binding.approval_sha256;
    stop_receipt_sha256=[string]$post.binding.stop_receipt_sha256;release_packet_sha256=[string]$post.binding.release_packet_sha256;
    hold_pins=[pscustomobject]$refreshHoldPins})
  }
  }catch{
   if($refreshRequestPin){
    $failure=$_
    try{
     Write-V3RoutineNewBytes (Join-Path $C.share ($stem+'.ready.json')) (ConvertTo-V3RoutineBytes @{
      release_id=$C.id;mode=$mode;request_sha256=$refreshRequestPin;status='HOLD_NO_REPLAY'})
    }catch{Write-Warning 'V3_ROUTINE_REBIND_REFRESH_FAILURE_RESPONSE_UNAVAILABLE'}
    throw $failure
   }
   throw
  }
 }
 if($rollbackRequested){return @{release_id=$C.id;mode='PaperRollback';paper_operational_claimed=$false}}
 if($restoreRequested){return @{release_id=$C.id;mode=$restoreMode;paper_operational_claimed=$false}}
 $done=Wait-V3RoutineMarker $C.share 'activation.completed.json' $C.wait $resolution -ActivationRefresh
 }while([string]$done.kind -ceq 'V3_ROUTINE_ACTIVATION_REFRESH_PENDING')
 if([string]$done.kind -cne 'V3_PAPER_ORIGINALHOST_RUNTIME_READBACK_V1' -or [string]$done.release_commit -cne $C.commit -or
    [string]$done.series_id -cne $C.series -or [int]$done.writer_pid -le 0){throw 'V3_ROUTINE_FINAL_READBACK_HOLD'}
 $cloudObservation=Publish-V3RoutinePostActivationReader $C $readerPath $dir $Ca
 if($cloudObservation -ceq 'CURRENT_SIGNED_CLOUD_IDENTITY'){
  try{Set-V3RoutineFixedEntry (Join-Path (Join-Path $env:USERPROFILE 'Downloads') ('V3Paper-INACTIVE-'+$C.commit.Substring(0,12))) $C.inventory ([string]$C.transition.next.manifest_sha256)}
  catch{Write-Warning 'V3_ENTRY_INSTALL_READBACK_PENDING_NO_REPLAY' -WarningAction Continue}
 }
 return @{kind='V3_PAPER_ROUTINE_NOTEBOOK_HANDOFF_RETURNED_V1';release_id=$C.id;native_start_readback=$done;cloud_observation_status=$cloudObservation;paper_operational_claimed=$false}
}
# Automatic unsigned preparation from the actual running scheduled task.
# Never infer the prior authority from the latest GitHub commit or old report.
# The read-only preparation exchange precedes the effectful release handoff.
# It authenticates the already signed predecessor, not the new package. The
# Notebook performs its independent read and can remain in the same
# invocation for the signed technical phase data.
function Read-V3RoutinePreparationOnNotebook([string]$Root,[string]$Commit,[string]$Id,[string]$Ca,[int]$Wait) {
 $share=Get-V3RoutineHandoffDirectory 'Notebook' $Id
 $prep=$share+'-READONLY-PREPARATION'
 $clock=[Diagnostics.Stopwatch]::StartNew()
 $read=$false
 do{
  if(Test-Path -LiteralPath (Join-Path $share 'handoff.ready.json') -PathType Leaf){return $true}
  if(Test-Path -LiteralPath (Join-Path $prep 'preparation.completed.json') -PathType Leaf){
   $completed=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $prep 'preparation.completed.json' 16384)
   if([string]$completed.release_id -cne $Id -or [string]$completed.release_commit -cne $Commit){throw 'V3_ROUTINE_PREPARATION_COMPLETION_IDENTITY_HOLD'}
   if([string]$completed.status -cne 'VALIDATED_UNSIGNED_COMBINED_RELEASE_READY'){
    Write-Host ('NOTEBOOK: Vorbereitung '+[string]$completed.status+'; keine Aktivierung.')
    return $false
   }
  }
  if(-not $read -and (Test-Path -LiteralPath (Join-Path $prep 'reader.ready.json') -PathType Leaf)){
   $ready=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $prep 'reader.ready.json' 16384)
   if([string]$ready.release_id -cne $Id -or [string]$ready.status -cne 'CURRENT_SIGNED_CLOUD_IDENTITY'){
    throw 'V3_ROUTINE_PREPARATION_READER_OUTPUT_HOLD'
   }
   # The original host verifies both signed reader files before using them.
   $read=$true
  }
  if(-not $read -and (Test-Path -LiteralPath (Join-Path $prep 'preparation.request.json') -PathType Leaf)){
   try{
    $q=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $prep 'preparation.request.json' 16384)
    if([string]$q.release_id -cne $Id -or [string]$q.release_commit -cne $Commit -or
       [string]$q.series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$' -or
       [string]$q.previous.repo_sha -cnotmatch '^[a-f0-9]{40}$'){throw 'V3_ROUTINE_PREPARATION_READER_REQUEST_HOLD'}
    $raw=@{}
    foreach($name in @('plan','spec','approval','cms','admission')){
     $pin=[string]$q.files.$name
     if($pin -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_PREPARATION_READER_PIN_HOLD'}
     $raw[$name]=Read-V3RoutineSharedBytes $prep ($name+'.bin') 65536 $pin
    }
    $old=Read-V3ReleaseJson -ObjectScopedKeys $raw.plan
    $spec=Read-V3ReleaseJson -ObjectScopedKeys $raw.spec
    $pin=Assert-V3ReleaseAuthorityAdmission $raw.admission ([string]$q.files.admission) ([string]$q.previous.repo_sha) -AllowPaperRoutineAdmission
    $header=Read-V3ReleaseJson $raw.approval
    $inventory=@{}
    foreach($field in $header.artifacts.PSObject.Properties){$inventory[$field.Name]=[string]$field.Value}
    $auth=Assert-V3OneTimeReleaseAuthorization -Payload $raw.approval -Cms $raw.cms -ReviewedAuthorityCertificateSha256 $pin -Scope 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -ExpectedReleaseCommit ([string]$q.previous.repo_sha) -ExpectedArtifacts $inventory
    Assert-V3PaperRoutineAdmissionCmsBinding (Read-V3ReleaseJson $raw.admission) $auth ([string]$q.files.admission)
    if([string]$auth.claims.bindings.plan_sha256 -cne [string]$q.files.plan -or
       [string]$auth.claims.bindings.runtime_spec_sha256 -cne [string]$q.files.spec -or
       [string]$auth.claims.bindings.reader_certificate_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
       [string]$old.series_id -cne [string]$q.series_id){throw 'V3_ROUTINE_PREPARATION_READER_PRIOR_CMS_HOLD'}
    foreach($key in @('repo_sha','bundle_sha256','strategy_sha256')){
     if([string]$old.$key -cne [string]$q.previous.$key){throw 'V3_ROUTINE_PREPARATION_READER_PRIOR_IDENTITY_HOLD'}
    }
    Assert-V3PaperRuntimeSpec $spec $old
    $actor=Join-Path $env:LOCALAPPDATA 'V3CasAuditActors'
    $dir=Join-Path $actor ('RoutinePreparation-'+$Id)
    if(-not (Test-Path -LiteralPath $actor -PathType Container) -or (Test-Path -LiteralPath $dir)){throw 'V3_ROUTINE_PREPARATION_READER_CUSTODY_HOLD'}
    [void](New-Item -ItemType Directory -Path $dir -ErrorAction Stop)
    $planPath=Join-Path $dir 'previous-plan.json'
    Write-V3RoutineNewBytes $planPath $raw.plan
    $ctx=[pscustomobject]@{id=$Id;series=[string]$q.series_id;readerpin=[string]$auth.claims.bindings.reader_certificate_sha256}
    Write-Host 'NOTEBOOK: automatische unabhaengige Cloud-Lesung des signierten Vorgaengers'
    $proof=Get-V3RoutineCurrentCloudObservation $ctx (Join-Path $Root 'tools/v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1') $planPath $raw.plan $Ca $q.previous $(if($q.PSObject.Properties['stop_reuse']){$q.stop_reuse})
    Write-V3RoutineNewBytes (Join-Path $prep 'reader.json') $proof.raw
    Write-V3RoutineNewBytes (Join-Path $prep 'reader.cms') $proof.cms
    Write-V3RoutineNewBytes (Join-Path $prep 'reader.ready.json') (ConvertTo-V3RoutineBytes @{
     release_id=$Id;status='CURRENT_SIGNED_CLOUD_IDENTITY';reader_sha256=(Get-V3ReleaseSha256 $proof.raw);cms_sha256=(Get-V3ReleaseSha256 $proof.cms)})
    $read=$true
   }catch{
    try{Write-V3RoutineNewBytes (Join-Path $prep 'reader.ready.json') (ConvertTo-V3RoutineBytes @{release_id=$Id;status='CURRENT_CLOUD_READBACK_PENDING'})}catch{}
    throw
   }
  }
  Start-Sleep -Milliseconds 500
 }while($clock.Elapsed.TotalSeconds -lt $Wait)
 throw 'V3_ROUTINE_PREPARATION_HANDOFF_TIMEOUT_NO_REPLAY'
}
# Retain the original STOP and unknown-dispatch markers. A fresh signed
# Notebook read is required before their bindings can authorize reuse.
function Get-V3RoutineLegacyStopTip([string[]]$Ids,[string]$State,[scriptblock]$VerifyConsumed) {
 # Migration only. A selected current record must never enter this path.
 if($null -eq $VerifyConsumed){throw 'V3_LEGACY_STOP_PROOF_REQUIRED_HOLD'}
 $nodes=@{}
 $parent=@{}
 $used=@{}
 $queue=[Collections.Generic.List[string]]::new()
 foreach($id in $Ids){
  if($id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or $queue.Contains($id)){throw 'V3_STOP_CHAIN_ID_HOLD'}
  $queue.Add($id)
 }
 for($i=0;$i -lt $queue.Count;$i++){
  $id=$queue[$i]
  if($id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or $nodes.ContainsKey($id)){throw 'V3_STOP_CHAIN_ID_HOLD'}
  $base=Join-Path $State $id
  $local=Join-Path (Split-Path $State -Parent) ('Staging/V3Routine-'+$id)
  $preBytes=Read-V3ReleaseLocalBytes (Join-Path $local 'precommit.json')
  $pre=Read-V3ReleaseJson -ObjectScopedKeys $preBytes
  $latch=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($base+'.same-series.stop.attempted.json'))
  $raw=Read-V3ReleaseLocalBytes ($base+'.same-series.stop.completed.json')
  $stop=Read-V3ReleaseJson -ObjectScopedKeys $raw
  if($stop.release_id -cne $id -or $stop.kind -cne 'V3_SAME_SERIES_STOP_ORIGINALHOST_V1' -or
     $stop.state -cne 'DISABLED_NO_WRITER_PROCESS' -or
     $stop.transition_sha256 -cne $pre.transition_sha256 -or $stop.release_packet_sha256 -cne $pre.release_packet_sha256 -or
     $latch.approval_sha256 -cne $stop.stop_approval_sha256 -or $latch.operation_commit -cne $pre.repo_sha -or
     $latch.operation_precommit_sha256 -cne (Get-V3ReleaseSha256 $preBytes)){throw 'V3_STOP_CHAIN_ORIGINAL_HOLD'}
  $nodes[$id]=@{stop=$stop;sha=(Get-V3ReleaseSha256 $raw);base=$base;pre=$pre}
  # Migration only: a previously filtered ancestor is not a new candidate.
  # Follow only its explicit original STOP link, never infer from timestamps.
  if($pre.PSObject.Properties['previous_stop_reuse']){
   $previous=[string]$pre.previous_stop_reuse.release_id
   if($previous -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or $previous -ceq $id){throw 'V3_STOP_CHAIN_LINK_HOLD'}
   if(-not $queue.Contains($previous)){$queue.Add($previous)}
  }
 }
 foreach($id in $queue){
  $node=$nodes[$id]
  if(-not $node.pre.PSObject.Properties['previous_stop_reuse']){continue}
  $link=$node.pre.previous_stop_reuse
  $previous=[string]$link.release_id
  if($previous -ceq $id -or $used.ContainsKey($previous) -or -not $nodes.ContainsKey($previous)){throw 'V3_STOP_CHAIN_LINK_HOLD'}
  $source=$nodes[$previous]
  if(-not (Test-V3RoutineNoRestartStop $source.stop) -or -not (Test-V3RoutineNoRestartStop $node.stop)){throw 'V3_STOP_CHAIN_RUNTIME_HOLD'}
  foreach($field in @('series_id','previous_fence_sha256','previous_writer_action_sha256','disabled_writer_xml_sha256')){
   if($source.stop.$field -cne $node.stop.$field){throw 'V3_STOP_CHAIN_RUNTIME_HOLD'}
  }
  foreach($phase in @('cas.returned','same-series.prepare.attempted','activate.attempted','same-series.restore.attempted','rollback.attempted')){
   if(Test-Path -LiteralPath ($source.base+'.'+$phase+'.json')){throw 'V3_STOP_CHAIN_OUTCOME_HOLD'}
  }
  $attempt=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($source.base+'.cas.attempted.json'))
  if($attempt.state -cne 'DISPATCH_UNKNOWN' -or $source.sha -cne $link.stop_receipt_sha256 -or
     $source.stop.transition_sha256 -cne $link.transition_sha256 -or
     $source.stop.release_packet_sha256 -cne $link.release_packet_sha256){throw 'V3_STOP_CHAIN_ATTEMPT_HOLD'}
  # The successor STOP is issued only after its signed reader has proven NOT_EXECUTED.
  # Cross-check any locally persisted terminal CAS result against the same bindings.
  $terminal=$null
  $resultPath=$source.base+'.cas.not-executed.json'
  if(Test-Path -LiteralPath $resultPath){
   $terminal=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $resultPath)
   if($terminal.kind -cne 'V3_SAME_SERIES_REBIND_NOT_EXECUTED_V1' -or
      $terminal.series_id -cne $source.stop.series_id){throw 'V3_STOP_CHAIN_OUTCOME_HOLD'}
  }
  foreach($field in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   if($link.$field -cnotmatch '^[a-f0-9]{64}$' -or $link.$field -cne $attempt.$field -or
      ($null -ne $terminal -and $link.$field -cne $terminal.$field)){throw 'V3_STOP_CHAIN_BINDING_HOLD'}
  }
  # The exact successor STOP reader must prove the old attempt terminal.
  # A missing local audit receipt is not itself proof of NOT_EXECUTED.
  $null=& $VerifyConsumed $id $link
  $parent[$id]=$previous
  $used[$previous]=$true
 }
 $tips=@($Ids | Where-Object {-not $used.ContainsKey($_)})
 if($tips.Count -ne 1){throw 'V3_STOP_CHAIN_AMBIGUOUS_HOLD'}
 $cursor=$tips[0]
 $count=1
 while($parent.ContainsKey($cursor)){
  $cursor=$parent[$cursor]
  $count++
  if($count -gt $queue.Count){throw 'V3_STOP_CHAIN_CYCLE_HOLD'}
 }
 if($count -ne $queue.Count){throw 'V3_STOP_CHAIN_DISCONNECTED_HOLD'}
 return $tips[0]
}


# Read the exact current operation's original signed context. No historical
# selection here; caller supplies the one persisted or migration-bound ID.
function Read-V3RoutineBoundStopContext([string]$State,[string]$Id,[int]$Wait=1800,[switch]$AllowMissingStopRelay) {
 if($Id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$'){throw 'V3_CURRENT_OPERATION_IDENTITY_HOLD'}
 $local=Join-Path (Split-Path $State -Parent) ('Staging/V3Routine-'+$Id)
 $share=Get-V3RoutineHandoffDirectory 'MiniPC' $Id
 $ready=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share 'handoff.ready.json' 16384)
 $prePin=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $local 'precommit.json'))
 $admissionPin=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $local 'authority-admission.json'))
 $commit=[string]$ready.release_commit
 if([string]$ready.release_id -cne $Id -or $commit -cnotmatch '^[a-f0-9]{40}$' -or
    [string]$ready.precommit_sha256 -cne $prePin -or [string]$ready.admission_sha256 -cne $admissionPin){
  throw 'V3_CURRENT_OPERATION_ORIGINAL_BINDING_HOLD'
 }
 $raw=@{}
 foreach($key in @('pre','transition','oldplan','oldspec','oldapproval','oldcms','admission')){
  $raw[$key]=Read-V3RoutineSharedBytes $share ($key+'.bin')
 }
 $root=Join-Path (Split-Path $local -Parent) ('V3Paper-INACTIVE-'+$commit.Substring(0,12))
 $c=New-V3RoutineReleaseContext $raw $prePin $commit $Id $root $admissionPin $share $Wait
 $base=Join-Path $State $Id
 $relayMissing=-not (Test-Path -LiteralPath (Join-Path $share 'stop.completed.json') -PathType Leaf)
 $stop=if($AllowMissingStopRelay -and $relayMissing){Get-V3RoutineStop $c (Read-V3ReleaseLocalBytes ($base+'.same-series.stop.completed.json'))}else{Get-V3RoutineStop $c}
 $latch=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($base+'.same-series.stop.attempted.json'))
 if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes ($base+'.same-series.stop.completed.json'))) -cne $stop.sha -or
    [string]$latch.operation_commit -cne $commit -or [string]$latch.operation_precommit_sha256 -cne $prePin -or
    [string]$latch.operation_package_sha256 -cne $admissionPin -or [string]$latch.approval_sha256 -cne [string]$stop.value.stop_approval_sha256 -or
    [string]$latch.transition_sha256 -cne [string]$c.pre.transition_sha256 -or
    [string]$latch.release_packet_sha256 -cne [string]$c.pre.release_packet_sha256){throw 'V3_CURRENT_OPERATION_ORIGINAL_STOP_HOLD'}
 return [pscustomobject]@{context=$c;stop=$stop;latch=$latch;root=$root;base=$base;local=$local;stop_relay_missing=$relayMissing}
}
# Read-only proof for a committed Cloud successor which has never reached
# PrepareStart. The physical predecessor remains the original signed Runtime;
# Postcommit supplies only the expected Cloud observation plan, not a Runtime
# authorization or an activation receipt. Callers must independently witness
# the current Cloud binding before authorizing any corrective transition.
function Get-V3RoutineCommittedUnstartedBinding([string]$State,[string]$Id,[int]$Wait=1800,$SignedSuccessorPlan=$null) {
 $current=Get-V3RoutineCurrentSelection $State
 if($null -eq $current -or ([string]$current.release_id -cne $Id -and
     ((($null -eq $current.PSObject.Properties['stop_reuse']) -or ($null -eq $current.stop_reuse) -or [string]$current.stop_reuse.release_id -cne $Id) -and
      ($null -eq $SignedSuccessorPlan -or [string]$SignedSuccessorPlan.repo_sha -cne [string]$current.release_commit -or [string]$SignedSuccessorPlan.previous_stop_reuse.release_id -cne $Id)))){
  throw 'V3_ROUTINE_UNSTARTED_CURRENT_OPERATION_HOLD'
 }
 $bound=Read-V3RoutineBoundStopContext $State $Id $Wait
 $c=$bound.context
 if([string]$current.release_id -ceq $Id -and [string]$current.release_commit -cne [string]$c.commit){
  throw 'V3_ROUTINE_UNSTARTED_CURRENT_OPERATION_HOLD'
 }
 foreach($suffix in @('same-series.prepare.attempted','same-series.prepare.completed',
   'activate.attempted','rollback.attempted','same-series.restore.attempted','same-series.restore.completed')){
  if(Test-Path -LiteralPath ($bound.base+'.'+$suffix+'.json')){
   throw 'V3_ROUTINE_UNSTARTED_EFFECT_HOLD'
  }
 }
 $null=Read-V3RoutineSelectedRequest $current (Split-Path $c.share -Parent)
 $post=Get-V3RoutinePostcommit $c
 $recorded=Get-V3SameSeriesRecordedCas $bound.base $post.binding $c.transition ([string]$c.old.cas_epoch.epoch_id)
 if($recorded.outcome -cne 'COMMITTED' -or
    (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $recorded.path)) -cne
    (Get-V3ReleaseSha256 (Read-V3RoutineSharedBytes $c.share 'cas.returned.json'))){
  throw 'V3_ROUTINE_UNSTARTED_CAS_HOLD'
 }
 $approval=Assert-V3RoutinePriorPhaseSignature $c 'PaperSameSeriesRebind' ([string]$recorded.result.approval_sha256) 'V3_PAPER_SAME_SERIES_REBIND'
 if($approval.artifacts -isnot [pscustomobject] -or
    @($approval.artifacts.PSObject.Properties).Count -ne $c.inventory.Count){
  throw 'V3_ROUTINE_UNSTARTED_INVENTORY_HOLD'
 }
 foreach($path in $c.inventory.Keys){
  $artifact=$approval.artifacts.PSObject.Properties[$path]
  if($null -eq $artifact -or [string]$artifact.Value -cne $c.inventory[$path]){
   throw 'V3_ROUTINE_UNSTARTED_INVENTORY_HOLD'
  }
 }
 $oldRoot=Join-Path (Split-Path $bound.root -Parent) ('V3Paper-INACTIVE-'+([string]$c.transition.previous.repo_sha).Substring(0,12))
 $original=Get-V3RoutineOriginalPredecessor $c.pre $c.transition $oldRoot
 $task=Assert-V3SameSeriesHost $original.context $c.pre -Stopped
 $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName $task.TaskName))
 if((Get-V3ReleaseSha256 $xml) -cne [string]$bound.stop.value.disabled_writer_xml_sha256){
  throw 'V3_ROUTINE_UNSTARTED_STOPPED_TASK_DRIFT_HOLD'
 }
 $hb=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes (Join-Path $State 'v3-paper-single-writer-heartbeat.json'))
 if(-not (Test-V3RoutineCleanStopHeartbeat $hb) -or
    -not (Test-V3PaperHeartbeatBinding $hb $original.plan ([string]$original.plan.repo_sha) ([string]$c.pre.previous_runtime_approval_sha256) $null)){
  throw 'V3_ROUTINE_UNSTARTED_HEARTBEAT_HOLD'
 }
 $channel=Assert-V3SameSeriesParameterContinuity $c.pre $c.transition $bound.root $hb $original.pin
 if($c.pre.PSObject.Properties['position_parameter_channel_binding'] -and
    ([string]$bound.stop.value.position_parameter_head_sha256 -cne [string]$channel.head_sha256 -or
     $bound.stop.value.position_parameter_tail_version -ne $channel.tail_version -or
     [string]$bound.stop.value.position_parameter_tail_sha256 -cne [string]$channel.tail_sha256)){
  throw 'V3_PARAMETER_STOP_CHANNEL_DRIFT_HOLD'
 }
 return [pscustomobject]@{
  original=$original;bound=$bound;post=$post;recorded=$recorded;
  physical_previous=$c.transition.previous;cloud_previous=$c.transition.next;
  parameter_channel=$channel
 }
}

function Assert-V3RoutineLegacyConsumedStop([string]$State,[string]$SuccessorId,$Link) {
 $bound=Read-V3RoutineBoundStopContext $State $SuccessorId
 $c=$bound.context
 $approval=Assert-V3RoutinePriorPhaseSignature $c 'PaperSameSeriesStop' ([string]$bound.stop.value.stop_approval_sha256) 'V3_PAPER_SAME_SERIES_STOP'
 $rr=Read-V3RoutineSharedBytes $c.share 'PaperSameSeriesStop.reader.json' 65536 ([string]$approval.bindings.host_receipt_sha256)
 $rc=Read-V3RoutineSharedBytes $c.share 'PaperSameSeriesStop.reader.cms' 32768
 if([string]$approval.bindings.reader_certificate_sha256 -cne $c.readerpin){throw 'V3_LEGACY_STOP_READER_PIN_HOLD'}
 $reader=Assert-V3RoutineObservationReader $c $rr $rc $c.raw.oldplan $c.transition.previous
 Assert-V3PaperEpochReceipt $reader $c.old.cas_epoch
 Assert-V3RoutineStoppedPredecessorAudit $reader $Link
}
# One-time migration of a disabled predecessor. The live task, fence and
# series select the relevant original STOPs; the explicit signed successor
# relations disambiguate only those records. No CAS is dispatched here.
function Initialize-V3RoutineLegacyStoppedSelection([string]$State,$Writer) {
 $current=Get-V3RoutineCurrentSelection $State
 if($null -ne $current){return $current}
 if([string]$Writer.State -cne 'Disabled' -or $Writer.Settings.Enabled -ne $false -or
    @($Writer.Actions).Count -ne 1 -or @(Get-V3SameSeriesWriterProcesses).Count){throw 'V3_LEGACY_STOP_NATIVE_STATE_HOLD'}
 $actionPin=Get-V3PaperTaskActionSha256 $Writer.Actions[0]
 $fencePin=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Get-V3PaperFencePath))
 $hb=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes (Join-Path $State 'v3-paper-single-writer-heartbeat.json'))
 $series=[string]$hb.series_id
 if($series -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$'){throw 'V3_LEGACY_STOP_SERIES_HOLD'}
 $xmlPin=Get-V3ReleaseSha256 ([Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter')))
 $ids=@(foreach($file in Get-ChildItem -LiteralPath $State -File -Filter 'V3-ONETIME-*.same-series.stop.completed.json'){
  if($file.Name -cnotmatch '^(V3-ONETIME-[a-f0-9]{32})\.same-series\.stop\.completed\.json$'){continue}
  $id=$Matches[1];$r=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $file.FullName)
  if([string]$r.series_id -ceq $series -and [string]$r.previous_fence_sha256 -ceq $fencePin -and
     [string]$r.previous_writer_action_sha256 -ceq $actionPin -and [string]$r.disabled_writer_xml_sha256 -ceq $xmlPin){$id}
 })
 if($ids.Count -eq 0){
  # The task may already be prepared for the successor. Its exact native
  # runtime-spec argument selects the original, not a second directory scan.
  $m=[regex]::Match([string]$Writer.Actions[0].Arguments,' --runtime-spec "C:\\Users\\ADMIN\\Trading\\Staging\\V3Routine-(V3-ONETIME-[a-f0-9]{32})\\runtime-spec[.]json"(?= |$)')
  if(-not $m.Success){throw 'V3_LEGACY_STOP_NO_BOUND_ORIGINAL_HOLD'}
  $bound=Read-V3RoutineBoundStopContext $State $m.Groups[1].Value
  $c=$bound.context
  foreach($phase in @('same-series.restore.attempted','activate.attempted','rollback.attempted')){
   if(Test-Path -LiteralPath ($bound.base+'.'+$phase+'.json')){throw 'V3_LEGACY_PREPARED_EFFECT_UNRESOLVED_HOLD'}
  }
  $post=Get-V3RoutinePostcommit $c
  $recorded=Get-V3SameSeriesRecordedCas $bound.base $post.binding $c.transition ([string]$c.old.cas_epoch.epoch_id)
  if($recorded.outcome -cne 'COMMITTED' -or
     (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $recorded.path)) -cne
     (Get-V3ReleaseSha256 (Read-V3RoutineSharedBytes $c.share 'cas.returned.json'))){throw 'V3_LEGACY_PREPARED_CAS_HOLD'}
  $prepared=Get-V3RoutinePrepared $c $post
  $r=$prepared.receipt
  $latch=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($bound.base+'.same-series.prepare.attempted.json'))
  if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes ($bound.base+'.same-series.prepare.completed.json'))) -cne $prepared.sha -or
     [string]$latch.approval_sha256 -cne [string]$r.preparation_approval_sha256 -or
     [string]$latch.transition_sha256 -cne [string]$r.transition_sha256 -or
     [string]$r.series_id -cne $series -or [string]$r.native_task_action_sha256 -cne $actionPin -or
     [string]$r.disabled_writer_xml_sha256 -cne $xmlPin -or [string]$r.fence_sha256 -cne $fencePin){throw 'V3_LEGACY_PREPARED_ORIGINAL_HOLD'}
  $null=Assert-V3SameSeriesWriterDisabled
  $null=Assert-V3PaperFence ([pscustomobject]@{plan=$post.plan;commit=$c.commit;fence=(Get-V3PaperFencePath)}) @('CLOUD_COMMITTED')
  Publish-V3RoutineCurrentSelection $State (Split-Path $c.share -Parent) $c.share 'handoff.ready.json' -MigrationOnly
  return Get-V3RoutineCurrentSelection $State
 }
 $tip=Get-V3RoutineLegacyStopTip $ids $State {param($successor,$link) Assert-V3RoutineLegacyConsumedStop $State $successor $link}
 $bound=Read-V3RoutineBoundStopContext $State $tip
 $c=$bound.context
 $old=[pscustomobject]@{plan=$c.old;commit=$c.old.repo_sha;fence=(Get-V3PaperFencePath);authorization=$c.oldauth}
 $null=Assert-V3SameSeriesHost $old $c.pre -Stopped
 if([string]$bound.stop.value.disabled_writer_xml_sha256 -cne $xmlPin){throw 'V3_LEGACY_STOP_NATIVE_STATE_HOLD'}
 # Persist before any possible resolver, password prompt or phase dispatch.
 Publish-V3RoutineCurrentSelection $State (Split-Path $c.share -Parent) $c.share 'handoff.ready.json' -MigrationOnly
 return Get-V3RoutineCurrentSelection $State
}

# Resolution intent is part of the personal CMS, not an unsigned switch.
function Assert-V3RoutineResolveOnlyBinding($Bindings,[bool]$ResolveOnly) {
 $field=$Bindings.PSObject.Properties['resolve_only']
 if(($null -eq $field -and $ResolveOnly) -or
    ($null -ne $field -and (-not $ResolveOnly -or $field.Value -isnot [bool] -or -not $field.Value))){
  throw 'V3_REBIND_RESOLVE_SIGNED_INTENT_HOLD'
 }
}
function Assert-V3RoutineReusableDrain($Context,$Plan,$Transition,$Stop,$Latch,$Writer) {
 if($Stop.PSObject.Properties['journal_ack_drained'] -and $Stop.journal_ack_drained -ne $true){throw 'V3_ROUTINE_STOP_REUSE_DRAIN_HOLD'}
 $hb=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes (Join-Path (Split-Path $Context.fence -Parent) 'v3-paper-single-writer-heartbeat.json'))
 if($Latch.PSObject.Properties['live_stop']){
  $anchor=$Latch.live_stop
 }elseif(Test-V3RoutineNoRestartStop $Stop){$anchor=$null}
 else{throw 'V3_ROUTINE_STOP_REUSE_DRAIN_HOLD'}
 $info=Get-ScheduledTaskInfo -TaskPath '\' -TaskName $Writer.TaskName
 Assert-V3PaperStopCompletion $Writer $info $hb $Context.plan $Plan.previous_runtime_approval_sha256 (Split-Path $Context.fence -Parent) $anchor
}

function Get-V3RoutineStoppedPredecessorBinding($Context,$Plan,$Transition,[string]$Id='', [switch]$AllowCommittedDiscovery) {
 $null=Assert-V3SameSeriesHost $Context $Plan -Stopped
 $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'))
 $xmlPin=Get-V3ReleaseSha256 $xml
 $state=Split-Path (Get-V3PaperFencePath) -Parent
 if(-not $Id){
  $current=Get-V3RoutineCurrentSelection $state
  if($null -ne $current){
   $Id=if($null -ne $current.stop_reuse){[string]$current.stop_reuse.release_id}else{[string]$current.release_id}
  }
 }
 if(-not $Id){throw 'V3_CURRENT_OPERATION_MIGRATION_REQUIRED_HOLD'}
 if(Test-Path -LiteralPath ((Get-V3PaperStateBase $Id)+'.cas.returned.json') -PathType Leaf){
  if(-not $AllowCommittedDiscovery -and -not $Transition.PSObject.Properties['committed_predecessor']){throw 'V3_ROUTINE_STOP_REUSE_ORIGINAL_HOLD'}
  $proof=Get-V3RoutineCommittedUnstartedBinding $state $Id -SignedSuccessorPlan $(if(-not $AllowCommittedDiscovery){$Plan})
  $prior=$proof.bound.context.transition
  foreach($key in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
   if([string]$prior.previous.$key -cne [string]$Transition.previous.$key){throw 'V3_ROUTINE_STOP_REUSE_ORIGINAL_HOLD'}
  }
  if([string]$prior.previous_release_packet_sha256 -cne [string]$Transition.previous_release_packet_sha256){throw 'V3_ROUTINE_STOP_REUSE_ORIGINAL_HOLD'}
  $binding=[ordered]@{release_id=$Id}
  foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   $binding[$key]=[string]$proof.recorded.result.$key
  }
  $cloud=[ordered]@{}
  foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){$cloud[$key]=$binding[$key]}
  $cloud.identity=$proof.cloud_previous
  if($Transition.PSObject.Properties['committed_predecessor']){
   foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
    if([string]$Transition.committed_predecessor.$key -cne $cloud[$key]){throw 'V3_ROUTINE_STOP_REUSE_ORIGINAL_HOLD'}
   }
   foreach($key in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
    if([string]$Transition.committed_predecessor.identity.$key -cne [string]$cloud.identity.$key){throw 'V3_ROUTINE_STOP_REUSE_ORIGINAL_HOLD'}
   }
  }else{Set-V3RoutineField $Transition 'committed_predecessor' ([pscustomobject]$cloud)}
  return [pscustomobject]$binding
 }
 $stopFiles=Get-Item -LiteralPath (Join-Path $state ($Id+'.same-series.stop.completed.json')) -ErrorAction Stop
 $candidates=@(foreach($item in $stopFiles){
  if($item.Name -cnotmatch '^(V3-ONETIME-[a-f0-9]{32})\.same-series\.stop\.completed\.json$'){continue}
  $oldId=$Matches[1]
  if($Id -and $oldId -cne $Id){continue}
  $base=Get-V3PaperStateBase $oldId
  $raw=Read-V3ReleaseLocalBytes $item.FullName
  $stop=Read-V3ReleaseJson -ObjectScopedKeys $raw
  if([string]$stop.kind -cne 'V3_SAME_SERIES_STOP_ORIGINALHOST_V1' -or
     [string]$stop.release_id -cne $oldId -or [string]$stop.series_id -cne [string]$Transition.series_id -or
     [string]$stop.state -cne 'DISABLED_NO_WRITER_PROCESS' -or
     $stop.cloud_cas_performed -ne $false -or $stop.writer_started -ne $false -or $stop.real_money_actions -ne $false -or
     [string]$stop.previous_fence_sha256 -cne [string]$Plan.previous_fence_sha256 -or
     [string]$stop.previous_writer_action_sha256 -cne [string]$Plan.previous_writer_action_sha256 -or
     [string]$stop.disabled_writer_xml_sha256 -cne $xmlPin -or
     -not (Test-Path -LiteralPath ($base+'.cas.attempted.json') -PathType Leaf)){continue}
  if(@('cas.returned','same-series.restore.attempted','same-series.prepare.attempted','activate.attempted','rollback.attempted') |
     Where-Object {Test-Path -LiteralPath ($base+'.'+$_.ToString()+'.json')}){continue}
  $attempt=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($base+'.cas.attempted.json'))
  if(-not (Test-V3RoutineNoRestartStop $stop)){
   $bound=Read-V3RoutineBoundStopContext $state $oldId
   $prior=Assert-V3RoutinePriorPhaseSignature $bound.context 'PaperSameSeriesRebind' ([string]$attempt.approval_sha256) 'V3_PAPER_SAME_SERIES_REBIND' -AllowResolutionOnly
   Assert-V3RoutineResolveOnlyBinding $prior.bindings ([bool]($attempt.PSObject.Properties['resolve_only'] -and $attempt.resolve_only -eq $true))
   if(([string]$prior.scope -ceq 'V3_PAPER_SAME_SERIES_REBIND_RESOLVE') -ne [bool]($attempt.PSObject.Properties['resolve_only'] -and $attempt.resolve_only -eq $true)){throw 'V3_REBIND_RESOLVE_SIGNED_INTENT_HOLD'}
   if((Get-V3SameSeriesRecordedCas $base $attempt $bound.context.transition ([string]$bound.context.old.cas_epoch.epoch_id)).outcome -cne 'NOT_EXECUTED'){continue}
   $originalContext=[pscustomobject]@{plan=$bound.context.old;commit=$bound.context.old.repo_sha;fence=(Get-V3PaperFencePath);authorization=$bound.context.oldauth}
   $originalWriter=Assert-V3SameSeriesHost $originalContext $bound.context.pre -Stopped
   Assert-V3RoutineReusableDrain $originalContext $bound.context.pre $bound.context.transition $bound.stop.value $bound.latch $originalWriter
  }
  if([string]$attempt.state -cne 'DISPATCH_UNKNOWN' -or
     [string]$attempt.stop_receipt_sha256 -cne (Get-V3ReleaseSha256 $raw) -or
     [string]$attempt.transition_sha256 -cne [string]$stop.transition_sha256 -or
     [string]$attempt.release_packet_sha256 -cne [string]$stop.release_packet_sha256){continue}
  $share=Get-V3RoutineHandoffDirectory 'MiniPC' $oldId
  $transitionBytes=Read-V3RoutineSharedBytes $share 'transition.bin' 16384 ([string]$attempt.transition_sha256)
  $priorTransition=Read-V3ReleaseJson -ObjectScopedKeys $transitionBytes
  if([string]$priorTransition.series_id -cne [string]$Transition.series_id -or
     [string]$priorTransition.previous_release_packet_sha256 -cne [string]$Transition.previous_release_packet_sha256){continue}
  $identityMatches=$true
  foreach($key in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
   if([string]$priorTransition.previous.$key -cne [string]$Transition.previous.$key){$identityMatches=$false}
  }
  if(-not $identityMatches){continue}
  $binding=[ordered]@{release_id=$oldId}
  foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   if([string]$attempt.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_STOP_REUSE_PIN_HOLD'}
   $binding[$key]=[string]$attempt.$key
  }
  [pscustomobject]$binding
 })
 if($candidates.Count -ne 1){throw 'V3_ROUTINE_STOP_REUSE_ORIGINAL_HOLD'}
 return $candidates[0]
}

function Assert-V3RoutineStoppedPredecessorAudit($Reader,$Binding,[string]$Outcome='NOT_EXECUTED') {
 $field=$Reader.PSObject.Properties['rebind_resolution']
 if($null -eq $field -or [string]$field.Value.outcome -cne $Outcome){
  throw 'V3_ROUTINE_STOP_REUSE_AUDIT_HOLD'
 }
 foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
  if([string]$field.Value.$key -cne [string]$Binding.$key){throw 'V3_ROUTINE_STOP_REUSE_AUDIT_HOLD'}
 }
}

function Get-V3RoutinePretransitionCloudReader($Original,[byte[]]$OldPlan,[byte[]]$OldSpec,[byte[]]$OldApproval,$Transition,[string]$Commit,[string]$Id,[int]$Wait,$StopReuse) {
 if($null -ne $StopReuse){
  $base=Get-V3PaperStateBase ([string]$StopReuse.release_id)
  $priorShare=Get-V3RoutineHandoffDirectory 'MiniPC' ([string]$StopReuse.release_id)
  $prior=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $priorShare 'transition.bin' 16384 ([string]$StopReuse.transition_sha256))
  if((Get-V3SameSeriesRecordedCas $base $StopReuse $prior ([string]$Original.plan.cas_epoch.epoch_id)).outcome -cne $(if($Transition.PSObject.Properties['committed_predecessor']){'COMMITTED'}else{'NOT_EXECUTED'})){
   throw 'V3_CURRENT_OPERATION_REQUIRES_LOCKED_CAS_RESOLUTION'
  }
 }
 $share=Get-V3RoutineHandoffDirectory 'MiniPC' $Id
 $prep=$share+'-READONLY-PREPARATION'
 $existing=Test-Path -LiteralPath $prep -PathType Container
 if($existing){
  $current=Get-V3RoutineCurrentSelection (Split-Path (Get-V3PaperStateBase $Id) -Parent)
  if($null -eq $current -or [string]$current.release_id -cne $Id -or
     [string]$current.release_commit -cne $Commit -or [string]$current.request_leaf -cne 'preparation.request.json' -or
     (Test-Path -LiteralPath (Join-Path $prep 'preparation.completed.json'))){throw 'V3_ROUTINE_PREPARATION_HANDOFF_REPLAY_HOLD'}
  $priorRequest=Read-V3RoutineSelectedRequest $current (Split-Path $share -Parent)
 }else{[void](New-Item -ItemType Directory -Path $prep -ErrorAction Stop)}
 $raw=[ordered]@{plan=$OldPlan;spec=$OldSpec;approval=$OldApproval;
  cms=(Read-V3SameSeriesTradingBytes $Original.plan.runtime_bootstrap.approval_cms 32768);admission=$Original.admission}
 $pins=[ordered]@{}
 foreach($key in $raw.Keys){
  $pins[$key]=Get-V3ReleaseSha256 $raw[$key]
  if($existing){
   if([string]$priorRequest.files.$key -cne $pins[$key]){throw 'V3_CURRENT_OPERATION_PREPARATION_BINDING_HOLD'}
   $null=Read-V3RoutineSharedBytes $prep ($key+'.bin') 65536 $pins[$key]
  }else{Write-V3RoutineNewBytes (Join-Path $prep ($key+'.bin')) $raw[$key]}
 }
 $request=@{release_id=$Id;release_commit=$Commit;series_id=[string]$Transition.series_id;previous=$Transition.previous;files=$pins}
 if($StopReuse){$request.stop_reuse=$StopReuse}
 if($existing){
  if([string]$priorRequest.series_id -cne [string]$request.series_id -or
     (($null -eq $current.stop_reuse) -ne ($null -eq $StopReuse))){throw 'V3_CURRENT_OPERATION_PREPARATION_BINDING_HOLD'}
  foreach($field in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
   if([string]$priorRequest.previous.$field -cne [string]$Transition.previous.$field){throw 'V3_CURRENT_OPERATION_PREPARATION_BINDING_HOLD'}
  }
  if($null -ne $StopReuse){
   foreach($field in @('release_id','transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
    if([string]$current.stop_reuse.$field -cne [string]$StopReuse.$field){throw 'V3_CURRENT_OPERATION_STOP_LINK_HOLD'}
   }
  }
 }else{Write-V3RoutineNewBytes (Join-Path $prep 'preparation.request.json') (ConvertTo-V3RoutineBytes $request)}
 Write-Host 'MINIPC: Vorgaenger-Cloud-Lesung angefordert. Jetzt den Notebook-Operator starten.'
 $marker=Wait-V3RoutineMarker $prep 'reader.ready.json' $Wait
 if([string]$marker.release_id -cne $Id -or [string]$marker.status -cne 'CURRENT_SIGNED_CLOUD_IDENTITY'){throw 'V3_ROUTINE_PREPARATION_CURRENT_READER_PENDING'}
 $rr=Read-V3RoutineSharedBytes $prep 'reader.json' 4096 ([string]$marker.reader_sha256)
 $rc=Read-V3RoutineSharedBytes $prep 'reader.cms' 32768 ([string]$marker.cms_sha256)
 $ctx=[pscustomobject]@{id=$Id;series=[string]$Transition.series_id;readerpin=[string]$Original.auth.claims.bindings.reader_certificate_sha256}
 $receipt=Assert-V3RoutineObservationReader $ctx $rr $rc $OldPlan (Get-V3RoutineCloudPrevious $Transition)
 Assert-V3RoutineCommittedReader $receipt $Transition
 return [pscustomobject]@{raw=$rr;cms=$rc;receipt=$receipt}
}
# General failed-predecessor ORIGINAL observation only, independent of failure
# taxonomy. Never admits a recovery plan, bypasses a gate or restarts a task.
function Assert-V3RoutineFailedObservationIdentity($Hb,$Transition,$Plan,[datetimeoffset]$LastRun,[datetimeoffset]$Now) {
 $identityPlan=[pscustomobject]@{series_id=$Transition.series_id;bundle_sha256=$Transition.previous.bundle_sha256;
  strategy_sha256=$Transition.previous.strategy_sha256}
 if(-not (Test-V3PaperHeartbeatBinding $Hb $identityPlan ([string]$Transition.previous.repo_sha) ([string]$Plan.previous_runtime_approval_sha256) $null)){
  throw 'V3_ROUTINE_FAILED_ORIGINAL_HEARTBEAT_IDENTITY_HOLD'
 }
 $at=Convert-V3SameSeriesFailureUtc $Hb.checked_at_utc
 if($at -lt $LastRun -or $at -gt $Now){throw 'V3_ROUTINE_FAILED_ORIGINAL_HEARTBEAT_CHRONOLOGY_HOLD'}
 return $at
}
function Write-V3RoutineOriginalObservationBytes([string]$Path,[byte[]]$Raw) {
 if(Test-Path -LiteralPath $Path){
  if((Get-V3ReleaseSha256 (Read-V3SameSeriesTradingBytes $Path 65536)) -cne (Get-V3ReleaseSha256 $Raw)){
   throw 'V3_ROUTINE_FAILED_ORIGINAL_EVIDENCE_DRIFT_HOLD'
  }
 }else{Write-V3RoutineNewBytes $Path $Raw}
}
function Test-V3RoutineNoRestartStop($Stop) {
 # Both reasons require their own exact signed plan at the native boundary.
 $failed=$Stop.PSObject.Properties['failed_writer_no_restart']
 $clean=$Stop.PSObject.Properties['stopped_writer_no_restart']
 foreach($flag in @($failed,$clean)){if($null -ne $flag -and $flag.Value -isnot [bool]){throw 'V3_ROUTINE_STOP_REASON_BINDING_HOLD'}}
 if($null -ne $failed -and $failed.Value -and $null -ne $clean -and $clean.Value){throw 'V3_ROUTINE_STOP_REASON_BINDING_HOLD'}
 return (($null -ne $failed -and $failed.Value) -or ($null -ne $clean -and $clean.Value))
}
function Test-V3RoutineCleanStopHeartbeat($Heartbeat) {
 return ([string]$Heartbeat.status -ceq 'STOPPED_BY_OPERATOR' -and
  [string]$Heartbeat.cycle_status -ceq 'ROUTINE_STOP_JOURNAL_ACK_DRAINED' -and $Heartbeat.operating_level -eq 0)
}
# SCHED_S_TASK_TERMINATED (0x00041306) is compatible with a completed
# cooperative drain, but is never evidence of a drain by itself.
function Test-V3PaperCleanStopResult($Info,$Heartbeat) {
 return ($null -ne $Info -and $null -ne $Heartbeat -and $Info.LastTaskResult -in @(0,267014) -and
  (Test-V3RoutineCleanStopHeartbeat $Heartbeat))
}
function Get-V3RoutineObservedWriterState($Task,$Info,$Heartbeat,[int]$WorkerCount) {
 if($Task.State -ceq 'Running' -and $Task.Settings.Enabled -eq $true -and $WorkerCount -gt 0){return 'RUNNING'}
 if($WorkerCount -ne 0){throw 'V3_ROUTINE_WRITER_PROCESS_STATE_HOLD'}
 if($Task.State -ceq 'Disabled' -and $Task.Settings.Enabled -eq $false){return 'TRANSITION_STOPPED'}
 if($Task.State -cne 'Ready' -or $Task.Settings.Enabled -ne $true){throw 'V3_ROUTINE_WRITER_TASK_STATE_HOLD'}
 if(Test-V3PaperCleanStopResult $Info $Heartbeat){return 'STOPPED'}
 if($Info.LastTaskResult -gt 0 -and [string]$Heartbeat.status -ceq 'HOLD' -and
    $Heartbeat.operating_level -eq 4 -and [string]$Heartbeat.cycle_status -cmatch '^HOLD_'){return 'FAILED'}
 throw 'V3_ROUTINE_WRITER_TERMINAL_STATE_UNPROVEN_HOLD'
}
function Get-V3RoutineFailedPredecessorObservation($Original,$Plan,$Transition,[string]$Root,[string]$Commit,[switch]$Stopped,[switch]$CleanStop) {
 # Original auth and exact previous plan/spec/packet are already verified by
 # Get-V3RoutineOriginalPredecessor. Still require the real absent native owner.
 $writer=Assert-V3SameSeriesHost $Original.context $Plan -AlreadyFailed:(-not $Stopped) -Stopped:$Stopped
 $info=Get-ScheduledTaskInfo -TaskPath '\' -TaskName $writer.TaskName -ErrorAction Stop
 if($writer.State -cne $(if($Stopped){'Disabled'}else{'Ready'}) -or $writer.Settings.Enabled -ne (-not $Stopped) -or
    (($CleanStop -and $info.LastTaskResult -notin @(0,267014)) -or (-not $CleanStop -and $info.LastTaskResult -eq 0)) -or @(Get-V3SameSeriesWriterProcesses).Count){
  throw 'V3_ROUTINE_FAILED_ORIGINAL_NOT_ABSENT_HOLD'
 }
 $lastRun=([datetimeoffset]$info.LastRunTime).ToUniversalTime()
 $now=[datetimeoffset]::UtcNow
 $hbRaw=Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json'
 $hb=Read-V3ReleaseJson -ObjectScopedKeys $hbRaw
 $at=Assert-V3RoutineFailedObservationIdentity $hb $Transition $Plan $lastRun $now
 if($CleanStop){
  if(-not (Test-V3PaperCleanStopResult $info $hb) -or
     (Test-Path -LiteralPath (Join-Path 'C:\Users\ADMIN\Trading\State' ('v3-paper-routine-stop-'+[int]$hb.pid+'.json')))){throw 'V3_ROUTINE_CLEAN_STOP_ORIGINAL_HEARTBEAT_HOLD'}
 }elseif([string]$hb.status -cne 'HOLD' -or $hb.operating_level -ne 4 -or [string]$hb.cycle_status -cnotmatch '^HOLD_'){
  throw 'V3_ORIGINAL_BOUND_FAILED_TERMINAL_HEARTBEAT_REQUIRED'
 }
 $hbPin=Get-V3ReleaseSha256 $hbRaw
 $errorPath='C:\Users\ADMIN\Trading\State\v3-paper-originalhost-readback-error.json'
 $errRaw=$null;$errorPin=$null;$errorStatus='NO_ERROR_RECORD_PRESENT';$correlated=$false
 if(Test-Path -LiteralPath $errorPath -PathType Leaf){
  $errRaw=Read-V3ReleaseLocalBytes $errorPath
  $err=Read-V3ReleaseJson -ObjectScopedKeys $errRaw
  $errorPin=Get-V3ReleaseSha256 $errRaw
  $errorStatus='ORIGINAL_ERROR_NOT_CURRENTLY_CORRELATED'
  if([string]$err.kind -ceq 'V3_ORIGINALHOST_LOCAL_ERROR_V2' -and
     [string]$err.series_id -ceq [string]$Hb.series_id -and
     [string]$err.runtime_bundle_sha256 -ceq [string]$Hb.runtime_bundle_sha256 -and
     [string]$err.runtime_approval_sha256 -ceq [string]$Hb.runtime_approval_sha256 -and
     [int]$err.pid -eq [int]$Hb.pid){
   $errorAt=Convert-V3SameSeriesFailureUtc $err.checked_at_utc
   if($errorAt -ge $lastRun -and $errorAt -ge $at -and $errorAt -le $now -and ($errorAt-$at).TotalSeconds -le 5){
    $correlated=$true;$errorStatus='CURRENT_ORIGINAL_IDENTITY_AND_CHRONOLOGY'
    $pinField=$err.PSObject.Properties['terminal_heartbeat_sha256']
    if($null -ne $pinField){
     if([string]$pinField.Value -cne $hbPin){throw 'V3_ROUTINE_FAILED_ORIGINAL_TERMINAL_HEARTBEAT_PIN_HOLD'}
     $errorStatus='CURRENT_ORIGINAL_EXACT_HEARTBEAT_BOUND'
    }
   }
  }
 }
 if($CleanStop -and $correlated){throw 'V3_ROUTINE_CLEAN_STOP_CORRELATED_ERROR_HOLD'}
 # Reconfirm absence and original bytes after capture. Do not equate historical
 # HOLD evidence with current healthy operation or infer a missing error record.
 $null=Assert-V3SameSeriesHost $Original.context $Plan -AlreadyFailed:(-not $Stopped) -Stopped:$Stopped
 $again=Get-ScheduledTaskInfo -TaskPath '\' -TaskName $writer.TaskName -ErrorAction Stop
 if([long]$again.LastTaskResult -ne [long]$info.LastTaskResult -or
    ([datetimeoffset]$again.LastRunTime).ToUniversalTime() -ne $lastRun -or
    (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json')) -cne $hbPin -or
    ($null -ne $errRaw -and (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $errorPath)) -cne $errorPin)){
  throw 'V3_ROUTINE_FAILED_ORIGINAL_OBSERVATION_DRIFT_HOLD'
 }
 $directory=Join-Path (Split-Path $Root -Parent) ('V3R7-NACHWEISE-'+$Commit.Substring(0,12))
 [void](New-Item -ItemType Directory -Path $directory -Force -ErrorAction Stop)
 $hbPath=Join-Path $directory ('failed-predecessor-heartbeat-'+$hbPin+'.json')
 Write-V3RoutineOriginalObservationBytes $hbPath $hbRaw
 $errPath=$null
 if($null -ne $errRaw){
  $errPath=Join-Path $directory ('failed-predecessor-error-'+$errorPin+'.json')
  Write-V3RoutineOriginalObservationBytes $errPath $errRaw
 }
 $observation=[ordered]@{
  kind='V3_ROUTINE_FAILED_PREDECESSOR_ORIGINAL_OBSERVATION_V1'
  status=if($CleanStop){'STOPPED_PREDECESSOR_ORIGINALS_READY_NOT_AUTHORIZED'}else{'FAILED_PREDECESSOR_ORIGINALS_READY_NOT_AUTHORIZED'}
  proposed_release_commit=$Commit;series_id=[string]$Transition.series_id
  previous=$Transition.previous;previous_release_packet_sha256=[string]$Transition.previous_release_packet_sha256
  previous_plan_sha256=[string]$Plan.previous_plan_sha256
  previous_runtime_spec_sha256=[string]$Plan.previous_runtime_spec_sha256
  previous_runtime_approval_sha256=[string]$Plan.previous_runtime_approval_sha256
  previous_admission_sha256=[string]$Plan.previous_admission_sha256
  previous_fence_sha256=[string]$Plan.previous_fence_sha256
  previous_writer_action_sha256=[string]$Plan.previous_writer_action_sha256
  task_state=[string]$writer.State;task_enabled=[bool]$writer.Settings.Enabled;native_writer_absent=$true
  last_task_result=[long]$info.LastTaskResult;last_run_utc=$lastRun.ToString('o')
  last_heartbeat_status=[string]$hb.status;heartbeat_at_utc=$at.ToString('o')
  heartbeat_sha256=$hbPin;heartbeat_path=$hbPath
  error_sha256=$errorPin;error_path=$errPath;error_correlation_status=$errorStatus
  current_error_correlated=$correlated;observed_at_utc=$now.ToString('o')
  recovery_authorized=$false;production_mutated=$false;real_money_actions=$false
 }
 $raw=ConvertTo-V3RoutineBytes $observation
 $pin=Get-V3ReleaseSha256 $raw
 $path=Join-Path $directory ('failed-predecessor-observation-'+$pin+'.json')
 Write-V3RoutineOriginalObservationBytes $path $raw
 return [pscustomobject]@{kind=$observation.kind;status=$observation.status;observation_path=$path;observation_sha256=$pin;
  previous_runtime=$Transition.previous;error_correlation_status=$errorStatus;
  recovery_authorized=$false;production_mutated=$false;real_money_actions=$false}
}

# Dot-source this loader in the consumer's scope. The chosen package path
# supplies the commands even when Resume imported another revision earlier.
function Import-V3RoutinePackageModules([string]$Root) {
 Microsoft.PowerShell.Core\Import-Module -Name (Join-Path $Root 'tools/v3-one-time-originalhost-release.psm1') -Force -Scope Local -ErrorAction Stop
 Microsoft.PowerShell.Core\Import-Module -Name (Join-Path $Root 'tools/v3-one-time-release-authorization.psm1') -Force -Scope Local -ErrorAction Stop
}

function Initialize-V3RoutineReleasePreparation([string]$Root,[string]$Commit,[string]$Id='', [int]$Wait=1800) {
 Assert-V3PaperOriginalHost 'PaperSameSeriesRebind' $Root $Commit
 . Import-V3RoutinePackageModules $Root
 $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
 if($task.State -cnotin @('Running','Ready','Disabled') -or @($task.Actions).Count -ne 1){throw 'V3_ROUTINE_PREPARATION_SUPPORTED_PREDECESSOR_REQUIRED'}
 $oldRoot=[string]$task.Actions[0].WorkingDirectory
 if($oldRoot -cnotmatch '^C:\\Users\\ADMIN\\Trading\\Staging\\V3Paper-INACTIVE-[a-f0-9]{12}$'){throw 'V3_ROUTINE_PREPARATION_PRIOR_STAGE_HOLD'}
 $inputs=Get-V3PaperRoutineTaskInputs $task $oldRoot ([string]$task.State)
 $specRaw=Read-V3SameSeriesTradingBytes $inputs['runtime-spec']
 $spec=Read-V3ReleaseJson -ObjectScopedKeys $specRaw
 $oldRaw=Read-V3SameSeriesTradingBytes $spec.paper_plan
 $old=Read-V3ReleaseJson -ObjectScopedKeys $oldRaw
 $approval=Read-V3SameSeriesTradingBytes $inputs['approval-json']
 $prior=Read-V3SameSeriesTradingBytes $spec.release_packet
 $packet=Read-V3ReleaseJson -ObjectScopedKeys $prior
 $previous=$packet.same_series_runtime_transition.next
 if([string]$old.repo_sha -cne $inputs['expected-source-sha'] -or
    [string]$old.repo_sha -cne [string]$previous.repo_sha -or
    $oldRoot -cne ('C:\Users\ADMIN\Trading\Staging\V3Paper-INACTIVE-'+([string]$old.repo_sha).Substring(0,12)) -or
    [string]$old.runtime_bootstrap.approval_json -cne $inputs['approval-json'] -or
    [string]$old.runtime_bootstrap.approval_cms -cne $inputs['approval-cms'] -or
    [string]$old.runtime_bootstrap.admission_json -cne $inputs['admission-json']){throw 'V3_ROUTINE_PREPARATION_PRIOR_TASK_BINDING_HOLD'}
 $transition=[pscustomobject]@{series_id=[string]$old.series_id;previous=$previous;previous_release_packet_sha256=(Get-V3ReleaseSha256 $prior)}
 $plan=[ordered]@{kind='V3_PAPER_SAME_SERIES_TRANSITION_PLAN_V1';repo_sha=$Commit;series_id=[string]$old.series_id;cloud_install_required=$false;
  historical_cas_commit=[string]$old.same_series_runtime_transition_binding.historical_cas_commit;
  previous_plan_path=[string]$spec.paper_plan;previous_plan_sha256=(Get-V3ReleaseSha256 $oldRaw);
  previous_runtime_spec_path=$inputs['runtime-spec'];previous_runtime_spec_sha256=(Get-V3ReleaseSha256 $specRaw);
  previous_runtime_approval_sha256=(Get-V3ReleaseSha256 $approval);previous_admission_sha256=$inputs['admission-sha256'];
  previous_fence_sha256=(Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Get-V3PaperFencePath)));
  previous_writer_action_sha256=(Get-V3PaperTaskActionSha256 $task.Actions[0])}
 $p=[pscustomobject]$plan
 $original=Get-V3RoutineOriginalPredecessor $p $transition $oldRoot
 $parameterDir=Get-V3PaperParameterDirectory $original.context
 if([IO.Directory]::Exists($parameterDir)){
  $plan['position_parameter_channel_binding']=Get-V3PaperParameterIdentity $original.context
 }
 $taskInfo=Get-ScheduledTaskInfo -TaskPath '\' -TaskName $task.TaskName -ErrorAction Stop
 $observedHb=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json')
 $writerState=Get-V3RoutineObservedWriterState $task $taskInfo $observedHb (@(Get-V3SameSeriesWriterProcesses).Count)
 $stopped=$writerState -ceq 'TRANSITION_STOPPED'
 $idle=$writerState -cin @('STOPPED','FAILED','TRANSITION_STOPPED')
 $cleanStop=($writerState -ceq 'STOPPED' -or ($stopped -and (Test-V3PaperCleanStopResult $taskInfo $observedHb)))
 $stopReuse=if($stopped){Get-V3RoutineStoppedPredecessorBinding $original.context $p $transition -AllowCommittedDiscovery}
 if($stopped -and -not $Id){throw 'V3_ROUTINE_STOP_REUSE_NEW_OPERATION_REQUIRED'}
 if($idle -and -not $Id){
  return Get-V3RoutineFailedPredecessorObservation $original $p $transition $Root $Commit -CleanStop:$cleanStop
 }
 $cloud=$null
 if($Id){$cloud=Get-V3RoutinePretransitionCloudReader $original $oldRaw $specRaw $approval $transition $Commit $Id $Wait $stopReuse}
 if($stopped){
  Assert-V3RoutineStoppedPredecessorAudit $cloud.receipt $stopReuse $(if($transition.PSObject.Properties['committed_predecessor']){'COMMITTED'}else{'NOT_EXECUTED'})
  $plan['previous_stop_reuse']=$stopReuse
 }
 if($idle){
  $captured=Get-V3RoutineFailedPredecessorObservation $original $p $transition $Root $Commit -Stopped:$stopped -CleanStop:$cleanStop
  $obsRaw=Read-V3SameSeriesTradingBytes $captured.observation_path 16384
  if((Get-V3ReleaseSha256 $obsRaw) -cne [string]$captured.observation_sha256){throw 'V3_ORIGINAL_BOUND_FAILED_CAPTURE_DRIFT_HOLD'}
  $obs=Read-V3ReleaseJson -ObjectScopedKeys $obsRaw
  if([string]$obs.last_heartbeat_status -cne $(if($cleanStop){'STOPPED_BY_OPERATOR'}else{'HOLD'})){throw 'V3_ORIGINAL_BOUND_TERMINAL_HEARTBEAT_REQUIRED'}
  $heartbeatBytes=Read-V3SameSeriesTradingBytes $obs.heartbeat_path 16384
  if((Get-V3ReleaseSha256 $heartbeatBytes) -cne [string]$obs.heartbeat_sha256){throw 'V3_ORIGINAL_BOUND_FAILED_CAPTURE_HEARTBEAT_HOLD'}
  $err64=$null
  if($null -ne $obs.error_sha256){
   $errRaw=Read-V3SameSeriesTradingBytes $obs.error_path 16384
   if((Get-V3ReleaseSha256 $errRaw) -cne [string]$obs.error_sha256){throw 'V3_ORIGINAL_BOUND_FAILED_CAPTURE_ERROR_HOLD'}
   $err64=[Convert]::ToBase64String($errRaw)
  }
  $failure=[pscustomobject][ordered]@{
   kind=if($cleanStop){'V3_ORIGINAL_BOUND_STOPPED_PREDECESSOR_V1'}else{'V3_ORIGINAL_BOUND_FAILED_PREDECESSOR_V1'};heartbeat_sha256=[string]$obs.heartbeat_sha256;
   readback_error_sha256=$obs.error_sha256;last_run_utc=[string]$obs.last_run_utc;
   last_task_result=[long]$obs.last_task_result;observation_sha256=[string]$captured.observation_sha256}
  Assert-V3OriginalBoundFailurePlan $failure
  $plan['previous_failed_writer']=$failure
  $now=[datetimeoffset]::Parse([string]$obs.observed_at_utc)
  $nativeObservation=[ordered]@{kind='V3_ROUTINE_CURRENT_NATIVE_PRETRANSITION_READBACK_V1';computer_name='MINI-PC';
   proposed_release_commit=$Commit;series_id=[string]$old.series_id;observed_active_runtime=$previous;
   prior_signed_packet_sha256=$transition.previous_release_packet_sha256;previous_plan_sha256=$plan.previous_plan_sha256;
   previous_runtime_approval_sha256=$plan.previous_runtime_approval_sha256;previous_fence_sha256=$plan.previous_fence_sha256;
   previous_writer_action_sha256=$plan.previous_writer_action_sha256;heartbeat_sha256=[string]$obs.heartbeat_sha256;
   writer_pid=0;writer_state=[string]$task.State;heartbeat_at_utc=[string]$obs.heartbeat_at_utc;
   observed_at_utc=$now.ToString('o');production_mutated=$false;real_money_actions=$false;
   physical_stop_or_restore_reperformed=$false;independent_transition_witness_completed=$false;
   failed_predecessor_recovery=$failure;failed_observation_original_b64=[Convert]::ToBase64String($obsRaw);
   failed_heartbeat_original_b64=[Convert]::ToBase64String($heartbeatBytes);failed_error_original_b64=$err64}
  if($stopped){$nativeObservation['previous_stop_reuse']=$stopReuse}
  if($transition.PSObject.Properties['committed_predecessor']){$nativeObservation['committed_predecessor']=$transition.committed_predecessor}
 }else{
 # Actual current native read-only observation, not a physical STOP/restore
 # test or the independent WORK review needed by the six-proof validator.
 $heartbeatBytes=Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json'
 $heartbeat=Read-V3ReleaseJson -ObjectScopedKeys $heartbeatBytes
 $writer=Assert-V3SameSeriesHost $original.context $p -Heartbeat $heartbeat
 $now=[datetimeoffset]::UtcNow
 $nativeObservation=[ordered]@{kind='V3_ROUTINE_CURRENT_NATIVE_PRETRANSITION_READBACK_V1';computer_name='MINI-PC';
  proposed_release_commit=$Commit;series_id=[string]$old.series_id;observed_active_runtime=$previous;
  prior_signed_packet_sha256=$transition.previous_release_packet_sha256;previous_plan_sha256=$plan.previous_plan_sha256;
  previous_runtime_approval_sha256=$plan.previous_runtime_approval_sha256;previous_fence_sha256=$plan.previous_fence_sha256;
  previous_writer_action_sha256=$plan.previous_writer_action_sha256;heartbeat_sha256=(Get-V3ReleaseSha256 $heartbeatBytes);
  writer_pid=[int]$heartbeat.pid;writer_state=[string]$writer.State;heartbeat_at_utc=[string]$heartbeat.checked_at_utc;
  observed_at_utc=$now.ToString('o');production_mutated=$false;real_money_actions=$false;
  physical_stop_or_restore_reperformed=$false;independent_transition_witness_completed=$false}
 }
 $previousId=[string]$original.auth.claims.release_id
 $priorPrePath=Join-Path ('C:\Users\ADMIN\Trading\Staging\V3Routine-'+$previousId) 'precommit.json'
 $priorPre=Read-V3PaperPinnedJson $priorPrePath $original.auth.claims.bindings.same_series_precommit_plan_sha256
 foreach($key in @('reader_definition_sha256','rebind_definition_sha256','python_executable_sha256')){
  if([string]$priorPre.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_PREPARATION_PRIOR_DEFINITION_PIN_HOLD'}
  $plan[$key]=[string]$priorPre.$key
 }
 $py='C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe'
 if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $py 104857600)) -cne $plan.python_executable_sha256){throw 'V3_ROUTINE_PREPARATION_INTERPRETER_HOLD'}
 $directory=Join-Path (Split-Path $Root -Parent) ('V3R7-NACHWEISE-'+$Commit.Substring(0,12))
 [void](New-Item -ItemType Directory -Path $directory -Force -ErrorAction Stop)
 $observationBytes=ConvertTo-V3RoutineBytes $nativeObservation
 $observationPin=Get-V3ReleaseSha256 $observationBytes
 $observationPath=Join-Path $directory ('native-pretransition-'+$observationPin+'.json')
 if(-not (Test-Path -LiteralPath $observationPath)){Write-V3RoutineNewBytes $observationPath $observationBytes}
 if($null -ne $cloud){
  $readerPin=Get-V3ReleaseSha256 $cloud.raw
  $cmsPin=Get-V3ReleaseSha256 $cloud.cms
  Write-V3RoutineNewBytes (Join-Path $directory ('cloud-pretransition-'+$readerPin+'.json')) $cloud.raw
  Write-V3RoutineNewBytes (Join-Path $directory ('cloud-pretransition-'+$cmsPin+'.cms')) $cloud.cms
  $combined=ConvertTo-V3RoutineBytes ([ordered]@{kind='V3_ROUTINE_CURRENT_PRETRANSITION_OBSERVATIONS_V1';
   release_id=$Id;release_commit=$Commit;native_observation_sha256=$observationPin;
   native_observation_path=$observationPath;independent_cloud_reader_sha256=$readerPin;independent_cloud_cms_sha256=$cmsPin;
   independent_cloud_reader_verified=$true;host_observed_at_utc=$now.ToString('o');
   cloud_observed_at_utc=[string]$cloud.receipt.observed_at_utc;current_readonly_identity_verified=$true;
   independent_transition_witness_completed=$false;production_mutated=$false;real_money_actions=$false})
  $combinedPin=Get-V3ReleaseSha256 $combined
  $combinedPath=Join-Path $directory ('current-pretransition-'+$combinedPin+'.json')
  Write-V3RoutineNewBytes $combinedPath $combined
 }
 $identityPath=Join-Path $directory 'runtime-identity.json'
 if(-not (Test-Path -LiteralPath $identityPath -PathType Leaf)){
  Write-Host 'MINIPC: native inaktive Runtime-Identitaet'
  $identityProgram=@'
import sys,runpy
root=sys.argv[1]
sys.path.insert(0,root)
sys.argv=["v3_paper_minipc_native_launcher_v1"]+sys.argv[2:]
runpy.run_module("paper_evaluator.v3_paper_minipc_native_launcher_v1",run_name="__main__")
'@
  $wire=@($identityProgram | & $py -I -B - $Root --runtime-identity-readonly --expected-source-sha $Commit --proposed-v3-series $old.series_id)
  if($LASTEXITCODE -ne 0 -or $wire.Count -ne 1){throw 'V3_ROUTINE_PREPARATION_NATIVE_IDENTITY_HOLD'}
  [void](New-Item -ItemType Directory -Path $directory -Force -ErrorAction Stop)
  Write-V3RoutineNewBytes $identityPath ([Text.UTF8Encoding]::new($false,$true).GetBytes([string]$wire[0]))
 }
 $null=Read-V3SameSeriesTradingBytes $identityPath 131072
 $code=@'
import sys,json
from pathlib import Path
root=Path(sys.argv[1])
sys.path.insert(0,str(root))
from tools import v3_experimental_paper_technical_gate as g
assert Path(g.__file__).resolve()==(root/'tools/v3_experimental_paper_technical_gate.py').resolve()
identity=json.loads(Path(sys.argv[4]).read_bytes())
result=g.prepare_r7_routine_release_evidence(root,Path(sys.argv[2]),sys.argv[3],identity,
    Path(sys.argv[5]) if len(sys.argv)>5 else None,sys.argv[6] if len(sys.argv)>6 else None)
print(json.dumps(result,separators=(',',':')))
'@
 Write-Host 'MINIPC: Originalnachweise und exakte Releasebindung'
 $argv=@($Root,$spec.release_packet,$transition.previous_release_packet_sha256,$identityPath)
 if($null -ne $cloud){$argv+=@($combinedPath,$combinedPin)}
 $wire=@($code | & $py -I -B - @argv)
 if($LASTEXITCODE -ne 0 -or $wire.Count -ne 1){throw 'V3_ROUTINE_PREPARATION_EVIDENCE_HOLD'}
 $result=$wire[0]|ConvertFrom-Json -ErrorAction Stop
 Set-V3RoutineField $result 'current_native_observation_path' $observationPath
 Set-V3RoutineField $result 'current_native_observation_sha256' $observationPin
 if($null -ne $cloud){
  Set-V3RoutineField $result 'current_host_cloud_observation_path' $combinedPath
  Set-V3RoutineField $result 'current_host_cloud_observation_sha256' $combinedPin
 }
 if([string]$result.status -cne 'VALIDATED_UNSIGNED_COMBINED_RELEASE_READY'){return $result}
 $plan['transition_path']=[string]$result.transition_path
 $plan['transition_sha256']=[string]$result.transition_sha256
 $plan['release_packet_path']=[string]$result.packet_path
 $plan['release_packet_file_sha256']=[string]$result.packet_sha256
 $plan['release_packet_sha256']=[string]$result.packet_sha256
 $raw=ConvertTo-V3RoutineBytes $plan
 $path=Join-Path $directory ('same-series-stop-plan.UNSIGNED-'+(Get-V3ReleaseSha256 $raw).Substring(0,24)+'.json')
 if(Test-Path -LiteralPath $path -PathType Leaf){
  if((Get-V3ReleaseSha256 (Read-V3SameSeriesTradingBytes $path)) -cne (Get-V3ReleaseSha256 $raw)){throw 'V3_ROUTINE_PREPARATION_PLAN_IMMUTABLE_HOLD'}
 }else{Write-V3RoutineNewBytes $path $raw}
 Set-V3RoutineField $result 'precommit_plan_path' $path
 Set-V3RoutineField $result 'precommit_plan_sha256' (Get-V3ReleaseSha256 $raw)
 return $result
}

# The existing Mistral handoff carries the bounded package as exact bytes.
# The Notebook independently verifies the actual owner V2 decision before
# executing any transferred source. No new transport or persistent worker.
function Get-V3RoutineSafePackageTarget([string]$Root,[string]$Rel) {
 if($Rel -cnotmatch '^[A-Za-z0-9_./-]+$' -or
    @($Rel.Split('/')|Where-Object {$_ -cin @('','.','..')}).Count){throw 'V3_ROUTINE_PACKAGE_RELATIVE_PATH_HOLD'}
 $path=$Root
 $parts=$Rel.Split('/')
 for($i=0;$i -lt $parts.Count-1;$i++){
  $path=Join-Path $path $parts[$i]
  if(-not (Test-Path -LiteralPath $path)){[void](New-Item -ItemType Directory -Path $path -ErrorAction Stop)}
  $item=Get-Item -LiteralPath $path -Force -ErrorAction Stop
  if(-not $item.PSIsContainer -or [bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'V3_ROUTINE_PACKAGE_DIRECTORY_HOLD'}
 }
 return (Join-Path $path $parts[$parts.Count-1])
}
function Publish-V3RoutinePackage($C,[string]$Root) {
 if([string]$C.admission.kind -cnotin @('V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2','V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1')){return}
 $manifest=Read-V3ReleaseLocalBytes (Join-Path $Root 'v3-paper-inactive-source-manifest.json') 131072
 $pin=[string]$C.transition.next.manifest_sha256
 if((Get-V3ReleaseSha256 $manifest) -cne $pin){throw 'V3_ROUTINE_PACKAGE_TRANSFER_MANIFEST_HOLD'}
 $files=Read-V3SameSeriesStage $Root $C.transition.next
 $destination=Join-Path $C.share 'package'
 [void](New-Item -ItemType Directory -Path $destination -ErrorAction Stop)
 foreach($rel in @($files.Keys|Sort-Object)){
  $bytes=Read-V3ReleaseLocalBytes (Join-Path $Root $rel) 1048576
  if((Get-V3ReleaseSha256 $bytes) -cne $files[$rel]){throw 'V3_ROUTINE_PACKAGE_TRANSFER_BYTES_HOLD'}
  $target=Get-V3RoutineSafePackageTarget $destination $rel
  Write-V3RoutineNewBytes $target $bytes
 }
 Write-V3RoutineNewBytes (Join-Path $destination 'v3-paper-inactive-source-manifest.json') $manifest
 Write-Host 'MINIPC: exakt gebundenes Notebook-Paket automatisch bereitgestellt'
}
function Import-V3RoutineNotebookPackage([string]$Commit,[string]$Id,[string]$PrePin,[string]$AdmissionPin,[int]$Wait) {
 $share=Get-V3RoutineHandoffDirectory 'Notebook' $Id
 $h=Wait-V3RoutineMarker $share 'handoff.ready.json' $Wait
 if([string]$h.release_id -cne $Id -or [string]$h.release_commit -cne $Commit -or
    [string]$h.precommit_sha256 -cnotmatch '^[a-f0-9]{64}$' -or [string]$h.admission_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    ($PrePin -and $PrePin -cne [string]$h.precommit_sha256) -or
    ($AdmissionPin -and $AdmissionPin -cne [string]$h.admission_sha256)){throw 'V3_ROUTINE_NOTEBOOK_PACKAGE_HANDOFF_HOLD'}
 $bytes=Read-V3RoutineSharedBytes $share 'admission.bin' 65536 ([string]$h.admission_sha256)
 $a=Read-V3ReleaseJson $bytes
 if([string]$a.kind -cnotin @('V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2','V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1') -or
    [string]$a.release_id -cne $Id -or [string]$a.precommit_plan_sha256 -cne [string]$h.precommit_sha256){throw 'V3_ROUTINE_NOTEBOOK_PACKAGE_BINDING_HOLD'}
 $null=Assert-V3ReleaseAuthorityAdmission $bytes ([string]$h.admission_sha256) $Commit -AllowPaperRoutineAdmission
 $source=Join-Path $share 'package'
 $identity=[pscustomobject]@{repo_sha=$Commit;manifest_sha256=[string]$a.manifest_sha256}
 $files=Read-V3SameSeriesStage $source $identity
 $root=Join-Path (Join-Path $env:USERPROFILE 'Downloads') ('V3Paper-INACTIVE-'+$Commit.Substring(0,12))
 [void](New-Item -ItemType Directory -Path $root -Force -ErrorAction Stop)
 if([bool]((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'V3_ROUTINE_NOTEBOOK_PACKAGE_PATH_HOLD'}
 foreach($rel in @($files.Keys|Sort-Object)+@('v3-paper-inactive-source-manifest.json')){
  $pin=if($rel -ceq 'v3-paper-inactive-source-manifest.json'){$identity.manifest_sha256}else{$files[$rel]}
  $raw=Read-V3ReleaseLocalBytes (Join-Path $source $rel) 1048576
  if((Get-V3ReleaseSha256 $raw) -cne $pin){throw 'V3_ROUTINE_NOTEBOOK_PACKAGE_BYTES_HOLD'}
  $target=Get-V3RoutineSafePackageTarget $root $rel
  if(Test-Path -LiteralPath $target -PathType Leaf){
   if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $target 1048576)) -cne $pin){throw 'V3_ROUTINE_NOTEBOOK_EXISTING_PACKAGE_DRIFT_HOLD'}
  }else{Write-V3RoutineNewBytes $target $raw}
 }
 $null=Read-V3SameSeriesStage $root $identity
 return [pscustomobject]@{root=$root;prepin=[string]$h.precommit_sha256;admissionpin=[string]$h.admission_sha256}
}

# Automatic factual post-activation observation. An authenticated current
# release reader proves Cloud identity, not completed trading/ACK cycles.
# Report that boundary explicitly and never stop/replay a successful start
# because reporting is unavailable.
# Use the existing per-process native work-progress timestamps, not a second
# full ACK-ledger scan. A confirmed relay batch is work by this writer; it
# need not represent a new trade or a newly created journal event.
function Get-V3RoutineNativeWorkProgress($Heartbeat,[datetimeoffset]$WorkerStartedAt,[datetimeoffset]$HeartbeatAt) {
 $result=[ordered]@{kind='V3_ROUTINE_NATIVE_WORK_PROGRESS_V1';writer_pid=[int]$Heartbeat.pid;
  worker_started_at_utc=$WorkerStartedAt.ToUniversalTime().ToString('o');
  heartbeat_at_utc=$HeartbeatAt.ToUniversalTime().ToString('o');
  authorized_cycle_completed=$false;relay_ack_batch_verified=$false;no_forced_receipts=$true}
 if($WorkerStartedAt -gt $HeartbeatAt){throw 'V3_ROUTINE_WORK_PROGRESS_CLOCK_HOLD'}
 if(-not $Heartbeat.PSObject.Properties['work_progress'] -or $null -eq $Heartbeat.work_progress){return [pscustomobject]$result}
 $times=@{}
 foreach($key in @('authorized_cycle_completed_at_utc','ack_cycle_completed_at_utc','ack_batch_verified_at_utc')){
  $prop=$Heartbeat.work_progress.PSObject.Properties[$key]
  if($null -eq $prop){continue}
  if($prop.Value -isnot [string] -or $prop.Value -cnotmatch '(Z|[+-][0-9]{2}:[0-9]{2})$'){
   throw 'V3_ROUTINE_WORK_PROGRESS_CLOCK_HOLD'
  }
  $at=[datetimeoffset]::Parse($prop.Value,[Globalization.CultureInfo]::InvariantCulture)
  if($at -lt $WorkerStartedAt -or $at -gt $HeartbeatAt){throw 'V3_ROUTINE_WORK_PROGRESS_CLOCK_HOLD'}
  $times[$key]=$at
  $result[$key]=$at.ToUniversalTime().ToString('o')
 }
 $cycle=$times['authorized_cycle_completed_at_utc']
 $ack=$times['ack_cycle_completed_at_utc']
 $batch=$times['ack_batch_verified_at_utc']
 # A newer ACK during an interrupted cycle must not certify that cycle.
 $result.authorized_cycle_completed=($null -ne $cycle)
 $result.relay_ack_batch_verified=($null -ne $cycle -and $null -ne $ack -and $null -ne $batch -and
  $batch -le $ack -and $ack -le $cycle)
 return [pscustomobject]$result
}
function Receive-V3RoutinePostActivationReader($C) {
 $resolution=if($C.PSObject.Properties['rebind_resolution']){$C.rebind_resolution}
 $ready=Wait-V3RoutineMarker $C.share 'operation.reader.ready.json' $C.wait $resolution
 if([string]$ready.release_id -cne $C.id -or [string]$ready.status -cne 'CURRENT_SIGNED_CLOUD_IDENTITY'){throw 'V3_ROUTINE_OPERATION_READER_PENDING'}
 $rr=Read-V3RoutineSharedBytes $C.share 'operation.reader.json' 4096 ([string]$ready.reader_sha256)
 $rc=Read-V3RoutineSharedBytes $C.share 'operation.reader.cms' 32768 ([string]$ready.cms_sha256)
 $plan=Read-V3SameSeriesTradingBytes (Join-Path $C.local 'runtime-plan.json')
 $receipt=Assert-V3RoutineObservationReader $C $rr $rc $plan $C.transition.next
 Write-V3RoutineNewBytes (Join-Path $C.local 'operation.reader.json') $rr
 Write-V3RoutineNewBytes (Join-Path $C.local 'operation.reader.cms') $rc
 return [pscustomobject]@{receipt=$receipt;reader_sha256=(Get-V3ReleaseSha256 $rr);cms_sha256=(Get-V3ReleaseSha256 $rc)}
}
function Publish-V3RoutineOperationObservation($C,$Result,$Timings) {
 $record=[ordered]@{kind='V3_ROUTINE_ORIGINALHOST_OPERATION_OBSERVATION_V1';release_id=$C.id;release_commit=$C.commit;
  series_id=$C.series;native_start_readback=$Result;phase_timings=$Timings;paper_operational_claimed=$false;
  cloud_operation_proof_pending=$true;observed_at_utc=[datetimeoffset]::UtcNow.ToString('o')}
 try{
  $cloud=Receive-V3RoutinePostActivationReader $C
  if([datetimeoffset]$cloud.receipt.observed_at_utc -lt [datetimeoffset]$Result.heartbeat_at_utc){
   throw 'V3_ROUTINE_OBSERVATION_READER_PREACTIVATION_HOLD'
  }
  $record['independent_postactivation_cloud_identity_verified']=$true
  $record['postactivation_cloud_reader_sha256']=$cloud.reader_sha256
  $record['postactivation_cloud_reader_cms_sha256']=$cloud.cms_sha256
  $record['cloud_observed_at_utc']=[string]$cloud.receipt.observed_at_utc
 }catch{$record['independent_postactivation_cloud_identity_verified']=$false}
 $record['cloud_ack_cycle_verified']=$false
 $record['cloud_operation_status']='CURRENT_ACK_OBSERVATION_PENDING'
 try{
  $raw=Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json'
  $hb=Read-V3ReleaseJson -ObjectScopedKeys $raw
  $heartbeatAt=[datetimeoffset]::Parse([string]$hb.checked_at_utc)
  $firstAt=[datetimeoffset]::Parse([string]$Result.heartbeat_at_utc)
  $identityPlan=[pscustomobject]@{series_id=$C.series;bundle_sha256=$C.transition.next.bundle_sha256;strategy_sha256=$C.transition.next.strategy_sha256}
  if($Result.kind -cne 'V3_PAPER_ORIGINALHOST_RUNTIME_READBACK_V1' -or
     [string]$Result.series_id -cne $C.series -or [string]$Result.release_commit -cne $C.commit -or
     [int]$hb.pid -ne [int]$Result.writer_pid -or $heartbeatAt -lt $firstAt){throw 'V3_ROUTINE_OBSERVATION_HEARTBEAT_IDENTITY_HOLD'}
  $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
  if([string]$task.State -cne 'Running' -or @($task.Actions).Count -ne 1 -or
     (Get-V3PaperTaskActionSha256 $task.Actions[0]) -cne [string]$Result.task_action_sha256){throw 'V3_ROUTINE_OBSERVATION_TASK_IDENTITY_HOLD'}
  $identity=Get-V3PaperLiveWriterIdentity $task.Actions[0] $hb $identityPlan ([string]$C.commit) ([string]$Result.runtime_approval_sha256) $null ([datetimeoffset]::MinValue) 90
  if($null -eq $identity -or $identity.worker_pid -ne [int]$hb.pid){throw 'V3_ROUTINE_OBSERVATION_PROCESS_IDENTITY_HOLD'}
  $workerStartedAt=[datetimeoffset]::Parse([string]$identity.worker_started_at_utc)
  # The same PID alone is not evidence that the activation process survived.
  if($workerStartedAt -gt $firstAt){throw 'V3_ROUTINE_OBSERVATION_PROCESS_REPLACED_HOLD'}
  $record['heartbeat_sha256']=Get-V3ReleaseSha256 $raw
  $record['heartbeat']=$hb
  $record['native_writer_identity']=$identity
  $record['status']='NATIVE_START_AND_CURRENT_HEARTBEAT_OBSERVED'
 }catch{
  $record['status']='NATIVE_START_OBSERVED_CURRENT_HEARTBEAT_UNCONFIRMED'
  $code=[string]$_.Exception.Message
  $record['native_observation_reason']=if($code -cmatch '^V3_ROUTINE_OBSERVATION_[A-Z_]+_HOLD$'){$code}else{'V3_ROUTINE_OBSERVATION_NATIVE_READ_FAILED'}
 }
 if($record.status -ceq 'NATIVE_START_AND_CURRENT_HEARTBEAT_OBSERVED'){
  # Reuse the already confirmed activation/identity if the local atomic
  # convenience publication was interrupted. Never replay a phase.
  try{Set-V3RoutineFixedEntry $C.stage $C.inventory ([string]$C.transition.next.manifest_sha256)}
  catch{Write-Warning 'V3_ENTRY_INSTALL_READBACK_PENDING_NO_REPLAY' -WarningAction Continue}
  try{
   $progress=Get-V3RoutineNativeWorkProgress $hb $workerStartedAt $heartbeatAt
   $record['native_work_progress']=$progress
   $record['cloud_ack_cycle_verified']=($progress.relay_ack_batch_verified -and $record.independent_postactivation_cloud_identity_verified)
   if($record.cloud_ack_cycle_verified){
    $record.cloud_operation_proof_pending=$false
    $record.cloud_operation_status='CURRENT_CLOUD_IDENTITY_AND_NATIVE_RELAY_ACK_OBSERVED'
   }elseif($progress.relay_ack_batch_verified){$record.cloud_operation_status='NATIVE_ACK_OBSERVED_INDEPENDENT_CLOUD_IDENTITY_PENDING'}
   elseif($progress.authorized_cycle_completed){$record.cloud_operation_status='ACK_PENDING_NO_NEW_BATCH_PROVEN'}
  }catch{
   $record['cloud_operation_status']='CURRENT_ACK_OBSERVATION_PENDING'
   $record['native_work_progress_reason']=if($_.Exception.Message -ceq 'V3_ROUTINE_WORK_PROGRESS_CLOCK_HOLD'){'V3_ROUTINE_WORK_PROGRESS_CLOCK_HOLD'}else{'V3_ROUTINE_WORK_PROGRESS_UNAVAILABLE'}
  }
 }
 try{
  Write-V3RoutineNewBytes (Join-Path $C.local 'operation-observation.json') (ConvertTo-V3RoutineBytes $record)
  Write-V3RoutineNewBytes (Join-Path $C.share 'operation-observation.json') (ConvertTo-V3RoutineBytes $record)
  Write-Host ('MINIPC: '+$record.status+'; '+$record.cloud_operation_status+'; kein erneuter Start fuer Nachweise')
 }catch{Write-Warning 'V3_ROUTINE_OPERATION_OBSERVATION_PUBLISH_FAILED_NO_REPLAY'}
 return [pscustomobject]$record
}
function Invoke-V3RoutineCoordinatedRelease([string]$Role,[string]$Root,[string]$Commit,[string]$Id,[string]$PrePin,[string]$AdmissionPin,
 [string]$PrePath,[string]$AdmissionPath,[Security.SecureString]$Password,[string]$Ca,[int]$Wait) {
 $share=Get-V3RoutineHandoffDirectory $Role $Id
 $started=$false;$leases=$null
 try{
  $raw=@{}
  if($Role -ceq 'MiniPC'){
   Assert-V3PaperOriginalHost 'PaperSameSeriesRebind' $Root $Commit
   if(-not $PrePath){
    $h=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share 'handoff.ready.json' 16384)
    if([string]$h.release_id -cne $Id -or [string]$h.release_commit -cne $Commit -or
       [string]$h.precommit_sha256 -cne $PrePin){throw 'V3_ROUTINE_HANDOFF_IDENTITY_HOLD'}
    $AdmissionPin=[string]$h.admission_sha256
    foreach($key in @('pre','transition','oldplan','oldspec','oldapproval','oldcms','admission')){
     $raw[$key]=Read-V3RoutineSharedBytes $share ($key+'.bin')
    }
    $c=New-V3RoutineReleaseContext $raw $PrePin $Commit $Id $Root $AdmissionPin $share $Wait
    if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $c.local 'precommit.json'))) -cne $PrePin -or
       (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $c.local 'authority-admission.json'))) -cne $AdmissionPin -or
       @(@('stop.completed.json','cas.returned.json','prepared.completed.json','activation.completed.json','minipc.hold.json','notebook.hold.json') |
        Where-Object {Test-Path -LiteralPath (Join-Path $share $_)}).Count){throw 'V3_ROUTINE_ORIGINAL_INPUT_OR_REPLAY_HOLD'}
    if(Get-ChildItem -LiteralPath (Split-Path (Get-V3PaperStateBase $Id) -Parent) -Filter ($Id+'.*.json') -File |
        Where-Object {$_.Name -cmatch '\.(attempted|completed|returned)\.json$'}){
     throw 'V3_ROUTINE_EXISTING_NATIVE_LATCH_NO_REPLAY'
    }
    $leases=Open-V3ReleasePackageReadLease $Root $c.inventory
    $started=$true
    return Invoke-V3PaperSignedPhaseChain $c.chain $Commit $Root (Join-Path $c.local 'authority-admission.json') $AdmissionPin $Password $Ca $Wait -Coordinator $c
   }
   if(Test-Path -LiteralPath $share){throw 'V3_ROUTINE_ORIGINAL_INPUT_OR_REPLAY_HOLD'}
   $raw.pre=Read-V3SameSeriesTradingBytes $PrePath
   if((Get-V3ReleaseSha256 $raw.pre) -cne $PrePin){throw 'V3_ROUTINE_PRECOMMIT_PIN_HOLD'}
   $pre=Read-V3ReleaseJson -ObjectScopedKeys $raw.pre
   $raw.transition=Read-V3SameSeriesTradingBytes $pre.transition_path 16384
   $raw.oldplan=Read-V3SameSeriesTradingBytes $pre.previous_plan_path
   $old=Read-V3ReleaseJson -ObjectScopedKeys $raw.oldplan
   $oldRoot='C:\Users\ADMIN\Trading\Staging\V3Paper-INACTIVE-'+([string]$old.repo_sha).Substring(0,12)
   $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
   $state=Get-V3RoutinePredecessorTaskState $pre
   $inputs=Get-V3PaperRoutineTaskInputs $task $oldRoot $state
   if([string]$inputs['expected-source-sha'] -cne [string]$old.repo_sha -or
      [string]$inputs['approval-json'] -cne [string]$old.runtime_bootstrap.approval_json){throw 'V3_ROUTINE_CURRENT_PREDECESSOR_REQUIRED'}
   $raw.oldspec=Read-V3SameSeriesTradingBytes $inputs['runtime-spec']
   $raw.oldapproval=Read-V3SameSeriesTradingBytes $inputs['approval-json']
   $raw.oldcms=Read-V3SameSeriesTradingBytes $inputs['approval-cms'] 32768
   $oldAdmissionBytes=Read-V3SameSeriesTradingBytes $inputs['admission-json']
   $oldPin=Assert-V3ReleaseAuthorityAdmission $oldAdmissionBytes $inputs['admission-sha256'] $old.repo_sha -AllowPaperRoutineAdmission
   if($AdmissionPath){
    $raw.admission=Read-V3SameSeriesTradingBytes $AdmissionPath
   }else{
    # Authenticate the accepted predecessor. Its existing CMS key remains
    # the trust anchor for the new CMS-signed operation and exact package.
    $oldHeader=Read-V3ReleaseJson $raw.oldapproval
    $oldInventory=@{}
    foreach($field in $oldHeader.artifacts.PSObject.Properties){$oldInventory[$field.Name]=[string]$field.Value}
    $oldAuth=Assert-V3OneTimeReleaseAuthorization -Payload $raw.oldapproval -Cms $raw.oldcms -ReviewedAuthorityCertificateSha256 $oldPin -Scope 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -ExpectedReleaseCommit $old.repo_sha -ExpectedArtifacts $oldInventory
    Assert-V3PaperRoutineAdmissionCmsBinding (Read-V3ReleaseJson $oldAdmissionBytes) $oldAuth ([string]$inputs['admission-sha256'])
    $transition=Read-V3ReleaseJson -ObjectScopedKeys $raw.transition
    $priorAdmission=Read-V3ReleaseJson $oldAdmissionBytes
    $expected=Get-V3RoutinePreapprovalFields $pre $transition $PrePin $Commit $Id $oldPin
    $raw.admission=ConvertTo-V3RoutineBytes $expected
    $AdmissionPin=Get-V3ReleaseSha256 $raw.admission
    Write-Host 'MINIPC: Paketidentitaet ist im nachfolgenden Notebook-CMS-Vorgang gebunden.'
   }
   $c=New-V3RoutineReleaseContext $raw $PrePin $Commit $Id $Root $AdmissionPin $share $Wait
   $leases=Open-V3ReleasePackageReadLease $Root $c.inventory
   Assert-V3PaperRoutineAdmissionCmsBinding (Read-V3ReleaseJson $oldAdmissionBytes) $c.oldauth ([string]$inputs['admission-sha256'])
   if($oldPin -cne $c.pin -or $Root -cne $c.stage){throw 'V3_ROUTINE_RETAINED_AUTHORITY_OR_STAGE_HOLD'}
   . Import-V3RoutinePackageModules $Root
   $oldContext=[pscustomobject]@{plan=$old;commit=$old.repo_sha;fence=(Get-V3PaperFencePath);authorization=$c.oldauth}
   $oldSpec=Read-V3ReleaseJson -ObjectScopedKeys $raw.oldspec
   $oldReceipt=Read-V3PaperIndependentReceipt $oldContext $inputs['host-receipt'] $inputs['host-cms'] $c.oldauth.claims.bindings.host_receipt_sha256
   $null=Get-V3PaperRepeatedStart $oldContext $oldSpec $oldReceipt
   $writer=Assert-V3SameSeriesHost $oldContext $pre -AlreadyFailed:($state -ceq 'Ready') -Stopped:($state -ceq 'Disabled')
   if($state -cin @('Ready','Disabled')){
    $transition=Read-V3ReleaseJson -ObjectScopedKeys $raw.transition
    Assert-V3SameSeriesFailedPredecessor $pre $transition $writer (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json') -Stopped:($state -ceq 'Disabled')
   }
   if(Test-Path -LiteralPath $c.local){throw 'V3_ROUTINE_LOCAL_RELEASE_NO_REPLAY'}
   foreach($suffix in @('.same-series.stop.attempted.json','.same-series.stop.completed.json','.cas.attempted.json','.cas.returned.json','.same-series.prepare.attempted.json','.activate.attempted.json','.same-series.restore.attempted.json')){
    if(Test-Path -LiteralPath ((Get-V3PaperStateBase $Id)+$suffix)){throw 'V3_ROUTINE_EXISTING_NATIVE_LATCH_NO_REPLAY'}
   }
   [void](New-Item -ItemType Directory -Path $c.local -ErrorAction Stop)
   Write-V3RoutineNewBytes (Join-Path $c.local 'precommit.json') $raw.pre
   Write-V3RoutineNewBytes (Join-Path $c.local 'authority-admission.json') $raw.admission
   [void](New-Item -ItemType Directory -Path $share -ErrorAction Stop)
   $started=$true
   foreach($key in @('pre','transition','oldplan','oldspec','oldapproval','oldcms','admission')){
    Write-V3RoutineNewBytes (Join-Path $share ($key+'.bin')) $raw[$key]
   }
   Publish-V3RoutinePackage $c $Root
   Write-V3RoutineNewBytes (Join-Path $share 'handoff.ready.json') (ConvertTo-V3RoutineBytes @{release_id=$Id;release_commit=$Commit;precommit_sha256=$PrePin;admission_sha256=$AdmissionPin})
   Publish-V3RoutineCurrentSelection (Split-Path (Get-V3PaperStateBase $Id) -Parent) (Split-Path $share -Parent) $share 'handoff.ready.json'
   Write-Host ('Existing Mistral handoff ready: '+$Id)
   return Invoke-V3PaperSignedPhaseChain $c.chain $Commit $Root (Join-Path $c.local 'authority-admission.json') $AdmissionPin $Password $Ca $Wait -Coordinator $c
  }
  $h=Wait-V3RoutineMarker $share 'handoff.ready.json' $Wait
  $started=$true
  if([string]$h.release_id -cne $Id -or [string]$h.release_commit -cne $Commit -or
     [string]$h.precommit_sha256 -cne $PrePin -or [string]$h.admission_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
     ($AdmissionPin -and [string]$h.admission_sha256 -cne $AdmissionPin)){throw 'V3_ROUTINE_HANDOFF_IDENTITY_HOLD'}
  foreach($key in @('pre','transition','oldplan','oldspec','oldapproval','oldcms','admission')){
   $raw[$key]=Read-V3RoutineSharedBytes $share ($key+'.bin')
  }
  if(-not $AdmissionPin){
   # The Notebook validates the local package and signs the exact package
   # binding into each operation CMS; this transfer hash is only a locator.
   $admission=Read-V3ReleaseJson $raw.admission
   if([string]$admission.kind -cnotin @('V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2','V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1')){throw 'V3_ROUTINE_PACKAGE_BINDING_REQUIRED'}
   $AdmissionPin=[string]$h.admission_sha256
  }
  $c=New-V3RoutineReleaseContext $raw $PrePin $Commit $Id $Root $AdmissionPin $share $Wait
  $leases=Open-V3ReleasePackageReadLease $Root $c.inventory
  return Invoke-V3RoutineNotebook $c $Ca
 }catch{
  if($started -and $_.Exception.Message -cnotin @('V3_ROUTINE_HANDOFF_TIMEOUT_NO_REPLAY','V3_ROUTINE_STOP_TIMEOUT_NO_FORCED_TERMINATION')){
   $name=if($Role -ceq 'MiniPC'){'minipc.hold.json'}else{'notebook.hold.json'}
   try{Write-V3RoutineNewBytes (Join-Path $share $name) (ConvertTo-V3RoutineBytes @{release_id=$Id;status='HOLD_NO_REPLAY';production_effects_not_assumed_absent=$true;automatic_retry=$false})}catch{}
  }
  throw
 }finally{if($null -ne $leases){foreach($lease in $leases){$lease.Dispose()}}}
}
