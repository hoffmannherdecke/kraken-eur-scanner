# Existing #99 release: separate authorization for Cloud DDL and host rehearsal.
# Default is local inventory only. No implicit installation, STOP, CAS or Paper.
[CmdletBinding()]
param(
 [ValidateSet('Inventory','PaperInventory','InstallCloud','InstallExpiredStage4Abort','ReadbackCloud','OriginalhostAbortRestore','OriginalhostReconcile','Stage4Epoch','PaperOpenEpoch','PaperSealEpoch','GateAAbort','GateAReadback','PaperPrepare','PaperStop','PaperCas','InstallPaperCas','PaperActivate','PaperRollback','PaperPostStopFenceArchive','PaperPostArchiveRestore','PaperHostReadback','PaperRuntimeBootstrap','PaperResume','PaperSameSeriesStop','PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperSameSeriesRestore','PaperSameSeriesChain','PaperRoutineRestart','PaperRoutineAutoRestart','PaperRoutineStop','PaperStagePositionParameters','PaperRoutineUpdate','PaperRoutineUpdateNotebook')][string]$Mode='Inventory',
 [string]$PackageRoot=(Split-Path $PSScriptRoot -Parent),
 [string]$ApprovalJson='', [string]$ApprovalCms='', [string]$ExpectedReleaseCommit='',
 [string]$AuthorityAdmissionJson='', [string]$ExpectedAuthorityAdmissionSha256='',
 [Security.SecureString]$PostgresPassword,
 [string]$CaFile='', [string]$IssuerPrestopJson='', [string]$IssuerPrestopCms='',
 [string]$TerminalAbortJson='', [string]$TerminalAbortCms='',
 [string]$IssuerReceiptJson='', [string]$IssuerReceiptCms='',
 [string]$InstallReadbackJson='', [string]$BackupDirectory='',
 [string]$ExistingApprovalJson='', [string]$ExistingApprovalCms='', [string]$ReconciliationEvidenceJson='',
 [string]$InterruptedApprovalJson='', [string]$InterruptedApprovalCms='',
 [string]$CoordinatedPostArchiveRequestPath='', [string]$CoordinatedPostArchiveEnvelopePath='',
 [string]$CoordinatedHandoffNonce='',
 [string]$PaperPlanJson='', [string]$RuntimeSpecJson='',
 [string]$HostReceiptJson='', [string]$HostReceiptCms='',
 [switch]$ReplaceExistingCas,
 [switch]$RequireFreshAftercare,
 [string]$ChainPlanJson='', [string]$ExpectedChainPlanSha256='',
 [ValidateRange(1,3600)][int]$ChainWaitSeconds=1800,
 [string]$ParameterContractJson='',
 [string]$RoutineReleaseId='', [string]$ExpectedPrecommitPlanSha256='',
 [switch]$RoutineNotebookStageFromHandoff,
 [switch]$FixedNotebookEntry,
 [switch]$RollbackReadOnly
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if($RollbackReadOnly -and $Mode -cnotin @('PaperRollback','PaperResume')){throw 'V3_ROLLBACK_READONLY_MODE_REQUIRED'}
if($RequireFreshAftercare -and $Mode -cne 'PaperHostReadback'){throw 'V3_PAPER_AFTERCARE_RECHECK_MODE_HOLD'}
Import-Module (Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1') -Force

# Direct interactive calls use the same confirmation as the central entry.
# The central entry already prompts immediately before its native dispatch.
$requiresOperationCode=$Mode -cin @('InstallCloud','InstallExpiredStage4Abort',
 'OriginalhostAbortRestore','OriginalhostReconcile','Stage4Epoch','GateAAbort',
 'PaperOpenEpoch','PaperSealEpoch','PaperPrepare','PaperStop','PaperCas','InstallPaperCas',
 'PaperActivate','PaperRollback','PaperPostStopFenceArchive','PaperPostArchiveRestore',
 'PaperSameSeriesStop','PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperSameSeriesRestore',
 'PaperSameSeriesChain','PaperRoutineRestart','PaperRoutineStop')
$caller=@(Get-PSCallStack | Select-Object -Skip 1 -First 1)
$central=$caller.Count -eq 1 -and $caller[0].ScriptName -and
 [IO.Path]::GetFileName($caller[0].ScriptName) -ceq 'v3-paper-operation.ps1'
if($FixedNotebookEntry -and (-not $central -or $Mode -cne 'PaperRoutineUpdateNotebook' -or -not $RoutineNotebookStageFromHandoff)){throw 'V3_ROUTINE_NOTEBOOK_INPUT_SCOPE_HOLD'}
if($requiresOperationCode -and -not $RollbackReadOnly -and $env:OS -ceq 'Windows_NT' -and $env:GITHUB_ACTIONS -ne 'true' -and
   [Environment]::UserInteractive){
 if(-not $central){
  Confirm-V3PaperOperationCode $Mode $ExpectedReleaseCommit $RoutineReleaseId
 }
}

function Invoke-V3GateAOnce([string]$LatchPath,[byte[]]$Receipt,[string]$Sql,
 [Security.SecureString]$Password,[string]$Ca) {
 # Persist before any network dispatch. An error, timeout or lost result never
 # removes this latch and can only be resolved by the independent reader.
 $stream=[IO.File]::Open($LatchPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
 try{$stream.Write($Receipt,0,$Receipt.Length);$stream.Flush($true)}finally{$stream.Dispose()}
 $null=Invoke-V3ReleasePg -Sql $Sql -Password $Password -Ca $Ca -Actor v3_cas_inhibit_issuer_actor
}
function Get-V3ReleaseVerifiedReadback([string]$Sql,[string]$ReleaseSql,[Security.SecureString]$Password,[string]$Ca,
 [ValidateSet('postgres','v3_cas_inhibit_issuer_actor','v3_cas_executor_actor')][string]$Actor='postgres') {
 $wire=Invoke-V3ReleasePg -Sql $Sql -Password $Password -Ca $Ca
 $readback=$wire|ConvertFrom-Json -ErrorAction Stop
 if([string]$readback.kind -cne 'V3_ONE_TIME_ABORT_INSTALL_READBACK_V1' -or $readback.verified -ne $true){
  throw 'V3_RELEASE_ORIGINAL_READBACK_WIRE_HOLD'
 }
 $bodies=@{}
 foreach($m in [regex]::Matches($ReleaseSql,'(?s)CREATE FUNCTION v3_cas_audit\.(?<name>[a-z0-9_]+)\(.*?AS \$(?<tag>[a-z]+)\$(?<body>.*?)\$\k<tag>\$;')){
  $bodies[$m.Groups['name'].Value]=$m.Groups['body'].Value
 }
 if($bodies.Count -ne 3 -or @($readback.function_bodies).Count -ne 3){throw 'V3_RELEASE_FUNCTION_SET_HOLD'}
 foreach($f in $readback.function_bodies){
  if(-not $bodies.ContainsKey([string]$f.name) -or [string]$f.body -cne [string]$bodies[[string]$f.name]){
   throw 'V3_RELEASE_ORIGINAL_FUNCTION_BODY_DRIFT'
  }
 }
 $policies=@{
  v3_cas_epoch_owner_abort_read_v1=@('epoch_v1','SELECT','v3_cas_audit_table_owner','true','')
  v3_cas_epoch_owner_abort_update_v1=@('epoch_v1','UPDATE','v3_cas_audit_table_owner','true','true')
  v3_cas_intent_owner_abort_read_v1=@('intent_v1','SELECT','v3_cas_audit_table_owner','true','')
  v3_prepared_abort_owner_only_v1=@('prepared_fence_abort_v1','ALL','v3_cas_audit_table_owner','true','true')
  v3_prepared_abort_reader_select_v1=@('prepared_fence_abort_v1','SELECT','v3_cas_audit_reader','true','')
 }
 if(@($readback.policies).Count -ne 5){throw 'V3_RELEASE_ORIGINAL_POLICY_COUNT_HOLD'}
 foreach($p in $readback.policies){
  $expected=$policies[[string]$p.policy_name]
  if($null -eq $expected -or [string]$p.table_name -cne $expected[0] -or [string]$p.command -cne $expected[1] -or
     @($p.roles).Count -ne 1 -or [string]$p.roles[0] -cne $expected[2] -or
     [string]$p.using_expression -cne $expected[3] -or [string]$p.check_expression -cne $expected[4]){
   throw 'V3_RELEASE_ORIGINAL_POLICY_DRIFT'
  }
 }
 if(@($readback.function_acl).Count -ne 5){throw 'V3_RELEASE_FUNCTION_ACL_COUNT_HOLD'}
 foreach($acl in $readback.function_acl){
  $allowed=if([string]$acl.function_name -ceq 'record_prepared_fence_abort_v1'){'v3_cas_inhibit_issuer_actor'}
   elseif([string]$acl.function_name -ceq 'read_committed_pre_stop_inhibit_v1'){'v3_cas_audit_reader'}else{''}
  if([string]$acl.privilege -cne 'EXECUTE' -or $acl.grantable -ne $false -or
     [string]$acl.grantee -cnotin @('v3_cas_audit_table_owner',$allowed)){throw 'V3_RELEASE_FUNCTION_ACL_DRIFT'}
 }
 return $wire
}

if($Mode -eq 'PaperInventory'){
 . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
 [pscustomobject]@{kind='V3_PAPER_RELEASE_ARTIFACT_INVENTORY_V1';
  artifacts=(Get-V3PaperReleaseInventory $PackageRoot);production_authorized=$false;
  cloud_contacted=$false;host_mutated=$false}|ConvertTo-Json -Depth 5
 return
}

if($ReplaceExistingCas -and $Mode -cne 'InstallPaperCas'){throw 'V3_CAS_REPLACEMENT_ONLY_INSTALL_MODE_HOLD'}
function Write-V3NativeReadbackError([System.Management.Automation.ErrorRecord]$Record) {
 # Diagnostics must not change the existing error, authorization or report.
 $types=@('WebException','HttpRequestException','CimException','IOException','UnauthorizedAccessException','FileNotFoundException','DirectoryNotFoundException','TimeoutException','CryptographicException','RuntimeException','InvalidOperationException','ArgumentException','InvalidCastException','MethodInvocationException','ParameterBindingException')
 $files=@('v3-one-time-release.ps1','v3-one-time-paper-release.ps1','v3-one-time-release-authorization.psm1','v3-one-time-originalhost-release.psm1','check-minipc-v3-physical-writer-readiness.ps1')
 $commands=@('Invoke-RestMethod','Get-CimInstance','Get-ScheduledTask','Get-ScheduledTaskInfo','Get-Content','Get-Item','ConvertFrom-Json','Import-Module','Assert-V3ReleaseAuthorityAdmission','Assert-V3PaperProcesses','Assert-V3PaperTaskPins','Read-V3ReleaseLocalBytes','Invoke-V3OneTimePaperRelease')
 $e=$Record.Exception
 $type='OTHER';$hr=0
 for($i=0;$i -lt 8 -and $null -ne $e;$i++){
  if($e.GetType().Name -cin $types){$type=$e.GetType().Name;$hr=[int]$e.HResult}
  $e=$e.InnerException
 }
 $script='OTHER';$line=0;$command='OTHER'
 if($null -ne $Record.InvocationInfo){
  $v=$Record.InvocationInfo
  $name=[IO.Path]::GetFileName([string]$v.ScriptName)
  if($name -cin $files){$script=$name;$line=[int]$v.ScriptLineNumber}
  if($null -ne $v.MyCommand -and [string]$v.MyCommand.Name -cin $commands){$command=[string]$v.MyCommand.Name}
 }
 $row=[ordered]@{type=$type;category=[string]$Record.CategoryInfo.Category;hresult=$hr;script=$script;line=$line;command=$command}
 [Console]::Error.WriteLine('V3_NATIVE_ERROR_V2 '+($row|ConvertTo-Json -Compress))
}


# Foreground orchestration only. The existing native scopes and signed
# receipts remain the sole authority for every effect. This plan specifies
# paths and ordering, not authorization. Never replay a dispatched phase.
function Get-V3PaperSignedChainPhases($Plan,[string]$Commit) {
 if((($Plan.PSObject.Properties.Name|Sort-Object)-join '|') -cne 'kind|phases|release_commit|release_id|series_id' -or
    [string]$Plan.kind -cne 'V3_PAPER_SIGNED_PHASE_CHAIN_V1' -or
    [string]$Plan.release_commit -cne $Commit -or $Commit -cnotmatch '^[a-f0-9]{40}$' -or
    [string]$Plan.release_id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or
    [string]$Plan.series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$'){
  throw 'V3_CHAIN_PLAN_IDENTITY_HOLD'
 }
 $order=@('PaperSameSeriesStop','PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperActivate')
 $rows=@($Plan.phases)
 if($rows.Count -lt 1 -or $rows.Count -gt $order.Count){throw 'V3_CHAIN_PHASE_COUNT_HOLD'}
 $offset=$order.Count-$rows.Count
 for($i=0;$i -lt $rows.Count;$i++){
  $row=$rows[$i]
  if($null -eq $row -or (($row.PSObject.Properties.Name|Sort-Object)-join '|') -cne 'approval_cms|approval_json|mode|plan_json|reader_cms|reader_json|ready_json|runtime_spec_json' -or
     [string]$row.mode -cne $order[$offset+$i]){throw 'V3_CHAIN_PHASE_ORDER_OR_FIELDS_HOLD'}
  foreach($name in @('approval_cms','approval_json','plan_json','reader_cms','reader_json','ready_json','runtime_spec_json')){
   $value=$row.$name
   if($name -ceq 'runtime_spec_json' -and $row.mode -cin @('PaperSameSeriesStop','PaperSameSeriesRebind')){
    if($null -ne $value -and $value -cne ''){throw 'V3_CHAIN_UNUSED_SPEC_HOLD'}
    continue
   }
   if($value -isnot [string] -or -not $value.StartsWith('C:\Users\ADMIN\Trading\',[StringComparison]::OrdinalIgnoreCase) -or
      $value -cne [IO.Path]::GetFullPath($value) -or $value.IndexOf(':',2) -ge 0 -or
      $value.IndexOfAny([char[]]@('*','?','"')) -ge 0){throw 'V3_CHAIN_LOCAL_PATH_HOLD'}
  }
  $paths=@($row.approval_cms,$row.approval_json,$row.plan_json,$row.reader_cms,$row.reader_json,$row.ready_json)
  if($row.runtime_spec_json){$paths+= $row.runtime_spec_json}
  if(@($paths|Sort-Object -Unique).Count -ne $paths.Count){throw 'V3_CHAIN_INPUT_ALIAS_HOLD'}
 }
 if(@($rows.ready_json|Sort-Object -Unique).Count -ne $rows.Count){throw 'V3_CHAIN_READY_ALIAS_HOLD'}
 return $rows
}
function Invoke-V3PaperSignedPhaseChain {
 param($Plan,[string]$Commit,[string]$Root,[string]$Admission,[string]$AdmissionSha,
  [Security.SecureString]$Password,[string]$Ca,[int]$WaitSeconds,$Coordinator=$null)
 $rows=@(Get-V3PaperSignedChainPhases $Plan $Commit)
 $scopes=@{PaperSameSeriesStop='V3_PAPER_SAME_SERIES_STOP';PaperSameSeriesRebind='V3_PAPER_SAME_SERIES_REBIND';
  PaperSameSeriesPrepareStart='V3_PAPER_SAME_SERIES_PREPARE_START';PaperActivate='V3_PAPER_ACTIVATE'}
 $kinds=@{PaperSameSeriesStop='V3_SAME_SERIES_STOP_RETURNED';
  PaperSameSeriesRebind='V3_SAME_SERIES_CAS_RETURNED_INDEPENDENT_READER_REQUIRED';
  PaperSameSeriesPrepareStart='V3_SAME_SERIES_DISABLED_START_PREPARED_V1';
  PaperActivate='V3_PAPER_ORIGINALHOST_RUNTIME_READBACK_V1'}
 $completed=@();$timings=@()
 foreach($row in $rows){
  $phase=[string]$row.mode
  $phaseClock=[Diagnostics.Stopwatch]::StartNew()
  Write-Host ('MINIPC '+$phase+': warte auf gepruefte Phaseneingaben')
  $leases=@()
  try{
   # Native execution can force-reload the shared module into its own scope.
   # Restore the original reviewed exports locally before reading next input.
   $modulePath=Join-Path $Root 'tools/v3-one-time-release-authorization.psm1'
   $module=@(Microsoft.PowerShell.Core\Import-Module -Name $modulePath -Force -Scope Local -PassThru -ErrorAction Stop |
    Where-Object {$_.Path -ieq [IO.Path]::GetFullPath($modulePath)})
   if($module.Count -ne 1){throw 'V3_CHAIN_AUTHORIZATION_MODULE_HOLD'}
   $readBytes=$module[0].ExportedCommands['Read-V3ReleaseLocalBytes']
   $readJson=$module[0].ExportedCommands['Read-V3ReleaseJson']
   if($null -eq $readBytes -or $null -eq $readJson){throw 'V3_CHAIN_AUTHORIZATION_EXPORT_HOLD'}
   if($null -ne $Coordinator){
    Receive-V3RoutinePhase $Coordinator $row
   }else{
    # A standalone chain may still depend on a separate local producer.
    $timer=[Diagnostics.Stopwatch]::StartNew()
    while(-not [IO.File]::Exists([string]$row.ready_json)){
     if($timer.Elapsed.TotalSeconds -ge $WaitSeconds){throw 'V3_CHAIN_INPUT_NOT_READY'}
     Start-Sleep -Milliseconds 500
    }
   }
   $ready=& $readJson -ObjectScopedKeys (& $readBytes $row.ready_json 16384)
   if([string]$ready.release_id -cne [string]$Plan.release_id){throw 'V3_CHAIN_READY_RELEASE_HOLD'}
   # Retain exact input files through native dispatch. The existing
   # native operator still independently verifies CMS, inventory, reader,
   # freshness, plan and latches; this coordination pin grants no rights.
   $inputs=@($row.approval_json,$row.approval_cms,$row.reader_json,$row.reader_cms,$row.plan_json)
   if($row.runtime_spec_json){$inputs+=$row.runtime_spec_json}
   foreach($file in $inputs){
    $null=& $readBytes $file
    $leases+= [IO.File]::Open($file,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
   }
   $header=& $readJson (& $readBytes $row.approval_json)
   if([string]$header.release_id -cne [string]$Plan.release_id -or
      [string]$header.release_commit -cne $Commit -or
      [string]$header.scope -cne $scopes[$phase]){throw 'V3_CHAIN_APPROVAL_IDENTITY_HOLD'}
   $phasePlan=& $readJson -ObjectScopedKeys (& $readBytes $row.plan_json)
   if([string]$phasePlan.series_id -cne [string]$Plan.series_id -or
      [string]$phasePlan.repo_sha -cne $Commit){throw 'V3_CHAIN_PHASE_PLAN_IDENTITY_HOLD'}
   $params=@{Mode=$phase;PackageRoot=$Root;ExpectedReleaseCommit=$Commit;
    AuthorityAdmissionJson=$Admission;ExpectedAuthorityAdmissionSha256=$AdmissionSha;
    PaperPlanJson=[string]$row.plan_json;RuntimeSpecJson=[string]$row.runtime_spec_json;
    ApprovalJson=[string]$row.approval_json;ApprovalCms=[string]$row.approval_cms;
    HostReceiptJson=[string]$row.reader_json;HostReceiptCms=[string]$row.reader_cms;
    PostgresPassword=$Password;CaFile=$Ca}
   Write-Host ('V3_CHAIN_DISPATCH '+$phase)
   $nativeClock=[Diagnostics.Stopwatch]::StartNew()
   $wire=@(Invoke-V3OneTimePaperRelease @params)
   if($wire.Count -ne 1 -or [string]$wire[0].kind -cne $kinds[$phase]){throw 'V3_CHAIN_NATIVE_RESULT_HOLD'}
   $result=$wire[0]
   if($phase -ceq 'PaperActivate'){
    if([string]$result.release_commit -cne $Commit -or [string]$result.series_id -cne [string]$Plan.series_id -or
       [int]$result.writer_pid -le 0){throw 'V3_CHAIN_HEALTH_BINDING_HOLD'}
   }elseif($result.writer_started -ne $false){throw 'V3_CHAIN_UNEXPECTED_WRITER_HOLD'}
   if($phase -ceq 'PaperSameSeriesStop' -and $result.cloud_cas_performed -ne $false){throw 'V3_CHAIN_STOP_RESULT_HOLD'}
   if($phase -ceq 'PaperSameSeriesRebind' -and $result.retry_authorized -ne $false){throw 'V3_CHAIN_REBIND_RESULT_HOLD'}
   if($null -ne $Coordinator){Publish-V3RoutineOriginalReceipt $Coordinator $phase $result}
   $completed+= $phase
   $timings+= [pscustomobject]@{phase=$phase;native_seconds=[math]::Round($nativeClock.Elapsed.TotalSeconds,1);total_seconds=[math]::Round($phaseClock.Elapsed.TotalSeconds,1)}
   Write-Host ('V3_CHAIN_RETURNED '+$phase+' / native '+[math]::Round($nativeClock.Elapsed.TotalSeconds,1)+' s / phase total '+[math]::Round($phaseClock.Elapsed.TotalSeconds,1)+' s')
  }catch{
   # A dispatched operation may already have effects. Do not retry,
   # delete a latch, restore or infer that the writer is absent.
   if($_.Exception.Message -cin @('V3_ROUTINE_HANDOFF_TIMEOUT_NO_REPLAY','V3_ROUTINE_STOP_TIMEOUT_NO_FORCED_TERMINATION')){throw}
   throw ('V3_CHAIN_HOLD_NO_RETRY '+$phase+': '+$_.Exception.Message)
  }finally{foreach($lease in $leases){$lease.Dispose()}}
 }
 $operation=$null
 if($null -ne $Coordinator){$operation=Publish-V3RoutineOperationObservation $Coordinator $result $timings}
 return [pscustomobject]@{kind='V3_PAPER_SIGNED_PHASE_CHAIN_RETURNED_V1';release_id=$Plan.release_id;
  release_commit=$Commit;series_id=$Plan.series_id;completed_phases=$completed;
  native_start_readback=$result;phase_timings=$timings;operation_observation=$operation;retry_authorized=$false;paper_operational_claimed=$false}
}

# Routine re-start of a previously healthy or exactly protected-deferred,
# cleanly exited, still enabled
# exact signed runtime. This is not initial activation or failed cutover
# recovery. The existing native launcher revalidates current authorization,
# host and Cloud before permitting any Paper work.
function Get-V3PaperRoutineTaskInputs($Task,[string]$Root,[ValidateSet('Ready','Running','Disabled')][string]$RequiredState='Ready') {
 if([string]$Task.TaskName -cne 'CryptoMiniPC-V3PaperSingleWriter' -or
    [string]$Task.TaskPath -cne '\' -or [string]$Task.State -cne $RequiredState -or
    $Task.Settings.Enabled -ne ($RequiredState -cne 'Disabled') -or @($Task.Actions).Count -ne 1 -or
    [string]$Task.Principal.UserId -notin @('SYSTEM','NT AUTHORITY\SYSTEM','S-1-5-18') -or
    [string]$Task.Settings.MultipleInstances -cne 'IgnoreNew' -or
    $Task.Settings.RestartCount -ne 0 -or [string]$Task.Settings.ExecutionTimeLimit -cne 'PT0S'){
  throw 'V3_ROUTINE_ENABLED_IDLE_TASK_REQUIRED'
 }
 $action=$Task.Actions[0]
 if([string]$action.Execute -ine 'C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe' -or
    [string]$action.WorkingDirectory -cne $Root){throw 'V3_ROUTINE_NATIVE_ACTION_HOLD'}
 $prefix=Get-V3PaperNativeActionPrefix $Root
 $keys=@('runtime-spec','approval-json','approval-cms','admission-json','admission-sha256','expected-source-sha','host-receipt','host-cms')
 $pattern='\A'+[regex]::Escape($prefix)
 foreach($key in $keys){$pattern+=' --'+[regex]::Escape($key)+' "([^"\r\n]+)"'}
 $match=[regex]::Match([string]$action.Arguments,$pattern+'\z')
 if(-not $match.Success){throw 'V3_ROUTINE_NATIVE_ARGUMENTS_HOLD'}
 $out=@{}
 for($i=0;$i -lt $keys.Count;$i++){
  $key=$keys[$i];$value=$match.Groups[$i+1].Value
  if($key -eq 'expected-source-sha'){
   if($value -cnotmatch '^[a-f0-9]{40}$'){throw 'V3_ROUTINE_SOURCE_PIN_HOLD'}
  }elseif($key -eq 'admission-sha256'){
   if($value -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_ADMISSION_PIN_HOLD'}
  }elseif(-not $value.StartsWith('C:\Users\ADMIN\Trading\',[StringComparison]::OrdinalIgnoreCase) -or
          $value -cne [IO.Path]::GetFullPath($value) -or $value.IndexOf(':',2) -ge 0 -or
          $value.IndexOfAny([char[]]@('*','?','"')) -ge 0){
   throw 'V3_ROUTINE_LOCAL_PATH_HOLD'
  }
  $out[$key]=$value
 }
 return $out
}
# Classification of a terminal read-only failure is not runtime authority.
# Original package, CMS, source, task, process, fence and aftercare checks remain.
function Get-V3PaperRoutineRecoveredReadFailure($Heartbeat,[byte[]]$HeartbeatRaw,[byte[]]$ErrorRaw,[datetimeoffset]$Now) {
 if(-not $HeartbeatRaw -or -not $ErrorRaw){throw 'V3_ROUTINE_UNEXPLAINED_EXIT_HOLD'}
 $e=Read-V3ReleaseJson -ObjectScopedKeys $ErrorRaw
 $h=Read-V3ReleaseJson -ObjectScopedKeys $HeartbeatRaw
 $failure=$h.failure_detail
 $native=$e.native
 $checked=[datetimeoffset]::Parse([string]$h.checked_at_utc)
 $errorAt=[datetimeoffset]::Parse([string]$e.checked_at_utc)
 if([string]$h.status -cne 'HOLD' -or [int]$h.operating_level -ne 4 -or
    [string]$e.kind -cne 'V3_ORIGINALHOST_LOCAL_ERROR_V2' -or
    [string]$e.terminal_heartbeat_sha256 -cne (Get-V3ReleaseSha256 $HeartbeatRaw) -or
    [string]$h.checked_at_utc -cne [string]$Heartbeat.checked_at_utc -or
    [int]$e.pid -ne [int]$h.pid -or [int]$h.pid -le 0 -or
    $null -ne $e.retry_at_utc -or $errorAt -lt $checked -or $errorAt -gt $Now -or
    ($errorAt-$checked).TotalSeconds -gt 30 -or
    [string]$h.failure_site.file -cne 'v3_paper_minipc_native_launcher_v1.py' -or
    ([string]$h.failure_site.function -cne 'authenticated_originalhost_release_provider' -and
     -not ([string]$h.failure_site.function -ceq 'read_originalhost_readonly' -and
           [string]$failure.category -ceq 'POWERSHELL_TIMEOUT')) -or
    [string]$e.phase -cnotmatch '^[A-Z0-9_]{1,80}$' -or
    [string]$h.cycle_status -cne ('HOLD_'+[string]$e.phase+'_VALUEERROR') -or
    [string]$failure.kind -cne 'ORIGINALHOST_READBACK_FAILURE_V1' -or
    ($failure|ConvertTo-Json -Compress -Depth 8) -cne ($e.failure|ConvertTo-Json -Compress -Depth 8)){
  throw 'V3_ROUTINE_RECOVERY_TERMINAL_BINDING_HOLD'
 }
 foreach($key in @('series_id','release_repo_sha','runtime_bundle_sha256','strategy_sha256','runtime_approval_sha256')){
  if([string]$e.$key -cne [string]$h.$key -or [string]$h.$key -cne [string]$Heartbeat.$key){throw 'V3_ROUTINE_RECOVERY_IDENTITY_HOLD'}
 }
 if($e.paper_only -isnot [bool] -or -not $e.paper_only -or
    $e.orders -isnot [bool] -or $e.orders -or
    $e.real_money_actions -isnot [bool] -or $e.real_money_actions){throw 'V3_ROUTINE_RECOVERY_SCOPE_HOLD'}
 $fields=@($native.PSObject.Properties|ForEach-Object {$_.Name})
 if(@($fields|Where-Object {$_ -cnotin @('native_error','owner_http_failure','native_guard_failure','aftercare_diagnostic')}).Count){throw 'V3_ROUTINE_RECOVERY_NATIVE_SCHEMA_HOLD'}
 if([string]$failure.category -ceq 'POWERSHELL_TIMEOUT' -and $fields.Count -eq 0 -and
    @($failure.PSObject.Properties).Count -eq 2){return 'READBACK_TIMEOUT'}
 if([string]$failure.category -ceq 'POWERSHELL_REPORTED_FIXED_CODE' -and
    [string]$failure.reported_code -ceq 'V3_PAPER_ACTUAL_NATIVE_TASK_PROCESS_SOURCE_HOLD' -and
    $failure.returncode -eq 1 -and 'native_guard_failure' -cin $fields -and
    'owner_http_failure' -cnotin $fields){
  $g=$native.native_guard_failure
  if([string]$g.inventory_status -ceq 'COMPLETE'){
   if((@($g.failed_checks)-join '|') -ceq 'PARENT_PROCESS|SYSTEM_TOKEN' -and
      [string]$g.read_failure -cin @('CIM_TIMEOUT','CIM_RPC_BUSY') -and
      'aftercare_diagnostic' -cnotin $fields){return 'NATIVE_READ_UNAVAILABLE'}
   if((@($g.failed_checks)-join '|') -ceq 'AFTERCARE_READY' -and
      $null -eq $g.read_failure -and 'aftercare_diagnostic' -cin $fields){
    $d=$native.aftercare_diagnostic
    $states=@([string]$d.lifecycle,[string]$d.cloudsync)
    if(@($d.PSObject.Properties).Count -eq 2 -and
       @($states|Where-Object {$_ -cnotin @('READY','RESTART_WAIT','RESTART_EVIDENCE_EXPIRED')}).Count -eq 0 -and
       @($states|Where-Object {$_ -cin @('RESTART_WAIT','RESTART_EVIDENCE_EXPIRED')}).Count -gt 0){return 'AFTERCARE_RESTART'}
    # A historical heartbeat failure is not evidence of present authority.
    # Only the existing terminal-byte binding and the FULL current READY
    # recheck below permit one recovery attempt, with the original signed runtime.
    if(@($d.PSObject.Properties).Count -eq 2 -and
       @($states|Where-Object {$_ -cnotin @('READY','HEARTBEAT_HOLD','HEARTBEAT_WAIT','RESTART_WAIT','RESTART_EVIDENCE_EXPIRED')}).Count -eq 0 -and
       @($states|Where-Object {$_ -cin @('HEARTBEAT_HOLD','HEARTBEAT_WAIT')}).Count -gt 0){return 'AFTERCARE_HEARTBEAT_RECOVERED'}
   }
  }
 }
 if([string]$failure.category -ceq 'POWERSHELL_UNCLASSIFIED_ERROR' -and
    $failure.returncode -eq 1 -and 'owner_http_failure' -cin $fields -and
    'native_guard_failure' -cnotin $fields -and 'aftercare_diagnostic' -cnotin $fields){
  $http=$native.owner_http_failure
  $status=$http.status
  $web=[string]$http.web_status
  if(($web -ceq 'ProtocolError' -and ($status -in @(429,500,502,503,504) -or
       ($status -eq 403 -and $null -ne $http.remaining -and $http.remaining -eq 0))) -or
     ($null -eq $status -and $web -cin @('NameResolutionFailure','ConnectFailure','ReceiveFailure','SendFailure',
       'ConnectionClosed','KeepAliveFailure','Timeout','ProxyNameResolutionFailure'))){return 'OWNER_READ_UNAVAILABLE'}
 }
 throw 'V3_ROUTINE_UNEXPLAINED_EXIT_HOLD'
}
function Assert-V3PaperRoutinePriorHealth($Heartbeat,$TaskInfo,$Context,[datetimeoffset]$Now,[byte[]]$HeartbeatRaw,[byte[]]$ErrorRaw) {
 $plan=$Context.plan;$auth=$Context.authorization
 # Clean exit or an exact terminal read-only failure of this signed runtime.
 if($null -eq $TaskInfo -or $null -eq $TaskInfo.LastTaskResult -or
    ($TaskInfo.LastTaskResult -notin @(0,1) -and -not (Test-V3PaperCleanStopResult $TaskInfo $Heartbeat)) -or $null -eq $TaskInfo.LastRunTime){
  throw 'V3_ROUTINE_UNEXPLAINED_EXIT_HOLD'
 }
 $recovery=$null
 if($TaskInfo.LastTaskResult -eq 1){
  if(-not $HeartbeatRaw -or -not $ErrorRaw){throw 'V3_ROUTINE_UNEXPLAINED_EXIT_HOLD'}
  $recovery=Get-V3PaperRoutineRecoveredReadFailure $Heartbeat $HeartbeatRaw $ErrorRaw $Now
 }
 $last=[datetimeoffset]$TaskInfo.LastRunTime
 $at=[datetimeoffset]::Parse([string]$Heartbeat.checked_at_utc,[Globalization.CultureInfo]::InvariantCulture)
 if($last -lt $auth.not_before -or $at -lt $last -or $at -gt $Now -or
    (-not $recovery -and -not (Test-V3PaperActiveHeartbeatState $Heartbeat) -and
     -not (Test-V3PaperCleanStopResult $TaskInfo $Heartbeat)) -or
    -not (Test-V3PaperHeartbeatBinding $Heartbeat $plan $Context.commit $auth.approval_sha256 $null)){
  throw 'V3_ROUTINE_PRIOR_HEALTH_IDENTITY_HOLD'
 }
 return $recovery
}
# Exit code and exception labels are diagnostic only. The caller has
# independently bound the signed idle task, Cloud fence and operating intent.
function Get-V3PaperAutomaticExitClass($Heartbeat,$Info,$Context,[datetimeoffset]$Now,[byte[]]$HeartbeatRaw,[byte[]]$ErrorRaw) {
 if($null -eq $Info -or $null -eq $Info.LastRunTime -or $null -eq $Info.LastTaskResult){
  throw 'V3_AUTO_RESTART_EXIT_IDENTITY_HOLD'
 }
 $last=[datetimeoffset]$Info.LastRunTime
 if($last -lt $Context.authorization.not_before -or ($Now-$last).TotalSeconds -lt 180){
  throw 'V3_AUTO_RESTART_EXIT_TIME_HOLD'
 }
 if($null -eq $Heartbeat){
  # Missing heartbeat can be a crash before startup publication. With no
  # heartbeat, a zero result cannot distinguish a completed STOP.
  if($Info.LastTaskResult -eq 0){throw 'V3_AUTO_RESTART_STOP_INTENT_UNCLEAR'}
  return 'UNEXPECTED_NATIVE_PROCESS_EXIT_WITHOUT_HEARTBEAT'
 }
 if([string]$Heartbeat.status -ceq 'STOPPED_BY_OPERATOR' -or
    -not (Test-V3PaperHeartbeatBinding $Heartbeat $Context.plan $Context.commit $Context.authorization.approval_sha256 $null)){
  throw 'V3_AUTO_RESTART_EXIT_IDENTITY_HOLD'
 }
 $at=[datetimeoffset]$Heartbeat.checked_at_utc
 if($at -gt $Now -or ($Now-$at).TotalSeconds -lt 180){
  throw 'V3_AUTO_RESTART_EXIT_TIME_HOLD'
 }
 return 'UNEXPECTED_NATIVE_PROCESS_EXIT'
}
function Test-V3PaperAutomaticStopPending([string]$State,$Context){
 # A STOP for this exact authorized runtime remains binding even if the
 # task exited before a new heartbeat. Other valid runtimes are historical.
 foreach($file in @(Get-ChildItem -LiteralPath $State -Filter 'v3-paper-routine-stop-*.json' -File -ErrorAction Stop)){
  try{
   $record=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $file.FullName 65536)
   if([string]$record.kind -cne 'V3_PAPER_ROUTINE_STOP_REQUEST_V1' -or
      [string]$record.runtime_approval_sha256 -cnotmatch '^[a-f0-9]{64}$'){return $true}
   if([string]$record.runtime_approval_sha256 -ceq $Context.authorization.approval_sha256){return $true}
  }catch{return $true}
 }
 return $false
}
# The explicit start/stop operator already verifies the signed task, fence,
# runtime and process absence. A pending request for its last instance is
# retained as evidence, not as a fabricated clean terminal heartbeat.
function Get-V3PaperIdleRecoveryStopRequest([string]$State,$Context,$Info){
 $requests=@()
 foreach($file in @(Get-ChildItem -LiteralPath $State -Filter 'v3-paper-routine-stop-*.json' -File -ErrorAction Stop)){
  $raw=Read-V3ReleaseLocalBytes $file.FullName 16384
  $r=Read-V3ReleaseJson -ObjectScopedKeys $raw
  if([string]$r.kind -cne 'V3_PAPER_ROUTINE_STOP_REQUEST_V1' -or
     [string]$r.runtime_approval_sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_STOP_REQUEST_IDENTITY_HOLD'}
  if([string]$r.runtime_approval_sha256 -cne $Context.authorization.approval_sha256){continue}
  $at=[datetimeoffset]$r.requested_at_utc
  if([string]$r.series_id -cne [string]$Context.plan.series_id -or [string]$r.release_commit -cne $Context.commit -or
     $r.pid -le 0 -or $file.Name -cne ('v3-paper-routine-stop-'+[int]$r.pid+'.json') -or
     $at -lt [datetimeoffset]$Info.LastRunTime -or ([datetimeoffset]::UtcNow-$at).TotalSeconds -lt 125){
   throw 'V3_ROUTINE_STOP_REQUEST_IDENTITY_HOLD'
  }
  $requests+=@([pscustomobject]@{path=$file.FullName;sha=(Get-V3ReleaseSha256 $raw)})
 }
 if($requests.Count -gt 1){throw 'V3_ROUTINE_STOP_REQUEST_IDENTITY_HOLD'}
 if($requests.Count -eq 1){return $requests[0]}
}
# Prefer the existing completion record. Its absence alone must not block
# an already operated, exactly bound runtime with completed authority and ACK cycles.
function Assert-V3PaperAutomaticTransitionComplete($Current,$Observation,[string]$ReleaseId,[string]$Commit,[string]$ApprovalSha,[string]$Series,[bool]$StopPending,[bool]$RollbackPending,$Context=$null,$Heartbeat=$null,[datetimeoffset]$Now=[datetimeoffset]::UtcNow) {
 if($StopPending -or $RollbackPending -or $null -eq $Current -or
    [string]$Current.release_id -cne $ReleaseId -or [string]$Current.release_commit -cne $Commit -or
    [string]$Current.request_leaf -cne 'PaperActivate.request.json'){
  throw 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 }
 if($null -eq $Observation){
  if($null -ne $Context -and $null -ne $Heartbeat -and
     (Test-V3PaperHeartbeatBinding $Heartbeat $Context.plan $Commit $ApprovalSha $null) -and
     ([string]$Heartbeat.status -ceq 'HEALTHY' -or [string]$Heartbeat.status -clike 'DEGRADED_*') -and
     $Heartbeat.PSObject.Properties['work_progress'] -and $null -ne $Heartbeat.work_progress -and
     $Heartbeat.work_progress.PSObject.Properties['authorized_cycle_completed_at_utc'] -and
     $Heartbeat.work_progress.PSObject.Properties['ack_cycle_completed_at_utc'] -and
     $null -ne $Heartbeat.work_progress.authorized_cycle_completed_at_utc -and
     $null -ne $Heartbeat.work_progress.ack_cycle_completed_at_utc){
   $at=[datetimeoffset]$Heartbeat.checked_at_utc
   $authorized=[datetimeoffset]$Heartbeat.work_progress.authorized_cycle_completed_at_utc
   $ack=[datetimeoffset]$Heartbeat.work_progress.ack_cycle_completed_at_utc
   if($at -le $Now -and $authorized -ge $Context.authorization.not_before -and $authorized -le $at -and
      $ack -ge $Context.authorization.not_before -and $ack -le $at){return}
  }
  throw 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 }
 if([string]$Observation.kind -cne 'V3_ROUTINE_ORIGINALHOST_OPERATION_OBSERVATION_V1' -or
    [string]$Observation.release_id -cne $ReleaseId -or [string]$Observation.release_commit -cne $Commit -or
    [string]$Observation.series_id -cne $Series -or
    [string]$Observation.status -cne 'NATIVE_START_AND_CURRENT_HEARTBEAT_OBSERVED' -or
    [string]$Observation.native_start_readback.runtime_approval_sha256 -cne $ApprovalSha){
  throw 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
 }
}
function Invoke-V3PaperRoutineRestart([string]$Root,[string]$ExpectedCommit,[switch]$Stop,[switch]$InstalledOperator,[switch]$Automatic) {
 if($Automatic){
  if($Stop -or -not $InstalledOperator -or $env:OS -cne 'Windows_NT' -or $env:COMPUTERNAME -cne 'MINI-PC' -or
     $env:GITHUB_ACTIONS -eq 'true' -or [Security.Principal.WindowsIdentity]::GetCurrent().User.Value -cne 'S-1-5-18'){
   throw 'V3_AUTO_RESTART_ORIGINAL_SYSTEM_REQUIRED'
  }
 }else{Assert-V3OriginalInteractiveOwner}
 $mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
 $held=$false;$leases=$null;$attempted=$false
 try{
  try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{$held=$true;throw 'V3_ROUTINE_ABANDONED_OPERATOR_HOLD'}
  if(-not $held){throw 'V3_ROUTINE_CONCURRENT_OPERATOR_HOLD'}
  $task=Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -ErrorAction Stop
  $requiredState=if(($Stop -or $Automatic) -and $task.State -ceq 'Running'){'Running'}else{'Ready'}
  $inputs=Get-V3PaperRoutineTaskInputs $task $Root $requiredState
  $commit=$inputs['expected-source-sha']
  if($ExpectedCommit -and $ExpectedCommit -cne $commit){throw 'V3_ROUTINE_EXPECTED_SOURCE_HOLD'}
  $hostMode=if($Automatic){'PaperRuntimeBootstrap'}else{'PaperSameSeriesRebind'}
  Assert-V3PaperOriginalHost $hostMode $Root $commit
  if(-not $InstalledOperator -and [IO.Path]::GetFullPath($PSScriptRoot) -cne (Join-Path $Root 'tools')){throw 'V3_ROUTINE_OPERATOR_PACKAGE_HOLD'}
  $inventory=Get-V3PaperReleaseInventory $Root
  if(-not $inventory.ContainsKey('tools/v3-one-time-paper-same-series.ps1')){throw 'V3_ROUTINE_SIGNED_ARTIFACTS_REQUIRED'}
  $leases=Open-V3ReleasePackageReadLease $Root $inventory
  $admissionBytes=Read-V3ReleaseLocalBytes $inputs['admission-json']
  if($Stop){
   # Local stop reduces effects only. The signed package, active task and
   # authenticated runtime heartbeat must agree. No new owner acquisition.
   if((Get-V3ReleaseSha256 $admissionBytes) -cne $inputs['admission-sha256']){throw 'V3_ROUTINE_STOP_ADMISSION_HASH_HOLD'}
   $admission=Read-V3ReleaseJson $admissionBytes
   $pin=[string]$admission.certificate_sha256
   if($pin -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_STOP_ADMISSION_PIN_HOLD'}
  }else{
   $pin=Assert-V3ReleaseAuthorityAdmission $admissionBytes $inputs['admission-sha256'] $commit -AllowPaperRoutineAdmission
  }
  $auth=Assert-V3OneTimeReleaseAuthorization -Payload (Read-V3ReleaseLocalBytes $inputs['approval-json']) -Cms (Read-V3ReleaseLocalBytes $inputs['approval-cms'] 32768) -ReviewedAuthorityCertificateSha256 $pin -Scope 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -ExpectedReleaseCommit $commit -ExpectedArtifacts $inventory
  Assert-V3PaperRoutineAdmissionCmsBinding (Read-V3ReleaseJson $admissionBytes) $auth ([string]$inputs['admission-sha256'])
  $b=$auth.claims.bindings
  if($null -ne $auth.expires_at -or [string]$b.reader_certificate_sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_UNBOUNDED_AUTHORITY_REQUIRED'}
  $spec=Read-V3PaperPinnedJson $inputs['runtime-spec'] $b.runtime_spec_sha256
  $plan=Read-V3PaperPinnedJson $spec.paper_plan $b.plan_sha256
  Assert-V3PaperRuntimeSpec $spec $plan
  if([string]$spec.kind -cne 'V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1' -or
     [string]$plan.kind -cne 'V3_ONE_TIME_PAPER_RELEASE_PLAN_V1' -or
     [string]$plan.repo_sha -cne $commit){throw 'V3_ROUTINE_RUNTIME_IDENTITY_HOLD'}
  $ctx=[pscustomobject]@{authorization=$auth;commit=$commit;plan=$plan;fence=(Get-V3PaperFencePath)}
  # Resolve the Paper helpers and their native module from the leased package.
  Import-Module (Join-Path $Root 'tools/v3-one-time-originalhost-release.psm1') -Scope Local -Force
  Import-Module (Join-Path $Root 'tools/v3-one-time-release-authorization.psm1') -Scope Local
  . (Join-Path $Root 'tools/v3-one-time-paper-release.ps1')
  $receipt=Read-V3PaperIndependentReceipt $ctx $inputs['host-receipt'] $inputs['host-cms'] $b.host_receipt_sha256
  $null=Get-V3PaperRepeatedStart $ctx $spec $receipt
  $activation=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes ((Get-V3PaperStateBase $auth.claims.release_id)+'.activate.attempted.json'))
  if([string]$activation.runtime_approval_sha256 -cne $auth.approval_sha256 -or
     [string]$activation.post_cas_receipt_sha256 -cne [string]$b.host_receipt_sha256){throw 'V3_ROUTINE_ORIGINAL_ACTIVATION_BINDING_HOLD'}
  $action=$task.Actions[0]
  $actionHash=Get-V3PaperTaskActionSha256 $action
  if($actionHash -cne [string]$b.start_authority.native_task_action_sha256 -or
     [string]$b.start_authority.native_task_launcher_file_sha256 -cne $inventory['paper_evaluator/v3_paper_minipc_native_launcher_v1.py'] -or
     [string]$action.Arguments -cne (Get-V3PaperNativeActionArguments $plan $Root $inputs['runtime-spec'] $inputs['admission-sha256'] $commit)){
   throw 'V3_ROUTINE_SIGNED_ACTION_HOLD'
  }
  . (Join-Path $Root 'tools/v3-one-time-paper-same-series.ps1')
  Assert-V3PaperTaskPins $plan -AllowDisabledIntake -AllowRunningWriter
  Assert-V3PaperProcesses $plan -Absent
  Assert-V3PaperNoCompetingTasks
  $fence=Assert-V3PaperFence $ctx @('CLOUD_COMMITTED')
  if([string]$fence.successor_task_name -cne 'CryptoMiniPC-V3PaperSingleWriter'){throw 'V3_ROUTINE_FENCE_TASK_HOLD'}
  foreach($name in @('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')){
   if([string](Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction Stop).State -cne 'Disabled'){throw 'V3_ROUTINE_OLD_INTAKE_HOLD'}
  }
  $state=Split-Path $ctx.fence -Parent
  $heartbeatPath=Join-Path $state 'v3-paper-single-writer-heartbeat.json'
  $errorPath=Join-Path $state 'v3-paper-originalhost-readback-error.json'
  $heartbeatRaw=$null;$heartbeat=$null
  if(-not $Automatic -or (Test-Path -LiteralPath $heartbeatPath -ErrorAction Stop)){
   $heartbeatRaw=Read-V3ReleaseLocalBytes $heartbeatPath
   try{$heartbeat=Read-V3ReleaseJson -ObjectScopedKeys $heartbeatRaw}
   catch{if(-not $Automatic){throw};$heartbeat=$null}
  }
  $info=Get-ScheduledTaskInfo -TaskName $task.TaskName -TaskPath '\' -ErrorAction Stop
  $idleStop=$null
  if(-not $Automatic -and $task.State -ceq 'Ready' -and @(Get-V3PaperNativeWriterProcesses).Count -eq 0){
   $idleStop=Get-V3PaperIdleRecoveryStopRequest $state $ctx $info
  }
  if($Stop){
   Assert-V3PaperDeadline $ctx
   if($idleStop){
    return @{kind='V3_PAPER_ROUTINE_STOP_READBACK_V1';release_commit=$commit;series_id=$plan.series_id;
     status='RECOVERY_STOP_PROCESS_ABSENT';journal_ack_drained=$false;stop_request_sha256=$idleStop.sha;
     new_personal_signature=$false;cloud_rebind_performed=$false}
   }
   return Invoke-V3PaperControlledStop $task $info $heartbeat $plan $auth.approval_sha256 $state $null $null $ctx
  }
  $errorRaw=$null
  if($info.LastTaskResult -eq 1 -and -not $Automatic){$errorRaw=Read-V3ReleaseLocalBytes $errorPath}
  if($Automatic){
   $current=Get-V3RoutineCurrentSelection $state
   $local=Join-Path (Split-Path $state -Parent) ('Staging\V3Routine-'+[string]$auth.claims.release_id)
   $observationPath=Join-Path $local 'operation-observation.json'
   $observation=$null
   if(Test-Path -LiteralPath $observationPath -ErrorAction Stop){
    $observation=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $observationPath)
    if($null -eq $observation){throw 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'}
   }
   Assert-V3PaperAutomaticTransitionComplete $current $observation ([string]$auth.claims.release_id) $commit $auth.approval_sha256 ([string]$plan.series_id) `
    (Test-V3PaperAutomaticStopPending $state $ctx) `
    (Test-Path -LiteralPath ((Get-V3PaperStateBase $auth.claims.release_id)+'.rollback.attempted.json')) $ctx $heartbeat ([datetimeoffset]::UtcNow)
   if($requiredState -ceq 'Running' -or @(Get-V3PaperNativeWriterProcesses).Count){
    # An unverified bootstrap heartbeat is diagnostic only. The signed task
    # and package above independently bind the exact current runtime.
    if($null -ne $heartbeat -and [datetimeoffset]$heartbeat.checked_at_utc -ge [datetimeoffset]$info.LastRunTime -and
       -not (Test-V3PaperHeartbeatBinding $heartbeat $plan $commit $auth.approval_sha256 $null)){
     if([string]$heartbeat.status -cne 'STARTING_UNVERIFIED' -or
        -not $heartbeat.PSObject.Properties['authority_verified'] -or $heartbeat.authority_verified -ne $false -or
        [string]$heartbeat.series_id -cne [string]$plan.series_id -or
        [string]$heartbeat.release_repo_sha -cne $commit -or [string]$heartbeat.runtime_bundle_sha256 -cne [string]$plan.bundle_sha256 -or
        [string]$heartbeat.strategy_sha256 -cne [string]$plan.strategy_sha256 -or $heartbeat.paper_only -ne $true -or
        $heartbeat.orders -ne $false -or $heartbeat.real_money_actions -ne $false){throw 'V3_AUTO_STALL_HEARTBEAT_IDENTITY_HOLD'}
    }
    $stall=Get-V3PaperStallReason $heartbeat $info ([datetimeoffset]::UtcNow)
    if(-not $stall){throw 'V3_AUTO_STALL_PROGRESS_RECOVERED'}
    Stop-V3PaperStalledWriter $task $info $heartbeat $ctx $state $heartbeatRaw
    $stoppedInfo=Get-ScheduledTaskInfo -TaskName $task.TaskName -TaskPath '\' -ErrorAction Stop
    if($stoppedInfo.LastRunTime -ne $info.LastRunTime){throw 'V3_AUTO_STALL_TASK_INSTANCE_DRIFT'}
    $info=$stoppedInfo
    $recovery='STALLED_NATIVE_PROCESS_EXIT_'+$stall
   }else{
    $recovery=Get-V3PaperAutomaticExitClass $heartbeat $info $ctx ([datetimeoffset]::UtcNow) $heartbeatRaw $errorRaw
   }
  }elseif($idleStop){
   $selection=Get-V3RoutineCurrentSelection $state
   if($null -eq $selection -or [string]$selection.release_id -cne [string]$auth.claims.release_id -or
      [string]$selection.release_commit -cne $commit -or [string]$selection.request_leaf -cne 'PaperActivate.request.json' -or
      (Test-Path -LiteralPath ((Get-V3PaperStateBase $auth.claims.release_id)+'.rollback.attempted.json'))){
    throw 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'
   }
   $recovery='EXPLICIT_RECOVERY_STOP_RESTART'
  }else{
   $recovery=Assert-V3PaperRoutinePriorHealth $heartbeat $info $ctx ([datetimeoffset]::UtcNow) $heartbeatRaw $errorRaw
  }
  # Historical aftercare availability is checked by the authenticated
  # launcher before any dependent phase, not by a second readiness gate
  # on dispatch. The live task/process exclusivity and fence checks remain.
  # Reconfirm the exact enabled idle task and absence of native workers.
  $task=Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -ErrorAction Stop
  $null=Get-V3PaperRoutineTaskInputs $task $Root
  if((Get-V3PaperTaskActionSha256 $task.Actions[0]) -cne $actionHash -or @(Get-V3PaperNativeWriterProcesses).Count){throw 'V3_ROUTINE_WRITER_DRIFT_HOLD'}
  $null=Assert-V3PaperFence $ctx @('CLOUD_COMMITTED')
  Assert-V3PaperNoCompetingTasks
  Assert-V3PaperDeadline $ctx
  if($recovery){
   # Recheck the observations under the operator mutex before recording dispatch.
   $currentInfo=Get-ScheduledTaskInfo -TaskName $task.TaskName -TaskPath '\' -ErrorAction Stop
   if($currentInfo.LastRunTime -ne $info.LastRunTime -or $currentInfo.LastTaskResult -ne $info.LastTaskResult -or
      ($null -ne $heartbeatRaw -and (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $heartbeatPath)) -cne (Get-V3ReleaseSha256 $heartbeatRaw)) -or
      ($null -eq $heartbeatRaw -and (Test-Path -LiteralPath $heartbeatPath -ErrorAction Stop)) -or
      ($null -ne $errorRaw -and (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $errorPath)) -cne (Get-V3ReleaseSha256 $errorRaw))){
    throw 'V3_ROUTINE_RECOVERY_ORIGINAL_DRIFT_HOLD'
   }
   $attemptNumber=$null
   if(-not $Automatic){
    $failurePin=Get-V3ReleaseSha256 $heartbeatRaw
    $latch=(Get-V3PaperStateBase $auth.claims.release_id)+'.restart-'+$failurePin+'.attempted.json'
    Write-V3PaperReceipt $latch @{kind='V3_PAPER_RECOVERED_READ_RESTART_ATTEMPT_V1';release_commit=$commit;
     series_id=$plan.series_id;runtime_approval_sha256=$auth.approval_sha256;heartbeat_sha256=$failurePin;
     readback_error_sha256=$(if($null -ne $errorRaw){Get-V3ReleaseSha256 $errorRaw}else{$null});recovery_class=$recovery;automatic_attempt=$attemptNumber;
     observed_at_utc=[datetimeoffset]::UtcNow.ToString('o');real_money_actions=$false}
   }
  }
  if($Automatic -and (Test-V3PaperAutomaticStopPending $state $ctx)){throw 'V3_AUTO_RESTART_STOP_OR_TRANSITION_HOLD'}
  if($idleStop){
   $currentStop=Get-V3PaperIdleRecoveryStopRequest $state $ctx (Get-ScheduledTaskInfo -TaskName $task.TaskName -TaskPath '\' -ErrorAction Stop)
   if($null -eq $currentStop -or $currentStop.sha -cne $idleStop.sha -or $currentStop.path -cne $idleStop.path){throw 'V3_ROUTINE_STOP_REQUEST_IDENTITY_HOLD'}
   # Only this explicit start consumes the original intent; preserve bytes.
   [IO.File]::Move($idleStop.path,($idleStop.path+'.consumed-'+$idleStop.sha))
  }
  $started=[datetimeoffset]::UtcNow
  $attempted=$true
  Start-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -ErrorAction Stop
  if($Automatic){
   # The existing two-minute Supervisor observes subsequent native health.
   # Its dispatch is not release proof; the native launcher revalidates
   # current Cloud authority and all journal/parameter guards before work.
   return @{kind='V3_PAPER_AUTOMATIC_RESTART_DISPATCH_V1';release_commit=$commit;
    series_id=$plan.series_id;recovered_read_failure=$recovery;automatic_attempt=$attemptNumber;
    new_personal_signature=$false;cloud_rebind_performed=$false;paper_operational_claimed=$false}
  }
  $startObservation=[Diagnostics.Stopwatch]::StartNew()
  $observationSeconds=Get-V3PaperStartObservationSeconds
  do{
   # Identity is independent of functional health; the readback claims no full operation.
   $health=Get-V3PaperRepeatedHealth $ctx $auth $action $started
   if($null -ne $health){break}
   Start-Sleep -Seconds 2
  }while($startObservation.Elapsed.TotalSeconds -lt $observationSeconds)
  if($null -eq $health){
   # Final exact live identity before fail-closed cleanup.
   $health=Get-V3PaperRepeatedHealth $ctx $auth $action $started
  }
  if($null -eq $health){
   $current=Get-ScheduledTask -TaskName $task.TaskName -TaskPath '\' -ErrorAction Stop
   if(@($current.Actions).Count -eq 1 -and (Get-V3PaperTaskActionSha256 $current.Actions[0]) -ceq $actionHash -and
      [string]$current.State -ceq 'Running'){
    $attempted=$false
    return @{kind='V3_PAPER_ROUTINE_RESTART_READBACK_V1';release_commit=$commit;series_id=$plan.series_id;
     native_health=$null;status='DISPATCHED_AWAITING_NATIVE_HEALTH';recovered_read_failure=$recovery;
     new_personal_signature=$false;cloud_rebind_performed=$false;paper_operational_claimed=$false}
   }
   throw 'V3_ROUTINE_POST_START_HEALTH_HOLD'
  }
  try{Set-V3RoutineFixedEntry $Root $inventory ([string](Read-V3ReleaseJson $admissionBytes).manifest_sha256)}
  catch{Write-Warning 'V3_ENTRY_INSTALL_READBACK_PENDING_NO_REPLAY' -WarningAction Continue}
  return @{kind='V3_PAPER_ROUTINE_RESTART_READBACK_V1';release_commit=$commit;series_id=$plan.series_id;
   native_health=$health;recovered_read_failure=$recovery;new_personal_signature=$false;cloud_rebind_performed=$false;paper_operational_claimed=$false}
 }catch{
  if($attempted -and -not $Automatic){
   # Preserve HOLD and never re-enable or replay a failed start. Do not
   # operate on a task whose definition changed outside the existing mutex.
   $current=Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -ErrorAction Stop
   if(@($current.Actions).Count -ne 1 -or (Get-V3PaperTaskActionSha256 $current.Actions[0]) -cne $actionHash){throw 'V3_ROUTINE_POST_START_ACTION_DRIFT_HOLD'}
   Stop-V3SameSeriesFailedStart
  }
  throw
 }finally{
  if($null -ne $leases){foreach($lease in $leases){$lease.Dispose()}}
  if($held){$mutex.ReleaseMutex()}
  $mutex.Dispose()
 }
}

# Parameter-only approval uses the existing independent Notebook certificate.
# A local operator cannot mint an economic decision from the running lease.
# The same exact signed runtime bytes and original owner-admission reference
# are checked; a new release, Cloud rebind and Task start are not needed.
function Sign-V3PaperPositionParameterUpdate {
 param([byte[]]$Payload,[byte[]]$RuntimeApproval,[byte[]]$RuntimeCms,
  [byte[]]$AdmissionBytes,[string]$AdmissionSha,[string]$Commit,[byte[]]$ExistingEnvelope)
 if($env:OS -cne 'Windows_NT' -or $env:COMPUTERNAME -ieq 'MINI-PC' -or
    -not [Environment]::UserInteractive -or $env:GITHUB_ACTIONS -eq 'true'){
  throw 'V3_PARAMETER_INDEPENDENT_NOTEBOOK_REQUIRED'
 }
 if($Commit -cnotmatch '^[a-f0-9]{40}$' -or $AdmissionSha -cnotmatch '^[a-f0-9]{64}$'){
  throw 'V3_PARAMETER_NOTEBOOK_EXACT_INPUTS_REQUIRED'
 }
 $pin=Assert-V3ReleaseAuthorityAdmission $AdmissionBytes $AdmissionSha $Commit -AllowPaperRoutineAdmission
 $claims=Read-V3ReleaseJson $RuntimeApproval
 # The Notebook checks the already signed claims; it does not claim that a
 # copied local inventory independently proves the current Originalhost.
 # Mini-PC stage/authority/Task identity is verified again before staging.
 $inventory=@{}
 foreach($field in $claims.artifacts.PSObject.Properties){$inventory[$field.Name]=[string]$field.Value}
 $auth=Assert-V3OneTimeReleaseAuthorization -Payload $RuntimeApproval -Cms $RuntimeCms -ReviewedAuthorityCertificateSha256 $pin -Scope 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -ExpectedReleaseCommit $Commit -ExpectedArtifacts $inventory
 Assert-V3PaperRoutineAdmissionCmsBinding (Read-V3ReleaseJson $admissionBytes) $auth $AdmissionSha
 $start=$auth.claims.bindings.start_authority
 $assign=$start.successor_series_assignment
 if([string]$assign.repo_sha -cne $Commit -or
    [string]$assign.successor_series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$' -or
    [string]$assign.strategy_fingerprint_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    $start.paper_only -isnot [bool] -or -not $start.paper_only -or
    $start.real_money_actions -isnot [bool] -or $start.real_money_actions){
  throw 'V3_PARAMETER_NOTEBOOK_RUNTIME_AUTHORITY_HOLD'
 }
 $ctx=[pscustomobject]@{authorization=$auth;commit=$Commit;plan=[pscustomobject]@{
  series_id=[string]$assign.successor_series_id;strategy_sha256=[string]$assign.strategy_fingerprint_sha256}}
 $p=Read-V3ReleaseJson -ObjectScopedKeys $payload
 Assert-V3PaperParameterPayload $p $ctx
 if($ExistingEnvelope){
  $existing=Read-V3PaperParameterEnvelope $ExistingEnvelope $ctx $pin
  if($existing.update_sha256 -cne (Get-V3ReleaseSha256 $Payload)){throw 'V3_PARAMETER_NOTEBOOK_REQUEST_PIN_HOLD'}
  return ,$ExistingEnvelope
 }
 $certs=@(Get-ChildItem Cert:\CurrentUser\My -ErrorAction Stop|Where-Object {
  $_.HasPrivateKey -and (Get-V3ReleaseSha256 $_.RawData) -ceq $pin})
 if($certs.Count -ne 1){throw 'V3_PARAMETER_EXISTING_NOTEBOOK_KEY_REQUIRED'}
 $cert=$certs[0]
 if($cert.NotBefore.ToUniversalTime() -gt [datetime]::UtcNow -or $cert.NotAfter.ToUniversalTime() -lt [datetime]::UtcNow){
  throw 'V3_PARAMETER_NOTEBOOK_CERTIFICATE_VALIDITY_HOLD'
 }
 # Same original detached CMS algorithm, independently reviewed DER pin.
 $signed=[Security.Cryptography.Pkcs.SignedCms]::new([Security.Cryptography.Pkcs.ContentInfo]::new($payload),$true)
 $signer=[Security.Cryptography.Pkcs.CmsSigner]::new([Security.Cryptography.Pkcs.SubjectIdentifierType]::IssuerAndSerialNumber,$cert)
 $signer.DigestAlgorithm=[Security.Cryptography.Oid]::new('2.16.840.1.101.3.4.2.1')
 $signer.IncludeOption=[Security.Cryptography.X509Certificates.X509IncludeOption]::EndCertOnly
 $signed.ComputeSignature($signer,$false)
 $signature=$signed.Encode()
 Assert-V3ReleaseCms $payload $signature $pin
 return ,(ConvertTo-V3RoutineBytes ([ordered]@{kind='V3_PAPER_POSITION_PARAMETER_CMS_V1';
  payload_base64=[Convert]::ToBase64String($Payload);cms_base64=[Convert]::ToBase64String($signature)}))
}
if($Mode -ceq 'PaperStagePositionParameters'){
 if(-not $central -or -not $ParameterContractJson -or $ExpectedReleaseCommit -cnotmatch '^[a-f0-9]{40}$' -or $ApprovalJson -or $ApprovalCms -or
    $AuthorityAdmissionJson -or $ExpectedAuthorityAdmissionSha256 -or $PaperPlanJson -or $RuntimeSpecJson -or $HostReceiptJson -or $HostReceiptCms -or
    $ChainPlanJson -or $ExpectedChainPlanSha256 -or $PostgresPassword -or $CaFile -or $ReplaceExistingCas -or $RequireFreshAftercare){
  throw 'V3_PARAMETER_STAGE_EXISTING_TASK_INPUTS_ONLY'
 }
 Assert-V3OriginalInteractiveOwner
 . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
 . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
 $task=Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\' -ErrorAction Stop
 $inputs=Get-V3PaperRoutineTaskInputs $task $PackageRoot 'Running'
 $commit=$inputs['expected-source-sha']
 $params=@{Mode=$Mode;PackageRoot=$PackageRoot;ApprovalJson=$inputs['approval-json'];ApprovalCms=$inputs['approval-cms'];
  AuthorityAdmissionJson=$inputs['admission-json'];ExpectedAuthorityAdmissionSha256=$inputs['admission-sha256'];
  ExpectedReleaseCommit=$commit;RuntimeSpecJson=$inputs['runtime-spec'];HostReceiptJson=$inputs['host-receipt'];
  HostReceiptCms=$inputs['host-cms'];ParameterContractJson=$ParameterContractJson;
  ParameterOperatorCommit=$ExpectedReleaseCommit;ParameterWaitSeconds=$ChainWaitSeconds}
 Invoke-V3OneTimePaperRelease @params|ConvertTo-Json -Depth 24 -Compress
 return
}
if($ParameterContractJson){throw 'V3_PARAMETER_INPUTS_OUTSIDE_MODE'}

if($Mode -ceq 'PaperRoutineAutoRestart'){
 if($central -or $ApprovalJson -or $ApprovalCms -or $PaperPlanJson -or $RuntimeSpecJson -or $HostReceiptJson -or $HostReceiptCms -or
    $AuthorityAdmissionJson -or $ExpectedAuthorityAdmissionSha256 -or $ChainPlanJson -or $ExpectedChainPlanSha256 -or
    $PostgresPassword -or $CaFile -or $ReplaceExistingCas -or $RequireFreshAftercare -or
    $caller.Count -ne 1 -or $caller[0].ScriptName -cne (Join-Path $PSScriptRoot 'minipc-runtime-supervisor.ps1')){
  throw 'V3_AUTO_RESTART_EXISTING_SUPERVISOR_ONLY'
 }
 . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
 Invoke-V3PaperRoutineRestart $PackageRoot $ExpectedReleaseCommit -InstalledOperator -Automatic | ConvertTo-Json -Depth 24 -Compress
 return
}
if($Mode -cin @('PaperRoutineRestart','PaperRoutineStop')){
 if($ApprovalJson -or $ApprovalCms -or $PaperPlanJson -or $RuntimeSpecJson -or $HostReceiptJson -or $HostReceiptCms -or
    $AuthorityAdmissionJson -or $ExpectedAuthorityAdmissionSha256 -or $ChainPlanJson -or $ExpectedChainPlanSha256 -or
    $PostgresPassword -or $CaFile -or $ReplaceExistingCas -or $RequireFreshAftercare){throw 'V3_ROUTINE_EXISTING_SIGNED_TASK_INPUTS_ONLY'}
 . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
 $installedOperator=$central -and (Test-Path -LiteralPath (Join-Path (Split-Path $PSScriptRoot -Parent) 'v3-paper-inactive-source-manifest.json') -PathType Leaf)
 Invoke-V3PaperRoutineRestart $PackageRoot $ExpectedReleaseCommit -Stop:($Mode -ceq 'PaperRoutineStop') -InstalledOperator:$installedOperator | ConvertTo-Json -Depth 24 -Compress
 return
}

if($Mode -cin @('PaperRoutineUpdate','PaperRoutineUpdateNotebook')){
 if($ExpectedReleaseCommit -cnotmatch '^[a-f0-9]{40}$' -or
    ($RoutineReleaseId -and $RoutineReleaseId -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$') -or
    ($ExpectedPrecommitPlanSha256 -and $ExpectedPrecommitPlanSha256 -cnotmatch '^[a-f0-9]{64}$') -or
    ($ExpectedAuthorityAdmissionSha256 -and $ExpectedAuthorityAdmissionSha256 -cnotmatch '^[a-f0-9]{64}$') -or
    $ApprovalJson -or $ApprovalCms -or $RuntimeSpecJson -or $HostReceiptJson -or $HostReceiptCms -or
    $ChainPlanJson -or $ExpectedChainPlanSha256 -or $ReplaceExistingCas -or $RequireFreshAftercare){
  throw 'V3_ROUTINE_EXACT_RELEASE_INPUTS_REQUIRED'
 }
 if([IO.Path]::GetFullPath($PSScriptRoot) -cne (Join-Path ([IO.Path]::GetFullPath($PackageRoot)) 'tools')){
  throw 'V3_ROUTINE_OPERATOR_PACKAGE_HOLD'
 }
 . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
 . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
 if($Mode -ceq 'PaperRoutineUpdate'){
  Assert-V3OriginalInteractiveOwner
  if($RoutineNotebookStageFromHandoff -or
     ($PaperPlanJson -and -not $ExpectedPrecommitPlanSha256) -or
     ($ExpectedPrecommitPlanSha256 -and -not $PaperPlanJson -and -not $RoutineReleaseId) -or
     ([bool]$AuthorityAdmissionJson -ne [bool]$ExpectedAuthorityAdmissionSha256) -or
     ($AuthorityAdmissionJson -and -not $ExpectedPrecommitPlanSha256)){throw 'V3_ROUTINE_ORIGINAL_HOST_INPUTS_REQUIRED'}
  if(-not $RoutineReleaseId){$RoutineReleaseId='V3-ONETIME-'+[guid]::NewGuid().ToString('N')}
  Write-Host ('Gemeinsamer Release: '+$RoutineReleaseId+' / '+$ExpectedReleaseCommit)
  if(-not $PaperPlanJson){
   $handoff=Get-V3RoutineHandoffDirectory 'MiniPC' $RoutineReleaseId
   if(Test-Path -LiteralPath $handoff){
    if(-not ($central -and $ExpectedPrecommitPlanSha256)){throw 'V3_ROUTINE_ORIGINAL_INPUT_OR_REPLAY_HOLD'}
    Invoke-V3RoutineCoordinatedRelease 'MiniPC' $PackageRoot $ExpectedReleaseCommit $RoutineReleaseId $ExpectedPrecommitPlanSha256 `
     '' '' '' $PostgresPassword $CaFile $ChainWaitSeconds | ConvertTo-Json -Depth 24 -Compress
    return
   }
   $prep=$handoff+'-READONLY-PREPARATION'
   if($ExpectedPrecommitPlanSha256){
    $completed=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $prep 'preparation.completed.json' 16384)
    if($null -eq $completed.PSObject.Properties['precommit_plan_path'] -or
       $null -eq $completed.PSObject.Properties['precommit_plan_sha256'] -or
       [string]$completed.release_id -cne $RoutineReleaseId -or
       [string]$completed.release_commit -cne $ExpectedReleaseCommit -or
       [string]$completed.status -cne 'VALIDATED_UNSIGNED_COMBINED_RELEASE_READY' -or
       [string]$completed.precommit_plan_sha256 -cne $ExpectedPrecommitPlanSha256){
     throw 'V3_ROUTINE_PREPARATION_REUSE_BINDING_HOLD'
    }
    $PaperPlanJson=[string]$completed.precommit_plan_path
    $planBytes=Read-V3SameSeriesTradingBytes $PaperPlanJson
    if((Get-V3ReleaseSha256 $planBytes) -cne $ExpectedPrecommitPlanSha256){throw 'V3_ROUTINE_PRECOMMIT_PIN_HOLD'}
    Write-Host ('MINIPC: validierte Vorbereitung uebernommen: '+$ExpectedPrecommitPlanSha256)
   }
  }
  if(-not $PaperPlanJson){
   if(Test-Path -LiteralPath $prep){
    $current=Get-V3RoutineCurrentSelection (Split-Path (Get-V3PaperStateBase $RoutineReleaseId) -Parent)
    if(-not $central -or $null -eq $current -or [string]$current.release_id -cne $RoutineReleaseId -or
       [string]$current.release_commit -cne $ExpectedReleaseCommit -or [string]$current.request_leaf -cne 'preparation.request.json' -or
       (Test-Path -LiteralPath (Join-Path $prep 'preparation.completed.json'))){throw 'V3_ROUTINE_PREPARATION_HANDOFF_REPLAY_HOLD'}
   }
   try{
    $prepared=Initialize-V3RoutineReleasePreparation $PackageRoot $ExpectedReleaseCommit $RoutineReleaseId $ChainWaitSeconds
    Write-V3RoutineNewBytes (Join-Path $prep 'preparation.completed.json') (ConvertTo-V3RoutineBytes @{
     release_id=$RoutineReleaseId;release_commit=$ExpectedReleaseCommit;status=[string]$prepared.status
     precommit_plan_path=$(if([string]$prepared.status -ceq 'VALIDATED_UNSIGNED_COMBINED_RELEASE_READY'){[string]$prepared.precommit_plan_path})
     precommit_plan_sha256=$(if([string]$prepared.status -ceq 'VALIDATED_UNSIGNED_COMBINED_RELEASE_READY'){[string]$prepared.precommit_plan_sha256})})
    if([string]$prepared.status -cne 'VALIDATED_UNSIGNED_COMBINED_RELEASE_READY'){
     $prepared | ConvertTo-Json -Depth 30 -Compress
     return
    }
    $PaperPlanJson=[string]$prepared.precommit_plan_path
    $ExpectedPrecommitPlanSha256=[string]$prepared.precommit_plan_sha256
   }catch{
    if(Test-Path -LiteralPath $prep -PathType Container){
     try{Write-V3RoutineNewBytes (Join-Path $prep 'preparation.completed.json') (ConvertTo-V3RoutineBytes @{
      release_id=$RoutineReleaseId;release_commit=$ExpectedReleaseCommit;status='PREPARATION_READONLY_FAILED'})}catch{}
    }
    throw
   }
  }
  Microsoft.PowerShell.Core\Import-Module -Name (Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1') -Scope Local -Force -ErrorAction Stop
  v3-one-time-release-authorization\Confirm-V3PaperOperationCode 'Update' $ExpectedReleaseCommit $RoutineReleaseId
  $role='MiniPC'
 }else{
  if($env:COMPUTERNAME -ieq 'MINI-PC'){throw 'V3_ROUTINE_INDEPENDENT_NOTEBOOK_REQUIRED'}
  if($PaperPlanJson -or $AuthorityAdmissionJson -or $PostgresPassword){throw 'V3_ROUTINE_NOTEBOOK_INPUT_SCOPE_HOLD'}
  if($RoutineNotebookStageFromHandoff){
   $manifestPath=Join-Path $PackageRoot 'v3-paper-inactive-source-manifest.json'
   $installedOperator=$central -and (Test-Path -LiteralPath $manifestPath -PathType Leaf)
   if($installedOperator){
    $expectedRoot=Join-Path (Join-Path $env:USERPROFILE 'Downloads') ('V3Paper-INACTIVE-'+$ExpectedReleaseCommit.Substring(0,12))
    if($PackageRoot -cne $expectedRoot){throw 'V3_ROUTINE_NOTEBOOK_BOOTSTRAP_SOURCE_HOLD'}
    $installedPins=Read-V3SameSeriesStage $PackageRoot ([pscustomobject]@{
     repo_sha=$ExpectedReleaseCommit;manifest_sha256=(Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $manifestPath 131072))})
    if(-not $installedPins.ContainsKey('tools/v3-one-time-release.ps1') -or
       -not $installedPins.ContainsKey('tools/v3-paper-operation.ps1')){throw 'V3_ROUTINE_NOTEBOOK_BOOTSTRAP_SOURCE_HOLD'}
   }else{
    $head=@(& git -C $PackageRoot rev-parse HEAD)
    if($LASTEXITCODE -ne 0 -or $head.Count -ne 1 -or ([string]$head[0]).Trim() -cne $ExpectedReleaseCommit){throw 'V3_ROUTINE_NOTEBOOK_BOOTSTRAP_SOURCE_HOLD'}
    $dirty=@(& git -C $PackageRoot status --porcelain --untracked-files=normal)
    if($LASTEXITCODE -ne 0 -or $dirty.Count){throw 'V3_ROUTINE_NOTEBOOK_BOOTSTRAP_DIRTY_HOLD'}
   }
   $repairCommit=$ExpectedReleaseCommit
   $recovery=$null
   $preCasRefresh=$false
   $preCasRestore=$false
   if(-not $RoutineReleaseId){
    $handoff=Find-V3RoutineNotebookReleaseId $ExpectedReleaseCommit $ChainWaitSeconds -InstalledOperator:($installedOperator -or $FixedNotebookEntry) -IncludeRebindRecovery:$central
    if($central -or $installedOperator){
     $RoutineReleaseId=$handoff.id
     $ExpectedReleaseCommit=$handoff.commit
     if($handoff.PSObject.Properties['resolution']){$recovery=$handoff.resolution}
     if($handoff.PSObject.Properties['precas_refresh']){$preCasRefresh=$handoff.precas_refresh -eq $true}
     if($handoff.PSObject.Properties['precas_restore']){$preCasRestore=$handoff.precas_restore -eq $true}
    }else{$RoutineReleaseId=$handoff}
   }
   $share=Get-V3RoutineHandoffDirectory 'Notebook' $RoutineReleaseId
   if($null -ne $recovery -or $preCasRefresh -or $preCasRestore){
    if(-not $central -or
       ($null -ne $recovery -and [string]$recovery.repair_commit -cne $repairCommit)){
     throw 'V3_ROUTINE_NOTEBOOK_RECOVERY_SOURCE_HOLD'
    }
    if($preCasRestore -and -not (Get-V3RoutineRestoreRequestStem $share)){
     # The selected Restore response already exists; never fall through to
     # the forward sequence or repeat a signature.
     Write-Host 'NOTEBOOK: Restore-Uebergabe bereits vorhanden.'
     return
    }
    if($preCasRefresh){
     $stem=Get-V3RoutineRestoreRequestStem $share 'PaperSameSeriesRebind' $ExpectedReleaseCommit
     if(-not $stem){throw 'V3_ROUTINE_NOTEBOOK_RECOVERY_SOURCE_HOLD'}
     $request=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share ($stem+'.request.json') 16384)
     if(-not (Test-V3RoutineRebindRequestRepair $request ($stem+'.request.json') $repairCommit $RoutineReleaseId $ExpectedReleaseCommit) -or
        [string]$request.release_id -cne $RoutineReleaseId -or
        [string]$request.release_commit -cne $ExpectedReleaseCommit){
      throw 'V3_ROUTINE_NOTEBOOK_RECOVERY_SOURCE_HOLD'
     }
    }
    $ready=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share 'handoff.ready.json' 16384)
    if([string]$ready.release_id -cne $RoutineReleaseId -or [string]$ready.release_commit -cne $ExpectedReleaseCommit){
     throw 'V3_ROUTINE_HANDOFF_IDENTITY_HOLD'
    }
    $original=@{}
    foreach($key in @('pre','transition','oldplan','oldspec','oldapproval','oldcms','admission')){
     $original[$key]=Read-V3RoutineSharedBytes $share ($key+'.bin')
    }
    $originalRoot=Join-Path $share 'package'
    $context=New-V3RoutineReleaseContext $original ([string]$ready.precommit_sha256) $ExpectedReleaseCommit $RoutineReleaseId $originalRoot ([string]$ready.admission_sha256) $share $ChainWaitSeconds
    if($null -ne $recovery){Set-V3RoutineField $context 'rebind_resolution' $recovery}
    $leases=Open-V3ReleasePackageReadLease $originalRoot $context.inventory
    try{Invoke-V3RoutineNotebook $context $CaFile | ConvertTo-Json -Depth 24 -Compress}
    finally{foreach($lease in $leases){$lease.Dispose()}}
    return
   }
   if(Test-Path -LiteralPath (Join-Path $share 'PaperStagePositionParameters.request.json') -PathType Leaf){
    $phase='PaperStagePositionParameters'
    $request=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share ($phase+'.request.json') 16384)
    if([string]$request.mode -cne $phase -or [string]$request.release_id -cne $RoutineReleaseId -or
       [string]$request.release_commit -cne $ExpectedReleaseCommit -or
       [string]$request.original_commit -cnotmatch '^[a-f0-9]{40}$'){throw 'V3_PARAMETER_NOTEBOOK_REQUEST_HOLD'}
    $files=@{}
    foreach($key in @('payload','approval','cms','admission')){
     $digest=[string]$request.files.$key
     if($digest -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_PARAMETER_NOTEBOOK_REQUEST_PIN_HOLD'}
     $files[$key]=Read-V3RoutineSharedBytes $share ($phase+'.'+$key+'.bin') 65536 $digest
    }
    if($files.payload.Length -gt 18000 -or $files.cms.Length -gt 32768){throw 'V3_PARAMETER_NOTEBOOK_REQUEST_SIZE_HOLD'}
    $leaf=$phase+'.envelope.json'
    $existing=$null
    if(Test-Path -LiteralPath (Join-Path $share $leaf) -PathType Leaf){
     $existing=Read-V3RoutineSharedBytes $share $leaf
    }
    $raw=Sign-V3PaperPositionParameterUpdate $files.payload $files.approval $files.cms $files.admission `
     ([string]$request.files.admission) ([string]$request.original_commit) $existing
    if($null -eq $existing){Write-V3RoutineNewBytes (Join-Path $share $leaf) $raw}
    Write-V3RoutineNewBytes (Join-Path $share ($phase+'.ready.json')) (ConvertTo-V3RoutineBytes @{
     release_id=$RoutineReleaseId;mode=$phase;files=@{'envelope.json'=(Get-V3ReleaseSha256 $raw)}})
    return
   }
   $readOnlyStem=Get-V3RoutineRestoreRequestStem $share 'PaperSameSeriesReadOnly' $ExpectedReleaseCommit
   if($readOnlyStem){
    $request=Wait-V3RoutineMarker $share ($readOnlyStem+'.request.json') $ChainWaitSeconds
    if([string]$request.mode -cne 'PaperSameSeriesReadOnly' -or
       [string]$request.release_id -cne $RoutineReleaseId -or
       [string]$request.release_commit -cne $ExpectedReleaseCommit -or
       [string]$request.original_commit -cnotmatch '^[a-f0-9]{40}$'){
     throw 'V3_ROUTINE_HANDOFF_IDENTITY_HOLD'
    }
    $originalCommit=[string]$request.original_commit
    $local=Import-V3RoutineNotebookPackage $originalCommit $RoutineReleaseId '' '' $ChainWaitSeconds
    $raw=@{}
    foreach($key in @('pre','transition','oldplan','oldspec','oldapproval','oldcms','admission')){
     $raw[$key]=Read-V3RoutineSharedBytes $share ($key+'.bin')
    }
    $context=New-V3RoutineReleaseContext $raw $local.prepin $originalCommit $RoutineReleaseId $local.root $local.admissionpin $share $ChainWaitSeconds
    $data=Get-V3RoutinePhaseData $context 'PaperActivate'
    if((Get-V3ReleaseSha256 $data.readbytes) -cne [string]$request.plan_sha256){throw 'V3_ROUTINE_REQUEST_PLAN_BINDING_HOLD'}
    $dir=Join-Path (Join-Path $env:LOCALAPPDATA 'V3CasAuditActors') ('Routine-'+$RoutineReleaseId)
    $planFile=Join-Path $dir ($readOnlyStem+'.reader-plan.json')
    if(-not (Test-Path -LiteralPath $planFile)){Write-V3RoutineNewBytes $planFile $data.readbytes}
    $proof=Get-V3RoutineCurrentCloudObservation $context (Join-Path $PSScriptRoot 'v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1') $planFile $data.readbytes $CaFile $context.transition.next
    Write-V3RoutineNewBytes (Join-Path $share ($readOnlyStem+'.reader.json')) $proof.raw
    Write-V3RoutineNewBytes (Join-Path $share ($readOnlyStem+'.reader.cms')) $proof.cms
    Write-V3RoutineNewBytes (Join-Path $share ($readOnlyStem+'.ready.json')) (ConvertTo-V3RoutineBytes @{
     release_id=$RoutineReleaseId;status='CURRENT_SIGNED_CLOUD_IDENTITY';
     reader_sha256=(Get-V3ReleaseSha256 $proof.raw);cms_sha256=(Get-V3ReleaseSha256 $proof.cms)})
    return
   }
   if((Test-Path -LiteralPath (Join-Path $share 'PaperRollback.request.json') -PathType Leaf) -and
      -not (Test-Path -LiteralPath (Join-Path $share 'PaperRollback.ready.json'))){
    $request=Wait-V3RoutineMarker $share 'PaperRollback.request.json' $ChainWaitSeconds
    if([string]$request.mode -cne 'PaperRollback' -or [string]$request.release_id -cne $RoutineReleaseId -or
       [string]$request.release_commit -cne $ExpectedReleaseCommit -or
       [string]$request.plan_sha256 -cne [string]$request.files.pre){throw 'V3_ROUTINE_ROLLBACK_REQUEST_IDENTITY_HOLD'}
    $original=@{}
    foreach($key in @('pre','admission','prepareapproval','preparecms')){
     $pin=[string]$request.files.$key
     if($pin -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_ROUTINE_ROLLBACK_REQUEST_PIN_HOLD'}
     $original[$key]=Read-V3RoutineSharedBytes $share ('PaperRollback.'+$key+'.bin') 65536 $pin
    }
    $context=New-V3RoutineReleaseContext $original ([string]$request.plan_sha256) $ExpectedReleaseCommit $RoutineReleaseId $PackageRoot ([string]$request.files.admission) $share $ChainWaitSeconds -Mode PaperRollback
    $leases=Open-V3ReleasePackageReadLease $PackageRoot $context.inventory
    try{Invoke-V3RoutineNotebook $context $CaFile | ConvertTo-Json -Depth 24 -Compress}
    finally{foreach($lease in $leases){$lease.Dispose()}}
    return
   }
   if(-not (Read-V3RoutinePreparationOnNotebook $PackageRoot $ExpectedReleaseCommit $RoutineReleaseId $CaFile $ChainWaitSeconds)){return}
   $local=Import-V3RoutineNotebookPackage $ExpectedReleaseCommit $RoutineReleaseId $ExpectedPrecommitPlanSha256 $ExpectedAuthorityAdmissionSha256 $ChainWaitSeconds
   # The transferred tree is input data. Continue with the functions loaded from this checkout.
   Invoke-V3RoutineCoordinatedRelease 'Notebook' $local.root $ExpectedReleaseCommit $RoutineReleaseId $local.prepin `
    $local.admissionpin '' '' $null $CaFile $ChainWaitSeconds | ConvertTo-Json -Depth 24 -Compress
   return
  }
  if(-not $RoutineReleaseId){throw 'V3_ROUTINE_NOTEBOOK_INPUT_SCOPE_HOLD'}
  if(-not $ExpectedPrecommitPlanSha256){throw 'V3_ROUTINE_NOTEBOOK_EXACT_PRECOMMIT_PIN_REQUIRED'}
  $role='Notebook'
 }
 Invoke-V3RoutineCoordinatedRelease $role $PackageRoot $ExpectedReleaseCommit $RoutineReleaseId $ExpectedPrecommitPlanSha256 `
  $ExpectedAuthorityAdmissionSha256 $PaperPlanJson $AuthorityAdmissionJson $PostgresPassword $CaFile $ChainWaitSeconds |
  ConvertTo-Json -Depth 24 -Compress
 return
}
if($RoutineReleaseId -or $ExpectedPrecommitPlanSha256 -or $RoutineNotebookStageFromHandoff){throw 'V3_ROUTINE_INPUTS_OUTSIDE_MODE'}
if($Mode -eq 'PaperSameSeriesChain'){
 if($ExpectedChainPlanSha256 -cnotmatch '^[a-f0-9]{64}$' -or -not $ChainPlanJson -or
    $ReplaceExistingCas -or $RequireFreshAftercare -or $ApprovalJson -or $ApprovalCms -or
    $PaperPlanJson -or $RuntimeSpecJson -or $HostReceiptJson -or $HostReceiptCms){
  throw 'V3_CHAIN_EXPLICIT_INPUTS_REQUIRED'
 }
 Assert-V3OriginalInteractiveOwner
 $raw=Read-V3ReleaseLocalBytes $ChainPlanJson
 if((Get-V3ReleaseSha256 $raw) -cne $ExpectedChainPlanSha256){throw 'V3_CHAIN_PLAN_HASH_HOLD'}
 $plan=Read-V3ReleaseJson -ObjectScopedKeys $raw
 . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
 Assert-V3PaperOriginalHost 'PaperSameSeriesRebind' $PackageRoot $ExpectedReleaseCommit
 if([IO.Path]::GetFullPath($PSScriptRoot) -cne (Join-Path $PackageRoot 'tools')){throw 'V3_CHAIN_OPERATOR_PACKAGE_HOLD'}
 Invoke-V3PaperSignedPhaseChain $plan $ExpectedReleaseCommit $PackageRoot $AuthorityAdmissionJson $ExpectedAuthorityAdmissionSha256 $PostgresPassword $CaFile $ChainWaitSeconds |
  ConvertTo-Json -Depth 24 -Compress
 return
}
if($ChainPlanJson -or $ExpectedChainPlanSha256){throw 'V3_CHAIN_INPUTS_OUTSIDE_MODE'}

if($Mode -in @('PaperOpenEpoch','PaperSealEpoch','PaperPrepare','PaperStop','PaperCas','InstallPaperCas','PaperActivate','PaperRollback','PaperPostStopFenceArchive','PaperPostArchiveRestore','PaperHostReadback','PaperRuntimeBootstrap','PaperResume','PaperSameSeriesStop','PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperSameSeriesRestore')){
 try {
 . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
 Invoke-V3OneTimePaperRelease -Mode $Mode -PackageRoot $PackageRoot -ApprovalJson $ApprovalJson -ApprovalCms $ApprovalCms `
  -AuthorityAdmissionJson $AuthorityAdmissionJson -ExpectedAuthorityAdmissionSha256 $ExpectedAuthorityAdmissionSha256 `
  -ExpectedReleaseCommit $ExpectedReleaseCommit -PaperPlanJson $PaperPlanJson -RuntimeSpecJson $RuntimeSpecJson `
  -HostReceiptJson $HostReceiptJson -HostReceiptCms $HostReceiptCms -PostgresPassword $PostgresPassword -CaFile $CaFile -ReplaceExistingCas:$ReplaceExistingCas -RequireFreshAftercare:$RequireFreshAftercare -RollbackReadOnly:$RollbackReadOnly |
  ConvertTo-Json -Depth 24 -Compress
 }catch{
  if($Mode -in @('PaperHostReadback','PaperRuntimeBootstrap')){
   $nativeError=$_
   try{Write-V3NativeReadbackError $nativeError}catch{}
  }
  throw
 }
 return
}

$hashes=Get-V3OneTimeReleaseArtifactInventory -PackageRoot $PackageRoot
if($Mode -ceq 'InstallExpiredStage4Abort'){
 foreach($path in @('supabase/v3-cas-audit-stage4-followup-release.sql',
   'supabase/v3-cas-audit-expired-stage4-abort-install.sql',
   'tools/v3-poststop-notebook-reader-extension-INACTIVE.ps1')){
  $hashes[$path]=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $PackageRoot $path) 1048576)
 }
}

if($Mode -eq 'Stage4Epoch'){
 foreach($path in @('supabase/v3-cas-audit-stage4-original-epoch-open-INACTIVE.sql',
  'supabase/v3-cas-audit-stage4-original-epoch-open-release.sql',
  'supabase/v3-cas-audit-stage4-original-epoch-open-readback.sql')){
  $hashes[$path]=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes -Path (Join-Path $PackageRoot $path) -MaxBytes 1048576)
 }
}
$packageLease=Open-V3ReleasePackageReadLease -PackageRoot $PackageRoot -Inventory $hashes
try {
if($Mode -eq 'Inventory'){
 [pscustomobject]@{kind='V3_ONE_TIME_RELEASE_INVENTORY_V1';artifacts=$hashes;
   production_authorized=$false;cloud_contacted=$false;host_mutated=$false}|ConvertTo-Json -Depth 5
 return
}
if($Mode -in @('GateAAbort','GateAReadback')){
 if($env:OS -cne 'Windows_NT' -or $env:COMPUTERNAME -ceq 'MINI-PC' -or
    $env:GITHUB_ACTIONS -eq 'true' -or -not [Environment]::UserInteractive){throw 'V3_GATE_A_INDEPENDENT_NOTEBOOK_REQUIRED'}
}else{Assert-V3OriginalInteractiveOwner}
$scope=if($Mode -eq 'OriginalhostAbortRestore'){'ORIGINALHOST_ABORT_RESTORE'}
 elseif($Mode -eq 'OriginalhostReconcile'){'ORIGINALHOST_ABORT_RECONCILE'}
 elseif($Mode -eq 'Stage4Epoch'){'CLOUD_STAGE4_EPOCH_OPEN'}
 elseif($Mode -in @('GateAAbort','GateAReadback')){'CLOUD_PREPARED_FENCE_ABORT'}
 else{'CLOUD_ABORT_INSTALL'}
$approval=$null;$cms=$null;$authorityPin='';$authorized=$null
if($Mode -ne 'ReadbackCloud'){
 # The independent admission record is supplied by the existing #99 authority,
 # with its exact digest in the reviewed execution instruction. Never create
 # it, auto-enroll the candidate Notebook certificate, or accept a free pin.
 $admissionBytes=Read-V3ReleaseLocalBytes -Path $AuthorityAdmissionJson
 if($Mode -notin @('OriginalhostAbortRestore','OriginalhostReconcile')){
  $authorityPin=Assert-V3ReleaseAuthorityAdmission -Bytes $admissionBytes `
   -ExpectedSha256 $ExpectedAuthorityAdmissionSha256 -ReleaseCommit $ExpectedReleaseCommit
 }
 $approval=Read-V3ReleaseLocalBytes -Path $ApprovalJson
 $cms=Read-V3ReleaseLocalBytes -Path $ApprovalCms -MaxBytes 32768
 if($Mode -notin @('OriginalhostAbortRestore','OriginalhostReconcile')){
  $authorized=Assert-V3OneTimeReleaseAuthorization -Payload $approval -Cms $cms `
   -ReviewedAuthorityCertificateSha256 $authorityPin -Scope $scope `
   -ExpectedReleaseCommit $ExpectedReleaseCommit -ExpectedArtifacts $hashes
 }
}
if($Mode -eq 'OriginalhostReconcile'){
 Import-Module (Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1') -Force
 Invoke-V3OneTimeOriginalhostReconciliation -PackageRoot $PackageRoot -Approval $approval -ApprovalCms $cms `
  -AuthorityAdmission $admissionBytes -ExpectedAuthorityAdmissionSha256 $ExpectedAuthorityAdmissionSha256 `
  -ExpectedReleaseCommit $ExpectedReleaseCommit -ExistingApprovalJson $ExistingApprovalJson `
  -ExistingApprovalCms $ExistingApprovalCms -ReconciliationEvidenceJson $ReconciliationEvidenceJson `
  -InterruptedApprovalJson $InterruptedApprovalJson -InterruptedApprovalCms $InterruptedApprovalCms `
  -TerminalAbortJson $TerminalAbortJson -TerminalAbortCms $TerminalAbortCms `
  -InstallReadbackJson $InstallReadbackJson -BackupDirectory $BackupDirectory `
  -CoordinatedPostArchiveRequestPath $CoordinatedPostArchiveRequestPath `
  -CoordinatedPostArchiveEnvelopePath $CoordinatedPostArchiveEnvelopePath `
  -CoordinatedHandoffNonce $CoordinatedHandoffNonce|ConvertTo-Json -Depth 6
 return
}
if($Mode -eq 'OriginalhostAbortRestore'){
 Import-Module (Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1') -Force
 Invoke-V3OneTimeOriginalhostRelease -PackageRoot $PackageRoot -Approval $approval -ApprovalCms $cms `
  -AuthorityAdmission $admissionBytes -ExpectedAuthorityAdmissionSha256 $ExpectedAuthorityAdmissionSha256 `
  -ExpectedReleaseCommit $ExpectedReleaseCommit -IssuerPrestopJson $IssuerPrestopJson -IssuerPrestopCms $IssuerPrestopCms `
  -TerminalAbortJson $TerminalAbortJson -TerminalAbortCms $TerminalAbortCms `
  -InstallReadbackJson $InstallReadbackJson -BackupDirectory $BackupDirectory|ConvertTo-Json -Depth 6
 return
}
if($Mode -in @('GateAAbort','GateAReadback')){
 $b=$authorized.claims.bindings
 $receipt=Read-V3ReleaseLocalBytes -Path $IssuerReceiptJson -MaxBytes 4096
 $receiptCms=Read-V3ReleaseLocalBytes -Path $IssuerReceiptCms -MaxBytes 32768
 $null=Assert-V3GateAReceipt -Bindings $b -Payload $receipt -Cms $receiptCms
 Import-Module (Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1') -Force
 $native=Get-Module 'v3-one-time-originalhost-release'
 # The native module imports the shared authorization module with -Force.
 Import-Module (Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1') -Force
 if($Mode -eq 'GateAReadback'){
  $terminal=Read-V3ReleaseLocalBytes -Path $TerminalAbortJson -MaxBytes 4096
  $terminalCms=Read-V3ReleaseLocalBytes -Path $TerminalAbortCms -MaxBytes 32768
  $review=& $native {param($p,$c,$b)
   Test-V3Pr515SignedPreparedAbortReadback -Payload $p -Cms $c -ReviewedCertSha256 $b.reader_certificate_sha256 `
    -ExpectedEpochId $b.epoch_id -ExpectedSourceSha256 $b.source_sha256 `
    -ExpectedFenceSha256 $b.fence_sha256 -ExpectedAclSha256 $b.caller_acl_sha256
  } $terminal $terminalCms $b
  $row=Read-V3ReleaseJson $terminal
  if($review.signed_abort_fields_and_pins_match -ne $true -or
     [string]$row.receipt_sha256 -cne [string]$b.receipt_sha256){throw 'V3_GATE_A_INDEPENDENT_READBACK_HOLD_NO_RETRY'}
  [pscustomobject]@{kind='V3_GATE_A_SIGNED_TERMINAL_ABORT_VERIFIED_V1';
   terminal_abort_json=$TerminalAbortJson;terminal_abort_cms=$TerminalAbortCms;
   terminal_abort_sha256=(Get-V3ReleaseSha256 $terminal);receipt_sha256=$b.receipt_sha256;
   stop_cas_paper_authorized=$false}|ConvertTo-Json -Compress
  return
 }
 # Fresh independently authenticated custody is distinct from the durable
 # original receipt. Never reserialize/reconstruct original receipt bytes.
 $fresh=Read-V3ReleaseLocalBytes -Path $IssuerPrestopJson -MaxBytes 4096
 $freshCms=Read-V3ReleaseLocalBytes -Path $IssuerPrestopCms -MaxBytes 32768
 $review=& $native {param($p,$c,$b)
  Test-V3Pr661SignedIssuerPrestopReceipt -Payload $p -Cms $c -ReviewedCertSha256 $b.reader_certificate_sha256 `
   -ExpectedEpochId $b.epoch_id -ExpectedSourceSha256 $b.source_sha256 `
   -ExpectedFenceSha256 $b.fence_sha256 -ExpectedAclSha256 $b.caller_acl_sha256
 } $fresh $freshCms $b
 if($review.signed_cloud_row_matches_pre_stop_inhibit -ne $true){throw 'V3_GATE_A_FRESH_ISSUER_READER_HOLD'}
 Add-Type -AssemblyName System.Security
 $issuerRoot=Join-Path $env:LOCALAPPDATA 'V3CasIndependentIssuer'
 $sealed=Read-V3ReleaseLocalBytes -Path (Join-Path $issuerRoot 'issuer-currentuser.dpapi')
 $raw=$null;$issuerPassword=$null
 try{
  $raw=[Security.Cryptography.ProtectedData]::Unprotect($sealed,
   [Text.Encoding]::ASCII.GetBytes('V3_CAS_INDEPENDENT_ISSUER_NOTEBOOK_V1'),
   [Security.Cryptography.DataProtectionScope]::CurrentUser)
  $secret=[Text.Encoding]::ASCII.GetString($raw)
  if($secret -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_GATE_A_EXISTING_ISSUER_SECRET_HOLD'}
  $issuerPassword=ConvertTo-SecureString $secret -AsPlainText -Force
 }finally{if($null -ne $raw){[Array]::Clear($raw,0,$raw.Length)};$secret=$null}
 try{
  # Durable create-new attempt latch before dispatch. No delete/reset/retry path;
  # database UNIQUE(epoch_id/receipt_sha256) is the cross-host final barrier.
  $m=[regex]::Match([Text.Encoding]::UTF8.GetString($fresh),'"observed_at_utc"\s*:\s*"(?<t>[^"\\]+)"')
  $freshUntil=[datetimeoffset]::ParseExact($m.Groups['t'].Value,"yyyy-MM-dd'T'HH:mm:ss.ffffff'Z'",
   [Globalization.CultureInfo]::InvariantCulture,[Globalization.DateTimeStyles]::AssumeUniversal).AddSeconds(30)
  $deadline=$authorized.expires_at
  if($freshUntil -lt $deadline){$deadline=$freshUntil}
  $sql=Get-V3GateATransaction -Bindings $b -ExpiresAt $deadline
  Invoke-V3GateAOnce -LatchPath (Join-Path $issuerRoot ($b.epoch_id+'-terminal-abort-attempted')) `
   -Receipt $receipt -Sql $sql -Password $issuerPassword -Ca $CaFile
 }finally{if($null -ne $issuerPassword){$issuerPassword.Dispose()}}
 # psql success is not an independent signed terminal readback. Use the
 # existing PreparedAbortSignedCurrent reader; never synthesize its JSON/CMS.
 [pscustomobject]@{kind='V3_GATE_A_COMMIT_RETURNED_READER_REQUIRED_V1';
  receipt_sha256=$b.receipt_sha256;independent_reader_mode='PreparedAbortSignedCurrent';
  retry_authorized=$false;stop_cas_paper_authorized=$false}|ConvertTo-Json -Compress
 return
}
if($Mode -eq 'Stage4Epoch'){
 # Existing release authority admission + detached CMS verification occurred
 # above. This path never generates an EpochId or promotes old runtime hashes.
 $a=$authorized.claims
 $b=$a.bindings
 $fields=@('epoch_id','source_sha256','fence_sha256','caller_acl_sha256',
           'runtime_release_commit','successor_series_id','bundle_sha256','strategy_sha256')
 if(@($b.PSObject.Properties).Count -ne $fields.Count -or
    @($b.PSObject.Properties.Name|Where-Object {$_ -cnotin $fields}).Count -or
    [string]$b.epoch_id -cnotmatch '^V3CAS-AUDIT-[a-f0-9]{32}$' -or
    [string]$b.source_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$b.caller_acl_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$b.fence_sha256 -cne '36452e8fff4a9d7020eb39545dbd258fed880e00928a84a615c819e14b167e35' -or
    [string]$b.runtime_release_commit -cne 'ebb39488530d9c032e082ca7ab4ae8d3e1f0a719' -or
    [string]$b.successor_series_id -cne 'PAPER-V3-20261104T133710Z' -or
    [string]$b.bundle_sha256 -cne '443ae85e299828c4c2e3779d6e2fb80aeb9a0b7966b7f6923f91524c35fdfc67' -or
    [string]$b.strategy_sha256 -cne 'aaef6e75e91b2825f194393dbb7de57e26097fd22397629b898f8c69541b0f6a'){
  throw 'V3_STAGE4_EPOCH_INDEPENDENT_BINDINGS_HOLD'
 }
 $releaseSql=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes -Path (Join-Path $PackageRoot 'supabase/v3-cas-audit-stage4-original-epoch-open-release.sql') -MaxBytes 1048576))
 $readbackSql=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes -Path (Join-Path $PackageRoot 'supabase/v3-cas-audit-stage4-original-epoch-open-readback.sql') -MaxBytes 1048576))
 # A second independent reader/Notebook signature is REQUIRED later; this
 # original admin postflight does not itself constitute independent custody.
 $settings=@{
  scope='CLOUD_STAGE4_EPOCH_OPEN';release_commit=[string]$a.release_commit
  approval_sha256=$authorized.approval_sha256
  epoch_id=[string]$b.epoch_id;source_sha256=[string]$b.source_sha256
  fence_sha256=[string]$b.fence_sha256;caller_acl_sha256=[string]$b.caller_acl_sha256
  runtime_release_commit=[string]$b.runtime_release_commit
  successor_series_id=[string]$b.successor_series_id
  bundle_sha256=[string]$b.bundle_sha256;strategy_sha256=[string]$b.strategy_sha256
  expires_at=$authorized.expires_at.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
 }
 if($null -eq $PostgresPassword){$PostgresPassword=Read-Host 'Existing postgres password (not saved)' -AsSecureString}
 $prefix=@(foreach($key in $settings.Keys){
  "SELECT set_config('v3_stage4.$key','$($settings[$key])',false);"
 }) -join "`n"
 # Exactly one original transaction. Timeout/connection loss: UNKNOWN, NO retry.
 $null=Invoke-V3ReleasePg -Sql ($prefix+"`n"+$releaseSql) -Password $PostgresPassword -Ca $CaFile
 $original=Invoke-V3ReleasePg -Sql $readbackSql -Password $PostgresPassword -Ca $CaFile
 $row=$original|ConvertFrom-Json -ErrorAction Stop
 if([string]$row.kind -cne 'V3_STAGE4_EPOCH_COMMITTED_READBACK_V1' -or
    [int]$row.epoch_count -ne 1 -or [string]$row.epoch_id -cne [string]$b.epoch_id -or
    [string]$row.source_sha256 -cne [string]$b.source_sha256 -or
    [string]$row.original_fence_sha256 -cne [string]$b.fence_sha256 -or
    [string]$row.approved_caller_acl_sha256 -cne [string]$b.caller_acl_sha256 -or
    [string]$row.predecessor_series_id -cne 'PAPER-V2R4-20261009T110135Z' -or
    [string]$row.expected_rpc -cne 'public.rotate_v2r4_to_v3_experimental_paper' -or
    [int]$row.next_ordinal -ne 1 -or $row.sealed -ne $false -or
    [int]$row.intent_count -ne 0 -or [int]$row.attempt_count -ne 0 -or
    [int]$row.inhibit_count -ne 0 -or [int]$row.abort_count -ne 0 -or
    [int]$row.predecessor_active -ne 1 -or
    $row.postgres_temp_insert -ne $false -or $row.postgres_temp_set_owner -ne $false){
  throw 'V3_STAGE4_EPOCH_COMMIT_READBACK_HOLD_NO_RETRY'
 }
 $original
 return
}
if($Mode -ceq 'InstallExpiredStage4Abort'){
 $b=$authorized.claims.bindings
 $pins=@{
  epoch_id='V3CAS-AUDIT-caafcb9247b0480b8925b154f8351935'
  successor_series_id='PAPER-V3-20261123T091458Z'
  epoch_release_commit='46c5abbd6af16266c1229943db973dc9d6b2fb4f'
  source_sha256='989e1657e03867774907f3a1ec9c9f4f84ee70c2d4b7a258cad9dc3e480f0043'
  fence_sha256='d4b81e56c455348259d95514ff95b5a28bd057df4c576d912d8f3476d216537b'
  caller_acl_sha256='6f0d59c57f3f7ce3d54f5c674c0d41c342a2a08b9a86001e59353d772f5f66f0'
 }
 if(@($b.PSObject.Properties).Count -ne $pins.Count){throw 'V3_EXPIRED_STAGE4_INSTALL_BINDINGS_HOLD'}
 foreach($key in $pins.Keys){
  $actual=$b.PSObject.Properties[$key]
  if($null -eq $actual -or [string]$actual.Value -cne $pins[$key]){throw 'V3_EXPIRED_STAGE4_INSTALL_BINDINGS_HOLD'}
 }
 if($CaFile -cne 'C:\Users\ADMIN\Downloads\prod-ca-2021.crt'){
  throw 'V3_EXPIRED_STAGE4_INSTALL_CA_HOLD'
 }

 # Install the same three definitions used by the successor SQL. Do not
 # execute its Stage4 preflight, epoch INSERT, or transaction wrapper.
 $followup=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes (Join-Path $PackageRoot 'supabase/v3-cas-audit-stage4-followup-release.sql') 1048576))
 $install=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes (Join-Path $PackageRoot 'supabase/v3-cas-audit-expired-stage4-abort-install.sql') 1048576))
 $blocks=@{
  ISSUER='(?ms)^DO \$issuer_upgrade\$.*?^END \$issuer_upgrade\$;'
  ABORT='(?ms)^CREATE OR REPLACE FUNCTION v3_cas_audit\.record_paper_release_abort_v1\(.*?^END \$abort\$;'
  READER='(?ms)^CREATE OR REPLACE FUNCTION v3_cas_audit\.read_paper_release_epoch_v1\(.*?^END \$reader\$;'
 }
 foreach($name in $blocks.Keys){
  $block=[regex]::Matches($followup,$blocks[$name])
  $needle='/*__'+$name+'__*/'
  if($block.Count -ne 1 -or [regex]::Matches($install,[regex]::Escape($needle)).Count -ne 1){
   throw 'V3_EXPIRED_STAGE4_INSTALL_EXACT_SOURCE_SEAM_HOLD'
  }
  $install=$install.Replace($needle,$block[0].Value.Replace("`r`n","`n"))
 }
 $settings=@{
  scope='CLOUD_ABORT_INSTALL';epoch_id=$pins.epoch_id;approval_sha256=$authorized.approval_sha256
  expires_at=$authorized.expires_at.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
 }
 $prefix=@(foreach($key in $settings.Keys){"SELECT set_config('v3_expired_stage4.$key','$($settings[$key])',false);"}) -join "`n"
 if($null -eq $PostgresPassword){$PostgresPassword=Read-Host 'Existing postgres password (not saved)' -AsSecureString}
 $root=Join-Path 'C:\Users\ADMIN\Trading\State' ($pins.epoch_id+'-expired-stage4-install-attempted')
 $latch=[IO.File]::Open($root,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
 try{$latch.Write($approval,0,$approval.Length);$latch.Flush($true)}finally{$latch.Dispose()}
 $null=Invoke-V3ReleasePg -Sql ($prefix+"`n"+$install) -Password $PostgresPassword -Ca $CaFile -Actor postgres
 [pscustomobject]@{kind='V3_EXPIRED_STAGE4_INSTALL_RETURNED_INDEPENDENT_READER_REQUIRED';
  epoch_id=$pins.epoch_id;retry_authorized=$false;abort_authorized=$false}|ConvertTo-Json -Compress
 return
}

$releaseSql=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes -Path (Join-Path $PackageRoot 'supabase/v3-cas-prepared-fence-abort-release.sql')))
$readbackSql=[Text.Encoding]::UTF8.GetString((Read-V3ReleaseLocalBytes -Path (Join-Path $PackageRoot 'supabase/v3-cas-prepared-fence-abort-release-readback.sql')))
if($null -eq $PostgresPassword){$PostgresPassword=Read-Host 'Existing postgres password (not saved)' -AsSecureString}
if($Mode -eq 'InstallCloud'){
 $a=$authorized.claims
 if(@($a.bindings.PSObject.Properties).Count -ne 1 -or
    [string]$a.bindings.source_sha256 -cne '86dfebe688eda78ba14000a63f534e3295af63dcf19c48e07aab26d75e76fbd6'){
  throw 'V3_RELEASE_INSTALL_SOURCE_BINDING_HOLD'
 }
 $expires=$authorized.expires_at.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
 $settings=@{
  scope='CLOUD_ABORT_INSTALL';base_commit=[string]$a.base_commit;source_sha256=[string]$a.bindings.source_sha256
  approval_sha256=$authorized.approval_sha256;release_commit=[string]$a.release_commit;release_id=[string]$a.release_id;expires_at=$expires
 }
 $prefix=@(foreach($key in $settings.Keys){
  # All values have been strictly typed as identifiers, hex hashes or UTC.
  "SELECT set_config('v3_release.$key','$($settings[$key])',false);"
 }) -join "`n"
 $null=Invoke-V3ReleasePg -Sql ($prefix+"`n"+$releaseSql) -Password $PostgresPassword -Ca $CaFile
}
$original=Get-V3ReleaseVerifiedReadback -Sql $readbackSql -ReleaseSql $releaseSql -Password $PostgresPassword -Ca $CaFile
if($Mode -eq 'InstallCloud'){
 $row=$original|ConvertFrom-Json
 if([string]$row.installation.approval_sha256 -cne $authorized.approval_sha256 -or
    [string]$row.installation.release_commit -cne $ExpectedReleaseCommit){throw 'V3_RELEASE_INSTALL_COMMIT_BINDING_READBACK_HOLD'}
}
$original

}finally{foreach($stream in $packageLease){$stream.Dispose()}}
