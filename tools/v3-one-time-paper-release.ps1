function Get-V3PaperNativeModule {
 $path=Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1'
 $module=@(Get-Module v3-one-time-originalhost-release | Where-Object Path -IEQ $path)
 if($module.Count -ne 1){throw 'V3_PAPER_NATIVE_PACKAGE_MODULE_REQUIRED'}
 return $module[0]
}

# Productive Paper integration of the existing #99 operator. No new task,
# scheduler, database, writer or credential is created by this module.
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'

function Get-V3PaperReleaseInventory([string]$Root) {
 $out=Get-V3OneTimeReleaseArtifactInventory -PackageRoot $Root
 foreach($path in @('tools/v3-one-time-paper-release.ps1',
  'supabase/v3-cas-audit-stage4-followup-release.sql','supabase/v3-cas-audit-stage5-original-epoch-seal-INACTIVE.sql',
  'tools/v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1',
  'paper_evaluator/v3_paper_minipc_native_launcher_v1.py',
  'supabase/v3-experimental-paper-atomic-cas-INACTIVE-20261013.sql')){
  $out[$path]=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $Root $path) 1048576)
 }
 # New same-series artifacts are all-or-none. Historical packages without
 # either artifact keep their exact previous signed inventory.
 $rbPaths=@('tools/v3-one-time-paper-same-series.ps1','supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql')
 $present=@($rbPaths|Where-Object {Test-Path -LiteralPath (Join-Path $Root $_)})
 if($present.Count){
  if($present.Count -ne $rbPaths.Count){throw 'V3_REBIND_ARTIFACT_SET_HOLD'}
  foreach($rel in ($rbPaths+@('tools/v3_experimental_paper_technical_gate.py'))){
   $out[$rel]=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $Root $rel) 1048576)
  }
 }
 # New packages bind the installed operator and its direct maintenance entry
 # points. Earlier signed packages retain their original inventory.
 $entry='tools/v3-paper-operation.ps1'
 if(Test-Path -LiteralPath (Join-Path $Root $entry) -PathType Leaf){
  foreach($rel in @($entry,'tools/install-minipc-runtime-supervisor.ps1',
   'tools/repair-minipc-v3-observer-28h-health-signal.ps1','tools/install-minipc-status-sync.ps1',
   'tools/uninstall-minipc-status-sync.ps1')){
   $out[$rel]=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $Root $rel) 1048576)
  }
 }
 return $out
}
function Read-V3PaperPinnedJson([string]$Path,[string]$Sha) {
 $bytes=Read-V3ReleaseLocalBytes $Path
 if($Sha -cnotmatch '^[a-f0-9]{64}$' -or (Get-V3ReleaseSha256 $bytes) -cne $Sha){throw 'V3_PAPER_PINNED_BYTES_HOLD'}
 return ([Text.UTF8Encoding]::new($false,$true).GetString($bytes)|ConvertFrom-Json -ErrorAction Stop)
}
function Assert-V3PaperRuntimeSpec([object]$Spec,[object]$Plan) {
 $phaseMatchesKind=(
  ([string]$Spec.kind -ceq 'V3_NATIVE_RELEASE_RUNTIME_SPEC_V1' -and
   [string]$Spec.phase -cin @('FIRST_SCANNER_MODEL_P4','FOLLOWUP_6H24H72H','CLOUD_RECEIPT_ACK')) -or
  ([string]$Spec.kind -cin @('V3_NATIVE_REPEATED_PAPER_RUNTIME_SPEC_V1','V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1') -and
   [string]$Spec.phase -ceq 'REPEATED_PAPER' -and
   $null -eq $Spec.candidate -and $null -eq $Spec.preflight))
 if(-not $phaseMatchesKind -or
    [string]$Spec.series_id -cne [string]$Plan.series_id -or
    [string]$Spec.repo_sha -cne [string]$Plan.repo_sha -or
    [string]$Spec.bundle_sha256 -cne [string]$Plan.bundle_sha256 -or
    [string]$Spec.strategy_sha256 -cne [string]$Plan.strategy_sha256){
  throw 'V3_PAPER_RUNTIME_SPEC_BINDING_HOLD'
 }
}
function Write-V3PaperReceipt([string]$Path,[object]$Value) {
 $bytes=[Text.UTF8Encoding]::new($false).GetBytes(($Value|ConvertTo-Json -Depth 24 -Compress))
 $f=[IO.File]::Open($Path,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::Read)
 try{$f.Write($bytes,0,$bytes.Length);$f.Flush($true)}finally{$f.Dispose()}
}
function Assert-V3PaperDeadline([object]$Context) {
 if($null -ne $Context.authorization.expires_at -and [datetimeoffset]::UtcNow -ge $Context.authorization.expires_at){throw 'V3_PAPER_AUTHORIZATION_EXPIRED_FENCE_PRESERVED'}
}
function Read-V3PaperIndependentReceipt([object]$Context,[string]$Json,[string]$Cms,[string]$ExpectedSha256,[switch]$CurrentObservation) {
 $raw=Read-V3ReleaseLocalBytes $Json
 if($ExpectedSha256 -and (Get-V3ReleaseSha256 $raw) -cne $ExpectedSha256){throw 'V3_PAPER_INDEPENDENT_RECEIPT_BYTES_DRIFT'}
 Assert-V3ReleaseCms $raw (Read-V3ReleaseLocalBytes $Cms 32768) $Context.authorization.claims.bindings.reader_certificate_sha256
 $r=[Text.UTF8Encoding]::new($false,$true).GetString($raw)|ConvertFrom-Json -ErrorAction Stop
 $at=[datetimeoffset]::Parse([string]$r.observed_at_utc,[Globalization.CultureInfo]::InvariantCulture)
 $now=[datetimeoffset]::UtcNow
 $fresh=0 -le ($now-$at).TotalSeconds -and ($now-$at).TotalSeconds -le 90
 if(-not $CurrentObservation -and $Context.authorization.claims.PSObject.Properties['scope'] -and
    $Context.authorization.claims.scope -cin @('V3_PAPER_RUNTIME_REPEATED','V3_PAPER_RUNTIME_UNTIL_REVOKED')){
  # Same-series activation verifies the current Cloud state before
  # enabling the Writer. A running lease must still pin the exact CMS receipt.
  $fresh=$at -le $now -and
   ($Context.authorization.claims.bindings.PSObject.Properties['same_series_runtime_transition_binding'] -or
    [math]::Abs(($Context.authorization.not_before-$at).TotalSeconds) -le 90) -and
   (Get-V3ReleaseSha256 $raw) -ceq [string]$Context.authorization.claims.bindings.host_receipt_sha256
 }
 if(-not $CurrentObservation -and [string]$Context.authorization.claims.scope -ceq 'V3_PAPER_SAME_SERIES_PREPARE_START'){
  # This phase only stages the disabled Task. Activation performs the
  # current Cloud/Task/Fence checks before enabling the Writer.
  $fresh=$at -le $now
 }
 $expectedCasCommit=$Context.commit
 $rbProperty=$Context.authorization.claims.bindings.PSObject.Properties['same_series_runtime_transition_binding']
 if($null -ne $rbProperty){
  $rb=$rbProperty.Value
  if([string]$Context.authorization.claims.scope -cnotin @('V3_PAPER_RUNTIME_UNTIL_REVOKED','V3_PAPER_ACTIVATE','V3_PAPER_SAME_SERIES_PREPARE_START') -or
     $null -eq $rb -or [string]$rb.historical_cas_commit -cnotmatch '^[a-f0-9]{40}$' -or
     [string]$r.kind -cne 'V3_PAPER_RELEASE_EPOCH_READER_V1' -or
     [string]$r.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' -or
     [string]$r.repo_sha -cne $Context.commit -or
     [string]$r.same_series_runtime_transition.kind -cne 'V3_SAME_SERIES_RUNTIME_TRANSITION_V1' -or
     [string]$r.same_series_runtime_transition.next.repo_sha -cne $Context.commit){
   throw 'V3_PAPER_INDEPENDENT_RUNTIME_TRANSITION_HOLD'
  }
  foreach($key in @('transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   $wireKey=if($key -ceq 'transition_sha256'){'runtime_transition_sha256'}else{'runtime_transition_'+$key}
   if([string]$rb.$key -cnotmatch '^[a-f0-9]{64}$' -or [string]$r.$wireKey -cne [string]$rb.$key){
    throw 'V3_PAPER_INDEPENDENT_RUNTIME_TRANSITION_BINDING_HOLD'
   }
  }
  $expectedCasCommit=[string]$rb.historical_cas_commit
 }elseif($r.PSObject.Properties['same_series_runtime_transition']){
  throw 'V3_PAPER_INDEPENDENT_UNEXPECTED_RUNTIME_TRANSITION_HOLD'
 }
 if(-not $fresh -or [string]$r.release_commit -cne $expectedCasCommit -or
    [string]$r.release_id -cne $Context.authorization.claims.release_id -or
    [string]$r.plan_sha256 -cne $Context.authorization.claims.bindings.plan_sha256){throw 'V3_PAPER_INDEPENDENT_CURRENT_RECEIPT_HOLD'}
 return $r
}
function Get-V3PaperRepeatedStart([object]$Context,[object]$Spec,[object]$CloudReceipt) {
 $plan=$Context.plan
 $config=$plan.cas_request.new_v3_config
 $auth=$Context.authorization
 $unbounded=[string]$Spec.kind -ceq 'V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1'
 if($unbounded -ne ([string]$auth.claims.scope -ceq 'V3_PAPER_RUNTIME_UNTIL_REVOKED')){throw 'V3_PAPER_RUNTIME_SCOPE_DRIFT'}
 $Receipt=$auth.claims.bindings.start_authority
 if($Receipt -isnot [pscustomobject] -or [string]$CloudReceipt.kind -cne 'V3_PAPER_RELEASE_EPOCH_READER_V1' -or
    [string]$CloudReceipt.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' -or
    [string]$CloudReceipt.repo_sha -cne $Context.commit -or
    [string]$CloudReceipt.successor_series_id -cne [string]$plan.series_id -or
    [string]$CloudReceipt.bundle_sha256 -cne [string]$plan.bundle_sha256 -or
    [string]$CloudReceipt.strategy_sha256 -cne [string]$plan.strategy_sha256){
  throw 'V3_PAPER_RUNTIME_START_CLOUD_RECEIPT_HOLD'
 }
 foreach($key in @('preinvoke_epoch_id','preinvoke_intent_id','preinvoke_request_sha256',
   'preinvoke_source_sha256','preinvoke_fence_sha256','preinvoke_inhibit_receipt_sha256')){
  if(-not [string]$config.$key -or [string]$CloudReceipt.$key -cne [string]$config.$key){
   throw 'V3_PAPER_RUNTIME_START_CAS_BINDING_HOLD'
  }
 }
 $packetBytes=Read-V3ReleaseLocalBytes $Spec.release_packet 1048576
 $packet=[Text.UTF8Encoding]::new($false,$true).GetString($packetBytes)|ConvertFrom-Json -ErrorAction Stop
 $planRb=$plan.PSObject.Properties['same_series_runtime_transition_binding']
 $authRb=$auth.claims.bindings.PSObject.Properties['same_series_runtime_transition_binding']
 $packetRb=$packet.PSObject.Properties['same_series_runtime_transition']
 if($null -ne $planRb -or $null -ne $authRb -or $null -ne $packetRb){
  if(-not $unbounded -or $null -eq $planRb -or $null -eq $authRb -or $null -eq $packetRb -or
     $null -eq $planRb.Value -or $null -eq $authRb.Value -or $null -eq $packetRb.Value -or
     $packet.PSObject.Properties['historical_proof_reuse']){
   throw 'V3_PAPER_RUNTIME_START_TRANSITION_SCOPE_HOLD'
  }
  foreach($key in @('historical_cas_commit','transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256')){
   if([string]$planRb.Value.$key -cne [string]$authRb.Value.$key){
    throw 'V3_PAPER_RUNTIME_START_TRANSITION_PLAN_HOLD'
   }
  }
  if([string]$authRb.Value.release_packet_sha256 -cne [string]$Receipt.runtime_release_packet_file_sha256){
   throw 'V3_PAPER_RUNTIME_START_TRANSITION_PACKET_HOLD'
  }
  $ct=$CloudReceipt.same_series_runtime_transition
  $pt=$packetRb.Value
  foreach($key in @('kind','series_id','previous_release_packet_sha256','rollback_bundle_sha256')){
   if(-not [string]$pt.$key -or [string]$ct.$key -cne [string]$pt.$key){
    throw 'V3_PAPER_RUNTIME_START_TRANSITION_EVIDENCE_HOLD'
   }
  }
  foreach($side in @('previous','next')){
   foreach($key in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
    if(-not [string]$pt.$side.$key -or [string]$ct.$side.$key -cne [string]$pt.$side.$key){
     throw 'V3_PAPER_RUNTIME_START_TRANSITION_IDENTITY_HOLD'
    }
   }
  }
  if([string]$pt.kind -cne 'V3_SAME_SERIES_RUNTIME_TRANSITION_V1' -or
     [string]$pt.series_id -cne [string]$plan.series_id -or
     [string]$pt.next.repo_sha -cne $Context.commit -or
     [string]$pt.next.bundle_sha256 -cne [string]$plan.bundle_sha256 -or
     [string]$pt.next.strategy_sha256 -cne [string]$plan.strategy_sha256){
   throw 'V3_PAPER_RUNTIME_START_TRANSITION_SUCCESSOR_HOLD'
  }
 }
 $assignment=$Receipt.successor_series_assignment
 if([string]$Receipt.native_task_action_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$Receipt.native_task_launcher_file_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$Receipt.runtime_release_packet_file_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    (Get-V3ReleaseSha256 $packetBytes) -cne [string]$Receipt.runtime_release_packet_file_sha256 -or
    [string]$packet.primary_decision_route -cne 'FREE_RULE_P4' -or
    [string]$assignment.successor_series_id -cne [string]$plan.series_id -or
    [string]$assignment.repo_sha -cne $Context.commit -or
    [string]$assignment.code_fingerprint_sha256 -cne [string]$plan.bundle_sha256 -or
    [string]$assignment.strategy_fingerprint_sha256 -cne [string]$plan.strategy_sha256){
  throw 'V3_PAPER_RUNTIME_START_PROOF_BINDING_HOLD'
 }
 $research=$packet.bounded_research_scope
 if($unbounded){
  if($null -eq $research -or -not $research.PSObject.Properties['max_observation_days'] -or
     -not $research.PSObject.Properties['max_candidates'] -or
     $null -ne $research.max_observation_days -or $null -ne $research.max_candidates){
   throw 'V3_PAPER_RUNTIME_START_OBSERVATION_WINDOW_HOLD'
  }
 }elseif(($research.max_candidates -isnot [int] -and $research.max_candidates -isnot [long]) -or
    $research.max_candidates -notin (1..500) -or
    ($research.max_observation_days -isnot [int] -and $research.max_observation_days -isnot [long]) -or
    $research.max_observation_days -notin (1..21) -or
    ($auth.expires_at-$auth.not_before).TotalDays -gt $research.max_observation_days){
  throw 'V3_PAPER_RUNTIME_START_OBSERVATION_WINDOW_HOLD'
 }
 if($Receipt.paper_only -isnot [bool] -or -not $Receipt.paper_only){throw 'V3_PAPER_RUNTIME_START_ORIGINAL_PROOF_HOLD'}
 if($Receipt.real_money_actions -isnot [bool] -or $Receipt.real_money_actions){
  throw 'V3_PAPER_RUNTIME_START_ORIGINAL_PROOF_HOLD'
 }
 Assert-V3PaperDeadline $Context
 # Use a literal JSON null for an authenticated unbounded lease; an empty
 # PowerShell statement result is not the wire representation of no expiry.
 $lease=[ordered]@{
  scope=$auth.claims.scope;approval_sha256=$auth.approval_sha256
  not_before_utc=$auth.not_before.ToUniversalTime().ToString('o')
  expires_at_utc=$null;runtime_spec=$Spec
 }
 if(-not $unbounded){$lease['expires_at_utc']=$auth.expires_at.ToUniversalTime().ToString('o')}
 return $lease
}
function Get-V3PaperTaskActionSha256([object]$Action) {
 $bytes=[Text.Encoding]::UTF8.GetBytes([string]$Action.Execute+[char]0+[string]$Action.Arguments+[char]0+[string]$Action.WorkingDirectory)
 return (Get-V3ReleaseSha256 $bytes)
}
function Assert-V3PaperNoCompetingTasks {
 $writers=@(Get-ScheduledTask -ErrorAction Stop | Where-Object {
  $_.TaskName -match '^CryptoMiniPC-V3.*(Paper|Writer)' -and
  ($_.TaskName -cne 'CryptoMiniPC-V3PaperSingleWriter' -or $_.TaskPath -cne '\') -and
  [string]$_.State -cne 'Disabled'
 })
 if($writers.Count){throw 'V3_PAPER_COMPETING_NATIVE_WRITER_HOLD'}
}
# Windows venv starts a pinned interpreter proxy and a pinned base worker.
# Reuse the exact executable pins and argument/birth checks of the physical
# readiness observer. Two unrelated launchers never form one logical writer.
function Get-V3PaperNativeWriterProcesses {
 $workers=@()
 foreach($p in @(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction Stop)){
  if([string]::IsNullOrWhiteSpace($p.CommandLine)){
   if(@(Get-CimInstance Win32_Process -Filter "ProcessId=$($p.ProcessId)" -ErrorAction Stop).Count){
    throw 'V3_REBIND_UNKNOWN_PYTHON_PROCESS_HOLD'
   }
   continue
  }
  if($p.CommandLine -like '*v3_paper_minipc_native_launcher_v1*'){$workers+=@($p)}
 }
 return $workers
}
function Get-V3PaperNativeWriterIdentity([object]$Action,[int]$HeartbeatPid,
 [datetimeoffset]$HeartbeatAt,[datetimeoffset]$StartedAt=[datetimeoffset]::MinValue) {
 $venv='C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe'
 $python='C:\Users\ADMIN\AppData\Local\Programs\Python\Python313\python.exe'
 $arguments=[string]$Action.Arguments
 if([string]$Action.Execute -ine $venv -or [string]::IsNullOrWhiteSpace($arguments) -or
    $HeartbeatPid -le 0 -or $HeartbeatAt -gt [datetimeoffset]::UtcNow){return}
 $rows=@(Get-V3PaperNativeWriterProcesses)
 if($rows.Count -ne 2){return}
 $parents=@($rows|Where-Object {$_.ExecutablePath -ieq $venv})
 $children=@($rows|Where-Object {$_.ExecutablePath -ieq $python -and $_.ProcessId -eq $HeartbeatPid})
 if($parents.Count -ne 1 -or $children.Count -ne 1){return}
 $parent=$parents[0];$child=$children[0]
 if($parent.ProcessId -le 0 -or $parent.ProcessId -eq $child.ProcessId -or
    $child.ParentProcessId -ne $parent.ProcessId -or $parent.ParentProcessId -eq $child.ProcessId -or
    $null -eq $parent.CreationDate -or $null -eq $child.CreationDate -or
    [datetimeoffset]$parent.CreationDate -lt $StartedAt -or
    [datetimeoffset]$parent.CreationDate -gt [datetimeoffset]$child.CreationDate -or
    [datetimeoffset]$child.CreationDate -gt $HeartbeatAt){return}
 foreach($row in @($parent,$child)){
  if([string]$row.CommandLine -notmatch '^(?:"[^"]+"|[^\s"]+) (.*)$' -or
     $Matches[1] -cne $arguments){return}
 }
 $venvPin='72b29481593c5da37c99248c82777fbfb56217ea7809b771bc760d0a9ecb179b'
 $pythonPin='85b71d8c6ec1905935f74be0c9869aae198d00e98f39df699ec66f9c5a84cecd'
 if((Get-FileHash -LiteralPath $venv -Algorithm SHA256 -ErrorAction Stop).Hash -ine $venvPin -or
    (Get-FileHash -LiteralPath $python -Algorithm SHA256 -ErrorAction Stop).Hash -ine $pythonPin){return}
 # Fresh complete inventory rejects a third process and PID recycling/drift.
 $again=@(Get-V3PaperNativeWriterProcesses)
 if($again.Count -ne 2){return}
 foreach($row in @($parent,$child)){
  $match=@($again|Where-Object {$_.ProcessId -eq $row.ProcessId})
  if($match.Count -ne 1 -or $match[0].CreationDate -ne $row.CreationDate -or
     $match[0].ParentProcessId -ne $row.ParentProcessId -or
     $match[0].ExecutablePath -ine $row.ExecutablePath -or
     $match[0].CommandLine -cne $row.CommandLine){return}
 }
 if((Get-FileHash -LiteralPath $venv -Algorithm SHA256 -ErrorAction Stop).Hash -ine $venvPin -or
    (Get-FileHash -LiteralPath $python -Algorithm SHA256 -ErrorAction Stop).Hash -ine $pythonPin){return}
 return [pscustomobject]@{launcher_pid=[int]$parent.ProcessId;worker_pid=[int]$child.ProcessId;
  launcher_started_at_utc=([datetimeoffset]$parent.CreationDate).ToUniversalTime().ToString('o');
  worker_started_at_utc=([datetimeoffset]$child.CreationDate).ToUniversalTime().ToString('o')}
}
# A running task is not progress. Give the existing bounded native inputs and
# several ordinary cycles ample time. Either recent completed protection or
# ACK/authorized cycle counts as work; heartbeat refresh alone does not.
function Get-V3PaperStallReason($Heartbeat,$Info,[datetimeoffset]$Now) {
 if($null -eq $Info -or $null -eq $Info.LastRunTime){return}
 try{$last=[datetimeoffset]$Info.LastRunTime}catch{return}
 if($last -gt $Now -or ($Now-$last).TotalSeconds -lt 900){return}
 if($null -eq $Heartbeat){return 'NO_STARTUP_HEARTBEAT'}
 try{$at=[datetimeoffset]$Heartbeat.checked_at_utc}catch{return}
 if($at -gt $Now){return}
 if($at -lt $last){return 'NO_CURRENT_PROCESS_HEARTBEAT'}
 if([string]$Heartbeat.status -ceq 'STOPPED_BY_OPERATOR'){return}
 if(($Now-$at).TotalSeconds -ge 900){return 'HEARTBEAT_STALLED'}
 # Retry deadlines are diagnostics, not work. The original 900-second
 # progress window already allows ordinary bounded transient failures.
 $latest=$last
 $progress=$Heartbeat.PSObject.Properties['work_progress']
 if($progress -and $null -ne $progress.Value){
  foreach($name in @('position_sweep_completed_at_utc','ack_cycle_completed_at_utc','authorized_cycle_completed_at_utc')){
   $stamp=$progress.Value.PSObject.Properties[$name]
   if($stamp -and $null -ne $stamp.Value){
    try{$done=[datetimeoffset]$stamp.Value}catch{return}
    if($done -gt $at){return}
    if($done -gt $latest){$latest=$done}
   }
  }
 }
 if(($Now-$latest).TotalSeconds -ge 900){return 'CORE_WORK_PROGRESS_STALLED'}
}

function Get-V3PaperTimedOutStopRequest($Anchor,$Info,$Plan,[string]$ApprovalSha,[string]$State,[datetimeoffset]$Now) {
 if($null -eq $Anchor -or $Anchor.pid -le 0 -or
    [datetimeoffset]$Anchor.last_run_utc -ne [datetimeoffset]$Info.LastRunTime -or
    [datetimeoffset]$Anchor.worker_started_at_utc -lt ([datetimeoffset]$Info.LastRunTime).AddSeconds(-2)){
  throw 'V3_RECOVERY_STOP_ORIGINAL_INSTANCE_HOLD'
 }
 $path=Join-Path $State ('v3-paper-routine-stop-'+[int]$Anchor.pid+'.json')
 $raw=Read-V3ReleaseLocalBytes $path 16384
 $request=Read-V3ReleaseJson -ObjectScopedKeys $raw
 $at=[datetimeoffset]$request.requested_at_utc
 if([string]$request.kind -cne 'V3_PAPER_ROUTINE_STOP_REQUEST_V1' -or
    $request.pid -ne $Anchor.pid -or [string]$request.series_id -cne [string]$Plan.series_id -or
    [string]$request.release_commit -cne [string]$Plan.repo_sha -or
    [string]$request.runtime_approval_sha256 -cne $ApprovalSha -or
    $at -lt [datetimeoffset]$Anchor.worker_started_at_utc -or
    $at -lt [datetimeoffset]$Anchor.requested_at_utc -or ($Now-$at).TotalSeconds -lt 125){
  throw 'V3_RECOVERY_STOP_REQUEST_HOLD'
 }
 return (Get-V3ReleaseSha256 $raw)
}

# A recovery termination is NOT a clean operator STOP and does not assert an
# ACK drain. All durable Paper effects use immutable atomic originals and the
# next authorized writer folds the journal/ACK before effects. Hold exact OS
# process handles, not reusable PIDs; the scheduled task has no restart-on-exit.
function Stop-V3PaperStalledWriter($Task,$Info,$Heartbeat,$Context,[string]$State,[byte[]]$HeartbeatRaw,$StopAnchor=$null,[string]$StopApprovalSha='') {
 $now=[datetimeoffset]::UtcNow
 $explicitStop=$null -ne $StopAnchor
 $requestPin=if($explicitStop){Get-V3PaperTimedOutStopRequest $StopAnchor $Info $Context.plan $StopApprovalSha $State $now}
 if([string]$Task.State -cnotin @('Running','Ready') -or (-not $explicitStop -and -not (Get-V3PaperStallReason $Heartbeat $Info $now))){
  throw 'V3_AUTO_STALL_PROGRESS_RECOVERED'
 }
 $action=$Task.Actions[0];$actionPin=Get-V3PaperTaskActionSha256 $action
 $last=[datetimeoffset]$Info.LastRunTime
 # Independent signed-action discovery, including a stalled proxy before
 # worker creation or an orphan left by an interrupted scheduler stop.
 $rows=@(Get-V3PaperNativeWriterProcesses)
 $base=@($rows|Where-Object {$_.ExecutablePath -ieq 'C:\Users\ADMIN\AppData\Local\Programs\Python\Python313\python.exe'})
 $members=@()
 if($rows.Count -eq 2 -and $base.Count -eq 1){
  $identity=Get-V3PaperNativeWriterIdentity $action ([int]$base[0].ProcessId) $now ($last.AddSeconds(-2))
  if($null -eq $identity){throw 'V3_AUTO_STALL_PROCESS_IDENTITY_HOLD'}
  if($explicitStop -and ($identity.worker_pid -ne $StopAnchor.pid -or
     [datetimeoffset]$identity.worker_started_at_utc -ne [datetimeoffset]$StopAnchor.worker_started_at_utc)){
   throw 'V3_RECOVERY_STOP_ORIGINAL_INSTANCE_HOLD'
  }
  $members=@(@{pid=$identity.worker_pid;born=$identity.worker_started_at_utc},@{pid=$identity.launcher_pid;born=$identity.launcher_started_at_utc})
 }elseif($rows.Count -eq 1){
  $row=$rows[0]
  $pin=switch -Regex ([string]$row.ExecutablePath){
   '^C:\\Users\\ADMIN\\Trading\\Runtime\\kraken-eur-scanner-venv\\Scripts\\python\.exe$' {'72b29481593c5da37c99248c82777fbfb56217ea7809b771bc760d0a9ecb179b'}
   '^C:\\Users\\ADMIN\\AppData\\Local\\Programs\\Python\\Python313\\python\.exe$' {'85b71d8c6ec1905935f74be0c9869aae198d00e98f39df699ec66f9c5a84cecd'}
  }
  if(-not $pin -or $row.ProcessId -le 0 -or $null -eq $row.CreationDate -or
     [datetimeoffset]$row.CreationDate -lt $last.AddSeconds(-2) -or [datetimeoffset]$row.CreationDate -gt $now -or
     [string]$row.CommandLine -notmatch '^(?:"[^"]+"|[^\s"]+) (.*)$' -or
     $Matches[1] -cne [string]$action.Arguments -or
     (Get-FileHash -LiteralPath $row.ExecutablePath -Algorithm SHA256 -ErrorAction Stop).Hash -ine $pin){
   throw 'V3_AUTO_STALL_PROCESS_IDENTITY_HOLD'
  }
  if($explicitStop -and ($row.ProcessId -ne $StopAnchor.pid -or
     [datetimeoffset]$row.CreationDate -ne [datetimeoffset]$StopAnchor.worker_started_at_utc)){
   throw 'V3_RECOVERY_STOP_ORIGINAL_INSTANCE_HOLD'
  }
  $members=@(@{pid=[int]$row.ProcessId;born=([datetimeoffset]$row.CreationDate).ToUniversalTime().ToString('o')})
 }elseif($rows.Count -ne 0){throw 'V3_AUTO_STALL_PROCESS_IDENTITY_HOLD'}
 if($base.Count -eq 1 -and $null -ne $Heartbeat -and [datetimeoffset]$Heartbeat.checked_at_utc -ge $last -and
    [int]$Heartbeat.pid -ne [int]$base[0].ProcessId){throw 'V3_AUTO_STALL_HEARTBEAT_PROCESS_HOLD'}
 $handles=@()
 try{
  foreach($member in $members){
   $proc=Get-Process -Id $member.pid -ErrorAction Stop
   $null=$proc.Handle
   $handles+=@($proc)
   if($proc.HasExited -or [math]::Abs(($proc.StartTime.ToUniversalTime()-([datetimeoffset]$member.born).UtcDateTime).TotalMilliseconds) -gt 20){
    throw 'V3_AUTO_STALL_PROCESS_BIRTH_HOLD'
   }
  }
  $current=Get-ScheduledTask -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop
  $currentInfo=Get-ScheduledTaskInfo -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop
  $hbPath=Join-Path $State 'v3-paper-single-writer-heartbeat.json'
  if([string]$current.State -cne [string]$Task.State -or @($current.Actions).Count -ne 1 -or
     (Get-V3PaperTaskActionSha256 $current.Actions[0]) -cne $actionPin -or $currentInfo.LastRunTime -ne $Info.LastRunTime -or
     (-not $explicitStop -and (($null -ne $HeartbeatRaw -and (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $hbPath)) -cne (Get-V3ReleaseSha256 $HeartbeatRaw)) -or
     ($null -eq $HeartbeatRaw -and (Test-Path -LiteralPath $hbPath -ErrorAction Stop)) -or
     (Test-V3PaperAutomaticStopPending $State $Context))) -or
     ($explicitStop -and (Get-V3PaperTimedOutStopRequest $StopAnchor $currentInfo $Context.plan $StopApprovalSha $State ([datetimeoffset]::UtcNow)) -cne $requestPin)){
   throw 'V3_AUTO_STALL_ORIGINAL_DRIFT_HOLD'
  }
  $null=Assert-V3PaperFence $Context @('CLOUD_COMMITTED')
  Assert-V3PaperNoCompetingTasks
  Assert-V3PaperDeadline $Context
  $again=@(Get-V3PaperNativeWriterProcesses)
  if($again.Count -ne $members.Count -or ($members.Count -gt 0 -and @($again|Where-Object {$_.ProcessId -notin @($members.pid)}).Count) -or
     @($handles|Where-Object {$_.HasExited}).Count){
   throw 'V3_AUTO_STALL_PROCESS_SET_DRIFT'
  }
  if((-not $explicitStop -and (($null -ne $HeartbeatRaw -and (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $hbPath)) -cne (Get-V3ReleaseSha256 $HeartbeatRaw)) -or
     ($null -eq $HeartbeatRaw -and (Test-Path -LiteralPath $hbPath -ErrorAction Stop)))) -or
     ($explicitStop -and (Get-V3PaperTimedOutStopRequest $StopAnchor $currentInfo $Context.plan $StopApprovalSha $State ([datetimeoffset]::UtcNow)) -cne $requestPin)){throw 'V3_AUTO_STALL_ORIGINAL_DRIFT_HOLD'}
  # The worker may be inside a file or HTTP transaction. Do not mark the
  # transaction completed. Kernel handles bind termination to these originals.
  try{if([string]$current.State -ceq 'Running'){Stop-ScheduledTask -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop}}catch{
   # An uncertain scheduler result is not process freedom. Resolve only the
   # confirmed original handles; the final task/process readback is mandatory.
   $current=Get-ScheduledTask -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop
   if(@($current.Actions).Count -ne 1 -or (Get-V3PaperTaskActionSha256 $current.Actions[0]) -cne $actionPin){throw}
  }
  foreach($proc in $handles){
   if(-not $proc.HasExited){$proc.Kill()}
   if(-not $proc.WaitForExit(10000)){throw 'V3_AUTO_STALL_PROCESS_EXIT_UNCONFIRMED'}
  }
  # The old read-only PowerShell readbacks cannot perform journal/ACK effects.
  # Native writer absence is independently checked, including any replacement.
  $clock=[Diagnostics.Stopwatch]::StartNew()
  do{
   $current=Get-ScheduledTask -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop
   if(@($current.Actions).Count -ne 1 -or (Get-V3PaperTaskActionSha256 $current.Actions[0]) -cne $actionPin){
    throw 'V3_AUTO_STALL_TASK_ACTION_DRIFT'
   }
   if([string]$current.State -ceq 'Ready' -and @(Get-V3PaperNativeWriterProcesses).Count -eq 0){return}
   Start-Sleep -Seconds 1
  }while($clock.Elapsed.TotalSeconds -lt 30)
  throw 'V3_AUTO_STALL_PROCESS_FREEDOM_HOLD'
 }finally{foreach($proc in $handles){$proc.Dispose()}}
}
# This exact cycle is emitted only after the native signed position sweep,
# fresh-quote protection check, eligible pending research and receipt ACK.
# It is not a general exception for degraded, HOLD or expired writers.
function Test-V3PaperDeferredFollowupStartHeartbeat([object]$Heartbeat) {
 return ($null -ne $Heartbeat -and
  $null -ne $Heartbeat.PSObject.Properties['status'] -and
  $null -ne $Heartbeat.PSObject.Properties['cycle_status'] -and
  $null -ne $Heartbeat.PSObject.Properties['operating_level'] -and
  [string]$Heartbeat.status -ceq 'DEGRADED_SCANNER_INPUT' -and
  [string]$Heartbeat.cycle_status -ceq 'FOLLOWUP_DEFERRED_MODEL_NOT_FINAL' -and
  ($Heartbeat.operating_level -is [int] -or $Heartbeat.operating_level -is [long]) -and
  $Heartbeat.operating_level -eq 3)
}
# Liveness is not functional health. Use the existing native heartbeat
# states, never a particular failed cycle or historical release as authority.
function Test-V3PaperActiveHeartbeatState($Heartbeat) {
 if($null -eq $Heartbeat -or -not $Heartbeat.PSObject.Properties['status'] -or
    -not $Heartbeat.PSObject.Properties['operating_level'] -or
    ($Heartbeat.operating_level -isnot [int] -and $Heartbeat.operating_level -isnot [long])){return $false}
 if([string]$Heartbeat.status -ceq 'HEALTHY'){return ($Heartbeat.operating_level -in @(1,2))}
 return ($Heartbeat.operating_level -eq 3 -and [string]$Heartbeat.status -cin @(
  'DEGRADED_SCANNER_INPUT','DEGRADED_FOLLOWUP_SOURCE','DEGRADED_CLOUD_READ','DEGRADED_CLOUD_ACK','DEGRADED_AUTHORITY_READ'))
}
function Test-V3PaperHeartbeatBinding($Heartbeat,$Plan,[string]$Commit,[string]$ApprovalSha,$ExpiresAt) {
 if($null -eq $Heartbeat){return $false}
 foreach($key in @('kind','series_id','release_repo_sha','runtime_bundle_sha256','strategy_sha256','runtime_approval_sha256',
    'expires_at_utc','pid','paper_only','orders','real_money_actions','checked_at_utc')){
  if(-not $Heartbeat.PSObject.Properties[$key]){return $false}
 }
 if([string]$Heartbeat.kind -cne 'V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1' -or
    [string]$Heartbeat.series_id -cne [string]$Plan.series_id -or
    [string]$Heartbeat.release_repo_sha -cne $Commit -or
    [string]$Heartbeat.runtime_bundle_sha256 -cne [string]$Plan.bundle_sha256 -or
    [string]$Heartbeat.strategy_sha256 -cne [string]$Plan.strategy_sha256 -or
    [string]$Heartbeat.runtime_approval_sha256 -cne $ApprovalSha -or
    ($Heartbeat.pid -isnot [int] -and $Heartbeat.pid -isnot [long]) -or $Heartbeat.pid -le 0 -or
    $Heartbeat.paper_only -isnot [bool] -or -not $Heartbeat.paper_only -or
    $Heartbeat.orders -isnot [bool] -or $Heartbeat.orders -or
    $Heartbeat.real_money_actions -isnot [bool] -or $Heartbeat.real_money_actions){return $false}
 if($null -eq $ExpiresAt){
  return ($null -eq $Heartbeat.expires_at_utc -and $Heartbeat.PSObject.Properties['runtime_scope'] -and
   [string]$Heartbeat.runtime_scope -ceq 'V3_PAPER_RUNTIME_UNTIL_REVOKED')
 }
 return ($null -ne $Heartbeat.expires_at_utc -and [datetimeoffset]$Heartbeat.expires_at_utc -eq $ExpiresAt)
}
# Physical observation only. The caller verifies signed task/fence/authority;
# the direct process pair and exact heartbeat are newer than a supervisor's
# periodic interpretation of the same files. No HEALTHY-only start veto.
function Get-V3PaperLiveWriterIdentity($Action,$Heartbeat,$Plan,[string]$Commit,[string]$ApprovalSha,$ExpiresAt,
 [datetimeoffset]$StartedAt=[datetimeoffset]::MinValue,[int]$MaxAgeSeconds=180) {
 if(-not (Test-V3PaperActiveHeartbeatState $Heartbeat) -or
    -not (Test-V3PaperHeartbeatBinding $Heartbeat $Plan $Commit $ApprovalSha $ExpiresAt)){return}
 if($null -ne $ExpiresAt -and [datetimeoffset]::UtcNow -ge $ExpiresAt){return}
 $at=[datetimeoffset]$Heartbeat.checked_at_utc
 $age=([datetimeoffset]::UtcNow-$at).TotalSeconds
 if($at -lt $StartedAt -or $age -lt 0 -or $age -gt $MaxAgeSeconds){return}
 Get-V3PaperNativeWriterIdentity $Action ([int]$Heartbeat.pid) $at $StartedAt
}
function Get-V3PaperBoundStopIdentity($Action,$Heartbeat,$Plan,[string]$ApprovalSha,$Info) {
 # The signed task and independently observed process pair authorize stopping
 # the original instance even when the ordinary heartbeat cannot prove health.
 $last=([datetimeoffset]$Info.LastRunTime).AddSeconds(-2)
 $identity=Get-V3PaperLiveWriterIdentity $Action $Heartbeat $Plan ([string]$Plan.repo_sha) $ApprovalSha $null $last
 if($null -ne $identity){return $identity}
 $rows=@(Get-V3PaperNativeWriterProcesses)
 $workers=@($rows|Where-Object {$_.ExecutablePath -ieq 'C:\Users\ADMIN\AppData\Local\Programs\Python\Python313\python.exe'})
 if($rows.Count -ne 2 -or $workers.Count -ne 1){return}
 Get-V3PaperNativeWriterIdentity $Action ([int]$workers[0].ProcessId) ([datetimeoffset]::UtcNow) $last
}
# Observation budget is deliberately separate from proof freshness and the
# signed effectful authorization deadline. Never restart on timeout.
function Get-V3PaperStartObservationSeconds {return 600}
function Get-V3PaperRepeatedHealth([object]$Context,[object]$Runtime,[object]$Action,[datetimeoffset]$StartedAt) {
 Assert-V3PaperDeadline $Context
 Assert-V3PaperNoCompetingTasks
 Assert-V3PaperProcesses $Context.plan -Absent
 $null=Assert-V3PaperFence $Context @('CLOUD_COMMITTED')
 $task=Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -ErrorAction Stop
 if([string]$task.State -cne 'Running'){return}
 if(@($task.Actions).Count -ne 1 -or (Get-V3PaperTaskActionSha256 $task.Actions[0]) -cne (Get-V3PaperTaskActionSha256 $Action)){
  throw 'V3_PAPER_STARTED_TASK_ACTION_DRIFT'
 }
 $heartbeatPath=Join-Path ([IO.Path]::GetDirectoryName((Get-V3PaperFencePath))) 'v3-paper-single-writer-heartbeat.json'
 if(-not [IO.File]::Exists($heartbeatPath)){return}
 $heartbeat=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes $heartbeatPath))|ConvertFrom-Json -ErrorAction Stop
 $identity=Get-V3PaperLiveWriterIdentity $Action $heartbeat $Context.plan $Context.commit $Runtime.approval_sha256 $Runtime.expires_at $StartedAt 90
 if($null -eq $identity){return}
 return @{kind='V3_PAPER_ORIGINALHOST_RUNTIME_READBACK_V1';series_id=$Context.plan.series_id;release_commit=$Context.commit;
  writer_pid=[int]$heartbeat.pid;task_action_sha256=(Get-V3PaperTaskActionSha256 $Action);
  heartbeat_at_utc=([datetimeoffset]$heartbeat.checked_at_utc).ToUniversalTime().ToString('o');
  runtime_approval_sha256=$Runtime.approval_sha256;writer_status=[string]$heartbeat.status;
  operating_level=$heartbeat.operating_level;paper_operational_claimed=$false}
}
# The same cooperative STOP is used by a routine stop and a signed update.
# Prefer cooperative drain. A timed-out exact authorized request may use
# the existing process-recovery path without claiming journal/ACK drain.
function New-V3PaperStopAnchor($Identity,$Info) {
 $now=[datetimeoffset]::UtcNow
 return [ordered]@{pid=[int]$Identity.worker_pid;
  worker_started_at_utc=[string]$Identity.worker_started_at_utc;
  last_run_utc=([datetimeoffset]$Info.LastRunTime).ToUniversalTime().ToString('o');
  requested_at_utc=$now.ToString('o')}
}
# SCHED_S_TASK_TERMINATED (0x00041306) is compatible with a completed
# cooperative drain, but is never evidence of a drain by itself.
function Test-V3PaperCleanStopResult($Info,$Heartbeat) {
 return ($null -ne $Info -and $null -ne $Heartbeat -and $Info.LastTaskResult -in @(0,267014) -and
  (Test-V3RoutineCleanStopHeartbeat $Heartbeat))
}
function Assert-V3PaperStopCompletion($Task,$Info,$Heartbeat,$Plan,[string]$ApprovalSha,[string]$State,$Anchor) {
 # A scheduler exit and original terminal drain are jointly required. Neither
 # a stale heartbeat nor an absent individual PID proves that the writer stopped.
 $last=[datetimeoffset]$Info.LastRunTime
 $requested=if($null -ne $Anchor){[datetimeoffset]$Anchor.requested_at_utc}else{$last}
 if([string]$Task.State -cnotin @('Ready','Disabled') -or -not (Test-V3PaperCleanStopResult $Info $Heartbeat) -or
    -not (Test-V3PaperHeartbeatBinding $Heartbeat $Plan ([string]$Plan.repo_sha) $ApprovalSha $null) -or
    [datetimeoffset]$Heartbeat.checked_at_utc -lt $last -or
    [datetimeoffset]$Heartbeat.checked_at_utc -lt $requested -or
    [datetimeoffset]$Heartbeat.checked_at_utc -gt [datetimeoffset]::UtcNow -or
    ($null -ne $Anchor -and ($last -ne [datetimeoffset]$Anchor.last_run_utc -or
      [int]$Heartbeat.pid -ne [int]$Anchor.pid)) -or
    (Test-Path -LiteralPath (Join-Path $State ('v3-paper-routine-stop-'+[int]$Heartbeat.pid+'.json'))) -or
    @(Get-V3PaperNativeWriterProcesses).Count){throw 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'}
}
function Assert-V3PaperRecoveryStopCompletion($Task,$Info,$Plan,[string]$ApprovalSha,[string]$State,$Anchor) {
 if([string]$Task.State -cnotin @('Ready','Disabled') -or @(Get-V3PaperNativeWriterProcesses).Count){
  throw 'V3_RECOVERY_STOP_PROCESS_FREEDOM_HOLD'
 }
 $pin=Get-V3PaperTimedOutStopRequest $Anchor $Info $Plan $ApprovalSha $State ([datetimeoffset]::UtcNow)
 return @{kind='V3_PAPER_ROUTINE_STOP_READBACK_V1';release_commit=$Plan.repo_sha;series_id=$Plan.series_id;
  status='RECOVERY_STOP_PROCESS_ABSENT';journal_ack_drained=$false;stop_request_sha256=$pin;
  new_personal_signature=$false;cloud_rebind_performed=$false}
}
# Both normal completion and resumed completion use the same proof. An
# absent STOP request is expected only if the exact terminal drain is proven.
# The alternative non-drain recovery still requires the retained request.
function Get-V3PaperIdleStopReadback($Task,$Info,$Heartbeat,$Plan,[string]$ApprovalSha,[string]$State,$Anchor,$RecoveryContext) {
 try{Assert-V3PaperStopCompletion $Task $Info $Heartbeat $Plan $ApprovalSha $State $Anchor}
 catch{
  if($null -eq $RecoveryContext -or $null -eq $Anchor -or
     -not (Test-Path -LiteralPath (Join-Path $State ('v3-paper-routine-stop-'+[int]$Anchor.pid+'.json')) -PathType Leaf)){throw}
  return Assert-V3PaperRecoveryStopCompletion $Task $Info $Plan $ApprovalSha $State $Anchor
 }
 return @{kind='V3_PAPER_ROUTINE_STOP_READBACK_V1';release_commit=$Plan.repo_sha;series_id=$Plan.series_id;
  status='STOPPED_BY_OPERATOR';journal_ack_drained=$true;new_personal_signature=$false;cloud_rebind_performed=$false}
}
function Invoke-V3PaperControlledStop($Task,$Info,$Heartbeat,$Plan,[string]$ApprovalSha,[string]$State,$Anchor=$null,$Identity=$null,$RecoveryContext=$null) {
 if([string]$Task.State -cin @('Ready','Disabled')){
  return Get-V3PaperIdleStopReadback $Task $Info $Heartbeat $Plan $ApprovalSha $State $Anchor $RecoveryContext
 }else{
  if([string]$Task.State -cne 'Running'){throw 'V3_ROUTINE_STOP_TASK_STATE_DRIFT_HOLD'}
  $action=$Task.Actions[0]
  if($null -eq $Identity){$Identity=if($null -ne $RecoveryContext){
   Get-V3PaperBoundStopIdentity $action $Heartbeat $Plan $ApprovalSha $Info
  }else{Get-V3PaperLiveWriterIdentity $action $Heartbeat $Plan ([string]$Plan.repo_sha) $ApprovalSha $null (([datetimeoffset]$Info.LastRunTime).AddSeconds(-2))}}
  if($null -eq $Identity){throw 'V3_ROUTINE_STOP_WRITER_IDENTITY_HOLD'}
  $newAnchor=$null -eq $Anchor
  if($null -eq $Anchor){$Anchor=New-V3PaperStopAnchor $Identity $Info}
  if([int]$Identity.worker_pid -ne [int]$Anchor.pid -or
     [datetimeoffset]$Identity.worker_started_at_utc -ne [datetimeoffset]$Anchor.worker_started_at_utc -or
     [datetimeoffset]$Info.LastRunTime -ne [datetimeoffset]$Anchor.last_run_utc){throw 'V3_ROUTINE_STOP_ORIGINAL_PROCESS_DRIFT_HOLD'}
  $requestPath=Join-Path $State ('v3-paper-routine-stop-'+[int]$Anchor.pid+'.json')
  if(Test-Path -LiteralPath $requestPath -PathType Leaf){
   $pending=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes $requestPath 16384)
   if([string]$pending.kind -cne 'V3_PAPER_ROUTINE_STOP_REQUEST_V1' -or
      $pending.pid -ne $Anchor.pid -or [string]$pending.series_id -cne [string]$Plan.series_id -or
      [string]$pending.release_commit -cne [string]$Plan.repo_sha -or
      [string]$pending.runtime_approval_sha256 -cne $ApprovalSha -or
      [datetimeoffset]$pending.requested_at_utc -lt [datetimeoffset]$Anchor.worker_started_at_utc -or
      [datetimeoffset]$pending.requested_at_utc -gt [datetimeoffset]::UtcNow){throw 'V3_ROUTINE_STOP_REQUEST_IDENTITY_HOLD'}
   # An interrupted caller may only wait for the same existing request.
   # Do not replace bytes the worker might already be consuming.
   $requested=[datetimeoffset]$pending.requested_at_utc
   if($newAnchor){$Anchor.requested_at_utc=$requested.ToString('o')}
  }else{
   $requested=[datetimeoffset]::UtcNow
   $temporary=$requestPath+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
   try{
    Write-V3PaperReceipt $temporary @{kind='V3_PAPER_ROUTINE_STOP_REQUEST_V1';pid=[int]$Anchor.pid;
     series_id=$Plan.series_id;release_commit=$Plan.repo_sha;runtime_approval_sha256=$ApprovalSha;
     requested_at_utc=$requested.ToString('o')}
    [IO.File]::Move($temporary,$requestPath)
   }finally{
    if(Test-Path -LiteralPath $temporary -PathType Leaf){Remove-Item -LiteralPath $temporary -ErrorAction SilentlyContinue}
   }
  }
  $actionPin=Get-V3PaperTaskActionSha256 $action
  $clock=[Diagnostics.Stopwatch]::StartNew()
  do{
   $current=Get-ScheduledTask -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop
   if(@($current.Actions).Count -ne 1 -or (Get-V3PaperTaskActionSha256 $current.Actions[0]) -cne $actionPin){
    throw 'V3_ROUTINE_STOP_TASK_ACTION_DRIFT_HOLD'
   }
   if($current.State -ceq 'Ready'){
    $finalInfo=Get-ScheduledTaskInfo -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop
    # A missing/unreadable heartbeat permits only the existing exact
    # non-drained recovery, never a clean completion.
    try{$final=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes (Join-Path $State 'v3-paper-single-writer-heartbeat.json'))}
    catch{if($null -eq $RecoveryContext){throw};$final=$null}
    return Get-V3PaperIdleStopReadback $current $finalInfo $final $Plan $ApprovalSha $State $Anchor $RecoveryContext
   }
   if($current.State -cne 'Running'){throw 'V3_ROUTINE_STOP_TASK_STATE_DRIFT_HOLD'}
   Start-Sleep -Seconds 1
  }while($clock.Elapsed.TotalSeconds -lt 125 -and ($null -eq $RecoveryContext -or ([datetimeoffset]::UtcNow-$requested).TotalSeconds -ge 0 -and ([datetimeoffset]::UtcNow-$requested).TotalSeconds -lt 125))
  if($current.State -cne 'Ready'){
   if($null -eq $RecoveryContext){throw 'V3_ROUTINE_STOP_TIMEOUT_NO_FORCED_TERMINATION'}
   # The exact authorized STOP, not an exception class or heartbeat age,
   # binds termination after the cooperative drain's bounded wait.
   $freshInfo=Get-ScheduledTaskInfo -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop
   try{Stop-V3PaperStalledWriter $current $freshInfo $Heartbeat $RecoveryContext $State $null $Anchor $ApprovalSha}
   catch{
    # The worker may consume the request and finish between timeout and
    # recovery authorization. Re-read only; never retry the termination.
    $current=Get-ScheduledTask -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop
    if([string]$current.State -cne 'Ready' -or @($current.Actions).Count -ne 1 -or
       (Get-V3PaperTaskActionSha256 $current.Actions[0]) -cne $actionPin){throw}
    $finalInfo=Get-ScheduledTaskInfo -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop
    $final=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes (Join-Path $State 'v3-paper-single-writer-heartbeat.json'))
    return Get-V3PaperIdleStopReadback $current $finalInfo $final $Plan $ApprovalSha $State $Anchor $null
   }
   $current=Get-ScheduledTask -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop
   $finalInfo=Get-ScheduledTaskInfo -TaskName $Task.TaskName -TaskPath '\' -ErrorAction Stop
   try{$final=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes (Join-Path $State 'v3-paper-single-writer-heartbeat.json'))}
   catch{$final=$null}
   return Get-V3PaperIdleStopReadback $current $finalInfo $final $Plan $ApprovalSha $State $Anchor $RecoveryContext
  }
 }
 throw 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
}
function Assert-V3PaperTaskPins([object]$Plan,[switch]$AllowDisabledIntake,[switch]$AllowRunningWriter,[switch]$ObserveAftercareRestart,[switch]$SkipHistoricalAftercare) {
 $names=@('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait',
  'CryptoMiniPC-V2R4PaperLifecycle','CryptoMiniPC-V2R4PaperCloudSync','CryptoMiniPC-V3PaperSingleWriter')
 if(@($Plan.tasks).Count -ne 5 -or
   (@($Plan.tasks.name|Sort-Object)-join '|') -cne (@($names|Sort-Object)-join '|')){throw 'V3_PAPER_EXACT_EXISTING_TASK_SET_REQUIRED'}
 foreach($row in $Plan.tasks){
  # A continuous V3 readback verifies the actual V3 writer and disabled
  # competing intake, not the availability of unrelated historical work.
  if($SkipHistoricalAftercare -and $row.name -cin @('CryptoMiniPC-V2R4PaperLifecycle','CryptoMiniPC-V2R4PaperCloudSync')){continue}
  $task=Get-ScheduledTask -TaskName $row.name -TaskPath '\' -ErrorAction Stop
  if(@($task.Actions).Count -ne 1 -or [string]$task.Principal.UserId -notin @('SYSTEM','NT AUTHORITY\SYSTEM','S-1-5-18') -or
     [string]$task.Settings.MultipleInstances -cne 'IgnoreNew'){throw 'V3_PAPER_NATIVE_TASK_SCOPE_HOLD'}
  $xml=Export-ScheduledTask -TaskName $row.name -TaskPath '\'
  $expected=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes $row.xml_path 1048576))
  if((Get-V3ReleaseSha256 ([Text.Encoding]::UTF8.GetBytes($expected))) -cne [string]$row.xml_sha256){throw 'V3_PAPER_TASK_BACKUP_HASH_HOLD'}
  if($xml -cne $expected){
   $isIntake=$row.name -cin @('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')
   # Reuse the existing XML semantic guard, not a permissive string replace.
   $native=Get-V3PaperNativeModule
   $writerMatch=($AllowRunningWriter -and $row.name -ceq 'CryptoMiniPC-V3PaperSingleWriter' -and
    (& $native {param($enabled,$disabled) Test-V3Pr515DisabledOnlyXmlDifference $enabled $disabled} $xml $expected))
   if(-not $writerMatch -and (-not $AllowDisabledIntake -or -not $isIntake -or
      -not (& $native {param($a,$b) Test-V3Pr515DisabledOnlyXmlDifference $a $b} $expected $xml))){
    throw 'V3_PAPER_ORIGINAL_TASK_XML_DRIFT'
   }
  }
  if($row.name -cin @('CryptoMiniPC-V2R4PaperLifecycle','CryptoMiniPC-V2R4PaperCloudSync') -and
     [string]$task.State -cne 'Running' -and -not $ObserveAftercareRestart){throw 'V3_PAPER_AFTERCARE_MUST_REMAIN_RUNNING'}
 }
}
# Historical completion freshness is not a second-writer safety proof.
# Only repeated post-commit Paper readback may use this narrow alternative.
# The caller must already have checked the exact task XML, disabled old intake,
# absence of old/competing workers, committed fence and its ACL.
function Test-V3PaperHistoricalAftercareDelay($Lifecycle,$CloudSync,[string]$Successor,[datetimeoffset]$Now) {
 try{
  if($Successor -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$'){return $false}
  $stale=$false
  foreach($hb in @($Lifecycle,$CloudSync)){
   if($null -eq $hb -or $hb.schema_version -ne 1 -or
      [string]$hb.status -cne 'HEALTHY' -or
      $hb.paper_only -isnot [bool] -or $hb.paper_only -ne $true -or
      $hb.order_api -isnot [bool] -or $hb.order_api -ne $false -or
      $hb.real_money_actions -isnot [bool] -or $hb.real_money_actions -ne $false){return $false}
   if([string]$hb.checked_at_utc -cnotmatch '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,7})?(?:Z|\+00:00)$'){return $false}
   $age=($Now-[datetimeoffset]::Parse([string]$hb.checked_at_utc)).TotalSeconds
   if($age -lt -30){return $false}
   if($age -gt 180){$stale=$true}
  }
  if([string]$Lifecycle.kind -cne 'V2R4_PAPER_LIFECYCLE_HEARTBEAT_V1' -or
     $null -eq $Lifecycle.errors -or @($Lifecycle.errors).Count -ne 0 -or
     (@($Lifecycle.ran|Sort-Object)-join '|') -cne 'paper_followup.py|paper_position_tracker.py|recheck_reconciliation'){return $false}
  if([string]$CloudSync.kind -cne 'V2R4_PAPER_CLOUD_SYNC_HEARTBEAT_V1' -or
     [string]$CloudSync.mode -cne 'CLOSED_ORIGINAL_AFTERCARE' -or
     [string]$CloudSync.series_id -cne 'PAPER-V2R4-20261009T110135Z' -or
     [string]$CloudSync.successor_series_id -cne $Successor){return $false}
  return $stale
 }catch{return $false}
}

function Test-V3PaperHistoricalAftercareDelayOnHost($Observed,[string]$Successor) {
 try{
  $rows=@($Observed.physical_v2r4_paper_task_readback|Where-Object {$_.task_name -cin @('CryptoMiniPC-V2R4PaperLifecycle','CryptoMiniPC-V2R4PaperCloudSync')})
  if($rows.Count -ne 2 -or (@($rows.task_name|Sort-Object)-join '|') -cne 'CryptoMiniPC-V2R4PaperCloudSync|CryptoMiniPC-V2R4PaperLifecycle'){return $false}
  foreach($row in $rows){
   if([string]$row.state -cne 'Running' -or $row.principal_is_system -ne $true -or
      $row.action_count -ne 1 -or [string]$row.multiple_instances -cne 'IgnoreNew' -or
      $row.documented_script_basename_hint_matches -ne $true){return $false}
   if([string]$row.task_name -ceq 'CryptoMiniPC-V2R4PaperLifecycle' -and [string]$row.paper_task_mode -cne 'lifecycle'){return $false}
  }
  $life=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v2r4-paper-lifecycle-heartbeat.json' 131072)
  $sync=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v2r4-paper-cloud-sync-heartbeat.json' 131072)
  return (Test-V3PaperHistoricalAftercareDelay $life $sync $Successor ([datetimeoffset]::UtcNow))
 }catch{return $false}
}

# Read-only classification: never grants phase authority or changes a task.
# A recent scheduler start after a valid prior healthy heartbeat establishes a
# restart attempt. Only the full subsequent readback may establish recovery.
function Get-V3PaperAftercareRestartDiagnostic($Observed,$Lifecycle,$CloudSync,[string]$Successor,[datetimeoffset]$Now,[datetimeoffset]$NotBefore=[datetimeoffset]::MinValue) {
 $out=[ordered]@{lifecycle='UNKNOWN';cloudsync='UNKNOWN'}
 $roles=[ordered]@{lifecycle='CryptoMiniPC-V2R4PaperLifecycle';cloudsync='CryptoMiniPC-V2R4PaperCloudSync'}
 $rows=@($Observed.physical_v2r4_paper_task_readback|Where-Object {$_.task_name -cin @($roles.Values)})
 if($rows.Count -ne 2 -or (@($rows.task_name|Sort-Object)-join '|') -cne 'CryptoMiniPC-V2R4PaperCloudSync|CryptoMiniPC-V2R4PaperLifecycle'){return [pscustomobject]$out}
 foreach($role in $roles.Keys){
  try{
   $row=@($rows|Where-Object {$_.task_name -ceq $roles[$role]})[0]
   $hb=if($role -ceq 'lifecycle'){$Lifecycle}else{$CloudSync}
   $out[$role]='IDENTITY_HOLD'
   if($row.principal_is_system -ne $true -or $row.action_count -ne 1 -or
      [string]$row.multiple_instances -cne 'IgnoreNew' -or
      [string]$row.native_scheduler_xml_status -cne 'READ' -or
      [string]$row.action_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
      $row.documented_script_basename_hint_matches -ne $true -or
      ($role -ceq 'lifecycle' -and [string]$row.paper_task_mode -cne 'lifecycle')){continue}
   $out[$role]='TASK_STATE_HOLD'
   if([string]$row.state -cnotin @('Running','Ready','Queued')){continue}
   $out[$role]='HEARTBEAT_HOLD'
   if($null -eq $hb -or $hb.schema_version -ne 1 -or
      $hb.paper_only -isnot [bool] -or -not $hb.paper_only -or
      $hb.order_api -isnot [bool] -or $hb.order_api -or
      $hb.real_money_actions -isnot [bool] -or $hb.real_money_actions){continue}
   $degraded=$false
   if($role -ceq 'lifecycle'){
    if([string]$hb.kind -cne 'V2R4_PAPER_LIFECYCLE_HEARTBEAT_V1' -or
       $hb.errors -isnot [array] -or $hb.ran -isnot [array]){continue}
    $expectedRan=@('paper_followup.py','paper_position_tracker.py','recheck_reconciliation')
    if([string]$hb.status -ceq 'DEGRADED'){
     # A valid, current Paper-only lifecycle error can request a READ-ONLY
     # recheck, never grant permission to execute a Writer phase.
     if(@($hb.errors).Count -lt 1 -or @($hb.errors).Count -gt 10 -or
        @($hb.errors|Where-Object {$_ -isnot [string] -or [string]::IsNullOrWhiteSpace($_)}).Count -or
        @($hb.ran|Where-Object {$_ -cnotin $expectedRan}).Count -or
        @($hb.ran|Sort-Object -Unique).Count -ne @($hb.ran).Count){continue}
     $degraded=$true
    }elseif([string]$hb.status -cne 'HEALTHY' -or @($hb.errors).Count -ne 0 -or
       (@($hb.ran|Sort-Object)-join '|') -cne 'paper_followup.py|paper_position_tracker.py|recheck_reconciliation'){continue}
   }else{
    if([string]$hb.kind -cne 'V2R4_PAPER_CLOUD_SYNC_HEARTBEAT_V1' -or
       [string]$hb.status -cne 'HEALTHY' -or
       [string]$hb.mode -cne 'CLOSED_ORIGINAL_AFTERCARE' -or
       [string]$hb.series_id -cne 'PAPER-V2R4-20261009T110135Z' -or
       [string]$hb.successor_series_id -cne $Successor){continue}
   }
   $out[$role]='TIME_HOLD'
   $utcPattern='^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,7})?(?:Z|\+00:00)$'
   if([string]$hb.checked_at_utc -cnotmatch $utcPattern -or [string]$row.last_run_utc -cnotmatch $utcPattern){continue}
   $checked=[datetimeoffset]::Parse([string]$hb.checked_at_utc)
   $started=[datetimeoffset]::Parse([string]$row.last_run_utc)
   $age=($Now-$checked).TotalSeconds
   $restartAge=($Now-$started).TotalSeconds
   if($age -lt -30 -or $restartAge -lt 0 -or $checked -le $NotBefore){continue}
   if($checked -lt $started){
    if($degraded){$out[$role]='HEARTBEAT_HOLD';continue}
    # Do not accept the previous process's heartbeat as current health.
    # A recent, exact-task restart attempt permits waiting only, not a phase.
    # The historical heartbeat may be older than one reporting interval;
    # the bounded waiting window starts at the actual scheduler restart.
    $out[$role]='RESTART_EVIDENCE_EXPIRED'
    if($restartAge -le 180 -and
       [string]$row.heartbeat_status -ceq 'HEALTHY'){$out[$role]='RESTART_WAIT'}
    continue
   }
   $out[$role]='TASK_STATE_HOLD'
   if([string]$row.state -cne 'Running'){continue}
   $out[$role]='HEARTBEAT_HOLD'
   if($age -le 180 -and $degraded){$out[$role]='HEARTBEAT_WAIT'}
   elseif(-not $degraded -and $age -le 180 -and $row.heartbeat_fresh_for_role -eq $true){$out[$role]='READY'}
   elseif(-not $degraded -and $age -gt 180 -and $row.heartbeat_fresh_for_role -eq $false){$out[$role]='HISTORICAL_DELAY'}
   elseif(-not $degraded -and $age -le 180 -and $row.heartbeat_fresh_for_role -eq $false){
    # Two independently read heartbeat snapshots may straddle a refresh.
    # Retry the complete original observer, not a cached positive decision.
    $out[$role]='HEARTBEAT_WAIT'
   }
  }catch{$out[$role]='UNKNOWN'}
 }
 return [pscustomobject]$out
}
# Already committed, signed unbounded runtime only: the old tasks have their
# own historical state/relay and cannot authorize a V3 phase. Their verified
# restart is not loss of the current Writer's fenced ownership. The caller
# must still check all task/source pins, the committed fence, Cloud authority
# and competing processes. Never turn an unknown or identity HOLD into PASS.
function Test-V3PaperIsolatedHistoricalRestart($Diagnostic) {
 if($null -eq $Diagnostic -or @($Diagnostic.PSObject.Properties).Count -ne 2){return $false}
 $states=@([string]$Diagnostic.lifecycle,[string]$Diagnostic.cloudsync)
 return (@($states|Where-Object {$_ -cnotin @('READY','HISTORICAL_DELAY','RESTART_WAIT','RESTART_EVIDENCE_EXPIRED','HEARTBEAT_WAIT')}).Count -eq 0 -and
         @($states|Where-Object {$_ -cin @('HISTORICAL_DELAY','RESTART_WAIT','RESTART_EVIDENCE_EXPIRED','HEARTBEAT_WAIT')}).Count -gt 0)
}
function Get-V3PaperAftercareRestartDiagnosticOnHost($Observed,[string]$Successor,[datetimeoffset]$NotBefore=[datetimeoffset]::MinValue) {
 $life=$null;$sync=$null
 try{$life=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v2r4-paper-lifecycle-heartbeat.json' 131072)}catch{}
 try{$sync=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v2r4-paper-cloud-sync-heartbeat.json' 131072)}catch{}
 Get-V3PaperAftercareRestartDiagnostic $Observed $life $sync $Successor ([datetimeoffset]::UtcNow) $NotBefore
}

function Assert-V3PaperProcesses([object]$Plan,[switch]$Absent) {
 if(@($Plan.intake_processes).Count -lt 2 -or @($Plan.intake_processes).Count -gt 8){throw 'V3_PAPER_ORIGINAL_PROCESS_SET_REQUIRED'}
 $seen=@{}
 $commandHashes=@{}
 foreach($row in $Plan.intake_processes){
  $idValue=[int]$row.pid
  if($idValue -le 0 -or $seen.ContainsKey($idValue) -or
     [string]$row.started_at_utc -cnotmatch '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{7}Z$' -or
     [string]$row.command_sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_PAPER_PROCESS_IDENTITY_HOLD'}
  $seen[$idValue]=[string]$row.started_at_utc
  $commandHashes[[string]$row.command_sha256]=$true
  if($Absent){continue}
  $p=@(Get-CimInstance Win32_Process -Filter "ProcessId=$idValue" -ErrorAction Stop)
  if($p.Count -ne 1 -or [string]$p[0].Name -cnotmatch '^pythonw?\.exe$' -or
    ([datetime]$p[0].CreationDate).ToUniversalTime().ToString('o') -cne [string]$row.started_at_utc -or
    (Get-V3ReleaseSha256 ([Text.Encoding]::UTF8.GetBytes([string]$p[0].CommandLine))) -cne [string]$row.command_sha256){
   throw 'V3_PAPER_PROCESS_BIRTH_OR_COMMAND_DRIFT'
  }
 }
 if(-not $Absent){return}
 # Use a single inventory for both checks. A recycled PID cannot establish
 # identity, and an orphan or replacement can run under any PID.
 $intakes=@($Plan.tasks|Where-Object {$_.name -cin @('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')})
 if($intakes.Count -ne 2 -or (@($intakes.name|Sort-Object)-join '|') -cne 'CryptoMiniPC-V2R4PaperCandidates|CryptoMiniPC-V2R4PaperWait'){
  throw 'V3_PAPER_PROCESS_ACTION_AMBIGUOUS'
 }
 $signatures=@(
  foreach($row in $intakes){
   $bytes=Read-V3ReleaseLocalBytes $row.xml_path 1048576
   if((Get-V3ReleaseSha256 $bytes) -cne [string]$row.xml_sha256){throw 'V3_PAPER_TASK_BACKUP_HASH_HOLD'}
   [xml]$xml=[Text.Encoding]::UTF8.GetString($bytes)
   $signature=[string]$xml.Task.Actions.Exec.Arguments
   if($signature.Length -lt 10){throw 'V3_PAPER_PROCESS_ACTION_AMBIGUOUS'}
   $signature
  }
 )
 foreach($process in @(Get-CimInstance Win32_Process -ErrorAction Stop)){
  $processId=[int]$process.ProcessId
  if($seen.ContainsKey($processId)){
   if($null -eq $process.CreationDate){throw 'V3_PAPER_PROCESS_IDENTITY_HOLD'}
   $birth=([datetime]$process.CreationDate).ToUniversalTime().ToString('o')
   if($birth -ceq $seen[$processId]){throw 'V3_PAPER_OLD_PROCESS_REMAINS'}
  }
  if([string]$process.Name -notmatch '^pythonw?\.exe$'){continue}
  $command=[string]$process.CommandLine
  if([string]::IsNullOrWhiteSpace($command)){
   # CIM can enumerate an exiting Python process whose command line has already
   # disappeared. Accept only confirmed absence, never an unidentified live PID.
   if(@(Get-CimInstance Win32_Process -Filter "ProcessId=$processId" -ErrorAction Stop).Count){
    throw 'V3_PAPER_PROCESS_IDENTITY_HOLD'
   }
   continue
  }
  if($commandHashes.ContainsKey((Get-V3ReleaseSha256 ([Text.Encoding]::UTF8.GetBytes($command))))){
   throw 'V3_PAPER_REPLACEMENT_INTAKE_PROCESS_HOLD'
  }
  foreach($signature in $signatures){
   if($command.IndexOf($signature,[StringComparison]::OrdinalIgnoreCase) -ge 0){
    throw 'V3_PAPER_REPLACEMENT_INTAKE_PROCESS_HOLD'
   }
  }
 }
}
function Assert-V3PaperFence([object]$Context,[string[]]$Phases) {
 $p=$Context.plan
 $raw=Read-V3ReleaseLocalBytes $Context.fence
 $f=[Text.Encoding]::UTF8.GetString($raw)|ConvertFrom-Json
 if([string]$f.kind -cne 'V3_EXPERIMENTAL_OLD_INTAKE_FENCE_V1' -or
    [string]$f.phase -cnotin $Phases -or
    [string]$f.predecessor_series_id -cne 'PAPER-V2R4-20261009T110135Z' -or
    [string]$f.proposed_successor_series_id -cne [string]$p.series_id -or
    [string]$f.proposed_v3_repo_sha -cne $Context.commit -or
    [string]$f.proposed_v3_bundle_sha256 -cne [string]$p.bundle_sha256 -or
    [string]$f.proposed_v3_strategy_sha256 -cne [string]$p.strategy_sha256 -or
    $f.paper_only -ne $true -or $f.orders_enabled -ne $false -or $f.real_money_actions -ne $false -or
    $f.persistent_until_explicit_owner_release -ne $true -or
    (@($f.task_names|Sort-Object)-join '|') -cne 'CryptoMiniPC-V2R4PaperCandidates|CryptoMiniPC-V2R4PaperWait'){
  throw 'V3_PAPER_ORIGINAL_FENCE_IDENTITY_HOLD'
 }
 $acl=Get-Acl $Context.fence
 if(-not $acl.AreAccessRulesProtected){throw 'V3_PAPER_FENCE_ACL_HOLD'}
 foreach($ace in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])){
  if($ace.AccessControlType -eq 'Allow' -and ([int]$ace.FileSystemRights -band 278) -ne 0 -and
     [string]$ace.IdentityReference.Value -cnotin @('S-1-5-18','S-1-5-32-544')){throw 'V3_PAPER_FENCE_FOREIGN_WRITER_HOLD'}
 }
 return $f
}
function Set-V3PaperFence([object]$Context,[string]$Phase) {
 $f=Assert-V3PaperFence $Context @('ARMED','QUIESCED','CLOUD_COMMITTED')
 Assert-V3PaperDeadline $Context
 $f.phase=$Phase
 if($Phase -eq 'CLOUD_COMMITTED'){$f|Add-Member -NotePropertyName successor_task_name -NotePropertyValue 'CryptoMiniPC-V3PaperSingleWriter' -Force}
 $tmp=$Context.fence+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
 Write-V3PaperReceipt $tmp $f
 Set-Acl $tmp (Get-Acl $Context.fence)
 [IO.File]::Replace($tmp,$Context.fence,($Context.fence+'.'+[guid]::NewGuid().ToString('N')+'.bak'),$true)
}
function Wait-V3PaperOriginalIntakeRestore([object]$Context,[datetimeoffset]$StartedAfter) {
 $state=[IO.Path]::GetDirectoryName((Get-V3PaperFencePath))
 $workers=[ordered]@{
  'CryptoMiniPC-V2R4PaperCandidates'='v2r4-paper-candidate-runtime-heartbeat.json'
  'CryptoMiniPC-V2R4PaperWait'='v2r4-paper-wait-runtime-heartbeat.json'
 }
 $until=$StartedAfter.AddSeconds(180)
 do{
  Assert-V3PaperDeadline $Context
  $fresh=0
  foreach($name in $workers.Keys){
   if([string](Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction Stop).State -cne 'Running'){continue}
   try{
    $raw=[Text.UTF8Encoding]::new($false,$true).GetString((Read-V3ReleaseLocalBytes (Join-Path $state $workers[$name]) 65536))
    $stamp=[regex]::Matches($raw,'"checked_at_utc"\s*:\s*"(?<utc>[^"\\]+)"')
    if($stamp.Count -ne 1 -or $stamp[0].Groups['utc'].Value -cnotmatch '(Z|\+00:00)$'){continue}
    $at=[datetimeoffset]::Parse($stamp[0].Groups['utc'].Value,[Globalization.CultureInfo]::InvariantCulture)
    $age=([datetimeoffset]::UtcNow-$at).TotalSeconds
    if(($raw|ConvertFrom-Json -ErrorAction Stop).status -ceq 'HEALTHY' -and
       $at -gt $StartedAfter -and $age -ge 0 -and $age -le 90){$fresh++}
   }catch{
    # The scheduler may be running before its first complete heartbeat.
   }
  }
  if($fresh -eq 2){return}
  Start-Sleep -Seconds 2
 }while([datetimeoffset]::UtcNow -lt $until)
 throw 'V3_PAPER_RESTORE_HEARTBEATS_MISSING_PRESERVE_FENCE'
}
function Get-V3PaperCasCallSql([object]$Request) {
 $fields=@('expected_old_series_id','expected_old_release_sha','expected_old_strategy_sha256','expected_old_runtime_sha256',
  'expected_old_candidate_count','expected_old_trade_count','expected_old_last_outcome_updated_at','expected_old_last_trade_updated_at',
  'proposed_v3_series_id','proposed_v3_test_id','proposed_v3_revision','cutover_at_utc','new_v3_config',
  'reviewed_new_repo_sha','reviewed_new_bundle_sha256','reviewed_new_strategy_sha256')
 if(@($Request.PSObject.Properties).Count -ne 16 -or @($Request.PSObject.Properties.Name|Where-Object {$_ -cnotin $fields}).Count){throw 'V3_PAPER_CAS_EXACT_16_ARGUMENTS_REQUIRED'}
 $types=@('text','text','text','text','bigint','bigint','timestamptz','timestamptz','text','text','text','timestamptz','jsonb','text','text','text')
 $argsList=@()
 for($i=0;$i -lt 16;$i++){
  $value=$Request.($fields[$i])
  if($null -eq $value){$argsList+=('NULL::'+$types[$i]);continue}
  $wire=if($types[$i] -eq 'jsonb'){$value|ConvertTo-Json -Depth 24 -Compress}else{[string]$value}
  $encoded=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($wire))
  $argsList+=("convert_from(decode('$encoded','base64'),'UTF8')::"+$types[$i])
 }
 return ('SELECT public.rotate_v2r4_to_v3_experimental_paper('+($argsList -join ',')+');')
}
function Assert-V3PaperEpochPlan([object]$Context,[hashtable]$Inventory) {
 $p=$Context.plan
 $e=$p.cas_epoch
 if([string]$e.epoch_id -cnotmatch '^V3CAS-AUDIT-[a-f0-9]{32}$' -or
    [string]$e.source_sha256 -cne $Inventory['supabase/v3-experimental-paper-atomic-cas-INACTIVE-20261013.sql'] -or
    [string]$e.fence_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$e.caller_acl_sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_PAPER_FOLLOWUP_PLAN_EPOCH_PINS_HOLD'}
 $native=Get-V3PaperNativeModule
 $marker=& $native {param($plan) New-V3Pr515PreparedArmedMarker $plan.series_id $plan.repo_sha $plan.bundle_sha256 $plan.strategy_sha256} $p
 $bytes=[Text.UTF8Encoding]::new($false).GetBytes(($marker|ConvertTo-Json -Depth 24 -Compress))
 if((Get-V3ReleaseSha256 $bytes) -cne [string]$e.fence_sha256){throw 'V3_PAPER_FOLLOWUP_PREPARED_FENCE_DRIFT'}
 return $e
}
function Assert-V3PaperEpochReceipt([object]$Receipt,[object]$Epoch) {
 if([string]$Receipt.kind -cne 'V3_PAPER_RELEASE_EPOCH_READER_V1'){throw 'V3_PAPER_FOLLOWUP_READER_KIND_HOLD'}
 foreach($field in @('epoch_id','source_sha256','fence_sha256','caller_acl_sha256')){
  if([string]$Receipt.$field -cne [string]$Epoch.$field){throw 'V3_PAPER_FOLLOWUP_READER_EPOCH_DRIFT'}
 }
}
function Get-V3PaperEpochSealSql([string]$Source,[object]$Context,[object]$Epoch,[object]$Receipt,[string]$StopSha) {
 $lock="RAISE EXCEPTION 'V3_STAGE5_EPOCH_SEAL_SOURCE_INACTIVE_APPROVAL_REQUIRED';"
 if(([regex]::Matches($Source,[regex]::Escape($lock))).Count -ne 1){throw 'V3_PAPER_SEAL_SOURCE_LOCK_DRIFT'}
 $config=$Context.plan.cas_request.new_v3_config
 foreach($key in @('preinvoke_epoch_id','preinvoke_intent_id','preinvoke_request_sha256',
    'preinvoke_source_sha256','preinvoke_fence_sha256','preinvoke_inhibit_receipt_sha256')){
  if([string]$Receipt.$key -cne [string]$config.$key){throw 'V3_PAPER_SEAL_SIGNED_REQUEST_DRIFT'}
 }
 $values=[ordered]@{
  EPOCH_ID=[string]$Epoch.epoch_id;INTENT_ID=[string]$Receipt.preinvoke_intent_id
  REQUEST_SHA256=[string]$Receipt.preinvoke_request_sha256;SOURCE_SHA256=[string]$Epoch.source_sha256
  FENCE_SHA256=[string]$Epoch.fence_sha256;CALLER_ACL_SHA256=[string]$Epoch.caller_acl_sha256
 }
 foreach($key in $values.Keys){
  $pattern=@{EPOCH_ID='^V3CAS-AUDIT-[a-f0-9]{32}$';INTENT_ID='^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$'}[$key]
  if(-not $pattern){$pattern='^[a-f0-9]{64}$'}
  if($values[$key] -cnotmatch $pattern){throw 'V3_PAPER_SEAL_PARAMETER_HOLD'}
  $Source=$Source.Replace('__'+$key+'__',$values[$key])
 }
 if($StopSha -cnotmatch '^[a-f0-9]{64}$' -or $Context.commit -cnotmatch '^[a-f0-9]{40}$'){throw 'V3_PAPER_SEAL_PINS_HOLD'}
 $deadline=$Context.authorization.expires_at.ToUniversalTime().ToString('o')
 $gate="IF session_user <> 'postgres' OR clock_timestamp() >= '$deadline'::timestamptz THEN RAISE EXCEPTION 'V3_PAPER_SEAL_AUTHORIZATION_HOLD'; END IF; " +
  "PERFORM set_config('v3_stage5.followup','true',true),set_config('v3_stage5.commit','$($Context.commit)',true),set_config('v3_stage5.stop_sha256','$StopSha',true);"
 return $Source.Replace($lock,$gate)
}
function Get-V3PaperCasInstallSql([string]$Source,[object]$Context,[object]$Epoch,[switch]$ReplaceExisting) {
 # Deterministic release of the existing original, never a copied CAS body.
 # Caller has already verified the independent INSTALL scope and package lease.
 $lock="raise exception 'V3_CAS_INSTALL_SOURCE_INACTIVE_APPROVAL_REQUIRED';"
 if(([regex]::Matches($Source,[regex]::Escape($lock))).Count -ne 1){throw 'V3_PAPER_CAS_ORIGINAL_INSTALL_SEAM_DRIFT'}
 $deadline=$Context.authorization.expires_at.ToUniversalTime().ToString('o')
 $gate="if session_user <> 'postgres' or clock_timestamp() >= '$deadline'::timestamptz then raise exception 'V3_PAPER_INSTALL_AUTHORIZATION_HOLD'; end if;"
 $membership=@'
DO $v3_actor_bind$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='v3_cas_executor_actor'
    AND NOT rolcanlogin AND rolconnlimit=0 AND NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb
    AND NOT rolbypassrls AND NOT rolinherit AND NOT rolreplication)
 OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member='v3_cas_executor_actor'::regrole)
 OR EXISTS (SELECT 1 FROM pg_stat_activity WHERE usename IN ('v3_cas_executor_actor','v3_cas_executor'))
 THEN RAISE EXCEPTION 'V3_PAPER_EXECUTOR_ACTOR_SCOPE_HOLD'; END IF;
END $v3_actor_bind$;
GRANT v3_cas_executor TO v3_cas_executor_actor WITH INHERIT FALSE, SET TRUE, ADMIN FALSE;
'@
 $inhibit=''
 $transaction='BEGIN;'
 if($null -ne $Epoch){
  $transaction='BEGIN ISOLATION LEVEL SERIALIZABLE;'
  # The values were validated against the exact signed Originalhost plan.
  $inhibit=@"
DO `$v3_install_inhibit`$
BEGIN
 PERFORM 1 FROM v3_cas_audit.epoch_v1 e
 JOIN v3_cas_audit.executor_inhibit_v1 i ON i.epoch_id=e.epoch_id
 WHERE e.epoch_id='$($Epoch.epoch_id)' AND e.paper_release_commit='$($Context.commit)'
 AND e.source_sha256='$($Epoch.source_sha256)' AND e.original_fence_sha256='$($Epoch.fence_sha256)'
 AND e.approved_caller_acl_sha256='$($Epoch.caller_acl_sha256)'
 AND i.source_sha256=e.source_sha256 AND i.original_fence_sha256=e.original_fence_sha256
 AND i.caller_acl_sha256=e.approved_caller_acl_sha256 AND i.issuer_id='v3_cas_inhibit_issuer_actor'
 AND i.state='INHIBITED' AND i.native_stop_at_utc IS NULL AND i.acknowledged_at_utc IS NULL
 AND i.receipt_sha256 IS NULL AND NOT e.sealed AND e.next_ordinal=1;
 IF NOT FOUND OR EXISTS (SELECT FROM v3_cas_audit.prepared_fence_abort_v1 WHERE epoch_id='$($Epoch.epoch_id)')
  OR EXISTS (SELECT FROM v3_cas_audit.intent_v1) OR EXISTS (SELECT FROM v3_cas_audit.attempt_v1)
  OR (SELECT count(*) FROM public.paper_series WHERE status='active') <> 1
  OR NOT EXISTS (SELECT FROM public.paper_series WHERE status='active' AND series_id='PAPER-V2R4-20261009T110135Z')
 THEN RAISE EXCEPTION 'V3_PAPER_INSTALL_CURRENT_INHIBIT_HOLD'; END IF;
END `$v3_install_inhibit`$;
"@
 }
 if($ReplaceExisting){
  # Only the existing independently signed INSTALL reader state may
  # replace this exact old definition, never a generic function.
  if($null -eq $Epoch -or [string]$Epoch.epoch_id -cnotmatch '^V3CAS-AUDIT-[a-f0-9]{32}$'){
   throw 'V3_CAS_REPLACEMENT_CURRENT_EPOCH_REQUIRED'
  }
  $oldDef='d9973febcd429fe76bbc582ca4e7827c801b83e2f07d381f1fde9de8c1060c10'
  $sig='public.rotate_v2r4_to_v3_experimental_paper(text,text,text,text,bigint,bigint,timestamptz,timestamptz,text,text,text,timestamptz,jsonb,text,text,text)'
  $start=$Source.IndexOf('  if pg_catalog.to_regprocedure(',[StringComparison]::Ordinal)
  $end=if($start -ge 0){$Source.IndexOf('  end if;',$start,[StringComparison]::Ordinal)}else{-1}
  if($start -lt 0 -or $end -le $start -or
    ([regex]::Matches($Source,'V3_CAS_INSTALL_EXISTING_SIGNATURE_HOLD')).Count -ne 1){
   throw 'V3_CAS_REPLACEMENT_ORIGINAL_GUARD_DRIFT'
  }
  $originalGuard=$Source.Substring($start,$end-$start+'  end if;'.Length)
  if($originalGuard -cnotmatch "^\s*if pg_catalog\.to_regprocedure\(\s*'public\.rotate_v2r4_to_v3_experimental_paper\(text,text,text,text,bigint,bigint,timestamptz,timestamptz,text,text,text,timestamptz,jsonb,text,text,text\)'\s*\)\s*is not null then\s*raise exception 'V3_CAS_INSTALL_EXISTING_SIGNATURE_HOLD';\s*end if;$"){
   throw 'V3_CAS_REPLACEMENT_ORIGINAL_GUARD_DRIFT'
  }
  # Original CREATE OR REPLACE preserves OID, owner and executor ACL.
  $guard=@"
  perform 1 from pg_catalog.pg_proc p
   where p.oid=pg_catalog.to_regprocedure('$sig')
     and p.proowner='postgres'::regrole and p.prosecdef
     and p.proacl::text='{postgres=X/postgres,v3_cas_executor=X/postgres}'
     and pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
       pg_catalog.pg_get_functiondef(p.oid),'UTF8')),'hex')='$oldDef';
  if not found then
    raise exception 'V3_CAS_REPLACEMENT_OLD_DEFINITION_OR_ACL_DRIFT_HOLD';
  end if;
"@
  $installed=$Source.Replace($lock,$gate).Replace($originalGuard,$guard)
  # Within the SAME transaction, prove required current CAS semantics and
  # unchanged exact privileges. A failure rolls back the entire replacement.
  $post=@"
DO `$v3_cas_replace_verify`$
BEGIN
 PERFORM 1 FROM pg_catalog.pg_proc p
  WHERE p.oid=pg_catalog.to_regprocedure('$sig')
    AND p.proowner='postgres'::regrole AND p.prosecdef
    AND p.proacl::text='{postgres=X/postgres,v3_cas_executor=X/postgres}'
    AND pg_catalog.pg_get_functiondef(p.oid) NOT LIKE
        '%p_cutover_at_utc < pg_catalog.clock_timestamp()-interval ''10 minutes''%'
    AND pg_catalog.pg_get_functiondef(p.oid) LIKE
        '%p_cutover_at_utc > pg_catalog.clock_timestamp()%';
 IF NOT FOUND THEN
  RAISE EXCEPTION 'V3_CAS_REPLACEMENT_POSTCHECK_HOLD';
 END IF;
END `$v3_cas_replace_verify`$;
"@
  return $transaction+"`n"+$inhibit+"`n"+$installed+"`n"+$post+"`nCOMMIT;"
 }
 return $transaction+"`n"+$inhibit+"`n"+$Source.Replace($lock,$gate)+"`n"+$membership+"`nCOMMIT;"
}
function Open-V3PaperIntakePair {
 $native=Get-V3PaperNativeModule
 return (& $native {Open-V3Pr661DisabledIntakeLeasePairSOURCE_ONLY @('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')})
}
function Assert-V3PaperOriginalHost([string]$Mode,[string]$PackageRoot,[string]$ExpectedReleaseCommit) {
 if($ExpectedReleaseCommit -cnotmatch '^[a-f0-9]{40}$'){throw 'V3_PAPER_RELEASE_COMMIT_REQUIRED'}
 if($env:OS -cne 'Windows_NT' -or $env:COMPUTERNAME -cne 'MINI-PC' -or $env:GITHUB_ACTIONS -eq 'true'){
  throw 'V3_PAPER_ORIGINALHOST_REQUIRED'
 }
 if($Mode -in @('PaperHostReadback','PaperRuntimeBootstrap')){
  if([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -cne 'S-1-5-18'){throw 'V3_PAPER_NATIVE_SYSTEM_TASK_REQUIRED'}
 }else{Assert-V3OriginalInteractiveOwner}
 if([IO.Path]::GetFullPath($PackageRoot).TrimEnd('\') -cne ('C:\Users\ADMIN\Trading\Staging\V3Paper-INACTIVE-'+$ExpectedReleaseCommit.Substring(0,12))){throw 'V3_PAPER_PINNED_STAGE_REQUIRED'}
}
function Assert-V3PaperCurrentSuccessor([string]$SeriesId) {
 $stamp=[datetimeoffset]::ParseExact($SeriesId.Substring('PAPER-V3-'.Length),
  "yyyyMMdd'T'HHmmss'Z'",[Globalization.CultureInfo]::InvariantCulture,[Globalization.DateTimeStyles]::AssumeUniversal)
 $now=[datetimeoffset]::UtcNow
 if($stamp -gt $now){throw 'V3_PAPER_SUCCESSOR_SERIES_OUTSIDE_CAS_WINDOW'}
 return $stamp
}
function Get-V3PaperSupersessionSettings([object]$Plan) {
 $settings=@{prior_epoch_id='';prior_commit='';prior_source_sha256='';prior_terminal_sha256='';installed_cas_sha256='';
  installed_issuer_sha256='';installed_reader_sha256='';series_time=''}
 $property=$Plan.PSObject.Properties['supersession']
 if($null -eq $property){return $settings}
 $previous=$property.Value
 $fields=@('prior_epoch_id','prior_commit','prior_source_sha256','prior_terminal_sha256','installed_cas_sha256',
  'installed_issuer_sha256','installed_reader_sha256')
 if($null -eq $previous -or @($previous.PSObject.Properties).Count -ne $fields.Count -or
    [string]$previous.prior_epoch_id -cnotmatch '^V3CAS-AUDIT-[a-f0-9]{32}$' -or
    [string]$previous.prior_commit -cnotmatch '^[a-f0-9]{40}$'){
  throw 'V3_PAPER_SUPERSESSION_PINS_REQUIRED'
 }
 foreach($field in $fields){
  $value=[string]$previous.$field
  if($field -like '*sha256' -and $value -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_PAPER_SUPERSESSION_DIGEST_HOLD'}
  $settings[$field]=$value
 }
 $settings.series_time=(Assert-V3PaperCurrentSuccessor $Plan.series_id).ToUniversalTime().ToString('o')
 return $settings
}
function Get-V3PaperNativeActionPrefix([string]$PackageRoot) {
 $launcher=Join-Path $PackageRoot 'paper_evaluator\v3_paper_minipc_native_launcher_v1.py'
 return ('-I -B "'+$launcher+'" --released-one-shot')
}
function Get-V3PaperNativeActionArguments([object]$Plan,[string]$PackageRoot,[string]$RuntimeSpecJson,
 [string]$ExpectedAuthorityAdmissionSha256,[string]$ExpectedReleaseCommit,[switch]$PrepareDisabledAction) {
   $r=$Plan.runtime_bootstrap
   $pairs=[ordered]@{'runtime-spec'=$RuntimeSpecJson;'approval-json'=$r.approval_json;
    'approval-cms'=$r.approval_cms;'admission-json'=$r.admission_json;
    'admission-sha256'=$ExpectedAuthorityAdmissionSha256;'expected-source-sha'=$ExpectedReleaseCommit;
    'host-receipt'=$r.host_receipt;'host-cms'=$r.host_cms}
   $arguments=Get-V3PaperNativeActionPrefix $PackageRoot
   foreach($key in $pairs.Keys){
    $value=[string]$pairs[$key]
    if($key -notin @('admission-sha256','expected-source-sha')){
     if(-not $value.StartsWith('C:\Users\ADMIN\Trading\',[StringComparison]::OrdinalIgnoreCase) -or
        $value.IndexOf(':',2) -ge 0 -or $value -ne [IO.Path]::GetFullPath($value)){
      throw 'V3_PAPER_BOOTSTRAP_LOCAL_TRADING_PATH_REQUIRED'
     }
     # Only the disabled action can name future Post-CAS evidence. Activation
     # still reads and independently verifies the original bytes before start.
     if(-not $PrepareDisabledAction -or $key -in @('runtime-spec','admission-json') -or
        (Test-Path -LiteralPath $value -ErrorAction Stop)){
      $null=Read-V3ReleaseLocalBytes $value
     }else{
      $parent=[IO.Path]::GetDirectoryName($value)
      while($parent){
       $directory=Get-Item -LiteralPath $parent -Force -ErrorAction Stop
       if(-not $directory.PSIsContainer -or ($directory.Attributes -band [IO.FileAttributes]::ReparsePoint)){
        throw 'V3_PAPER_BOOTSTRAP_DESTINATION_HOLD'
       }
       $parent=[IO.Path]::GetDirectoryName($parent)
      }
     }
    }
    if($value.Contains('"') -or $value.Contains("`r") -or $value.Contains("`n")){throw 'V3_PAPER_BOOTSTRAP_ARGUMENT_HOLD'}
    $arguments+=' --'+$key+' "'+$value+'"'
   }
 return $arguments
}
function Get-V3PaperStateBase([string]$ReleaseId) {
 return ('C:\Users\ADMIN\Trading\State\'+$ReleaseId)
}
function Get-V3PaperFencePath {return 'C:\Users\ADMIN\Trading\State\v3-experimental-paper-old-intake-fence.json'}
# Exact post-STOP UNKNOWN case. The historical STOP is never replayed.
function Invoke-V3PaperPostStopFenceArchive($Auth,[string]$TerminalJson,[string]$TerminalCms) {
 $series='PAPER-V3-20261114T104214Z'
 $epoch='V3CAS-AUDIT-3c6b22d02d8a413c88bfede21acce2ea'
 $localFence='c924bbbc9d47ca00cd2478ac422185e33b417026a29f32535eb2f8331e94bf34'
 $epochFence='548615beee65139c2f4cdf8172ba5ddc383d68452c41821b4af1ea2de91f4d0a'
 $terminalReceipt=[string]$Auth.claims.bindings.terminal_receipt_sha256
 $source='8b27c2392c2c8165660a40e15f5ab896c99da39befcd2201e43220acaa2e1251'
 $aclPin='6f0d59c57f3f7ce3d54f5c674c0d41c342a2a08b9a86001e59353d772f5f66f0'
 $b=$Auth.claims.bindings
 if($b.epoch_id -cne $epoch -or $b.series_id -cne $series -or
    $b.local_fence_file_sha256 -cne $localFence -or $b.epoch_fence_sha256 -cne $epochFence -or
    $terminalReceipt -cnotmatch '^[a-f0-9]{64}$'){
  throw 'V3_POSTSTOP_ARCHIVE_TARGET_HOLD'
 }
 $raw=Read-V3ReleaseLocalBytes $TerminalJson 8192
 $cms=Read-V3ReleaseLocalBytes $TerminalCms 32768
 $terminalHash=Get-V3ReleaseSha256 $raw
 if($terminalHash -cne $b.terminal_reader_sha256){throw 'V3_POSTSTOP_ARCHIVE_TERMINAL_BYTES_HOLD'}
 Assert-V3ReleaseCms $raw $cms '61d08dd9a925730f213fedc559664dbfe2a3e4f8f1ae77496b385f7d92f3bc55'
 $row=Read-V3ReleaseJson $raw
 if($row.kind -cne 'V3_CAS_PREPARED_FENCE_ABORT_READER_RECEIPT_V1' -or
    $row.epoch_id -cne $epoch -or $row.prepared_fence_sha256 -cne $epochFence -or
    $row.source_sha256 -cne $source -or $row.caller_acl_sha256 -cne $aclPin -or
    $row.receipt_sha256 -cne $terminalReceipt -or $row.issuer_actor -cne 'v3_cas_inhibit_issuer_actor' -or
    $row.state -cne 'ABORT_RECORDED_NOT_RELEASED' -or
    $row.cloud_active_series_count -ne 1 -or $row.cloud_original_active_series_count -ne 1 -or
    $row.cloud_cas_rpc_count -ne 1 -or $row.cloud_cas_rpc_acl_restricted -ne $true -or
    $row.cloud_executor_can_login -ne $false){
  throw 'V3_POSTSTOP_ARCHIVE_TERMINAL_STATE_HOLD'
 }
 $stamp=[regex]::Match([Text.Encoding]::UTF8.GetString($raw),'"observed_at_utc"\s*:\s*"(?<at>[^"]+)"')
 $observed=[datetimeoffset]::ParseExact($stamp.Groups['at'].Value,"yyyy-MM-dd'T'HH:mm:ss.ffffff'Z'",
  [Globalization.CultureInfo]::InvariantCulture,[Globalization.DateTimeStyles]::AssumeUniversal)
 Import-Module (Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1') -Force
 # The native module force-reloads authorization into its own scope.
 Import-Module (Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1') -Scope Local
 $native=Get-V3PaperNativeModule
 $mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
 $held=$false
 try{
  try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{throw 'V3_POSTSTOP_ARCHIVE_ABANDONED_OPERATOR_HOLD'}
  if(-not $held){throw 'V3_POSTSTOP_ARCHIVE_CONCURRENT_OPERATOR_HOLD'}
  $fence=Get-V3PaperFencePath
  $archive=Join-Path (Split-Path -Parent $fence) "v3-experimental-paper-old-intake-fence.aborted-$epoch.json"
  $attempt=Join-Path (Split-Path -Parent $fence) "$epoch.poststop-fence-archive.attempted.json"
  if((Test-Path -LiteralPath $attempt) -or (Test-Path -LiteralPath $archive)){
   throw 'V3_POSTSTOP_ARCHIVE_ATTEMPT_OR_DESTINATION_EXISTS_NO_RETRY'
  }
  if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $fence 8192)) -cne $localFence){
   throw 'V3_POSTSTOP_ARCHIVE_FENCE_BYTES_HOLD'
  }
  $tasks=[ordered]@{
   'CryptoMiniPC-V2R4PaperCandidates'='candidates_xml_sha256'
   'CryptoMiniPC-V2R4PaperWait'='wait_xml_sha256'
   'CryptoMiniPC-V2R4PaperLifecycle'='lifecycle_xml_sha256'
   'CryptoMiniPC-V2R4PaperCloudSync'='cloudsync_xml_sha256'
   'CryptoMiniPC-V3PaperSingleWriter'='writer_xml_sha256'
  }
  foreach($name in $tasks.Keys){
   $task=Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction Stop
   $expectedState=if($name -cin @('CryptoMiniPC-V3PaperSingleWriter','CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')){'Disabled'}else{'Running'}
   $xml=[string](Export-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction Stop)
   $xmlPin=[string]$b.($tasks[$name])
   if($xmlPin -cnotmatch '^[a-f0-9]{64}$' -or [string]$task.State -cne $expectedState -or
      (Get-V3ReleaseSha256 ([Text.Encoding]::UTF8.GetBytes($xml))) -cne $xmlPin){
    throw 'V3_POSTSTOP_ARCHIVE_HOST_TASK_STATE_OR_XML_HOLD'
   }
  }
  $pattern='(?i)(v3.*(paper|writer|release|scanner)|(paper|writer).*v3)'
  $otherTasks=@(Get-ScheduledTask -ErrorAction Stop | Where-Object {
   $_.TaskName -match $pattern -and [string]$_.State -cne 'Disabled'
  })
  $services=@(Get-CimInstance Win32_Service -ErrorAction Stop | Where-Object {
   $_.State -eq 'Running' -and [string]$_.PathName -match $pattern
  })
  $startup=@(Get-CimInstance Win32_StartupCommand -ErrorAction Stop | Where-Object {
   [string]$_.Command -match $pattern
  })
  $processes=@(Get-CimInstance Win32_Process -ErrorAction Stop)
  $writers=@($processes | Where-Object {
   [int]$_.ProcessId -ne $PID -and
   [string]$_.Name -match '^(?i:pythonw?\.exe|powershell\.exe|pwsh\.exe)$' -and
   ([string]::IsNullOrWhiteSpace([string]$_.CommandLine) -or
    [string]$_.CommandLine -match '(?i)v3.paper|v3_paper|v3-one-time|single.writer')
  })
  if($otherTasks.Count -or $services.Count -or $startup.Count -or -not $processes.Count -or $writers.Count){
   throw 'V3_POSTSTOP_ARCHIVE_WRITER_AUTHORITY_HOLD'
  }
  $now=[datetimeoffset]::UtcNow
  if($observed -gt $now -or ($now-$observed).TotalSeconds -gt 60 -or $now -ge $Auth.expires_at){
   throw 'V3_POSTSTOP_ARCHIVE_FRESHNESS_HOLD'
  }
  Write-V3PaperReceipt $attempt @{epoch_id=$epoch;series_id=$series;approval_sha256=$Auth.approval_sha256;
   terminal_reader_sha256=$terminalHash;terminal_receipt_sha256=$terminalReceipt;local_fence_file_sha256=$localFence;epoch_fence_sha256=$epochFence}
  if([datetimeoffset]::UtcNow -ge $Auth.expires_at -or
     ([datetimeoffset]::UtcNow-$observed).TotalSeconds -gt 60){
   throw 'V3_POSTSTOP_ARCHIVE_EXPIRED_AFTER_LATCH_NO_RETRY'
  }
  $null=& $native {
   param($From,$To,$Sha)
   Invoke-V3ReleasePinnedFenceRename $From $To $Sha 'C:\Users\ADMIN\Trading'
  } $fence $archive $localFence
  return @{kind='V3_PAPER_POSTSTOP_FENCE_ARCHIVE_PASS';series_id=$series;epoch_id=$epoch;
   archive_path=$archive;archive_sha256=$localFence;active_fence_present=$false;
   historical_stop_outcome='UNKNOWN';retry_authorized=$false;stage4_authorized=$false;writer_authorized=$false}
 }finally{
  if($held){$mutex.ReleaseMutex()}
  $mutex.Dispose()
 }
}

# Restore only the original, archived PR728 epoch. The archive is a read lease.
function Invoke-V3PaperPostArchiveRestore($Auth,[string]$TerminalJson,[string]$TerminalCms,[System.Management.Automation.PSModuleInfo]$NativeModule) {
 $epoch='V3CAS-AUDIT-3c6b22d02d8a413c88bfede21acce2ea'
 $series='PAPER-V3-20261114T104214Z'
 $archiveSha='c924bbbc9d47ca00cd2478ac422185e33b417026a29f32535eb2f8331e94bf34'
 $epochSha='548615beee65139c2f4cdf8172ba5ddc383d68452c41821b4af1ea2de91f4d0a'
 $b=$Auth.claims.bindings
 $receiptSha=[string]$b.terminal_receipt_sha256
 if($b.epoch_id -cne $epoch -or $b.series_id -cne $series -or
    $b.archive_sha256 -cne $archiveSha -or $b.epoch_fence_sha256 -cne $epochSha -or
    $receiptSha -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$b.archive_journal_sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_POSTARCHIVE_RESTORE_TARGET_HOLD'}
 $payload=Read-V3ReleaseLocalBytes $TerminalJson 8192
 if((Get-V3ReleaseSha256 $payload) -cne $b.terminal_reader_sha256){throw 'V3_POSTARCHIVE_RESTORE_READER_BYTES_HOLD'}
 . (Join-Path $PSScriptRoot 'v3-post-stop-unknown-quarantine-source-only.ps1')
 $pins=@{
  cloud_certificate_sha256='61d08dd9a925730f213fedc559664dbfe2a3e4f8f1ae77496b385f7d92f3bc55'
  source_sha256='8b27c2392c2c8165660a40e15f5ab896c99da39befcd2201e43220acaa2e1251'
  caller_acl_sha256='6f0d59c57f3f7ce3d54f5c674c0d41c342a2a08b9a86001e59353d772f5f66f0'
  epoch_fence_sha256=$epochSha
 }
 $null=Assert-V3PostStopSignedTerminalCloud -Payload $payload -Cms (Read-V3ReleaseLocalBytes $TerminalCms 32768) -Pins $pins -CurrentCustodyReceiptSha256 $receiptSha

 $fence=Get-V3PaperFencePath
 $state=Split-Path -Parent $fence
 $archive=Join-Path $state "v3-experimental-paper-old-intake-fence.aborted-$epoch.json"
 $archiveJournal=Join-Path $state "$epoch.poststop-fence-archive.attempted.json"
 $attempt=Join-Path $state "$epoch.postarchive-restore.attempted.json"
 $backupRoot='C:\Users\ADMIN\Trading\Research\V3Paper\PR699-Prewindow-20261108T205055122Z'
 $names=@('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')
 $writer='CryptoMiniPC-V3PaperSingleWriter'
 $rows=[ordered]@{
  'CryptoMiniPC-V2R4PaperCandidates'=@('50a5d156bd9003fcccd83ad62b09d8b2f0fd90327bd1d2769e5aba8eb2122d59','f1534d98a894f603bde011ecb226de8390b4b43788cebd7edd35a3d40d81ff5c')
  'CryptoMiniPC-V2R4PaperWait'=@('fcea4dc62feb83392b0772e8fb44498885298f4e972bf4173e75eeca5b429446','8d7434508e37f2e8676726a2b8bbbc7de37cd976b246cddc20b0bc6739f65856')
  'CryptoMiniPC-V2R4PaperLifecycle'=@('45e54191ef8c546c338ffe2aefa3459f23ee7206f5ef14bf6144e088e038aa8a','45e54191ef8c546c338ffe2aefa3459f23ee7206f5ef14bf6144e088e038aa8a')
  'CryptoMiniPC-V2R4PaperCloudSync'=@('b3fbe17d2e76cefb581556bb3cf8885f41c41d8dcca0df37f2a90a255a6a709a','b3fbe17d2e76cefb581556bb3cf8885f41c41d8dcca0df37f2a90a255a6a709a')
  'CryptoMiniPC-V3PaperSingleWriter'=@('6cd8399a126ddb327cc03d0c42304f653d0114687d49b048e880e7f14a3aef81','cda1a751d4a08db835fad7666aac74361625f370f1e16a2979553d42fe88c592')
 }
 $ctx=@{authorization=$Auth}
 $enc=[Text.UTF8Encoding]::new($false,$true)
 $mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
 $held=$false;$lease=$null
 try{
  try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{throw 'V3_POSTARCHIVE_RESTORE_ABANDONED_HOLD'}
  if(-not $held){throw 'V3_POSTARCHIVE_RESTORE_BUSY_HOLD'}
  if((Test-Path -LiteralPath $fence) -or (Test-Path -LiteralPath $attempt) -or
     (Test-Path -LiteralPath (Join-Path $state 'v2r4-technical-cutover-maintenance.json'))){
   throw 'V3_POSTARCHIVE_RESTORE_FENCE_OR_ATTEMPT_HOLD'
  }
  $lease=[IO.File]::Open($archive,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
  if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $archive 8192)) -cne $archiveSha){throw 'V3_POSTARCHIVE_RESTORE_ARCHIVE_HOLD'}
  $journalBytes=Read-V3ReleaseLocalBytes $archiveJournal 8192
  if((Get-V3ReleaseSha256 $journalBytes) -cne $b.archive_journal_sha256){throw 'V3_POSTARCHIVE_RESTORE_ARCHIVE_JOURNAL_BYTES_HOLD'}
  $journal=Read-V3ReleaseJson $journalBytes
  if($journal.epoch_id -cne $epoch -or $journal.series_id -cne $series -or
     $journal.local_fence_file_sha256 -cne $archiveSha -or $journal.epoch_fence_sha256 -cne $epochSha -or
     $journal.terminal_receipt_sha256 -cne $receiptSha){
   throw 'V3_POSTARCHIVE_RESTORE_ARCHIVE_JOURNAL_HOLD'
  }
  $arguments=@{}
  if($null -eq $NativeModule){throw 'V3_POSTARCHIVE_RESTORE_NATIVE_MODULE_HOLD'}
  $service=New-Object -ComObject Schedule.Service
  $service.Connect()
  $folder=$service.GetFolder('\')
  foreach($name in $rows.Keys){
   $task=Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction Stop
   $quiet=$name -cin ($names+@($writer))
   $expectedState=if($quiet){'Disabled'}else{'Running'}
   $instanceCount=if($quiet){0}else{1}
   $liveXml=[string](Export-ScheduledTask -TaskName $name -TaskPath '\')
   if([string]$task.State -cne $expectedState -or @($task.Actions).Count -ne 1 -or
      [string]$task.Principal.UserId -notin @('SYSTEM','NT AUTHORITY\SYSTEM','S-1-5-18') -or
      [string]$task.Settings.MultipleInstances -cne 'IgnoreNew' -or
      $folder.GetTask($name).GetInstances(0).Count -ne $instanceCount -or
      (Get-V3ReleaseSha256 ($enc.GetBytes($liveXml))) -cne $rows[$name][0]){
    throw "V3_POSTARCHIVE_RESTORE_TASK_HOLD $name"
   }
   if($quiet){
    $saved=Read-V3ReleaseLocalBytes (Join-Path $backupRoot ($name+'.xml')) 65536
    if((Get-V3ReleaseSha256 $saved) -cne $rows[$name][1]){throw "V3_POSTARCHIVE_RESTORE_ORIGINAL_HOLD $name"}
    $arguments[$name]=[string]$task.Actions[0].Arguments
    if($arguments[$name].Length -lt 10){throw "V3_POSTARCHIVE_RESTORE_ACTION_HOLD $name"}
    if($name -cin $names -and -not (& $NativeModule {param($original,$disabled) Test-V3Pr515DisabledOnlyXmlDifference $original $disabled} ($enc.GetString($saved)) $liveXml)){
     throw "V3_POSTARCHIVE_RESTORE_INTAKE_XML_DELTA_HOLD $name"
    }
    if($name -ceq $writer){
     $doc=[xml]::new()
     $doc.XmlResolver=$null
     $doc.LoadXml($enc.GetString($saved))
     $actions=@($doc.SelectNodes('/*[local-name()="Task"]/*[local-name()="Actions"]/*'))
     if($actions.Count -ne 1 -or $actions[0].LocalName -cne 'Exec'){throw 'V3_POSTARCHIVE_RESTORE_WRITER_ACTION_HOLD'}
     $writerAction=@{}
     foreach($pair in @(@('Command','Execute'),@('Arguments','Argument'),@('WorkingDirectory','WorkingDirectory'))){
      $node=$actions[0].SelectSingleNode('*[local-name()="'+$pair[0]+'"]')
      if($null -ne $node -and $node.InnerText){$writerAction[$pair[1]]=$node.InnerText}
     }
     if(-not $writerAction.ContainsKey('Execute')){throw 'V3_POSTARCHIVE_RESTORE_WRITER_EXECUTABLE_HOLD'}
    }
   }
  }
  $pattern='(?i)(v3.*(paper|writer|release|scanner)|(paper|writer).*v3)'
  if(@(Get-ScheduledTask -ErrorAction Stop | Where-Object {$_.TaskName -match $pattern -and $_.State -ne 'Disabled'}).Count -or
     @(Get-CimInstance Win32_Service -ErrorAction Stop | Where-Object {$_.State -eq 'Running' -and $_.PathName -match $pattern}).Count -or
     @(Get-CimInstance Win32_StartupCommand -ErrorAction Stop | Where-Object {$_.Command -match $pattern}).Count){
   throw 'V3_POSTARCHIVE_RESTORE_COMPETING_WRITER_HOLD'
  }
  $procs=@(Get-CimInstance Win32_Process -ErrorAction Stop)
  if(-not $procs.Count){throw 'V3_POSTARCHIVE_RESTORE_PROCESS_SNAPSHOT_HOLD'}
  foreach($proc in $procs){
   if([int]$proc.ProcessId -eq $PID -or $proc.Name -notmatch '^(?i:pythonw?\.exe|powershell\.exe|pwsh\.exe)$'){continue}
   $line=([string]$proc.CommandLine).Replace('\','/')
   if([string]::IsNullOrWhiteSpace($line) -or $line -match $pattern){throw 'V3_POSTARCHIVE_RESTORE_COMPETING_PROCESS_HOLD'}
   foreach($arg in $arguments.Values){
    if($line.IndexOf($arg.Replace('\','/'),[StringComparison]::OrdinalIgnoreCase) -ge 0){
     throw 'V3_POSTARCHIVE_RESTORE_COMPETING_INTAKE_HOLD'
    }
   }
  }
  Assert-V3PaperDeadline $ctx
  if(Test-Path -LiteralPath $fence){throw 'V3_POSTARCHIVE_RESTORE_ACTIVE_FENCE_HOLD'}
  Write-V3PaperReceipt $attempt @{epoch_id=$epoch;approval_sha256=$Auth.approval_sha256;archive_sha256=$archiveSha}
  $action=New-ScheduledTaskAction @writerAction
  Set-ScheduledTask -TaskName $writer -TaskPath '\' -Action $action -ErrorAction Stop | Out-Null
  if((Get-ScheduledTask -TaskName $writer -TaskPath '\').State -cne 'Disabled' -or
     (Get-V3ReleaseSha256 ($enc.GetBytes([string](Export-ScheduledTask -TaskName $writer -TaskPath '\')))) -cne $rows[$writer][1]){
   throw 'V3_POSTARCHIVE_RESTORE_WRITER_READBACK_HOLD_NO_RETRY'
  }
  $started=[datetimeoffset]::UtcNow
  foreach($name in $names){
   Assert-V3PaperDeadline $ctx
   Enable-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction Stop | Out-Null
   if((Get-V3ReleaseSha256 ($enc.GetBytes([string](Export-ScheduledTask -TaskName $name -TaskPath '\')))) -cne $rows[$name][1]){
    throw "V3_POSTARCHIVE_RESTORE_ENABLED_XML_HOLD_NO_RETRY $name"
   }
   if($folder.GetTask($name).GetInstances(0).Count -eq 0){
    Start-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction Stop
   }
  }
  Wait-V3PaperOriginalIntakeRestore $ctx $started
  Assert-V3PaperDeadline $ctx
  foreach($name in $rows.Keys){
   $expectedState=if($name -ceq $writer){'Disabled'}else{'Running'}
   $instanceCount=if($name -ceq $writer){0}else{1}
   if((Get-ScheduledTask -TaskName $name -TaskPath '\').State -cne $expectedState -or
      $folder.GetTask($name).GetInstances(0).Count -ne $instanceCount -or
      (Get-V3ReleaseSha256 ($enc.GetBytes([string](Export-ScheduledTask -TaskName $name -TaskPath '\')))) -cne $rows[$name][1]){
    throw "V3_POSTARCHIVE_RESTORE_FINAL_TASK_HOLD_NO_RETRY $name"
   }
  }
  if((Test-Path -LiteralPath $fence) -or
     (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $archive 8192)) -cne $archiveSha){
   throw 'V3_POSTARCHIVE_RESTORE_FINAL_ARCHIVE_HOLD_NO_RETRY'
  }
  return @{kind='V3_PAPER_POSTARCHIVE_RESTORE_PASS';epoch_id=$epoch;series_id=$series;
   archive_sha256=$archiveSha;active_fence_present=$false;writer_enabled=$false;stage4_authorized=$false;retry_authorized=$false}
 }finally{
  if($null -ne $lease){$lease.Dispose()}
  if($held){$mutex.ReleaseMutex()}
  $mutex.Dispose()
 }
}


# Parameter-only changes reuse the already admitted independent CMS signer.
# The protected local channel is data for the existing runtime, not a second
# release, authority, writer, or Cloud configuration. The Writer commits
# accepted versions at its existing lifetime-lock phase boundary.
# The signed Runtime may retain the original parameter-channel identity.
# This is provenance of the existing independently signed channel, not the
# current executable/CAS identity (which is still verified independently).
function Get-V3PaperParameterIdentity($Context) {
 $auth=$Context.authorization
 $binding=$null;$prop=$null
 if($auth.claims.PSObject.Properties['bindings']){
  $prop=$auth.claims.bindings.PSObject.Properties['position_parameter_channel_binding']
  if($prop){
   if($null -eq $prop.Value){throw 'V3_PARAMETER_RUNTIME_SCOPE_HOLD'}
   $binding=$prop.Value
  }
 }
 if($null -eq $binding){
  $binding=[pscustomobject][ordered]@{release_id=[string]$auth.claims.release_id;
   runtime_approval_sha256=[string]$auth.approval_sha256;release_commit=[string]$Context.commit;
   series_id=[string]$Context.plan.series_id;strategy_fingerprint_sha256=[string]$Context.plan.strategy_sha256}
 }
 if([string]$auth.claims.scope -cne 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -or
    $binding -isnot [pscustomobject] -or
    (($binding.PSObject.Properties.Name|Sort-Object)-join '|') -cne 'release_commit|release_id|runtime_approval_sha256|series_id|strategy_fingerprint_sha256' -or
    [string]$binding.release_id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or
    [string]$binding.runtime_approval_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$binding.release_commit -cnotmatch '^[a-f0-9]{40}$' -or
    [string]$binding.strategy_fingerprint_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$binding.series_id -cne [string]$Context.plan.series_id){
  throw 'V3_PARAMETER_RUNTIME_SCOPE_HOLD'
 }
 $planBinding=$Context.plan.PSObject.Properties['position_parameter_channel_binding']
 if($planBinding){
  if($null -eq $prop -or $null -eq $planBinding.Value -or
     (($planBinding.Value.PSObject.Properties.Name|Sort-Object)-join '|') -cne (($binding.PSObject.Properties.Name|Sort-Object)-join '|')){
   throw 'V3_PARAMETER_CHANNEL_SIGNED_BINDING_HOLD'
  }
  foreach($key in $binding.PSObject.Properties.Name){
   if([string]$binding.$key -cne [string]$planBinding.Value.$key){throw 'V3_PARAMETER_CHANNEL_SIGNED_BINDING_HOLD'}
  }
 }
 return $binding
}
function Get-V3PaperParameterDirectory($Context) {
 $identity=Get-V3PaperParameterIdentity $Context
 return ((Get-V3PaperStateBase ([string]$identity.release_id))+'.position-parameters')
}
function Assert-V3PaperParameterAcl([string]$Path,[switch]$Directory) {
 $item=Get-Item -LiteralPath $Path -Force -ErrorAction Stop
 if([bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    [bool]$item.PSIsContainer -ne [bool]$Directory){throw 'V3_PARAMETER_LOCAL_PATH_HOLD'}
 $acl=Get-Acl -LiteralPath $Path -ErrorAction Stop
 $trusted=@('S-1-5-18','S-1-5-32-544')
 if($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -cnotin $trusted -or
    ($Directory -and -not $acl.AreAccessRulesProtected)){throw 'V3_PARAMETER_ACL_HOLD'}
 # WriteData, AppendData, WriteExtendedAttributes, DeleteSubdirectoriesAndFiles,
 # WriteAttributes, Delete, ChangePermissions, TakeOwnership.
 $writeMask=2+4+16+64+256+65536+262144+524288
 foreach($ace in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])){
  if($ace.AccessControlType -eq 'Allow' -and ([int]$ace.FileSystemRights -band $writeMask) -ne 0 -and
     [string]$ace.IdentityReference.Value -cnotin $trusted){throw 'V3_PARAMETER_FOREIGN_WRITER_HOLD'}
 }
}
function Assert-V3PaperParameterPayload($p,$Context) {
 $identity=Get-V3PaperParameterIdentity $Context
 $fields='contract|kind|previous_update_sha256|release_commit|release_id|runtime_approval_sha256|series_id|strategy_fingerprint_sha256|version'
 if(((@($p.PSObject.Properties.Name)|Sort-Object)-join '|') -cne $fields -or
    [string]$p.kind -cne 'V3_PAPER_POSITION_PARAMETER_UPDATE_V1' -or
    [string]$p.release_id -cne [string]$identity.release_id -or
    [string]$p.runtime_approval_sha256 -cne [string]$identity.runtime_approval_sha256 -or
    [string]$p.release_commit -cne [string]$identity.release_commit -or
    [string]$p.series_id -cne [string]$Context.plan.series_id -or
    [string]$p.strategy_fingerprint_sha256 -cne [string]$identity.strategy_fingerprint_sha256 -or
    ($p.version -isnot [int] -and $p.version -isnot [long]) -or $p.version -lt 1 -or $p.version -gt 99999999 -or
    ($p.version -eq 1 -and $null -ne $p.previous_update_sha256) -or
    ($p.version -gt 1 -and [string]$p.previous_update_sha256 -cnotmatch '^[a-f0-9]{64}$')){
  throw 'V3_PARAMETER_SIGNED_RUNTIME_OR_VERSION_HOLD'
 }
 if($null -ne $p.contract){
  if($p.contract -isnot [pscustomobject] -or
     [string]$p.contract.kind -cne 'V3_POSITION_EXECUTION_CONTRACT_V1' -or
     [string]$p.contract.series_id -cne [string]$p.series_id -or
     [string]$p.contract.strategy_fingerprint_sha256 -cne [string]$p.strategy_fingerprint_sha256){
   throw 'V3_PARAMETER_CONTRACT_RUNTIME_HOLD'
  }
 }
}
# AUTO is an input-only request: the existing confirmed payload pins the
# one generated UTC time. Never put AUTO into a signed execution contract.
function Get-V3PaperAutoContractPin($Contract) {
 if($null -eq $Contract -or -not $Contract.PSObject.Properties['effective_from_utc']){return ''}
 $copy=Read-V3ReleaseJson -ObjectScopedKeys (ConvertTo-V3RoutineBytes $Contract)
 $copy.effective_from_utc='AUTO'
 return (Get-V3ReleaseSha256 (ConvertTo-V3RoutineBytes $copy))
}
function Resolve-V3PaperAutoParameterContract($Contract,$Channel,$Context,[string]$OperatorCommit) {
 $intent=Get-V3PaperAutoContractPin $Contract
 $tail=if($null -ne $Channel.next){$Channel.next}else{$Channel.active}
 if($null -ne $tail -and (Get-V3PaperAutoContractPin $tail.payload.contract) -ceq $intent){
  return [pscustomobject]@{contract=$tail.payload.contract;already=$true;payloadPin=$tail.update_sha256}
 }
 $candidates=@(foreach($entry in @(Get-ChildItem -LiteralPath $Channel.directory -File -Filter '*.parameter-payload.json')){
  Assert-V3PaperParameterAcl $entry.FullName
  $bytes=Read-V3ReleaseLocalBytes $entry.FullName 18000
  $saved=Read-V3ReleaseJson -ObjectScopedKeys $bytes
  if((Get-V3PaperAutoContractPin $saved.contract) -cne $intent){continue}
  Assert-V3PaperParameterPayload $saved $Context
  $contractPin=Get-V3ReleaseSha256 (ConvertTo-V3RoutineBytes $saved.contract)
  $payloadPin=Get-V3ReleaseSha256 $bytes
  $id='V3-ONETIME-'+(Get-V3ReleaseSha256 (ConvertTo-V3RoutineBytes @($OperatorCommit,$contractPin,$payloadPin))).Substring(0,32)
  if($entry.Name -cne ($id+'.parameter-payload.json') -or
     $saved.version -ne ($Channel.tail_version+1) -or
     [string]$saved.previous_update_sha256 -cne [string]$Channel.tail_sha256 -or
     ($saved.contract.effective_from_utc -isnot [datetime] -and
      [string]$saved.contract.effective_from_utc -cnotmatch '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')){
   throw 'V3_PARAMETER_CONFIRMED_PAYLOAD_DRIFT_HOLD'
  }
  [pscustomobject]@{contract=$saved.contract;already=$false;payloadPin=$payloadPin}
 })
 if($candidates.Count -gt 1){throw 'V3_PARAMETER_CONFIRMED_PAYLOAD_DRIFT_HOLD'}
 if($candidates.Count -eq 1){return $candidates[0]}
 $Contract.effective_from_utc=[datetime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ',[Globalization.CultureInfo]::InvariantCulture)
 return [pscustomobject]@{contract=$Contract;already=$false;payloadPin=$null}
}
function Read-V3PaperParameterEnvelope([byte[]]$Raw,$Context,[string]$Pin) {
 $wire=Read-V3ReleaseJson -ObjectScopedKeys $Raw
 if(((@($wire.PSObject.Properties.Name)|Sort-Object)-join '|') -cne 'cms_base64|kind|payload_base64' -or
    [string]$wire.kind -cne 'V3_PAPER_POSITION_PARAMETER_CMS_V1' -or
    $wire.payload_base64 -isnot [string] -or $wire.cms_base64 -isnot [string] -or
    $wire.payload_base64.Length -gt 24000 -or $wire.cms_base64.Length -gt 44000){
  throw 'V3_PARAMETER_ENVELOPE_HOLD'
 }
 $payload=[Convert]::FromBase64String($wire.payload_base64)
 $cms=[Convert]::FromBase64String($wire.cms_base64)
 if($payload.Length -gt 18000){throw 'V3_PARAMETER_PAYLOAD_SIZE_HOLD'}
 Assert-V3ReleaseCms $payload $cms $Pin
 $p=Read-V3ReleaseJson -ObjectScopedKeys $payload
 Assert-V3PaperParameterPayload $p $Context
 return [pscustomobject]@{payload=$p;payload_base64=$wire.payload_base64;
  envelope_base64=[Convert]::ToBase64String($Raw);update_sha256=(Get-V3ReleaseSha256 $payload)}
}
function Set-V3PaperParameterFileOwner([string]$Path) {
 $acl=Get-Acl -LiteralPath $Path -ErrorAction Stop
 $acl.SetOwner([Security.Principal.SecurityIdentifier]::new('S-1-5-32-544'))
 Set-Acl -LiteralPath $Path -AclObject $acl -ErrorAction Stop
 Assert-V3PaperParameterAcl $Path
}
function Initialize-V3PaperPositionParameterChannel($Context,[string]$Pin) {
 $identity=Get-V3PaperParameterIdentity $Context
 if($Context.authorization.claims.PSObject.Properties['bindings'] -and $Context.authorization.claims.bindings.PSObject.Properties['position_parameter_channel_binding']){
  # Missing, foreign or corrupt originals cannot create a replacement genesis.
  # The existing signed CAS/STOP binding also pins the final stopped head.
  $channel=Read-V3PaperParameterHead $Context $Pin
  $stopPath=(Get-V3PaperStateBase ([string]$Context.authorization.claims.release_id))+'.same-series.stop.completed.json'
  $stopRaw=Read-V3ReleaseLocalBytes $stopPath
  if((Get-V3ReleaseSha256 $stopRaw) -cne [string]$Context.plan.same_series_runtime_transition_binding.stop_receipt_sha256){
   throw 'V3_PARAMETER_STOP_CHANNEL_DRIFT_HOLD'
  }
  $stop=Read-V3ReleaseJson -ObjectScopedKeys $stopRaw
  if([string]$stop.position_parameter_head_sha256 -cne [string]$channel.head_sha256 -or
     $stop.position_parameter_tail_version -ne $channel.tail_version -or
     [string]$stop.position_parameter_tail_sha256 -cne [string]$channel.tail_sha256){
   throw 'V3_PARAMETER_STOP_CHANNEL_DRIFT_HOLD'
  }
  return
 }
 $dir=Get-V3PaperParameterDirectory $Context
 $headPath=Join-Path $dir 'head.json'
 if([IO.Directory]::Exists($dir)){
  Assert-V3PaperParameterAcl $dir -Directory
  Assert-V3PaperParameterAcl $headPath
  $head=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes $headPath)
  if([string]$head.kind -cne 'V3_PAPER_POSITION_PARAMETER_HEAD_V1' -or
     [string]$head.runtime_approval_sha256 -cne [string]$identity.runtime_approval_sha256 -or
     $head.version -ne 0 -or $null -ne $head.update_sha256 -or $null -ne $head.accepted_at_utc -or
     @($head.existing_policy_migrations.PSObject.Properties).Count -ne 0 -or
     [IO.File]::Exists((Join-Path $dir '00000001.json'))){throw 'V3_PARAMETER_GENESIS_DRIFT_HOLD'}
  return
 }
 $acl=[Security.AccessControl.DirectorySecurity]::new()
 $admin=[Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
 $acl.SetOwner($admin)
 $acl.SetAccessRuleProtection($true,$false)
 foreach($sid in @('S-1-5-18','S-1-5-32-544')){
  $rule=[Security.AccessControl.FileSystemAccessRule]::new(
   [Security.Principal.SecurityIdentifier]::new($sid),
   [Security.AccessControl.FileSystemRights]::FullControl,
   ([Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [Security.AccessControl.InheritanceFlags]::ObjectInherit),
   [Security.AccessControl.PropagationFlags]::None,[Security.AccessControl.AccessControlType]::Allow)
  $acl.AddAccessRule($rule)
 }
 [void][IO.Directory]::CreateDirectory($dir,$acl)
 Assert-V3PaperParameterAcl $dir -Directory
 Write-V3PaperReceipt $headPath ([ordered]@{kind='V3_PAPER_POSITION_PARAMETER_HEAD_V1';
  runtime_approval_sha256=$Context.authorization.approval_sha256;version=0;update_sha256=$null;accepted_at_utc=$null;existing_policy_migrations=@{}})
 Set-V3PaperParameterFileOwner $headPath
}
function Read-V3PaperParameterHead($Context,[string]$Pin) {
 $identity=Get-V3PaperParameterIdentity $Context
 $dir=Get-V3PaperParameterDirectory $Context
 Assert-V3PaperParameterAcl $dir -Directory
 $headPath=Join-Path $dir 'head.json'
 Assert-V3PaperParameterAcl $headPath
 $headRaw=Read-V3ReleaseLocalBytes $headPath 16384
 $head=Read-V3ReleaseJson -ObjectScopedKeys $headRaw
 if(((@($head.PSObject.Properties.Name)|Sort-Object)-join '|') -cne 'accepted_at_utc|existing_policy_migrations|kind|runtime_approval_sha256|update_sha256|version' -or
    [string]$head.kind -cne 'V3_PAPER_POSITION_PARAMETER_HEAD_V1' -or
    [string]$head.runtime_approval_sha256 -cne [string]$identity.runtime_approval_sha256 -or
    ($head.version -isnot [int] -and $head.version -isnot [long]) -or $head.version -lt 0 -or $head.version -gt 99999999){
  throw 'V3_PARAMETER_HEAD_IDENTITY_HOLD'
 }
 if($head.existing_policy_migrations -isnot [pscustomobject] -or @($head.existing_policy_migrations.PSObject.Properties).Count -gt 100){throw 'V3_PARAMETER_HEAD_MIGRATION_HOLD'}
 foreach($field in $head.existing_policy_migrations.PSObject.Properties){
  if($field.Name -cnotmatch '^[A-Za-z0-9_./-]{1,150}$' -or [string]$field.Value -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_PARAMETER_HEAD_MIGRATION_HOLD'}
 }
 $active=$null
 if($head.version -eq 0){
  if($null -ne $head.update_sha256 -or $null -ne $head.accepted_at_utc -or @($head.existing_policy_migrations.PSObject.Properties).Count){throw 'V3_PARAMETER_GENESIS_DRIFT_HOLD'}
 }else{
  $activePath=Join-Path $dir ('{0:D8}.json' -f [int]$head.version)
  Assert-V3PaperParameterAcl $activePath
  $active=Read-V3PaperParameterEnvelope (Read-V3ReleaseLocalBytes $activePath) $Context $Pin
  if($active.payload.version -ne $head.version -or $active.update_sha256 -cne [string]$head.update_sha256 -or
     ($head.accepted_at_utc -isnot [datetime] -and [string]$head.accepted_at_utc -notmatch '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|\+00:00)$') -or
     ($head.accepted_at_utc -is [datetime] -and $head.accepted_at_utc.Kind -eq [DateTimeKind]::Unspecified) -or
     [datetimeoffset]$head.accepted_at_utc -gt [datetimeoffset]::UtcNow){throw 'V3_PARAMETER_ACTIVE_HEAD_DRIFT_HOLD'}
  if($head.version -gt 1){
   $previousPath=Join-Path $dir ('{0:D8}.json' -f ([int]$head.version-1))
   Assert-V3PaperParameterAcl $previousPath
   $previous=Read-V3PaperParameterEnvelope (Read-V3ReleaseLocalBytes $previousPath) $Context $Pin
   if($previous.payload.version -ne ($head.version-1) -or
      $previous.update_sha256 -cne [string]$active.payload.previous_update_sha256){throw 'V3_PARAMETER_HISTORY_DRIFT_HOLD'}
  }
 }
 # Consecutive signed pending versions may supersede an unaccepted version.
 # Do not silently delete a rejected/staged record or require a new release.
 $next=$null;$tailVersion=[int]$head.version;$tailSha=$head.update_sha256
 for($i=0;$i -le 16;$i++){
  $nextPath=Join-Path $dir ('{0:D8}.json' -f ($tailVersion+1))
  if(-not [IO.File]::Exists($nextPath)){break}
  if($i -eq 16){throw 'V3_PARAMETER_PENDING_CAPACITY_HOLD'}
  Assert-V3PaperParameterAcl $nextPath
  $next=Read-V3PaperParameterEnvelope (Read-V3ReleaseLocalBytes $nextPath) $Context $Pin
  if($next.payload.version -ne ($tailVersion+1) -or
     [string]$next.payload.previous_update_sha256 -cne [string]$tailSha){throw 'V3_PARAMETER_PENDING_HISTORY_DRIFT_HOLD'}
  $tailVersion=[int]$next.payload.version;$tailSha=$next.update_sha256
 }
 return [pscustomobject]@{directory=$dir;head=$head;head_sha256=(Get-V3ReleaseSha256 $headRaw);active=$active;next=$next;tail_version=$tailVersion;tail_sha256=$tailSha}
}
function Read-V3PaperPositionParameterChannel($Context,[string]$Pin) {
 # Failure of optional parameter evidence cannot suppress original stop/ACK
 # work. Python receives only a fixed HOLD state and suppresses optional
 # policy and additional intake until the exact signed channel is readable.
 try{
  $s=Read-V3PaperParameterHead $Context $Pin
  $identity=Get-V3PaperParameterIdentity $Context
  $out=[ordered]@{kind='V3_PAPER_POSITION_PARAMETER_READBACK_V1';status='READY';
   release_id=[string]$identity.release_id;version=[int]$s.head.version;update_sha256=$s.head.update_sha256;accepted_at_utc=$s.head.accepted_at_utc;
   existing_policy_migrations=$s.head.existing_policy_migrations;head_sha256=$s.head_sha256;active_payload_base64=$null;pending_payload_base64=$null;pending_update_sha256=$null}
  if($Context.authorization.claims.PSObject.Properties['bindings'] -and $Context.authorization.claims.bindings.PSObject.Properties['position_parameter_channel_binding']){$out.channel_binding=$identity}
  if($null -ne $s.active){$out.active_payload_base64=$s.active.payload_base64;$out.accepted_at_utc=([datetimeoffset]$s.head.accepted_at_utc).ToUniversalTime().ToString('o')}
  if($null -ne $s.next){
   $out.pending_payload_base64=$s.next.payload_base64
   $out.pending_update_sha256=$s.next.update_sha256
  }
  return $out
 }catch{
  return @{kind='V3_PAPER_POSITION_PARAMETER_READBACK_V1';status='HOLD_PARAMETER_EVIDENCE';optional_policy_authorized=$false}
 }
}
function Assert-V3PaperParameterContractCompatible($Context,$identity,[string]$EnvelopePath,[string]$Digest,[string]$PackageRoot) {
 # Execute the existing Python contract validator through the exact
 # retained-snapshot read-only entry before publishing any signed input.
 $python='C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe'
 if((Get-FileHash -LiteralPath $python -Algorithm SHA256 -ErrorAction Stop).Hash -ine '72b29481593c5da37c99248c82777fbfb56217ea7809b771bc760d0a9ecb179b'){throw 'V3_PARAMETER_VALIDATOR_PYTHON_PIN_HOLD'}
 $launcher=Join-Path $PackageRoot 'paper_evaluator/v3_paper_minipc_native_launcher_v1.py'
 $wire=@(& $python -I -B $launcher --position-parameter-contract-readonly --expected-source-sha $Context.commit --proposed-v3-series $Context.plan.series_id --expected-strategy-sha $Context.plan.strategy_sha256 --parameter-origin-source-sha $identity.release_commit --parameter-origin-strategy-sha $identity.strategy_fingerprint_sha256 --parameter-envelope $EnvelopePath --expected-update-sha $Digest)
 if($LASTEXITCODE -ne 0 -or $wire.Count -ne 1 -or ([string]$wire[0]).Length -gt 2048){throw 'V3_PARAMETER_VALIDATOR_HOLD'}
 $verified=$wire[0]|ConvertFrom-Json -ErrorAction Stop
 if([string]$verified.kind -cne 'V3_PAPER_POSITION_PARAMETER_CONTRACT_READONLY_PASS_V1' -or
    [string]$verified.update_sha256 -cne $Digest){throw 'V3_PARAMETER_VALIDATOR_READBACK_HOLD'}
}
function Stage-V3PaperPositionParameters($Context,[string]$Pin,[string]$EnvelopePath,[string]$PackageRoot) {
 $s=Read-V3PaperParameterHead $Context $Pin
 $identity=Get-V3PaperParameterIdentity $Context
 $raw=Read-V3ReleaseLocalBytes $EnvelopePath
 $update=Read-V3PaperParameterEnvelope $raw $Context $Pin
 if($update.payload.version -eq $s.head.version -and $update.update_sha256 -ceq [string]$s.head.update_sha256){
  return @{kind='V3_PAPER_PARAMETER_ALREADY_ACCEPTED_V1';version=$s.head.version;update_sha256=$update.update_sha256;runtime_restarted=$false}
 }
 if($null -ne $s.next -and $update.payload.version -eq $s.tail_version -and $update.update_sha256 -ceq $s.tail_sha256){
  return @{kind='V3_PAPER_PARAMETER_STAGED_FOR_WRITER_V1';version=$update.payload.version;update_sha256=$update.update_sha256;runtime_restarted=$false;active_policy_claimed=$false}
 }
 if($update.payload.version -ne ($s.tail_version+1) -or
    [string]$update.payload.previous_update_sha256 -cne [string]$s.tail_sha256 -or
    ($s.tail_version-$s.head.version) -ge 16){throw 'V3_PARAMETER_NEXT_VERSION_REQUIRED'}
 Assert-V3PaperParameterContractCompatible $Context $identity $EnvelopePath $update.update_sha256 $PackageRoot
 & {
  # Publish immutable input atomically. The Writer, never this transport,
  # advances the protected head only after validating the economic contract
  # and current journal at its existing lifetime-lock boundary.
  $dest=Join-Path $s.directory ('{0:D8}.json' -f [int]$update.payload.version)
  $tmp=Join-Path $s.directory ([guid]::NewGuid().ToString('N')+'.tmp')
  try{
   $file=[IO.File]::Open($tmp,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
   try{$file.Write($raw,0,$raw.Length);$file.Flush($true)}finally{$file.Dispose()}
   Set-V3PaperParameterFileOwner $tmp
   [IO.File]::Move($tmp,$dest)
  }finally{if([IO.File]::Exists($tmp)){[IO.File]::Delete($tmp)}}
 }
 return @{kind='V3_PAPER_PARAMETER_STAGED_FOR_WRITER_V1';version=$update.payload.version;
  update_sha256=$update.update_sha256;runtime_restarted=$false;active_policy_claimed=$false}
}

function Invoke-V3OneTimePaperRelease {
 [CmdletBinding()]
 param([string]$Mode,[string]$PackageRoot,[string]$ApprovalJson,[string]$ApprovalCms,
 [string]$AuthorityAdmissionJson,[string]$ExpectedAuthorityAdmissionSha256,[string]$ExpectedReleaseCommit,
 [string]$PaperPlanJson,[string]$RuntimeSpecJson,[string]$HostReceiptJson,[string]$HostReceiptCms,
 [Security.SecureString]$PostgresPassword,[string]$CaFile,[switch]$ReplaceExistingCas,[switch]$RequireFreshAftercare,[string]$ParameterContractJson='',[string]$ParameterOperatorCommit='',[int]$ParameterWaitSeconds=1800,[switch]$RollbackReadOnly)
 if($RollbackReadOnly -and $Mode -cnotin @('PaperRollback','PaperResume')){throw 'V3_ROLLBACK_READONLY_MODE_REQUIRED'}
 if($RequireFreshAftercare -and $Mode -cne 'PaperHostReadback'){throw 'V3_PAPER_AFTERCARE_RECHECK_MODE_HOLD'}
 $scope=@{PaperOpenEpoch='CLOUD_STAGE4_EPOCH_OPEN';PaperSealEpoch='CLOUD_STAGE5_EPOCH_SEAL';PaperPrepare='V3_PAPER_PREPARE';PaperStop='V3_PAPER_STOP';PaperCas='V3_PAPER_CAS';InstallPaperCas='V3_PAPER_CAS_INSTALL';
  PaperActivate='V3_PAPER_ACTIVATE';PaperRollback='V3_PAPER_ROLLBACK';PaperPostStopFenceArchive='V3_PAPER_POSTSTOP_FENCE_ARCHIVE';PaperPostArchiveRestore='V3_PAPER_POSTARCHIVE_RESTORE';PaperHostReadback='V3_PAPER_RUNTIME';PaperRuntimeBootstrap='V3_PAPER_RUNTIME';PaperResume='V3_PAPER_RESUME';PaperSameSeriesStop='V3_PAPER_SAME_SERIES_STOP';PaperSameSeriesRebind='V3_PAPER_SAME_SERIES_REBIND';PaperSameSeriesPrepareStart='V3_PAPER_SAME_SERIES_PREPARE_START';PaperSameSeriesRestore='V3_PAPER_SAME_SERIES_PRECOMMIT_RESTORE';PaperStagePositionParameters='V3_PAPER_RUNTIME_UNTIL_REVOKED'}[$Mode]
 if(-not $scope){throw 'V3_PAPER_UNKNOWN_MODE'}
 if(($Mode -ceq 'PaperStagePositionParameters') -ne [bool]($ParameterContractJson -and $ParameterOperatorCommit)){throw 'V3_PARAMETER_EXACT_MODE_INPUT_REQUIRED'}
 if($ReplaceExistingCas -and $Mode -cne 'InstallPaperCas'){throw 'V3_CAS_REPLACEMENT_MODE_HOLD'}
 Assert-V3PaperOriginalHost $Mode $PackageRoot $ExpectedReleaseCommit
 $inventory=Get-V3PaperReleaseInventory $PackageRoot
 if($Mode -eq 'PaperPostArchiveRestore'){
  $rel='tools/v3-post-stop-unknown-quarantine-source-only.ps1'
  $inventory[$rel]=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $PackageRoot $rel) 1048576)
 }
 $leases=Open-V3ReleasePackageReadLease $PackageRoot $inventory
 $mutex=$null;$held=$false;$intakePair=$null
 try{
  $admissionBytes=Read-V3ReleaseLocalBytes $AuthorityAdmissionJson
  $admission=Read-V3ReleaseJson $admissionBytes
  $approvalBytes=Read-V3ReleaseLocalBytes $ApprovalJson
  $resumePackage=$Mode -ceq 'PaperResume' -and [string]$admission.kind -cin @('V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2','V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1')
  if($resumePackage){
   $scope=[string](Read-V3ReleaseJson $approvalBytes).scope
   $resumeScopes=@('V3_PAPER_SAME_SERIES_PREPARE_START','V3_PAPER_ACTIVATE')
   if($RollbackReadOnly){$resumeScopes+='V3_PAPER_RUNTIME_UNTIL_REVOKED'}
   if($scope -cnotin $resumeScopes){
    throw 'V3_PAPER_RESUME_EXISTING_POSTCAS_PHASE_AUTHORITY_REQUIRED'
   }
  }
  $routineMode=$resumePackage -or $Mode -cin @('PaperSameSeriesStop','PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperSameSeriesRestore','PaperActivate',
   'PaperHostReadback','PaperRuntimeBootstrap','PaperStagePositionParameters')
  $pin=Assert-V3ReleaseAuthorityAdmission $admissionBytes $ExpectedAuthorityAdmissionSha256 $ExpectedReleaseCommit -AllowPaperRoutineAdmission:$routineMode
  $repeated=$false
  if($Mode -in @('PaperHostReadback','PaperRuntimeBootstrap')){
   # This untrusted discriminator selects the signature scope only.
   # The original bytes are pinned and checked again after CMS verification.
   $runtimeHeader=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes $RuntimeSpecJson)
   $repeated=[string]$runtimeHeader.kind -cin @('V3_NATIVE_REPEATED_PAPER_RUNTIME_SPEC_V1','V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1')
   if([string]$runtimeHeader.kind -ceq 'V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1'){$scope='V3_PAPER_RUNTIME_UNTIL_REVOKED'}
   elseif($repeated){$scope='V3_PAPER_RUNTIME_REPEATED'}
   elseif($Mode -eq 'PaperRuntimeBootstrap'){throw 'V3_PAPER_RUNTIME_SCOPE_DRIFT'}
  }
  if($RequireFreshAftercare -and -not $repeated){throw 'V3_PAPER_AFTERCARE_RECHECK_SCOPE_HOLD'}
  $approvalSignature=Read-V3ReleaseLocalBytes $ApprovalCms 32768
  $auth=Assert-V3OneTimeReleaseAuthorization -Payload $approvalBytes -Cms $approvalSignature `
   -ReviewedAuthorityCertificateSha256 $pin -Scope $scope -ExpectedReleaseCommit $ExpectedReleaseCommit -ExpectedArtifacts $inventory
  Assert-V3PaperRoutineAdmissionCmsBinding $admission $auth $ExpectedAuthorityAdmissionSha256
   $continuousPaper=($repeated -and [string]$auth.claims.scope -ceq 'V3_PAPER_RUNTIME_UNTIL_REVOKED')
  if($Mode -cin @('PaperSameSeriesStop','PaperSameSeriesRebind','PaperSameSeriesRestore')){
   if(-not $inventory.ContainsKey('tools/v3-one-time-paper-same-series.ps1') -or
      -not $inventory.ContainsKey('supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql')){
    throw 'V3_REBIND_SIGNED_ARTIFACTS_REQUIRED'
   }
   . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
   return Invoke-V3PaperSameSeries -Mode $Mode -Auth $auth -AuthorityPin $pin -PackageRoot $PackageRoot -PlanJson $PaperPlanJson -HostReceiptJson $HostReceiptJson -HostReceiptCms $HostReceiptCms -Inventory $inventory -PostgresPassword $PostgresPassword -CaFile $CaFile
  }
  if($Mode -eq 'PaperPostArchiveRestore'){
   $nativePath=Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1'
   $native=@(Import-Module -Name $nativePath -Force -PassThru -ErrorAction Stop |
    Where-Object {$_.Path -ieq $nativePath})
   if($native.Count -ne 1){throw 'V3_POSTARCHIVE_RESTORE_NATIVE_MODULE_HOLD'}
   Import-Module (Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1') -Scope Local
   return Invoke-V3PaperPostArchiveRestore $auth $HostReceiptJson $HostReceiptCms -NativeModule $native[0]
  }
  if($Mode -eq 'PaperPostStopFenceArchive'){
   return Invoke-V3PaperPostStopFenceArchive $auth $HostReceiptJson $HostReceiptCms
  }
  $b=$auth.claims.bindings
  if([string]$b.reader_certificate_sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_PAPER_INDEPENDENT_READER_PIN_REQUIRED'}
  $ctx=[pscustomobject]@{authorization=$auth;commit=$ExpectedReleaseCommit;plan=$null;
   fence=(Get-V3PaperFencePath)}
  $casReceiptHash=if($Mode -eq 'PaperActivate'){Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $HostReceiptJson)}
  elseif($Mode -ceq 'PaperSameSeriesPrepareStart'){
   if([string]$b.host_receipt_sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_PREPARE_SIGNED_READER_PIN_HOLD'}
   [string]$b.host_receipt_sha256
  }
  $receipt=if($Mode -ne 'PaperOpenEpoch'){Read-V3PaperIndependentReceipt $ctx $HostReceiptJson $HostReceiptCms $casReceiptHash -CurrentObservation:$RollbackReadOnly}
  if($Mode -in @('PaperHostReadback','PaperRuntimeBootstrap','PaperStagePositionParameters')){
   if($Mode -ceq 'PaperStagePositionParameters'){$repeated=$true}
   $spec=Read-V3PaperPinnedJson $RuntimeSpecJson $b.runtime_spec_sha256
   $plan=Read-V3PaperPinnedJson $spec.paper_plan $b.plan_sha256;$ctx.plan=$plan
   Assert-V3PaperRuntimeSpec $spec $plan
   if($repeated -ne ([string]$spec.kind -cin @('V3_NATIVE_REPEATED_PAPER_RUNTIME_SPEC_V1','V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1'))){
    throw 'V3_PAPER_RUNTIME_SCOPE_DRIFT'
   }
   if($repeated){
    $runtimeLease=Get-V3PaperRepeatedStart $ctx $spec $receipt
    $activation=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes ((Get-V3PaperStateBase $auth.claims.release_id)+'.activate.attempted.json'))
    if([string]$activation.runtime_approval_sha256 -cne $auth.approval_sha256 -or
       [string]$activation.post_cas_receipt_sha256 -cne [string]$b.host_receipt_sha256){
     throw 'V3_PAPER_RUNTIME_ACTIVATION_BINDING_HOLD'
    }
   }elseif([string]$receipt.kind -cne 'V3_NATIVE_ONE_OWNER_POST_CAS_ORIGINALHOST_READBACK_V1' -or
      [string]$receipt.release_repo_sha -cne $ExpectedReleaseCommit){throw 'V3_PAPER_HOST_RECEIPT_KIND_HOLD'}
   Import-Module (Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1') -Force
   Import-Module (Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1') -Scope Local
    if($Mode -eq 'PaperHostReadback'){Assert-V3PaperTaskPins $plan -AllowDisabledIntake -AllowRunningWriter -ObserveAftercareRestart:$repeated -SkipHistoricalAftercare:$continuousPaper}
   Assert-V3PaperProcesses $plan -Absent
   $null=Assert-V3PaperFence $ctx @('CLOUD_COMMITTED')
   if($repeated){Assert-V3PaperNoCompetingTasks}
   if($Mode -ceq 'PaperStagePositionParameters'){
    if([string]$auth.claims.scope -cne 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -or
       [string]$spec.kind -cne 'V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1'){throw 'V3_PARAMETER_UNBOUNDED_RUNTIME_REQUIRED'}
    $writer=Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -ErrorAction Stop
    if([string]$writer.State -cne 'Running' -or $writer.Settings.Enabled -ne $true -or @($writer.Actions).Count -ne 1 -or
       (Get-V3PaperTaskActionSha256 $writer.Actions[0]) -cne [string]$b.start_authority.native_task_action_sha256){
     throw 'V3_PARAMETER_CURRENT_WRITER_REQUIRED'
    }
    Assert-V3PaperTaskPins $plan -AllowDisabledIntake -AllowRunningWriter -ObserveAftercareRestart
    Assert-V3PaperDeadline $ctx
    # The strategy operation carries the complete JSON value inline.
    $parameterIdentity=Get-V3PaperParameterIdentity $ctx
    $contractText=$ParameterContractJson
    $contractBytes=[Text.UTF8Encoding]::new($false,$true).GetBytes($contractText)
    if($contractBytes.Length -lt 2 -or $contractBytes.Length -gt 18000){throw 'V3_PARAMETER_CONTRACT_SIZE_HOLD'}
    $contract=if($contractText.Trim() -cne 'null'){Read-V3ReleaseJson -ObjectScopedKeys $contractBytes}
    if($null -ne $contract){
     foreach($field in @('explicit_owner_strategy_decision','owner_strategy_decision_sha256',
      'economic_evidence_sha256','budget_source_sha256')){
      $contract.PSObject.Properties.Remove($field)
     }
     foreach($key in @('series_id','strategy_fingerprint_sha256')){
      $value=if($key -ceq 'series_id'){[string]$plan.series_id}else{[string]$parameterIdentity.strategy_fingerprint_sha256}
      if(-not $contract.PSObject.Properties[$key]){$contract|Add-Member NoteProperty $key $value}
      elseif($key -ceq 'strategy_fingerprint_sha256' -and [string]$contract.$key -ceq [string]$plan.strategy_sha256){$contract.$key=$value}
     }
    }
    $autoTime=$null -ne $contract -and $contract.PSObject.Properties['effective_from_utc'] -and
       [string]$contract.effective_from_utc -ceq 'AUTO'
    # Serialize time selection and confirmation using the existing cutover
    # mutex; release it before waiting for the independent Notebook signer.
    if($autoTime){
     $mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
     try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{$held=$true;throw 'V3_PARAMETER_ABANDONED_OPERATOR_HOLD'}
     if(-not $held){throw 'V3_PARAMETER_CONCURRENT_OPERATOR_HOLD'}
    }
    $channel=Read-V3PaperParameterHead $ctx $pin
    $autoAlready=$false;$autoPayloadPin=$null
    if($autoTime){
     $resolved=Resolve-V3PaperAutoParameterContract $contract $channel $ctx $ParameterOperatorCommit
     $contract=$resolved.contract
     $autoAlready=$resolved.already;$autoPayloadPin=$resolved.payloadPin
     $contractBytes=ConvertTo-V3RoutineBytes $contract
     $contractText=[Text.UTF8Encoding]::new($false,$true).GetString($contractBytes)
    }
    $contractPin=Get-V3ReleaseSha256 $contractBytes
    # If publishing succeeded before cleanup, the signed channel already
    # holds this exact operation. Report that result instead of appending it.
    if($channel.tail_sha256){
     $previousId='V3-ONETIME-'+(Get-V3ReleaseSha256 (ConvertTo-V3RoutineBytes @($ParameterOperatorCommit,$contractPin,$channel.tail_sha256))).Substring(0,32)
     $previous=Join-Path $channel.directory ($previousId+'.parameter-payload.json')
     if(Test-Path -LiteralPath $previous -PathType Leaf){
      Assert-V3PaperParameterAcl $previous
      if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $previous 18000)) -cne $channel.tail_sha256){
       throw 'V3_PARAMETER_CONFIRMED_PAYLOAD_DRIFT_HOLD'
      }
      [IO.File]::Delete($previous)
      $kind=if($channel.head.version -eq $channel.tail_version){'V3_PAPER_PARAMETER_ALREADY_ACCEPTED_V1'}else{'V3_PAPER_PARAMETER_STAGED_FOR_WRITER_V1'}
      return @{kind=$kind;version=$channel.tail_version;update_sha256=$channel.tail_sha256;runtime_restarted=$false}
     }
    }
    if($autoAlready){
     $kind=if($channel.head.version -eq $channel.tail_version){'V3_PAPER_PARAMETER_ALREADY_ACCEPTED_V1'}else{'V3_PAPER_PARAMETER_STAGED_FOR_WRITER_V1'}
     return @{kind=$kind;version=$channel.tail_version;update_sha256=$channel.tail_sha256;runtime_restarted=$false}
    }
    if($channel.tail_version -ge 99999999 -or ($channel.tail_version-$channel.head.version) -ge 16){
     throw 'V3_PARAMETER_NEXT_VERSION_REQUIRED'
    }
    $payload=[ordered]@{kind='V3_PAPER_POSITION_PARAMETER_UPDATE_V1';release_id=[string]$parameterIdentity.release_id;
     runtime_approval_sha256=[string]$parameterIdentity.runtime_approval_sha256;release_commit=[string]$parameterIdentity.release_commit;series_id=[string]$plan.series_id;
     strategy_fingerprint_sha256=[string]$parameterIdentity.strategy_fingerprint_sha256;version=($channel.tail_version+1);
     previous_update_sha256=$channel.tail_sha256;contract=$contract}
    $payloadBytes=ConvertTo-V3RoutineBytes $payload
    if($payloadBytes.Length -gt 18000){throw 'V3_PARAMETER_PAYLOAD_SIZE_HOLD'}
    Assert-V3PaperParameterPayload (Read-V3ReleaseJson -ObjectScopedKeys $payloadBytes) $ctx
    $payloadPin=Get-V3ReleaseSha256 $payloadBytes
    if($autoPayloadPin -and $payloadPin -cne $autoPayloadPin){throw 'V3_PARAMETER_CONFIRMED_PAYLOAD_DRIFT_HOLD'}
    $id='V3-ONETIME-'+(Get-V3ReleaseSha256 (ConvertTo-V3RoutineBytes @($ParameterOperatorCommit,$contractPin,$payloadPin))).Substring(0,32)
    $phase='PaperStagePositionParameters'
    $share=Get-V3RoutineHandoffDirectory 'MiniPC' $id
    $confirmed=Join-Path $channel.directory ($id+'.parameter-payload.json')
    if(Test-Path -LiteralPath $confirmed -PathType Leaf){
     Assert-V3PaperParameterAcl $confirmed
     if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $confirmed 18000)) -cne $payloadPin){
      throw 'V3_PARAMETER_CONFIRMED_PAYLOAD_DRIFT_HOLD'
     }
    }else{
     Write-Host $contractText
     Confirm-V3PaperOperationCode 'Parameters' $ctx.commit ('SHA256 '+$contractPin)
     Write-V3RoutineNewBytes $confirmed $payloadBytes
     Set-V3PaperParameterFileOwner $confirmed
    }
    if($autoTime){$mutex.ReleaseMutex();$held=$false;$mutex.Dispose();$mutex=$null}
    if(-not (Test-Path -LiteralPath $share)){
     [void](New-Item -ItemType Directory -Path $share -ErrorAction Stop)
    }
    $files=[ordered]@{payload=$payloadBytes;approval=$approvalBytes;cms=$approvalSignature;admission=$admissionBytes}
    $pins=[ordered]@{}
    foreach($key in $files.Keys){
     $leaf=$phase+'.'+$key+'.bin'
     $pins[$key]=Get-V3ReleaseSha256 $files[$key]
     if(Test-Path -LiteralPath (Join-Path $share $leaf) -PathType Leaf){
      $null=Read-V3RoutineSharedBytes $share $leaf 65536 $pins[$key]
     }else{Write-V3RoutineNewBytes (Join-Path $share $leaf) $files[$key]}
    }
    $leaf=$phase+'.request.json'
    $request=ConvertTo-V3RoutineBytes @{release_id=$id;release_commit=$ParameterOperatorCommit;
     original_commit=$ctx.commit;mode=$phase;files=$pins}
    if(Test-Path -LiteralPath (Join-Path $share $leaf) -PathType Leaf){
     $published=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share $leaf 16384)
     if([string]$published.release_id -cne $id -or [string]$published.release_commit -cne $ParameterOperatorCommit -or
        [string]$published.original_commit -cne $ctx.commit -or [string]$published.mode -cne $phase){
      throw 'V3_PARAMETER_NOTEBOOK_REQUEST_HOLD'
     }
     foreach($key in $pins.Keys){
      if([string]$published.files.$key -cne $pins[$key]){throw 'V3_PARAMETER_NOTEBOOK_REQUEST_PIN_HOLD'}
     }
    }else{Write-V3RoutineNewBytes (Join-Path $share $leaf) $request}
    Write-Host 'NOTEBOOK: vorhandenen Operator einmal im Notebook-Modus starten, falls er nicht laeuft.'
    $marker=Wait-V3RoutineMarker $share ($phase+'.ready.json') $ParameterWaitSeconds
    $envelopeLeaf=$phase+'.envelope.json'
    $envelopePin=[string]$marker.files.'envelope.json'
    if([string]$marker.release_id -cne $id -or [string]$marker.mode -cne $phase -or $envelopePin -cnotmatch '^[a-f0-9]{64}$'){
     throw 'V3_ROUTINE_SIGNED_MARKER_HOLD'
    }
    $raw=Read-V3RoutineSharedBytes $share $envelopeLeaf 65536 $envelopePin
    $update=Read-V3PaperParameterEnvelope $raw $ctx $pin
    if($update.update_sha256 -cne $payloadPin){throw 'V3_PARAMETER_CONFIRMED_PAYLOAD_DRIFT_HOLD'}
    # Hold the native cutover mutex only while publishing to the Writer.
    $mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
    try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{$held=$true;throw 'V3_PARAMETER_ABANDONED_OPERATOR_HOLD'}
    if(-not $held){throw 'V3_PARAMETER_CONCURRENT_OPERATOR_HOLD'}
    $writer=Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -ErrorAction Stop
    if([string]$writer.State -cne 'Running' -or $writer.Settings.Enabled -ne $true -or @($writer.Actions).Count -ne 1 -or
       (Get-V3PaperTaskActionSha256 $writer.Actions[0]) -cne [string]$b.start_authority.native_task_action_sha256){
     throw 'V3_PARAMETER_CURRENT_WRITER_REQUIRED'
    }
    Assert-V3PaperTaskPins $plan -AllowDisabledIntake -AllowRunningWriter -ObserveAftercareRestart
    $null=Assert-V3PaperFence $ctx @('CLOUD_COMMITTED')
    Assert-V3PaperDeadline $ctx
    $file=Join-Path $channel.directory ([guid]::NewGuid().ToString('N')+'.tmp')
    try{
     Write-V3RoutineNewBytes $file $raw
     $result=Stage-V3PaperPositionParameters $ctx $pin $file $PackageRoot
     [IO.File]::Delete($confirmed)
     return $result
    }finally{[IO.File]::Delete($file)}
   }
   if($Mode -eq 'PaperRuntimeBootstrap'){
    Assert-V3PaperDeadline $ctx
    return @{kind='V3_PAPER_RUNTIME_BOOTSTRAP_V1';runtime_lease=$runtimeLease}
   }
   if($repeated){
    # Copy only the reviewed startup claims after the read-only boot return.
    $receipt=($b.start_authority | ConvertTo-Json -Depth 12 -Compress)|ConvertFrom-Json
   }
   # Actual independently executing PowerShell observer, not caller JSON.
   # It observes its invoking Python PID/birth only AFTER the Task starts,
   # avoiding a demand to sign a not-yet-existing process in advance.
    $wire=@(& (Join-Path $PSScriptRoot 'check-minipc-v3-physical-writer-readiness.ps1') -TradingRoot 'C:\Users\ADMIN\Trading' -SkipHistoricalAftercare:$continuousPaper)
   $observed=($wire -join "`n")|ConvertFrom-Json
   $local=$observed.physical_v3_postcas_local_inventory
    $aftercareReady=$false
   $aftercareDiagnostic=$null
    # Historical readiness belongs to the legacy transition/finite contract.
    # The continuous post-CAS V3 writer has independent signed authority,
    # process identity, disabled competing intake, fence and Cloud ownership.
    if(-not $continuousPaper){
     $aftercareReady=($local.protected_old_aftercare_running -eq $true)
     if($repeated){
      $aftercareDiagnostic=Get-V3PaperAftercareRestartDiagnosticOnHost $observed ([string]$plan.series_id)
      $aftercareReady=($aftercareReady -and $aftercareDiagnostic.lifecycle -ceq 'READY' -and $aftercareDiagnostic.cloudsync -ceq 'READY')
      if(-not $aftercareReady -and -not $RequireFreshAftercare -and
         $aftercareDiagnostic.lifecycle -cin @('READY','HISTORICAL_DELAY') -and
         $aftercareDiagnostic.cloudsync -cin @('READY','HISTORICAL_DELAY')){
       $aftercareReady=Test-V3PaperHistoricalAftercareDelayOnHost $observed ([string]$plan.series_id)
      }
    }
   }
   # Preserve the original predicates; disclose only fixed failed check names.
   $failed=@()
   if([string]$local.native_task_state -cne 'Running'){$failed+='TASK_RUNNING'}
   if($local.native_task_has_one_action -ne $true){$failed+='TASK_ACTION_COUNT'}
   if($local.native_task_principal_system -ne $true){$failed+='TASK_SYSTEM'}
   if($local.native_python_parent_matches_task_action_hint -ne $true){$failed+='PARENT_PROCESS'}
   if($local.native_powershell_process_token_is_system -ne $true){$failed+='SYSTEM_TOKEN'}
   if($local.old_intake_tasks_disabled -ne $true){$failed+='OLD_INTAKE_DISABLED'}
    if(-not $continuousPaper -and -not $aftercareReady){$failed+='AFTERCARE_READY'}
   if([string]$local.native_task_action_sha256 -cne [string]$receipt.native_task_action_sha256){$failed+='TASK_ACTION_PIN'}
   if([string]$local.native_task_launcher_file_sha256 -cne [string]$receipt.native_task_launcher_file_sha256){$failed+='LAUNCHER_PIN'}
   if($failed.Count){
    $readFailure=$null
    if('native_process_read_failure' -cin @($local.PSObject.Properties.Name) -and
       $local.native_process_read_failure -cin @('CIM_TIMEOUT','CIM_RPC_BUSY','CIM_OTHER')){
     $readFailure=[string]$local.native_process_read_failure
    }
    $inventoryStatus=if($local.status -ceq 'NOT_INDEPENDENT_RELEASE_EVIDENCE'){'COMPLETE'}else{'UNREADABLE'}
    [Console]::Error.WriteLine('V3_NATIVE_GUARD_FAILURE_V1 '+([ordered]@{
     failed_checks=@($failed);read_failure=$readFailure;inventory_status=$inventoryStatus
    }|ConvertTo-Json -Compress))
    if($repeated -and -not $aftercareReady -and $null -ne $aftercareDiagnostic){
     [Console]::Error.WriteLine('V3_NATIVE_AFTERCARE_DIAGNOSTIC_V1 '+($aftercareDiagnostic|ConvertTo-Json -Compress))
    }
    throw 'V3_PAPER_ACTUAL_NATIVE_TASK_PROCESS_SOURCE_HOLD'
   }
   # The existing supervisor observes the new fence on its own cadence.
   # Waiting here is read-only; it neither starts the supervisor nor starts
   # a Paper phase before the original acknowledgement.
   $supervisorDeadline=[datetimeoffset]::UtcNow.AddSeconds(125)
   do{
    Assert-V3PaperDeadline $ctx
    $super=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\minipc-runtime-supervisor.json' 131072))|ConvertFrom-Json
    $age=([datetimeoffset]::UtcNow-[datetimeoffset]::Parse([string]$super.checked_at_utc)).TotalSeconds
    if($age -ge 0 -and $age -le 150 -and [string]$super.v3_paper_old_intake_fence.mode -ceq 'CLOUD_COMMITTED'){break}
    if(-not $repeated -or [datetimeoffset]::UtcNow -ge $supervisorDeadline){
     throw 'V3_PAPER_CURRENT_SUPERVISOR_NO_REARM_ACK_REQUIRED'
    }
    Start-Sleep -Seconds 1
   }while($true)
   Assert-V3PaperDeadline $ctx
   $receipt.PSObject.Properties.Remove('runtime_lease')
   if($repeated){
    Assert-V3PaperProcesses $plan -Absent
    $null=Assert-V3PaperFence $ctx @('CLOUD_COMMITTED')
    $live=[ordered]@{
     kind='V3_NATIVE_ONE_OWNER_POST_CAS_ORIGINALHOST_READBACK_V1'
     source='ORIGINAL_MINIPC_WINDOWS_TASK_PROCESS_AND_FENCE'
     task_name='CryptoMiniPC-V3PaperSingleWriter';task_state=[string]$local.native_task_state
     old_candidates_task_state='Disabled';old_wait_task_state='Disabled'
     old_candidates_workers_absent=$true;old_wait_workers_absent=$true
     v3_task_one_original_action_verified=$true;v3_worker_pinned_source_verified=$true
     native_writer_owner_singleton_verified=$true
     original_no_rearm_fence='CLOUD_COMMITTED';original_supervisor_no_rearm_ack=$true
     old_lifecycle_task_running=$true;old_cloudsync_task_running=$true
     independent_cloud_cas_committed=$true;series_id=$plan.series_id;release_repo_sha=$ctx.commit
     release_bundle_sha256=$plan.bundle_sha256;release_strategy_sha256=$plan.strategy_sha256
     runtime_lease=$runtimeLease
    }
     if($continuousPaper){
      # Intentionally unobserved, not a claim that either old task is stopped.
      $live.old_lifecycle_task_running=$null
      $live.old_cloudsync_task_running=$null
    }
    foreach($field in $live.Keys){$receipt|Add-Member -NotePropertyName $field -NotePropertyValue $live[$field] -Force}
   }
   # Only live observations replace these fields. Six-proof, maintenance,
   # exact compiled bundle/strategy, issuance and independent CAS facts stay
   # the signed original authority's claims and are checked by Python too.
   foreach($key in @('native_python_parent_pid','native_python_parent_started_at_utc')){
    $receipt|Add-Member -NotePropertyName $key -NotePropertyValue $local.$key -Force
   }
   if($repeated -and [string]$auth.claims.scope -ceq 'V3_PAPER_RUNTIME_UNTIL_REVOKED'){
    $receipt|Add-Member -NotePropertyName position_parameter_channel -NotePropertyValue (Read-V3PaperPositionParameterChannel $ctx $pin) -Force
   }
   $receipt|Add-Member -NotePropertyName observed_at_utc -NotePropertyValue ([datetimeoffset]::UtcNow.ToString('o')) -Force
   return $receipt
  }
  $plan=Read-V3PaperPinnedJson $PaperPlanJson $b.plan_sha256;$ctx.plan=$plan
  if([string]$plan.kind -cne 'V3_ONE_TIME_PAPER_RELEASE_PLAN_V1' -or [string]$plan.repo_sha -cne $ExpectedReleaseCommit -or
     [string]$plan.series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$' -or
     [string]$plan.bundle_sha256 -cnotmatch '^[a-f0-9]{64}$' -or [string]$plan.strategy_sha256 -cnotmatch '^[a-f0-9]{64}$'){
   throw 'V3_PAPER_PLAN_IDENTITY_HOLD'
  }
  Import-Module (Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1') -Force
  Import-Module (Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1') -Scope Local
  # The imported existing module reloads authorization; re-importing it must
  # not discard the already verified original payload/expiry held in $ctx.
  $mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
  try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{throw 'V3_PAPER_ABANDONED_OPERATOR_HOLD'}
  if(-not $held){throw 'V3_PAPER_CONCURRENT_OPERATOR_HOLD'}
  $base=Get-V3PaperStateBase $auth.claims.release_id
  $casLatch=$base+'.cas.attempted.json'
  Assert-V3PaperDeadline $ctx
  if($Mode -ceq 'PaperSameSeriesPrepareStart'){
   if(-not $inventory.ContainsKey('tools/v3-one-time-paper-same-series.ps1')){throw 'V3_REBIND_SIGNED_ARTIFACTS_REQUIRED'}
   . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
   $intakePair=Open-V3PaperIntakePair
   return Invoke-V3PaperSameSeriesPrepareStart $ctx $receipt $PackageRoot $RuntimeSpecJson $ExpectedAuthorityAdmissionSha256 $inventory
  }
  # After a possible CAS, recovery must also reach an already enabled task
  # whose exact disabled definition was signed before activation.
  $allowEnabledWriter=$Mode -in @('PaperResume','PaperRollback') -and [IO.File]::Exists($casLatch)
  Assert-V3PaperTaskPins $plan -AllowDisabledIntake -AllowRunningWriter:$allowEnabledWriter
  if($Mode -eq 'PaperResume'){
   if($resumePackage -and (-not [IO.File]::Exists($casLatch) -or
      [string]$receipt.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE')){
    throw 'V3_PAPER_RESUME_POSTCAS_OUTCOME_UNCONFIRMED'
   }
   if($RollbackReadOnly){
    if(-not $resumePackage -or -not [IO.File]::Exists($casLatch) -or
       [string]$receipt.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE'){
     throw 'V3_PAPER_ROLLBACK_SAME_SERIES_OUTCOME_UNCONFIRMED'
    }
    $null=Assert-V3PaperFence $ctx @('CLOUD_COMMITTED')
    foreach($name in @('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')){
     $intake=Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction Stop
     if($intake.State -cne 'Disabled' -or $intake.Settings.Enabled -ne $false){
      throw 'V3_PAPER_OLD_INTAKE_NOT_DISABLED'
     }
    }
    # The decision uses the verified successor receipt and local task pins.
    # This read-only path never enters any of the rollback mutation branches.
    return [pscustomobject]@{kind='V3_PAPER_ROLLBACK_READONLY_DECISION';
     decision='KEEP_OLD_INTAKE_DISABLED';cloud_state=$receipt.state;
     release_id=[string]$auth.claims.release_id;production_changed=$false}
   }
   # Read-only recovery never redispatches STOP/CAS/activation. A fresh signed
   # independent result permits the next separately authorized phase only.
   return [pscustomobject]@{kind='V3_PAPER_RESUME_READBACK_V1';cas_attempted=[IO.File]::Exists($casLatch);
    independent_state=$receipt.state;automatic_retry=$false;paper_operational_claimed=$false}
  }
  if($Mode -in @('PaperOpenEpoch','PaperSealEpoch','InstallPaperCas','PaperPrepare','PaperStop','PaperCas')){
   $epoch=Assert-V3PaperEpochPlan $ctx $inventory
   if($Mode -ne 'PaperOpenEpoch'){Assert-V3PaperEpochReceipt $receipt $epoch}
  }
  # The existing attempted records carry the exact verified operation identity.
  $operationIdentity=@{
   approval_sha256=$auth.approval_sha256
   operation_release_id=[string]$auth.claims.release_id
   operation_commit=[string]$ctx.commit
   operation_plan_sha256=[string]$b.plan_sha256
   operation_admission_sha256=$ExpectedAuthorityAdmissionSha256
  }
  if($Mode -eq 'PaperOpenEpoch'){
   if([IO.File]::Exists($ctx.fence) -or [IO.File]::Exists($casLatch) -or
      [string](Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\').State -cne 'Disabled'){
    throw 'V3_PAPER_OPEN_EPOCH_EXISTING_FENCE_ATTEMPT_OR_WRITER_HOLD'
   }
   $sql=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes (Join-Path $PackageRoot 'supabase/v3-cas-audit-stage4-followup-release.sql') 1048576))
   $settings=@{
    scope='CLOUD_STAGE4_EPOCH_OPEN';commit=$ctx.commit;approval_sha256=$auth.approval_sha256
    epoch_id=[string]$epoch.epoch_id;source_sha256=[string]$epoch.source_sha256
    fence_sha256=[string]$epoch.fence_sha256;caller_acl_sha256=[string]$epoch.caller_acl_sha256
    expires_at=$auth.expires_at.ToUniversalTime().ToString('o')
   }
   $supersession=Get-V3PaperSupersessionSettings $plan
   foreach($key in $supersession.Keys){$settings[$key]=$supersession[$key]}
   $prefix=@(foreach($key in $settings.Keys){"SELECT set_config('v3_followup.$key','$($settings[$key])',false);"}) -join "`n"
   $ownedPassword=$null
   try{
    if($null -eq $PostgresPassword){
     $ownedPassword=Read-Host 'Bestehendes Postgres-Passwort (wird nicht gespeichert)' -AsSecureString
     $PostgresPassword=$ownedPassword
    }
    Assert-V3PaperDeadline $ctx
    $epochLatch=$base+'.epoch.attempted.json'
    if($supersession.prior_epoch_id){
     $null=Assert-V3PaperCurrentSuccessor $plan.series_id
     $epochLatch=$base+'.'+$epoch.epoch_id+'.epoch.attempted.json'
    }
    Write-V3PaperReceipt $epochLatch ($operationIdentity+@{epoch_id=$epoch.epoch_id})
    $null=Invoke-V3ReleasePg -Sql ($prefix+"`n"+$sql) -Password $PostgresPassword -Ca $CaFile
   }finally{if($null -ne $ownedPassword){$ownedPassword.Dispose()}}
   return @{kind='V3_PAPER_EPOCH_OPEN_RETURNED_INDEPENDENT_ISSUER_AND_READBACK_REQUIRED';epoch_id=$epoch.epoch_id}
  }
  if($Mode -eq 'InstallPaperCas'){
   if([string]$receipt.state -cne 'INSTALL_APPROVED_OLD_ONLY_NO_ATTEMPTS'){throw 'V3_PAPER_CAS_INSTALL_READER_HOLD'}
   $source=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes (Join-Path $PackageRoot 'supabase/v3-experimental-paper-atomic-cas-INACTIVE-20261013.sql') 1048576))
   if($ReplaceExistingCas){
    if([string]$b.cas_replacement_old_definition_sha256 -cne 'd9973febcd429fe76bbc582ca4e7827c801b83e2f07d381f1fde9de8c1060c10' -or
       [string]$b.cas_replacement_source_sha256 -cne $inventory['supabase/v3-experimental-paper-atomic-cas-INACTIVE-20261013.sql']){
     throw 'V3_CAS_REPLACEMENT_SIGNED_OLD_AND_NEW_HASH_HOLD'
    }
   }
   $sql=Get-V3PaperCasInstallSql $source $ctx -Epoch $epoch -ReplaceExisting:$ReplaceExistingCas
   $ownedPassword=$null
   try{
    if($null -eq $PostgresPassword){
     $ownedPassword=Read-Host 'Bestehendes Postgres-Passwort (wird nicht gespeichert)' -AsSecureString
     $PostgresPassword=$ownedPassword
    }
    Assert-V3PaperDeadline $ctx
    Write-V3PaperReceipt ($base+'.install.attempted.json') ($operationIdentity+@{cas_replacement=[bool]$ReplaceExistingCas})
    $null=Invoke-V3ReleasePg -Sql $sql -Password $PostgresPassword -Ca $CaFile
   }finally{if($null -ne $ownedPassword){$ownedPassword.Dispose()}}
   return @{kind='V3_PAPER_CAS_INSTALL_RETURNED_INDEPENDENT_READBACK_REQUIRED';paper_activated=$false;cas_replacement=[bool]$ReplaceExistingCas}
  }
  if($Mode -eq 'PaperPrepare'){
   if([string]$receipt.state -cne 'PRESTOP_INHIBITED_OLD_ONLY_NO_ATTEMPTS' -or
      [IO.File]::Exists($ctx.fence) -or [IO.File]::Exists($casLatch)){
    throw 'V3_PAPER_PREPARE_EXISTING_FENCE_OR_UNSAFE_READER_HOLD'
   }
   # Current signed PRESTOP reader, unchanged epoch and fresh separate CMS
   # govern resumed PREPARE; the Stage4 series timestamp is historical.
   $spec=Read-V3PaperPinnedJson $RuntimeSpecJson $b.runtime_spec_sha256
   Assert-V3PaperRuntimeSpec $spec $plan
   $arguments=Get-V3PaperNativeActionArguments $plan $PackageRoot $RuntimeSpecJson $ExpectedAuthorityAdmissionSha256 $ExpectedReleaseCommit -PrepareDisabledAction
   $task=Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
   if([string]$task.State -cne 'Disabled'){throw 'V3_PAPER_PREPARE_WRITER_MUST_BE_DISABLED'}
   Write-V3PaperReceipt ($base+'.prepare.attempted.json') $operationIdentity
   $action=New-ScheduledTaskAction -Execute 'C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe' -Argument $arguments -WorkingDirectory $PackageRoot
   Set-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -Action $action|Out-Null
   if([string](Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter').State -cne 'Disabled'){
    throw 'V3_PAPER_PREPARE_DISABLED_ACK_REQUIRED'
   }
   $taskXml=Export-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
   $xmlPath=$base+'.v3-disabled.xml'
   $xmlBytes=[Text.Encoding]::UTF8.GetBytes($taskXml)
   $xmlFile=[IO.File]::Open($xmlPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::Read)
   try{$xmlFile.Write($xmlBytes,0,$xmlBytes.Length);$xmlFile.Flush($true)}finally{$xmlFile.Dispose()}
   $native=Get-V3PaperNativeModule
   $marker=& $native {param($sid,$sha,$bundle,$strategy) New-V3Pr515PreparedArmedMarker $sid $sha $bundle $strategy} $plan.series_id $ctx.commit $plan.bundle_sha256 $plan.strategy_sha256
   Write-V3PaperReceipt $ctx.fence $marker
   $acl=Get-Acl $ctx.fence
   $acl.SetAccessRuleProtection($true,$false)
   foreach($sid in @('S-1-5-18','S-1-5-32-544')){
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new([Security.Principal.SecurityIdentifier]::new($sid),'FullControl','Allow'))
   }
   Set-Acl $ctx.fence $acl
   return @{kind='V3_PAPER_DISABLED_BOOTSTRAP_AND_ARMED_FENCE_PREPARED';writer_started=$false;
    v3_xml_path=$xmlPath;v3_xml_sha256=(Get-V3ReleaseSha256 $xmlBytes)}
  }
  $f=Assert-V3PaperFence $ctx @('ARMED','QUIESCED','CLOUD_COMMITTED')
  if($Mode -eq 'PaperStop'){
   if([string]$f.phase -cne 'ARMED' -or [string]$receipt.state -cne 'PRESTOP_INHIBITED_OLD_ONLY_NO_ATTEMPTS'){
    throw 'V3_PAPER_PRESTOP_INDEPENDENT_INHIBIT_REQUIRED'
   }
   if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $ctx.fence)) -cne [string]$epoch.fence_sha256){
    throw 'V3_PAPER_PRESTOP_FENCE_EPOCH_DRIFT'
   }
   # STOP requires the fresh independent PRESTOP reader, ARMED exact fence,
   # original process/task pins and a current separate signed STOP approval.
   # Never reuse a dispatched STOP; its CreateNew latch remains mandatory.
   Assert-V3PaperProcesses $plan
   Write-V3PaperReceipt ($base+'.stop.attempted.json') $operationIdentity
   $intakes=@('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')
   foreach($name in $intakes){
    Assert-V3PaperDeadline $ctx
    Disable-ScheduledTask -TaskName $name -TaskPath '\'|Out-Null
   }
   $intakePair=Open-V3PaperIntakePair
   Assert-V3PaperTaskPins $plan -AllowDisabledIntake
   foreach($name in $intakes){
    Assert-V3PaperDeadline $ctx
    Stop-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction Stop
   }
   # Wait only for the already requested scheduler stop; never redispatch it.
   # Orphan/replacement processes keep the fence and eventually HOLD.
   $stopDeadline=[datetimeoffset]::UtcNow.AddSeconds(30)
   do{
    Assert-V3PaperDeadline $ctx
    $quiet=$false
    try{Assert-V3PaperProcesses $plan -Absent;$quiet=$true}catch{
     if([datetimeoffset]::UtcNow -ge $stopDeadline){throw}
     Start-Sleep -Milliseconds 500
    }
   }while(-not $quiet)
   Assert-V3PaperTaskPins $plan -AllowDisabledIntake
   Set-V3PaperFence $ctx 'QUIESCED'
   $stopPath=$base+'.stop.completed.json'
   Write-V3PaperReceipt $stopPath @{state='QUIESCED';approval_sha256=$auth.approval_sha256;
     observed_at_utc=[datetimeoffset]::UtcNow.ToString('o')}
   return @{kind='V3_PAPER_STOP_QUIESCED_LOCAL_ACK';independent_reader_required=$true;stop_receipt_path=$stopPath}
  }
  if($Mode -eq 'PaperRollback' -and [string]$f.phase -ceq 'ARMED' -and
     -not [IO.File]::Exists($base+'.stop.attempted.json') -and -not [IO.File]::Exists($casLatch)){
   if([string]$receipt.state -cne 'PRECAS_ABORT_SEALED_OLD_ONLY_ZERO_ATTEMPTS'){
    throw 'V3_PAPER_ROLLBACK_INDEPENDENT_TERMINAL_ABORT_REQUIRED'
   }
   $rollbackEpoch=Assert-V3PaperEpochPlan $ctx $inventory
   Assert-V3PaperEpochReceipt $receipt $rollbackEpoch
   if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $ctx.fence)) -cne [string]$rollbackEpoch.fence_sha256){
    throw 'V3_PAPER_PRESTOP_ROLLBACK_FENCE_DRIFT'
   }
   Assert-V3PaperProcesses $plan
   foreach($name in @('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')){
    if([string](Get-ScheduledTask -TaskName $name -TaskPath '\').State -cne 'Running'){
     throw 'V3_PAPER_PRESTOP_ROLLBACK_ORIGINAL_INTAKE_NOT_RUNNING'
    }
   }
   if([string](Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\').State -cne 'Disabled'){
    throw 'V3_PAPER_PRESTOP_ROLLBACK_V3_WRITER_NOT_DISABLED'
   }
   Assert-V3PaperDeadline $ctx
   if($RollbackReadOnly){
    return @{kind='V3_PAPER_ROLLBACK_READONLY_DECISION';decision='ARCHIVE_PRESTOP_FENCE';cloud_state=$receipt.state;production_changed=$false}
   }
   Write-V3PaperReceipt ($base+'.rollback.attempted.json') @{approval_sha256=$auth.approval_sha256}
   [IO.File]::Move($ctx.fence,($ctx.fence+'.'+$auth.claims.release_id+'.rollback'))
   return @{kind='V3_PAPER_PRESTOP_EXPIRED_FENCE_ARCHIVED';old_intake_rearmed=$false;paper_activated=$false}
  }
  Assert-V3PaperProcesses $plan -Absent
  if($Mode -in @('PaperCas','PaperActivate')){
   $intakePair=Open-V3PaperIntakePair
   Assert-V3PaperTaskPins $plan -AllowDisabledIntake
  }
  foreach($name in @('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')){
   if([string](Get-ScheduledTask -TaskName $name).State -cne 'Disabled'){throw 'V3_PAPER_OLD_INTAKE_NOT_DISABLED'}
  }
  if($Mode -eq 'PaperSealEpoch'){
   if([string]$f.phase -cne 'QUIESCED' -or [string]$receipt.state -cne 'STOP_CONFIRMED_INTENT_COMMITTED'){
    throw 'V3_PAPER_FOLLOWUP_SEAL_READER_OR_FENCE_HOLD'
   }
   $stop=Read-V3ReleaseLocalBytes ($base+'.stop.completed.json')
   $stopSha=Get-V3ReleaseSha256 $stop
   if([string](Read-V3ReleaseJson $stop).state -cne 'QUIESCED' -or
      [string]$receipt.preinvoke_inhibit_receipt_sha256 -cne $stopSha){throw 'V3_PAPER_FOLLOWUP_SEAL_ORIGINAL_STOP_DRIFT'}
   $sql=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes (Join-Path $PackageRoot 'supabase/v3-cas-audit-stage5-original-epoch-seal-INACTIVE.sql') 1048576))
   $sql=Get-V3PaperEpochSealSql $sql $ctx $epoch $receipt $stopSha
   $intakePair=Open-V3PaperIntakePair
   Assert-V3PaperTaskPins $plan -AllowDisabledIntake
   $ownedPassword=$null
   try{
    if($null -eq $PostgresPassword){
     $ownedPassword=Read-Host 'Bestehendes Postgres-Passwort (wird nicht gespeichert)' -AsSecureString
     $PostgresPassword=$ownedPassword
    }
    Assert-V3PaperDeadline $ctx
    Write-V3PaperReceipt ($base+'.seal.attempted.json') $operationIdentity
    $null=Invoke-V3ReleasePg -Sql $sql -Password $PostgresPassword -Ca $CaFile
   }finally{if($null -ne $ownedPassword){$ownedPassword.Dispose()}}
   return @{kind='V3_PAPER_EPOCH_SEAL_RETURNED_INDEPENDENT_READBACK_REQUIRED';epoch_id=$epoch.epoch_id}
  }
  if($Mode -eq 'PaperCas'){
   if([string]$f.phase -cne 'QUIESCED' -or [string]$receipt.state -cne 'SEALED_INTENT_INHIBIT_STOP_CONFIRMED'){
    throw 'V3_PAPER_PRECAS_INDEPENDENT_READER_HOLD'
   }
   $request=$plan.cas_request
   if([string]$request.proposed_v3_series_id -cne [string]$plan.series_id -or
      [string]$request.reviewed_new_repo_sha -cne $ctx.commit -or
      [string]$request.reviewed_new_bundle_sha256 -cne [string]$plan.bundle_sha256 -or
      [string]$request.reviewed_new_strategy_sha256 -cne [string]$plan.strategy_sha256 -or
      [string]$request.expected_old_series_id -cne 'PAPER-V2R4-20261009T110135Z'){throw 'V3_PAPER_CAS_RUNTIME_BINDING_HOLD'}
   foreach($key in @('preinvoke_epoch_id','preinvoke_intent_id','preinvoke_request_sha256','preinvoke_source_sha256','preinvoke_fence_sha256','preinvoke_inhibit_receipt_sha256')){
    if([string]$receipt.$key -cne [string]$request.new_v3_config.$key){throw 'V3_PAPER_CAS_INDEPENDENT_REQUEST_DRIFT'}
   }
   $call=Get-V3PaperCasCallSql $request
   $config=$request.new_v3_config
   foreach($key in @('preinvoke_request_sha256','preinvoke_source_sha256','preinvoke_fence_sha256')){
    if([string]$config.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_PAPER_CAS_AUDIT_PIN_HOLD'}
   }
   if([string]$config.preinvoke_epoch_id -cnotmatch '^V3CAS-AUDIT-[a-f0-9]{32}$' -or
      [string]$config.preinvoke_intent_id -cnotmatch '^[a-f0-9-]{36}$'){throw 'V3_PAPER_CAS_AUDIT_ID_HOLD'}
   $ownedPassword=$null
   try{
    if($null -eq $PostgresPassword){
     $ownedPassword=Read-Host 'Bestehendes Postgres-CAS-Executor-Passwort (wird nicht gespeichert)' -AsSecureString
     $PostgresPassword=$ownedPassword
    }
    Assert-V3PaperDeadline $ctx
    Write-V3PaperReceipt $casLatch @{state='DISPATCH_UNKNOWN';approval_sha256=$auth.approval_sha256}
    # Deliberately two commits: UNKNOWN is durable even if rotation rolls back.
    $unknown="SELECT v3_cas_audit.append_dispatch_unknown_v1('$($config.preinvoke_epoch_id)','$($config.preinvoke_intent_id)','$($config.preinvoke_request_sha256)','$($config.preinvoke_source_sha256)','$($config.preinvoke_fence_sha256)');"
    $null=Invoke-V3ReleasePg -Sql $unknown -Password $PostgresPassword -Ca $CaFile -Actor v3_cas_executor_actor
    Assert-V3PaperDeadline $ctx
    $remaining=[math]::Floor(($auth.expires_at-[datetimeoffset]::UtcNow).TotalMilliseconds)
    if($remaining -lt 1 -or $remaining -gt 900000){throw 'V3_PAPER_CAS_DEADLINE_HOLD'}
    $result=Invoke-V3ReleasePg -Sql ("BEGIN; SET LOCAL statement_timeout = '$($remaining)ms'; SET LOCAL ROLE v3_cas_executor;`n"+$call+"`nCOMMIT;") -Password $PostgresPassword -Ca $CaFile -Actor v3_cas_executor_actor
   }finally{if($null -ne $ownedPassword){$ownedPassword.Dispose()}}
   $row=$result|ConvertFrom-Json
   if($row.ok -ne $true -or [string]$row.kind -cne 'V3_EXPERIMENTAL_PAPER_ATOMIC_CAS_V1' -or
      [string]$row.successor_series_id -cne [string]$plan.series_id){throw 'V3_PAPER_CAS_RESULT_UNKNOWN_NO_RETRY'}
   Write-V3PaperReceipt ($base+'.cas.returned.json') $row
   return @{kind='V3_PAPER_CAS_RETURNED_INDEPENDENT_COMMIT_READER_REQUIRED';retry_authorized=$false}
  }
  if($Mode -eq 'PaperActivate'){
   $sameSeriesActivation=$null -ne $plan.PSObject.Properties['same_series_runtime_transition_binding']
   $expectedPhase=if($sameSeriesActivation){'CLOUD_COMMITTED'}else{'QUIESCED'}
   if([string]$f.phase -cne $expectedPhase -or -not [IO.File]::Exists($casLatch) -or [string]$receipt.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' -or
      [string]$receipt.kind -cne 'V3_PAPER_RELEASE_EPOCH_READER_V1' -or
      [string]$receipt.successor_series_id -cne [string]$plan.series_id -or
      [string]$receipt.repo_sha -cne $ctx.commit -or [string]$receipt.bundle_sha256 -cne [string]$plan.bundle_sha256 -or
      [string]$receipt.strategy_sha256 -cne [string]$plan.strategy_sha256){throw 'V3_PAPER_COMMITTED_INDEPENDENT_READER_REQUIRED'}
   if($sameSeriesActivation){
    if(-not $inventory.ContainsKey('tools/v3-one-time-paper-same-series.ps1')){throw 'V3_REBIND_SIGNED_ARTIFACTS_REQUIRED'}
    . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
    $null=Assert-V3SameSeriesActivationPrepared $ctx $receipt
    $epoch=$plan.cas_epoch
   }else{$epoch=Assert-V3PaperEpochPlan $ctx $inventory}
   Assert-V3PaperEpochReceipt $receipt $epoch
   foreach($key in @('preinvoke_epoch_id','preinvoke_intent_id','preinvoke_request_sha256','preinvoke_source_sha256',
     'preinvoke_fence_sha256','preinvoke_inhibit_receipt_sha256')){
    $expected=[string]$plan.cas_request.new_v3_config.$key
    if(-not $expected -or [string]$receipt.$key -cne $expected){throw 'V3_PAPER_ACTIVATION_REQUEST_DRIFT'}
   }
   $spec=Read-V3PaperPinnedJson $RuntimeSpecJson $b.runtime_spec_sha256
   Assert-V3PaperRuntimeSpec $spec $plan
   # The pre-reviewed existing disabled V3 definition must already contain
   # the exact -I -B retained-snapshot action. No task installation here.
   $v3=Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
   $expectedArguments=Get-V3PaperNativeActionPrefix $PackageRoot
   $actualArguments=[string]$v3.Actions[0].Arguments
   if([string]$v3.State -cne 'Disabled' -or
      -not ($actualArguments -ceq $expectedArguments -or $actualArguments.StartsWith($expectedArguments+' ',[StringComparison]::Ordinal))){
    throw 'V3_PAPER_REVIEWED_DISABLED_NATIVE_ACTION_REQUIRED'
   }
   $attempt=@{approval_sha256=$auth.approval_sha256}
   if([string]$spec.kind -cnotin @('V3_NATIVE_REPEATED_PAPER_RUNTIME_SPEC_V1','V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1')){throw 'V3_PAPER_ACTIVATION_REPEATED_RUNTIME_REQUIRED'}
   $boot=$plan.runtime_bootstrap
   $runtimeScope=if([string]$spec.kind -ceq 'V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1'){'V3_PAPER_RUNTIME_UNTIL_REVOKED'}else{'V3_PAPER_RUNTIME_REPEATED'}
   $runtime=Assert-V3OneTimeReleaseAuthorization -Payload (Read-V3ReleaseLocalBytes $boot.approval_json) `
    -Cms (Read-V3ReleaseLocalBytes $boot.approval_cms 32768) -ReviewedAuthorityCertificateSha256 $pin `
    -Scope $runtimeScope -ExpectedReleaseCommit $ExpectedReleaseCommit -ExpectedArtifacts $inventory
   Assert-V3PaperRoutineAdmissionCmsBinding $admission $runtime $ExpectedAuthorityAdmissionSha256
   $runtimeBindings=$runtime.claims.bindings
   if([string]$runtime.claims.release_id -cne [string]$auth.claims.release_id -or
      [string]$runtimeBindings.plan_sha256 -cne [string]$b.plan_sha256 -or
      [string]$runtimeBindings.runtime_spec_sha256 -cne [string]$b.runtime_spec_sha256 -or
      [string]$runtimeBindings.reader_certificate_sha256 -cne [string]$b.reader_certificate_sha256 -or
      (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $boot.admission_json)) -cne $ExpectedAuthorityAdmissionSha256){
    throw 'V3_PAPER_ACTIVATION_RUNTIME_BINDING_HOLD'
   }
   $null=Read-V3PaperPinnedJson $spec.paper_plan $b.plan_sha256
   $runtimeContext=[pscustomobject]@{authorization=$runtime;commit=$ctx.commit;plan=$plan}
   $cloud=Read-V3PaperIndependentReceipt $runtimeContext $boot.host_receipt $boot.host_cms $casReceiptHash
   $null=Get-V3PaperRepeatedStart $runtimeContext $spec $cloud
   $start=$runtimeBindings.start_authority
   if([string]$runtimeBindings.host_receipt_sha256 -cne $casReceiptHash -or
      [string]$start.native_task_action_sha256 -cne (Get-V3PaperTaskActionSha256 $v3.Actions[0]) -or
      [string]$start.native_task_launcher_file_sha256 -cne $inventory['paper_evaluator/v3_paper_minipc_native_launcher_v1.py'] -or
      $actualArguments -cne (Get-V3PaperNativeActionArguments $plan $PackageRoot $RuntimeSpecJson $ExpectedAuthorityAdmissionSha256 $ExpectedReleaseCommit)){
    throw 'V3_PAPER_ACTIVATION_RUNTIME_START_BYTES_HOLD'
   }
   Assert-V3PaperNoCompetingTasks
   $attempt.runtime_approval_sha256=$runtime.approval_sha256
   $attempt.post_cas_receipt_sha256=$casReceiptHash
   Assert-V3PaperDeadline $runtimeContext
   Assert-V3PaperDeadline $ctx
   if($runtimeScope -ceq 'V3_PAPER_RUNTIME_UNTIL_REVOKED'){Initialize-V3PaperPositionParameterChannel $runtimeContext $pin}
   Write-V3PaperReceipt ($base+'.activate.attempted.json') $attempt
   $sameSeriesStartAttempted=$false
   try{
   if($sameSeriesActivation){$null=Assert-V3SameSeriesActivationPrepared $ctx $receipt}
   else{Set-V3PaperFence $ctx 'CLOUD_COMMITTED'}
   Assert-V3PaperDeadline $ctx
   Assert-V3PaperDeadline $runtimeContext
   Assert-V3PaperNoCompetingTasks
   $sameSeriesStartAttempted=$sameSeriesActivation
   Enable-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -ErrorAction Stop|Out-Null
   Assert-V3PaperDeadline $runtimeContext
   $startedAt=[datetimeoffset]::UtcNow
   Start-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -ErrorAction Stop
   $startObservation=[Diagnostics.Stopwatch]::StartNew()
   $observationSeconds=Get-V3PaperStartObservationSeconds
   do{
    $health=Get-V3PaperRepeatedHealth $ctx $runtime $v3.Actions[0] $startedAt
    if($null -ne $health){break}
    Start-Sleep -Seconds 2
   }while($startObservation.Elapsed.TotalSeconds -lt $observationSeconds)
   # Check the final live identity once before fail-closed cleanup.
   if($null -eq $health){$health=Get-V3PaperRepeatedHealth $ctx $runtime $v3.Actions[0] $startedAt}
   if($null -eq $health){throw 'V3_PAPER_POST_START_HEALTH_READBACK_HOLD_NO_RETRY'}
   }catch{
    if($sameSeriesStartAttempted){Stop-V3SameSeriesFailedStart}
    throw
   }
   # Installation convenience is reporting only, outside failed-start cleanup.
   if($sameSeriesActivation){
    try{Set-V3RoutineFixedEntry $PackageRoot $inventory ([string]$admission.manifest_sha256)}
    catch{Write-Warning 'V3_ENTRY_INSTALL_READBACK_PENDING_NO_REPLAY' -WarningAction Continue}
   }
   return $health
  }
  if($Mode -eq 'PaperRollback'){
   if([IO.File]::Exists($casLatch) -or [string]$f.phase -ceq 'CLOUD_COMMITTED'){
    # After a possible CAS, safe rollback is V3 HOLD; never revive old intake.
    if($RollbackReadOnly){
     return @{kind='V3_PAPER_ROLLBACK_READONLY_DECISION';decision='KEEP_OLD_INTAKE_DISABLED';cloud_state=$receipt.state;production_changed=$false}
    }
    Disable-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter'|Out-Null
    Stop-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
    return @{kind='V3_PAPER_POST_CAS_SAFE_HOLD_REQUESTED';old_intake_rearmed=$false;cloud_reverse_cas=$false}
   }
   if([string]$receipt.state -cne 'PRECAS_ABORT_SEALED_OLD_ONLY_ZERO_ATTEMPTS'){
    throw 'V3_PAPER_ROLLBACK_INDEPENDENT_TERMINAL_ABORT_REQUIRED'
   }
   $rollbackEpoch=Assert-V3PaperEpochPlan $ctx $inventory
   Assert-V3PaperEpochReceipt $receipt $rollbackEpoch
   if([string](Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -ErrorAction Stop).State -cne 'Disabled'){
    throw 'V3_PAPER_PRECAS_ROLLBACK_V3_WRITER_NOT_DISABLED'
   }
   Assert-V3PaperDeadline $ctx
   if($RollbackReadOnly){
    return @{kind='V3_PAPER_ROLLBACK_READONLY_DECISION';decision='RESTORE_PRE_CAS_INTAKE';cloud_state=$receipt.state;production_changed=$false}
   }
   Write-V3PaperReceipt ($base+'.rollback.attempted.json') @{approval_sha256=$auth.approval_sha256}
   # ARMED permits explicit original starts while preventing automatic rearm.
   # Keep the marker until both original workers confirm forward progress.
   if([string]$f.phase -ceq 'QUIESCED'){Set-V3PaperFence $ctx 'ARMED'}
   $null=Assert-V3PaperFence $ctx @('ARMED')
   $armedSha=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $ctx.fence)
   if($armedSha -cne [string]$rollbackEpoch.fence_sha256){throw 'V3_PAPER_RESTORE_ARMED_FENCE_DRIFT'}
   $archive=$ctx.fence+'.'+$auth.claims.release_id+'.rollback'
   if([IO.File]::Exists($archive)){throw 'V3_PAPER_RESTORE_ARCHIVE_COLLISION_PRESERVE_FENCE'}
   $startedAfter=[datetimeoffset]::UtcNow
   foreach($name in @('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')){
    Assert-V3PaperDeadline $ctx
    Enable-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction Stop|Out-Null
    Start-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction Stop
   }
   Wait-V3PaperOriginalIntakeRestore $ctx $startedAfter
   Assert-V3PaperDeadline $ctx
   $null=Assert-V3PaperFence $ctx @('ARMED')
   if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $ctx.fence)) -cne $armedSha){throw 'V3_PAPER_RESTORE_ARMED_FENCE_DRIFT'}
   [IO.File]::Move($ctx.fence,$archive)
   return @{kind='V3_PAPER_PRECAS_RESTORE_REQUESTED_AFTERCARE_ACK_PENDING';paper_activated=$false}
  }
 }finally{
  if($null -ne $intakePair){foreach($lease in $intakePair.leases){$lease.readonly_definition_handle.Dispose()}}
  if($held){$mutex.ReleaseMutex()};if($null -ne $mutex){$mutex.Dispose()}
  foreach($stream in $leases){$stream.Dispose()}
 }
}
