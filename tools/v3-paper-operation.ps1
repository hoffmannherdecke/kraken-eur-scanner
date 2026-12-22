# Single interactive entry to the existing V3 Paper release operators.
# No runtime authority, new service, scheduler, retries or alternate release path.
[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][ValidateSet('Start','Stop','Restart','Install','Reinstall','Update','Parameters','Resume','Restore','Rollback','Notebook','RepairObserver','InstallStatusSync','UninstallStatusSync','InstallRuntimeSupervisor')][string]$Mode,
 [string]$ParameterContractJson,
 [string]$CaFile,
 [switch]$RollbackReadOnly,
 [switch]$FixedEntry
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if($RollbackReadOnly -and $Mode -cne 'Rollback'){throw 'V3_ROLLBACK_READONLY_MODE_REQUIRED'}
if($PSBoundParameters.ContainsKey('ParameterContractJson') -and $Mode -cne 'Parameters'){throw 'V3_PARAMETER_INPUTS_OUTSIDE_MODE'}
if($Mode -ceq 'Parameters' -and [string]::IsNullOrWhiteSpace($ParameterContractJson)){throw 'V3_ENTRY_PARAMETER_CONTRACT_INPUT_REQUIRED'}
function Need([bool]$Ok,[string]$Message) { if(-not $Ok){throw $Message} }
# Resolve the already provisioned project CA on each host before dispatch.
# Explicit CA selection remains supported; absent local CA retains system trust.
# The original release readers/writers validate the file and use verify-full.
function Get-V3EntryCaFile([string]$Mode,[string]$Requested) {
 if($Requested -or $Mode -cnotin @('Install','Reinstall','Update','Notebook','Resume','Restore','Rollback')){return $Requested}
 $projectCa=Join-Path $env:USERPROFILE 'Downloads\prod-ca-2021.crt'
 if(Test-Path -LiteralPath $projectCa -PathType Leaf -ErrorAction Stop){return $projectCa}
 return ''
}
function Get-V3EntryCommittedResumePhase([string[]]$Markers) {
 if('cas.attempted' -cnotin $Markers -or 'cas.returned' -cnotin $Markers -or 'cas.not-executed' -cin $Markers -or
    @($Markers | Where-Object {$_ -cin @('activate.attempted','rollback.attempted',
      'same-series.restore.attempted','same-series.restore.completed')}).Count){return ''}
 $initialStop='stop.attempted' -cin $Markers -or 'stop.completed' -cin $Markers
 $sameSeriesStop='same-series.stop.attempted' -cin $Markers -or 'same-series.stop.completed' -cin $Markers
 $prepareAttempted='same-series.prepare.attempted' -cin $Markers
 $prepared='same-series.prepare.completed' -cin $Markers
 if($initialStop -and $sameSeriesStop){return ''}
 if($sameSeriesStop -and 'same-series.stop.attempted' -cin $Markers -and 'same-series.stop.completed' -cin $Markers -and
    'cas.returned' -cin $Markers){
  if(-not $prepareAttempted -and -not $prepared){return 'PaperSameSeriesPrepareStart'}
  if($prepareAttempted -and $prepared){return 'PaperActivate'}
 }
 if($initialStop -and 'stop.attempted' -cin $Markers -and 'stop.completed' -cin $Markers -and
    -not $prepareAttempted -and -not $prepared){return 'PaperActivate'}
 return ''
}

$source=Split-Path $PSScriptRoot -Parent
Need ($env:OS -ceq 'Windows_NT' -and [Environment]::UserInteractive -and $env:GITHUB_ACTIONS -ne 'true') 'V3_ENTRY_INTERACTIVE_WINDOWS_REQUIRED'
$manifestPath=Join-Path $source 'v3-paper-inactive-source-manifest.json'
$installed=Test-Path -LiteralPath $manifestPath -PathType Leaf
$authorizationModulePath=Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1'
Import-Module $authorizationModulePath -ErrorAction Stop
if($installed){
 $manifestBytes=Read-V3ReleaseLocalBytes $manifestPath 131072
 $manifest=([Text.Encoding]::UTF8.GetString($manifestBytes)) | ConvertFrom-Json
 $ReleaseCommit=[string]$manifest.source_git_sha
 Need ($ReleaseCommit -cmatch '^[a-f0-9]{40}$') 'V3_ENTRY_INSTALLED_SOURCE_HOLD'
 $parent=if($Mode -ceq 'Notebook'){Join-Path $env:USERPROFILE 'Downloads'}else{'C:\Users\ADMIN\Trading\Staging'}
 Need ($source -ceq (Join-Path $parent ('V3Paper-INACTIVE-'+$ReleaseCommit.Substring(0,12)))) 'V3_ENTRY_INSTALLED_SOURCE_HOLD'
 . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
 $pins=Read-V3SameSeriesStage $source ([pscustomobject]@{
  repo_sha=$ReleaseCommit;manifest_sha256=(Get-V3ReleaseSha256 $manifestBytes)})
 Need ($pins.ContainsKey('tools/v3-paper-operation.ps1') -and $pins.ContainsKey('tools/v3-one-time-release.ps1')) 'V3_ENTRY_INSTALLED_OPERATOR_HOLD'
}else{
 $pins=$null
 $head=@(& git -C $source rev-parse HEAD)
 Need ($LASTEXITCODE -eq 0 -and $head.Count -eq 1) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 $ReleaseCommit=([string]$head[0]).Trim()
 Need ($ReleaseCommit -cmatch '^[a-f0-9]{40}$') 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 $dirty=@(& git -C $source status --porcelain --untracked-files=normal)
 Need ($LASTEXITCODE -eq 0 -and $dirty.Count -eq 0) 'V3_ENTRY_CLEAN_CHECKOUT_REQUIRED'
}
$WaitSeconds=1800
$CaFile=Get-V3EntryCaFile $Mode $CaFile
if($Mode -ceq 'Notebook'){
 Need ($env:COMPUTERNAME -ine 'MINI-PC') 'V3_ENTRY_INDEPENDENT_NOTEBOOK_REQUIRED'
 $params=@{Mode='PaperRoutineUpdateNotebook';PackageRoot=$source;ExpectedReleaseCommit=$ReleaseCommit;
  RoutineNotebookStageFromHandoff=$true;ChainWaitSeconds=$WaitSeconds}
 if($CaFile){$params.CaFile=$CaFile}
 if($FixedEntry -and -not $installed){$params.FixedNotebookEntry=$true}
 Need (Test-Path -LiteralPath 'M:\' -PathType Container -ErrorAction SilentlyContinue) 'V3_ENTRY_EXISTING_MISTRAL_SHARE_UNREACHABLE'
 & (Join-Path $source 'tools/v3-one-time-release.ps1') @params
 return
}
Need ($env:COMPUTERNAME -ceq 'MINI-PC') 'V3_ENTRY_ORIGINAL_MINIPC_REQUIRED'
$principal=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
Need ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) 'V3_ENTRY_EXISTING_ADMIN_OPERATOR_REQUIRED'
$trading='C:\Users\ADMIN\Trading'
switch -CaseSensitive ($Mode){
 'InstallRuntimeSupervisor' {
  & (Join-Path $PSScriptRoot 'install-minipc-runtime-supervisor.ps1') -TradingRoot $trading
  return
 }
 'RepairObserver' {
  & (Join-Path $PSScriptRoot 'repair-minipc-v3-observer-28h-health-signal.ps1') -TradingRoot $trading -Execute
  return
 }
 'InstallStatusSync' {
  & (Join-Path $PSScriptRoot 'install-minipc-status-sync.ps1') -TradingRoot $trading
  return
 }
 'UninstallStatusSync' {
  & (Join-Path $PSScriptRoot 'uninstall-minipc-status-sync.ps1') -TradingRoot $trading
  return
 }
}
# A registered writer means this is an installation into an existing V3
# runtime. Use the same native predecessor checks as Update, including for
# a disabled or inconsistent task. Never fall back to first-install staging
# after the existing runtime path refuses an operation.
if($Mode -cin @('Install','Reinstall')){
 $writer=@(Get-ScheduledTask -TaskPath '\' -ErrorAction Stop |
  Where-Object {$_.TaskName -ceq 'CryptoMiniPC-V3PaperSingleWriter'})
 Need ($writer.Count -le 1) 'V3_ENTRY_SINGLE_WRITER_TASK_REQUIRED'
 if($writer.Count -eq 1){$Mode='Update'}
 else{throw 'V3_ENTRY_EXISTING_WRITER_REQUIRED'}
}
# Source provenance only: the native CMS/confirmation gates still authorize effects.
function Get-V3EntryProtectedMerge {
 $repo='hoffmannherdecke/kraken-eur-scanner'
 $raw=@(& gh.exe api "repos/$repo/branches/main" --jq '{protected:.protected,sha:.commit.sha,tree:.commit.commit.tree.sha}')
 Need ($LASTEXITCODE -eq 0 -and $raw.Count -eq 1) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 $head=$raw[0]|ConvertFrom-Json
 Need ($head.protected -eq $true -and [string]$head.sha -cmatch '^[a-f0-9]{40}$' -and [string]$head.tree -cmatch '^[a-f0-9]{40}$') 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 $raw=@(& gh.exe api "repos/$repo/commits/$($head.sha)/pulls" --jq '[.[] | {merged_at,merge_commit_sha,base:.base.ref,repo:.base.repo.full_name,head:.head.sha}]')
 Need ($LASTEXITCODE -eq 0 -and $raw.Count -eq 1) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 $merged=@($raw[0]|ConvertFrom-Json|Where-Object {$_.merged_at -and $_.merge_commit_sha -ceq $head.sha -and $_.base -ceq 'main' -and $_.repo -ceq $repo})
 Need ($merged.Count -eq 1 -and [string]$merged[0].head -cmatch '^[a-f0-9]{40}$') 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 $tree=@(& gh.exe api "repos/$repo/git/commits/$($merged[0].head)" --jq '.tree.sha')
 Need ($LASTEXITCODE -eq 0 -and $tree.Count -eq 1 -and $tree[0] -ceq $head.tree) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 return $head
}
function Assert-V3EntryGitSourcePins([string]$Repo,[string]$Commit,[string]$Root,[string[]]$Paths) {
 foreach($path in $Paths){
  $file=Join-Path $Root $path
  $null=Read-V3ReleaseLocalBytes $file 1048576
  $expected=@(& git.exe -C $Repo rev-parse ($Commit+':'+$path))
  Need ($LASTEXITCODE -eq 0 -and $expected.Count -eq 1) 'V3_ENTRY_NATIVE_SOURCE_PIN_HOLD'
  $actual=@(& git.exe -C $Repo hash-object --no-filters -- $file)
  Need ($LASTEXITCODE -eq 0 -and $actual.Count -eq 1 -and $actual[0] -ceq $expected[0]) 'V3_ENTRY_NATIVE_SOURCE_PIN_HOLD'
 }
}
function Get-V3EntryReviewedCheckout([string]$Commit,[string]$Tree) {
 Need ($Commit -cmatch '^[a-f0-9]{40}$' -and $Tree -cmatch '^[a-f0-9]{40}$') 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 # Retain exact objects in the EXISTING host repository; do not move its HEAD.
 $repo=Join-Path $trading 'Repos/kraken-eur-scanner'
 $ref='refs/r7-reviewed/'+$Commit
 & git.exe -C $repo fetch --quiet --no-tags 'https://github.com/hoffmannherdecke/kraken-eur-scanner.git' ($Commit+':'+$ref)
 Need ($LASTEXITCODE -eq 0) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 $actual=@(& git.exe -C $repo rev-parse ($ref+'^{tree}'))
 Need ($LASTEXITCODE -eq 0 -and $actual.Count -eq 1 -and $actual[0] -ceq $Tree) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 $root=Join-Path (Join-Path $env:USERPROFILE 'Downloads') ('R7-Source-'+$Commit)
 if(-not (Test-Path -LiteralPath $root)){
  & git.exe -C $repo -c core.autocrlf=false worktree add --quiet --detach $root $Commit
  Need ($LASTEXITCODE -eq 0) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 }
 $head=@(& git.exe -C $root rev-parse HEAD)
 Need ($LASTEXITCODE -eq 0 -and $head.Count -eq 1 -and $head[0] -ceq $Commit) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
 $dirty=@(& git.exe -C $root status --porcelain --untracked-files=normal)
 Need ($LASTEXITCODE -eq 0 -and -not $dirty.Count) 'V3_ENTRY_CLEAN_CHECKOUT_REQUIRED'
 Assert-V3EntryGitSourcePins $repo $Commit $root @('tools/v3-paper-operation.ps1','tools/v3-one-time-release-authorization.psm1','tools/v3-one-time-paper-release.ps1','tools/v3-one-time-paper-same-series.ps1','tools/v3-one-time-release.ps1','tools/stage-minipc-v3-paper-inactive.ps1')
 return (Join-Path $root 'tools/v3-paper-operation.ps1')
}
function Get-V3EntryBoundStage($Current,[string]$TradingRoot) {
 $commit=[string]$Current.release_commit
 Need ($commit -cmatch '^[a-f0-9]{40}$') 'V3_CURRENT_OPERATION_COMMIT_HOLD'
 $repo=Join-Path $TradingRoot 'Repos/kraken-eur-scanner'
 $ref='refs/r7-reviewed/'+$commit
 $retained=@(& git.exe -C $repo rev-parse --verify --quiet ($ref+'^{commit}'))
 # Existing native recovery remains authoritative for operations predating
 # this local reviewed-source acquisition; never choose a newer checkout.
 if($LASTEXITCODE -ne 0){return}
 Need ($retained.Count -eq 1 -and $retained[0] -ceq $commit) 'V3_ENTRY_NATIVE_SOURCE_PIN_HOLD'
 $share=Get-V3RoutineHandoffDirectory 'MiniPC' ([string]$Current.release_id)
 $null=Read-V3RoutineSelectedRequest $Current (Split-Path $share -Parent)
 $root=Join-Path $TradingRoot ('Staging/V3Paper-INACTIVE-'+$commit.Substring(0,12))
 $identity=([Text.UTF8Encoding]::new($false,$true).GetString((Read-V3ReleaseLocalBytes (Join-Path $TradingRoot ('Staging/V3R7-NACHWEISE-'+$commit.Substring(0,12)+'/runtime-identity.json')) 131072)))|ConvertFrom-Json -ErrorAction Stop
 $manifest=Join-Path $root 'v3-paper-inactive-source-manifest.json'
 Need ([string]$identity.repo_sha -ceq $commit -and [string]$identity.code_identity.source_manifest_sha256 -ceq (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $manifest 131072))) 'V3_ENTRY_EXISTING_STAGE_EVIDENCE_HOLD'
 # Only bootstrap code is checked here. The selected installed operator
 # validates its existing complete stage and all original signed phases.
 Assert-V3EntryGitSourcePins $repo $commit $root @('tools/v3-paper-operation.ps1','tools/v3-one-time-release-authorization.psm1','tools/v3-one-time-paper-same-series.ps1','tools/v3-one-time-paper-release.ps1','tools/v3-one-time-release.ps1')
 return (Join-Path $root 'tools/v3-paper-operation.ps1')
}
function Invoke-V3EntryOperation([string]$Mode,[string]$ReleaseId='', [Security.SecureString]$ContinuationPassword,[switch]$ResolvedContinuation,[string]$RecoveryIntent=''){
$Phase=$PrecommitSha256=$AdmissionSha256=$AdmissionJson=$ApprovalJson=$ApprovalCms=$PaperPlanJson=$RuntimeSpecJson=$HostReceiptJson=$HostReceiptCms=''
$repairCommit=$script:ReleaseCommit
$ReleaseCommit=$repairCommit
$stage=Join-Path $trading ('Staging\V3Paper-INACTIVE-'+$ReleaseCommit.Substring(0,12))
$reuseOperationCode=$false
$resolveSuperseded=$false
$readerRepairPassword=$null
$state=Join-Path $trading 'State'
. (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
. (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
$current=Get-V3RoutineCurrentSelection $state
if($Mode -cin @('Resume','Restore','Rollback','Update','Start','Restart') -and $null -eq $current){
 $writer=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
 if([string]$writer.State -ceq 'Disabled'){
  . Import-V3RoutinePackageModules $source
  $current=Initialize-V3RoutineLegacyStoppedSelection $state $writer
 }
}
# An interrupted cooperative STOP remains the selected operation. Never
# replace its latch with a new update or start the predecessor on a guess.
if($null -ne $current -and $Mode -cin @('Update','Start','Restart','Restore','Rollback','Stop')){
 $currentBase=Join-Path $state ([string]$current.release_id)
 if((Test-Path -LiteralPath ($currentBase+'.same-series.stop.attempted.json')) -and
    -not (Test-Path -LiteralPath ($currentBase+'.same-series.stop.completed.json'))){
  if($Mode -ceq 'Update'){Invoke-V3EntryOperation Resume ([string]$current.release_id);return}
  if($Mode -ceq 'Restore'){
   Invoke-V3EntryOperation Resume ([string]$current.release_id) -RecoveryIntent Restore
   return
  }
  throw 'V3_CURRENT_OPERATION_STOP_RESUME_REQUIRED'
 }
}
if($Mode -ceq 'Update' -and -not $ResolvedContinuation -and -not $ReleaseId){
 $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
 $prepPending=$null -ne $current -and [string]$current.request_leaf -ceq 'preparation.request.json'
 $failedPreparation=$false
 if($prepPending){
  $prep=(Get-V3RoutineHandoffDirectory 'MiniPC' ([string]$current.release_id))+'-READONLY-PREPARATION'
  $null=Read-V3RoutineSelectedRequest $current (Split-Path $prep -Parent)
  if(Test-Path -LiteralPath (Join-Path $prep 'preparation.completed.json') -PathType Leaf){
   $done=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $prep 'preparation.completed.json' 16384)
   $failedPreparation=[string]$done.release_id -ceq [string]$current.release_id -and
    [string]$done.release_commit -ceq [string]$current.release_commit -and [string]$done.status -ceq 'PREPARATION_READONLY_FAILED'
  }
 }
 # An explicit Update with an exact newer protected checkout may correct
 # a committed successor that has never reached PrepareStart. Resume must
 # not select the known older package in this case.
 if(-not $prepPending -and $null -ne $current -and [string]$task.State -ceq 'Disabled' -and
    (Test-Path -LiteralPath ((Join-Path $state ([string]$current.release_id))+'.cas.returned.json') -PathType Leaf) -and
    -not (Test-Path -LiteralPath ((Join-Path $state ([string]$current.release_id))+'.same-series.prepare.attempted.json'))){
  $head=Get-V3EntryProtectedMerge
  if([string]$head.sha -cne [string]$current.release_commit){
   if($installed -or [string]$head.sha -cne $repairCommit){
    $next=Get-V3EntryReviewedCheckout ([string]$head.sha) ([string]$head.tree)
    & $next -Mode Update -CaFile $CaFile
    return
   }
   $tree=@(& git.exe -C $source rev-parse 'HEAD^{tree}')
   Need ($LASTEXITCODE -eq 0 -and $tree.Count -eq 1 -and $tree[0] -ceq [string]$head.tree) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
   $null=Get-V3RoutineCommittedUnstartedBinding $state ([string]$current.release_id) $WaitSeconds
   $ResolvedContinuation=$true
  }
 }
 if(-not $ResolvedContinuation -and (($prepPending -and -not $failedPreparation) -or ([string]$task.State -ceq 'Disabled' -and -not ($failedPreparation -and $null -ne $current.stop_reuse)))){
  Invoke-V3EntryOperation Resume
  return
 }
}
if($null -ne $current -and $Mode -cin @('Start','Restart')){
 $currentBase=Join-Path $state ([string]$current.release_id)
 if(@('cas.attempted','cas.returned','cas.not-executed') | Where-Object {Test-Path -LiteralPath ($currentBase+'.'+$_+'.json')}){
  $bound=Read-V3RoutineBoundStopContext $state ([string]$current.release_id) $WaitSeconds
  $c=$bound.context
  $attempt=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($currentBase+'.cas.attempted.json'))
  $binding=@{transition_sha256=[string]$c.pre.transition_sha256;approval_sha256=[string]$attempt.approval_sha256;
   stop_receipt_sha256=$bound.stop.sha;release_packet_sha256=[string]$c.pre.release_packet_sha256}
  $recorded=Get-V3SameSeriesRecordedCas $currentBase $binding $c.transition ([string]$c.old.cas_epoch.epoch_id)
  Need ($recorded.outcome -cin @('COMMITTED','NOT_EXECUTED')) 'V3_CURRENT_OPERATION_REQUIRES_LOCKED_CAS_RESOLUTION'
  $approval=Assert-V3RoutinePriorPhaseSignature $c 'PaperSameSeriesRebind' ([string]$attempt.approval_sha256) 'V3_PAPER_SAME_SERIES_REBIND'
  Need ([string]$approval.bindings.plan_sha256 -ceq $c.prepin -and [string]$approval.bindings.stop_receipt_sha256 -ceq $bound.stop.sha) 'V3_CURRENT_OPERATION_CAS_SIGNATURE_HOLD'
 }
}
if($Mode -cin @('Resume','Restore','Rollback')){
 Need ($null -ne $current) 'V3_CURRENT_OPERATION_MIGRATION_REQUIRED_HOLD'
 Need (-not $ReleaseId -or $ReleaseId -ceq [string]$current.release_id) 'V3_CURRENT_OPERATION_RESUME_ID_HOLD'
 if($Mode -cin @('Restore','Rollback') -and -not $RollbackReadOnly){
  $currentBase=Join-Path $state ([string]$current.release_id)
  if(Test-Path -LiteralPath ($currentBase+'.cas.attempted.json') -PathType Leaf){
   Invoke-V3EntryOperation Resume ([string]$current.release_id) -RecoveryIntent $Mode
   return
  }
 }
}
if($Mode -ceq 'Resume'){
 # The stored ID alone selects the local originals. No historical fallback.
 if($FixedEntry -and [string]$current.release_commit -cne $repairCommit){
  # A signed package binds the payload, not the version of the coordinating
  # operator. Use protected source for interrupted same-series transitions.
  $base=Join-Path $state ([string]$current.release_id)
  $recovering=(Test-Path -LiteralPath ($base+'.same-series.stop.attempted.json')) -and
   -not (Test-Path -LiteralPath ($base+'.activate.attempted.json')) -and
   -not (Test-Path -LiteralPath ($base+'.same-series.restore.attempted.json')) -and
   -not (Test-Path -LiteralPath ($base+'.rollback.attempted.json'))
  if($recovering){
   $head=Get-V3EntryProtectedMerge
   if($installed -or [string]$head.sha -cne $repairCommit){
    $next=Get-V3EntryReviewedCheckout ([string]$head.sha) ([string]$head.tree)
    $modeToResume=if($RecoveryIntent){$RecoveryIntent}else{'Resume'}
    & $next -Mode $modeToResume -CaFile $CaFile -FixedEntry
    return
   }
  }else{
   $originalOperator=Get-V3EntryBoundStage $current $trading
   if($originalOperator){
    $originalMode=if($RecoveryIntent){$RecoveryIntent}else{'Resume'}
    & $originalOperator -Mode $originalMode -CaFile $CaFile
    return
   }
  }
 }
 $staging=Join-Path $trading 'Staging'
 $selectedId=[string]$current.release_id
 if([string]$current.request_leaf -ceq 'preparation.request.json'){
  $ReleaseCommit=[string]$current.release_commit
  $stage=Join-Path $staging ('V3Paper-INACTIVE-'+$ReleaseCommit.Substring(0,12))
 }
 $dirs=Get-Item -LiteralPath (Join-Path $staging ('V3Routine-'+$selectedId)) -ErrorAction SilentlyContinue
 $interrupted=@(foreach($dir in $dirs){
  $match=[regex]::Match($dir.Name,'^V3Routine-(V3-ONETIME-[a-f0-9]{32})$')
  if(-not $match.Success -or [bool]($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)){continue}
  $id=$match.Groups[1].Value
  if($ReleaseId -and $id -cne $ReleaseId){continue}
  $prefix=Join-Path (Join-Path $trading 'State') $id
  $stopped=Test-Path -LiteralPath ($prefix+'.same-series.stop.completed.json') -PathType Leaf
  $pendingStop=(-not $stopped -and (Test-Path -LiteralPath ($prefix+'.same-series.stop.attempted.json')))
  if(-not (Test-Path -LiteralPath (Join-Path $dir.FullName 'authority-admission.json') -PathType Leaf)){continue}
  if(@('activate.attempted','rollback.attempted','same-series.restore.attempted') |
     Where-Object {Test-Path -LiteralPath ($prefix+'.'+$_+'.json')}){continue}
  $pre=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes (Join-Path $dir.FullName 'precommit.json'))
  $originalCommit=[string]$pre.repo_sha
  $casAttempted=Test-Path -LiteralPath ($prefix+'.cas.attempted.json') -PathType Leaf
  # The observed STOP and CAS attempt, not the repair commit, select resolution.
  $resolveRebind=$stopped -and $casAttempted
  $unconfirmedRebind=$resolveRebind
  $preCas=$stopped -and (Test-Path -LiteralPath ($prefix+'.same-series.stop.attempted.json') -PathType Leaf) -and
   -not (Test-Path -LiteralPath ($prefix+'.cas.attempted.json')) -and
   -not (Test-Path -LiteralPath ($prefix+'.cas.returned.json')) -and
   -not (Test-Path -LiteralPath ($prefix+'.same-series.prepare.attempted.json'))
  if($originalCommit -ceq $ReleaseCommit -or ($originalCommit -cmatch '^[a-f0-9]{40}$' -and ($unconfirmedRebind -or $preCas -or $pendingStop))){
   [pscustomobject]@{id=$id;commit=$originalCommit;local=$dir.FullName;prefix=$prefix;precas=$preCas;resolve_rebind=$resolveRebind;pending_stop=$pendingStop}
  }
 })
 if($interrupted.Count -eq 1){
  $pending=$interrupted[0]
  Need ($pending.commit -ceq [string]$current.release_commit) 'V3_CURRENT_OPERATION_COMMIT_HOLD'
  $ReleaseId=[string]$pending.id
  Write-Host ('MINIPC: Setze Vorgang '+$ReleaseId+' fort und pruefe vorhandene Belege.')
  if($pending.precas -and $pending.commit -cne $ReleaseCommit){
   $ReleaseCommit=[string]$pending.commit
   $stage=Join-Path $staging ('V3Paper-INACTIVE-'+$ReleaseCommit.Substring(0,12))
  }
  if($pending.pending_stop){
   # The protected coordinator may finish the exact existing signed STOP;
   # every subsequent phase still binds the original package and originals.
   Need (-not $RecoveryIntent -or $RecoveryIntent -ceq 'Restore') 'V3_CURRENT_OPERATION_STOP_RESUME_REQUIRED'
   $originalOperator=$null
   if($pending.commit -cne $repairCommit){
    Need (-not $installed) 'V3_ENTRY_RESUME_ORIGINAL_STOP_OPERATOR_REQUIRED'
    $head=Get-V3EntryProtectedMerge
    Need ([string]$head.sha -ceq $repairCommit) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
    $tree=@(& git.exe -C $source rev-parse 'HEAD^{tree}')
    Need ($LASTEXITCODE -eq 0 -and $tree.Count -eq 1 -and $tree[0] -ceq [string]$head.tree) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
    $originalOperator=Get-V3EntryBoundStage $current $trading
    Need ([bool]$originalOperator) 'V3_ENTRY_RESUME_ORIGINAL_STOP_OPERATOR_REQUIRED'
    Assert-V3EntryGitSourcePins (Join-Path $trading 'Repos/kraken-eur-scanner') $repairCommit $source @('tools/v3-paper-operation.ps1','tools/v3-one-time-release-authorization.psm1','tools/v3-one-time-paper-release.ps1','tools/v3-one-time-paper-same-series.ps1','tools/v3-one-time-release.ps1','tools/v3-one-time-originalhost-release.psm1')
   }
   if($RecoveryIntent -ceq 'Restore'){
    $writer=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
    $info=Get-ScheduledTaskInfo -TaskPath '\' -TaskName $writer.TaskName -ErrorAction Stop
    $hb=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes (Join-Path $state 'v3-paper-single-writer-heartbeat.json'))
    Need ([string]$writer.State -cin @('Ready','Disabled') -and (Test-V3PaperCleanStopResult $info $hb)) 'V3_ROUTINE_STOP_CLEAN_EXIT_NOT_CONFIRMED'
   }
   Need (-not @(@('cas.attempted','cas.returned','cas.not-executed','same-series.prepare.attempted','same-series.prepare.completed','activate.attempted','same-series.restore.attempted','rollback.attempted') | Where-Object {Test-Path -LiteralPath ($pending.prefix+'.'+$_+'.json')}).Count) 'V3_ENTRY_RESUME_STOP_STATE_CONFLICT_HOLD'
   $ReleaseCommit=$pending.commit
   $stage=Join-Path $staging ('V3Paper-INACTIVE-'+$ReleaseCommit.Substring(0,12))
   $share=Get-V3RoutineHandoffDirectory 'MiniPC' $ReleaseId
   $handoff=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share 'handoff.ready.json' 16384)
   $prePin=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $pending.local 'precommit.json'))
   $admissionPath=Join-Path $pending.local 'authority-admission.json'
   $admissionPin=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $admissionPath)
   Need ([string]$handoff.release_id -ceq $ReleaseId -and [string]$handoff.release_commit -ceq $ReleaseCommit -and
    [string]$handoff.precommit_sha256 -ceq $prePin -and [string]$handoff.admission_sha256 -ceq $admissionPin) 'V3_ENTRY_RESUME_HANDOFF_IDENTITY_HOLD'
   $original=@{}
   foreach($key in @('pre','transition','oldplan','oldspec','oldapproval','oldcms','admission')){$original[$key]=Read-V3RoutineSharedBytes $share ($key+'.bin')}
   $context=New-V3RoutineReleaseContext $original $prePin $ReleaseCommit $ReleaseId $stage $admissionPin $share $WaitSeconds
   $row=$context.chain.phases[0]
   $marker=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share 'PaperSameSeriesStop.ready.json' 16384)
   Copy-V3RoutineSignedPhase $share $context.local $ReleaseId $row $marker
   # The native phase validates the exact existing attempted latch, signed
   # original STOP, scheduler/process identity and either journal drain or
   # explicitly recorded recovery process freedom without a drain claim.
   # It can only complete that same STOP; no CAS is reachable here.
   $result=Invoke-V3OneTimePaperRelease -Mode PaperSameSeriesStop -PackageRoot $stage -ExpectedReleaseCommit $ReleaseCommit `
    -AuthorityAdmissionJson $admissionPath -ExpectedAuthorityAdmissionSha256 $admissionPin -PaperPlanJson $row.plan_json `
    -ApprovalJson $row.approval_json -ApprovalCms $row.approval_cms -HostReceiptJson $row.reader_json -HostReceiptCms $row.reader_cms
   Need ([string]$result.kind -ceq 'V3_SAME_SERIES_STOP_RETURNED' -and -not $result.writer_started -and -not $result.cloud_cas_performed) 'V3_CHAIN_STOP_RESULT_HOLD'
   Microsoft.PowerShell.Core\Import-Module -Name $authorizationModulePath -Scope Local -ErrorAction Stop
   Publish-V3RoutineOriginalReceipt $context 'PaperSameSeriesStop' $result
   if($RecoveryIntent -ceq 'Restore'){
    Invoke-V3EntryOperation Restore $ReleaseId
   }else{
    Invoke-V3EntryOperation Resume $ReleaseId
   }
   return
  }
  if($pending.resolve_rebind){
   if($pending.commit -cne $repairCommit){
    Need (-not $installed) 'V3_ENTRY_RESUME_ORIGINAL_STOP_OPERATOR_REQUIRED'
    $head=Get-V3EntryProtectedMerge
    Need ([string]$head.sha -ceq $repairCommit) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
    $tree=@(& git.exe -C $source rev-parse 'HEAD^{tree}')
    Need ($LASTEXITCODE -eq 0 -and $tree.Count -eq 1 -and $tree[0] -ceq [string]$head.tree) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
    Need ([bool](Get-V3EntryBoundStage $current $trading)) 'V3_ENTRY_RESUME_ORIGINAL_STOP_OPERATOR_REQUIRED'
    Assert-V3EntryGitSourcePins (Join-Path $trading 'Repos/kraken-eur-scanner') $repairCommit $source @('tools/v3-paper-operation.ps1','tools/v3-one-time-release-authorization.psm1','tools/v3-one-time-paper-release.ps1','tools/v3-one-time-paper-same-series.ps1','tools/v3-one-time-release.ps1','tools/v3-one-time-originalhost-release.psm1')
   }
   . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
   . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
   $bound=Read-V3RoutineBoundStopContext $state $ReleaseId $WaitSeconds -AllowMissingStopRelay
   $context=$bound.context;$stop=$bound.stop;$originalRoot=$bound.root
   $original=$context.raw;$share=$context.share;$prePin=$context.prepin;$admissionPin=$context.admissionpin
   $null=Read-V3RoutineSelectedRequest $current (Split-Path $share -Parent)
   $attempt=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($pending.prefix+'.cas.attempted.json'))
   Need ([string]$context.commit -ceq $pending.commit -and [string]$attempt.state -ceq 'DISPATCH_UNKNOWN') 'V3_ENTRY_RESUME_ORIGINAL_OPERATION_HOLD'
   $approval=Assert-V3RoutinePriorPhaseSignature $context 'PaperSameSeriesRebind' ([string]$attempt.approval_sha256) 'V3_PAPER_SAME_SERIES_REBIND' -AllowResolutionOnly
   Assert-V3RoutineResolveOnlyBinding $approval.bindings ([bool]($attempt.PSObject.Properties['resolve_only'] -and $attempt.resolve_only -eq $true))
   Need (([string]$approval.scope -ceq 'V3_PAPER_SAME_SERIES_REBIND_RESOLVE') -eq [bool]($attempt.PSObject.Properties['resolve_only'] -and $attempt.resolve_only -eq $true)) 'V3_REBIND_RESOLVE_SIGNED_INTENT_HOLD'
   Need ([string]$approval.bindings.plan_sha256 -ceq $prePin -and
    [string]$approval.bindings.stop_receipt_sha256 -ceq $stop.sha -and
    [string]$attempt.stop_receipt_sha256 -ceq $stop.sha -and
    [string]$attempt.transition_sha256 -ceq [string]$context.pre.transition_sha256 -and
    [string]$attempt.release_packet_sha256 -ceq [string]$context.pre.release_packet_sha256 -and
    $approval.artifacts -is [pscustomobject] -and
    @($approval.artifacts.PSObject.Properties).Count -eq $context.inventory.Count) 'V3_ENTRY_RESUME_ORIGINAL_REBIND_HOLD'
   foreach($path in $context.inventory.Keys){
    $artifact=$approval.artifacts.PSObject.Properties[$path]
    Need ($null -ne $artifact -and [string]$artifact.Value -ceq $context.inventory[$path]) 'V3_ENTRY_RESUME_ORIGINAL_INVENTORY_HOLD'
   }

   $epoch=[string]$context.old.cas_epoch.epoch_id
   Need ($epoch -cmatch '^V3CAS-AUDIT-[a-f0-9]{32}$') 'V3_ENTRY_RESUME_ORIGINAL_EPOCH_HOLD'
   foreach($pin in @($attempt.approval_sha256,$attempt.transition_sha256,$stop.sha,
     $attempt.release_packet_sha256,$context.pre.rebind_definition_sha256,$context.pre.reader_definition_sha256)){
    Need ([string]$pin -cmatch '^[a-f0-9]{64}$') 'V3_ENTRY_RESUME_RESOLUTION_PIN_HOLD'
   }

   $resolutionPassword=$null
   try{
   $mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
   $held=$false
   try{
    try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{throw 'V3_ENTRY_RESUME_ABANDONED_OPERATOR_HOLD'}
    Need $held 'V3_ENTRY_RESUME_CONCURRENT_OPERATOR_HOLD'
    foreach($suffix in @('same-series.restore.attempted','activate.attempted','rollback.attempted')){
     Need (-not (Test-Path -LiteralPath ($pending.prefix+'.'+$suffix+'.json'))) 'V3_ENTRY_RESUME_RESOLUTION_STATE_CHANGED_HOLD'
    }
    Import-Module (Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1') -Scope Local -ErrorAction Stop
    Microsoft.PowerShell.Core\Import-Module -Name $authorizationModulePath -Scope Local -ErrorAction Stop
    $oldContext=[pscustomobject]@{plan=$context.old;commit=$context.old.repo_sha;fence=(Get-V3PaperFencePath);authorization=$context.oldauth}
    $prepared=Test-Path -LiteralPath ($pending.prefix+'.same-series.prepare.completed.json') -PathType Leaf
    # A Prepare attempt alone is not proof of effects. Below, exact old
    # disabled task/fence readback permits a retry; drift stays fail-closed.
    if($prepared){$null=Assert-V3SameSeriesWriterDisabled}else{
     $null=Assert-V3SameSeriesHost $oldContext $context.pre -Stopped
     $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'))
     Need ((Get-V3ReleaseSha256 $xml) -ceq [string]$stop.value.disabled_writer_xml_sha256) 'V3_ENTRY_RESUME_STOPPED_TASK_DRIFT_HOLD'
    }
    if($bound.stop_relay_missing){Publish-V3RoutineOriginalReceipt $context 'PaperSameSeriesStop' @{stop_receipt_sha256=$stop.sha}}
    Need ([string](Get-V3RoutineCurrentSelection $state).release_id -ceq $ReleaseId) 'V3_CURRENT_OPERATION_RESUME_ID_HOLD'
    $holdPins=[ordered]@{}
    foreach($name in @('minipc.hold.json','notebook.hold.json')){
     if(Test-Path -LiteralPath (Join-Path $share $name)){
      $holdPins[$name]=Get-V3ReleaseSha256 (Read-V3RoutineSharedBytes $share $name 16384)
     }
    }
    $recorded=Get-V3SameSeriesRecordedCas $pending.prefix $attempt $context.transition $epoch
    Need ($recorded.outcome -cne 'NO_ATTEMPT' -and (-not $prepared -or $recorded.outcome -ceq 'COMMITTED')) 'V3_ENTRY_RESUME_RESOLUTION_AMBIGUOUS_HOLD'
    if($recorded.outcome -eq 'DISPATCH_UNKNOWN'){
     # Only an unresolved original dispatch needs the locked SQL resolver.
     $migrationBytes=Read-V3RoutineRepairSql $repairCommit $pins
     $sql=[Text.UTF8Encoding]::new($false,$true).GetString($migrationBytes).TrimEnd()
     $inactive="RAISE EXCEPTION 'V3_SAME_SERIES_SOURCE_INACTIVE_SIGNED_OPERATOR_REQUIRED';"
     $outerBegin=[regex]::Match($sql,'\A(?:[ \t]*(?:--[^\r\n]*)?\r?\n)*BEGIN;(?=\r?\n)')
     Need ($outerBegin.Success -and
      ([regex]::Matches($sql,'(?m)^BEGIN;\r?$')).Count -eq 1 -and
      $sql.EndsWith('COMMIT;',[StringComparison]::Ordinal) -and
      ([regex]::Matches($sql,[regex]::Escape($inactive))).Count -eq 1) 'V3_ENTRY_RESUME_MIGRATION_SOURCE_HOLD'
     $sql=$sql.Substring($outerBegin.Length,$sql.Length-$outerBegin.Length-7).Replace($inactive,'-- Existing operation and repair package verified by Resume.')
     $transitionB64=[Convert]::ToBase64String($original.transition)
     $rebindBodyPin=Get-V3RoutineRebindRepairBodySha256 $sql
     $sql=@"
BEGIN;
SET LOCAL v3_same_series.scope='V3_PAPER_SAME_SERIES_INSTALL';
SET LOCAL v3_same_series.repair_body_sha256='$rebindBodyPin';
SET LOCAL v3_same_series.predecessor_rebind_sha256='$($context.pre.rebind_definition_sha256)';
SET LOCAL v3_same_series.predecessor_reader_sha256='$($context.pre.reader_definition_sha256)';
$sql
SET LOCAL v3_same_series.scope='V3_PAPER_SAME_SERIES_REBIND_RESOLVE';
SELECT v3_cas_audit.rebind_paper_runtime_v1('$epoch',convert_from(decode('$transitionB64','base64'),'UTF8'),
 '$($attempt.transition_sha256)','$($attempt.approval_sha256)','$($stop.sha)','$($attempt.release_packet_sha256)')::text;
COMMIT;
"@
     $resolutionPassword=Read-Host 'Bestehendes Postgres-Passwort (wird nicht gespeichert)' -AsSecureString
     Write-Host 'MINIPC: Klaere den gespeicherten Rebind-Versuch in PostgreSQL. Bitte warten.'
     $wire=Invoke-V3ReleasePg -Sql $sql -Password $resolutionPassword -Ca $CaFile
     $result=Read-V3ReleaseJson -ObjectScopedKeys ([Text.Encoding]::UTF8.GetBytes($wire))
     $outcome=Get-V3SameSeriesCasOutcome $attempt $result $context.transition $epoch
     Need ($outcome -cin @('COMMITTED','NOT_EXECUTED')) 'V3_ENTRY_RESUME_RESOLUTION_UNKNOWN_HOLD'
     $resultSuffix=if($outcome -ceq 'COMMITTED'){'cas.returned.json'}else{'cas.not-executed.json'}
     Write-V3PaperReceipt ($pending.prefix+'.'+$resultSuffix) $result
    }else{
     $result=$recorded.result;$outcome=$recorded.outcome
    }
    $committed=$outcome -ceq 'COMMITTED'
    if($committed -and -not (Test-Path -LiteralPath (Join-Path $share 'cas.returned.json'))){
     Publish-V3RoutineOriginalReceipt $context 'PaperSameSeriesRebind' $null
    }
    if($prepared -and -not (Test-Path -LiteralPath (Join-Path $share 'prepared.completed.json'))){
     $preparedBytes=Read-V3ReleaseLocalBytes ($pending.prefix+'.same-series.prepare.completed.json')
     Publish-V3RoutineOriginalReceipt $context 'PaperSameSeriesPrepareStart' @{receipt_sha256=(Get-V3ReleaseSha256 $preparedBytes)}
    }
   }finally{
    if($held){$mutex.ReleaseMutex()}
    $mutex.Dispose()
   }
   if($RecoveryIntent -and ($outcome -ceq 'COMMITTED' -or (Test-V3RoutineNoRestartStop $stop.value))){
    throw 'V3_CURRENT_OPERATION_FORWARD_ONLY_HOLD'
   }
   Write-Host ('MINIPC: Rebind-Ergebnis geprueft: '+$outcome)
   $signedResolution=[bool]($attempt.PSObject.Properties['resolve_only'] -and $attempt.resolve_only -eq $true)
   $closedForCorrection=$signedResolution -or ($FixedEntry -and $pending.commit -cne $repairCommit -and -not $RecoveryIntent)
   if($closedForCorrection -and $RecoveryIntent){throw 'V3_CURRENT_OPERATION_FORWARD_ONLY_HOLD'}
   if($closedForCorrection -and $committed){
    Need (-not $prepared -and -not (Test-Path -LiteralPath ($pending.prefix+'.same-series.prepare.attempted.json'))) 'V3_ROUTINE_UNSTARTED_EFFECT_HOLD'
    $null=Get-V3RoutineCommittedUnstartedBinding $state $ReleaseId $WaitSeconds
    Need ($pending.commit -cne $repairCommit) 'V3_ENTRY_CORRECTED_TARGET_REQUIRED'
    $head=Get-V3EntryProtectedMerge
    Need ([string]$head.sha -ceq $repairCommit) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
    Invoke-V3EntryOperation Update -ContinuationPassword $resolutionPassword -ResolvedContinuation
    return
   }
   if(-not $committed -and ((Test-V3RoutineNoRestartStop $stop.value) -or $closedForCorrection)){
    if($closedForCorrection){
     Need ($pending.commit -cne $repairCommit) 'V3_ENTRY_CORRECTED_TARGET_REQUIRED'
     $head=Get-V3EntryProtectedMerge
     Need ([string]$head.sha -ceq $repairCommit) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
    }
    # The bound STOP forbids restarting the failed predecessor. Update
    # verifies the same STOP and obtains independent terminal audit evidence.
    Write-Host 'MINIPC: Alter Versuch geschlossen. Bereite den neuen Uebergang mit dem vorhandenen STOP vor.'
    Invoke-V3EntryOperation Update -ContinuationPassword $resolutionPassword -ResolvedContinuation
    return
   }
   Set-V3RoutineField $context 'rebind_resolution' ([pscustomobject]@{
    release_id=$ReleaseId;outcome=$outcome;repair_commit=$repairCommit;hold_pins=[pscustomobject]$holdPins;
    transition_sha256=$result.transition_sha256;approval_sha256=$result.approval_sha256;
    stop_receipt_sha256=$result.stop_receipt_sha256;release_packet_sha256=$result.release_packet_sha256})
   $phases=if($committed){
    $null=Get-V3RoutinePostcommit $context
    @($context.chain.phases | Where-Object {
     $_.mode -ceq 'PaperActivate' -or (-not $prepared -and $_.mode -ceq 'PaperSameSeriesPrepareStart')
    })
   }else{
    $stem=Join-Path $context.local 'PaperSameSeriesRestore'
    [pscustomobject]@{mode='PaperSameSeriesRestore';plan_json=(Join-Path $context.local 'precommit.json');
     runtime_spec_json='';approval_json=$stem+'.approval.json';approval_cms=$stem+'.approval.cms';
     reader_json=$stem+'.reader.json';reader_cms=$stem+'.reader.cms';ready_json=$stem+'.ready.json'}
   }
   foreach($row in @($phases)){
    Receive-V3RoutinePhase $context $row
    $readback=Read-V3ReleaseLocalBytes $row.reader_json
    Assert-V3ReleaseCms $readback (Read-V3ReleaseLocalBytes $row.reader_cms 32768) $context.readerpin
    $observed=Read-V3ReleaseJson -ObjectScopedKeys $readback
    Assert-V3RoutineResumeReader $observed $ReleaseId $epoch $pending.commit $outcome $result $row.mode
    $phaseInputs=@{Mode=$row.mode;PackageRoot=$originalRoot;ExpectedReleaseCommit=$pending.commit;
     AuthorityAdmissionJson=(Join-Path $context.local 'authority-admission.json');ExpectedAuthorityAdmissionSha256=$admissionPin;
     PaperPlanJson=$row.plan_json;RuntimeSpecJson=$row.runtime_spec_json;ApprovalJson=$row.approval_json;
     ApprovalCms=$row.approval_cms;HostReceiptJson=$row.reader_json;HostReceiptCms=$row.reader_cms}
    Write-Host ('MINIPC: Fuehre '+$row.mode+' aus. Bitte warten.')
    $output=Invoke-V3OneTimePaperRelease @phaseInputs
    Microsoft.PowerShell.Core\Import-Module -Name $authorizationModulePath -Scope Local -ErrorAction Stop
    if($committed){Publish-V3RoutineOriginalReceipt $context $row.mode $output}
    Write-Host ('MINIPC: '+$row.mode+' abgeschlossen.')
    $output | ConvertTo-Json -Depth 24 -Compress
   }
   if($committed){
    Write-Host 'MINIPC: Erfasse Writer-Heartbeat und Cloud-ACK.'
    Publish-V3RoutineOperationObservation $context $output @() | ConvertTo-Json -Depth 24 -Compress
   }
   return
   }finally{if($null -ne $resolutionPassword){$resolutionPassword.Dispose()}}
  }
 }elseif([string]$current.request_leaf -cne 'preparation.request.json'){
  $ReleaseId=$selectedId
  $ReleaseCommit=[string]$current.release_commit
  $stage=Join-Path $staging ('V3Paper-INACTIVE-'+$ReleaseCommit.Substring(0,12))
 }else{
  # A prepared, unstarted update already has the required identity and pin.
  $mapping=@(Get-SmbShare -Name 'Mistral_450' -ErrorAction Stop)
  Need ($mapping.Count -eq 1 -and ([string]$mapping[0].Path).TrimEnd('\') -ieq 'D:') 'V3_ENTRY_RESUME_MISTRAL_MAPPING_HOLD'
  $handoffRoot=Join-Path ([string]$mapping[0].Path) 'V3-PR682-Authority-Handoff'
  $rootItem=Get-Item -LiteralPath $handoffRoot -Force
  Need ($rootItem.PSIsContainer -and -not [bool]($rootItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_RESUME_HANDOFF_ROOT_HOLD'
  $null=Read-V3RoutineSelectedRequest $current $handoffRoot
  $prepDirs=Get-Item -LiteralPath (Join-Path $handoffRoot ($selectedId+'-READONLY-PREPARATION')) -ErrorAction SilentlyContinue
  $preparedCandidates=@(foreach($dir in $prepDirs){
   $match=[regex]::Match($dir.Name,'^(V3-ONETIME-[a-f0-9]{32})-READONLY-PREPARATION$')
   if(-not $match.Success -or [bool]($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)){continue}
   $id=$match.Groups[1].Value
   if(Test-Path -LiteralPath (Join-Path $handoffRoot $id)){continue}
   $path=Join-Path $dir.FullName 'preparation.completed.json'
   if(-not (Test-Path -LiteralPath $path -PathType Leaf)){continue}
   $record=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $path 16384)
   if([string]$record.release_id -ceq $id -and [string]$record.release_commit -ceq $ReleaseCommit -and
      [string]$record.status -ceq 'VALIDATED_UNSIGNED_COMBINED_RELEASE_READY' -and
      $record.PSObject.Properties['precommit_plan_sha256'] -and
      [string]$record.precommit_plan_sha256 -cmatch '^[a-f0-9]{64}$'){$record}
  })
  if($preparedCandidates.Count -eq 0 -and $null -ne $current -and
     [string]$current.request_leaf -ceq 'preparation.request.json' -and [string]$current.release_commit -ceq $ReleaseCommit -and
     -not (Test-Path -LiteralPath (Join-Path (Join-Path $handoffRoot ([string]$current.directory_leaf)) 'preparation.completed.json'))){
   $null=Read-V3RoutineSelectedRequest $current $handoffRoot
   $ReleaseId=[string]$current.release_id
   $Mode='Update'
  }else{
   Need ($preparedCandidates.Count -eq 1) 'V3_ENTRY_RESUME_REQUIRES_ONE_MATCHING_OPERATION'
   $ReleaseId=[string]$preparedCandidates[0].release_id
   $PrecommitSha256=[string]$preparedCandidates[0].precommit_plan_sha256
  }
 }
}
if($Mode -ceq 'Resume'){
 Need (-not $RecoveryIntent) 'V3_CURRENT_OPERATION_RECOVERY_PHASE_HOLD'
 Need ([bool]$ReleaseId) 'V3_ENTRY_RESUME_RELEASE_ID_REQUIRED'
 $prefix=Join-Path (Join-Path $trading 'State') $ReleaseId
 $local=Join-Path $trading ('Staging\V3Routine-'+$ReleaseId)
 $rollbackArchive=Join-Path (Split-Path $prefix -Parent) ('v3-experimental-paper-old-intake-fence.json.'+$ReleaseId+'.rollback')
 $suffixes=@('epoch.attempted','install.attempted','prepare.attempted','seal.attempted',
  'stop.attempted','stop.completed','same-series.stop.attempted','same-series.stop.completed',
  'cas.attempted','cas.returned','cas.not-executed','same-series.prepare.attempted','same-series.prepare.completed',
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
  Need ($mapping.Count -eq 1 -and ([string]$mapping[0].Path).TrimEnd('\') -ieq 'D:') 'V3_ENTRY_RESUME_MISTRAL_MAPPING_HOLD'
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
 if(-not $Phase -and -not $markers.Count -and -not $epochMarkers.Count -and
    (Test-Path -LiteralPath (Join-Path $local 'authority-admission.json') -PathType Leaf)){
  $prePin=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $local 'precommit.json'))
  & (Join-Path $stage 'tools/v3-one-time-release.ps1') -Mode PaperRoutineUpdate -PackageRoot $stage `
   -ExpectedReleaseCommit $ReleaseCommit -RoutineReleaseId $ReleaseId -ExpectedPrecommitPlanSha256 $prePin `
   -ChainWaitSeconds $WaitSeconds -CaFile $CaFile
  return
 }
 $nextPhase=''
 if('activate.attempted' -cnotin $markers -and
    'same-series.restore.attempted' -cnotin $markers -and 'same-series.restore.completed' -cnotin $markers -and
    'rollback.attempted' -cnotin $markers){
  if('cas.attempted' -cin $markers -and
     'cas.returned' -cin $markers){
   # Missing terminal CAS evidence never selects a successor phase. The
   # existing locked resolver must establish and persist the outcome first.
   $nextPhase=Get-V3EntryCommittedResumePhase $markers
  }elseif('same-series.stop.attempted' -cin $markers -and 'same-series.stop.completed' -cin $markers -and
          'cas.attempted' -cnotin $markers -and 'cas.returned' -cnotin $markers -and
          'same-series.prepare.attempted' -cnotin $markers -and 'same-series.prepare.completed' -cnotin $markers){
   $nextPhase='PaperSameSeriesRebind'
  }
 }
 if(-not $Phase -and $nextPhase -cin @('PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperActivate') -and
    'same-series.stop.completed' -cin $markers){
  . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
  $stem=Join-Path $local $nextPhase
  $planName=switch($nextPhase){
   'PaperSameSeriesRebind'{'precommit.json'}
   'PaperSameSeriesPrepareStart'{'prepare-plan.json'}
   'PaperActivate'{'runtime-plan.json'}
  }
  $readerStem=if($nextPhase -ceq 'PaperActivate'){Join-Path $local 'postcas-reader'}else{$stem+'.reader'}
  $paths=@{
   ApprovalJson=$stem+'.approval.json';ApprovalCms=$stem+'.approval.cms';
   PaperPlanJson=(Join-Path $local $planName);HostReceiptJson=$readerStem+'.json';
   HostReceiptCms=$readerStem+'.cms';AdmissionJson=(Join-Path $local 'authority-admission.json')
  }
  if($nextPhase -cne 'PaperSameSeriesRebind'){$paths.RuntimeSpecJson=Join-Path $local 'runtime-spec.json'}
  # Recover an interrupted copy from the existing signed Notebook transfer.
  # Do not recreate a request, renew a signature, or run an attempted phase.
  $missingPhase=@($paths.Values | Where-Object {-not (Test-Path -LiteralPath $_ -PathType Leaf)})
  if($nextPhase -ceq 'PaperSameSeriesRebind'){
   . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
   $mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
   $held=$false
   try{
    try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{throw 'V3_ENTRY_RESUME_ABANDONED_OPERATOR_HOLD'}
    Need $held 'V3_ENTRY_RESUME_CONCURRENT_OPERATOR_HOLD'
    foreach($suffix in @('cas.attempted','cas.returned','same-series.restore.attempted','same-series.prepare.attempted','activate.attempted','rollback.attempted')){
     Need (-not (Test-Path -LiteralPath ($prefix+'.'+$suffix+'.json'))) 'V3_ENTRY_RESUME_RESOLUTION_STATE_CHANGED_HOLD'
    }
    $prePin=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $paths.PaperPlanJson)
    $admissionPin=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $paths.AdmissionJson)
    $latch=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($prefix+'.same-series.stop.attempted.json'))
    Need ([string]$latch.operation_commit -ceq $ReleaseCommit -and
     [string]$latch.operation_precommit_sha256 -ceq $prePin -and
     [string]$latch.operation_package_sha256 -ceq $admissionPin) 'V3_ENTRY_RESUME_ORIGINAL_OPERATION_HOLD'
    $share=Get-V3RoutineHandoffDirectory 'MiniPC' $ReleaseId
    $handoff=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share 'handoff.ready.json' 16384)
    Need ([string]$handoff.release_id -ceq $ReleaseId -and [string]$handoff.release_commit -ceq $ReleaseCommit -and
     [string]$handoff.precommit_sha256 -ceq $prePin -and [string]$handoff.admission_sha256 -ceq $admissionPin) 'V3_ENTRY_RESUME_HANDOFF_IDENTITY_HOLD'
    $original=@{}
    foreach($key in @('pre','transition','oldplan','oldspec','oldapproval','oldcms','admission')){
     $original[$key]=Read-V3RoutineSharedBytes $share ($key+'.bin')
    }
    $context=New-V3RoutineReleaseContext $original $prePin $ReleaseCommit $ReleaseId $stage $admissionPin $share $WaitSeconds
    $localStopRaw=Read-V3ReleaseLocalBytes ($prefix+'.same-series.stop.completed.json')
    $relayMissing=-not (Test-Path -LiteralPath (Join-Path $share 'stop.completed.json') -PathType Leaf)
    $stop=if($relayMissing){Get-V3RoutineStop $context $localStopRaw}else{Get-V3RoutineStop $context}
    Need ((Get-V3ReleaseSha256 $localStopRaw) -ceq $stop.sha) 'V3_ENTRY_RESUME_ORIGINAL_STOP_HOLD'
    Need ([string]$latch.approval_sha256 -ceq [string]$stop.value.stop_approval_sha256 -and
     [string]$latch.transition_sha256 -ceq [string]$context.pre.transition_sha256 -and
     [string]$latch.release_packet_sha256 -ceq [string]$context.pre.release_packet_sha256) 'V3_ENTRY_RESUME_ORIGINAL_STOP_BINDING_HOLD'
    Import-Module (Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1') -Scope Local -ErrorAction Stop
    Microsoft.PowerShell.Core\Import-Module -Name $authorizationModulePath -Scope Local -ErrorAction Stop
    $oldContext=[pscustomobject]@{plan=$context.old;commit=$context.old.repo_sha;fence=(Get-V3PaperFencePath);authorization=$context.oldauth}
    $null=Assert-V3SameSeriesHost $oldContext $context.pre -Stopped
    $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'))
    Need ((Get-V3ReleaseSha256 $xml) -ceq [string]$stop.value.disabled_writer_xml_sha256) 'V3_ENTRY_RESUME_STOPPED_TASK_DRIFT_HOLD'
    if($repairCommit -cne $ReleaseCommit){
     Need (-not $installed) 'V3_ENTRY_RESUME_ORIGINAL_STOP_OPERATOR_REQUIRED'
     $head=Get-V3EntryProtectedMerge
     Need ([string]$head.sha -ceq $repairCommit) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
     $tree=@(& git.exe -C $source rev-parse 'HEAD^{tree}')
     Need ($LASTEXITCODE -eq 0 -and $tree.Count -eq 1 -and $tree[0] -ceq [string]$head.tree) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
     Need ([bool](Get-V3EntryBoundStage $current $trading)) 'V3_ENTRY_RESUME_ORIGINAL_STOP_OPERATOR_REQUIRED'
     Assert-V3EntryGitSourcePins (Join-Path $trading 'Repos/kraken-eur-scanner') $repairCommit $source @('tools/v3-paper-operation.ps1','tools/v3-one-time-release-authorization.psm1','tools/v3-one-time-paper-release.ps1','tools/v3-one-time-paper-same-series.ps1','tools/v3-one-time-release.ps1','tools/v3-one-time-originalhost-release.psm1')
     if($FixedEntry -and -not $RecoveryIntent){
      Assert-V3RoutineReusableDrain $oldContext $context.pre $context.transition $stop.value $latch (Assert-V3SameSeriesHost $oldContext $context.pre -Stopped)
      $resolveSuperseded=$true
     }
     $repairSql=Read-V3RoutineRepairSql $repairCommit $pins
     $repairText=[Text.UTF8Encoding]::new($false,$true).GetString($repairSql)
     $readerBlock=[regex]::Matches($repairText,'(?ms)^DO \$reader_patch\$\r?\n.*?^END \$reader_patch\$;')
     Need ($readerBlock.Count -eq 1 -and $repairText.Contains('v3_same_series.reader_verify_only') -and
      [string]$context.pre.reader_definition_sha256 -cmatch '^[a-f0-9]{64}$') 'V3_ENTRY_RESUME_READER_REPAIR_SOURCE_HOLD'
     $readerRepairPassword=Read-Host 'Bestehendes Postgres-Passwort (wird nicht gespeichert)' -AsSecureString
     $readerSql=@"
BEGIN;
SET LOCAL v3_same_series.migrating_rebind='already';
SET LOCAL v3_same_series.predecessor_reader_sha256='$($context.pre.reader_definition_sha256)';
$($readerBlock[0].Value)
COMMIT;
"@
     Write-Host 'MINIPC: Pruefe und aktualisiere bei Bedarf den PostgreSQL-Reader. Bitte warten.'
     try{$null=Invoke-V3ReleasePg -Sql $readerSql -Password $readerRepairPassword -Ca $CaFile}
     catch{$readerRepairPassword.Dispose();throw}
     Write-Host 'MINIPC: PostgreSQL-Reader ist einsatzbereit.'
    }
    Write-Host 'MINIPC: STOP und Writer-Zustand geprueft. Pruefe die vorhandene Notebook-Uebergabe.'
    $historicalHoldPins=[ordered]@{}
    foreach($holdLeaf in @('minipc.hold.json','notebook.hold.json')){
     if(Test-Path -LiteralPath (Join-Path $share $holdLeaf) -PathType Leaf){
      $historicalHoldPins[$holdLeaf]=Get-V3ReleaseSha256 (Read-V3RoutineSharedBytes $share $holdLeaf 16384)
     }
    }
   }finally{
    if($held){$mutex.ReleaseMutex()}
    $mutex.Dispose()
   }
  }
  if($nextPhase -ceq 'PaperSameSeriesRebind'){
   $modeName='PaperSameSeriesRebind'
   $data=Get-V3RoutinePhaseData $context $modeName
   $readyLeaf=$modeName+'.ready.json'
   $readerStem=$modeName
   if($resolveSuperseded){
    $selectedStem=Get-V3RoutineRestoreRequestStem $context.share $modeName $context.commit -IncludeReady
    if($selectedStem -and (Test-Path -LiteralPath (Join-Path $context.share ($selectedStem+'.ready.json')) -PathType Leaf)){
     $selectedReady=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $context.share ($selectedStem+'.ready.json') 16384)
     if([string]$selectedReady.status -ceq 'READY' -and [string]$selectedReady.files.'approval.json' -cmatch '^[a-f0-9]{64}$'){
      $readerStem='rb-'+[string]$selectedReady.files.'approval.json'
      $readyLeaf=$readerStem+'.ready.json'
     }else{throw 'V3_ENTRY_RESUME_NOTEBOOK_REFRESH_HOLD_NO_REPLAY'}
    }
   }
   $initial=-not (Test-Path -LiteralPath (Join-Path $context.share $readyLeaf) -PathType Leaf)
   if(-not $initial -or $resolveSuperseded){
    if($initial){
     $priorPin=[string]$stop.value.stop_approval_sha256
     $approval=Assert-V3RoutinePriorPhaseSignature $context 'PaperSameSeriesStop' $priorPin 'V3_PAPER_SAME_SERIES_STOP'
     Need ([string]$approval.bindings.plan_sha256 -ceq $context.prepin) 'V3_ENTRY_RESUME_STOP_SIGNED_PLAN_HOLD'
    }else{
    $ready=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $context.share $readyLeaf 16384)
    Need ([string]$ready.release_id -ceq $ReleaseId -and [string]$ready.mode -ceq $modeName) 'V3_ENTRY_RESUME_REBIND_MARKER_HOLD'
    foreach($name in @('approval.json','approval.cms','reader.json','reader.cms')){
     Need ([string]$ready.files.$name -cmatch '^[a-f0-9]{64}$') 'V3_ENTRY_RESUME_REBIND_PIN_HOLD'
    }
    $priorPin=[string]$ready.files.'approval.json'
    $approval=Assert-V3RoutinePriorPhaseSignature $context $modeName $priorPin $data.scope -AllowResolutionOnly:$resolveSuperseded
    Need ([string]$approval.bindings.plan_sha256 -ceq $context.prepin -and
     [string]$approval.bindings.stop_receipt_sha256 -ceq $stop.sha -and
     [string]$approval.bindings.same_series_package_binding_sha256 -ceq $context.admissionpin -and
     [string]$approval.bindings.host_receipt_sha256 -ceq [string]$ready.files.'reader.json' -and
     [string]$approval.bindings.reader_certificate_sha256 -ceq $context.readerpin) 'V3_ENTRY_RESUME_REBIND_BINDING_HOLD'
    $oldReader=Read-V3RoutineSharedBytes $context.share ($readerStem+'.reader.json') 65536 ([string]$ready.files.'reader.json')
    $oldCms=Read-V3RoutineSharedBytes $context.share ($readerStem+'.reader.cms') 32768 ([string]$ready.files.'reader.cms')
    $receipt=Assert-V3RoutineObservationReader $context $oldReader $oldCms $data.readbytes $context.transition.previous
    }
    $refreshStem=$modeName+'-'+$priorPin.Substring(0,32)
    $requestLeaf=$refreshStem+'.request.json'
    if((Test-Path -LiteralPath (Join-Path $context.share $requestLeaf) -PathType Leaf) -or
       $resolveSuperseded -or $repairCommit -cne $ReleaseCommit -or -not (Test-V3SameSeriesReaderCurrent $receipt)){
     $requestRecord=[ordered]@{
      release_id=$ReleaseId;release_commit=$ReleaseCommit;mode=$modeName;plan_sha256=$context.prepin;
      action_sha256=$null;stop_receipt_sha256=$stop.sha;prior_approval_sha256=$priorPin;repair_commit=$repairCommit}
     if($resolveSuperseded){
      $requestRecord['prior_phase']=if($initial){'PaperSameSeriesStop'}else{'PaperSameSeriesRebind'}
      $requestRecord['resolve_only']=$true
     }
     $requestPath=Join-Path $context.share $requestLeaf
     if(Test-Path -LiteralPath $requestPath -PathType Leaf){
      $requestBytes=Read-V3RoutineSharedBytes $context.share $requestLeaf 16384
      $published=Read-V3ReleaseJson -ObjectScopedKeys $requestBytes
      Need (Test-V3RoutineRebindRequestRepair $published $requestLeaf $repairCommit $ReleaseId $ReleaseCommit) 'V3_ENTRY_RESUME_REBIND_REQUEST_BINDING_HOLD'
      $requestRecord.repair_commit=[string]$published.repair_commit
      Need ((Get-V3ReleaseSha256 $requestBytes) -ceq (Get-V3ReleaseSha256 (ConvertTo-V3RoutineBytes $requestRecord))) 'V3_ENTRY_RESUME_REBIND_REQUEST_BINDING_HOLD'
      Write-Host ('MINIPC: Verwende vorhandene Notebook-Anforderung fuer '+$ReleaseId+'.')
     }else{
      $requestBytes=ConvertTo-V3RoutineBytes $requestRecord
      Need (-not (Test-Path -LiteralPath ($prefix+'.cas.attempted.json'))) 'V3_ENTRY_RESUME_RESOLUTION_STATE_CHANGED_HOLD'
      Write-V3RoutineNewBytes $requestPath $requestBytes
      Write-Host ('MINIPC: Notebook-Anforderung fuer '+$ReleaseId+' bereitgestellt.')
     }
     $responseLeaf=$refreshStem+'.ready.json'
     # This local context can only receive the exact Notebook response.
     # The dispatch guard still requires authenticated NO_ATTEMPT below.
     $preCasNotebookRequest=[pscustomobject]@{
      share=$context.share;ready_leaf=$responseLeaf;release_id=$ReleaseId;
      request_sha256=(Get-V3ReleaseSha256 $requestBytes);hold_pins=[pscustomobject]$historicalHoldPins}
     $responseBytes=Wait-V3RoutineMarker $context.share $responseLeaf $WaitSeconds $null $null $preCasNotebookRequest -AsBytes
     Write-Host 'MINIPC: Notebook-Antwort erhalten. Pruefe Signatur und Cloud-Zustand.'
     $ready=Read-V3ReleaseJson -ObjectScopedKeys $responseBytes
     Need ([string]$ready.release_id -ceq $ReleaseId -and [string]$ready.mode -ceq $modeName -and
      [string]$ready.request_sha256 -ceq (Get-V3ReleaseSha256 $requestBytes)) 'V3_ENTRY_RESUME_REBIND_RESPONSE_BINDING_HOLD'
     Need ([string]$ready.status -ceq 'READY') 'V3_ENTRY_RESUME_NOTEBOOK_REFRESH_HOLD_NO_REPLAY'
     $selectedPin=[string]$ready.files.'approval.json'
     Need ($selectedPin -cmatch '^[a-f0-9]{64}$') 'V3_ENTRY_RESUME_REBIND_PIN_HOLD'
     $address='rb-'+$selectedPin
     $selected=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $context.share ($address+'.ready.json') 16384)
     foreach($name in @('approval.json','approval.cms','reader.json','reader.cms')){
      Need ([string]$selected.files.$name -ceq [string]$ready.files.$name) 'V3_ENTRY_RESUME_REBIND_MARKER_HOLD'
     }
     $approval=Assert-V3RoutinePriorPhaseSignature $context $modeName $selectedPin $(if($resolveSuperseded){'V3_PAPER_SAME_SERIES_REBIND_RESOLVE'}else{$data.scope})
     Assert-V3RoutineResolveOnlyBinding $approval.bindings $resolveSuperseded
     $reader=Read-V3RoutineSharedBytes $context.share ($address+'.reader.json') 65536 ([string]$ready.files.'reader.json')
     $cms=Read-V3RoutineSharedBytes $context.share ($address+'.reader.cms') 32768 ([string]$ready.files.'reader.cms')
     $receipt=Assert-V3RoutineObservationReader $context $reader $cms $data.readbytes $context.transition.previous
     Need ($receipt.PSObject.Properties['rebind_attempt_state'] -and
      [string]$receipt.rebind_attempt_state -ceq 'NO_ATTEMPT') 'V3_ENTRY_RESUME_REBIND_ATTEMPT_STATE_HOLD'
     Need ((Test-V3SameSeriesReaderCurrent $receipt) -and
      [string]$approval.bindings.plan_sha256 -ceq $context.prepin -and
      [string]$approval.bindings.stop_receipt_sha256 -ceq $stop.sha -and
      [string]$approval.bindings.same_series_package_binding_sha256 -ceq $context.admissionpin -and
      [string]$approval.bindings.host_receipt_sha256 -ceq [string]$ready.files.'reader.json') 'V3_ENTRY_RESUME_REBIND_REFRESH_BINDING_HOLD'
     if($null -ne $responseBytes){
      $verifiedPreCasResume=[pscustomobject]@{
       share=$context.share;ready_leaf=$responseLeaf;release_id=$ReleaseId;
       predecessor_verified=$true;hold_pins=[pscustomobject]$historicalHoldPins;
       response_sha256=(Get-V3ReleaseSha256 $responseBytes)}
      $null=Wait-V3RoutineMarker $context.share $responseLeaf $WaitSeconds $null $verifiedPreCasResume
     }
     $repairSql=Read-V3RoutineRepairSql ([string]$repairCommit) $pins
     $V3NativeReaderRepair=[pscustomobject]@{
      release_id=$ReleaseId;writer_commit=$context.commit;repair_commit=$repairCommit;
      stop_receipt_sha256=$stop.sha;reader_sha256=[string]$context.pre.reader_definition_sha256;
      sql_sha256=(Get-V3ReleaseSha256 $repairSql);installed_pins=$pins}
     $stem=Join-Path $local $address
     $paths.ApprovalJson=$stem+'.approval.json';$paths.ApprovalCms=$stem+'.approval.cms'
     $paths.HostReceiptJson=$stem+'.reader.json';$paths.HostReceiptCms=$stem+'.reader.cms'
     $row=@{mode=$modeName;approval_json=$paths.ApprovalJson;approval_cms=$paths.ApprovalCms;
      reader_json=$paths.HostReceiptJson;reader_cms=$paths.HostReceiptCms}
     Copy-V3RoutineSignedPhase $context.share $local $ReleaseId $row $ready $address
     Write-Host 'MINIPC: Notebook-Nachweise geprueft und uebernommen.'
     $missingPhase=@($paths.Values | Where-Object {-not (Test-Path -LiteralPath $_ -PathType Leaf)})
    }
   }
  }
  if($missingPhase.Count){
   . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
   $stop=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes ($prefix+'.same-series.stop.attempted.json') 65536)
   $prePin=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $local 'precommit.json'))
   $admissionPin=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $paths.AdmissionJson)
   if($stop.PSObject.Properties['operation_commit'] -and $stop.PSObject.Properties['operation_precommit_sha256'] -and
      $stop.PSObject.Properties['operation_package_sha256'] -and
      [string]$stop.operation_commit -ceq $ReleaseCommit -and [string]$stop.operation_precommit_sha256 -ceq $prePin -and
      [string]$stop.operation_package_sha256 -ceq $admissionPin){
    $mapping=@(Get-SmbShare -Name 'Mistral_450' -ErrorAction Stop)
    Need ($mapping.Count -eq 1 -and ([string]$mapping[0].Path).TrimEnd('\') -ieq 'D:') 'V3_ENTRY_RESUME_MISTRAL_MAPPING_HOLD'
    $share=Join-Path (Join-Path ([string]$mapping[0].Path) 'V3-PR682-Authority-Handoff') $ReleaseId
    $handoff=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share 'handoff.ready.json' 16384)
    Need ([string]$handoff.release_id -ceq $ReleaseId -and [string]$handoff.release_commit -ceq $ReleaseCommit -and
     [string]$handoff.precommit_sha256 -ceq $prePin -and [string]$handoff.admission_sha256 -ceq $admissionPin) 'V3_ENTRY_RESUME_HANDOFF_IDENTITY_HOLD'
    # A native phase may have completed just before the coordinator was
    # interrupted. Relay only its exact existing local return, never rerun it.
    $completedPhases=@(
     @{mode='PaperSameSeriesStop';local='same-series.stop.completed';shared='stop.completed.json';pin='stop_receipt_sha256'}
     @{mode='PaperSameSeriesRebind';local='cas.returned';shared='cas.returned.json';pin=''}
     @{mode='PaperSameSeriesPrepareStart';local='same-series.prepare.completed';shared='prepared.completed.json';pin='receipt_sha256'}
    )
    foreach($completedPhase in $completedPhases){
     if($completedPhase.local -cnotin $markers -or (Test-Path -LiteralPath (Join-Path $share $completedPhase.shared))){continue}
     $result=@{}
     if($completedPhase.pin){
      $result[$completedPhase.pin]=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes ($prefix+'.'+$completedPhase.local+'.json'))
     }
     Publish-V3RoutineOriginalReceipt @{id=$ReleaseId;share=$share} $completedPhase.mode $result
    }
    $readyOnShare=Test-Path -LiteralPath (Join-Path $share ($nextPhase+'.ready.json')) -PathType Leaf
    $missingPlanFiles=$nextPhase -cne 'PaperSameSeriesRebind' -and
     (-not (Test-Path -LiteralPath $paths.PaperPlanJson -PathType Leaf) -or
      -not (Test-Path -LiteralPath $paths.RuntimeSpecJson -PathType Leaf))
    if($missingPlanFiles -and ($readyOnShare -or
       (Test-Path -LiteralPath (Join-Path $share ($nextPhase+'.request.json')) -PathType Leaf))){
     # The original coordinator may have published the request before the
     # local plan transfer survived. Re-derive it without asking for CMS again.
     $original=@{}
     foreach($key in @('pre','transition','oldplan','oldspec','oldapproval','oldcms','admission')){
      $original[$key]=Read-V3RoutineSharedBytes $share ($key+'.bin')
     }
     $context=New-V3RoutineReleaseContext $original $prePin $ReleaseCommit $ReleaseId $stage $admissionPin $share $WaitSeconds
     $data=Get-V3RoutinePhaseData $context $nextPhase
     $derived=@(@{path=$paths.PaperPlanJson;bytes=$data.planbytes},
                @{path=$paths.RuntimeSpecJson;bytes=$data.post.specbytes})
     foreach($file in $derived){
      if(Test-Path -LiteralPath $file.path -PathType Leaf){
       Need ((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $file.path)) -ceq
        (Get-V3ReleaseSha256 $file.bytes)) 'V3_ENTRY_RESUME_LOCAL_PHASE_IDENTITY_HOLD'
      }else{Write-V3RoutineNewBytes $file.path $file.bytes}
     }
    }
    if(-not $readyOnShare){
     if(Test-Path -LiteralPath (Join-Path $share ($nextPhase+'.request.json'))){
      Write-Host 'NOTEBOOK: vorhandene Phasenanforderung wird fortgesetzt.'
      $null=Wait-V3RoutineMarker $share ($nextPhase+'.ready.json') $WaitSeconds
     }else{
      $original=@{}
      foreach($key in @('pre','transition','oldplan','oldspec','oldapproval','oldcms','admission')){
       $original[$key]=Read-V3RoutineSharedBytes $share ($key+'.bin')
      }
      $context=New-V3RoutineReleaseContext $original $prePin $ReleaseCommit $ReleaseId $stage $admissionPin $share $WaitSeconds
      $row=@($context.chain.phases | Where-Object {$_.mode -ceq $nextPhase})
      Need ($row.Count -eq 1) 'V3_ENTRY_RESUME_NATIVE_PHASE_HOLD'
      Write-Host 'NOTEBOOK: vorhandenen Operator einmal im Notebook-Modus starten, falls er nicht mehr läuft.'
      Receive-V3RoutinePhase $context $row[0]
     }
    }
   }
  }
  $localItem=Get-Item -LiteralPath $local -Force -ErrorAction SilentlyContinue
  if($null -ne $localItem -and $localItem.PSIsContainer -and
     -not [bool]($localItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -and
     (Test-Path -LiteralPath $paths.PaperPlanJson -PathType Leaf) -and
     (Test-Path -LiteralPath $paths.AdmissionJson -PathType Leaf)){
   $phaseFiles=@($paths.ApprovalJson,$paths.ApprovalCms,$paths.HostReceiptJson,$paths.HostReceiptCms)
   if($nextPhase -ceq 'PaperActivate'){
    $phaseFiles+=@((Join-Path $local 'runtime-approval.json'),(Join-Path $local 'runtime-approval.cms'))
   }
   if(@($phaseFiles | Where-Object {-not (Test-Path -LiteralPath $_ -PathType Leaf)}).Count){
    $mapping=@(Get-SmbShare -Name 'Mistral_450' -ErrorAction Stop)
    Need ($mapping.Count -eq 1 -and ([string]$mapping[0].Path).TrimEnd('\') -ieq 'D:') 'V3_ENTRY_RESUME_MISTRAL_MAPPING_HOLD'
    $share=Join-Path (Join-Path ([string]$mapping[0].Path) 'V3-PR682-Authority-Handoff') $ReleaseId
    $leaf=$nextPhase+'.ready.json'
    if(Test-Path -LiteralPath (Join-Path $share $leaf) -PathType Leaf){
     $marker=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share $leaf 16384)
     $row=@{mode=$nextPhase;approval_json=$paths.ApprovalJson;approval_cms=$paths.ApprovalCms;
      reader_json=$paths.HostReceiptJson;reader_cms=$paths.HostReceiptCms}
     Copy-V3RoutineSignedPhase $share $local $ReleaseId $row $marker
    }
   }
  }
  # The local ready marker is only a transfer-completion hint. An
  # interruption after the last file copy must not require recreating it.
  $readyPath=$stem+'.ready.json'
  $complete=-not @($paths.Values | Where-Object {-not (Test-Path -LiteralPath $_ -PathType Leaf)}).Count
  if($nextPhase -ceq 'PaperActivate'){
   $complete=$complete -and
    (Test-Path -LiteralPath (Join-Path $local 'runtime-approval.json') -PathType Leaf) -and
    (Test-Path -LiteralPath (Join-Path $local 'runtime-approval.cms') -PathType Leaf)
  }
  if($complete){
   if(Test-Path -LiteralPath $readyPath){
    $ready=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes $readyPath 16384)
    Need ([string]$ready.release_id -ceq $ReleaseId) 'V3_ENTRY_RESUME_LOCAL_PHASE_IDENTITY_HOLD'
   }
   foreach($key in $paths.Keys){Set-Variable -Name $key -Value $paths[$key]}
   $AdmissionSha256=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $AdmissionJson)
   $Phase=$nextPhase
  }
 }
 if($Phase){
  Need ($Phase -ceq $nextPhase -and $Phase -cin @('PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperActivate') -and
   'same-series.stop.completed' -cin $markers) 'V3_ENTRY_RESUME_PHASE_UNCONFIRMED_NO_REPLAY'
  Need ($ApprovalJson -and $ApprovalCms -and $AdmissionJson -and $PaperPlanJson -and $HostReceiptJson -and $HostReceiptCms) 'V3_ENTRY_RESUME_EXISTING_SIGNED_PHASE_INPUTS_REQUIRED'
  $approvalItem=Get-Item -LiteralPath $ApprovalJson -Force
  Need (-not $approvalItem.PSIsContainer -and $approvalItem.Length -gt 0 -and $approvalItem.Length -le 1048576 -and
   -not [bool]($approvalItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_RESUME_APPROVAL_FILE_HOLD'
  $approval=Get-Content -LiteralPath $ApprovalJson -Raw | ConvertFrom-Json
  Need ([string]$approval.release_id -ceq $ReleaseId -and [string]$approval.release_commit -ceq $ReleaseCommit) 'V3_ENTRY_RESUME_APPROVAL_RELEASE_HOLD'
  # New same-series STOP markers are written only after central or native
  # confirmation. Reuse applies to a proven forward continuation only.
  if($Phase -ceq $nextPhase -and $Phase -cin @('PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperActivate') -and
     'same-series.stop.completed' -cin $markers){
   $stop=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes ($prefix+'.same-series.stop.attempted.json') 65536)
   $bind=$approval.bindings
   $preName=if($Phase -ceq 'PaperSameSeriesRebind'){'plan_sha256'}else{'same_series_precommit_plan_sha256'}
   $priorCommit=$stop.PSObject.Properties['operation_commit']
   $priorPrecommit=$stop.PSObject.Properties['operation_precommit_sha256']
   $priorPackage=$stop.PSObject.Properties['operation_package_sha256']
   $boundPackage=$bind.PSObject.Properties['same_series_package_binding_sha256']
   if($priorCommit -and $priorPrecommit -and $priorPackage -and $boundPackage){
    $reuseOperationCode=([string]$priorCommit.Value -ceq $ReleaseCommit -and
     [string]$priorPrecommit.Value -cmatch '^[a-f0-9]{64}$' -and
     [string]$priorPrecommit.Value -ceq [string]$bind.$preName -and
     [string]$priorPackage.Value -cmatch '^[a-f0-9]{64}$' -and
     [string]$priorPackage.Value -ceq [string]$boundPackage.Value -and
     [string]$priorPackage.Value -ceq $AdmissionSha256)
   }
  }
  Need $reuseOperationCode 'V3_ENTRY_RESUME_PHASE_UNCONFIRMED_NO_REPLAY'
  # Native dispatch authenticates CMS, rechecks original receipts and writes
  # its existing immutable attempted latch before any effect.
  $resumeId=$ReleaseId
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
   next_action=$action;next_mode=$nextMode;next_phase=$nextPhase;
   native_markers=$markers;epoch_attempts=$epochMarkers.Count;production_replayed=$false} | ConvertTo-Json -Compress
  return
 }
}
if($Mode -ceq 'Rollback' -and $RollbackReadOnly){
 $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
 if(@($task.Actions).Count -eq 1 -and [string]$task.Actions[0].Arguments -cmatch
    ' --runtime-spec "C:\\Users\\ADMIN\\Trading\\Staging\\V3Routine-(V3-ONETIME-[a-f0-9]{32})\\runtime-spec\.json"'){
  $id=$Matches[1]
  Need ($id -ceq [string]$current.release_id) 'V3_CURRENT_OPERATION_ROLLBACK_ID_HOLD'
  $local=Join-Path $trading ('Staging\V3Routine-'+$id)
  $stateBase=Join-Path (Join-Path $trading 'State') $id
  Need ((Test-Path -LiteralPath ($stateBase+'.cas.returned.json') -PathType Leaf) -and
   (Test-Path -LiteralPath ($stateBase+'.activate.attempted.json') -PathType Leaf)) 'V3_ENTRY_SAME_SERIES_CAS_UNCONFIRMED'
  $planFile=Join-Path $local 'runtime-plan.json'
  $plan=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $planFile)
  $commit=[string]$plan.repo_sha
  Need ($commit -cmatch '^[a-f0-9]{40}$') 'V3_ENTRY_SAME_SERIES_COMMIT_HOLD'
  . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
  $mapping=@(Get-SmbShare -Name 'Mistral_450' -ErrorAction Stop)
  Need ($mapping.Count -eq 1 -and ([string]$mapping[0].Path).TrimEnd('\') -ieq 'D:') 'V3_ENTRY_RESUME_MISTRAL_MAPPING_HOLD'
  $share=Join-Path (Join-Path ([string]$mapping[0].Path) 'V3-PR682-Authority-Handoff') $id
  $handoff=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share 'handoff.ready.json' 16384)
  Need ([string]$handoff.release_id -ceq $id -and [string]$handoff.release_commit -ceq $commit) 'V3_ENTRY_RECOVERY_HANDOFF_IDENTITY_HOLD'
  $stem=Get-V3RoutineRestoreRequestStem $share 'PaperSameSeriesReadOnly' $ReleaseCommit
  if(-not $stem){$stem='PaperSameSeriesReadOnly-'+[guid]::NewGuid().ToString('N')}
  $request=Join-Path $share ($stem+'.request.json')
  if(-not (Test-Path -LiteralPath $request)){
   Write-V3RoutineNewBytes $request (ConvertTo-V3RoutineBytes @{
    mode='PaperSameSeriesReadOnly';release_id=$id;release_commit=$ReleaseCommit;original_commit=$commit;
    plan_sha256=(Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $planFile))})
  }
  Write-Host 'NOTEBOOK: vorhandenen Operator einmal im Notebook-Modus starten.'
  $marker=Wait-V3RoutineMarker $share ($stem+'.ready.json') $WaitSeconds
  Need ([string]$marker.release_id -ceq $id -and [string]$marker.status -ceq 'CURRENT_SIGNED_CLOUD_IDENTITY') 'V3_ROUTINE_OPERATION_READER_PENDING'
  $reader=Join-Path $local ($stem+'.reader.json')
  $cms=Join-Path $local ($stem+'.reader.cms')
  foreach($entry in @(@{Name='reader.json';Path=$reader;Pin=$marker.reader_sha256},
                    @{Name='reader.cms';Path=$cms;Pin=$marker.cms_sha256})){
   Need ([string]$entry.Pin -cmatch '^[a-f0-9]{64}$') 'V3_ROUTINE_SIGNED_FILE_PIN_HOLD'
   if(Test-Path -LiteralPath $entry.Path){
    Need ((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $entry.Path)) -ceq [string]$entry.Pin) 'V3_ROUTINE_LOCAL_SIGNED_FILE_DRIFT_HOLD'
   }else{Write-V3RoutineNewBytes $entry.Path (Read-V3RoutineSharedBytes $share ($stem+'.'+$entry.Name) 65536 $entry.Pin)}
  }
  $nativeRoot=Join-Path $trading ('Staging\V3Paper-INACTIVE-'+$commit.Substring(0,12))
  $readbackArgs=@{Mode='PaperResume';RollbackReadOnly=$true;PackageRoot=$nativeRoot;ExpectedReleaseCommit=$commit;
   ApprovalJson=(Join-Path $local 'runtime-approval.json');ApprovalCms=(Join-Path $local 'runtime-approval.cms');
   AuthorityAdmissionJson=(Join-Path $local 'authority-admission.json');ExpectedAuthorityAdmissionSha256=[string]$handoff.admission_sha256;
   PaperPlanJson=$planFile;HostReceiptJson=$reader;HostReceiptCms=$cms}
  & (Join-Path $PSScriptRoot 'v3-one-time-release.ps1') @readbackArgs
  return
 }
}
$routes=@{Start='PaperRoutineRestart';Stop='PaperRoutineStop';Restart='PaperRoutineRestart';
 Parameters='PaperStagePositionParameters';Resume=$Phase;Restore='PaperSameSeriesRestore';Rollback='PaperRollback'}
if($routes.ContainsKey($Mode)){
 $nativeMode=$routes[$Mode]
 # Discover completed original handoffs in the existing operation folders.
 # Selection grants no authority: the native phase still verifies CMS, age,
 # package, actual state and repeat protection before any modification.
 if($Mode -cin @('Restore','Rollback') -and
    -not ($ApprovalJson -or $ApprovalCms -or $PaperPlanJson -or $HostReceiptJson -or $HostReceiptCms -or $AdmissionJson)){
  . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
  $current=Get-V3RoutineCurrentSelection (Join-Path $trading 'State')
  $ReleaseCommit=[string]$current.release_commit
  $stage=Join-Path $trading ('Staging\V3Paper-INACTIVE-'+$ReleaseCommit.Substring(0,12))
  $recoveryDirs=Get-Item -LiteralPath (Join-Path $trading ('Staging/V3Routine-'+[string]$current.release_id)) -ErrorAction Stop
  $recovery=@(foreach($dir in $recoveryDirs){
   if($dir.Name -cnotmatch '^V3Routine-(V3-ONETIME-[a-f0-9]{32})$' -or
      [bool]($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)){continue}
   $id=$Matches[1]
   $candidateMode=$nativeMode
   $stateBase=Join-Path (Join-Path $trading 'State') $id
   if($Mode -ceq 'Rollback' -and -not $Phase -and -not $RollbackReadOnly -and
      (Test-Path -LiteralPath ($stateBase+'.same-series.stop.completed.json') -PathType Leaf)){
    # Same-series reversal before CAS is the existing native Restore phase.
    # An attempted transition must go through its original readback instead.
    $blocked=@('cas.attempted','cas.returned','same-series.restore.attempted','same-series.prepare.attempted','activate.attempted','rollback.attempted' |
     Where-Object {Test-Path -LiteralPath ($stateBase+'.'+$_+'.json')})
    if($blocked.Count){continue}
    $candidateMode='PaperSameSeriesRestore'
   }
   $stem=Join-Path $dir.FullName $candidateMode
   $paths=@{ApprovalJson=$stem+'.approval.json';ApprovalCms=$stem+'.approval.cms';
    HostReceiptJson=$stem+'.reader.json';HostReceiptCms=$stem+'.reader.cms';
    AdmissionJson=(Join-Path $dir.FullName 'authority-admission.json')}
   $anchor= switch -CaseSensitive ($candidateMode) {
    'PaperSameSeriesRestore' { @{Suffix='same-series.stop.attempted';Commit='operation_commit';Pin='operation_package_sha256'} }
    'PaperRollback' { @{Suffix='prepare.attempted';Commit='operation_commit';Pin='operation_admission_sha256'} }
   }
   if($null -eq $anchor){continue}
   $attemptPath=Join-Path (Join-Path $trading 'State') ($id+'.'+$anchor.Suffix+'.json')
   if(-not (Test-Path -LiteralPath $attemptPath -PathType Leaf)){continue}
   if(-not (Test-Path -LiteralPath $paths.AdmissionJson -PathType Leaf)){continue}
   $attempt=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $attemptPath)
   $commitProperty=$attempt.PSObject.Properties[$anchor.Commit]
   $pinProperty=$attempt.PSObject.Properties[$anchor.Pin]
   if(-not $commitProperty -or [string]$commitProperty.Value -cne $ReleaseCommit -or
      -not $pinProperty -or [string]$pinProperty.Value -cnotmatch '^[a-f0-9]{64}$' -or
      (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $paths.AdmissionJson)) -cne [string]$pinProperty.Value){continue}
   $paths.AdmissionSha256=[string]$pinProperty.Value
   if($nativeMode -ceq 'PaperRollback' -and
      (Test-Path -LiteralPath (Join-Path (Join-Path $trading 'State') ($id+'.rollback.attempted.json')))){continue}
   [pscustomobject]@{Id=$id;Local=$dir.FullName;Paths=$paths;Attempt=$attempt;NativeMode=$candidateMode}
  })
  Need ($recovery.Count -eq 1) 'V3_ENTRY_RECOVERY_REQUIRES_ONE_MATCHING_SIGNED_HANDOFF'
  $id=$recovery[0].Id
  $local=$recovery[0].Local
  $paths=$recovery[0].Paths
  $nativeMode=$recovery[0].NativeMode
   if($nativeMode -ceq 'PaperSameSeriesRestore' -and -not $installed){
    # Authenticate the protected repair operator before asking for a fresh
    # independent reader. The signed original PackageRoot remains unchanged.
    $head=Get-V3EntryProtectedMerge
    Need ([string]$head.sha -ceq $repairCommit) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
    $tree=@(& git -C $source rev-parse 'HEAD^{tree}')
    Need ($LASTEXITCODE -eq 0 -and $tree.Count -eq 1 -and $tree[0] -ceq [string]$head.tree) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
    Assert-V3EntryGitSourcePins (Join-Path $trading 'Repos/kraken-eur-scanner') $repairCommit $source @('tools/v3-paper-operation.ps1','tools/v3-one-time-release-authorization.psm1','tools/v3-one-time-paper-release.ps1','tools/v3-one-time-paper-same-series.ps1','tools/v3-one-time-release.ps1','tools/v3-one-time-originalhost-release.psm1')
   }
   if($nativeMode -cin @('PaperSameSeriesRestore','PaperRollback')){
    # Keep the exact local operation identity across a transport timeout.
    $planPin=if($nativeMode -ceq 'PaperSameSeriesRestore'){
     Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $local 'precommit.json'))
    }else{[string]$recovery[0].Attempt.operation_plan_sha256}
    Need ($planPin -cmatch '^[a-f0-9]{64}$' -and $paths.AdmissionSha256 -cmatch '^[a-f0-9]{64}$') 'V3_ENTRY_RECOVERY_HANDOFF_IDENTITY_HOLD'
    . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
    $localRequest=Join-Path $local ($nativeMode+'.request.json')
    if(Test-Path -LiteralPath $localRequest -PathType Leaf){
     $confirmed=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $localRequest 16384)
     Need ([string]$confirmed.release_id -ceq $id -and [string]$confirmed.mode -ceq $nativeMode -and
      [string]$confirmed.release_commit -ceq $ReleaseCommit -and [string]$confirmed.plan_sha256 -ceq $planPin -and
      [string]$confirmed.admission_sha256 -ceq $paths.AdmissionSha256) 'V3_ENTRY_RECOVERY_HANDOFF_IDENTITY_HOLD'
    }else{
     Confirm-V3PaperOperationCode $Mode $ReleaseCommit $id
     Write-V3RoutineNewBytes $localRequest (ConvertTo-V3RoutineBytes @{
      release_id=$id;mode=$nativeMode;release_commit=$ReleaseCommit;plan_sha256=$planPin;admission_sha256=$paths.AdmissionSha256})
    }
    $reuseOperationCode=$true
   }
   $latest=$null
   if($nativeMode -ceq 'PaperSameSeriesRestore'){
    if([string]$current.request_leaf -cmatch '^(PaperSameSeriesRestore-[a-f0-9]{32})[.]request[.]json$'){
     $generation=Join-Path $local $Matches[1]
     $latest=Get-Item -LiteralPath ($generation+'.reader.json') -ErrorAction SilentlyContinue
     # The persisted generation is authoritative even when its copy has not
     # arrived. Never fall back to an older, completed reader on disk.
     $paths.ApprovalJson=$generation+'.approval.json'
     $paths.ApprovalCms=$generation+'.approval.cms'
     $paths.HostReceiptJson=$generation+'.reader.json'
     $paths.HostReceiptCms=$generation+'.reader.cms'
    }
   }
   $missing=@('ApprovalJson','ApprovalCms','HostReceiptJson','HostReceiptCms' |
    Where-Object {-not (Test-Path -LiteralPath $paths[$_] -PathType Leaf)})
   $renew=$false
   if($nativeMode -ceq 'PaperSameSeriesRestore' -and $missing.Count -eq 0){
    $reader=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $paths.HostReceiptJson)
    . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
    $renew=-not (Test-V3SameSeriesReaderCurrent $reader)
   }
   if($missing.Count -or $renew){
    $mapping=@(Get-SmbShare -Name 'Mistral_450' -ErrorAction Stop)
    Need ($mapping.Count -eq 1 -and ([string]$mapping[0].Path).TrimEnd('\') -ieq 'D:') 'V3_ENTRY_RESUME_MISTRAL_MAPPING_HOLD'
    $share=Join-Path (Join-Path ([string]$mapping[0].Path) 'V3-PR682-Authority-Handoff') $id
    . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
    $null=Read-V3RoutineSelectedRequest $current (Split-Path $share -Parent)
    $stem=if($nativeMode -ceq 'PaperSameSeriesRestore' -and [string]$current.request_leaf -cmatch '^(PaperSameSeriesRestore-[a-f0-9]{32})[.]request[.]json$'){$Matches[1]}else{$nativeMode}
    if($nativeMode -ceq 'PaperSameSeriesRestore' -and -not $renew -and
       (Test-Path -LiteralPath (Join-Path $share ($stem+'.ready.json')) -PathType Leaf)){
     $renew=-not (Test-V3RoutineRestoreHandoffFresh $share $stem $id)
    }
    if($renew -or $latest){
     $pending=Get-V3RoutineRestoreRequestStem $share
     if($renew){
      $stem=if($pending -and $pending -cne $nativeMode){$pending}
       else{$nativeMode+'-'+[guid]::NewGuid().ToString('N')}
     }
     $paths.ApprovalJson=Join-Path $local ($stem+'.approval.json')
     $paths.ApprovalCms=Join-Path $local ($stem+'.approval.cms')
     $paths.HostReceiptJson=Join-Path $local ($stem+'.reader.json')
     $paths.HostReceiptCms=Join-Path $local ($stem+'.reader.cms')
    }
    $leaf=$stem+'.ready.json'
    if(-not (Test-Path -LiteralPath (Join-Path $share $leaf) -PathType Leaf)){
     if($nativeMode -ceq 'PaperRollback'){
      $attempt=$recovery[0].Attempt
      Need ([string]$attempt.operation_release_id -ceq $id -and
       [string]$attempt.operation_plan_sha256 -cmatch '^[a-f0-9]{64}$' -and
       [string]$attempt.approval_sha256 -cmatch '^[a-f0-9]{64}$') 'V3_ENTRY_ROLLBACK_PREPARE_IDENTITY_HOLD'
      $plans=@(Get-ChildItem -LiteralPath $local -File -Filter '*plan*.json' | Where-Object {
       (Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $_.FullName)) -ceq [string]$attempt.operation_plan_sha256})
      Need ($plans.Count -eq 1) 'V3_ENTRY_RECOVERY_REQUIRES_ONE_BOUND_PLAN'
      $original=@{pre=(Read-V3ReleaseLocalBytes $plans[0].FullName);
       admission=(Read-V3ReleaseLocalBytes $paths.AdmissionJson);
       prepareapproval=(Read-V3ReleaseLocalBytes (Join-Path $local 'PaperPrepare.approval.json'));
       preparecms=(Read-V3ReleaseLocalBytes (Join-Path $local 'PaperPrepare.approval.cms') 32768)}
      Need ((Get-V3ReleaseSha256 $original.prepareapproval) -ceq [string]$attempt.approval_sha256) 'V3_ENTRY_ROLLBACK_PREPARE_IDENTITY_HOLD'
      . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
      $null=New-V3RoutineReleaseContext $original ([string]$attempt.operation_plan_sha256) $ReleaseCommit $id $stage $paths.AdmissionSha256 $share $WaitSeconds -Mode PaperRollback
      if(-not (Test-Path -LiteralPath $share -PathType Container)){
       [void](New-Item -ItemType Directory -Path $share -ErrorAction Stop)
      }
      $pins=[ordered]@{}
      foreach($key in $original.Keys){
       $pin=Get-V3ReleaseSha256 $original[$key]
       $pins[$key]=$pin
       $name='PaperRollback.'+$key+'.bin'
       if(Test-Path -LiteralPath (Join-Path $share $name)){
        $null=Read-V3RoutineSharedBytes $share $name 65536 $pin
       }else{Write-V3RoutineNewBytes (Join-Path $share $name) $original[$key]}
      }
      $requestPath=Join-Path $share 'PaperRollback.request.json'
      if(-not (Test-Path -LiteralPath $requestPath)){
       Write-V3RoutineNewBytes $requestPath (ConvertTo-V3RoutineBytes @{
        release_id=$id;release_commit=$ReleaseCommit;mode=$nativeMode;
        plan_sha256=[string]$attempt.operation_plan_sha256;files=$pins})
      }
     }else{
     Need ($nativeMode -ceq 'PaperSameSeriesRestore') 'V3_ENTRY_RECOVERY_SIGNED_HANDOFF_NOT_READY'
     $stateBase=Join-Path (Join-Path $trading 'State') $id
     $blocked=@('cas.attempted','cas.returned','same-series.restore.attempted','same-series.prepare.attempted','activate.attempted' |
      Where-Object {Test-Path -LiteralPath ($stateBase+'.'+$_+'.json')})
     Need ((Test-Path -LiteralPath ($stateBase+'.same-series.stop.completed.json') -PathType Leaf) -and
      $blocked.Count -eq 0) 'V3_ENTRY_RESTORE_STATE_UNCONFIRMED'
     $bound=Read-V3RoutineBoundStopContext $state $id $WaitSeconds
     Need ($bound.context.commit -ceq $ReleaseCommit -and $bound.context.prepin -ceq $planPin -and
      $bound.context.admissionpin -ceq $paths.AdmissionSha256 -and
      -not (Test-V3RoutineNoRestartStop $bound.stop.value)) 'V3_ENTRY_RESTORE_STATE_UNCONFIRMED'
     $precommit=Join-Path $local 'precommit.json'
     Need ((Test-Path -LiteralPath $precommit -PathType Leaf) -and
      (Test-Path -LiteralPath (Join-Path $share 'handoff.ready.json') -PathType Leaf)) 'V3_ENTRY_RECOVERY_HANDOFF_NOT_READY'
     $handoff=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share 'handoff.ready.json' 16384)
     $prePin=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $precommit)
     Need ([string]$handoff.release_id -ceq $id -and [string]$handoff.release_commit -ceq $ReleaseCommit -and
      [string]$handoff.admission_sha256 -ceq $paths.AdmissionSha256 -and
      [string]$handoff.precommit_sha256 -ceq $prePin) 'V3_ENTRY_RECOVERY_HANDOFF_IDENTITY_HOLD'
     $requestPath=Join-Path $share ($stem+'.request.json')
     if(-not (Test-Path -LiteralPath $requestPath)){
      Write-V3RoutineNewBytes $requestPath (ConvertTo-V3RoutineBytes @{
       release_id=$id;release_commit=$ReleaseCommit;mode=$nativeMode;plan_sha256=$prePin})
     }
     }
     Write-Host 'NOTEBOOK: vorhandenen Operator einmal im Notebook-Modus starten.'
     if($nativeMode -ceq 'PaperSameSeriesRestore'){
      $request=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share ($stem+'.request.json') 16384)
      Need ([string]$request.release_id -ceq $id -and [string]$request.release_commit -ceq $ReleaseCommit -and
       [string]$request.mode -ceq $nativeMode -and [string]$request.plan_sha256 -ceq $planPin -and
       -not $request.PSObject.Properties['rebind_resolution']) 'V3_ENTRY_RECOVERY_HANDOFF_IDENTITY_HOLD'
      # Reuse the existing verified pre-CAS waiter. Preserve old HOLD bytes;
      # a new/changed HOLD still aborts. Only receive the exact Restore response.
      $holdPins=[ordered]@{}
      foreach($hold in @('minipc.hold.json','notebook.hold.json')){
       if(Test-Path -LiteralPath (Join-Path $share $hold)){
        $holdPins[$hold]=Get-V3ReleaseSha256 (Read-V3RoutineSharedBytes $share $hold 16384)
       }
      }
      $verifiedPreCasResume=[pscustomobject]@{share=$share;ready_leaf=$leaf;release_id=$id;
       predecessor_verified=$true;hold_pins=[pscustomobject]$holdPins}
      $marker=Wait-V3RoutineMarker $share $leaf $WaitSeconds $null $verifiedPreCasResume
     }else{$marker=Wait-V3RoutineMarker $share $leaf $WaitSeconds}
    }else{
     . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
     $marker=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share $leaf 16384)
    }
    $row=@{mode=$nativeMode;approval_json=$paths.ApprovalJson;approval_cms=$paths.ApprovalCms;
     reader_json=$paths.HostReceiptJson;reader_cms=$paths.HostReceiptCms}
    Copy-V3RoutineSignedPhase $share $local $id $row $marker $stem
   }
   $claims=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3ReleaseLocalBytes $paths.ApprovalJson)
   Need ([string]$claims.release_id -ceq $id -and [string]$claims.release_commit -ceq $ReleaseCommit) 'V3_ENTRY_RECOVERY_HANDOFF_IDENTITY_HOLD'
   if($nativeMode -cne 'PaperPostArchiveRestore'){
    $plans=@(Get-ChildItem -LiteralPath $local -File -Filter '*plan*.json')
    $precommit=Join-Path $local 'precommit.json'
    if(Test-Path -LiteralPath $precommit -PathType Leaf){$plans+=Get-Item -LiteralPath $precommit}
    $matching=@(foreach($file in $plans){
     if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $file.FullName)) -ceq [string]$claims.bindings.plan_sha256){$file.FullName}
    })
    Need ($matching.Count -eq 1) 'V3_ENTRY_RECOVERY_REQUIRES_ONE_BOUND_PLAN'
    $paths.PaperPlanJson=$matching[0]
   }
   foreach($key in $paths.Keys){Set-Variable -Name $key -Value $paths[$key]}
 }
 # The native recovery guards require original state evidence. Check for
 # those inputs before prompting or dispatching a state-changing phase.
 if($Mode -cin @('Restore','Rollback')){
  Need ($ApprovalJson -and $ApprovalCms -and $AdmissionJson -and $HostReceiptJson -and $HostReceiptCms -and
   ($nativeMode -ceq 'PaperPostArchiveRestore' -or $PaperPlanJson)) 'V3_ENTRY_RECOVERY_SIGNED_STATE_INPUTS_REQUIRED'
 }
 $nativeCommit=$ReleaseCommit
 if($nativeMode -cin @('PaperRoutineRestart','PaperRoutineStop','PaperStagePositionParameters')){
  $writer=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
  Need (@($writer.Actions).Count -eq 1) 'V3_ENTRY_SINGLE_ACTION_REQUIRED'
  $stage=[string]$writer.Actions[0].WorkingDirectory
  $match=[regex]::Match([string]$writer.Actions[0].Arguments,' --expected-source-sha "([a-f0-9]{40})"(?= |$)')
  Need $match.Success 'V3_ENTRY_NATIVE_SOURCE_PIN_HOLD'
  $nativeCommit=$match.Groups[1].Value
  Need ($stage -ceq (Join-Path $trading ('Staging\V3Paper-INACTIVE-'+$nativeCommit.Substring(0,12)))) 'V3_ENTRY_EXISTING_NATIVE_PACKAGE_REQUIRED'
  if($nativeMode -ceq 'PaperStagePositionParameters'){
   Need ($ParameterContractJson -and -not ($ApprovalJson -or $ApprovalCms -or $AdmissionJson -or $PaperPlanJson -or
    $RuntimeSpecJson -or $HostReceiptJson -or $HostReceiptCms -or $CaFile)) 'V3_ENTRY_PARAMETER_CONTRACT_INPUT_REQUIRED'
   & (Join-Path $PSScriptRoot 'v3-one-time-release.ps1') -Mode PaperStagePositionParameters -PackageRoot $stage `
    -ExpectedReleaseCommit $ReleaseCommit -ParameterContractJson $ParameterContractJson -ChainWaitSeconds $WaitSeconds
   return
  }
 }
 $confirmedResume=$Mode -ceq 'Resume' -and $reuseOperationCode -and
  $nativeMode -cin @('PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperActivate')
 if($installed){
  # Use installed operator code. The native routine authenticates the
  # registered writer's package even when its version differs.
  $operator=Join-Path $source 'tools/v3-one-time-release.ps1'
  Need ((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $operator 1048576)) -ceq
   $pins['tools/v3-one-time-release.ps1']) 'V3_ENTRY_NATIVE_SOURCE_PIN_HOLD'
 }elseif($nativeMode -ceq 'PaperSameSeriesRestore'){
  $operator=Join-Path $source 'tools/v3-one-time-release.ps1'
 }elseif($confirmedResume){
  # The clean repair checkout runs the native phase. The original signed
  # Writer package remains the PackageRoot and is checked by the native phase.
  $operator=Join-Path $source 'tools/v3-one-time-release.ps1'
 }else{
  $operator=Join-Path $stage 'tools/v3-one-time-release.ps1'
  Need (Test-Path -LiteralPath $operator -PathType Leaf) 'V3_ENTRY_EXISTING_NATIVE_PACKAGE_REQUIRED'
  $stageItem=Get-Item -LiteralPath $stage -Force
  Need ($stageItem.PSIsContainer -and -not [bool]($stageItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_STAGE_PATH_HOLD'
  $operatorItem=Get-Item -LiteralPath $operator -Force
  Need (-not [bool]($operatorItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'V3_ENTRY_NATIVE_OPERATOR_PATH_HOLD'
  $expectedBlob=@(& git -C $source rev-parse ("${nativeCommit}:tools/v3-one-time-release.ps1"))
  Need ($LASTEXITCODE -eq 0 -and $expectedBlob.Count -eq 1) 'V3_ENTRY_NATIVE_SOURCE_PIN_HOLD'
  $actualBlob=@(& git -C $source hash-object --no-filters -- $operator)
  Need ($LASTEXITCODE -eq 0 -and $actualBlob.Count -eq 1 -and $actualBlob[0] -ceq $expectedBlob[0]) 'V3_ENTRY_NATIVE_SOURCE_PIN_HOLD'
 }
 $params=@{Mode=$nativeMode;PackageRoot=$stage;ExpectedReleaseCommit=$nativeCommit}
 if($RollbackReadOnly){$params.RollbackReadOnly=$true}
 foreach($key in @('ApprovalJson','ApprovalCms','PaperPlanJson','RuntimeSpecJson','HostReceiptJson','HostReceiptCms','CaFile')){
  $value=Get-Variable -Name $key -ValueOnly
  if($value){$params[$key]=$value}
 }
 if($AdmissionJson){$params.AuthorityAdmissionJson=$AdmissionJson;$params.ExpectedAuthorityAdmissionSha256=$AdmissionSha256}
 if(-not ($reuseOperationCode -or $RollbackReadOnly)){
  Confirm-V3PaperOperationCode $Mode $nativeCommit $nativeMode
 }
 if($confirmedResume){
  . (Join-Path $PSScriptRoot 'v3-one-time-paper-release.ps1')
  . (Join-Path $PSScriptRoot 'v3-one-time-paper-same-series.ps1')
  $mapping=@(Get-SmbShare -Name 'Mistral_450' -ErrorAction Stop)
  Need ($mapping.Count -eq 1 -and ([string]$mapping[0].Path).TrimEnd('\') -ieq 'D:') 'V3_ENTRY_RESUME_MISTRAL_MAPPING_HOLD'
  $share=Join-Path (Join-Path ([string]$mapping[0].Path) 'V3-PR682-Authority-Handoff') $resumeId
  $handoff=Read-V3ReleaseJson -ObjectScopedKeys (Read-V3RoutineSharedBytes $share 'handoff.ready.json' 16384)
  Need ([string]$handoff.release_id -ceq $resumeId -and [string]$handoff.release_commit -ceq $ReleaseCommit -and
   [string]$handoff.admission_sha256 -ceq $AdmissionSha256) 'V3_ENTRY_RESUME_HANDOFF_IDENTITY_HOLD'
  Write-Host ('MINIPC: Fuehre '+$nativeMode+' aus. Bitte warten.')
  $repairContext=Get-Variable -Name 'V3NativeReaderRepair' -ValueOnly -ErrorAction SilentlyContinue
  if($nativeMode -ceq 'PaperSameSeriesRebind' -and $null -ne $repairContext){
   if($null -ne $readerRepairPassword){$params.PostgresPassword=$readerRepairPassword}
   if($resolveSuperseded){$params.ResolveOnly=$true}
   try{$native=@(Invoke-V3OneTimePaperRelease @params)}
   finally{if($null -ne $readerRepairPassword){$readerRepairPassword.Dispose()}}
   Need ($native.Count -eq 1) 'V3_CHAIN_NATIVE_RESULT_HOLD'
   $wire=@($native[0] | ConvertTo-Json -Depth 24 -Compress)
  }else{
   $wire=@(& $operator @params)
  }
  Need ($wire.Count -eq 1) 'V3_CHAIN_NATIVE_RESULT_HOLD'
  $result=([string]$wire[0]) | ConvertFrom-Json
  if($resolveSuperseded -and $nativeMode -ceq 'PaperSameSeriesRebind' -and [string]$result.kind -ceq 'V3_SAME_SERIES_REBIND_RESOLVED_WITHOUT_ACTIVATION'){
   Need ($result.writer_started -eq $false -and $result.retry_authorized -eq $false) 'V3_CHAIN_NATIVE_RESULT_HOLD'
   Write-Host 'MINIPC: Alter Zielstand verbindlich ohne Aktivierung geschlossen. Aktueller geschuetzter Stand folgt.'
   Invoke-V3EntryOperation Resume $resumeId
   return
  }
  $expectedKind=@{PaperSameSeriesRebind='V3_SAME_SERIES_CAS_RETURNED_INDEPENDENT_READER_REQUIRED';
   PaperSameSeriesPrepareStart='V3_SAME_SERIES_DISABLED_START_PREPARED_V1';
   PaperActivate='V3_PAPER_ORIGINALHOST_RUNTIME_READBACK_V1'}[$nativeMode]
  Need ([string]$result.kind -ceq $expectedKind) 'V3_CHAIN_NATIVE_RESULT_HOLD'
  Publish-V3RoutineOriginalReceipt @{id=$resumeId;share=$share} $nativeMode $result
  Write-Host ('MINIPC: '+$nativeMode+' abgeschlossen.')
  $wire[0]
  if($nativeMode -cne 'PaperActivate'){
   Invoke-V3EntryOperation Resume $resumeId
  }
  return
 }
 & $operator @params
 return
}
$task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
Need (@($task.Actions).Count -eq 1) 'V3_ENTRY_SINGLE_ACTION_REQUIRED'
$hb=Get-Content -LiteralPath (Join-Path $trading 'State\v3-paper-single-writer-heartbeat.json') -Raw | ConvertFrom-Json
$series=[string]$hb.series_id
Need ($series -cmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$') 'V3_ENTRY_ORIGINAL_SERIES_REQUIRED'
Need ([string]$task.State -cin @('Running','Ready','Disabled')) 'V3_ENTRY_NATIVE_PREDECESSOR_STATE_HOLD'
if($FixedEntry -and $Mode -ceq 'Update' -and -not $ReleaseId -and -not $PrecommitSha256 -and -not $ResolvedContinuation){
 $head=Get-V3EntryProtectedMerge
 $active=[regex]::Match([string]$task.Actions[0].Arguments,' --expected-source-sha "([a-f0-9]{40})"(?= |$)')
 Need $active.Success 'V3_ENTRY_NATIVE_SOURCE_PIN_HOLD'
 if([string]$head.sha -ceq $active.Groups[1].Value){Write-Host 'R7: keine neuere geschuetzte Programmversion; kein Neustart.';return}
 if([string]$head.sha -cne $ReleaseCommit -or $installed){
  $next=Get-V3EntryReviewedCheckout ([string]$head.sha) ([string]$head.tree)
  & $next -Mode Update -CaFile $CaFile
  return
 }
}
if(-not (Test-Path -LiteralPath $stage)){
 Need (-not $installed) 'V3_ENTRY_INSTALLED_PACKAGE_MISSING'
 & (Join-Path $source 'tools/stage-minipc-v3-paper-inactive.ps1') -SourceRoot $source -ExpectedSourceSha $ReleaseCommit -TradingRoot $trading -Stage -CanonicalGitBytes -RoutineSeriesId $series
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
 $pin=(Get-FileHash -LiteralPath $manifest -Algorithm SHA256).Hash.ToLowerInvariant()
 Need ($identity.repo_sha -ceq $ReleaseCommit -and $identity.successor_series_id -ceq $series -and $identity.code_identity.source_manifest_sha256 -ceq $pin) 'V3_ENTRY_EXISTING_STAGE_EVIDENCE_HOLD'
 Write-Host 'MINIPC: vorhandenes Staging und gebundene Nachweise werden weiterverwendet.'
}
$operator=Join-Path $stage 'tools/v3-one-time-release.ps1'
if(-not $ReleaseId){$ReleaseId='V3-ONETIME-'+[guid]::NewGuid().ToString('N')}
Write-Host ('Gemeinsamer Vorgang / Notebook ReleaseId: '+$ReleaseId)
$params=@{Mode='PaperRoutineUpdate';PackageRoot=$stage;ExpectedReleaseCommit=$ReleaseCommit;RoutineReleaseId=$ReleaseId;ChainWaitSeconds=$WaitSeconds}
if($PrecommitSha256){$params.ExpectedPrecommitPlanSha256=$PrecommitSha256}
if($null -ne $ContinuationPassword){$params.PostgresPassword=$ContinuationPassword}
if($CaFile){$params.CaFile=$CaFile}
& $operator @params
}

$operationMutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
$operationHeld=$false
try{
 try{$operationHeld=$operationMutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{$operationHeld=$true;throw 'V3_CURRENT_OPERATION_ABANDONED_HOLD'}
 Need $operationHeld 'V3_CURRENT_OPERATION_CONCURRENT_HOLD'
 Invoke-V3EntryOperation $Mode
}finally{if($operationHeld){$operationMutex.ReleaseMutex()};$operationMutex.Dispose()}
