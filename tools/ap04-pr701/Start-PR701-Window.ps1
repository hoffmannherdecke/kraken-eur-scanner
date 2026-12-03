[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][ValidateSet('MiniPC','Notebook')][string]$Role,
 [Parameter(Mandatory=$true)][string]$WindowPackageRoot,
 [Parameter(Mandatory=$true)][ValidatePattern('^[a-f0-9]{64}$')][string]$PlanSha256,
 [string]$CaFile,
 [switch]$ResumePreStop
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if(($Role -eq 'MiniPC') -ne ($env:COMPUTERNAME -ieq 'MINI-PC')){throw 'PR701_EXACT_DEVICE_ROLE_REQUIRED'}
. (Join-Path $PSScriptRoot 'Flow-Common.ps1')
$expectedFixedInputsSha256=$fixedHash
if((Hash-File (Join-Path $WindowPackageRoot 'cutover-fixed-inputs.json')) -cne $expectedFixedInputsSha256){throw 'EXACT_PR701_WINDOW_FIXED_HASH_REQUIRED'}
$folder=Join-Path $WindowPackageRoot 'freigabefenster'
$plans=@(Get-ChildItem -LiteralPath $folder -File -Filter 'pr700-stage4-plan-*.json')
if($plans.Count -ne 1 -or (Hash-File $plans[0].FullName) -cne $PlanSha256){throw 'EXACT_STAGE4_PLAN_REQUIRED'}
$plan=Get-Content -LiteralPath $plans[0].FullName -Raw|ConvertFrom-Json
if($plan.repo_sha -cne '46c5abbd6af16266c1229943db973dc9d6b2fb4f' -or $plan.series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$'){
 throw 'EXACT_PR701_WINDOW_IDENTITY_REQUIRED'
}
$stamp=$plan.series_id.Substring(9)
if(-not $ResumePreStop){throw 'PR701_EXISTING_WINDOW_ONLY_USE_V3_PAPER_OPERATION_INSTALL'}
if($ResumePreStop){
 if($Role -cne 'MiniPC'){throw 'PR701_PRESTOP_RESUME_MINIPC_ONLY_HOLD'}
 $local='C:\Users\ADMIN\Trading\Research\V3Paper\PR700-Window-'+$stamp
 if(-not (Test-Path -LiteralPath $local -PathType Container)){
  throw 'PR701_PRESTOP_RESUME_EXISTING_WINDOW_REQUIRED'
 }
 $state=Read-Stage4Identity $local
 if([string]$state.plan.series_id -cne [string]$plan.series_id -or
    [string]$state.plan.repo_sha -cne [string]$plan.repo_sha -or
    [string]$state.plan.cas_epoch.epoch_id -cne [string]$plan.cas_epoch.epoch_id){
  throw 'PR701_PRESTOP_RESUME_STAGE4_PLAN_DRIFT'
 }
 # The sequence checks the signed phase data, writer and attempt latches.
 $admin=Read-Host 'Bestehendes PostgreSQL-Administratorpasswort nur lokal' -AsSecureString
 try{
  $sequence=@{}
  if($CaFile){$sequence.CaFile=$CaFile}
  & (Join-Path $PSScriptRoot 'MiniPC-Sequence.ps1') -ResumePreStop -WindowDirectory $local -ExpectedFixedInputsSha256 $fixedHash -AdminPassword $admin @sequence
 }finally{$admin.Dispose()}
 return
}
