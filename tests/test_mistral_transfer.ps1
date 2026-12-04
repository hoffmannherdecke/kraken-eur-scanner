# Offline source regression only. No existing SMB account or host is touched.
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
Import-Module (Join-Path $PSScriptRoot '../tools/mistral-transfer.psm1') -Force
function Must([bool]$ok,[string]$code){if(-not $ok){throw "MISTRAL_TEST_FAILED_$code"}}
function Deny([scriptblock]$f,[string]$code){$did=$false;try{& $f|Out-Null}catch{$did=$true};Must $did $code}
Must ((Get-MistralTransferRoot MiniPc) -ceq 'D:\') 'MINIPC_LOCAL_PATH'
Must ((Get-MistralTransferRoot Notebook) -ceq 'M:\') 'NOTEBOOK_EXISTING_DRIVE'
Must ((Get-MistralTransferRoot Notebook 'V3-Cloud-Release') -ceq 'M:\V3-Cloud-Release') 'FIXED_HANDOFF'
foreach($bad in @('..\etc','./other','M:\foo','\host\share','/abs','part:bad')) {
 Deny { Get-MistralTransferRoot Notebook $bad } ('REJECT_'+$bad)
}
Deny { Copy-MistralVerifiedFile Notebook 'V3-Cloud-Release' 'missing.file' '../evil' } 'BAD_LEAF'
$module=Get-Content (Join-Path $PSScriptRoot '../tools/mistral-transfer.psm1') -Raw
Must (-not $module.Contains('Get-Volume')) 'NO_VOLUME_LABEL_ASSUMPTION'
foreach($relativePath in @('mistral-transfer.psm1','v3-paper-operation.ps1','v3-one-time-release.ps1','v3-one-time-paper-same-series.ps1')){
 $source=Get-Content (Join-Path (Join-Path $PSScriptRoot '../tools') $relativePath) -Raw
 Must ($source -notmatch '(?i)\bnet(?:\.exe)?\s+use\b|\b(?:New|Remove|Set)-(?:PSDrive|Smb(?:Global)?Mapping|SmbShare)\b|\b(?:MapNetworkDrive|RemoveNetworkDrive|WNet(?:Add|Cancel)Connection\w*)\b') ('NO_CONNECTION_MUTATION_'+$relativePath)
}
$tokens=$null
$errors=$null
$sameSeries=Join-Path $PSScriptRoot '../tools/v3-one-time-paper-same-series.ps1'
$ast=[System.Management.Automation.Language.Parser]::ParseFile($sameSeries,[ref]$tokens,[ref]$errors)
Must ($errors.Count -eq 0) 'SAME_SERIES_PARSE'
$predicate=$ast.Find({param($node)
 $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
 $node.Name -ceq 'Test-V3RoutineRebindRequestRepair'
},$false)
. ([scriptblock]::Create($predicate.Extent.Text))
$request=[pscustomobject]@{
 repair_commit='dc8d2e80d543f042dccfc9af790ba1e7688cba82'
 release_id='V3-ONETIME-90754fa988384b44bd731e6c3f2a052c'
 release_commit='b59c1bc5a07e867e4a25eb2323b3738936621d5e'
 mode='PaperSameSeriesRebind'
}
$leaf='PaperSameSeriesRebind-96251439b7ff071d17af7eed1ce3b5a8.request.json'
$nextRepair='f'*40
Must (Test-V3RoutineRebindRequestRepair $request $leaf $nextRepair) 'PENDING_REQUEST_REUSED'
Must (-not (Test-V3RoutineRebindRequestRepair $request 'other.request.json' $nextRepair)) 'OTHER_REQUEST_REJECTED'
$writerCommit=$request.release_commit
$request.release_commit='1'*40
Must (-not (Test-V3RoutineRebindRequestRepair $request $leaf $nextRepair)) 'OTHER_WRITER_REJECTED'
$request.release_commit=$writerCommit
$repairCommit=$request.repair_commit
$request.repair_commit='2'*40
Must (-not (Test-V3RoutineRebindRequestRepair $request $leaf $nextRepair)) 'OTHER_REPAIR_REJECTED'
$request.repair_commit=$repairCommit
$request.release_id='V3-ONETIME-'+('0'*32)
Must (-not (Test-V3RoutineRebindRequestRepair $request $leaf $nextRepair)) 'OTHER_RELEASE_REJECTED'
$request.repair_commit=$nextRepair
Must (Test-V3RoutineRebindRequestRepair $request $leaf $nextRepair) 'CURRENT_REPAIR_MATCH'
Write-Host 'MISTRAL_OFFLINE_CONTRACT_PASS'
