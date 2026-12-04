# R7 fixed entry: source selection only; no trading or release authority.
[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][ValidateSet('Start','Stop','Restart','Install','Reinstall','Update','Parameters','Resume','Restore','Rollback','Notebook','RepairObserver','InstallStatusSync','UninstallStatusSync','InstallRuntimeSupervisor')][string]$Mode,
 [string]$ParameterContractJson,
 [string]$CaFile,
 [switch]$RollbackReadOnly
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$binding = 'UNBOUND'
$signerPin = 'UNBOUND'
function Get-V3FixedBinding([string]$Value,[string]$Downloads,[bool]$Mini) {
 $m=[regex]::Match($Value,'\A(?:(git):([a-f0-9]{40})|(package):([a-f0-9]{40}):([a-f0-9]{64}))\z')
 if(-not $m.Success){throw 'V3_FIXED_ENTRY_BINDING_HOLD'}
 if($m.Groups[1].Success){
  if(-not $Mini){throw 'V3_FIXED_ENTRY_NOTEBOOK_PACKAGE_REQUIRED'}
  $commit=$m.Groups[2].Value
  return [pscustomobject]@{value=$Value;commit=$commit;manifest='';root=(Join-Path $Downloads ('R7-Operator-'+$commit))}
 }
 $commit=$m.Groups[4].Value
 $parent=if($Mini){'C:\Users\ADMIN\Trading\Staging'}else{$Downloads}
 return [pscustomobject]@{value=$Value;commit=$commit;manifest=$m.Groups[5].Value;root=(Join-Path $parent ('V3Paper-INACTIVE-'+$commit.Substring(0,12)))}
}
function Get-V3FixedPath([string]$Path) {
 $item=Get-Item -LiteralPath $Path -Force -ErrorAction Stop
 for($p=$item;$null -ne $p;$p=$(if($p -is [IO.FileInfo]){$p.Directory}else{$p.Parent})){
  if([bool]($p.Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'V3_FIXED_ENTRY_LINK_HOLD'}
 }
 return $item
}
function Invoke-V3FixedGit([string]$Root,[string[]]$Arguments) {
 $out=@(& git.exe -C $Root @Arguments)
 if($LASTEXITCODE -ne 0){throw 'V3_FIXED_ENTRY_GIT_HOLD'}
 return $out
}
function Open-V3FixedSource($Bound) {
 $root=$Bound.root
 if(-not (Get-V3FixedPath $root).PSIsContainer){throw 'V3_FIXED_ENTRY_ROOT_HOLD'}
 $leases=[Collections.Generic.List[IO.FileStream]]::new()
 try{
  $pins=@{}
  if($Bound.manifest){
   $path=Join-Path $root 'v3-paper-inactive-source-manifest.json'
   $file=Get-V3FixedPath $path
   if($file.PSIsContainer -or $file.Length -lt 1 -or $file.Length -gt 131072){throw 'V3_FIXED_ENTRY_MANIFEST_HOLD'}
   $lease=[IO.File]::Open($path,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
   $leases.Add($lease)
   if((Get-FileHash -InputStream $lease -Algorithm SHA256).Hash -ine $Bound.manifest){throw 'V3_FIXED_ENTRY_MANIFEST_HOLD'}
   $m=Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
   if([string]$m.source_git_sha -cne $Bound.commit){throw 'V3_FIXED_ENTRY_MANIFEST_HOLD'}
   foreach($row in $m.source_manifest){
    $rel=[string]$row.relative_path
    if($pins.ContainsKey($rel)){throw 'V3_FIXED_ENTRY_MANIFEST_HOLD'}
    $pins[$rel]=[string]$row.sha256
   }
  }else{
   if((Invoke-V3FixedGit $root @('rev-parse','HEAD')) -cne $Bound.commit -or
      @(Invoke-V3FixedGit $root @('status','--porcelain','--untracked-files=normal')).Count){throw 'V3_FIXED_ENTRY_SOURCE_DRIFT_HOLD'}
  }
  # Check the code executed before the existing complete native inventory check.
  foreach($rel in @('tools/v3-paper-operation.ps1','tools/v3-one-time-release-authorization.psm1','tools/v3-one-time-paper-same-series.ps1','tools/v3-one-time-release.ps1','tools/v3-one-time-paper-release.ps1')){
   $file=Get-V3FixedPath (Join-Path $root $rel)
   if($file.PSIsContainer -or $file.Length -lt 1 -or $file.Length -gt 1048576){throw 'V3_FIXED_ENTRY_SOURCE_HOLD'}
   $lease=[IO.File]::Open($file.FullName,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
   $leases.Add($lease)
   if($Bound.manifest){
    if(-not $pins.ContainsKey($rel) -or $pins[$rel] -cnotmatch '^[a-f0-9]{64}$' -or
       (Get-FileHash -InputStream $lease -Algorithm SHA256).Hash -ine $pins[$rel]){throw 'V3_FIXED_ENTRY_SOURCE_PIN_HOLD'}
   }else{
    if((Invoke-V3FixedGit $root @('hash-object','--no-filters','--',$file.FullName)) -cne
       (Invoke-V3FixedGit $root @('rev-parse',($Bound.commit+':'+$rel)))){throw 'V3_FIXED_ENTRY_SOURCE_PIN_HOLD'}
   }
  }
  return [pscustomobject]@{operator=(Join-Path $root 'tools/v3-paper-operation.ps1');leases=$leases}
 }catch{foreach($lease in $leases){$lease.Dispose()};throw}
}
function Set-V3FixedBinding([string]$Path,[string]$Old,[string]$New) {
 if($New -cnotmatch '\A(?:git:[a-f0-9]{40}|package:[a-f0-9]{40}:[a-f0-9]{64})\z'){throw 'V3_FIXED_ENTRY_BINDING_HOLD'}
 $null=Get-V3FixedPath $Path
 $src=[IO.File]::ReadAllText($Path)
 $oldLine='$binding = '''+$Old+''''
 $newLine='$binding = '''+$New+''''
 $hits=[regex]::Matches($src,('(?m)^'+[regex]::Escape($oldLine)+'(?=\r?$)'))
 if($hits.Count -ne 1){throw 'V3_FIXED_ENTRY_BINDING_DRIFT_HOLD'}
 $m=$hits[0]
 $next=$src.Substring(0,$m.Index)+$newLine+$src.Substring($m.Index+$m.Length)
 $tmp=$Path+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
 try{
  [IO.File]::WriteAllText($tmp,$next,[Text.UTF8Encoding]::new($true))
  [IO.File]::Replace($tmp,$Path,[NullString]::Value)
 }finally{if([IO.File]::Exists($tmp)){[IO.File]::Delete($tmp)}}
}
function Get-V3FixedNewSource([string]$Downloads) {
 $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
 if(@($task.Actions).Count -ne 1){throw 'V3_FIXED_ENTRY_CURRENT_TASK_HOLD'}
 $match=[regex]::Match([string]$task.Actions[0].Arguments,' --expected-source-sha "([a-f0-9]{40})"(?= |$)')
 if(-not $match.Success){throw 'V3_FIXED_ENTRY_CURRENT_TASK_HOLD'}
 $active=$match.Groups[1].Value
 # Only an actual new native Update obtains the exact protected source.
 $repo='hoffmannherdecke/kraken-eur-scanner'
 $raw=@(& gh.exe api "repos/$repo/branches/main" --jq '{protected:.protected,sha:.commit.sha,tree:.commit.commit.tree.sha}')
 if($LASTEXITCODE -ne 0 -or $raw.Count -ne 1){throw 'V3_FIXED_ENTRY_PROTECTED_SOURCE_HOLD'}
 $head=$raw[0]|ConvertFrom-Json
 if($head.protected -ne $true -or [string]$head.sha -cnotmatch '^[a-f0-9]{40}$' -or [string]$head.tree -cnotmatch '^[a-f0-9]{40}$'){throw 'V3_FIXED_ENTRY_PROTECTED_SOURCE_HOLD'}
 $commit=[string]$head.sha
 if($commit -ceq $active){return $null}
 $bound=Get-V3FixedBinding ('git:'+$commit) $Downloads $true
 $root=$bound.root
 # A partial source download never becomes the selected checkout.
 if(-not (Test-Path -LiteralPath $root)){
  $tmp=$root+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
  try{
   $null=& git.exe init --quiet $tmp
   if($LASTEXITCODE -ne 0){throw 'V3_FIXED_ENTRY_SOURCE_INIT_HOLD'}
   $null=Invoke-V3FixedGit $tmp @('fetch','--quiet','--no-tags','--depth=1',("https://github.com/$repo.git"),$commit)
   $null=Invoke-V3FixedGit $tmp @('-c','core.autocrlf=false','checkout','--quiet','--detach',$commit)
   if((Invoke-V3FixedGit $tmp @('rev-parse','HEAD^{tree}')) -cne [string]$head.tree){throw 'V3_FIXED_ENTRY_PROTECTED_TREE_HOLD'}
   [IO.Directory]::Move($tmp,$root)
  }finally{if([IO.Directory]::Exists($tmp)){Remove-Item -LiteralPath $tmp -Recurse -Force}}
 }
 $null=Get-V3FixedPath $root
 if((Invoke-V3FixedGit $root @('rev-parse','HEAD^{tree}')) -cne [string]$head.tree){throw 'V3_FIXED_ENTRY_PROTECTED_TREE_HOLD'}
 # Preserve the actual predecessor object for checkout-mode recovery.
 $present=@(& git.exe -C $root rev-parse --verify --quiet ($active+'^{commit}'))
 if($LASTEXITCODE -ne 0 -or $present.Count -ne 1 -or $present[0] -cne $active){
  $null=Invoke-V3FixedGit $root @('fetch','--quiet','--no-tags','--depth=1',("https://github.com/$repo.git"),$active)
 }
 $null=Invoke-V3FixedGit $root @('update-ref','refs/r7/original-active',$active)
 return $bound
}
function Update-V3FixedBindingFromReadback($Bound,$Wire,[string]$Entry,[string]$Downloads,[bool]$Mini,[string]$Signer) {
 $rows=@(foreach($line in $Wire){
  try{
   $r=if($line -is [string]){$line|ConvertFrom-Json -ErrorAction Stop}else{$line}
   if($null -ne $r -and $r.PSObject.Properties['kind'] -and
      [string]$r.kind -cin @('V3_PAPER_SIGNED_PHASE_CHAIN_RETURNED_V1','V3_PAPER_ROUTINE_NOTEBOOK_HANDOFF_RETURNED_V1','V3_PAPER_ORIGINALHOST_RUNTIME_READBACK_V1')){$r}
  }catch{}
 })
 if(-not $rows.Count){return}
 if($rows.Count -ne 1){throw 'V3_FIXED_ENTRY_READBACK_AMBIGUOUS'}
 $row=$rows[0]
 if(-not $Mini -and [string]$row.cloud_observation_status -cne 'CURRENT_SIGNED_CLOUD_IDENTITY'){return}
 $readback=if([string]$row.kind -ceq 'V3_PAPER_ORIGINALHOST_RUNTIME_READBACK_V1'){$row}else{$row.native_start_readback}
 $commit=[string]$readback.release_commit
 if($Bound.manifest -and $Bound.commit -ceq $commit){return}
 if($commit -cnotmatch '^[a-f0-9]{40}$' -or [int]$readback.writer_pid -le 0 -or
    [string]$readback.runtime_approval_sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_FIXED_ENTRY_ACTIVATION_READBACK_HOLD'}
 # Reuse the native CMS/package checks and the already admitted same-series
 # signer. SMB bytes or a directory name alone can never select executable code.
 Import-Module (Join-Path $Bound.root 'tools/v3-one-time-release-authorization.psm1') -Scope Local -Force
 . (Join-Path $Bound.root 'tools/v3-one-time-paper-same-series.ps1')
 $id=if($row.PSObject.Properties['release_id']){[string]$row.release_id}else{
  if(-not $Mini){throw 'V3_FIXED_ENTRY_READBACK_RELEASE_HOLD'}
  [string](Get-V3RoutineCurrentSelection 'C:\Users\ADMIN\Trading\State').release_id
 }
 $role=if($Mini){'MiniPC'}else{'Notebook'}
 $share=Get-V3RoutineHandoffDirectory $role $id
 $raw=Read-V3RoutineSharedBytes $share 'PaperActivate.runtime-approval.json' 65536 ([string]$readback.runtime_approval_sha256)
 $claims=Read-V3ReleaseJson $raw
 $pin=[string]$claims.bindings.same_series_package_binding_sha256
 $admission=Read-V3RoutineSharedBytes $share 'admission.bin' 65536 $pin
 $a=Read-V3ReleaseJson $admission
 $actualSigner=Assert-V3ReleaseAuthorityAdmission $admission $pin $commit -AllowPaperRoutineAdmission
 if($actualSigner -cne $Signer -or [string]$a.release_id -cne $id -or
    [string]$a.series_id -cne [string]$readback.series_id){throw 'V3_FIXED_ENTRY_ACTIVATION_IDENTITY_HOLD'}
 $next=Get-V3FixedBinding ('package:'+$commit+':'+[string]$a.manifest_sha256) $Downloads $Mini
 $manifest=Read-V3SameSeriesStage $next.root ([pscustomobject]@{repo_sha=$commit;manifest_sha256=$a.manifest_sha256})
 if($Mini){
  $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
  if(@($task.Actions).Count -ne 1 -or [string]$task.Actions[0].WorkingDirectory -cne $next.root){throw 'V3_FIXED_ENTRY_ACTUAL_TASK_BINDING_HOLD'}
  $m=[regex]::Match([string]$task.Actions[0].Arguments,' --expected-source-sha "([a-f0-9]{40})"(?= |$)')
  if(-not $m.Success -or $m.Groups[1].Value -cne $commit){throw 'V3_FIXED_ENTRY_ACTUAL_TASK_BINDING_HOLD'}
  # Do not replace a working control source with an older entry that cannot
  # acquire an approved new Update. This does not affect the native rollback.
  $tokens=$null;$errors=$null
  $ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $next.root 'tools/v3-paper-operation.ps1'),[ref]$tokens,[ref]$errors)
  if(@($errors).Count -or 'StableRefresh' -cnotin @($ast.ParamBlock.Parameters|ForEach-Object {$_.Name.VariablePath.UserPath})){return}
 }
 $inventory=@{}
 foreach($field in $claims.artifacts.PSObject.Properties){
  if(-not $manifest.ContainsKey($field.Name) -or $manifest[$field.Name] -cne [string]$field.Value){throw 'V3_FIXED_ENTRY_SIGNED_ARTIFACT_HOLD'}
  $inventory[$field.Name]=$manifest[$field.Name]
 }
 foreach($rel in @('tools/v3-paper-operation.ps1','tools/v3-one-time-release-authorization.psm1','tools/v3-one-time-paper-same-series.ps1','tools/v3-one-time-release.ps1','tools/v3-one-time-paper-release.ps1')){
  if(-not $inventory.ContainsKey($rel)){throw 'V3_FIXED_ENTRY_SIGNED_ARTIFACT_HOLD'}
 }
 $auth=Assert-V3OneTimeReleaseAuthorization -Payload $raw -Cms (Read-V3RoutineSharedBytes $share 'PaperActivate.runtime-approval.cms' 32768) -ReviewedAuthorityCertificateSha256 $Signer -Scope 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -ExpectedReleaseCommit $commit -ExpectedArtifacts $inventory
 Assert-V3PaperRoutineAdmissionCmsBinding $a $auth $pin
 Set-V3FixedBinding $Entry $Bound.value $next.value
 Write-Host 'R7: dauerhaftes Operatorpaket automatisch aktualisiert.'
}
$downloads=Join-Path $env:USERPROFILE 'Downloads'
$entry=Join-Path $downloads 'R7.ps1'
if($PSCommandPath -ine $entry -or $env:OS -cne 'Windows_NT' -or $PSVersionTable.PSEdition -cne 'Desktop' -or
   -not [Environment]::UserInteractive -or $env:GITHUB_ACTIONS -eq 'true' -or $signerPin -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_FIXED_ENTRY_ORIGINAL_WINDOWS_REQUIRED'}
$mini=$env:COMPUTERNAME -ieq 'MINI-PC'
if($mini -eq ($Mode -ceq 'Notebook')){throw 'V3_FIXED_ENTRY_DEVICE_MODE_HOLD'}
if($mini){
 $principal=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
 if(-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){throw 'V3_FIXED_ENTRY_ADMIN_REQUIRED'}
}
$params=@{Mode=$Mode}
if($PSBoundParameters.ContainsKey('ParameterContractJson')){$params.ParameterContractJson=$ParameterContractJson}
if($RollbackReadOnly){$params.RollbackReadOnly=$true}
if(-not $CaFile){$ca=Join-Path $downloads 'prod-ca-2021.crt';if(Test-Path -LiteralPath $ca -PathType Leaf){$CaFile=$ca}}
if($CaFile){$params.CaFile=$CaFile}
# Reuse the originalhost mutex across source selection and native dispatch.
$mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
$held=$false;$opened=$null
try{
 try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{$held=$true;throw 'V3_CURRENT_OPERATION_ABANDONED_HOLD'}
 if(-not $held){throw 'V3_CURRENT_OPERATION_CONCURRENT_HOLD'}
 $bound=Get-V3FixedBinding $binding $downloads $mini
 $opened=Open-V3FixedSource $bound
 if($mini -and $Mode -cin @('Update','Install','Reinstall')){$params.StableRefresh=$true}
 try{$wire=@(& $opened.operator @params)}
 catch{
  if(-not $params.ContainsKey('StableRefresh') -or $_.Exception.Message -cne 'V3_ENTRY_STABLE_NEW_SOURCE_REQUIRED'){throw}
  $next=Get-V3FixedNewSource $downloads
  if($null -eq $next){Write-Host 'R7: keine neuere geschuetzte Programmversion; kein Neustart.';return}
  $newOpen=Open-V3FixedSource $next
  try{Set-V3FixedBinding $entry $bound.value $next.value}
  catch{foreach($lease in $newOpen.leases){$lease.Dispose()};throw}
  foreach($lease in $opened.leases){$lease.Dispose()}
  $opened=$newOpen;$bound=$next
  $params.Remove('StableRefresh')
  $wire=@(& $opened.operator @params)
 }
 $wire | Write-Output
 if($Mode -cin @('Update','Install','Reinstall','Resume','Notebook')){
  try{Update-V3FixedBindingFromReadback $bound $wire $entry $downloads $mini $signerPin}
  catch{Write-Warning ('R7: Operatorbindung unveraendert; Originalbetrieb nicht wiederholen. '+$_.Exception.Message)}
 }
}finally{
 if($null -ne $opened){foreach($lease in $opened.leases){$lease.Dispose()}}
 if($held){$mutex.ReleaseMutex()};$mutex.Dispose()}
