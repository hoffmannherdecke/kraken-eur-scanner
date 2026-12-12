# Isolated real Windows kernel/Task Scheduler test. Never run on the Mini-PC.
[CmdletBinding()]
param([switch]$ReleaseVariant)
$ErrorActionPreference='Stop'
if($env:OS -cne 'Windows_NT' -or $env:GITHUB_ACTIONS -cne 'true' -or
   $env:RUNNER_ENVIRONMENT -cne 'github-hosted'){
 throw 'V3_FILE_LEASE_EPHEMERAL_HOSTED_WINDOWS_ONLY'
}
$source=Join-Path (Split-Path $PSScriptRoot -Parent) 'tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1'
$originalSource=$source
if($ReleaseVariant){
 $source=Join-Path (Split-Path $PSScriptRoot -Parent) 'tools/v3-one-time-originalhost-release.psm1'
 Import-Module (Join-Path (Split-Path $PSScriptRoot -Parent) 'tools/v3-one-time-release-authorization.psm1') -Force
}
$t=$null;$e=$null
$ast=[Management.Automation.Language.Parser]::ParseFile($source,[ref]$t,[ref]$e)
if(@($e).Count){throw 'V3_FILE_LEASE_SOURCE_AST_INVALID'}
$defs=@($ast.FindAll({param($n)
 $n -is [Management.Automation.Language.FunctionDefinitionAst] -and
 $n.Name -ceq 'Open-V3Pr661DisabledTaskDefinitionLeaseSOURCE_ONLY'
},$true))
if($defs.Count -ne 1){throw 'V3_FILE_LEASE_ORIGINAL_OWNER_HELPER_MISSING'}
. ([scriptblock]::Create($defs[0].Extent.Text))
$pairDefs=@($ast.FindAll({param($n)
 $n -is [Management.Automation.Language.FunctionDefinitionAst] -and
 $n.Name -ceq 'Open-V3Pr661DisabledIntakeLeasePairSOURCE_ONLY'
},$true))
if($pairDefs.Count -ne 1){throw 'V3_FILE_LEASE_PAIR_HELPER_MISSING'}
. ([scriptblock]::Create($pairDefs[0].Extent.Text))
foreach($functionName in @('Test-V3IndependentOriginalHostCmsSignature','Test-V3Pr661SignedCloudBoundaryFields',
 'Test-V3Pr661SignedIssuerPrestopReceipt','Invoke-V3Pr661IssuerBoundIntakeStopSOURCE_ONLY',
 'Test-V3Pr515SignedPreparedAbortReadback','Test-V3Pr661HeldIntakeDefinitionPair',
 'Invoke-V3Pr661IssuerBoundIntakeRestoreSOURCE_ONLY',
 'Test-V3Pr661HostedOperatorScope','Test-V3ScopedIntakeTaskSet',
 'Test-V3Pr515FreshRecoveryIdentity','Test-V3Pr515ArmedRecoveryIdentity',
 'Test-V3Pr515QuiescedRecoveryIdentity','Test-V3Pr515CurrentOriginalBackupManifest',
 'Test-V3PrecommitCurrentCloudInventory','Resolve-V3ScopedCutoverRecovery',
 'Test-V3Pr515DisabledOnlyXmlDifference','New-V3Pr515PreparedArmedMarker',
 'Get-V3Pr515PreparedFenceSha256','Invoke-V3Pr515NativeExclusiveFenceArchiveSOURCE_ONLY',
 'Invoke-V3Pr515PrecommitRestoreSOURCE_ONLY','Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY')){
 $f=@($ast.FindAll({param($n)
  $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq $functionName
 },$true))
 if($f.Count -ne 1){throw 'V3_NATIVE_INTEGRATION_ORIGINAL_FUNCTION_MISSING'}
 . ([scriptblock]::Create($f[0].Extent.Text))
}
if($ReleaseVariant){
 $rename=@($ast.FindAll({param($n)
  $n -is [Management.Automation.Language.FunctionDefinitionAst] -and
  $n.Name -ceq 'Invoke-V3ReleasePinnedFenceRename'
 },$true))
 if($rename.Count -ne 1){throw 'V3_RELEASE_PINNED_RENAME_HELPER_MISSING'}
 . ([scriptblock]::Create($rename[0].Extent.Text))
 $enable=@($ast.FindAll({param($n)
  $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq 'Enable-V3ReleaseIntakeDefinition'
 },$true))
 if($enable.Count -ne 1){throw 'V3_RELEASE_SHARED_ENABLE_OWNER_MISSING'}
 . ([scriptblock]::Create($enable[0].Extent.Text))
 $f=@($ast.FindAll({param($n)
  $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq 'Test-V3ReleaseSignedTerminalPrestopReceipt'
 },$true))
 if($f.Count -ne 1){throw 'V3_RELEASE_TERMINAL_PRESTOP_VERIFIER_MISSING'}
 . ([scriptblock]::Create($f[0].Extent.Text))
}
Add-Type -AssemblyName System.Security.Cryptography.Pkcs
$rsa=[Security.Cryptography.RSA]::Create(2048)
$request=[Security.Cryptography.X509Certificates.CertificateRequest]::new(
 'CN=PR661-CI-NOT-A-RELEASE-OWNER',$rsa,[Security.Cryptography.HashAlgorithmName]::SHA256,
 [Security.Cryptography.RSASignaturePadding]::Pkcs1)
$cert=$request.CreateSelfSigned([datetimeoffset]::UtcNow.AddMinutes(-1),[datetimeoffset]::UtcNow.AddMinutes(10))
$hash=[Security.Cryptography.SHA256]::Create()
try{$testPin=([BitConverter]::ToString($hash.ComputeHash($cert.RawData))).Replace('-','').ToLowerInvariant()}
finally{$hash.Dispose()}
function New-IssuerTestInput {
 $data=[ordered]@{
  cloud_active_series_count=1;cloud_original_active_series_count=1
  cloud_cas_rpc_count=0;cloud_executor_can_login=$false
  cloud_observed_at_utc=[datetimeoffset]::UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss.ffffff'Z'")
  kind='V3_CAS_ISSUER_COMMITTED_PRESTOP_READER_V1' 
  observed_at_utc=[datetimeoffset]::UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss.ffffff'Z'")
  actor='v3_cas_audit_reader_actor';requested_role='v3_cas_audit_reader'
  epoch_id='V3CAS-AUDIT-99999999999999999999999999999999'
  source_sha256=('a'*64);original_fence_sha256=('b'*64);caller_acl_sha256=('c'*64)
  issuer_actor='v3_cas_inhibit_issuer_actor'
  inhibit_started_at_utc=[datetimeoffset]::UtcNow.AddSeconds(-5).ToString("yyyy-MM-dd'T'HH:mm:ss.ffffff'Z'")
  state='INHIBITED';native_stop_done=$false;unknown_count=0;cas_or_paper_authorized=$false
 }
 if($ReleaseVariant){
  $data=[ordered]@{kind='V3_CAS_PREPARED_FENCE_ABORT_READER_RECEIPT_V1';
   epoch_id=$data.epoch_id;source_sha256=$data.source_sha256;prepared_fence_sha256=$data.original_fence_sha256;
   caller_acl_sha256=$data.caller_acl_sha256;issuer_actor=$data.issuer_actor;receipt_sha256=('d'*64);
   state='ABORT_RECORDED_NOT_RELEASED';created_at_utc=$data.inhibit_started_at_utc;
   observed_at_utc=$data.observed_at_utc;cloud_active_series_count=1;cloud_original_active_series_count=1;
   cloud_cas_rpc_count=0;cloud_executor_can_login=$false;cloud_observed_at_utc=$data.cloud_observed_at_utc}
 }
 $wire=$data|ConvertTo-Json -Compress
 $bytes=[Text.Encoding]::UTF8.GetBytes($wire)
 $cms=[Security.Cryptography.Pkcs.SignedCms]::new([Security.Cryptography.Pkcs.ContentInfo]::new([byte[]]$bytes),$true)
 $signer=[Security.Cryptography.Pkcs.CmsSigner]::new($cert)
 $signer.DigestAlgorithm=[Security.Cryptography.Oid]::new('2.16.840.1.101.3.4.2.1')
 $cms.ComputeSignature($signer)
 return @{IndependentIssuerReaderJson=$bytes;IndependentIssuerReaderCms=[byte[]]$cms.Encode()
  ReviewedIssuerReaderCertificateSha256=$testPin
  ReviewedIssuerEpochId='V3CAS-AUDIT-99999999999999999999999999999999'
  ReviewedIssuerSourceSha256=('a'*64);armedFenceSha=('b'*64);ReviewedIssuerCallerAclSha256=('c'*64)}
}
if($ReleaseVariant){
 # Adapt only the external machine admission to the exact disposable scope.
 # Use the new real CMS authorization boundary on each mutation; never accept
 # production roots, registered production tasks or a free authorized flag.
 $originalAst=[Management.Automation.Language.Parser]::ParseFile($originalSource,[ref]$null,[ref]$null)
 $scope=@($originalAst.FindAll({param($n)
  $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq 'Test-V3Pr661HostedOperatorScope'
 },$true))
 . ([scriptblock]::Create($scope[0].Extent.Text.Replace('Test-V3Pr661HostedOperatorScope','Test-V3ReleaseOriginalhostScope')))
 $releaseHashes=Get-V3OneTimeReleaseArtifactInventory (Split-Path $PSScriptRoot -Parent)
 $releaseClaim=[ordered]@{
  kind='V3_ONE_TIME_RELEASE_AUTHORIZATION_V1';release_id=('V3-ONETIME-'+('e'*32));scope='ORIGINALHOST_ABORT_RESTORE'
  base_commit='5b1789e349b157d06d3109c5f0ff10d95154bf81';release_commit=('1'*40)
  not_before_utc=[datetimeoffset]::UtcNow.AddSeconds(-5).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
  expires_at_utc=[datetimeoffset]::UtcNow.AddMinutes(10).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
  project_ref='nlgzjmqgwueojlyqmoru';computer_name='MINI-PC';trading_root='C:\Users\ADMIN\Trading'
  artifacts=$releaseHashes;bindings=@{policy='TERMINAL_ABORT_BEFORE_STOP_NO_CAS_V1'}
 }
 $releasePayload=[Text.Encoding]::UTF8.GetBytes(($releaseClaim|ConvertTo-Json -Compress -Depth 5))
 $releaseCms=[Security.Cryptography.Pkcs.SignedCms]::new([Security.Cryptography.Pkcs.ContentInfo]::new($releasePayload),$true)
 $releaseSigner=[Security.Cryptography.Pkcs.CmsSigner]::new($cert)
 $releaseSigner.DigestAlgorithm=[Security.Cryptography.Oid]::new('2.16.840.1.101.3.4.2.1');$releaseCms.ComputeSignature($releaseSigner)
 $releasePhases=[Collections.Generic.List[string]]::new()
 function Assert-V3ReleaseMutationBoundary([string]$Phase){
  $null=Assert-V3OneTimeReleaseAuthorization -Payload $releasePayload -Cms ([byte[]]$releaseCms.Encode()) `
   -ReviewedAuthorityCertificateSha256 $testPin -Scope ORIGINALHOST_ABORT_RESTORE `
   -ExpectedReleaseCommit ('1'*40) -ExpectedArtifacts $releaseHashes
  if(Get-Variable terminalPath -ErrorAction SilentlyContinue){
   $v=Test-V3Pr515SignedPreparedAbortReadback -Payload ([IO.File]::ReadAllBytes($terminalPath)) `
    -Cms ([IO.File]::ReadAllBytes($terminalCmsPath)) -ReviewedCertSha256 $testPin `
    -ExpectedEpochId 'V3CAS-AUDIT-99999999999999999999999999999999' `
    -ExpectedSourceSha256 ('a'*64) -ExpectedFenceSha256 $operatorFenceSha -ExpectedAclSha256 ('c'*64)
   if($v.signed_abort_fields_and_pins_match -ne $true){throw 'V3_RELEASE_FRESH_TERMINAL_ABORT_REQUIRED_NO_REARM'}
   $releasePhases.Add($Phase)
  }
 }
}
$suffix=[guid]::NewGuid().ToString('N')
$name='PR661-CI-FileLease-'+$suffix
$secondName='PR661-CI-FileLease-'+[guid]::NewGuid().ToString('N')
if($ReleaseVariant){$script:V3ReleaseContext=[pscustomobject]@{tasks=@($name,$secondName)}}
$probeName='PR661-CI-FileLeaseProbe-'+$suffix
$temp=Join-Path $env:RUNNER_TEMP $probeName
$null=[IO.Directory]::CreateDirectory($temp)
$service=New-Object -ComObject 'Schedule.Service';$service.Connect()
$folder=$service.GetFolder('\')
function Register-Fixture([string]$TaskName,[string]$Executable,[string]$Arguments,[ValidateSet('PT1M','PT10M')][string]$ExecutionTimeLimit='PT1M'){
 if($TaskName -cnotmatch '^PR661-CI-FileLease(Probe)?-[a-f0-9]{32}$'){throw 'CI_TASK_NAME_SCOPE'}
 $d=$service.NewTask(0);$d.Principal.UserId='SYSTEM';$d.Principal.LogonType=5;$d.Principal.RunLevel=1
 $d.Settings.Enabled=$true;$d.Settings.AllowDemandStart=$true
 $d.Settings.DisallowStartIfOnBatteries=$false;$d.Settings.StopIfGoingOnBatteries=$false
 $d.Settings.ExecutionTimeLimit=$ExecutionTimeLimit
 $a=$d.Actions.Create(0);$a.Path=$Executable;$a.Arguments=$Arguments
 return $folder.RegisterTaskDefinition($TaskName,$d,2,'SYSTEM',$null,5,$null)
}
function Assert-DisabledRunDenied {
 try{$null=$folder.GetTask($name).Run($null);throw 'FAIL_DISABLED_TASK_RUN_ACCEPTED'}
 catch{
  $cause=$_.Exception;while($cause.InnerException){$cause=$cause.InnerException}
  if($cause.HResult -notin @(-2147216602,-2147024891)){throw}
 }
}
$lease=$null;$pair=$null;$runningProcess=$null;$operatorRoot=$null;$aftercareJob=$null;$completeSession=$null;$fullTaskNames=@()
try{
 # A real long-running SYSTEM process: verify stop while both definitions
 # are held, rather than testing only tasks that have already exited.
 $workerScript=Join-Path $temp 'worker.ps1';$workerPid=Join-Path $temp 'worker.pid'
 # The reader uses file existence as the publication signal.
 $worker=@'
[IO.File]::WriteAllText('__PID__.tmp',[string]$PID)
[IO.File]::Move('__PID__.tmp','__PID__')
Start-Sleep -Seconds 120
'@
 [IO.File]::WriteAllText($workerScript,$worker.Replace('__PID__',$workerPid.Replace("'","''")),
  [Text.UTF8Encoding]::new($false))
 $task=Register-Fixture $name (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') ('-NoProfile -File "'+$workerScript+'"')
 $secondTask=Register-Fixture $secondName (Join-Path $env:SystemRoot 'System32\cmd.exe') '/c exit 0'
 $null=$task.Run($null)
 for($i=0;$i -lt 40 -and -not [IO.File]::Exists($workerPid);$i++){Start-Sleep -Milliseconds 250}
 if(-not [IO.File]::Exists($workerPid)){throw 'FAIL_REAL_WORKER_NOT_STARTED'}
 $runningProcess=[Diagnostics.Process]::GetProcessById([int][IO.File]::ReadAllText($workerPid))
 # Materialize a native process handle before stopping; PID reuse cannot pass.
 $null=$runningProcess.Handle
 if($runningProcess.HasExited){throw 'FAIL_REAL_WORKER_ALREADY_EXITED'}
 $enabledRejected=$false
 try{$null=Open-V3Pr661DisabledTaskDefinitionLeaseSOURCE_ONLY $name}
 catch{if($_.Exception.Message -notlike '*REQUIRES_ALREADY_DISABLED*'){throw};$enabledRejected=$true}
 if(-not $enabledRejected){throw 'FAIL_LEASE_CAPTURED_ENABLED_TASK'}
 $issuerInput=New-IssuerTestInput
 $badInput=$issuerInput.Clone();$badInput.ReviewedIssuerReaderCertificateSha256=('0'*64)
 $signatureRejected=$false
 try{$null=Invoke-V3Pr661IssuerBoundIntakeStopSOURCE_ONLY -tasks @($name,$secondName) @badInput}
 catch{if($_.Exception.Message -notlike '*SIGNATURE_OR_PIN_HOLD*'){throw};$signatureRejected=$true}
 if(-not $signatureRejected -or -not $folder.GetTask($name).Enabled -or
    -not $folder.GetTask($secondName).Enabled -or $runningProcess.HasExited){
  throw 'FAIL_INVALID_ISSUER_MUTATED_NATIVE_STATE'
 }
 $task.Enabled=$false
 # Deliberately fail the second capture while it is still enabled. The first
 # kernel handle must be released and both original enable states preserved.
 $partialRejected=$false
 try{$null=Open-V3Pr661DisabledIntakeLeasePairSOURCE_ONLY @($name,$secondName)}
 catch{if($_.Exception.Message -notlike '*REQUIRES_ALREADY_DISABLED*'){throw};$partialRejected=$true}
 if(-not $partialRejected -or $folder.GetTask($name).Enabled -or -not $folder.GetTask($secondName).Enabled){
  throw 'FAIL_PARTIAL_PAIR_CHANGED_TASK_STATE'
 }
 $testWrite=[IO.File]::Open((Join-Path (Join-Path $env:SystemRoot 'System32\Tasks') $name),'Open','Write','ReadWrite')
 $testWrite.Dispose()
 if($ReleaseVariant){
  $instanceBefore=[string]@($folder.GetTask($name).GetInstances(0))[0].InstanceGuid
  if([string](Get-ScheduledTask -TaskName $name -TaskPath '\').State -cne 'Running'){
   throw 'FAIL_RECONCILIATION_FIXTURE_NOT_DISABLED_AND_RUNNING'
  }
  Enable-V3ReleaseIntakeDefinition -TaskName $name
  $instanceAfter=[string]@($folder.GetTask($name).GetInstances(0))[0].InstanceGuid
  if(-not $folder.GetTask($name).Enabled -or $runningProcess.HasExited -or $instanceBefore -cne $instanceAfter){
   throw 'FAIL_ENABLED_ONLY_RECONCILIATION_RESTARTED_OR_STOPPED_ORIGINAL'
  }
  Write-Output 'V3_GATE_B_NATIVE_ENABLED_ONLY_PRESERVED_RUNNING_INSTANCE_PASS'
 }else{$task.Enabled=$true}
 $issuerInput=New-IssuerTestInput
 $actualStop=Invoke-V3Pr661IssuerBoundIntakeStopSOURCE_ONLY -tasks @($name,$secondName) `
  -protected @() -native @([pscustomobject]@{arguments=('-NoProfile -File "'+$workerScript+'"')}) `
  -descendants @($runningProcess.Id) @issuerInput
 $pair=$actualStop.held_intake_definition_pair
 if($null -eq $pair -or $pair.leases.Count -ne 2 -or
    $actualStop.paper_release_authorized -ne $false){throw 'FAIL_REAL_SOURCE_STOP_OR_LEASE_HANDOFF'}
 $lease=$pair.leases[0]
 if(-not $runningProcess.WaitForExit(10000)){throw 'FAIL_REAL_WORKER_SURVIVED_STOP_WITH_HELD_PAIR'}
 foreach($entry in $pair.leases){
  if($entry.readonly_definition_handle.SafeFileHandle.IsClosed){throw 'FAIL_PAIR_NOT_HELD_DURING_STOP'}
 }
 Assert-DisabledRunDenied
 # Task.RunEx ignore-constraints is a separate native start path.
 try{$null=$folder.GetTask($name).RunEx($null,2,0,$null);throw 'FAIL_RUNEX_IGNORE_CONSTRAINTS_ACCEPTED'}
 catch{
  $cause=$_.Exception;while($cause.InnerException){$cause=$cause.InnerException}
  if($cause.HResult -notin @(-2147216602,-2147024891)){throw}
 }
 if($lease.readonly_definition_handle.SafeFileHandle.IsClosed){throw 'FAIL_LEASE_ALREADY_CLOSED'}
 $writeDenied=$false
 try{$w=[IO.File]::Open($lease.definition_path,'Open','Write','ReadWrite');$w.Dispose()}
 catch{
  $cause=$_.Exception;while($cause.InnerException){$cause=$cause.InnerException}
  if($cause.HResult -ne -2147024864){throw};$writeDenied=$true
 }
 if(-not $writeDenied){throw 'FAIL_KERNEL_FILE_WRITE_NOT_DENIED'}
 $enableDenied=$false
 try{$folder.GetTask($name).Enabled=$true}
 catch{$enableDenied=$true}
 if(-not $enableDenied -or $folder.GetTask($name).Enabled){throw 'FAIL_ADMIN_REENABLE_NOT_BLOCKED'}
 Assert-DisabledRunDenied
 $replacement=$folder.GetTask($name).Definition;$replacement.Settings.Enabled=$true
 $replaceDenied=$false
 try{$null=$folder.RegisterTaskDefinition($name,$replacement,6,'SYSTEM',$null,5,$null)}
 catch{$replaceDenied=$true}
 if(-not $replaceDenied -or $folder.GetTask($name).Enabled){throw 'FAIL_ADMIN_REREGISTRATION_NOT_BLOCKED'}
 $probeScript=Join-Path $temp 'probe.ps1';$probeResult=Join-Path $temp 'result.txt'
 $probe=@'
$ErrorActionPreference='Stop'
$s=New-Object -ComObject 'Schedule.Service';$s.Connect();$f=$s.GetFolder('\')
$run='ALLOWED';$enable='ALLOWED';$runEx='ALLOWED'
try{$null=$f.GetTask('__TASK__').Run($null)}catch{$run='DENIED'}
try{$f.GetTask('__TASK__').Enabled=$true}catch{$enable='DENIED'}
try{$null=$f.GetTask('__TASK__').RunEx($null,2,0,$null)}catch{$runEx='DENIED'}
[IO.File]::WriteAllText('__RESULT__',($run+'|'+$enable+'|'+$runEx),[Text.Encoding]::ASCII)
'@
 $probe=$probe.Replace('__TASK__',$name).Replace('__RESULT__',$probeResult.Replace("'","''"))
 [IO.File]::WriteAllText($probeScript,$probe,[Text.UTF8Encoding]::new($false))
 $probeTask=Register-Fixture $probeName (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') ('-NoProfile -ExecutionPolicy Bypass -File "'+$probeScript+'"')
 $null=$probeTask.Run($null)
 for($i=0;$i -lt 40 -and -not [IO.File]::Exists($probeResult);$i++){Start-Sleep -Milliseconds 250}
 if(-not [IO.File]::Exists($probeResult) -or [IO.File]::ReadAllText($probeResult) -cne 'DENIED|DENIED|DENIED' -or
    $folder.GetTask($name).Enabled){throw 'FAIL_SYSTEM_RUN_OR_REENABLE_NOT_BLOCKED'}
 if((Get-FileHash -LiteralPath $lease.definition_path -Algorithm SHA256).Hash.ToLowerInvariant() -cne $lease.definition_sha256){
  throw 'FAIL_HELD_TASK_DEFINITION_BYTES_CHANGED'
 }
 # Retain the SAME live pair through independent terminal CMS validation.
 # The original recovery owner's real enable/start implementation must run;
 # merely disposing handles and calling Task.Run in this test is insufficient.
 $abortWire=([ordered]@{
  kind='V3_CAS_PREPARED_FENCE_ABORT_READER_RECEIPT_V1'
  epoch_id='V3CAS-AUDIT-99999999999999999999999999999999'
  source_sha256=('a'*64);prepared_fence_sha256=('b'*64);caller_acl_sha256=('c'*64)
  issuer_actor='v3_cas_inhibit_issuer_actor';receipt_sha256=('d'*64)
  state='ABORT_RECORDED_NOT_RELEASED'
  created_at_utc=[datetimeoffset]::UtcNow.AddSeconds(-2).ToString("yyyy-MM-dd'T'HH:mm:ss.ffffff'Z'")
  observed_at_utc=[datetimeoffset]::UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss.ffffff'Z'")
  cloud_active_series_count=1;cloud_original_active_series_count=1
  cloud_cas_rpc_count=0;cloud_executor_can_login=$false
  cloud_observed_at_utc=[datetimeoffset]::UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss.ffffff'Z'")
 }|ConvertTo-Json -Compress)
 $abortBytes=[Text.Encoding]::UTF8.GetBytes($abortWire)
 $abortCms=[Security.Cryptography.Pkcs.SignedCms]::new([Security.Cryptography.Pkcs.ContentInfo]::new([byte[]]$abortBytes),$true)
 $abortSigner=[Security.Cryptography.Pkcs.CmsSigner]::new($cert)
 $abortSigner.DigestAlgorithm=[Security.Cryptography.Oid]::new('2.16.840.1.101.3.4.2.1')
 $abortCms.ComputeSignature($abortSigner)
 $restoreInput=@{TaskNames=@($name,$secondName);HeldPair=$pair;AbortPayload=$abortBytes
  AbortCms=[byte[]]$abortCms.Encode();IssuerCertificateSha256=$testPin
  EpochId='V3CAS-AUDIT-99999999999999999999999999999999';SourceSha256=('a'*64)
  OriginalArmedFenceSha256=('b'*64);CallerAclSha256=('c'*64)}
 $invalidRestore=$restoreInput.Clone();$invalidRestore.IssuerCertificateSha256=('0'*64)
 $restoreRejected=$false
 try{$null=Invoke-V3Pr661IssuerBoundIntakeRestoreSOURCE_ONLY @invalidRestore}
 catch{if($_.Exception.Message -notlike '*TERMINAL_ABORT_HOLD*'){throw};$restoreRejected=$true}
 if(-not $restoreRejected -or $folder.GetTask($name).Enabled -or $folder.GetTask($secondName).Enabled -or
    -not(Test-V3Pr661HeldIntakeDefinitionPair -Pair $pair -TaskNames @($name,$secondName))){
  throw 'FAIL_INVALID_TERMINAL_ABORT_RELEASED_LEASE_OR_REENABLED_TASK'
 }
 # A serialized/faked or already-closed lease must never enable a task.
 $pair.leases[0].readonly_definition_handle.Dispose()
 $closedRejected=$false
 try{$null=Invoke-V3Pr661IssuerBoundIntakeRestoreSOURCE_ONLY @restoreInput}
 catch{if($_.Exception.Message -notlike '*HELD_PAIR_HOLD*'){throw};$closedRejected=$true}
 if(-not $closedRejected -or $folder.GetTask($name).Enabled -or $folder.GetTask($secondName).Enabled){
  throw 'FAIL_CLOSED_PAIR_RESTORED_TASKS'
 }
 $pair.leases[0]=Open-V3Pr661DisabledTaskDefinitionLeaseSOURCE_ONLY $name
 [IO.File]::Delete($workerPid)
 $restored=Invoke-V3Pr661IssuerBoundIntakeRestoreSOURCE_ONLY @restoreInput
 if($restored.native_task_api_restore_requested -ne $true -or $restored.marker_removed_here -ne $false -or
    $restored.cas_or_paper_authorized -ne $false -or
    -not $folder.GetTask($name).Enabled -or -not $folder.GetTask($secondName).Enabled){
  throw 'FAIL_ORIGINAL_SOURCE_RESTORE_NOT_EXECUTED_OR_FALSE_RELEASE'
 }
 for($i=0;$i -lt 40 -and -not [IO.File]::Exists($workerPid);$i++){Start-Sleep -Milliseconds 250}
 if(-not [IO.File]::Exists($workerPid)){throw 'FAIL_RESTORED_REAL_WORKER_NOT_STARTED'}
 $recoveredProcess=[Diagnostics.Process]::GetProcessById([int][IO.File]::ReadAllText($workerPid))
 try{if($recoveredProcess.HasExited){throw 'FAIL_RESTORED_REAL_WORKER_EXITED'}}finally{$recoveredProcess.Dispose()}
 foreach($entry in $pair.leases){
  if(-not $entry.readonly_definition_handle.SafeFileHandle.IsClosed){throw 'FAIL_RESTORE_DID_NOT_RELEASE_PAIR'}
 }

 # Execute the ENTIRE original owner, not the extracted native child pair.
 # Only the read-only host/Cloud boundary is adapted to disposable tasks;
 # actual task mutation, CMS, process absence, lease lifetime, fence rename,
 # restored worker health and post-archive aftercare run through source code.
 $operatorRoot=Join-Path $env:RUNNER_TEMP ('PR661-CI-Operator-'+[guid]::NewGuid().ToString('N'))
 $state=Join-Path $operatorRoot 'State';$null=[IO.Directory]::CreateDirectory($state)
 $backup=Join-Path $state ('V3Paper-PreCAS-Backup-'+[guid]::NewGuid().ToString('N'))
 $null=[IO.Directory]::CreateDirectory($backup)
 $marker=New-V3Pr515PreparedArmedMarker -SuccessorId 'PAPER-V3-20261103T000000Z' `
  -ReviewedRepoSha ('1'*40) -ReviewedBundleSha ('2'*64) -ReviewedStrategySha ('3'*64)
 $markerPath=Join-Path $state 'v3-experimental-paper-old-intake-fence.json'
 [IO.File]::WriteAllText($markerPath,($marker|ConvertTo-Json -Depth 5),[Text.UTF8Encoding]::new($false))
 $markerAcl=[Security.AccessControl.FileSecurity]::new();$markerAcl.SetAccessRuleProtection($true,$false)
 foreach($sid in @('S-1-5-18','S-1-5-32-544')){
  $markerAcl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
   [Security.Principal.SecurityIdentifier]::new($sid),'FullControl','Allow'))
 }
 Set-Acl -LiteralPath $markerPath -AclObject $markerAcl
 $operatorFenceSha=Get-V3Pr515PreparedFenceSha256 $marker
 if((Get-FileHash $markerPath).Hash.ToLowerInvariant() -cne $operatorFenceSha){throw 'FAIL_FULL_OPERATOR_CANONICAL_FENCE'}
 $sourceFile=Join-Path $backup 'cloudsync-fixture.py'
 [IO.File]::WriteAllText($sourceFile,'# disposable read-only original-source fixture')
 $sourceSha=(Get-FileHash $sourceFile).Hash.ToLowerInvariant()
 foreach($n in @($name,$secondName)){$folder.GetTask($n).Stop(0)}
 $fullTaskNames=@(('PR661-CI-FileLease-'+[guid]::NewGuid().ToString('N')),
  ('PR661-CI-FileLease-'+[guid]::NewGuid().ToString('N')))
 if($fullTaskNames.Count -ne 2 -or @($fullTaskNames|Where-Object {
    $_ -cnotmatch '^PR661-CI-FileLease-[a-f0-9]{32}$'
   }).Count){throw 'CI_FULL_OPERATOR_TASK_NAME_CONSTRUCTION'}
 $fullNative=@();$fullDescendants=@()
 foreach($index in @(0,1)){
  $n=$fullTaskNames[$index];$role=if($index -eq 0){'candidate'}else{'wait'}
  $scriptFile=Join-Path $operatorRoot ($role+'.ps1');$pidFile=Join-Path $operatorRoot ($role+'.pid')
  $beat=Join-Path $state ('v2r4-paper-'+$role+'-runtime-heartbeat.json')
  $worker=@'
$ErrorActionPreference='Stop'
[IO.File]::WriteAllText('__PID__.tmp',[string]$PID)
if([IO.File]::Exists('__PID__')){[IO.File]::Replace('__PID__.tmp','__PID__',[NullString]::Value)}
else{[IO.File]::Move('__PID__.tmp','__PID__')}
[IO.File]::WriteAllText('__BEAT__',(@{status='HEALTHY';checked_at_utc=[datetimeoffset]::UtcNow.ToString('o')}|ConvertTo-Json -Compress))
# Disposable worker must outlive both bounded restore/aftercare windows.
Start-Sleep -Seconds 600
'@
  [IO.File]::WriteAllText($scriptFile,$worker.Replace('__PID__',$pidFile.Replace("'","''")).Replace('__BEAT__',$beat.Replace("'","''")))
  $argsLine='-NoProfile -File "'+$scriptFile+'"'
  $task=Register-Fixture $n (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') $argsLine 'PT10M'
  $null=$task.Run($null)
  for($i=0;$i -lt 40 -and -not [IO.File]::Exists($pidFile);$i++){Start-Sleep -Milliseconds 100}
  if(-not [IO.File]::Exists($pidFile)){throw 'FAIL_FULL_OPERATOR_WORKER_NOT_RUNNING'}
  $fullDescendants+=@([int][IO.File]::ReadAllText($pidFile))
  $fullNative+=@([pscustomobject]@{arguments=$argsLine})
  [IO.File]::WriteAllText((Join-Path $backup ($n+'.xml')),[string](Export-ScheduledTask -TaskName $n -TaskPath '\'))
 }
 # The existing independent database/CMS transaction integration is retained.
 # This host adapter substitutes only the machine-specific read-only inputs.
 function Read-V3Pr515FreshRecoveryPreview {
  param($Report,$Root,$BackupDirectory,$ExpectedCloudSha,[switch]$ExpectedArmed,[switch]$ExpectedQuiesced)
  if(-not(Test-V3Pr661HostedOperatorScope $Root $fullTaskNames) -or
     (Get-FileHash (Join-Path $BackupDirectory 'cloudsync-fixture.py')).Hash.ToLowerInvariant() -cne $ExpectedCloudSha){
   throw 'CI_READONLY_BACKUP_OR_SOURCE_CHANGED'
  }
  $digests=@(foreach($n in $fullTaskNames){
   $savedFile=Join-Path $BackupDirectory ($n+'.xml');$saved=[IO.File]::ReadAllText($savedFile)
   $live=[string](Export-ScheduledTask -TaskName $n -TaskPath '\')
   $taskState=[string](Get-ScheduledTask -TaskName $n -TaskPath '\').State
   if($ExpectedArmed){
    if($taskState -cne 'Disabled' -or -not(Test-V3Pr515DisabledOnlyXmlDifference $saved $live)){throw 'CI_READONLY_DISABLED_XML_DRIFT'}
   }elseif($taskState -cne 'Running' -or $saved -cne $live){throw 'CI_READONLY_ORIGINAL_XML_DRIFT'}
   (Get-FileHash $savedFile).Hash.ToLowerInvariant()
  })
  return [pscustomobject]@{
   kind=$(if($ExpectedArmed){'V3_PRECAS_PR515_ARMED_POSTSTOP_READONLY_COMPATIBILITY_V1'}else{'V3_PRECAS_PR515_FRESH_BACKUP_READONLY_COMPATIBILITY_V1'})
   status=$(if($ExpectedArmed){'ARMED_DISABLED_NATIVE_SOURCE_MATCH_NOT_RELEASED'}else{'COMPATIBLE_READONLY_NOT_RELEASED'})
   current_backup_directory_leaf=[IO.Path]::GetFileName($BackupDirectory)
   pr515_source_sha256=$ExpectedCloudSha;current_native_task_xml_sha256=$digests
   current_backup_valid_while_intakes_running_only=(!$ExpectedArmed)
   preview_is_not_poststop_or_independent_cloud_ack=(!$ExpectedArmed)
   two_current_native_xml_reread_pass=(!$ExpectedArmed)
   pr515_effective_cloudsync_source_consistent=$true
   external_sha_pin_independently_authenticated=$false;physical_task_restore_tested=$false
   scheduler_task_mutations=$false;cloud_cas_invoked=$false;v3_paper_activated=$false;technical_release_proofs_credited=0
   after_disable_enabled_only_native_xml_comparison=$ExpectedArmed.IsPresent
   poststop_disabled_only_native_xml_recheck_pass=$ExpectedArmed.IsPresent
   single_local_supervisor_pr515_armed_observation_only=$ExpectedArmed.IsPresent
   single_local_supervisor_pr515_quiesced_observation_only=$ExpectedQuiesced.IsPresent
   two_distinct_supervisor_cycles_verified=$false;old_intake_pid_family_absence_independently_verified=$false
   independent_cloud_cas_never_invoked_verified=$false;local_poststop_snapshot_is_not_independent_cloud_ack=$ExpectedArmed.IsPresent
  }
 }
 function Invoke-V3Pr661ScopedNativeStopSOURCE_ONLY {
  param([switch]$ReadOnlyPreflight,$IssuerPayload,$IssuerCms,$IssuerCertSha256,$ExpectedEpochId,
   $ExpectedSourceSha256,$ExpectedFenceSha256,$ExpectedAclSha256,$ReviewedCandidateRepoSha)
  if(-not $ReadOnlyPreflight -or $ExpectedFenceSha256 -cne $operatorFenceSha){throw 'CI_READONLY_PREFLIGHT_SCOPE'}
  return [pscustomobject]@{tasks=$fullTaskNames;protected=@();native=$fullNative;descendants=$fullDescendants}
 }
 $aftercareJob=Start-Job -ArgumentList $state -ScriptBlock {
  param($State)
  $limit=[datetimeoffset]::UtcNow.AddSeconds(420)
  while([datetimeoffset]::UtcNow -lt $limit){
   $present=[IO.File]::Exists((Join-Path $State 'v3-experimental-paper-old-intake-fence.json'))
   $at=[datetimeoffset]::UtcNow.ToString('o')
   [IO.File]::WriteAllText((Join-Path $State 'minipc-runtime-supervisor.json'),
    (@{status=$(if($present){'WARNING'}else{'HEALTHY'});checked_at_utc=$at;v3_paper_old_intake_fence=@{mode=$(if($present){'ARMED'}else{'NONE'})}}|ConvertTo-Json -Compress))
   [IO.File]::WriteAllText((Join-Path $State 'v2r4-paper-cloud-sync-heartbeat.json'),
    (@{status='HEALTHY';checked_at_utc=$at;v3_fence_cloud_sync_lane=$(if($present){'PRECOMMIT_ORIGINAL'}else{'ACTIVE_ORIGINAL'});series_id='PAPER-V2R4-20261009T110135Z'}|ConvertTo-Json -Compress))
   Start-Sleep -Milliseconds 100
  }
 }
 # Bind fresh CMS to the ACTUAL canonical ARMED fence, not the old child fixture.
 $fullIssuer=New-IssuerTestInput
 $fullIssuerBytes=[Text.Encoding]::UTF8.GetBytes(
  ([Text.Encoding]::UTF8.GetString($fullIssuer.IndependentIssuerReaderJson)).Replace(('b'*64),$operatorFenceSha))
 $signedIssuer=[Security.Cryptography.Pkcs.SignedCms]::new([Security.Cryptography.Pkcs.ContentInfo]::new([byte[]]$fullIssuerBytes),$true)
 $fullSigner=[Security.Cryptography.Pkcs.CmsSigner]::new($cert)
 $fullSigner.DigestAlgorithm=[Security.Cryptography.Oid]::new('2.16.840.1.101.3.4.2.1')
 $signedIssuer.ComputeSignature($fullSigner)
 $terminalPath=Join-Path $operatorRoot 'abort.json';$terminalCmsPath=Join-Path $operatorRoot 'abort.cms'
 $fullAbortBytes=[Text.Encoding]::UTF8.GetBytes($abortWire.Replace(('b'*64),$operatorFenceSha))
 [IO.File]::WriteAllBytes($terminalPath,$fullAbortBytes)
 # First attempt is deliberately signed over DIFFERENT bytes.
 [IO.File]::WriteAllBytes($terminalCmsPath,[byte[]]$abortCms.Encode())
 $fullInput=@{Root=$operatorRoot;OriginalReadback=[pscustomobject]@{};BackupFolder=$backup;ReviewedPr515Sha=$sourceSha
  SuccessorId='PAPER-V3-20261103T000000Z';ReviewedRepoSha=('1'*40);ReviewedBundleSha=('2'*64);ReviewedStrategySha=('3'*64)
  OnlyIssuedNativeStop=$true;CompleteArmedAbortRestore=$true;IsolatedTaskNames=$fullTaskNames
  ExpectedPreparedFenceSha=$operatorFenceSha;IndependentIssuerReaderJson=$fullIssuerBytes
  IndependentIssuerReaderCms=[byte[]]$signedIssuer.Encode();ReviewedIssuerReaderCertificateSha256=$testPin
  ReviewedIssuerEpochId='V3CAS-AUDIT-99999999999999999999999999999999';ReviewedIssuerSourceSha256=('a'*64)
  ReviewedIssuerCallerAclSha256=('c'*64);TerminalAbortJsonPath=$terminalPath;TerminalAbortCmsPath=$terminalCmsPath}
 $invalidFull=$fullInput.Clone();$invalidFull.ReviewedIssuerReaderCertificateSha256=('0'*64)
 $invalidFullRejected=$false
 try{$null=Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY @invalidFull}
 catch{if($_.Exception.Message -notlike '*SIGNATURE_OR_PIN_HOLD*'){throw};$invalidFullRejected=$true}
 if(-not $invalidFullRejected -or -not(Test-Path $markerPath) -or
    @($fullTaskNames|Where-Object {[string](Get-ScheduledTask -TaskName $_ -TaskPath '\').State -cne 'Running'}).Count){
  throw 'FAIL_FULL_OPERATOR_INVALID_ISSUER_CHANGED_TASKS'
 }
 $productionInput=$fullInput.Clone();$productionInput.Root='C:\Users\ADMIN\Trading'
 $productionRejected=$false
 try{$null=Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY @productionInput}
 catch{if($_.Exception.Message -notlike '*NATIVE_STOP_SOURCE_UNCONDITIONALLY_LOCKED*'){throw};$productionRejected=$true}
 if(-not $productionRejected){throw 'FAIL_FULL_OPERATOR_PRODUCTION_GATE_OPENED'}
 if($ReleaseVariant){
  # The full restore above uses a different disposable pair.
  $script:V3ReleaseContext.tasks=@($fullTaskNames)
  $badTerminalDenied=$false
  try{$null=Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY @fullInput}
  catch{if($_.Exception.Message -notlike '*FRESH_TERMINAL_ABORT_REQUIRED*'){throw};$badTerminalDenied=$true}
  if(-not $badTerminalDenied -or @($fullTaskNames|Where-Object {
     [string](Get-ScheduledTask -TaskName $_ -TaskPath '\').State -cne 'Running'}).Count){
   throw 'FAIL_RELEASE_TERMINAL_BARRIER_DID_NOT_PRECEDE_STOP'
  }
  $earlyAbort=[Security.Cryptography.Pkcs.SignedCms]::new([Security.Cryptography.Pkcs.ContentInfo]::new([byte[]]$fullAbortBytes),$true)
  $earlyAbort.ComputeSignature($fullSigner)
  [IO.File]::WriteAllBytes($terminalCmsPath,[byte[]]$earlyAbort.Encode())
  $earlyCollision=Join-Path $state ('v3-experimental-paper-old-intake-fence.aborted-'+$fullInput.ReviewedIssuerEpochId+'.json')
  [IO.File]::WriteAllText($earlyCollision,'do not overwrite')
  $heldResult=Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY @fullInput
  $completeSession=$heldResult.held_session
  if($heldResult.status -cne 'HOLD_FENCE_AND_SESSION_NO_AUTOMATIC_REARM' -or
     $heldResult.error_code -cne 'V3_PRECOMMIT_ARCHIVE_COLLISION_PRESERVE_PAIR_AND_FENCE'){
   throw ('FAIL_RELEASE_HELD_COLLISION_PATH: '+$heldResult.status+' '+$heldResult.error_code)
  }
 }else{
 $heldResult=Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY @fullInput
 $completeSession=$heldResult.held_session
 if($heldResult.status -cne 'HOLD_FENCE_AND_SESSION_NO_AUTOMATIC_REARM' -or
    $heldResult.error_code -cne 'V3_PRECOMMIT_INDEPENDENT_CLOUD_CAS_AUTHORITY_NOT_WIRED'){
  throw ('FAIL_FULL_OPERATOR_INVALID_ABORT_PATH: '+$heldResult.status+' '+$heldResult.error_code)
 }
 }
 if(-not(Test-V3Pr661HeldIntakeDefinitionPair $completeSession.pair $fullTaskNames) -or -not(Test-Path $markerPath)){
  throw 'FAIL_FULL_OPERATOR_ERROR_LOST_PAIR_OR_FENCE'
 }
 foreach($pidValue in $fullDescendants){
  if(Get-Process -Id $pidValue -ErrorAction SilentlyContinue){throw 'FAIL_FULL_OPERATOR_PROCESS_SURVIVED'}
 }
 # A collision is rejected BEFORE releasing either task definition.
 $fullAbortCms=[Security.Cryptography.Pkcs.SignedCms]::new([Security.Cryptography.Pkcs.ContentInfo]::new([byte[]]$fullAbortBytes),$true)
 $fullAbortCms.ComputeSignature($fullSigner)
 [IO.File]::WriteAllBytes($terminalCmsPath,[byte[]]$fullAbortCms.Encode())
 $archivePath=Join-Path $state ('v3-experimental-paper-old-intake-fence.aborted-'+$fullInput.ReviewedIssuerEpochId+'.json')
 [IO.File]::WriteAllText($archivePath,'do not overwrite')
 $fullInput.HeldArmedSession=$completeSession
 $collisionResult=Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY @fullInput
 if($collisionResult.error_code -cne 'V3_PRECOMMIT_ARCHIVE_COLLISION_PRESERVE_PAIR_AND_FENCE' -or
    -not(Test-V3Pr661HeldIntakeDefinitionPair $completeSession.pair $fullTaskNames) -or
    [IO.File]::ReadAllText($archivePath) -cne 'do not overwrite'){
  throw ('FAIL_FULL_OPERATOR_ARCHIVE_COLLISION: '+$collisionResult.error_code)
 }
 [IO.File]::Delete($archivePath)
 $fullResult=Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY @fullInput
 if($fullResult.status -cne 'ARMED_STOP_ABORT_RESTORE_AND_AFTERCARE_CONFIRMED' -or
    $null -ne $fullResult.held_session -or $fullResult.production_release_authorized -ne $false -or
    (Test-Path $markerPath) -or -not(Test-Path $archivePath) -or
    (Get-FileHash $archivePath).Hash.ToLowerInvariant() -cne $operatorFenceSha){
  throw ('FAIL_FULL_ORIGINAL_OPERATOR_COMPLETION: '+$fullResult.status+' '+$fullResult.error_code)
 }
 foreach($entry in $completeSession.pair.leases){
  if(-not $entry.readonly_definition_handle.SafeFileHandle.IsClosed){throw 'FAIL_FULL_OPERATOR_PAIR_NOT_RELEASED_AFTER_ABORT'}
 }
 # Disposed mutex proves ownership was released exactly once on completion.
 $disposed=$false
 try{$null=$completeSession.mutex.WaitOne(0)}catch [ObjectDisposedException]{$disposed=$true}
 if(-not $disposed){throw 'FAIL_FULL_OPERATOR_MUTEX_NOT_RELEASED'}
 foreach($index in @(0,1)){
  $n=$fullTaskNames[$index]
  $role=if($index -eq 0){'candidate'}else{'wait'}
  $task=Get-ScheduledTask -TaskName $n -TaskPath '\' -ErrorAction Stop
  $info=Get-ScheduledTaskInfo -TaskName $n -TaskPath '\' -ErrorAction Stop
  $pidFile=Join-Path $operatorRoot ($role+'.pid')
  $newPid=[int][IO.File]::ReadAllText($pidFile)
  $workerProcess=Get-CimInstance Win32_Process -Filter ('ProcessId='+$newPid) -ErrorAction Stop
  Write-Output ('PR661_RESTORED_TASK role='+$role+' state='+$task.State+' enabled='+$task.Settings.Enabled+
   ' last_result='+$info.LastTaskResult+' old_pid='+$fullDescendants[$index]+' new_pid='+$newPid)
  if([string]$task.State -cne 'Running' -or -not $task.Settings.Enabled -or
     $newPid -in $fullDescendants -or $null -eq $workerProcess -or
     ([string]$workerProcess.CommandLine).IndexOf((Join-Path $operatorRoot ($role+'.ps1')),[StringComparison]::OrdinalIgnoreCase) -lt 0){
   throw 'FAIL_FULL_OPERATOR_INTAKE_NOT_RESTORED'
  }
 }

 if($ReleaseVariant){
  foreach($phase in @('STOP','RESTORE','ARCHIVE')){
   if(-not $releasePhases.Contains($phase)){throw ('FAIL_RELEASE_SIGNATURE_PHASE_NOT_REACHED_'+$phase)}
  }
  Write-Output 'V3_ONE_TIME_RELEASE_SIGNED_TERMINAL_BEFORE_STOP_COMPLETE_NATIVE_RESTORE_ARCHIVE_PASS'
 }
 [pscustomobject]@{
  kind='V3_PR661_HOSTED_DISABLED_TASK_FILE_LEASE_V1'
  complete_original_armed_abort_restore_and_aftercare=$true
  complete_entry_rejected_production_root_and_invalid_issuer_before_stop=$true
  invalid_abort_preserved_live_session_for_same_owner_resume=$true
  archive_collision_rejected_before_lease_release=$true
  successful_restore_archived_exact_fence_and_disposed_mutex=$true
  enabled_capture_rejected=$true;kernel_write_denied=$true
  admin_reenable_and_replace_denied=$true;system_run_and_reenable_denied=$true
  original_task_api_recovered=$true;originalhost_mutated=$false
  two_task_pair_held_during_real_process_stop=$true
  original_source_issuer_signature_to_native_stop_integration=$true
  original_source_terminal_abort_to_native_restore_integration=$true
  invalid_abort_preserved_both_leases_and_disabled_tasks=$true
  closed_or_fake_lease_cannot_restore=$true
  invalid_signed_issuer_did_not_mutate_tasks=$true
  partial_pair_failure_released_first_handle=$true
  admin_and_system_runex_ignore_constraints_denied=$true
  privileged_handle_closure_excluded=$false;cas_or_paper_authorized=$false
 }|ConvertTo-Json -Compress
}catch{
 Write-Output ('PR661_HOSTED_TEST_FAILURE_CODE='+$_.Exception.Message)
 Write-Output ('PR661_HOSTED_TEST_FAILURE_AT='+$_.ScriptStackTrace)
 throw
}finally{
 if($null -ne $aftercareJob){Stop-Job $aftercareJob;Remove-Job $aftercareJob}
 if($null -ne $completeSession){
  foreach($entry in $completeSession.pair.leases){$entry.readonly_definition_handle.Dispose()}
  try{$completeSession.mutex.ReleaseMutex()}catch [ObjectDisposedException]{}catch [ApplicationException]{}
  $completeSession.mutex.Dispose()
 }
 if($null -ne $pair){foreach($entry in $pair.leases){$entry.readonly_definition_handle.Dispose()}}
 if($null -ne $runningProcess){$runningProcess.Dispose()}
 $cert.Dispose();$rsa.Dispose()
 foreach($n in (@($probeName,$name,$secondName)+@($fullTaskNames))){
  try{$folder.GetTask($n).Stop(0);$folder.DeleteTask($n,0)}catch{
   $cause=$_.Exception;while($cause.InnerException){$cause=$cause.InnerException}
   if($cause.HResult -ne -2147024894){throw}
  }
 }
 if([IO.Directory]::Exists($temp)){[IO.Directory]::Delete($temp,$true)}
 if($operatorRoot -and [IO.Directory]::Exists($operatorRoot)){[IO.Directory]::Delete($operatorRoot,$true)}
}

# R7 same-series: execute the exact original precommit restore attempt and
# start/readback body on this existing disposable hosted Windows runner.
# A real non-trading CI worker emits a nonce/PID-bound test ACK. The original
# Paper health reader consumes it. All external authority/host inputs below
# are explicitly test-only adapters; no release authority or live E2E is claimed.
if($ReleaseVariant){
 & {
  $ErrorActionPreference='Stop'
  if($env:OS -cne 'Windows_NT' -or $env:GITHUB_ACTIONS -cne 'true' -or
     $env:RUNNER_ENVIRONMENT -cne 'github-hosted' -or $env:COMPUTERNAME -ieq 'MINI-PC'){
   throw 'R7_RESTORE_HOSTED_WINDOWS_ONLY'
  }
  $repo=Split-Path $PSScriptRoot -Parent
  $releaseFile=Join-Path $repo 'tools/v3-one-time-paper-release.ps1'
  $sameFile=Join-Path $repo 'tools/v3-one-time-paper-same-series.ps1'
  function R7Need($condition,[string]$message){if(-not $condition){throw $message}}
  function Read-R7Ast([string]$path){
   $tok=$null;$err=$null
   $tree=[Management.Automation.Language.Parser]::ParseFile($path,[ref]$tok,[ref]$err)
   R7Need (@($err).Count -eq 0) 'R7_RESTORE_OPERATOR_PARSE_HOLD'
   return $tree
  }
  function Get-R7OriginalFunction($tree,[string]$name){
   $found=@($tree.FindAll({param($n)
    $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq $name
   },$true))
   R7Need ($found.Count -eq 1) ('R7_ORIGINAL_FUNCTION_HOLD_'+$name)
   return $found[0]
  }
  $releaseAst=Read-R7Ast $releaseFile
  $sameAst=Read-R7Ast $sameFile
  foreach($name in @('Get-V3PaperRepeatedHealth','Get-V3PaperTaskActionSha256',
    'Write-V3PaperReceipt','Assert-V3PaperDeadline')){
   . ([scriptblock]::Create((Get-R7OriginalFunction $releaseAst $name).Extent.Text))
  }
  foreach($name in @('Stop-V3SameSeriesFailedStart','Assert-V3SameSeriesWriterDisabled')){
   . ([scriptblock]::Create((Get-R7OriginalFunction $sameAst $name).Extent.Text))
  }
  $restore=Get-R7OriginalFunction $sameAst 'Invoke-V3SameSeriesPrecommitRestore'
  $body=@($restore.Body.FindAll({param($n)
   $n -is [Management.Automation.Language.TryStatementAst] -and
   $n.Body.Extent.Text.Contains('Enable-ScheduledTask') -and
   $n.Body.Extent.Text.Contains('Get-V3PaperRepeatedHealth') -and
   @($n.CatchClauses|Where-Object {$_.Extent.Text.Contains('Stop-V3SameSeriesFailedStart')}).Count -eq 1
  },$true))
  $attempt=@($restore.Body.FindAll({param($n)
   $n -is [Management.Automation.Language.PipelineAst] -and
   $n.Extent.Text.StartsWith('Write-V3PaperReceipt ($Base+''.same-series.restore.attempted.json'')',[StringComparison]::Ordinal)
  },$true))
  R7Need ($body.Count -eq 1 -and $attempt.Count -eq 1) 'R7_EXACT_RESTORE_BODY_BINDING_HOLD'
  $runRestore=[scriptblock]::Create($body[0].Extent.Text)
  $runAttempt=[scriptblock]::Create($attempt[0].Extent.Text)

  Import-Module ScheduledTasks -ErrorAction Stop
  R7Need (@(ScheduledTasks\Get-ScheduledTask -ErrorAction Stop | Where-Object {
   $_.TaskName -like 'CryptoMiniPC-*'
  }).Count -eq 0) 'R7_PRODUCTION_TASK_PRESENT_ON_CI'
  $exe=(Get-Command powershell.exe -ErrorAction Stop).Source
  $exePin=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash

  function Invoke-R7HostedRestoreCase([bool]$emitAck){
   $nonce=[guid]::NewGuid().ToString('N')
   $testName='R7-CI-Restore-'+$nonce
   $dir=Join-Path $env:RUNNER_TEMP $testName
   $null=New-Item -ItemType Directory -Path $dir
   $workerPath=Join-Path $dir 'nontrading-ci-worker.ps1'
   $fixturePath=Join-Path $dir 'fixture.json'
   $heartbeatPath=Join-Path $dir 'v3-paper-single-writer-heartbeat.json'
   $supervisorPath=Join-Path $dir 'minipc-runtime-supervisor.json'
   $fence=Join-Path $dir 'fixture-fence.json'
   $Base=Join-Path $dir 'restore'
   $trace=@{missing_ack_polls=0;ack_pid=0;task_started=$false}
   $old=@{series_id='PAPER-V3-20990101T000000Z';repo_sha=('a'*40);
    bundle_sha256=('b'*64);strategy_sha256=('c'*64)}
   $runtime=@{approval_sha256=('d'*64);expires_at=$null}
   $Context=@{authorization=@{approval_sha256=('e'*64);expires_at=[datetimeoffset]::UtcNow.AddMinutes(2)}}
   $oldCtx=@{authorization=@{expires_at=$null};plan=$old;commit=$old.repo_sha;fence=$fence}
   $Plan=@{transition_sha256=('f'*64)}
   $StopSha='1'*64
   $fixture=@{fixture_only=$true;nonce=$nonce;kind='V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1';
    status='HEALTHY';series_id=$old.series_id;release_repo_sha=$old.repo_sha;
    runtime_bundle_sha256=$old.bundle_sha256;strategy_sha256=$old.strategy_sha256;
    runtime_approval_sha256=$runtime.approval_sha256;expires_at_utc=$null;
    paper_only=$true;orders=$false;real_money_actions=$false;emit_ack=$emitAck}
   $utf8=[Text.UTF8Encoding]::new($false)
   [IO.File]::WriteAllText($fixturePath,($fixture|ConvertTo-Json -Compress),$utf8)
   [IO.File]::WriteAllText($fence,'{"fixture_only":true,"phase":"CLOUD_COMMITTED"}',$utf8)
   $fencePin=(Get-FileHash -LiteralPath $fence -Algorithm SHA256).Hash
   $worker=@'
param([string]$Fixture,[string]$Heartbeat)
$ErrorActionPreference='Stop'
$f=Get-Content -LiteralPath $Fixture -Raw|ConvertFrom-Json
if($f.fixture_only -ne $true -or $f.paper_only -ne $true -or
   $f.orders -ne $false -or $f.real_money_actions -ne $false){throw 'R7_CI_WORKER_FIXTURE_REQUIRED'}
Start-Sleep -Seconds 4
if($f.emit_ack){
 $f|Add-Member -NotePropertyName pid -NotePropertyValue $PID
 $f|Add-Member -NotePropertyName checked_at_utc -NotePropertyValue ([datetimeoffset]::UtcNow.ToString('o'))
 $tmp=$Heartbeat+'.tmp'
 [IO.File]::WriteAllText($tmp,($f|ConvertTo-Json -Compress),[Text.UTF8Encoding]::new($false))
 [IO.File]::Move($tmp,$Heartbeat)
}
Start-Sleep -Seconds 100
'@
   [IO.File]::WriteAllText($workerPath,$worker,$utf8)
   $argsText='-NoLogo -NoProfile -NonInteractive -File "'+$workerPath+'" -Fixture "'+$fixturePath+'" -Heartbeat "'+$heartbeatPath+'"'
   $nativeAction=New-ScheduledTaskAction -Execute $exe -Argument $argsText -WorkingDirectory $dir
   function Read-V3ReleaseLocalBytes([string]$Path,[int]$Limit=65536){
    $full=[IO.Path]::GetFullPath($Path)
    R7Need ($full.StartsWith($dir+'\',[StringComparison]::OrdinalIgnoreCase)) 'R7_FIXTURE_PATH_ESCAPE'
    $bytes=[IO.File]::ReadAllBytes($full)
    R7Need ($bytes.Length -gt 0 -and $bytes.Length -le $Limit) 'R7_FIXTURE_SIZE_HOLD'
    return ,$bytes
   }
   function Get-V3PaperFencePath {return $fence}
   function Get-ScheduledTask {
    param($TaskName,$TaskPath,$ErrorAction)
    R7Need ($TaskName -ceq 'CryptoMiniPC-V3PaperSingleWriter' -and $TaskPath -ceq '\') 'R7_UNEXPECTED_TASK_READ'
    ScheduledTasks\Get-ScheduledTask -TaskName $testName -TaskPath '\' -ErrorAction Stop
   }
   function Enable-ScheduledTask {
    param($TaskName,$TaskPath,$ErrorAction)
    R7Need ($TaskName -ceq 'CryptoMiniPC-V3PaperSingleWriter' -and $TaskPath -ceq '\') 'R7_UNEXPECTED_TASK_ENABLE'
    ScheduledTasks\Enable-ScheduledTask -TaskName $testName -TaskPath '\' -ErrorAction Stop
   }
   function Start-ScheduledTask {
    param($TaskName,$TaskPath,$ErrorAction)
    R7Need ($TaskName -ceq 'CryptoMiniPC-V3PaperSingleWriter' -and $TaskPath -ceq '\') 'R7_UNEXPECTED_TASK_START'
    R7Need ((Test-Path -LiteralPath ($Base+'.same-series.restore.attempted.json')) -and
     -not (Test-Path -LiteralPath ($Base+'.cas.attempted.json'))) 'R7_RESTORE_ATTEMPT_OR_CAS_LATCH_HOLD'
    ScheduledTasks\Start-ScheduledTask -TaskName $testName -TaskPath '\' -ErrorAction Stop
    $trace.task_started=$true
   }
   function Disable-ScheduledTask {
    param($TaskName,$TaskPath,$ErrorAction)
    R7Need ($TaskName -ceq 'CryptoMiniPC-V3PaperSingleWriter' -and $TaskPath -ceq '\') 'R7_UNEXPECTED_TASK_DISABLE'
    ScheduledTasks\Disable-ScheduledTask -TaskName $testName -TaskPath '\' -ErrorAction Stop
   }
   function Stop-ScheduledTask {
    param($TaskName,$TaskPath,$ErrorAction)
    R7Need ($TaskName -ceq 'CryptoMiniPC-V3PaperSingleWriter' -and $TaskPath -ceq '\') 'R7_UNEXPECTED_TASK_STOP'
    ScheduledTasks\Stop-ScheduledTask -TaskName $testName -TaskPath '\' -ErrorAction Stop
   }
   function Get-V3SameSeriesWriterProcesses {
    @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction Stop |
      Where-Object {$_.CommandLine -and $_.CommandLine.Contains($workerPath)})
   }
   function Assert-V3PaperNoCompetingTasks {
    R7Need (@(ScheduledTasks\Get-ScheduledTask -TaskName $testName -TaskPath '\' -ErrorAction Stop).Count -eq 1) 'R7_TEST_TASK_CARDINALITY'
   }
   function Assert-V3PaperProcesses {param($IgnoredPlan,[switch]$Absent)
    R7Need (@(Get-V3SameSeriesWriterProcesses).Count -le 1) 'R7_COMPETING_TEST_WORKER'
   }
   # Runner executable/path differs from the originalhost pinned Python
   # pair. Verify a real CI process against its own immutable action instead;
   # the originalhost identity and its hash checks are NOT changed.
   function Get-V3PaperNativeWriterIdentity($Action,[int]$HeartbeatPid,[datetimeoffset]$HeartbeatAt,[datetimeoffset]$StartedAt){
    $rows=@(Get-CimInstance Win32_Process -Filter "ProcessId=$HeartbeatPid" -ErrorAction Stop)
    if($rows.Count -ne 1 -or $rows[0].ExecutablePath -ine $exe -or
       -not $rows[0].CommandLine.Contains($workerPath) -or
       -not $rows[0].CommandLine.Contains($nonce) -or
       [datetimeoffset]$rows[0].CreationDate -lt $StartedAt -or
       [datetimeoffset]$rows[0].CreationDate -gt $HeartbeatAt -or
       (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -cne $exePin -or
       (Get-V3PaperTaskActionSha256 $Action) -cne (Get-V3PaperTaskActionSha256 $nativeAction)){
     return
    }
    $trace.ack_pid=$HeartbeatPid
    return @{worker_pid=$HeartbeatPid}
   }
   function Assert-V3PaperFence {
    param($IgnoredContext,$Phases)
    R7Need ((Get-FileHash -LiteralPath $fence -Algorithm SHA256).Hash -ceq $fencePin) 'R7_FIXTURE_FENCE_DRIFT'
    R7Need (-not (Test-Path -LiteralPath ($Base+'.same-series.restore.completed.json'))) 'R7_COMPLETION_BEFORE_ACK'
    if(-not (Test-Path -LiteralPath $heartbeatPath)){
     $trace.missing_ack_polls++
     # Exercise the original failed-start cleanup on a test-only ACK
     # deadline, without spending the live operator's 150-second timeout.
     if(-not $emitAck -and ([datetimeoffset]::UtcNow-$startedAt).TotalSeconds -ge 8){
      throw 'R7_CI_TEST_ACK_DEADLINE'
     }
    }else{
     $hb=Get-Content -LiteralPath $heartbeatPath -Raw|ConvertFrom-Json
     R7Need ($hb.fixture_only -eq $true -and $hb.nonce -ceq $nonce) 'R7_FOREIGN_ACK'
     $p=Get-V3PaperNativeWriterIdentity $nativeAction $hb.pid ([datetimeoffset]$hb.checked_at_utc) $startedAt
     if($null -ne $p -and [string](Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -TaskPath '\').State -ceq 'Running'){
      $s=@{fixture_only=$true;nonce=$nonce;checked_at_utc=[datetimeoffset]::UtcNow.ToString('o');
       v3_paper_old_intake_fence=@{mode='CLOUD_COMMITTED'};
       v3_paper_successor_readonly=@{status='LOCAL_TASK_AND_HEARTBEAT_MATCH_NOT_RELEASE_PROOF'}}
      [IO.File]::WriteAllText($supervisorPath,($s|ConvertTo-Json -Depth 5 -Compress),$utf8)
     }
    }
    return @{phase='CLOUD_COMMITTED';fixture_only=$true}
   }
   try{
    $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([timespan]::Zero)
    $null=ScheduledTasks\Register-ScheduledTask -TaskName $testName -TaskPath '\' -Action $nativeAction -Settings $settings -User 'SYSTEM' -RunLevel Highest -ErrorAction Stop
    $null=ScheduledTasks\Disable-ScheduledTask -TaskName $testName -TaskPath '\' -ErrorAction Stop
    $task=Assert-V3SameSeriesWriterDisabled
    $null=& $runAttempt
    $result=$null;$failure=$null
    try{$result=& $runRestore}catch{$failure=$_.Exception.Message}
    R7Need ($trace.task_started -and $trace.missing_ack_polls -gt 0) 'R7_ACTUAL_TEST_START_OR_PREACK_READBACK_MISSING'
    R7Need ((Get-FileHash -LiteralPath $fence -Algorithm SHA256).Hash -ceq $fencePin) 'R7_RESTORE_LOST_FENCE'
    if($emitAck){
     R7Need ($null -eq $failure -and $result.kind -ceq 'V3_SAME_SERIES_PRECOMMIT_ORIGINAL_RUNTIME_RESTORED_V1' -and
      $result.original_runtime_readback.writer_pid -eq $trace.ack_pid -and $trace.ack_pid -gt 0 -and
      $result.original_runtime_readback.paper_operational_claimed -eq $false -and
      $result.cloud_cas_performed -eq $false -and $result.new_writer_started -eq $false -and
      (Test-Path -LiteralPath ($Base+'.same-series.restore.completed.json'))) ('R7_ORIGINAL_RESTORE_ACK_HOLD_'+$failure)
     R7Need (@(Get-CimInstance Win32_Process -Filter "ProcessId=$($trace.ack_pid)").Count -eq 1) 'R7_ACK_PROCESS_NOT_LIVE'
    }else{
     R7Need ($failure -ceq 'R7_CI_TEST_ACK_DEADLINE' -and
      -not (Test-Path -LiteralPath ($Base+'.same-series.restore.completed.json'))) ('R7_FALSE_OR_MISSING_FAILED_START_HOLD_'+$failure)
     $null=Assert-V3SameSeriesWriterDisabled
    }
    return @{fixture_only=$true;native_task_started=$trace.task_started;
     real_test_worker_ack=$emitAck;test_worker_pid=$trace.ack_pid;missing_ack_polls=$trace.missing_ack_polls;
     fence_preserved=$true;original_restore_attempt_and_start_body_executed=$true;
     failed_start_cleanup_tested=(-not $emitAck)}
   }finally{
    if(ScheduledTasks\Get-ScheduledTask -TaskName $testName -TaskPath '\' -ErrorAction SilentlyContinue){
     ScheduledTasks\Stop-ScheduledTask -TaskName $testName -TaskPath '\' -ErrorAction SilentlyContinue
     ScheduledTasks\Unregister-ScheduledTask -TaskName $testName -TaskPath '\' -Confirm:$false -ErrorAction Stop
    }
    Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction Stop
   }
  }
  $positive=Invoke-R7HostedRestoreCase $true
  $negative=Invoke-R7HostedRestoreCase $false
  [ordered]@{kind='V3_R7_HOSTED_NATIVE_RESTORE_ACK_COMPONENT_V1';
   fixture_only=$true;originalhost_mutated=$false;production_mutated=$false;
   cloud_changed=$false;real_money_actions=$false;production_release_authorized=$false;
   same_series_operator_sha256=(Get-FileHash -LiteralPath $sameFile -Algorithm SHA256).Hash.ToLowerInvariant();
   paper_operator_sha256=(Get-FileHash -LiteralPath $releaseFile -Algorithm SHA256).Hash.ToLowerInvariant();
   positive=$positive;negative=$negative}|ConvertTo-Json -Depth 8 -Compress
 }
}
