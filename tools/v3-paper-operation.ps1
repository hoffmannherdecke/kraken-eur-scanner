# Single interactive entry to the existing V3 Paper release operators.
# No runtime authority, new service, scheduler, retries or alternate release path.
[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][ValidateSet('Stage','Prepare','Update','Notebook')][string]$Mode,
 [Parameter(Mandatory=$true)][ValidatePattern('^[a-f0-9]{40}$')][string]$ReleaseCommit,
 [ValidatePattern('^V3-ONETIME-[a-f0-9]{32}$')][string]$ReleaseId,
 [string]$PrecommitPlan,
 [ValidatePattern('^[a-f0-9]{64}$')][string]$PrecommitSha256,
 [string]$AdmissionJson,
 [ValidatePattern('^[a-f0-9]{64}$')][string]$AdmissionSha256,
 [string]$CaFile,
 [ValidateRange(1,3600)][int]$WaitSeconds=1800,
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

function New-V3EntryIsolatedArguments([string]$ScriptPath,[string]$Operation,[string]$Commit,[int]$Wait,[hashtable]$OptionalValues) {
 $argsList=@('-NoLogo','-NoProfile','-ExecutionPolicy','RemoteSigned','-File',$ScriptPath,
  '-Mode',$Operation,'-ReleaseCommit',$Commit,'-WaitSeconds',[string]$Wait,'-IsolatedProcess')
 foreach($key in @('ReleaseId','PrecommitPlan','PrecommitSha256','AdmissionJson','AdmissionSha256','CaFile')){
  $value=$OptionalValues[$key]
  # Separate append operations: Windows PowerShell must receive two tokens.
  if($value){$argsList+=('-'+$key);$argsList+=([string]$value)}
 }
 return $argsList
}

$source=Split-Path $PSScriptRoot -Parent
$exe=Join-Path $PSHOME 'powershell.exe'
if(-not (Test-Path -LiteralPath $exe -PathType Leaf)){$exe=Join-Path $PSHOME 'pwsh.exe'}
Need (Test-Path -LiteralPath $exe -PathType Leaf) 'V3_ENTRY_LOCAL_POWERSHELL_REQUIRED'
if(-not $IsolatedProcess){
 # Exact arguments only, never a generated command string or a password.
 $optional=@{}
 foreach($key in @('ReleaseId','PrecommitPlan','PrecommitSha256','AdmissionJson','AdmissionSha256','CaFile')){
  $optional[$key]=Get-Variable -Name $key -ValueOnly
 }
 $argsList=@(New-V3EntryIsolatedArguments $PSCommandPath $Mode $ReleaseCommit $WaitSeconds $optional)
 & $exe @argsList
 if($LASTEXITCODE -ne 0){throw 'V3_ENTRY_NATIVE_HOLD_NO_AUTOMATIC_REPLAY'}
 return
}
Need ($env:OS -ceq 'Windows_NT' -and [Environment]::UserInteractive -and $env:GITHUB_ACTIONS -ne 'true') 'V3_ENTRY_INTERACTIVE_WINDOWS_REQUIRED'
$head=@(& git -C $source rev-parse HEAD)
Need ($LASTEXITCODE -eq 0 -and $head.Count -eq 1 -and ([string]$head[0]).Trim() -ceq $ReleaseCommit) 'V3_ENTRY_EXACT_REVIEWED_CHECKOUT_REQUIRED'
$dirty=@(& git -C $source status --porcelain --untracked-files=normal)
Need ($LASTEXITCODE -eq 0 -and $dirty.Count -eq 0) 'V3_ENTRY_CLEAN_CHECKOUT_REQUIRED'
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
Need (([bool]$PrecommitPlan -eq [bool]$PrecommitSha256) -and ([bool]$AdmissionJson -eq [bool]$AdmissionSha256)) 'V3_ENTRY_EXACT_INPUT_PAIR_REQUIRED'
Need ($env:COMPUTERNAME -ceq 'MINI-PC') 'V3_ENTRY_ORIGINAL_MINIPC_REQUIRED'
$principal=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
Need ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) 'V3_ENTRY_EXISTING_ADMIN_OPERATOR_REQUIRED'
$trading='C:\Users\ADMIN\Trading'
$task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
Need (@($task.Actions).Count -eq 1) 'V3_ENTRY_SINGLE_ACTION_REQUIRED'
$hb=Get-Content -LiteralPath (Join-Path $trading 'State\v3-paper-single-writer-heartbeat.json') -Raw | ConvertFrom-Json
$series=[string]$hb.series_id
Need ($series -cmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$') 'V3_ENTRY_ORIGINAL_SERIES_REQUIRED'
Assert-V3EntryTaskMode $Mode ([string]$task.State) ([bool]$PrecommitPlan) ([bool]$ReleaseId) ([bool]$AdmissionJson)
if($PrecommitPlan){
 Need ((Get-FileHash -LiteralPath $PrecommitPlan -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $PrecommitSha256) 'V3_ENTRY_PRECOMMIT_HASH_HOLD'
 $plan=Get-Content -LiteralPath $PrecommitPlan -Raw | ConvertFrom-Json
 Need ([string]$plan.repo_sha -ceq $ReleaseCommit -and [string]$plan.series_id -ceq $series) 'V3_ENTRY_PRECOMMIT_SCOPE_HOLD'
}
if($AdmissionJson){
 Need ((Get-FileHash -LiteralPath $AdmissionJson -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $AdmissionSha256) 'V3_ENTRY_ADMISSION_HASH_HOLD'
}
$stage=Join-Path $trading ('Staging\V3Paper-INACTIVE-'+$ReleaseCommit.Substring(0,12))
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
if(-not $ReleaseId){$ReleaseId='V3-ONETIME-'+[guid]::NewGuid().ToString('N')}
Write-Host ('Gemeinsamer Vorgang / Notebook ReleaseId: '+$ReleaseId)
$params=@{Mode='PaperRoutineUpdate';PackageRoot=$stage;ExpectedReleaseCommit=$ReleaseCommit;RoutineReleaseId=$ReleaseId;ChainWaitSeconds=$WaitSeconds}
if($PrecommitPlan){$params.PaperPlanJson=$PrecommitPlan;$params.ExpectedPrecommitPlanSha256=$PrecommitSha256}
if($AdmissionJson){$params.AuthorityAdmissionJson=$AdmissionJson;$params.ExpectedAuthorityAdmissionSha256=$AdmissionSha256}
if($CaFile){$params.CaFile=$CaFile}
# Prompt locally in the isolated process. Never transport credentials.
$params.PostgresPassword=Read-Host 'Bestehendes Postgres-Passwort (wird nicht gespeichert)' -AsSecureString
try{& $operator @params}finally{$params.PostgresPassword.Dispose()}
