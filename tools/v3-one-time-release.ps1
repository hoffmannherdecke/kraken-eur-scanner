# Existing #99 release: separate authorization for Cloud DDL and host rehearsal.
# Default is local inventory only. No implicit installation, STOP, CAS or Paper.
[CmdletBinding()]
param(
 [ValidateSet('Inventory','PaperInventory','InstallCloud','InstallExpiredStage4Abort','ReadbackCloud','OriginalhostAbortRestore','OriginalhostReconcile','Stage4Epoch','PaperOpenEpoch','PaperSealEpoch','GateAAbort','GateAReadback','PaperPrepare','PaperStop','PaperCas','InstallPaperCas','PaperActivate','PaperRollback','PaperPostStopFenceArchive','PaperPostArchiveRestore','PaperHostReadback','PaperRuntimeBootstrap','PaperResume','PaperSameSeriesStop','PaperSameSeriesRebind','PaperSameSeriesPrepareStart','PaperSameSeriesRestore','PaperSameSeriesChain')][string]$Mode='Inventory',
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
 [ValidateRange(1,900)][int]$ChainWaitSeconds=600
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if($RequireFreshAftercare -and $Mode -cne 'PaperHostReadback'){throw 'V3_PAPER_AFTERCARE_RECHECK_MODE_HOLD'}
Import-Module (Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1') -Force

function Assert-V3OriginalInteractiveOwner {
 if($env:OS -cne 'Windows_NT' -or $env:COMPUTERNAME -cne 'MINI-PC' -or
    $env:GITHUB_ACTIONS -eq 'true' -or -not [Environment]::UserInteractive){throw 'V3_RELEASE_ORIGINAL_INTERACTIVE_MINIPC_REQUIRED'}
 $principal=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
 if(-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){
  throw 'V3_RELEASE_EXISTING_ADMIN_OPERATOR_REQUIRED'
 }
}
function Invoke-V3ReleasePg([string]$Sql,[Security.SecureString]$Password,[string]$Ca,
 [ValidateSet('postgres','v3_cas_inhibit_issuer_actor','v3_cas_executor_actor')][string]$Actor='postgres') {
 $exe='C:\Program Files\PostgreSQL\17\bin\psql.exe'
 $null=Read-V3ReleaseLocalBytes -Path $exe -MaxBytes 67108864
 $caRoot='system'
 if($Ca){$null=Read-V3ReleaseLocalBytes -Path $Ca -MaxBytes 65536;$caRoot=[IO.Path]::GetFullPath($Ca)}
 $start=[Diagnostics.ProcessStartInfo]::new()
 $start.FileName=$exe
 $start.Arguments='-X -q -A -t -w -v ON_ERROR_STOP=1 -f -'
 $start.UseShellExecute=$false;$start.CreateNoWindow=$true
 $start.RedirectStandardInput=$true;$start.RedirectStandardOutput=$true;$start.RedirectStandardError=$true
 foreach($key in @($start.EnvironmentVariables.Keys)){
  if([string]$key -match '^PG'){$start.EnvironmentVariables.Remove([string]$key)}
 }
 $start.EnvironmentVariables['PGHOST']='aws-1-eu-west-1.pooler.supabase.com'
 $start.EnvironmentVariables['PGPORT']='5432'
 $start.EnvironmentVariables['PGDATABASE']='postgres'
 $start.EnvironmentVariables['PGUSER']=$Actor+'.nlgzjmqgwueojlyqmoru'
 $start.EnvironmentVariables['PGSSLMODE']='verify-full'
 $start.EnvironmentVariables['PGSSLROOTCERT']=$caRoot
 $start.EnvironmentVariables['PGCONNECT_TIMEOUT']='10'
 $start.EnvironmentVariables['PGAPPNAME']='V3-one-time-release-99'
 $ptr=[IntPtr]::Zero;$proc=[Diagnostics.Process]::new()
 try {
  $ptr=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($Password)
  $start.EnvironmentVariables['PGPASSWORD']=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
  $proc.StartInfo=$start
  if(-not $proc.Start()){throw 'V3_RELEASE_PG_START_FAILED'}
  $out=$proc.StandardOutput.ReadToEndAsync();$err=$proc.StandardError.ReadToEndAsync()
  $proc.StandardInput.Write($Sql);$proc.StandardInput.Close()
  if(-not $proc.WaitForExit(60000)){
   $proc.Kill();throw 'V3_RELEASE_PG_TIMEOUT_OUTCOME_UNKNOWN_NO_RETRY'
  }
  $proc.WaitForExit()
  $output=$out.GetAwaiter().GetResult();$null=$err.GetAwaiter().GetResult()
  if($proc.ExitCode -ne 0){throw 'V3_RELEASE_PG_FAILED_OUTCOME_UNCONFIRMED_READBACK_REQUIRED_NO_RETRY'}
  return $output.Trim()
 }finally {
  if($ptr -ne [IntPtr]::Zero){[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)}
  $start.EnvironmentVariables.Remove('PGPASSWORD');$proc.Dispose()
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
  [Security.SecureString]$Password,[string]$Ca,[int]$WaitSeconds)
 $rows=@(Get-V3PaperSignedChainPhases $Plan $Commit)
 $scopes=@{PaperSameSeriesStop='V3_PAPER_SAME_SERIES_STOP';PaperSameSeriesRebind='V3_PAPER_SAME_SERIES_REBIND';
  PaperSameSeriesPrepareStart='V3_PAPER_SAME_SERIES_PREPARE_START';PaperActivate='V3_PAPER_ACTIVATE'}
 $kinds=@{PaperSameSeriesStop='V3_SAME_SERIES_STOP_RETURNED';
  PaperSameSeriesRebind='V3_SAME_SERIES_CAS_RETURNED_INDEPENDENT_READER_REQUIRED';
  PaperSameSeriesPrepareStart='V3_SAME_SERIES_DISABLED_START_PREPARED_V1';
  PaperActivate='V3_PAPER_ORIGINALHOST_RUNTIME_READBACK_V1'}
 $completed=@()
 foreach($row in $rows){
  $phase=[string]$row.mode
  $leases=@()
  try{
   # The existing producing device publishes readiness only after all
   # independent reader/approval inputs and the phase plan are available.
   # Waiting is not a retry and never dispatches anything on timeout.
   $timer=[Diagnostics.Stopwatch]::StartNew()
   while(-not [IO.File]::Exists([string]$row.ready_json)){
    if($timer.Elapsed.TotalSeconds -ge $WaitSeconds){throw 'V3_CHAIN_INPUT_NOT_READY'}
    Start-Sleep -Milliseconds 500
   }
   # Native execution can force-reload the shared module into its own scope.
   # Restore the original reviewed exports locally before reading next input.
   $modulePath=Join-Path $Root 'tools/v3-one-time-release-authorization.psm1'
   $module=@(Microsoft.PowerShell.Core\Import-Module -Name $modulePath -Force -Scope Local -PassThru -ErrorAction Stop |
    Where-Object {$_.Path -ieq [IO.Path]::GetFullPath($modulePath)})
   if($module.Count -ne 1){throw 'V3_CHAIN_AUTHORIZATION_MODULE_HOLD'}
   $readBytes=$module[0].ExportedCommands['Read-V3ReleaseLocalBytes']
   $readJson=$module[0].ExportedCommands['Read-V3ReleaseJson']
   if($null -eq $readBytes -or $null -eq $readJson){throw 'V3_CHAIN_AUTHORIZATION_EXPORT_HOLD'}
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
   $wire=@(Invoke-V3OneTimePaperRelease @params)
   if($wire.Count -ne 1 -or [string]$wire[0].kind -cne $kinds[$phase]){throw 'V3_CHAIN_NATIVE_RESULT_HOLD'}
   $result=$wire[0]
   if($phase -ceq 'PaperActivate'){
    if([string]$result.release_commit -cne $Commit -or [string]$result.series_id -cne [string]$Plan.series_id -or
       [int]$result.writer_pid -le 0){throw 'V3_CHAIN_HEALTH_BINDING_HOLD'}
   }elseif($result.writer_started -ne $false){throw 'V3_CHAIN_UNEXPECTED_WRITER_HOLD'}
   if($phase -ceq 'PaperSameSeriesStop' -and $result.cloud_cas_performed -ne $false){throw 'V3_CHAIN_STOP_RESULT_HOLD'}
   if($phase -ceq 'PaperSameSeriesRebind' -and $result.retry_authorized -ne $false){throw 'V3_CHAIN_REBIND_RESULT_HOLD'}
   $completed+= $phase
   Write-Host ('V3_CHAIN_RETURNED '+$phase)
  }catch{
   # A dispatched operation may already have effects. Do not retry,
   # delete a latch, restore or infer that the writer is absent.
   throw ('V3_CHAIN_HOLD_NO_RETRY '+$phase+': '+$_.Exception.Message)
  }finally{foreach($lease in $leases){$lease.Dispose()}}
 }
 return [pscustomobject]@{kind='V3_PAPER_SIGNED_PHASE_CHAIN_RETURNED_V1';release_id=$Plan.release_id;
  release_commit=$Commit;series_id=$Plan.series_id;completed_phases=$completed;
  native_start_readback=$result;retry_authorized=$false;paper_operational_claimed=$false}
}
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
  -HostReceiptJson $HostReceiptJson -HostReceiptCms $HostReceiptCms -PostgresPassword $PostgresPassword -CaFile $CaFile -ReplaceExistingCas:$ReplaceExistingCas -RequireFreshAftercare:$RequireFreshAftercare |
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
