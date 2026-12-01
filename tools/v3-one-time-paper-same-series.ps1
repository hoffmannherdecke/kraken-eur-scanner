# Same-series extension of the existing signed #99 Paper operator.
# Dot-source only after originalhost, CMS, admission, inventory and lease checks.
# No entry point, new task, credential, service or automatic retry.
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
function Assert-V3SameSeriesHost($OldContext,$Plan,[switch]$Stopped,[switch]$AlreadyFailed) {
 if($Stopped -and $AlreadyFailed){throw 'V3_REBIND_STOP_MODE_HOLD'}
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
  $hb=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json')
  $identity=Get-V3PaperNativeWriterIdentity $writer.Actions[0] ([int]$hb.pid) ([datetimeoffset]$hb.checked_at_utc)
  if($null -eq $identity){throw 'V3_REBIND_RUNNING_WRITER_IDENTITY_HOLD'}
 }
 return $writer
}
# Explicit signed exception for an already terminated AFTERCARE_READY-only
# predecessor. A historical HOLD is identity/evidence, never current health.
# No fallback from normal STOP; all existing task/fence/process/CMS gates
# remain in force. Only the exact failed instance in the signed plan qualifies.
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
function Assert-V3SameSeriesFailedPredecessor($Plan,$Transition,$Writer,[byte[]]$HeartbeatBytes,[switch]$Stopped) {
 $failure=$Plan.previous_failed_writer
 $clockFailure=($null -ne $failure -and [string]$failure.kind -ceq 'V3_CLOUD_RELEASE_CLOCK_FAILED_PREDECESSOR_V1')
 if($null -eq $failure -or
    (@($failure.PSObject.Properties.Name|Sort-Object)-join '|') -cne 'heartbeat_sha256|kind|last_run_utc|last_task_result|readback_error_sha256' -or
    ([string]$failure.kind -cne 'V3_AFTERCARE_READY_FAILED_PREDECESSOR_V1' -and -not $clockFailure) -or
    ($Stopped -and -not $clockFailure) -or
    [string]$failure.heartbeat_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$failure.readback_error_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    ($failure.last_task_result -isnot [int] -and $failure.last_task_result -isnot [long]) -or
    $failure.last_task_result -ne 1){
  throw 'V3_REBIND_FAILED_PREDECESSOR_SIGNED_EVIDENCE_HOLD'
 }
 $lastRun=Convert-V3SameSeriesFailureUtc $failure.last_run_utc
 $info=Get-ScheduledTaskInfo -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
 $expectedState=if($Stopped){'Disabled'}else{'Ready'}
 $expectedEnabled=-not $Stopped
 if($Writer.State -cne $expectedState -or $Writer.Settings.Enabled -ne $expectedEnabled -or
    [long]$info.LastTaskResult -ne 1 -or
    ([datetimeoffset]$info.LastRunTime).ToUniversalTime() -ne $lastRun -or
    @(Get-V3SameSeriesWriterProcesses).Count -ne 0){
  throw 'V3_REBIND_FAILED_PREDECESSOR_NOT_ABSENT_HOLD'
 }
 $errorBytes=Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-originalhost-readback-error.json'
 if((Get-V3ReleaseSha256 $HeartbeatBytes) -cne [string]$failure.heartbeat_sha256 -or
    (Get-V3ReleaseSha256 $errorBytes) -cne [string]$failure.readback_error_sha256){
  throw 'V3_REBIND_FAILED_PREDECESSOR_RECEIPT_DRIFT_HOLD'
 }
 $hb=Read-V3ReleaseJson -ObjectScopedKeys $HeartbeatBytes
 $err=Read-V3ReleaseJson -ObjectScopedKeys $errorBytes
 $now=[datetimeoffset]::UtcNow
 if($clockFailure){
  # PR816 passed its signed start, then terminated in the shared Cloud
  # release guard. Its older PR812 PowerShell error is history, not the
  # current exception. Admit only this exact signed failed predecessor.
  if([string]$Transition.series_id -cne 'PAPER-V3-20261124T140152Z' -or
     [string]$Transition.previous.repo_sha -cne '13f25a0d765381c702c81760d69b66087fec7267' -or
     [string]$Transition.previous.bundle_sha256 -cne 'b973200a45fb209e6c1146d8bff1ea9253cda2fa1ef5419c50dfb21fe67b0ea5' -or
     [string]$Transition.previous.strategy_sha256 -cne '8c34368c75597d3af6eb63f0cc582f72c04f8080212653e21a376678f79e913d' -or
     [string]$Transition.previous.manifest_sha256 -cne 'a8059e163083cfb4cc1cfbe685493705993e2d212591fd14546a08950e03f769' -or
     [string]$Transition.previous_release_packet_sha256 -cne '9355fa911b0a4010ab1689f5c80786f1b5d5c8355ae42270fcf1a8038b68e0dc' -or
     [string]$Plan.previous_plan_sha256 -cne '979b529e0fe4c2dd7cc0943a2d6b9aa5f227b60d74d5a4cbeb1df9c9c6f1ea81' -or
     [string]$Plan.previous_runtime_approval_sha256 -cne 'c7729950b6e76c56aa39e39f36db9d242e2be7bd57f7d1ca45e3c769d90b16d6' -or
     [string]$failure.readback_error_sha256 -cne '5c72e97df5428677f445511f801c3547a1aca14233bc9d61c8504ed2d2ef8083' -or
     [string]$hb.kind -cne 'V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1' -or
     [string]$hb.status -cne 'HOLD' -or [string]$hb.cycle_status -cne 'HOLD_CLOUD_RECEIPT_ACK_VALUEERROR' -or
     [int]$hb.operating_level -ne 4 -or [int]$hb.pid -le 0 -or
     [string]$hb.series_id -cne [string]$Transition.series_id -or
     [string]$hb.release_repo_sha -cne [string]$Transition.previous.repo_sha -or
     [string]$hb.runtime_bundle_sha256 -cne [string]$Transition.previous.bundle_sha256 -or
     [string]$hb.strategy_sha256 -cne [string]$Transition.previous.strategy_sha256 -or
     [string]$hb.runtime_approval_sha256 -cne [string]$Plan.previous_runtime_approval_sha256 -or
     [string]$hb.runtime_scope -cne 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -or $null -ne $hb.expires_at_utc -or
     $hb.paper_only -isnot [bool] -or -not $hb.paper_only -or
     $hb.orders -isnot [bool] -or $hb.orders -or
     $hb.real_money_actions -isnot [bool] -or $hb.real_money_actions -or
     [string]$hb.failure_site.file -cne 'v3_paper_minipc_selective_tick_v1.py' -or
     [string]$hb.failure_site.function -cne '_require_released_paper_cloud' -or
     [int]$hb.failure_site.line -ne 537 -or
     [string]$err.kind -cne 'V3_ORIGINALHOST_LOCAL_ERROR_V2' -or
     [string]$err.series_id -cne [string]$hb.series_id -or
     [string]$err.runtime_approval_sha256 -cne '7cb94ebf9ae2ba555b522352a5436631914f9ecc1be554aa1cf7bcc58c91e20d' -or
     [string]$err.failure.reported_code -cne 'V3_PAPER_PROCESS_IDENTITY_HOLD'){
   throw 'V3_REBIND_CLOUD_CLOCK_FAILED_PREDECESSOR_IDENTITY_HOLD'
  }
  $h=Convert-V3SameSeriesFailureUtc $hb.checked_at_utc
  $e=Convert-V3SameSeriesFailureUtc $err.checked_at_utc
  if($h -lt $lastRun -or $h -gt $now -or $e -ge $lastRun -or
     @(Get-V3SameSeriesWriterProcesses).Count){
   throw 'V3_REBIND_CLOUD_CLOCK_FAILED_PREDECESSOR_CHRONOLOGY_HOLD'
  }
  return
 }
 $guard=$err.native.native_guard_failure
 $code='V3_PAPER_ACTUAL_NATIVE_TASK_PROCESS_SOURCE_HOLD'
 if([string]$hb.kind -cne 'V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1' -or
    [string]$hb.status -cne 'HOLD' -or [string]$hb.cycle_status -cne 'HOLD_FOLLOWUP_6H24H72H_VALUEERROR' -or
    [int]$hb.pid -le 0 -or
    [string]$hb.series_id -cne [string]$Transition.series_id -or
    [string]$hb.release_repo_sha -cne [string]$Transition.previous.repo_sha -or
    [string]$hb.runtime_bundle_sha256 -cne [string]$Transition.previous.bundle_sha256 -or
    [string]$hb.strategy_sha256 -cne [string]$Transition.previous.strategy_sha256 -or
    [string]$hb.runtime_approval_sha256 -cne [string]$Plan.previous_runtime_approval_sha256 -or
    [string]$hb.runtime_scope -cne 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -or $null -ne $hb.expires_at_utc -or
    $hb.paper_only -isnot [bool] -or -not $hb.paper_only -or
    $hb.orders -isnot [bool] -or $hb.orders -or
    $hb.real_money_actions -isnot [bool] -or $hb.real_money_actions -or
    [string]$err.kind -cne 'V3_ORIGINALHOST_LOCAL_ERROR_V2' -or
    [int]$err.pid -ne [int]$hb.pid -or
    [string]$err.series_id -cne [string]$hb.series_id -or
    [string]$err.runtime_bundle_sha256 -cne [string]$hb.runtime_bundle_sha256 -or
    [string]$err.runtime_approval_sha256 -cne [string]$hb.runtime_approval_sha256 -or
    [string]$err.phase -cne 'FOLLOWUP_6H24H72H' -or $null -ne $err.retry_at_utc -or
    [string]$guard.inventory_status -cne 'COMPLETE' -or $null -ne $guard.read_failure -or
    @($guard.failed_checks).Count -ne 1 -or [string]$guard.failed_checks[0] -cne 'AFTERCARE_READY'){
  throw 'V3_REBIND_FAILED_PREDECESSOR_CAUSE_OR_IDENTITY_HOLD'
 }
 foreach($detail in @($hb.failure_detail,$err.failure)){
  if([string]$detail.kind -cne 'ORIGINALHOST_READBACK_FAILURE_V1' -or
     [string]$detail.category -cne 'POWERSHELL_REPORTED_FIXED_CODE' -or
     [string]$detail.reported_code -cne $code -or $detail.returncode -ne 1){
   throw 'V3_REBIND_FAILED_PREDECESSOR_CAUSE_OR_IDENTITY_HOLD'
  }
 }
 $h=Convert-V3SameSeriesFailureUtc $hb.checked_at_utc
 $e=Convert-V3SameSeriesFailureUtc $err.checked_at_utc
 if($h -lt $lastRun -or $e -lt $h -or
    ($e-$h).TotalSeconds -gt 5 -or $e -gt $now){
  throw 'V3_REBIND_FAILED_PREDECESSOR_CHRONOLOGY_HOLD'
 }
 if(@(Get-V3SameSeriesWriterProcesses).Count -ne 0){
  throw 'V3_REBIND_FAILED_PREDECESSOR_NOT_ABSENT_HOLD'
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
  $pin=Assert-V3ReleaseAuthorityAdmission $admission $Plan.previous_admission_sha256 $old.repo_sha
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
 # Same existing six-proof validator; no synthetic PASS and no runtime dispatch.
 $code="import sys,json,hashlib; from pathlib import Path; r=Path(sys.argv[1]); sys.path.insert(0,str(r)); from tools import v3_experimental_paper_technical_gate as g; p=Path(sys.argv[2]); t=Path(sys.argv[3]); pb=p.read_bytes(); tb=t.read_bytes(); o=json.loads(pb); v=json.loads(tb); c=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8'); assert sys.flags.optimize==0 and Path(g.__file__).resolve()==(r/'tools/v3_experimental_paper_technical_gate.py').resolve() and hashlib.sha256(pb).hexdigest()==sys.argv[4] and hashlib.sha256(tb).hexdigest()==sys.argv[5] and tb==c(v) and hashlib.sha256(c(o)).hexdigest()==sys.argv[6] and o['same_series_runtime_transition']==v and 'historical_proof_reuse' not in o; e=g.validate_experimental_paper_packet(p.parent,'V3-EXPERIMENTAL-PAPER-20261011-ALL-LESSONS-001',o,postcas_runtime_series=v['series_id']); print(json.dumps({'errors':e})); sys.exit(2 if e else 0)"
 $wire=@(& $py -I -B -c $code $PackageRoot $Plan.release_packet_path $Plan.transition_path $Plan.release_packet_file_sha256 $Plan.transition_sha256 $Plan.release_packet_sha256)
 if($LASTEXITCODE -ne 0 -or $wire.Count -ne 1){throw 'V3_REBIND_SIX_PROOF_VALIDATOR_HOLD'}
 $result=$wire[0]|ConvertFrom-Json -ErrorAction Stop
 if($null -eq $result.errors -or @($result.errors).Count -ne 0){throw 'V3_REBIND_SIX_PROOF_VALIDATOR_HOLD'}
 if((Get-V3ReleaseSha256 (Read-V3SameSeriesTradingBytes $Plan.release_packet_path)) -cne [string]$Plan.release_packet_file_sha256 -or
    (Get-V3ReleaseSha256 (Read-V3SameSeriesTradingBytes $Plan.transition_path 16384)) -cne [string]$Plan.transition_sha256){
  throw 'V3_REBIND_PROOF_DRIFT_HOLD'
 }
}
function Invoke-V3PaperSameSeries([string]$Mode,$Auth,[string]$PackageRoot,[string]$PlanJson,
 [string]$HostReceiptJson,[string]$HostReceiptCms,[hashtable]$Inventory,
 [Security.SecureString]$PostgresPassword,[string]$CaFile) {
 $scope=@{PaperSameSeriesStop='V3_PAPER_SAME_SERIES_STOP';PaperSameSeriesRebind='V3_PAPER_SAME_SERIES_REBIND';PaperSameSeriesRestore='V3_PAPER_SAME_SERIES_PRECOMMIT_RESTORE'}[$Mode]
 if(-not $scope -or [string]$Auth.claims.scope -cne $scope){throw 'V3_REBIND_AUTHORITY_SCOPE_HOLD'}
 $b=$Auth.claims.bindings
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
 $age=([datetimeoffset]::UtcNow-[datetimeoffset]::Parse([string]$reader.observed_at_utc)).TotalSeconds
 if($age -lt 0 -or $age -gt 90 -or
    [string]$reader.kind -cne 'V3_PAPER_RELEASE_EPOCH_READER_V1' -or
    [string]$reader.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' -or
    [string]$reader.release_commit -cne [string]$plan.historical_cas_commit -or
    [string]$reader.successor_series_id -cne [string]$t.series_id -or
    [string]$reader.plan_sha256 -cne [string]$plan.previous_plan_sha256){
  throw 'V3_REBIND_INDEPENDENT_PREVIOUS_READER_HOLD'
 }
 foreach($key in @('repo_sha','bundle_sha256','strategy_sha256')){
  if([string]$reader.$key -cne [string]$t.previous.$key){throw 'V3_REBIND_READER_PREVIOUS_IDENTITY_HOLD'}
 }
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
   $failedClockRuntime=($failedMode -and [string]$plan.previous_failed_writer.kind -ceq 'V3_CLOUD_RELEASE_CLOCK_FAILED_PREDECESSOR_V1')
   $writer=Assert-V3SameSeriesHost $ctx $plan -AlreadyFailed:$failedMode -Stopped:$failedActivation
   if($failedActivation){Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $PackageRoot $writer}
   $hbRaw=Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json'
   $hb=Read-V3ReleaseJson -ObjectScopedKeys $hbRaw
   if($failedMode){Assert-V3SameSeriesFailedPredecessor $plan $t $writer $hbRaw}
   $hbAge=([datetimeoffset]::UtcNow-[datetimeoffset]::Parse([string]$hb.checked_at_utc)).TotalSeconds
   if(-not $failedActivation -and ((-not $failedMode -and ($hbAge -lt -30 -or $hbAge -gt 180 -or [string]$hb.status -cne 'HEALTHY')) -or
      [string]$hb.series_id -cne [string]$t.series_id -or
      [string]$hb.release_repo_sha -cne [string]$t.previous.repo_sha -or
      [string]$hb.runtime_bundle_sha256 -cne [string]$t.previous.bundle_sha256 -or
      [string]$hb.strategy_sha256 -cne [string]$t.previous.strategy_sha256 -or
      [string]$hb.runtime_approval_sha256 -cne [string]$plan.previous_runtime_approval_sha256 -or
      [string]$hb.runtime_scope -cne 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -or $null -ne $hb.expires_at_utc -or
      $hb.paper_only -ne $true -or $hb.orders -ne $false -or $hb.real_money_actions -ne $false)){
    throw 'V3_REBIND_PREVIOUS_HEARTBEAT_HOLD'
   }
   if($failedMode){
    $writer=Assert-V3SameSeriesHost $ctx $plan -AlreadyFailed
    Assert-V3SameSeriesFailedPredecessor $plan $t $writer (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json')
   }
   Assert-V3PaperDeadline $ctx
   if(([datetimeoffset]::UtcNow-[datetimeoffset]::Parse([string]$reader.observed_at_utc)).TotalSeconds -gt 90){
    throw 'V3_REBIND_READER_STALE_BEFORE_STOP_HOLD'
   }
   Write-V3PaperReceipt ($base+'.same-series.stop.attempted.json') @{
    approval_sha256=$Auth.approval_sha256;transition_sha256=$plan.transition_sha256;
    release_packet_sha256=$plan.release_packet_sha256}
   if(-not $failedActivation){Disable-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop|Out-Null}
   if(-not $failedActivation -and (-not $failedMode -or @(Get-V3SameSeriesWriterProcesses).Count -gt 0 -or
      (Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter').State -ceq 'Running')){
    Stop-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
   }
   $until=[datetimeoffset]::UtcNow.AddSeconds(40)
   do{
    $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
    if($task.State -ceq 'Disabled' -and -not $task.Settings.Enabled -and @(Get-V3SameSeriesWriterProcesses).Count -eq 0){break}
    Start-Sleep -Seconds 1
   }while([datetimeoffset]::UtcNow -lt $until)
   $null=Assert-V3SameSeriesHost $ctx $plan -Stopped
   $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'))
   $stopReceipt=[ordered]@{
    kind='V3_SAME_SERIES_STOP_ORIGINALHOST_V1';state='DISABLED_NO_WRITER_PROCESS';
    release_id=$Auth.claims.release_id;series_id=$t.series_id;transition_sha256=$plan.transition_sha256;
    release_packet_sha256=$plan.release_packet_sha256;stop_approval_sha256=$Auth.approval_sha256;
    previous_fence_sha256=$plan.previous_fence_sha256;previous_writer_action_sha256=$plan.previous_writer_action_sha256;
    disabled_writer_xml_sha256=(Get-V3ReleaseSha256 $xml);observed_at_utc=[datetimeoffset]::UtcNow.ToString('o');
    cloud_cas_performed=$false;writer_started=$false;real_money_actions=$false}
   if($failedActivation){$stopReceipt['failed_activation_no_restart']=$true}
   if($failedClockRuntime){$stopReceipt['failed_writer_no_restart']=$true}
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
  $failedClockRuntime=($null -ne $plan.PSObject.Properties['previous_failed_writer'] -and
    [string]$plan.previous_failed_writer.kind -ceq 'V3_CLOUD_RELEASE_CLOCK_FAILED_PREDECESSOR_V1')
  $receiptFailedWriter=($null -ne $stop.PSObject.Properties['failed_writer_no_restart'] -and $stop.failed_writer_no_restart -eq $true)
  if($failedClockRuntime -ne $receiptFailedWriter){throw 'V3_REBIND_FAILED_WRITER_STOP_BINDING_HOLD'}
  if(($receiptFailedActivation -or $receiptFailedWriter) -and $Mode -ceq 'PaperSameSeriesRestore'){
   throw 'V3_REBIND_FAILED_ACTIVATION_FORWARD_ONLY_HOLD'
  }
  $writer=Assert-V3SameSeriesHost $ctx $plan -Stopped
  if($failedClockRuntime){
   Assert-V3SameSeriesFailedPredecessor $plan $t $writer (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json') -Stopped
  }
  if($failedActivation){Assert-V3SameSeriesFailedActivation $ctx $plan $t $reader $PackageRoot $writer}
  $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'))
  if((Get-V3ReleaseSha256 $xml) -cne [string]$stop.disabled_writer_xml_sha256){throw 'V3_REBIND_DISABLED_TASK_DRIFT_HOLD'}
  if($Mode -ceq 'PaperSameSeriesRestore'){
   return Invoke-V3SameSeriesPrecommitRestore $ctx $plan $t $reader $PackageRoot $base $stopSha
  }
  if($null -eq $PostgresPassword){throw 'V3_REBIND_EXISTING_ADMIN_CREDENTIAL_REQUIRED'}
  $sqlRel='supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql'
  $sqlBytes=Read-V3ReleaseLocalBytes (Join-Path $PackageRoot $sqlRel) 1048576
  if((Get-V3ReleaseSha256 $sqlBytes) -cne $Inventory[$sqlRel]){throw 'V3_REBIND_SQL_ARTIFACT_HOLD'}
  $sql=[Text.UTF8Encoding]::new($false,$true).GetString($sqlBytes)
  if($plan.cloud_install_required){
   $lock="RAISE EXCEPTION 'V3_SAME_SERIES_SOURCE_INACTIVE_SIGNED_OPERATOR_REQUIRED';"
   if(([regex]::Matches($sql,[regex]::Escape($lock))).Count -ne 1 -or
      ([regex]::Matches($sql,'(?m)^BEGIN;\s*$')).Count -ne 1 -or
      -not $sql.TrimEnd().EndsWith('COMMIT;')){throw 'V3_REBIND_INACTIVE_SQL_ANCHOR_HOLD'}
   $sql=$sql.Replace($lock,'-- Exact signed same-series installation admitted by existing operator.')
   $sql=$sql.Replace('BEGIN;','BEGIN;'+[char]10+"SET LOCAL v3_same_series.scope='V3_PAPER_SAME_SERIES_INSTALL';")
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
 IF NOT pg_try_advisory_xact_lock(82314,4) OR NOT EXISTS (
   SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure('v3_cas_audit.rebind_paper_runtime_v1(text,text,text,text,text,text)')
   AND pg_get_userbyid(p.proowner)='postgres' AND NOT p.prosecdef
   AND encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')='__REBIND_PIN__'
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee<>p.proowner)
 ) OR NOT EXISTS (
   SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure('v3_cas_audit.read_paper_release_epoch_v1(text)')
   AND pg_get_userbyid(p.proowner)='postgres' AND p.prosecdef AND p.provolatile='s'
   AND p.proacl::text='{postgres=X/postgres,v3_cas_audit_reader=X/postgres}'
   AND encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')='__READER_PIN__'
 ) OR NOT EXISTS (
   SELECT 1 FROM pg_class c WHERE c.oid=to_regclass('v3_cas_audit.runtime_rebind_v1')
   AND pg_get_userbyid(c.relowner)='postgres' AND c.relrowsecurity
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a WHERE a.grantee<>c.relowner)
 ) THEN RAISE EXCEPTION 'V3_REBIND_INSTALLED_DEFINITION_OR_ACL_HOLD'; END IF;
END $installed$;
'@
   $sql=$sql.Replace('__REBIND_PIN__',[string]$plan.rebind_definition_sha256).Replace('__READER_PIN__',[string]$plan.reader_definition_sha256)
  }
  $encoded=[Convert]::ToBase64String($raw)
  $expiry=$Auth.expires_at.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
  $epoch=[string]$old.cas_epoch.epoch_id
  $tail=@'

SET LOCAL v3_same_series.scope='V3_PAPER_SAME_SERIES_REBIND';
DO $deadline$ BEGIN IF clock_timestamp()>='__EXPIRY__'::timestamptz THEN RAISE EXCEPTION 'V3_REBIND_EXPIRED'; END IF; END $deadline$;
SELECT v3_cas_audit.rebind_paper_runtime_v1('__EPOCH__',convert_from(decode('__ENCODED__','base64'),'UTF8'),'__TRANSITION__','__APPROVAL__','__STOP__','__PACKET__')::text;
DO $deadline$ BEGIN IF clock_timestamp()>='__EXPIRY__'::timestamptz THEN RAISE EXCEPTION 'V3_REBIND_EXPIRED'; END IF; END $deadline$;
COMMIT;
'@
  $tail=$tail.Replace('__EXPIRY__',$expiry).Replace('__EPOCH__',$epoch).Replace('__ENCODED__',$encoded)
  $tail=$tail.Replace('__TRANSITION__',[string]$plan.transition_sha256).Replace('__APPROVAL__',[string]$Auth.approval_sha256)
  $sql += $tail.Replace('__STOP__',$stopSha).Replace('__PACKET__',[string]$plan.release_packet_sha256)
  Assert-V3PaperDeadline $ctx
  if(([datetimeoffset]::UtcNow-[datetimeoffset]::Parse([string]$reader.observed_at_utc)).TotalSeconds -gt 90){
   throw 'V3_REBIND_READER_STALE_BEFORE_DISPATCH_HOLD'
  }
  $null=Assert-V3SameSeriesHost $ctx $plan -Stopped
  Write-V3PaperReceipt $casLatch ([ordered]@{state='DISPATCH_UNKNOWN';approval_sha256=$Auth.approval_sha256;
   transition_sha256=$plan.transition_sha256;stop_receipt_sha256=$stopSha;release_packet_sha256=$plan.release_packet_sha256})
  $wire=Invoke-V3ReleasePg -Sql $sql -Password $PostgresPassword -Ca $CaFile
  $row=$wire|ConvertFrom-Json -ErrorAction Stop
  if([string]$row.kind -cne 'V3_SAME_SERIES_RUNTIME_REBIND_V1' -or
     [string]$row.series_id -cne [string]$t.series_id -or [string]$row.epoch_id -cne $epoch -or
     [string]$row.transition_sha256 -cne [string]$plan.transition_sha256 -or
     [string]$row.approval_sha256 -cne [string]$Auth.approval_sha256 -or
     [string]$row.stop_receipt_sha256 -cne $stopSha -or
     [string]$row.release_packet_sha256 -cne [string]$plan.release_packet_sha256){
   throw 'V3_REBIND_RESULT_UNKNOWN_NO_RETRY'
  }
  foreach($side in @('previous','next')){
   foreach($key in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
    if([string]$row.$side.$key -cne [string]$t.$side.$key){throw 'V3_REBIND_RESULT_UNKNOWN_NO_RETRY'}
   }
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
 $cas=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($base+'.cas.attempted.json'))
 if([string]$cas.state -cne 'DISPATCH_UNKNOWN'){throw 'V3_REBIND_POSTCOMMIT_CAS_LATCH_HOLD'}
 foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
  if([string]$cas.$key -cne [string]$rb.$key){throw 'V3_REBIND_POSTCOMMIT_CAS_LATCH_DRIFT'}
 }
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
 $age=([datetimeoffset]::UtcNow-[datetimeoffset]::Parse([string]$Reader.observed_at_utc)).TotalSeconds
 if($age -lt 0 -or $age -gt 90){throw 'V3_REBIND_PREPARE_READER_STALE_HOLD'}
 Write-V3PaperReceipt ($a.base+'.same-series.prepare.attempted.json') @{
  approval_sha256=$Context.authorization.approval_sha256;transition_sha256=$a.binding.transition_sha256}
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
    ($null -ne $Plan.PSObject.Properties['previous_failed_writer'] -and
     [string]$Plan.previous_failed_writer.kind -ceq 'V3_CLOUD_RELEASE_CLOCK_FAILED_PREDECESSOR_V1')){
  throw 'V3_REBIND_FAILED_ACTIVATION_FORWARD_ONLY_HOLD'
 }
 if([string]$Context.authorization.claims.scope -cne 'V3_PAPER_SAME_SERIES_PRECOMMIT_RESTORE' -or
    [IO.File]::Exists($Base+'.cas.attempted.json') -or
    [IO.File]::Exists($Base+'.same-series.prepare.attempted.json') -or
    [IO.File]::Exists($Base+'.activate.attempted.json')){throw 'V3_RESTORE_PRECOMMIT_ONLY_HOLD'}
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
  $pin=Assert-V3ReleaseAuthorityAdmission $admission $Plan.previous_admission_sha256 $old.repo_sha -UseExistingCadenceRead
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
  $age=([datetimeoffset]::UtcNow-[datetimeoffset]::Parse([string]$Reader.observed_at_utc)).TotalSeconds
  if($age -lt 0 -or $age -gt 90 -or [IO.File]::Exists($Base+'.cas.attempted.json')){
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
   $until=$startedAt.AddSeconds(150)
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
