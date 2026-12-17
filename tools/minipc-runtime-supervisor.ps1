param(
  [string]$TradingRoot = (Join-Path $env:USERPROFILE "Trading"),
  [switch]$ForceRecovery,
  [switch]$WaitSourceProgressOptIn,
  [string]$WaitSourceLauncherPath = '',
  [string]$WaitSourceLauncherSha256 = '',
  [int]$MinRestartIntervalMinutes = 10,
  [int]$StopWaitSeconds = 15,
  [int]$PostRestartVerifySeconds = 20
)

$ErrorActionPreference = "Stop"

$stateDir = Join-Path $TradingRoot "State"
$logDir = Join-Path $TradingRoot "Logs"
$statePath = Join-Path $stateDir "minipc-runtime-supervisor.json"
$historyPath = Join-Path $stateDir "minipc-runtime-supervisor-history.json"
$logPath = Join-Path $logDir "minipc-runtime-supervisor.log"

New-Item -ItemType Directory -Force -Path $stateDir,$logDir | Out-Null

function Parse-Utc([object]$Value) {
  if (-not $Value) { return $null }
  if ($Value -is [datetimeoffset]) { return $Value.UtcDateTime }
  try { return ([datetime]$Value).ToUniversalTime() } catch { return $null }
}

# Source progress is not equivalent to a fresh heartbeat or a working canary.
function Test-UniverseTickerProgress([object]$Heartbeat,[datetime]$Now) {
  $Now=$Now.ToUniversalTime()
  if(-not $Heartbeat -or [string]$Heartbeat.status -ne 'HEALTHY' -or $Heartbeat.snapshot_publish_pending -eq $true){return $false}
  $checked=Parse-Utc $Heartbeat.checked_at_utc
  $ticker=Parse-Utc $Heartbeat.last_ticker_at_utc
  return ($null -ne $checked -and $null -ne $ticker -and
    ($Now-$checked).TotalSeconds -ge -30 -and ($Now-$checked).TotalSeconds -le 45 -and
    ($Now-$ticker).TotalSeconds -ge -30 -and ($Now-$ticker).TotalSeconds -le 45)
}

function Test-CanaryMarketProgress([object]$Heartbeat,[datetime]$Now){
  if(-not $Heartbeat -or [string]$Heartbeat.status -ne 'HEALTHY'){return $false}
  $Now=$Now.ToUniversalTime()
  $checked=Parse-Utc $Heartbeat.checked_at_utc
  $market=Parse-Utc $Heartbeat.last_event_at_utc
  return ($null -ne $checked -and $null -ne $market -and
    ($Now-$checked).TotalSeconds -ge -30 -and ($Now-$checked).TotalSeconds -le 30 -and
    ($Now-$market).TotalSeconds -ge -30 -and ($Now-$market).TotalSeconds -le 45)
}

function Test-UniverseSelfRecovery([object]$Heartbeat,[datetime]$Now,[bool]$Running){
  $Now=$Now.ToUniversalTime()
  if(-not $Running -or -not $Heartbeat -or [string]$Heartbeat.status -notin @('CONNECTING','CONNECTED','RECONNECTING','REFRESHING_UNIVERSE')){return $false}
  $checked=Parse-Utc $Heartbeat.checked_at_utc
  $last=Parse-Utc $Heartbeat.last_ticker_at_utc
  if($null -eq $last){$last=Parse-Utc $Heartbeat.started_at_utc}
  # The source owns its short reconnect. A stale/missing heartbeat or an
  # unbounded lack of progress still permits external recovery.
  return ($null -ne $checked -and $null -ne $last -and
    ($Now-$checked).TotalSeconds -ge -30 -and ($Now-$checked).TotalSeconds -le 90 -and
    ($Now-$last).TotalSeconds -ge -30 -and ($Now-$last).TotalSeconds -le 180)
}

function Read-Heartbeat([string]$Path) {
  if (-not (Test-Path $Path)) { return $null }
  foreach($delay in @(40,80,140,240,0)){
    try {return ([IO.File]::ReadAllText($Path) | ConvertFrom-Json -ErrorAction Stop)}
    catch [System.IO.IOException], [System.UnauthorizedAccessException] {
      if($delay -eq 0){return $null}
      Start-Sleep -Milliseconds $delay
    }catch{return $null}
  }
}

function Read-RestartHistory {
  $map = @{}
  try {
    $raw = $historyDocument
    if ($raw.tasks) {
      foreach ($prop in $raw.tasks.PSObject.Properties) {
        $map[$prop.Name] = Parse-Utc $prop.Value.last_restart_at_utc
      }
    }
  } catch {}
  return $map
}

# Failed verifications still count as recovery attempts; old history is compatible.
function Read-AttemptHistory {
  $map = @{}
  try {
    $raw = $historyDocument
    if ($raw.tasks) {
      foreach ($prop in $raw.tasks.PSObject.Properties) {
        $item = $prop.Value
        $count = 0
        try { $count = [math]::Max(0, [int]$item.consecutive_failures) } catch {}
        $map[$prop.Name] = @{
          last_attempt_at_utc = Parse-Utc $item.last_attempt_at_utc
          consecutive_failures = [math]::Min(5, $count)
          pending_since = Parse-Utc $item.pending_since
          stall_since = Parse-Utc $item.stall_since
          reason = [string]$item.reason
        }
      }
    }
  } catch {}
  return $map
}

function Write-JsonAtomic([string]$Path,[object]$Payload,[int]$Depth=10) {
  $tmp = $Path + "." + [guid]::NewGuid().ToString("N") + ".tmp"
  try {
    $json = ($Payload | ConvertTo-Json -Depth $Depth) + [Environment]::NewLine
    foreach($delay in @(40,80,140,240,0)){
      try {
        [IO.File]::WriteAllText($tmp,$json,[Text.UTF8Encoding]::new($false))
        if([IO.File]::Exists($Path)){[IO.File]::Replace($tmp,$Path,[NullString]::Value)}
        else{[IO.File]::Move($tmp,$Path)}
        return
      }catch [System.IO.IOException], [System.UnauthorizedAccessException] {
        if($delay -eq 0){throw}
        Start-Sleep -Milliseconds $delay
      }
    }
  }finally{if([IO.File]::Exists($tmp)){Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue}}
}

function Save-RestartHistory([string]$ResultStatus) {
if(-not $historyAvailable){throw 'Recovery history unavailable; do not overwrite or dispatch'}
$historyTasks = [ordered]@{}
foreach ($key in ($restartHistory.Keys | Sort-Object)) {
  $value = $restartHistory[$key]
  $attempt = $attemptHistory[$key]
  $historyTasks[$key] = [ordered]@{
    last_restart_at_utc=$(if ($value) { $value.ToString("o") } else { $null })
    last_attempt_at_utc=$(if ($attempt -and $attempt.last_attempt_at_utc) { $attempt.last_attempt_at_utc.ToString("o") } else { $null })
    consecutive_failures=$(if ($attempt) { [int]$attempt.consecutive_failures } else { 0 })
    pending_since=$(if($attempt.pending_since){$attempt.pending_since.ToString("o")}else{$null})
    stall_since=$(if($attempt.stall_since){$attempt.stall_since.ToString("o")}else{$null})
    reason=$attempt.reason
  }
}
# Failed attempts can precede the very first verified recovery.
foreach ($key in ($attemptHistory.Keys | Sort-Object)) {
  if ($historyTasks.Contains($key)) { continue }
  $attempt = $attemptHistory[$key]
  $historyTasks[$key] = [ordered]@{
    last_restart_at_utc=$null
    last_attempt_at_utc=$(if ($attempt.last_attempt_at_utc) { $attempt.last_attempt_at_utc.ToString("o") } else { $null })
    consecutive_failures=[int]$attempt.consecutive_failures
    pending_since=$(if($attempt.pending_since){$attempt.pending_since.ToString("o")}else{$null})
    stall_since=$(if($attempt.stall_since){$attempt.stall_since.ToString("o")}else{$null})
    reason=$attempt.reason
  }
}
$historyPayload = [pscustomobject]@{
  schema_version=1
  updated_at_utc=(Get-Date).ToUniversalTime().ToString("o")
  status=$ResultStatus
  tasks=$historyTasks
}
Write-JsonAtomic $historyPath $historyPayload 8

}

# Health deadlines remain independent of destructive recovery. Only confirmed
# stopped tasks or a sustained lack of progress warrant a restart. Fresh
# DEGRADED/RECONNECTING observations are evidence of a live retrying worker.
function Get-GenericRecoveryDecision([string]$TaskState,[object]$Heartbeat,[object]$LastRun,
    [datetime]$Now,[double]$MaxAge,[object]$StallSince,[bool]$SourceProgress,
    [bool]$UpstreamMissing,[bool]$Universe){
  $Now=$Now.ToUniversalTime()
  $StallSince=Parse-Utc $StallSince
  if($TaskState -eq 'Disabled'){return 'DISABLED_NOT_REARMED'}
  if($TaskState -notin @('Running','Ready')){return 'TASK_STATE_OBSERVE'}
  if($TaskState -eq 'Ready'){return 'PROCESS_STOPPED'}
  if($SourceProgress -or $UpstreamMissing){return 'SELF_RECOVERY'}
  $last=Parse-Utc $Heartbeat.checked_at_utc
  $started=Parse-Utc $LastRun
  # Universe reports transport progress separately; retain the strict
  # 45-second health gate, but give its own reconnect loop time to recover.
  if($Universe){$last=Parse-Utc $Heartbeat.last_ticker_at_utc}
  if($started -and ($null -eq $last -or $started -gt $last)){$last=$started}
  $limit=if($Universe){360}else{[math]::Max(900,3*$MaxAge)}
  if($last -and ($Now-$last).TotalSeconds -ge -30 -and ($Now-$last).TotalSeconds -le $limit){return 'RUNNING_OBSERVE'}
  if($null -eq $StallSince -or ($Now-$StallSince).TotalSeconds -lt 120){return 'STALL_OBSERVE'}
  return 'SUSTAINED_NO_PROGRESS'
}

function Test-GenericRecoveryCompletion([object]$Heartbeat,[object]$LastRun,[object]$AttemptSince,[bool]$Healthy){
  if(-not $Healthy -or -not $AttemptSince){return $false}
  $AttemptSince=Parse-Utc $AttemptSince
  if($null -eq $AttemptSince){return $false}
  $start=Parse-Utc $LastRun
  $completion=Parse-Utc $Heartbeat.checked_at_utc
  # Windows scheduler LastRunTime has whole-second precision.
  return ($null -ne $start -and $null -ne $completion -and $start -ge $AttemptSince.AddSeconds(-1) -and $completion -ge $start -and $completion -ge $AttemptSince)
}

function Wait-TaskNotRunning([string]$TaskName,[int]$TimeoutSeconds) {
  $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
  do {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $task) { return $false }
    if ([string]$task.State -ne "Running") { return $true }
    Start-Sleep -Milliseconds 250
  } while ((Get-Date) -lt $deadline)
  return $false
}

# A live WAIT owner can be source-limited without being process-dead.
# Suppress only an otherwise fresh, actively running, rate-only WAIT restart.
# A mixed source/recheck error, stale heartbeat or stopped task still recovers.
function Test-WaitRateOnly([object]$Heartbeat,[object]$AgeSeconds,[double]$MaxAgeSeconds,[bool]$TaskRunning) {
  if(-not $Heartbeat -or -not $TaskRunning -or $null -eq $AgeSeconds){ return $false }
  if([string]$Heartbeat.status -ne "DEGRADED"){ return $false }
  $age=[double]$AgeSeconds
  if($age -lt -30 -or $age -gt $MaxAgeSeconds){ return $false }
  if(-not $Heartbeat.error_classes -or -not $Heartbeat.counters){ return $false }
  $classes=@($Heartbeat.error_classes.PSObject.Properties)
  if($classes.Count -ne 1 -or $classes[0].Name -ne "KRAKEN_RATE_LIMIT"){ return $false }
  if([int]$classes[0].Value -lt 1){ return $false }
  if([int]$Heartbeat.counters.fresh_recheck_failures -ne 0){ return $false }
  if([int]$Heartbeat.counters.data_unavailable_checks -lt 1){ return $false }
  return $true
}


# Pure opt-in WAIT source-progress policy. A genuine source response is NOT
# proof that the whole WAIT evaluation has completed. A newer final heartbeat
# always outranks an old in-progress marker. Worker identity is caller-verified.
function Test-WaitSourceProgress([object]$Progress,[object]$Heartbeat,[datetime]$ObservedUtc,
                                [bool]$TaskRunning,[bool]$VerifiedWorker,
                                [double]$MaxProgressAgeSeconds=90.0) {
  if(-not $Progress -or -not $Heartbeat -or -not $TaskRunning -or -not $VerifiedWorker){
    return $false
  }
  if([string]$Progress.kind -cne "V2R4_WAIT_SOURCE_PROGRESS_V1" -or
     [string]$Progress.status -cne "IN_PROGRESS_NOT_HEALTHY" -or
     $Progress.paper_only -ne $true -or $Progress.order_api -ne $false -or
     [string]$Progress.successful_source_steps -notmatch '^[1-9][0-9]{0,7}$' -or
     [string]$Progress.worker_pid -notmatch '^[1-9][0-9]{0,8}$' -or
     [string]$Heartbeat.status -notin @("HEALTHY","DEGRADED")){
    return $false
  }
  foreach($value in @($Progress.cycle_started_at_utc,
                      $Progress.last_source_progress_at_utc,
                      $Heartbeat.checked_at_utc)){
    if([string]$value -notmatch 'Z$'){return $false}
  }
  try {
    $start=([datetime]$Progress.cycle_started_at_utc).ToUniversalTime()
    $last=([datetime]$Progress.last_source_progress_at_utc).ToUniversalTime()
    $completed=([datetime]$Heartbeat.checked_at_utc).ToUniversalTime()
  } catch { return $false }
  $now=$ObservedUtc.ToUniversalTime()
  $age=($now-$last).TotalSeconds
  if($age -lt -5 -or $age -gt $MaxProgressAgeSeconds -or
     $last -lt $start -or ($now-$start).TotalSeconds -gt 600 -or
     ($now-$start).TotalSeconds -lt -5 -or
     $last -le $completed -or $start -le $completed){
    return $false
  }
  return $true
}

# The pinned immutable WAIT launcher comes from THIS supervisor release
# invocation. Never infer a new trusted launcher from untrusted progress JSON,
# nor assume the old PR291 immutable stage must be edited in place.
# Missing pin => fail closed to the existing heartbeat/restart policy.
function Test-WaitSourceWorkerOnHost([object]$Progress,[string]$TradingRoot,
                                      [string]$PinnedLauncherPath,
                                      [string]$PinnedLauncherSha256) {
  if(-not $Progress -or
     [string]$Progress.worker_pid -notmatch '^[1-9][0-9]{0,8}$' -or
     $PinnedLauncherSha256 -notmatch '^[A-Fa-f0-9]{64}$' -or
     [string]::IsNullOrWhiteSpace($PinnedLauncherPath)){return $false}
  try {
    if(-not [IO.Path]::IsPathRooted($PinnedLauncherPath)){return $false}
    $launcher=[IO.Path]::GetFullPath($PinnedLauncherPath)
    $stageRoot=[IO.Path]::GetFullPath((Join-Path $TradingRoot 'Staging')).Replace('\','/').TrimEnd('/')+'/'
    $launcherNorm=$launcher.Replace('\','/')
    $relative=$launcherNorm.Substring($stageRoot.Length)
    if(-not $launcherNorm.StartsWith($stageRoot,[StringComparison]::OrdinalIgnoreCase) -or
       $relative -notmatch '(?i)^v2r4-wait-[a-z0-9-]+/wait_launcher\.py$'){return $false}
    $task=Get-ScheduledTask -TaskName 'CryptoMiniPC-V2R4PaperWait' -ErrorAction Stop
    if(-not $task -or [string]$task.State -ne 'Running' -or
       @($task.Actions).Count -ne 1){return $false}
    $action=$task.Actions[0]
    if([string]$action.Execute -notmatch '(?i)(?:^|[\\/])pythonw?\.exe$'){return $false}
    $quoted=@([regex]::Matches([string]$action.Arguments,'"([^"]+)"'))
    if($quoted.Count -lt 1 -or
       $quoted[0].Groups[1].Value.Replace('\','/') -ine $launcherNorm){return $false}
    if(-not (Test-Path -LiteralPath $launcher -PathType Leaf)){return $false}
    if([string](Get-FileHash -LiteralPath $launcher -Algorithm SHA256 -ErrorAction Stop).Hash -ine
       $PinnedLauncherSha256){return $false}
    $id=[int]$Progress.worker_pid
    $found=@(Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $id" -ErrorAction Stop)
    if($found.Count -ne 1){return $false}
    $process=$found[0]
    $command=([string]$process.CommandLine).Replace('\','/')
    $needle='(?i)(?:^|["''\s])'+[regex]::Escape($launcherNorm)+'(?=$|["''\s])'
    $born=([datetime]$process.CreationDate).ToUniversalTime()
    $started=([datetime]$Progress.cycle_started_at_utc).ToUniversalTime()
    return (
      [string]$process.Name -match '^pythonw?\.exe$' -and
      $command -match $needle -and
      $born -le $started -and $born -le (Get-Date).ToUniversalTime()
    )
  } catch { return $false }
}

# V3 scoped policy, inside existing Supervisor; absent marker = unchanged.
# A local marker is not a physical stop or Cloud CAS/release receipt.
function Test-V3PaperIntakeFence([bool]$Present,[object]$Marker) {
  if(-not $Present){ return "NONE" }
  if($null -eq $Marker){ return "INVALID_FAIL_CLOSED" }
  $expected=@("CryptoMiniPC-V2R4PaperCandidates","CryptoMiniPC-V2R4PaperWait")
  $got=@($Marker.task_names | Sort-Object)
  if($Marker.kind -ne "V3_EXPERIMENTAL_OLD_INTAKE_FENCE_V1" -or
     $Marker.phase -notin @("ARMED","QUIESCED","CLOUD_COMMITTED") -or
     $Marker.predecessor_series_id -ne "PAPER-V2R4-20261009T110135Z" -or
     [string]$Marker.proposed_successor_series_id -notmatch '^PAPER-V3-[A-Za-z0-9-]{8,96}$' -or
     [string]$Marker.proposed_v3_repo_sha -notmatch '^[a-f0-9]{40}$' -or
     [string]$Marker.proposed_v3_bundle_sha256 -notmatch '^[a-f0-9]{64}$' -or
     [string]$Marker.proposed_v3_strategy_sha256 -notmatch '^[a-f0-9]{64}$' -or
     $Marker.paper_only -ne $true -or
     $Marker.orders_enabled -ne $false -or
     $Marker.real_money_actions -ne $false -or
     $Marker.persistent_until_explicit_owner_release -ne $true -or
     ($got -join '|') -cne ($expected -join '|')) {
    return "INVALID_FAIL_CLOSED"
  }
  return [string]$Marker.phase
}


# Observe the successor independently from the guarded native recovery dispatch.
# A local marker or heartbeat is not independent Cloud/host release proof.
function Get-V3PaperSuccessorReadOnlyObservation(
  [string]$FenceMode,[object]$Marker,[object]$NativeTask,[object]$Heartbeat,[datetime]$ObservedUtc,
  [object]$LastTaskInfo
) {
  $status='NO_V3_PAPER_CUTOVER_RECORDED'
  $heartbeatReason=$null;$heartbeatObserved=$null;$heartbeatAge=$null;$heartbeatStatus=$null
  if($FenceMode -eq 'INVALID_FAIL_CLOSED'){$status='HOLD_INVALID_FENCE'}
  elseif($FenceMode -in @('ARMED','QUIESCED')){$status='HOLD_CUTOVER_IN_PROGRESS'}
  elseif($FenceMode -eq 'CLOUD_COMMITTED'){
    if($null -eq $Marker -or
       [string]$Marker.proposed_successor_series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$' -or
       [string]$Marker.successor_task_name -cne 'CryptoMiniPC-V3PaperSingleWriter' -or
       [string]$Marker.proposed_v3_repo_sha -cnotmatch '^[0-9a-f]{40}$' -or
       [string]$Marker.proposed_v3_bundle_sha256 -cnotmatch '^[0-9a-f]{64}$' -or
       [string]$Marker.proposed_v3_strategy_sha256 -cnotmatch '^[0-9a-f]{64}$' -or
       $Marker.paper_only -ne $true -or $Marker.orders_enabled -ne $false -or
       $Marker.real_money_actions -ne $false){
      $status='HOLD_UNPINNED_SUCCESSOR_IDENTITY'
    } elseif($null -ne $NativeTask -and [string]$NativeTask.TaskName -ceq 'CryptoMiniPC-V3PaperSingleWriter' -and
             [string]$NativeTask.State -ceq 'Ready' -and $null -ne $LastTaskInfo -and
             $LastTaskInfo.LastTaskResult -eq 0 -and $null -ne $Heartbeat -and
             [string]$Heartbeat.kind -ceq 'V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1' -and
             [string]$Heartbeat.status -ceq 'STOPPED_BY_OPERATOR' -and
             [string]$Heartbeat.cycle_status -ceq 'ROUTINE_STOP_JOURNAL_ACK_DRAINED' -and
             [string]$Heartbeat.series_id -ceq [string]$Marker.proposed_successor_series_id -and
             [string]$Heartbeat.release_repo_sha -ceq [string]$Marker.proposed_v3_repo_sha -and
             [string]$Heartbeat.runtime_bundle_sha256 -ceq [string]$Marker.proposed_v3_bundle_sha256 -and
             [string]$Heartbeat.strategy_sha256 -ceq [string]$Marker.proposed_v3_strategy_sha256 -and
             $Heartbeat.paper_only -eq $true -and $Heartbeat.orders -eq $false -and $Heartbeat.real_money_actions -eq $false){
      $stoppedAt=[datetimeoffset]::MinValue
      if([datetimeoffset]::TryParse([string]$Heartbeat.checked_at_utc,[ref]$stoppedAt) -and
         $null -ne $LastTaskInfo.LastRunTime -and $stoppedAt -ge [datetimeoffset]$LastTaskInfo.LastRunTime -and
         $stoppedAt -le [datetimeoffset]$ObservedUtc){
        $status='LOCAL_CONTROLLED_STOP_OBSERVED_NOT_RELEASE_PROOF'
      }else{$status='HOLD_NATIVE_SUCCESSOR_TASK_NOT_RUNNING'}
    } elseif($null -eq $NativeTask -or
             [string]$NativeTask.TaskName -cne 'CryptoMiniPC-V3PaperSingleWriter' -or
             [string]$NativeTask.State -cne 'Running'){
      $status='HOLD_NATIVE_SUCCESSOR_TASK_NOT_RUNNING'
    } elseif($null -eq $Heartbeat){
      $status='HOLD_SUCCESSOR_HEARTBEAT_MISSING'
    } else {
      $stamp=$null
      try{$stamp=([datetimeoffset]::Parse([string]$Heartbeat.checked_at_utc)).UtcDateTime}catch{}
      $age=if($stamp){($ObservedUtc.ToUniversalTime()-$stamp).TotalSeconds}else{[double]::PositiveInfinity}
      $heartbeatObserved=if($stamp){$stamp.ToString('o')}else{$null}
      if($stamp){$heartbeatAge=[math]::Round($age,1)}
      if([string]$Heartbeat.status -cmatch '^[A-Z0-9_]{1,100}$'){$heartbeatStatus=[string]$Heartbeat.status}
      if($Heartbeat.kind -cne 'V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1' -or
         $Heartbeat.series_id -cne [string]$Marker.proposed_successor_series_id -or
         $Heartbeat.release_repo_sha -cne [string]$Marker.proposed_v3_repo_sha -or
         $Heartbeat.runtime_bundle_sha256 -cne [string]$Marker.proposed_v3_bundle_sha256 -or
         $Heartbeat.strategy_sha256 -cne [string]$Marker.proposed_v3_strategy_sha256){
        $status='HOLD_SUCCESSOR_HEARTBEAT_STALE_OR_FOREIGN';$heartbeatReason='IDENTITY_MISMATCH'
      }elseif($Heartbeat.paper_only -ne $true -or $Heartbeat.orders -ne $false -or $Heartbeat.real_money_actions -ne $false){
        $status='HOLD_SUCCESSOR_HEARTBEAT_STALE_OR_FOREIGN';$heartbeatReason='PAPER_GUARD_MISMATCH'
      }elseif($null -eq $stamp -or $age -lt -30 -or $age -gt 180){
        $status='HOLD_SUCCESSOR_HEARTBEAT_STALE_OR_FOREIGN';$heartbeatReason='HEARTBEAT_TIME_INVALID'
      }elseif($null -ne $Heartbeat.PSObject.Properties['operating_level'] -and
          ($Heartbeat.operating_level -is [int] -or $Heartbeat.operating_level -is [long]) -and
          $Heartbeat.operating_level -eq 3 -and [string]$Heartbeat.status -cin @(
            'DEGRADED_SCANNER_INPUT','DEGRADED_FOLLOWUP_SOURCE','DEGRADED_CLOUD_READ','DEGRADED_CLOUD_ACK','DEGRADED_AUTHORITY_READ')){
        # Diagnostic only: a current restricted writer is not healthy and
        # does not receive release or automatic restart authority here.
        $status='LOCAL_TASK_AND_DEGRADED_HEARTBEAT_MATCH_NOT_RELEASE_PROOF'
      }elseif($Heartbeat.status -ceq 'HEALTHY' -and
          $null -ne $Heartbeat.PSObject.Properties['operating_level'] -and $Heartbeat.operating_level -in @(1,2)){
        $status='LOCAL_TASK_AND_HEARTBEAT_MATCH_NOT_RELEASE_PROOF'
        # A fresh heartbeat alone is not forward progress. This observation
        # does not authorize terminating a running writer or replaying writes.
        $progress=$Heartbeat.PSObject.Properties['work_progress']
        if($progress -and $null -ne $progress.Value){
          $completed=Parse-Utc $progress.Value.authorized_cycle_completed_at_utc
          if($null -eq $completed -or ($ObservedUtc.ToUniversalTime()-$completed).TotalSeconds -gt 180){
            $status='HOLD_SUCCESSOR_HEARTBEAT_STALE_OR_FOREIGN';$heartbeatReason='AUTHORIZED_CYCLE_PROGRESS_STALE_OR_MISSING'
          }
        }
      }else{$status='HOLD_SUCCESSOR_HEARTBEAT_STALE_OR_FOREIGN';$heartbeatReason='WRITER_STATUS_OR_LEVEL_MISMATCH'}
    }
  } elseif($FenceMode -ne 'NONE'){$status='HOLD_UNKNOWN_FENCE_MODE'}
  return [pscustomobject]@{
    kind='V3_PAPER_SUCCESSOR_SUPERVISOR_READONLY_OBSERVATION_V1'
    status=$status
    observed_at_utc=$ObservedUtc.ToUniversalTime().ToString('o')
    heartbeat_reason=$heartbeatReason
    heartbeat_checked_at_utc=$heartbeatObserved
    heartbeat_age_sec=$heartbeatAge
    heartbeat_status=$heartbeatStatus
    v3_auto_restart_authorized=$false
    native_v3_task_action_invoked=$false
    independent_cloud_or_host_proof_verified=$false
    technical_release_proofs_credited=0
    historical_v2r4_aftercare_modified=$false
    real_money_actions=$false
  }
}

# Read-only candidate selection; the signed operator independently rechecks
# all of this under the existing cross-operator mutex before dispatch.
function Get-V3PaperRecoveryCooldownSeconds([int]$Failures){
 return [Math]::Min(600,180*[Math]::Pow(2,[Math]::Min(4,[Math]::Max(0,$Failures))))
}
# A degraded optional source is not a failed restart when the exact running
# writer has demonstrably completed fresh authority and ACK cycles.
function Test-V3PaperRecoveryProgress($Observation,$Heartbeat,$LastAttempt,[datetime]$Now) {
 if($Observation.status -cnotin @('LOCAL_TASK_AND_HEARTBEAT_MATCH_NOT_RELEASE_PROOF',
    'LOCAL_TASK_AND_DEGRADED_HEARTBEAT_MATCH_NOT_RELEASE_PROOF') -or
    $null -eq $Heartbeat -or -not $Heartbeat.PSObject.Properties['work_progress'] -or
    $null -eq $Heartbeat.work_progress -or
    -not $Heartbeat.work_progress.PSObject.Properties['authorized_cycle_completed_at_utc'] -or
    -not $Heartbeat.work_progress.PSObject.Properties['ack_cycle_completed_at_utc']){return $false}
 $at=Parse-Utc $Heartbeat.checked_at_utc
 $auth=Parse-Utc $Heartbeat.work_progress.authorized_cycle_completed_at_utc
 $ack=Parse-Utc $Heartbeat.work_progress.ack_cycle_completed_at_utc
 if($null -eq $at -or $null -eq $auth -or $null -eq $ack -or
    $at -gt $Now -or ($Now-$at).TotalSeconds -gt 180 -or
    $auth -gt $at -or $ack -gt $at -or
    ($Now-$auth).TotalSeconds -gt 180 -or ($Now-$ack).TotalSeconds -gt 180){return $false}
 if($LastAttempt){
  $last=Parse-Utc $LastAttempt
  if($null -eq $last -or $auth -lt $last -or $ack -lt $last){return $false}
 }
 return $true
}
function Test-V3PaperAutomaticRecoveryCandidate($Observation,[string]$MaintenanceMode,[string]$FenceMode,$Marker,$Task,$Heartbeat,$Info,[datetime]$Now,[string]$StallReason='') {
 if($MaintenanceMode -cne 'NONE' -or
    $FenceMode -cne 'CLOUD_COMMITTED' -or
    $null -eq $Task -or [string]$Task.TaskName -cne 'CryptoMiniPC-V3PaperSingleWriter' -or
    [string]$Task.State -cnotin @('Ready','Running') -or $Task.Settings.Enabled -ne $true -or
    $null -eq $Info -or $null -eq $Info.LastTaskResult){return $false}
 $last=Parse-Utc $Info.LastRunTime
 if($null -eq $last -or ($Now.ToUniversalTime()-$last).TotalSeconds -lt 180){return $false}
 if([string]$Task.State -ceq 'Running'){
  if(-not $StallReason){return $false}
  if($null -eq $Heartbeat){return $true}
  $at=Parse-Utc $Heartbeat.checked_at_utc
  if($null -ne $at -and $at -lt $last -and [string]$Heartbeat.status -cne 'STOPPED_BY_OPERATOR'){return $true}
 }elseif($Observation.status -cne 'HOLD_NATIVE_SUCCESSOR_TASK_NOT_RUNNING'){return $false}
 if($null -eq $Heartbeat){return $Info.LastTaskResult -ne 0}
 if([string]$Heartbeat.status -ceq 'STOPPED_BY_OPERATOR' -or
    [string]$Heartbeat.kind -cne 'V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1' -or
    [string]$Heartbeat.series_id -cne [string]$Marker.proposed_successor_series_id -or
    [string]$Heartbeat.release_repo_sha -cne [string]$Marker.proposed_v3_repo_sha -or
    [string]$Heartbeat.runtime_bundle_sha256 -cne [string]$Marker.proposed_v3_bundle_sha256 -or
    [string]$Heartbeat.strategy_sha256 -cne [string]$Marker.proposed_v3_strategy_sha256 -or
    $Heartbeat.paper_only -ne $true -or $Heartbeat.orders -ne $false -or $Heartbeat.real_money_actions -ne $false){return $false}
 if([string]$Task.State -ceq 'Running'){return $true}
 $at=Parse-Utc $Heartbeat.checked_at_utc
 return ($null -ne $at -and ($Now.ToUniversalTime()-$at).TotalSeconds -ge 180)
}

$specs = @(
  [pscustomobject]@{ name="CryptoMiniPC-KrakenCanary"; path=(Join-Path $stateDir "kraken-canary-heartbeat.json"); max_age=60.0; good=@("HEALTHY","CONNECTED"); restart_backoff_min=$MinRestartIntervalMinutes },
  [pscustomobject]@{ name="CryptoMiniPC-KrakenUniverse"; path=(Join-Path $stateDir "kraken-eur-universe-heartbeat.json"); max_age=90.0; good=@("HEALTHY","CONNECTED"); restart_backoff_min=$MinRestartIntervalMinutes },
  [pscustomobject]@{ name="CryptoMiniPC-AltradyTrigger"; path=(Join-Path $stateDir "altrady-trigger-heartbeat.json"); max_age=120.0; good=@("HEALTHY"); restart_backoff_min=$MinRestartIntervalMinutes },
  [pscustomobject]@{ name="CryptoMiniPC-V2R4WSShadow"; path=(Join-Path $stateDir "v2r4-ws-shadow-heartbeat.json"); max_age=45.0; good=@("HEALTHY","DUPLICATE_SKIPPED"); restart_backoff_min=2 },
  [pscustomobject]@{ name="CryptoMiniPC-V2R4ShadowOutcomes"; path=(Join-Path $stateDir "v2r4-ws-shadow-outcome-heartbeat.json"); max_age=300.0; good=@("HEALTHY"); restart_backoff_min=$MinRestartIntervalMinutes },
  [pscustomobject]@{ name="CryptoMiniPC-V2R4ShadowCloudSync"; path=(Join-Path $stateDir "v2r4-shadow-cloud-sync-heartbeat.json"); max_age=600.0; good=@("HEALTHY"); restart_backoff_min=$MinRestartIntervalMinutes },
  [pscustomobject]@{ name="CryptoMiniPC-V2R4PaperCandidates"; path=(Join-Path $stateDir "v2r4-paper-candidate-runtime-heartbeat.json"); max_age=60.0; good=@("HEALTHY"); restart_backoff_min=2 },
  [pscustomobject]@{ name="CryptoMiniPC-V2R4PaperWait"; path=(Join-Path $stateDir "v2r4-paper-wait-runtime-heartbeat.json"); max_age=30.0; good=@("HEALTHY"); restart_backoff_min=2 },
  [pscustomobject]@{ name="CryptoMiniPC-V2R4PaperLifecycle"; path=(Join-Path $stateDir "v2r4-paper-lifecycle-heartbeat.json"); max_age=900.0; good=@("HEALTHY"); restart_backoff_min=5 },
  [pscustomobject]@{ name="CryptoMiniPC-V2R4PaperCloudSync"; path=(Join-Path $stateDir "v2r4-paper-cloud-sync-heartbeat.json"); max_age=900.0; good=@("HEALTHY"); restart_backoff_min=5 },
  [pscustomobject]@{ name="CryptoMiniPC-V3H3Shadow001"; path=(Join-Path $stateDir "v3-h3-shadow-001-heartbeat.json"); max_age=30.0; good=@("HEALTHY"); restart_backoff_min=5 },
  [pscustomobject]@{ name="CryptoMiniPC-StatusSync"; path=(Join-Path $stateDir "minipc-status-sync-heartbeat.json"); max_age=900.0; good=@("HEALTHY"); restart_backoff_min=$MinRestartIntervalMinutes }
)

# During an exact technical PAPER cutover never restart the frozen old
# scheduled tasks. Malformed or expired markers fail closed rather than
# silently resurrecting H3-001/PAPER-V2R4.
$maintenanceTasks=@(
  "CryptoMiniPC-V2R4PaperCandidates","CryptoMiniPC-V2R4PaperWait",
  "CryptoMiniPC-V2R4PaperLifecycle","CryptoMiniPC-V2R4PaperCloudSync",
  "CryptoMiniPC-V3H3Shadow001"
)
$maintenanceMode="NONE"
$maintenanceExpires=$null
$maintenanceFile=Join-Path $stateDir "v2r4-technical-cutover-maintenance.json"
if(Test-Path -LiteralPath $maintenanceFile){
  $maintenanceMode="INVALID_FAIL_CLOSED"
  try {
    $m=Get-Content -LiteralPath $maintenanceFile -Raw | ConvertFrom-Json
    $expires=Parse-Utc $m.expires_at_utc
    $created=Parse-Utc $m.created_at_utc
    $old=Get-Content (Join-Path $TradingRoot "Runtime\v2r4-paper-app\paper_runtime_control.json") -Raw | ConvertFrom-Json
    $got=@($m.task_names | Sort-Object)
    $expected=@($maintenanceTasks | Sort-Object)
    if($m.kind -eq "V2R4_TECHNICAL_MAINTENANCE_V1" -and
       $m.phase -in @("ARMING","QUIESCED","CLOUD_COMMITTED") -and
       $old.series_id -eq "PAPER-V2R4-20261007T184255Z" -and
       $old.release_repo_sha -eq "3c6729a6c548d169f56a97f07f75892f37211636" -and
       $m.predecessor_series_id -eq $old.series_id -and
       [string]$m.successor_repo_sha -match '^[a-f0-9]{40}$' -and
       $m.orders_enabled -eq $false -and
       ($got -join '|') -ceq ($expected -join '|') -and
       $created -and $expires -and
       ($expires-$created).TotalMinutes -gt 0 -and
       ($expires-$created).TotalMinutes -le 10 -and
       ($created-(Get-Date).ToUniversalTime()).TotalSeconds -le 15){
      $maintenanceExpires=$expires
      $maintenanceMode=if((Get-Date).ToUniversalTime() -gt $expires){"EXPIRED_FAIL_CLOSED"}else{"ACTIVE"}
    }
  } catch { $maintenanceMode="INVALID_FAIL_CLOSED" }
}

# Older maintenance marker is bound to 07 Oct, not this 09 Oct predecessor.
# V3 marker MUST NOT be installed during normal V2R4 Paper operation.
$v3IntakeTasks=@("CryptoMiniPC-V2R4PaperCandidates","CryptoMiniPC-V2R4PaperWait")
$v3FenceFile=Join-Path $stateDir "v3-experimental-paper-old-intake-fence.json"
$v3FencePresent=Test-Path -LiteralPath $v3FenceFile
# Even an unexpected DIRECTORY at this marker path fails closed on read.
$v3FenceReceipt=$null
if($v3FencePresent){
  try{$v3FenceReceipt=Get-Content -LiteralPath $v3FenceFile -Raw | ConvertFrom-Json}
  catch{$v3FenceReceipt=$null}
}
$v3FenceMode=Test-V3PaperIntakeFence -Present $v3FencePresent -Marker $v3FenceReceipt
if($v3FenceMode -ne "NONE" -and $maintenanceMode -ne "NONE"){
  $v3FenceMode="INVALID_FAIL_CLOSED"
}


# Post-cutover V3-H3-001 is permanently frozen on its ORIGINAL baseline.
# A committed, fully verified local record only prevents restarting that
# retired old H3 task; Kraken and successor Paper tasks remain supervised.
$h3Retired=$false
$retirementFile=Join-Path $stateDir "v2r4-technical-cutover-completed.json"
if(Test-Path -LiteralPath $retirementFile){
  try {
    $retired=Get-Content -LiteralPath $retirementFile -Raw | ConvertFrom-Json
    $h3=Get-ScheduledTask -TaskName "CryptoMiniPC-V3H3Shadow001" -ErrorAction SilentlyContinue
    $h3Retired=(
      $retired.kind -eq "V2R4_TECHNICAL_CUTOVER_COMPLETED_V1" -and
      $retired.predecessor_series_id -eq "PAPER-V2R4-20261007T184255Z" -and
      [string]$retired.successor_series_id -match '^PAPER-V2R4-[0-9]{8}T[0-9]{6}Z$' -and
      $retired.h3_001_retired -eq $true -and
      $retired.real_money_actions -eq $false -and
      $retired.orders -eq $false -and
      $h3 -and [string]$h3.State -eq "Disabled"
    )
  }catch{$h3Retired=$false}
}

$rows = @()
$restarted = @()
$failed = @()
$historyExists=$true
$historyAccessible=$true
try{[void][IO.File]::GetAttributes($historyPath)}
catch [System.IO.FileNotFoundException]{$historyExists=$false}
catch{$historyAccessible=$false}
$historyDocument=if($historyExists){Read-Heartbeat $historyPath}else{$null}
$historyAvailable=($historyAccessible -and (-not $historyExists -or ($null -ne $historyDocument -and $historyDocument.schema_version -eq 1 -and $null -ne $historyDocument.tasks)))
$restartHistory = Read-RestartHistory
$attemptHistory = Read-AttemptHistory
$now = (Get-Date).ToUniversalTime()
# Only the canonical Kraken canary proves that the primary upstream is fresh.
$krakenHb = Read-Heartbeat (Join-Path $stateDir "kraken-canary-heartbeat.json")
$krakenSourceHealthy = Test-CanaryMarketProgress $krakenHb $now
# Lifecycle reports only completed passes: 2 x 180s bounded subprocesses
# plus the existing 60s interval. Do not restart a legitimate ongoing pass
# at 180s; genuine errors and missing completions remain visible.
$universeHb = Read-Heartbeat (Join-Path $stateDir "kraken-eur-universe-heartbeat.json")
$universeSourceHealthy = Test-UniverseTickerProgress $universeHb $now
$topError = $null
$status = "UNKNOWN"

try {
  foreach ($spec in $specs) {
    if($h3Retired -and $spec.name -eq "CryptoMiniPC-V3H3Shadow001"){
      $rows += [pscustomobject]@{
        task=$spec.name; installed=$true; healthy_before=$null
        action="ARCHIVED_BASELINE_NOT_RESTARTED"; before=$null; healthy_after=$null; after=$null
      }
      continue
    }
    if($maintenanceMode -ne "NONE" -and $spec.name -in $maintenanceTasks){
      $rows += [pscustomobject]@{
        task=$spec.name; installed=$true; healthy_before=$null
        action=$(if($maintenanceMode -eq "ACTIVE"){"MAINTENANCE_SKIP"}else{"MAINTENANCE_FAIL_CLOSED"})
        before=$null; healthy_after=$null; after=$null
      }
      continue
    }
    if($v3FenceMode -ne "NONE" -and $spec.name -in $v3IntakeTasks){
      # Supervisor-only skip: Windows recovery, PID stop and aftercare
      # all require separate independent physical evidence.
      $guardedTask=Get-ScheduledTask -TaskName $spec.name -ErrorAction SilentlyContinue
      $guardedState=if($guardedTask){[string]$guardedTask.State}else{"MISSING"}
      $requiresDisabled=($v3FenceMode -in @("QUIESCED","CLOUD_COMMITTED"))
      $violation=$requiresDisabled -and $guardedState -ne "Disabled"
      $rows += [pscustomobject]@{
        task=$spec.name; installed=($null -ne $guardedTask)
        healthy_before=$null
        action=$(if($v3FenceMode -eq "INVALID_FAIL_CLOSED"){"V3_FENCE_INVALID_FAIL_CLOSED"}
          elseif($violation){"V3_FENCE_VIOLATION_WINDOWS_TASK_NOT_DISABLED"}
          else{"V3_INTAKE_SUPERVISOR_REARM_BLOCKED"})
        before=[pscustomobject]@{scheduler_state=$guardedState}
        healthy_after=$null; after=$null
      }
      continue
    }
    $task = Get-ScheduledTask -TaskName $spec.name -ErrorAction SilentlyContinue
    if (-not $task) {
      $rows += [pscustomobject]@{
        task=$spec.name
        installed=$false
        healthy_before=$null
        action="SKIP_NOT_INSTALLED"
        before=$null
      }
      continue
    }

    $info = $task | Get-ScheduledTaskInfo
    $hb = Read-Heartbeat $spec.path
    if($spec.name -eq 'CryptoMiniPC-V2R4ShadowOutcomes' -and
       $v3FenceMode -eq 'CLOUD_COMMITTED' -and
       $hb.kind -ceq 'V2R4_WS_SHADOW_OUTCOME_HEARTBEAT_V1' -and $hb.status -ceq 'DRAINED_OPTIONAL' -and
       $hb.drain_successor_series_id -ceq $v3FenceReceipt.proposed_successor_series_id -and
       $null -ne $hb.active_events -and $hb.active_events -eq 0 -and
       $hb.order_api -eq $false -and $hb.real_money_actions -eq $false -and $hb.strategy_action -ceq 'NONE_EVIDENCE_ONLY'){
      $rows += [pscustomobject]@{task=$spec.name;installed=$true;healthy_before=$null;action='OPTIONAL_RESEARCH_DRAINED';before=[pscustomobject]@{scheduler_state=[string]$task.State};healthy_after=$null;after=$null}
      continue
    }
    $hbStatus = $null
    $age = $null
    $fresh = $false

    if ($hb) {
      $hbStatus = [string]$hb.status
      $checked = Parse-Utc $hb.checked_at_utc
      if ($checked) {
        $age = [math]::Round(($now - $checked).TotalSeconds,1)
        $fresh = ($age -ge -30 -and $age -le $spec.max_age -and $hbStatus -in $spec.good)
      }
    }

    $schedulerRunning = ([string]$task.State -eq "Running")
    $universeRecovering = $false
    if($spec.name -eq 'CryptoMiniPC-KrakenUniverse'){
      $fresh = Test-UniverseTickerProgress $hb $now
      $universeRecovering = Test-UniverseSelfRecovery $hb $now $schedulerRunning
    }
    if($spec.name -eq 'CryptoMiniPC-KrakenCanary'){$fresh=Test-CanaryMarketProgress $hb $now}
    if($spec.name -eq 'CryptoMiniPC-V2R4WSShadow'){
      $fresh=$fresh -and $age -le 30 -and $null -ne $hb.source_age_seconds -and $hb.source_age_seconds -ge 0 -and $hb.source_age_seconds -le 15
    }
    if($spec.name -eq 'CryptoMiniPC-V2R4ShadowOutcomes'){
      $fresh=$fresh -and $null -ne $hb.active_events -and ($hb.active_events -eq 0 -or $hb.recent_active_samples -gt 0)
    }
    $start=Parse-Utc $info.LastRunTime
    $completed=Parse-Utc $hb.checked_at_utc
    if(-not $schedulerRunning -or ($start -and ($null -eq $completed -or $completed -lt $start))){$fresh=$false}
    $rateOnlyWaiting = $false
    $sourceProgressActive = $false
    if($spec.name -eq "CryptoMiniPC-V2R4PaperWait" -and $WaitSourceProgressOptIn -and
       (-not $fresh) -and $schedulerRunning){
      $progress = Read-Heartbeat (Join-Path $stateDir "v2r4-paper-wait-source-progress.json")
      $workerVerified = Test-WaitSourceWorkerOnHost -Progress $progress -TradingRoot $TradingRoot -PinnedLauncherPath $WaitSourceLauncherPath -PinnedLauncherSha256 $WaitSourceLauncherSha256
      $sourceProgressActive = Test-WaitSourceProgress -Progress $progress -Heartbeat $hb -ObservedUtc $now -TaskRunning $schedulerRunning -VerifiedWorker $workerVerified
    }
    if($spec.name -eq "CryptoMiniPC-V2R4PaperWait"){
      $rateOnlyWaiting = Test-WaitRateOnly -Heartbeat $hb -AgeSeconds $age -MaxAgeSeconds $spec.max_age -TaskRunning $schedulerRunning
    }
    # Keep the real health WARNING visible, but do NOT restart a live process
    # merely for a source-level rate-limit. Backoff is done by the source owner.
    if (-not $attemptHistory.ContainsKey($spec.name)) {
      $attemptHistory[$spec.name] = @{ last_attempt_at_utc=$null; consecutive_failures=0; pending_since=$null; stall_since=$null; reason='' }
    }
    $attempt = $attemptHistory[$spec.name]
    $lastAttempt = $attempt.last_attempt_at_utc
    $exp = [math]::Min(5, [int]$attempt.consecutive_failures)
    $cooldownSeconds = [math]::Min(3600, [double]$spec.restart_backoff_min * 60 * [math]::Pow(2, $exp))
    $restartAllowed = ($historyAvailable -and ((-not $lastAttempt) -or
      (($now - $lastAttempt).TotalSeconds -ge $cooldownSeconds)))
    # A canary publication or transport outage is not proof of failure in
    # the independent Universe connection, nor in local lifecycle/sync work.
    $upstreamMissing = $false

    # A running Shadow reporting STALE_INPUT with a current heartbeat is
    # already reacting correctly to its upstream Universe outage. Do not
    # restart it for unavailable input; a dead/stalled Shadow still recovers.
    if($spec.name -eq 'CryptoMiniPC-V2R4WSShadow' -and -not $universeSourceHealthy -and
       $schedulerRunning -and $hbStatus -eq 'STALE_INPUT' -and $null -ne $age -and
       $age -ge -30 -and $age -le $spec.max_age){$upstreamMissing=$true}
    $decision=Get-GenericRecoveryDecision -TaskState ([string]$task.State) -Heartbeat $hb -LastRun $info.LastRunTime -Now $now -MaxAge $spec.max_age -StallSince $attempt.stall_since -SourceProgress ($sourceProgressActive -or $rateOnlyWaiting -or $universeRecovering) -UpstreamMissing $upstreamMissing -Universe ($spec.name -eq 'CryptoMiniPC-KrakenUniverse')
    if($fresh -and $schedulerRunning){$decision='HEALTHY'}
    if($decision -eq 'STALL_OBSERVE'){
      if(-not $attempt.stall_since){$attempt.stall_since=$now}
    }elseif($decision -ne 'SUSTAINED_NO_PROGRESS'){$attempt.stall_since=$null}
    $needsRecovery=$decision -in @('PROCESS_STOPPED','SUSTAINED_NO_PROGRESS')
    $action = $(if($sourceProgressActive){"WAIT_SOURCE_ACTIVE_NOT_HEALTHY"}
      elseif($universeRecovering){"UNIVERSE_SELF_RECOVERY_NOT_HEALTHY"}
      elseif($rateOnlyWaiting){"KRAKEN_RATE_LIMIT_WAIT"}
      elseif($upstreamMissing -and -not $fresh){"WAIT_FOR_UPSTREAM"}
      elseif($decision -ne 'HEALTHY'){$decision}else{"NONE"})
    # Pending verification survives scheduled runs; no wait/sleep just to
    # label a slow initialization as a failure. Never restart a disabled task.
    if ($needsRecovery -and $restartAllowed) {
      $attempt.last_attempt_at_utc = $now
      if($attempt.pending_since){$attempt.consecutive_failures=[math]::Min(5,[int]$attempt.consecutive_failures+1)}
      $attempt.pending_since=$now
      $attempt.reason=$decision
      $attempt.stall_since=$null
      try {
        # Persist intent before physical action; failed storage must not
        # cause an unrecorded repeated restart on the next supervisor run.
        Save-RestartHistory $status
        $current=Get-ScheduledTask -TaskName $spec.name -ErrorAction SilentlyContinue
        if(-not $current -or [string]$current.State -notin @('Ready','Running')){throw 'Task state changed before recovery'}
        if([string]$current.State -eq 'Running'){
          if($decision -ne 'SUSTAINED_NO_PROGRESS'){throw 'Task already running; observe next cycle'}
          $currentInfo=$current | Get-ScheduledTaskInfo
          $lastHeartbeat=Read-Heartbeat $spec.path
          $recheck=Get-GenericRecoveryDecision ([string]$current.State) $lastHeartbeat $currentInfo.LastRunTime ((Get-Date).ToUniversalTime()) $spec.max_age $now $false $false ($spec.name -eq 'CryptoMiniPC-KrakenUniverse')
          # Only the already established stall can authorize a stop; fresh
          # activity or a different task start cancels this attempted action.
          if($recheck -notin @('STALL_OBSERVE','SUSTAINED_NO_PROGRESS') -or $currentInfo.LastRunTime -ne $info.LastRunTime){
            $attempt.pending_since=$null
            $action='SELF_RECOVERY'
            $attempt.reason='PROGRESS_BEFORE_RESTART'
            $attempt.stall_since=$null
          }else{
          Stop-ScheduledTask -TaskName $spec.name -ErrorAction SilentlyContinue
          $stopped = Wait-TaskNotRunning -TaskName $spec.name -TimeoutSeconds $StopWaitSeconds
          if (-not $stopped) {throw "Task did not leave Running state within $StopWaitSeconds seconds."}
          }
        }
        if($action -ne 'SELF_RECOVERY'){
          $current=Get-ScheduledTask -TaskName $spec.name -ErrorAction SilentlyContinue
          if(-not $current -or [string]$current.State -ne 'Ready'){throw 'Task no longer ready for restart'}
          Start-ScheduledTask -TaskName $spec.name
          $restarted += $spec.name
          $action = "RECOVERY_PENDING"
        }
      } catch {
        $attempt.pending_since=$null
        $attempt.consecutive_failures=[math]::Min(5,[int]$attempt.consecutive_failures+1)
        $failed += $spec.name
        $action = "RESTART_FAILED"
      }
    } elseif ($needsRecovery) {
      $action = if($historyAvailable){"BACKOFF"}else{'RECOVERY_HISTORY_UNAVAILABLE'}
    } elseif($attempt.pending_since) {
      $action='RECOVERY_PENDING'
    }

    $rows += [pscustomobject]@{
      task=$spec.name
      installed=$true
      healthy_before=$fresh
      action=$action
      recovery_reason=$decision
      before=[pscustomobject]@{
        scheduler_state=[string]$task.State
        last_run_time=$(if ($info.LastRunTime) { $info.LastRunTime.ToString("o") } else { $null })
        last_task_result=[int64]$info.LastTaskResult
        heartbeat_status=$hbStatus
        heartbeat_age_sec=$age
        source_progress_state=$(if($sourceProgressActive){"ACTIVE_NOT_HEALTHY"}else{$null})
      }
    }
  }

  $allHealthy = $true
  foreach ($row in $rows) {
    if($row.action -in @("OPTIONAL_RESEARCH_DRAINED","MAINTENANCE_SKIP","MAINTENANCE_FAIL_CLOSED","ARCHIVED_BASELINE_NOT_RESTARTED","V3_FENCE_INVALID_FAIL_CLOSED","V3_FENCE_VIOLATION_WINDOWS_TASK_NOT_DISABLED","V3_INTAKE_SUPERVISOR_REARM_BLOCKED")){ continue }
    if (-not $row.installed) { continue }
    $attempt=$attemptHistory[$row.task]
    if(-not $attempt.pending_since){
      # Ordinary running tasks already have a current readback. Do not
      # reread Scheduler and heartbeat for every task on every pass.
      $healthy=($row.healthy_before -eq $true -and $row.before.scheduler_state -eq 'Running' -and $row.action -ne 'RESTART_FAILED')
      if($healthy){$attempt.consecutive_failures=0}
      $row | Add-Member -NotePropertyName healthy_after -NotePropertyValue $healthy -Force
      $row | Add-Member -NotePropertyName after -NotePropertyValue ([pscustomobject]@{
        scheduler_state=$row.before.scheduler_state;heartbeat_status=$row.before.heartbeat_status;heartbeat_age_sec=$row.before.heartbeat_age_sec
      }) -Force
      if(-not $healthy){$allHealthy=$false}
      continue
    }
    $spec = $specs | Where-Object { $_.name -eq $row.task } | Select-Object -First 1
    $task = Get-ScheduledTask -TaskName $row.task -ErrorAction SilentlyContinue
    $hb = Read-Heartbeat $spec.path
    $hbStatus = $null
    $age = $null
    $healthy = $false

    if ($hb) {
      $hbStatus = [string]$hb.status
      $checked = Parse-Utc $hb.checked_at_utc
      if ($checked) {
        $age = [math]::Round(((Get-Date).ToUniversalTime() - $checked).TotalSeconds,1)
        $healthy = ($age -ge -30 -and $age -le $spec.max_age -and $hbStatus -in $spec.good)
      }
    }
    if($row.task -eq 'CryptoMiniPC-KrakenUniverse'){
      $healthy=Test-UniverseTickerProgress $hb ((Get-Date).ToUniversalTime())
    }
    if($row.task -eq 'CryptoMiniPC-KrakenCanary'){$healthy=Test-CanaryMarketProgress $hb ((Get-Date).ToUniversalTime())}
    if($row.task -eq 'CryptoMiniPC-V2R4WSShadow'){
      $healthy=$healthy -and $age -le 30 -and $null -ne $hb.source_age_seconds -and $hb.source_age_seconds -ge 0 -and $hb.source_age_seconds -le 15
    }
    if($row.task -eq 'CryptoMiniPC-V2R4ShadowOutcomes'){
      $healthy=$healthy -and $null -ne $hb.active_events -and ($hb.active_events -eq 0 -or $hb.recent_active_samples -gt 0)
    }
    if (-not $task -or [string]$task.State -ne "Running") { $healthy = $false }
    # Never verify with an old process heartbeat, even on a later task run.
    if($attempt.pending_since){
      $verified=$false
      if($task -and $healthy){
        $verified=Test-GenericRecoveryCompletion $hb (($task | Get-ScheduledTaskInfo).LastRunTime) $attempt.pending_since $healthy
      }
      if($verified){
        $row.action='RESTART_VERIFIED'
        $restartHistory[$row.task]=(Get-Date).ToUniversalTime()
        $attempt.pending_since=$null
        $attempt.consecutive_failures=0
      }else{$healthy=$false}
    }elseif($healthy){$attempt.consecutive_failures=0}

    $row | Add-Member -NotePropertyName healthy_after -NotePropertyValue $healthy -Force
    $row | Add-Member -NotePropertyName after -NotePropertyValue ([pscustomobject]@{
      scheduler_state=$(if ($task) { [string]$task.State } else { "MISSING" })
      heartbeat_status=$hbStatus
      heartbeat_age_sec=$age
    }) -Force

    if (-not $healthy) { $allHealthy = $false }
  }

  $v3FenceViolation=@($rows | Where-Object { $_.action -eq "V3_FENCE_VIOLATION_WINDOWS_TASK_NOT_DISABLED" }).Count -gt 0
  $status = if($v3FenceMode -eq "INVALID_FAIL_CLOSED" -or $v3FenceViolation){"CRITICAL"}
    elseif($maintenanceMode -in @("INVALID_FAIL_CLOSED","EXPIRED_FAIL_CLOSED")){"CRITICAL"}
    elseif($v3FenceMode -notin @("NONE","CLOUD_COMMITTED")){"WARNING"}
    elseif ($failed.Count -gt 0) { "CRITICAL" } elseif ($allHealthy) { "HEALTHY" } else { "WARNING" }
  if(-not $historyAvailable){
    if($status -eq 'HEALTHY'){$status='WARNING'}
    $topError='RECOVERY_HISTORY_UNAVAILABLE'
  }
} catch {
  $status = "CRITICAL"
  $topError = $_.Exception.Message
}

# Observe just before publication, not before potentially slow historical checks.
# Never append the writer to generic stop/start recovery in $specs. Its only
# recovery path is the existing signed same-runtime operator.
$v3SuccessorTask=$null
$v3SuccessorHeartbeat=$null
$v3SuccessorTaskInfo=$null
if($v3FenceMode -eq 'CLOUD_COMMITTED' -and
   [string]$v3FenceReceipt.successor_task_name -ceq 'CryptoMiniPC-V3PaperSingleWriter'){
  $v3SuccessorTask=Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction SilentlyContinue
  $v3SuccessorHeartbeat=Read-Heartbeat (Join-Path $stateDir 'v3-paper-single-writer-heartbeat.json')
  if($null -ne $v3SuccessorTask -and [string]$v3SuccessorTask.State -cin @('Ready','Running')){
   $v3SuccessorTaskInfo=Get-ScheduledTaskInfo -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction SilentlyContinue
  }
}
$v3SuccessorObservation=Get-V3PaperSuccessorReadOnlyObservation -FenceMode $v3FenceMode -Marker $v3FenceReceipt -NativeTask $v3SuccessorTask -Heartbeat $v3SuccessorHeartbeat -ObservedUtc (Get-Date).ToUniversalTime() -LastTaskInfo $v3SuccessorTaskInfo

# The read-only observation retains its meaning for existing consumers.
# Recovery is separately reported and never credited as runtime health.
$v3Recovery=[ordered]@{status='NOT_ELIGIBLE';dispatch_confirmed=$false;error=$null}
$v3TaskName='CryptoMiniPC-V3PaperSingleWriter'
if(-not $attemptHistory.ContainsKey($v3TaskName)){
 $attemptHistory[$v3TaskName]=@{last_attempt_at_utc=$null;consecutive_failures=0}
}
$v3Attempt=$attemptHistory[$v3TaskName]
$v3Now=(Get-Date).ToUniversalTime()
$stallReason=''
if($null -ne $v3SuccessorTask -and [string]$v3SuccessorTask.State -ceq 'Running'){
 try{
  $stallReason=& {
   . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
   Get-V3PaperStallReason $v3SuccessorHeartbeat $v3SuccessorTaskInfo ([datetimeoffset]$v3Now)
  }
  if($stallReason){
   $v3SuccessorObservation.status='HOLD_SUCCESSOR_HEARTBEAT_STALE_OR_FOREIGN'
   $v3SuccessorObservation.heartbeat_reason=$stallReason
  }
 }catch{$v3Recovery.status='STALL_OBSERVATION_HOLD';$v3Recovery.error=$_.Exception.Message}
}
if(Test-V3PaperRecoveryProgress $v3SuccessorObservation $v3SuccessorHeartbeat $v3Attempt.last_attempt_at_utc $v3Now){
 $v3Attempt.consecutive_failures=0
}
if($status -eq 'HEALTHY' -and $v3FenceMode -eq 'CLOUD_COMMITTED' -and
   $v3SuccessorObservation.status -ne 'LOCAL_TASK_AND_HEARTBEAT_MATCH_NOT_RELEASE_PROOF'){$status='WARNING'}
$v3Cooldown=Get-V3PaperRecoveryCooldownSeconds ([int]$v3Attempt.consecutive_failures)
$v3Allowed=($historyAvailable -and (-not $v3Attempt.last_attempt_at_utc -or ($v3Now-$v3Attempt.last_attempt_at_utc).TotalSeconds -ge $v3Cooldown))
if((Test-V3PaperAutomaticRecoveryCandidate $v3SuccessorObservation $maintenanceMode $v3FenceMode $v3FenceReceipt $v3SuccessorTask $v3SuccessorHeartbeat $v3SuccessorTaskInfo (Get-Date) $stallReason) -and
   $TradingRoot -ceq 'C:\Users\ADMIN\Trading' -and $env:COMPUTERNAME -ceq 'MINI-PC' -and
   [Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ceq 'S-1-5-18'){
  if(-not $v3Allowed){
    $v3Recovery.status='BACKOFF_RECHECK_PENDING'
  }else{
  try{
    $v3Attempt.last_attempt_at_utc=$v3Now
    $v3Attempt.consecutive_failures=[Math]::Min(5,[int]$v3Attempt.consecutive_failures+1)
    Save-RestartHistory $status
    $commit=[string]$v3FenceReceipt.proposed_v3_repo_sha
    $root=Join-Path $TradingRoot ('Staging\V3Paper-INACTIVE-'+$commit.Substring(0,12))
    $wire= & (Join-Path $PSScriptRoot 'v3-one-time-release.ps1') -Mode PaperRoutineAutoRestart -PackageRoot $root -ExpectedReleaseCommit $commit
    $result=($wire -join "`n")|ConvertFrom-Json -ErrorAction Stop
    if($result.kind -cne 'V3_PAPER_AUTOMATIC_RESTART_DISPATCH_V1' -or $result.release_commit -cne $commit){
      throw 'V3_AUTO_RESTART_DISPATCH_READBACK_HOLD'
    }
    $v3Recovery.status='DISPATCHED_AWAITING_NATIVE_HEALTH'
    $v3Recovery.dispatch_confirmed=$true
  }catch{
    $v3Recovery.status='RECOVERY_HOLD'
    $v3Recovery.error=$_.Exception.Message
  }
  }
}



$report = [pscustomobject]@{
  schema_version=1
  kind="MINIPC_RUNTIME_SUPERVISOR_V1"
  checked_at_utc=(Get-Date).ToUniversalTime().ToString("o")
  status=$status
  restarted=@($restarted)
  failed_restarts=@($failed)
  h3_001_archived=$h3Retired
  maintenance=[pscustomobject]@{
    mode=$maintenanceMode
    expires_at_utc=$(if($maintenanceExpires){$maintenanceExpires.ToString("o")}else{$null})
    scoped_task_names=@($maintenanceTasks)
    order_api=$false
    real_money_actions=$false
  }
  v3_paper_old_intake_fence=[pscustomobject]@{
    mode=$v3FenceMode
    marker_present=$v3FencePresent
    protected_supervisor_task_names=@($v3IntakeTasks)
    old_aftercare_tasks_remain_in_supervisor_scope=$true
    windows_scheduler_rearm_fence_proven=$false
    physical_stop_process_tree_ack_proven=$false
    historical_followup_exit_cloud_ack_proven=$false
    v3_cloud_cas_or_release_authorized=$false
  }
  v3_paper_successor_readonly=$v3SuccessorObservation
  v3_paper_automatic_recovery=$v3Recovery
  kraken_upstream_healthy=$krakenSourceHealthy
  error=$topError
  tasks=@($rows)
  guardrails=[pscustomobject]@{
    monitored_tasks_only=$true
    restart_requires_task_stop_confirmation=$true
    restart_history_records_verified_recovery_only=$true
    restart_attempt_history_persisted=$true
    max_restart_cooldown_seconds=3600
    wait_source_progress_opt_in=[bool]$WaitSourceProgressOptIn
    wait_source_launcher_pin_present=([bool]$WaitSourceLauncherPath -and [bool]$WaitSourceLauncherSha256)
    wait_source_progress_never_healthy=$true
    strategy_changes=$false
    evaluator_invoked=$false
    order_api=$false
    real_money_actions=$false
  }
}
Write-JsonAtomic $statePath $report 10

if($historyAvailable){Save-RestartHistory $status}

$recoveryNotes=@($rows | Where-Object {$_.action -in @('RECOVERY_PENDING','RESTART_VERIFIED','RESTART_FAILED','BACKOFF','STALL_OBSERVE')} | ForEach-Object {"$($_.task):$($_.action):$($_.recovery_reason)"}) -join ','
$line = "{0} status={1} restarted={2} failed={3} error={4} recovery={5}" -f (Get-Date).ToString("o"),$status,($restarted -join ","),($failed -join ","),$topError,$recoveryNotes
Add-Content -Path $logPath -Value $line -Encoding UTF8

Write-Output ($report | ConvertTo-Json -Depth 10)
if ($status -eq "CRITICAL") { exit 2 }
exit 0
