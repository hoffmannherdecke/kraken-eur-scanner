# Single interactive entry to the existing V3 Paper release operators.
# No runtime authority, new service, scheduler, retries or alternate release path.
[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][ValidateSet('Start','Stop','Restart','Install','Reinstall','Update','Parameters','Resume','Restore','Rollback','Stage','Prepare','Notebook')][string]$Mode,
 [Parameter(Mandatory=$true)][ValidatePattern('^[a-f0-9]{40}$')][string]$ReleaseCommit,
 [ValidatePattern('^V3-ONETIME-[a-f0-9]{32}$')][string]$ReleaseId,
 [string]$PrecommitPlan,
 [ValidatePattern('^[a-f0-9]{64}$')][string]$PrecommitSha256,
 [string]$AdmissionJson,
 [ValidatePattern('^[a-f0-9]{64}$')][string]$AdmissionSha256,
 [string]$CaFile,
 [ValidateRange(1,3600)][int]$WaitSeconds=1800,
 [string]$Phase,
 [string]$ApprovalJson,
 [string]$ApprovalCms,
 [string]$PaperPlanJson,
 [string]$RuntimeSpecJson,
 [string]$HostReceiptJson,
 [string]$HostReceiptCms,
 [string]$ChainPlanJson,
 [string]$ParameterUpdateJson,
 [ValidatePattern('^[a-f0-9]{64}$')][string]$ChainPlanSha256,
 [switch]$IsolatedProcess
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
function Need([bool]$Ok,[string]$Message) { if(-not $Ok){throw $Message} }
function Assert-V3EntryTaskMode([string]$Operation,[string]$State,[bool]$HasPlan,[bool]$HasId,[bool]$HasAdmission) {
 if($Operation -ceq 'Prepare'){
  Need ($State -cin @('Running','Ready') -and -not $HasPlan -and -not $HasAdmission -and -not $HasId) 'V3_ENTRY_PREPARE_REQUIRES_SUPPORTED_PREDECESSOR'
 }
 if($Operation -ceq 'Update'){
  Need ($State -cin @('Running','Ready')) 'V3_ENTRY_NATIVE_PREDECESSOR_STATE_HOLD'
  if($State -ceq 'Ready' -and $HasPlan){
   Need $HasId 'V3_ENTRY_FAILED_PREDECESSOR_REQUIRES_VALIDATED_RECOVERY_PLAN_AND_RELEASE_ID'
  }
  # Without a supplied plan the native coordinator prepares exact originals,
  # waits for independent repair review and obtains personal package authority.
  if($HasAdmission){Need $HasPlan 'V3_ENTRY_ADMISSION_REQUIRES_PRECOMMIT_PLAN'}
 }
}

function Get-V3EntryCommittedResumePhase([string[]]$Markers) {
 if('cas.attempted' -cnotin $Markers -or
    @($Markers | Where-Object {$_ -cin @('activate.attempted','rollback.attempted',
      'same-series.restore.attempted','same-series.restore.completed')}).Count){return ''}
 $initialStop='stop.attempted' -cin $Markers -or 'stop.completed' -cin $Markers
 $sameSeriesStop='same-series.stop.attempted' -cin $Markers -or 'same-series.stop.completed' -cin $Markers
 $prepareAttempted='same-series.prepare.attempted' -cin $Markers
 $prepared='same-series.prepare.completed' -cin $Markers
 if($initialStop -and $sameSeriesStop){return ''}
 if($sameSeriesStop -and 'same-series.stop.attempted' -cin $Markers -and 'same-series.stop.completed' -cin $Markers){
  if(-not $prepareAttempted -and -not $prepared){return 'PaperSameSeriesPrepareStart'}
  if($prepareAttempted -and $prepared){return 'PaperActivate'}
 }
 if($initialStop -and 'stop.attempted' -cin $Markers -and 'stop.completed' -cin $Markers -and
    -not $prepareAttempted -and -not $prepared){return 'PaperActivate'}
 return ''
}

$source=Split-Path $PSScriptRoot -Parent
Need ($env:OS -ceq 'Windows_NT' -and [Environment]::UserInteractive -and $env:GITHUB_ACTIONS -ne 'true') 'V3_ENTRY_INTERACTIVE_WINDOWS_REQUIRED'
$head=@(& git -C $source rev-parse HEAD)
Need ($LASTEXITCODE -eq 0 -and $head.Count -eq 1 -and ([string]$head[0]).Trim() -ceq $ReleaseCommit) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
$dirty=@(& git -C $source status --porcelain --untracked-files=normal)
Need ($LASTEXITCODE -eq 0 -and $dirty.Count -eq 0) 'V3_ENTRY_CLEAN_CHECKOUT_REQUIRED'
if($Mode -in @('Notebook','Stage','Prepare','Update')){
 Need (-not ($Phase -or $ApprovalJson -or $ApprovalCms -or $PaperPlanJson -or $RuntimeSpecJson -or
  $HostReceiptJson -or $HostReceiptCms -or $ChainPlanJson -or $ChainPlanSha256 -or $ParameterUpdateJson)) 'V3_ENTRY_NATIVE_INPUTS_OUTSIDE_MODE'
}
if($Mode -ceq 'Notebook'){
 Need ($env:COMPUTERNAME -ine 'MINI-PC' -and [bool]$ReleaseId -and -not $PrecommitPlan -and -not $AdmissionJson) 'V3_ENTRY_INDEPENDENT_NOTEBOOK_AND_RELEASE_ID_REQUIRED'
 $params=@{Mode='PaperRoutineUpdateNotebook';PackageRoot=$source;ExpectedReleaseCommit=$ReleaseCommit;
  RoutineReleaseId=$ReleaseId;RoutineNotebookStageFromHandoff=$true;ChainWaitSeconds=$WaitSeconds}
 if($PrecommitSha256){$params.ExpectedPrecommitPlanSha256=$PrecommitSha256}
 if($AdmissionSha256){$params.ExpectedAuthorityAdmissionSha256=$AdmissionSha256}
 if($CaFile){$params.CaFile=$CaFile}
 & (Join-Path $source 'tools/v3-one-time-release.ps1') @params
 return
}
Need (((-not $PrecommitPlan -or $PrecommitSha256) -and (-not $PrecommitSha256 -or $PrecommitPlan -or ($Mode -cin @('Update','Resume') -and $ReleaseId))) -and ([bool]$AdmissionJson -eq [bool]$AdmissionSha256)) 'V3_ENTRY_EXACT_INPUT_PAIR_REQUIRED'
Need ($env:COMPUTERNAME -ceq 'MINI-PC') 'V3_ENTRY_ORIGINAL_MINIPC_REQUIRED'
$principal=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
Need ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) 'V3_ENTRY_EXISTING_ADMIN_OPERATOR_REQUIRED'
$trading='C:\Users\ADMIN\Trading'
$stage=Join-Path $trading ('Staging\V3Paper-INACTIVE-'+$ReleaseCommit.Substring(0,12))
if($Mode -ceq 'Resume'){
 Need ([bool]$ReleaseId -and -not ($PrecommitPlan -or $ChainPlanJson -or $ChainPlanSha256 -or $ParameterUpdateJson)) 'V3_ENTRY_RESUME_RELEASE_ID_REQUIRED'
 if(-not $Phase){
  Need (-not ($ApprovalJson -or $ApprovalCms -or $PaperPlanJson -or $RuntimeSpecJson -or
   $HostReceiptJson -or $HostReceiptCms)) 'V3_ENTRY_RESUME_EXACT_PHASE_REQUIRED'
 }
 $prefix=Join-Path (Join-Path $trading 'State') $ReleaseId
 $local=Join-Path $trading ('Staging\V3Routine-'+$ReleaseId)
 $rollbackArchive=Join-Path (Split-Path $prefix -Parent) ('v3-experimental-paper-old-intake-fence.json.'+$ReleaseId+'.rollback')
 $suffixes=@('epoch.attempted','install.attempted','prepare.attempted','seal.attempted',
  'stop.attempted','stop.completed','same-series.stop.attempted','same-series.stop.completed',
  'cas.attempted','cas.returned','same-series.prepare.attempted','same-series.prepare.completed',
  'activate.attempted','same-series.restore.attempted','same-series.restore.completed','rollback.attempted')
 $markers=@($suffixes | Where-Object {Test-Path -LiteralPath ($prefix+'.'+$_+'.json')})
 $epochMarkers=@(Get-ChildItem -LiteralPath (Split-Path $prefix -Parent) -Filter ($ReleaseId+'.*.epoch.attempted.json') -File)
 $hasEffects=$markers.Count -gt 0 -or $epochMarkers.Count -gt 0 -or (Test-Path -LiteralPath $local)
 $completed='NONE_CONFIRMED'
 $action='CHECK_EXISTING_PREPARATION'
 if($hasEffects){
  $action='SIGNED_PAPER_RESUME_READBACK_REQUIRED_NO_REPLAY'
  if('rollback.attempted' -cin $markers -and (Test-Path -LiteralPath $rollbackArchive -PathType Leaf)){$completed='ROLLBACK_ARCHIVE_RECORDED'}
  elseif('same-series.restore.completed' -cin $markers){$completed='RESTORE_COMPLETED'}
  elseif('same-series.prepare.completed' -cin $markers){$completed='DISABLED_SUCCESSOR_PREPARED'}
  elseif('cas.returned' -cin $markers){$completed='CAS_RETURN_RECORDED'}
  elseif('same-series.stop.completed' -cin $markers -or 'stop.completed' -cin $markers){$completed='STOP_COMPLETED'}
  $operationPath=Join-Path $local 'operation-observation.json'
  if('activate.attempted' -cin $markers -and (Test-Path -LiteralPath $operationPath -PathType Leaf)){
   $recordItem=Get-Item -LiteralPath $operationPath -Force
   Need ($recordItem.Length -gt 0 -and $recordItem.Length -le 65536 -and
    -not [bool]($recordItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_RESUME_OPERATION_FILE_HOLD'
   $record=Get-Content -LiteralPath $operationPath -Raw | ConvertFrom-Json
   Need ([string]$record.kind -ceq 'V3_ROUTINE_ORIGINALHOST_OPERATION_OBSERVATION_V1' -and
    [string]$record.release_id -ceq $ReleaseId -and [string]$record.release_commit -ceq $ReleaseCommit) 'V3_ENTRY_RESUME_OPERATION_IDENTITY_HOLD'
   $completed='NATIVE_START_RECORDED'
  }
 }
 $prepared=$null
 if(-not $hasEffects){
  $mapping=@(Get-SmbShare -Name 'Mistral_450' -ErrorAction Stop)
  Need ($mapping.Count -eq 1 -and [string]$mapping[0].Path -cmatch '^[A-Za-z]:\\') 'V3_ENTRY_RESUME_MISTRAL_MAPPING_HOLD'
  $handoff=Join-Path (Join-Path ([string]$mapping[0].Path) 'V3-PR682-Authority-Handoff') $ReleaseId
  $prep=Join-Path ($handoff+'-READONLY-PREPARATION') 'preparation.completed.json'
  if(-not $hasEffects -and (Test-Path -LiteralPath $handoff)){
   $hasEffects=$true
   $action='SIGNED_PAPER_RESUME_READBACK_REQUIRED_NO_REPLAY'
  }
  if(-not $hasEffects -and (Test-Path -LiteralPath $prep -PathType Leaf)){
   $item=Get-Item -LiteralPath $prep -Force
   Need ($item.Length -gt 0 -and $item.Length -le 16384 -and
    -not [bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_RESUME_PREPARATION_FILE_HOLD'
   $prepared=Get-Content -LiteralPath $prep -Raw | ConvertFrom-Json
   Need ([string]$prepared.release_id -ceq $ReleaseId -and [string]$prepared.release_commit -ceq $ReleaseCommit) 'V3_ENTRY_RESUME_PREPARATION_IDENTITY_HOLD'
   $completed=[string]$prepared.status
   if($completed -ceq 'VALIDATED_UNSIGNED_COMBINED_RELEASE_READY'){
    $action='RESUME_WITH_EXACT_PRECOMMIT_SHA256'
   }
  }
 }
 $nextPhase=''
 if('activate.attempted' -cnotin $markers -and
    'same-series.restore.attempted' -cnotin $markers -and 'same-series.restore.completed' -cnotin $markers -and
    'rollback.attempted' -cnotin $markers){
  if('cas.attempted' -cin $markers -and 'cas.returned' -cin $markers){
   $nextPhase=Get-V3EntryCommittedResumePhase $markers
  }elseif('same-series.stop.attempted' -cin $markers -and 'same-series.stop.completed' -cin $markers -and
          'cas.attempted' -cnotin $markers -and 'cas.returned' -cnotin $markers -and
          'same-series.prepare.attempted' -cnotin $markers -and 'same-series.prepare.completed' -cnotin $markers){
   $nextPhase='PaperSameSeriesRebind'
  }
 }
 if($Phase){
  $terminalBoundary=@('activate.attempted','rollback.attempted','same-series.restore.attempted','same-series.restore.completed') |
   Where-Object {$_ -cin $markers}
  $initialPhase=''
  $receiptState=''
  if($Phase -cin @('InstallPaperCas','PaperPrepare','PaperStop','PaperSealEpoch','PaperCas','PaperRollback',
    'PaperSameSeriesPrepareStart','PaperActivate')){
   Need ($HostReceiptJson -and $HostReceiptCms) 'V3_ENTRY_RESUME_EXISTING_SIGNED_READER_REQUIRED'
   $receiptItem=Get-Item -LiteralPath $HostReceiptJson -Force
   Need (-not $receiptItem.PSIsContainer -and $receiptItem.Length -gt 0 -and $receiptItem.Length -le 65536 -and
    -not [bool]($receiptItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_RESUME_READER_FILE_HOLD'
   $receipt=Get-Content -LiteralPath $HostReceiptJson -Raw | ConvertFrom-Json
   $receiptState=[string]$receipt.state
   if($receiptState -ceq 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' -and @($terminalBoundary).Count -eq 0 -and
      'cas.attempted' -cin $markers){
    # A missing CAS return is not a new CAS authorization. The native
    # continuation verifies the signed successor against the attempted latch.
    $nextPhase=Get-V3EntryCommittedResumePhase $markers
   }
   if(@($terminalBoundary).Count -eq 0 -and 'cas.attempted' -cnotin $markers -and 'cas.returned' -cnotin $markers -and
      'same-series.stop.attempted' -cnotin $markers -and 'same-series.prepare.attempted' -cnotin $markers){
    switch -CaseSensitive ([string]$receipt.state){
     'INSTALL_APPROVED_OLD_ONLY_NO_ATTEMPTS' {
      if('install.attempted' -cnotin $markers -and 'prepare.attempted' -cnotin $markers -and
         'stop.attempted' -cnotin $markers -and 'seal.attempted' -cnotin $markers){$initialPhase='InstallPaperCas'}
     }
     'PRESTOP_INHIBITED_OLD_ONLY_NO_ATTEMPTS' {
      if('stop.attempted' -cnotin $markers -and 'seal.attempted' -cnotin $markers){
       if('prepare.attempted' -cnotin $markers){$initialPhase='PaperPrepare'}
       elseif(Test-Path -LiteralPath ($prefix+'.v3-disabled.xml') -PathType Leaf){$initialPhase='PaperStop'}
      }
     }
     'STOP_CONFIRMED_INTENT_COMMITTED' {
      if('stop.completed' -cin $markers -and 'seal.attempted' -cnotin $markers){$initialPhase='PaperSealEpoch'}
     }
     'SEALED_INTENT_INHIBIT_STOP_CONFIRMED' {
      if('stop.completed' -cin $markers -and 'seal.attempted' -cin $markers){$initialPhase='PaperCas'}
     }
     'PRECAS_ABORT_SEALED_OLD_ONLY_ZERO_ATTEMPTS' {
      if('prepare.attempted' -cin $markers -and
         ('stop.attempted' -cnotin $markers -or 'stop.completed' -cin $markers) -and
         -not (Test-Path -LiteralPath $rollbackArchive)){$initialPhase='PaperRollback'}
     }
    }
   }
  }
  $openEpoch=$Phase -ceq 'PaperOpenEpoch' -and -not $hasEffects -and $null -eq $prepared
  $restoreBeforeCas=$Phase -ceq 'PaperSameSeriesRestore' -and $nextPhase -ceq 'PaperSameSeriesRebind'
  Need ($openEpoch -or $restoreBeforeCas -or ($initialPhase -and $Phase -ceq $initialPhase) -or
   ($hasEffects -and ($Phase -ceq 'PaperResume' -or ($nextPhase -and $Phase -ceq $nextPhase)))) 'V3_ENTRY_RESUME_PHASE_UNCONFIRMED_NO_REPLAY'
  Need ($ApprovalJson -and $ApprovalCms -and $AdmissionJson -and $PaperPlanJson -and
   ($openEpoch -or ($HostReceiptJson -and $HostReceiptCms)) -and -not $PrecommitSha256) 'V3_ENTRY_RESUME_EXISTING_SIGNED_PHASE_INPUTS_REQUIRED'
  $approvalItem=Get-Item -LiteralPath $ApprovalJson -Force
  Need (-not $approvalItem.PSIsContainer -and $approvalItem.Length -gt 0 -and $approvalItem.Length -le 1048576 -and
   -not [bool]($approvalItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_RESUME_APPROVAL_FILE_HOLD'
  $approval=Get-Content -LiteralPath $ApprovalJson -Raw | ConvertFrom-Json
  Need ([string]$approval.release_id -ceq $ReleaseId -and [string]$approval.release_commit -ceq $ReleaseCommit) 'V3_ENTRY_RESUME_APPROVAL_RELEASE_HOLD'
  # Native dispatch authenticates CMS, rechecks original receipts and writes
  # its existing immutable attempted latch before any effect.
  $ReleaseId=''
 }elseif($null -ne $prepared -and $completed -ceq 'VALIDATED_UNSIGNED_COMBINED_RELEASE_READY' -and $PrecommitSha256){
  $Mode='Update'
 }else{
  $nextMode='Resume'
  if($nextPhase){$action='RESUME_WITH_EXISTING_SIGNED_PHASE'}
  elseif($completed -cin @('ROLLBACK_ARCHIVE_RECORDED','RESTORE_COMPLETED')){
   $nextMode='Restart'
   $action='VERIFY_RESTORED_RUNTIME; USE_RESTART_ONLY_IF_NATIVE_CHECKS_PERMIT'
  }
  [ordered]@{release_id=$ReleaseId;release_commit=$ReleaseCommit;last_local_record=$completed;
   next_action=$action;next_mode=$nextMode;next_phase=$nextPhase;readback_mode='Resume';readback_phase='PaperResume';
   native_markers=$markers;epoch_attempts=$epochMarkers.Count;production_replayed=$false} | ConvertTo-Json -Compress
  return
 }
}
$routes=@{
 Start=@('PaperRoutineRestart','PaperActivate')
 Stop=@('PaperRoutineStop','PaperStop','PaperSameSeriesStop')
 Restart=@('PaperRoutineRestart')
 Install=@('Stage','PaperPrepare','PaperOpenEpoch','PaperSealEpoch','InstallPaperCas','PaperCas','PaperActivate')
 Reinstall=@('PaperSameSeriesChain')
 Parameters=@('PaperStagePositionParameters')
 Resume=@('PaperResume','PaperOpenEpoch','InstallPaperCas','PaperPrepare','PaperStop','PaperSealEpoch','PaperCas',
  'PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperActivate','PaperRollback','PaperSameSeriesRestore')
 Restore=@('PaperSameSeriesRestore','PaperPostArchiveRestore','PaperResume')
 Rollback=@('PaperRollback')
}
if($routes.ContainsKey($Mode)){
 $allowed=$routes[$Mode]
 $nativeMode=if($Phase){$Phase}else{$allowed[0]}
 Need ($nativeMode -cin $allowed) 'V3_ENTRY_PHASE_OUTSIDE_OPERATION'
 Need (-not $ReleaseId -and -not $PrecommitPlan -and -not $PrecommitSha256) 'V3_ENTRY_UPDATE_INPUTS_OUTSIDE_MODE'
 if($nativeMode -ceq 'Stage'){
  Need (-not ($ApprovalJson -or $ApprovalCms -or $PaperPlanJson -or $RuntimeSpecJson -or $HostReceiptJson -or
   $HostReceiptCms -or $ChainPlanJson -or $ChainPlanSha256 -or $ParameterUpdateJson -or $AdmissionJson -or $CaFile)) 'V3_ENTRY_STAGE_INPUT_SCOPE_HOLD'
  & (Join-Path $source 'tools/stage-minipc-v3-paper-inactive.ps1') -SourceRoot $source -ExpectedSourceSha $ReleaseCommit -TradingRoot $trading -Stage -CanonicalGitBytes -Confirm 'V3_SOURCE_ONLY_INACTIVE_NO_TASKS'
  return
 }
 $operator=Join-Path $stage 'tools/v3-one-time-release.ps1'
 Need (Test-Path -LiteralPath $operator -PathType Leaf) 'V3_ENTRY_EXISTING_NATIVE_PACKAGE_REQUIRED'
 $stageItem=Get-Item -LiteralPath $stage -Force
 Need ($stageItem.PSIsContainer -and -not [bool]($stageItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_STAGE_PATH_HOLD'
 $operatorItem=Get-Item -LiteralPath $operator -Force
 Need (-not [bool]($operatorItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_NATIVE_OPERATOR_PATH_HOLD'
 $expectedBlob=@(& git -C $source rev-parse ("${ReleaseCommit}:tools/v3-one-time-release.ps1"))
 Need ($LASTEXITCODE -eq 0 -and $expectedBlob.Count -eq 1) 'V3_ENTRY_NATIVE_SOURCE_PIN_HOLD'
 $actualBlob=@(& git -C $source hash-object --no-filters -- $operator)
 Need ($LASTEXITCODE -eq 0 -and $actualBlob.Count -eq 1 -and $actualBlob[0] -ceq $expectedBlob[0]) 'V3_ENTRY_NATIVE_SOURCE_PIN_HOLD'
 $params=@{Mode=$nativeMode;PackageRoot=$stage;ExpectedReleaseCommit=$ReleaseCommit}
 foreach($key in @('ApprovalJson','ApprovalCms','PaperPlanJson','RuntimeSpecJson','HostReceiptJson','HostReceiptCms','ChainPlanJson','ParameterUpdateJson','CaFile')){
  $value=Get-Variable -Name $key -ValueOnly
  if($value){$params[$key]=$value}
 }
 if($AdmissionJson){$params.AuthorityAdmissionJson=$AdmissionJson;$params.ExpectedAuthorityAdmissionSha256=$AdmissionSha256}
 if($ChainPlanSha256){$params.ExpectedChainPlanSha256=$ChainPlanSha256}
 if($nativeMode -ceq 'PaperSameSeriesChain'){$params.ChainWaitSeconds=$WaitSeconds}
 if($Mode -ceq 'Resume' -and $nativeMode -ceq 'PaperResume'){
  $wire=@(& $operator @params)
  Need ($wire.Count -eq 1) 'V3_ENTRY_RESUME_READBACK_OUTPUT_HOLD'
  $readback=$wire[0] | ConvertFrom-Json
  Need ([string]$readback.kind -ceq 'V3_PAPER_RESUME_READBACK_V1' -and
   $readback.automatic_retry -eq $false) 'V3_ENTRY_RESUME_READBACK_OUTPUT_HOLD'
  $recoveryMode='Resume'
  $recoveryPhase=''
  $recoveryAction='OBTAIN_CONSISTENT_SIGNED_ORIGINALHOST_AND_CLOUD_STATE'
  $boundary=@('rollback.attempted','same-series.restore.attempted','same-series.restore.completed') |
   Where-Object {$_ -cin $markers}
  if(@($boundary).Count -eq 0){
   switch -CaseSensitive ([string]$readback.independent_state){
    'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' {
     if($readback.cas_attempted -eq $true -and 'cas.attempted' -cin $markers){
      if('activate.attempted' -cin $markers){
       $recoveryAction='VERIFY_EXISTING_WRITER; USE_RESTART_ONLY_IF_NATIVE_CHECKS_PERMIT'
       $recoveryMode='Restart'
      }else{$recoveryPhase=Get-V3EntryCommittedResumePhase $markers}
     }
    }
    'PRECAS_ABORT_SEALED_OLD_ONLY_ZERO_ATTEMPTS' {
     if($readback.cas_attempted -eq $false -and 'cas.attempted' -cnotin $markers -and
        'cas.returned' -cnotin $markers -and 'activate.attempted' -cnotin $markers -and
        'prepare.attempted' -cin $markers -and 'same-series.stop.attempted' -cnotin $markers -and
        ('stop.attempted' -cnotin $markers -or 'stop.completed' -cin $markers) -and
        -not (Test-Path -LiteralPath $rollbackArchive)){
      $recoveryPhase='PaperRollback'
     }
    }
   }
  }
  if($recoveryPhase){$recoveryAction='USE_EXISTING_SIGNED_PHASE_INPUTS'}
  [ordered]@{kind=$readback.kind;independent_state=$readback.independent_state;cas_attempted=$readback.cas_attempted;
   next_action=$recoveryAction;next_mode=$recoveryMode;next_phase=$recoveryPhase;automatic_retry=$false;
   paper_operational_claimed=$false} | ConvertTo-Json -Compress
  return
 }
 if($nativeMode -in @('PaperRoutineRestart','PaperRoutineStop','PaperStagePositionParameters','PaperResume')){
  & $operator @params
  return
 }
 $params.PostgresPassword=Read-Host 'Bestehendes Postgres-Passwort (wird nicht gespeichert)' -AsSecureString
 try{& $operator @params}finally{$params.PostgresPassword.Dispose()}
 return
}
$task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
Need (@($task.Actions).Count -eq 1) 'V3_ENTRY_SINGLE_ACTION_REQUIRED'
$hb=Get-Content -LiteralPath (Join-Path $trading 'State\v3-paper-single-writer-heartbeat.json') -Raw | ConvertFrom-Json
$series=[string]$hb.series_id
Need ($series -cmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$') 'V3_ENTRY_ORIGINAL_SERIES_REQUIRED'
Assert-V3EntryTaskMode $Mode ([string]$task.State) ([bool]($PrecommitPlan -or $PrecommitSha256)) ([bool]$ReleaseId) ([bool]$AdmissionJson)
if($PrecommitPlan){
 Need ((Get-FileHash -LiteralPath $PrecommitPlan -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $PrecommitSha256) 'V3_ENTRY_PRECOMMIT_HASH_HOLD'
 $plan=Get-Content -LiteralPath $PrecommitPlan -Raw | ConvertFrom-Json
 Need ([string]$plan.repo_sha -ceq $ReleaseCommit -and [string]$plan.series_id -ceq $series) 'V3_ENTRY_PRECOMMIT_SCOPE_HOLD'
}
if($AdmissionJson){
 Need ((Get-FileHash -LiteralPath $AdmissionJson -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $AdmissionSha256) 'V3_ENTRY_ADMISSION_HASH_HOLD'
}
if(-not (Test-Path -LiteralPath $stage)){
 & (Join-Path $source 'tools/stage-minipc-v3-paper-inactive.ps1') -SourceRoot $source -ExpectedSourceSha $ReleaseCommit -TradingRoot $trading -Stage -CanonicalGitBytes -RoutineSeriesId $series -Confirm 'V3_SOURCE_ONLY_INACTIVE_NO_TASKS'
}else{
 # Reuse only completed, hash-consistent stage evidence. Native operator still
 # verifies the original signed inventory; an incomplete stage is never repaired.
 $item=Get-Item -LiteralPath $stage -Force
 Need ($item.PSIsContainer -and -not [bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_STAGE_PATH_HOLD'
 $manifest=Join-Path $stage 'v3-paper-inactive-source-manifest.json'
 $m=Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
 Need ([string]$m.source_git_sha -ceq $ReleaseCommit -and [string]$m.status -ceq 'STAGED_INACTIVE_CODE_ONLY_NOT_INSTALLED') 'V3_ENTRY_EXISTING_STAGE_IDENTITY_HOLD'
 $evidence=Join-Path (Split-Path $stage -Parent) ('V3R7-NACHWEISE-'+$ReleaseCommit.Substring(0,12))
 $identity=Get-Content -LiteralPath (Join-Path $evidence 'runtime-identity.json') -Raw | ConvertFrom-Json
 $meta=Get-Content -LiteralPath (Join-Path $evidence 'research\routine-current-regression-source.json') -Raw | ConvertFrom-Json
 $pin=(Get-FileHash -LiteralPath $manifest -Algorithm SHA256).Hash.ToLowerInvariant()
 $logpin=(Get-FileHash -LiteralPath (Join-Path $evidence 'research\routine-current-regression.txt') -Algorithm SHA256).Hash.ToLowerInvariant()
 Need ($identity.repo_sha -ceq $ReleaseCommit -and $identity.successor_series_id -ceq $series -and $identity.code_identity.source_manifest_sha256 -ceq $pin -and $meta.source_commit -ceq $ReleaseCommit -and $meta.manifest_sha256 -ceq $pin -and $meta.output_sha256 -ceq $logpin) 'V3_ENTRY_EXISTING_STAGE_EVIDENCE_HOLD'
 Write-Host 'MINIPC: vorhandenes Staging und gebundene Nachweise werden weiterverwendet.'
}
if($Mode -ceq 'Stage'){return}
$operator=Join-Path $stage 'tools/v3-one-time-release.ps1'
if($Mode -ceq 'Prepare'){
 & $operator -Mode PaperRoutinePrepare -PackageRoot $stage -ExpectedReleaseCommit $ReleaseCommit
 return
}
# The current source stage is already hash-verified above. Fail before
# opening the Notebook handoff if the release test output cannot cover the
# operational changes checked by the independent reviewer.
$releaseEvidence=Join-Path (Split-Path $stage -Parent) ('V3R7-NACHWEISE-'+$ReleaseCommit.Substring(0,12))
$logPath=Join-Path $releaseEvidence 'research\routine-current-regression.txt'
$logItem=Get-Item -LiteralPath $logPath -Force
Need (-not $logItem.PSIsContainer -and $logItem.Length -gt 0 -and $logItem.Length -le 262144 -and
 -not [bool]($logItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_OPERATION_EVIDENCE_FILE_HOLD'
$log=Get-Content -LiteralPath $logPath -Raw
foreach($test in @('test_exact_current_writer','test_pid_reuse_does_not_carry_stop_across_start',
 'test_wrong_runtime_or_malformed_request_is_ignored','test_outage_then_recovery_then_controlled_stop_after_ack',
 'test_supervisor_respects_controlled_stop','test_resume_selection_no_replay')){
 $pattern='(?m)^'+[regex]::Escape($test)+' \([^\r\n]+\) \.\.\. ok\r?
Write-Host ('Gemeinsamer Vorgang / Notebook ReleaseId: '+$ReleaseId)
$params=@{Mode='PaperRoutineUpdate';PackageRoot=$stage;ExpectedReleaseCommit=$ReleaseCommit;RoutineReleaseId=$ReleaseId;ChainWaitSeconds=$WaitSeconds}
if($PrecommitPlan){$params.PaperPlanJson=$PrecommitPlan}
if($PrecommitSha256){$params.ExpectedPrecommitPlanSha256=$PrecommitSha256}
if($AdmissionJson){$params.AuthorityAdmissionJson=$AdmissionJson;$params.ExpectedAuthorityAdmissionSha256=$AdmissionSha256}
if($CaFile){$params.CaFile=$CaFile}
# Keep the password in the interactive Mini-PC process.
$params.PostgresPassword=Read-Host 'Bestehendes Postgres-Passwort (wird nicht gespeichert)' -AsSecureString
try{& $operator @params}finally{$params.PostgresPassword.Dispose()}

 Need ([regex]::Matches($log,$pattern).Count -eq 1) ('V3_ENTRY_OPERATION_EVIDENCE_MISSING: '+$test)
}
if(-not $ReleaseId){$ReleaseId='V3-ONETIME-'+[guid]::NewGuid().ToString('N')}
Write-Host ('Gemeinsamer Vorgang / Notebook ReleaseId: '+$ReleaseId)
$params=@{Mode='PaperRoutineUpdate';PackageRoot=$stage;ExpectedReleaseCommit=$ReleaseCommit;RoutineReleaseId=$ReleaseId;ChainWaitSeconds=$WaitSeconds}
if($PrecommitPlan){$params.PaperPlanJson=$PrecommitPlan}
if($PrecommitSha256){$params.ExpectedPrecommitPlanSha256=$PrecommitSha256}
if($AdmissionJson){$params.AuthorityAdmissionJson=$AdmissionJson;$params.ExpectedAuthorityAdmissionSha256=$AdmissionSha256}
if($CaFile){$params.CaFile=$CaFile}
# Keep the password in the interactive Mini-PC process.
$params.PostgresPassword=Read-Host 'Bestehendes Postgres-Passwort (wird nicht gespeichert)' -AsSecureString
try{& $operator @params}finally{$params.PostgresPassword.Dispose()}
