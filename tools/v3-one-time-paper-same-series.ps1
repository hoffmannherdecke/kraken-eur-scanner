# Same-series extension of the existing signed #99 Paper operator.
# Dot-source only after originalhost, CMS, admission, inventory and lease checks.
# No entry point, new task, credential, service or automatic retry.
function Read-V3SameSeriesStage([string]$Root,$Identity) {
 $raw=Read-V3ReleaseLocalBytes (Join-Path $Root 'v3-paper-inactive-source-manifest.json') 131072
 if((Get-V3ReleaseSha256 $raw) -cne [string]$Identity.manifest_sha256){throw 'V3_REBIND_MANIFEST_HOLD'}
 $m=[Text.UTF8Encoding]::new($false,$true).GetString($raw)|ConvertFrom-Json -ErrorAction Stop
 if([string]$m.source_git_sha -cne [string]$Identity.repo_sha -or
    @($m.source_manifest).Count -lt 1 -or @($m.source_manifest).Count -gt 256){throw 'V3_REBIND_INVENTORY_HOLD'}
 $seen=@{}
 foreach($row in $m.source_manifest){
  $rel=[string]$row.relative_path
  if($rel -cnotmatch '^[A-Za-z0-9_./-]+$' -or $rel.StartsWith('/') -or
     ($rel.Split('/') -contains '..') -or $seen.ContainsKey($rel) -or
     [string]$row.sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_INVENTORY_PATH_HOLD'}
  $seen[$rel]=[string]$row.sha256
  if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes (Join-Path $Root $rel) 1048576)) -cne [string]$row.sha256){
   throw 'V3_REBIND_INVENTORY_BYTES_HOLD'
  }
 }
 return $seen
}
function Read-V3SameSeriesTradingBytes([string]$Path,[int]$Limit=65536) {
 if(-not $Path.StartsWith('C:\Users\ADMIN\Trading\',[StringComparison]::OrdinalIgnoreCase) -or
    $Path -cne [IO.Path]::GetFullPath($Path)){throw 'V3_REBIND_LOCAL_TRADING_PATH_HOLD'}
 return ,(Read-V3ReleaseLocalBytes $Path $Limit)
}
function Get-V3SameSeriesWriterProcesses {
 $workers=@()
 foreach($p in @(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction Stop)){
  if([string]::IsNullOrWhiteSpace($p.CommandLine)){
   if(@(Get-CimInstance Win32_Process -Filter "ProcessId=$($p.ProcessId)" -ErrorAction Stop).Count){
    throw 'V3_REBIND_UNKNOWN_PYTHON_PROCESS_HOLD'
   }
   continue
  }
  if($p.CommandLine -like '*v3_paper_minipc_native_launcher_v1*'){$workers+=@($p)}
 }
 return $workers
}
function Assert-V3SameSeriesHost($OldContext,$Plan,[switch]$Stopped) {
 Assert-V3PaperTaskPins $OldContext.plan -AllowDisabledIntake -AllowRunningWriter:(-not $Stopped)
 Assert-V3PaperProcesses $OldContext.plan -Absent
 Assert-V3PaperNoCompetingTasks
 $null=Assert-V3PaperFence $OldContext @('CLOUD_COMMITTED')
 if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $OldContext.fence)) -cne [string]$Plan.previous_fence_sha256){
  throw 'V3_REBIND_ORIGINAL_FENCE_BYTES_HOLD'
 }
 foreach($name in @('CryptoMiniPC-V2R4PaperCandidates','CryptoMiniPC-V2R4PaperWait')){
  $task=Get-ScheduledTask -TaskPath '\' -TaskName $name
  if($task.State -cne 'Disabled' -or $task.Settings.Enabled -ne $false){throw 'V3_REBIND_OLD_INTAKE_HOLD'}
 }
 $writer=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
 if(@($writer.Actions).Count -ne 1 -or $writer.Settings.RestartCount -ne 0 -or
    [string]$writer.Settings.MultipleInstances -cne 'IgnoreNew' -or
    [string]$writer.Settings.ExecutionTimeLimit -cne 'PT0S' -or
    (Get-V3PaperTaskActionSha256 $writer.Actions[0]) -cne [string]$Plan.previous_writer_action_sha256){
  throw 'V3_REBIND_WRITER_TASK_HOLD'
 }
 $workers=@(Get-V3SameSeriesWriterProcesses)
 if($Stopped){
  if($writer.State -cne 'Disabled' -or $writer.Settings.Enabled -ne $false -or $workers.Count){
   throw 'V3_REBIND_STOP_NOT_CONFIRMED_HOLD'
  }
 }else{
  if($writer.State -cne 'Running' -or $writer.Settings.Enabled -ne $true -or $workers.Count -ne 1 -or
     ([string]$workers[0].CommandLine).IndexOf([string]$writer.Actions[0].Arguments,[StringComparison]::OrdinalIgnoreCase) -lt 0){
   throw 'V3_REBIND_RUNNING_WRITER_IDENTITY_HOLD'
  }
 }
 return $writer
}
function Assert-V3SameSeriesPreflightPacket([string]$PackageRoot,$Plan,$Transition,[hashtable]$Inventory) {
 $gate='tools/v3_experimental_paper_technical_gate.py'
 $newFiles=Read-V3SameSeriesStage $PackageRoot $Transition.next
 $oldRoot=Join-Path (Split-Path $PackageRoot -Parent) ('V3Paper-INACTIVE-'+([string]$Transition.previous.repo_sha).Substring(0,12))
 $null=Read-V3SameSeriesStage $oldRoot $Transition.previous
 if(-not $newFiles.ContainsKey($gate) -or $newFiles[$gate] -cne $Inventory[$gate]){
  throw 'V3_REBIND_TECHNICAL_GATE_PIN_HOLD'
 }
 $py='C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe'
 if((Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $py 104857600)) -cne [string]$Plan.python_executable_sha256){
  throw 'V3_REBIND_INTERPRETER_HOLD'
 }
 $packet=Read-V3SameSeriesTradingBytes $Plan.release_packet_path
 $transitionBytes=Read-V3SameSeriesTradingBytes $Plan.transition_path 16384
 if((Get-V3ReleaseSha256 $packet) -cne [string]$Plan.release_packet_file_sha256 -or
    (Get-V3ReleaseSha256 $transitionBytes) -cne [string]$Plan.transition_sha256){
  throw 'V3_REBIND_PROOF_FILE_BINDING_HOLD'
 }
 # Same existing six-proof validator; no synthetic PASS and no runtime dispatch.
 $code="import sys,json,hashlib; from pathlib import Path; r=Path(sys.argv[1]); sys.path.insert(0,str(r)); from tools import v3_experimental_paper_technical_gate as g; p=Path(sys.argv[2]); t=Path(sys.argv[3]); pb=p.read_bytes(); tb=t.read_bytes(); o=json.loads(pb); v=json.loads(tb); c=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8'); assert sys.flags.optimize==0 and Path(g.__file__).resolve()==(r/'tools/v3_experimental_paper_technical_gate.py').resolve() and hashlib.sha256(pb).hexdigest()==sys.argv[4] and hashlib.sha256(tb).hexdigest()==sys.argv[5] and tb==c(v) and hashlib.sha256(c(o)).hexdigest()==sys.argv[6] and o['same_series_runtime_transition']==v and 'historical_proof_reuse' not in o; e=g.validate_experimental_paper_packet(p.parent,'V3-EXPERIMENTAL-PAPER-20261011-ALL-LESSONS-001',o,postcas_runtime_series=v['series_id']); print(json.dumps({'errors':e})); sys.exit(2 if e else 0)"
 $wire=@(& $py -I -B -c $code $PackageRoot $Plan.release_packet_path $Plan.transition_path $Plan.release_packet_file_sha256 $Plan.transition_sha256 $Plan.release_packet_sha256)
 if($LASTEXITCODE -ne 0 -or $wire.Count -ne 1){throw 'V3_REBIND_SIX_PROOF_VALIDATOR_HOLD'}
 $result=$wire[0]|ConvertFrom-Json -ErrorAction Stop
 if($null -eq $result.errors -or @($result.errors).Count -ne 0){throw 'V3_REBIND_SIX_PROOF_VALIDATOR_HOLD'}
 if((Get-V3ReleaseSha256 (Read-V3SameSeriesTradingBytes $Plan.release_packet_path)) -cne [string]$Plan.release_packet_file_sha256 -or
    (Get-V3ReleaseSha256 (Read-V3SameSeriesTradingBytes $Plan.transition_path 16384)) -cne [string]$Plan.transition_sha256){
  throw 'V3_REBIND_PROOF_DRIFT_HOLD'
 }
}
function Invoke-V3PaperSameSeries([string]$Mode,$Auth,[string]$PackageRoot,[string]$PlanJson,
 [string]$HostReceiptJson,[string]$HostReceiptCms,[hashtable]$Inventory,
 [Security.SecureString]$PostgresPassword,[string]$CaFile) {
 $b=$Auth.claims.bindings
 $planRaw=Read-V3SameSeriesTradingBytes $PlanJson
 if((Get-V3ReleaseSha256 $planRaw) -cne [string]$b.plan_sha256){throw 'V3_REBIND_SIGNED_PLAN_HOLD'}
 $plan=Read-V3ReleaseJson $planRaw
 if([string]$plan.kind -cne 'V3_PAPER_SAME_SERIES_TRANSITION_PLAN_V1' -or
    [string]$plan.repo_sha -cne [string]$Auth.claims.release_commit -or
    [string]$plan.series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$' -or
    [string]$plan.historical_cas_commit -cnotmatch '^[a-f0-9]{40}$' -or
    $plan.cloud_install_required -isnot [bool]){throw 'V3_REBIND_PLAN_IDENTITY_HOLD'}
 foreach($key in @('previous_plan_sha256','transition_sha256','release_packet_file_sha256',
   'release_packet_sha256','previous_fence_sha256','previous_writer_action_sha256',
   'previous_runtime_approval_sha256','python_executable_sha256')){
  if([string]$plan.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_SIGNED_PLAN_PIN_HOLD'}
 }
 $raw=Read-V3SameSeriesTradingBytes $plan.transition_path 16384
 if((Get-V3ReleaseSha256 $raw) -cne [string]$plan.transition_sha256){throw 'V3_REBIND_TRANSITION_BYTES_HOLD'}
 $t=Read-V3ReleaseJson $raw
 if([string]$t.kind -cne 'V3_SAME_SERIES_RUNTIME_TRANSITION_V1' -or
    [string]$t.series_id -cne [string]$plan.series_id -or
    [string]$t.next.repo_sha -cne [string]$plan.repo_sha){throw 'V3_REBIND_TRANSITION_SCOPE_HOLD'}
 foreach($side in @('previous','next')){
  if([string]$t.$side.repo_sha -cnotmatch '^[a-f0-9]{40}$'){throw 'V3_REBIND_SOURCE_PIN_HOLD'}
  foreach($key in @('bundle_sha256','strategy_sha256','manifest_sha256')){
   if([string]$t.$side.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_RUNTIME_PIN_HOLD'}
  }
 }
 $oldRaw=Read-V3SameSeriesTradingBytes $plan.previous_plan_path
 if((Get-V3ReleaseSha256 $oldRaw) -cne [string]$plan.previous_plan_sha256){throw 'V3_REBIND_PREVIOUS_PLAN_HOLD'}
 $old=Read-V3ReleaseJson $oldRaw
 if([string]$old.kind -cne 'V3_ONE_TIME_PAPER_RELEASE_PLAN_V1' -or
    [string]$old.series_id -cne [string]$t.series_id -or
    [string]$old.cas_epoch.epoch_id -cnotmatch '^V3CAS-AUDIT-[a-f0-9]{32}$'){throw 'V3_REBIND_PREVIOUS_EPOCH_HOLD'}
 foreach($key in @('repo_sha','bundle_sha256','strategy_sha256')){
  if([string]$old.$key -cne [string]$t.previous.$key){throw 'V3_REBIND_PREVIOUS_RUNTIME_HOLD'}
 }
 $readerRaw=Read-V3SameSeriesTradingBytes $HostReceiptJson
 if([string]$b.reader_certificate_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    (Get-V3ReleaseSha256 $readerRaw) -cne [string]$b.host_receipt_sha256){throw 'V3_REBIND_INDEPENDENT_READER_PIN_HOLD'}
 Assert-V3ReleaseCms $readerRaw (Read-V3SameSeriesTradingBytes $HostReceiptCms 32768) $b.reader_certificate_sha256
 $reader=Read-V3ReleaseJson $readerRaw
 $age=([datetimeoffset]::UtcNow-[datetimeoffset]::Parse([string]$reader.observed_at_utc)).TotalSeconds
 if($age -lt 0 -or $age -gt 90 -or
    [string]$reader.kind -cne 'V3_PAPER_RELEASE_EPOCH_READER_V1' -or
    [string]$reader.state -cne 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' -or
    [string]$reader.release_commit -cne [string]$plan.historical_cas_commit -or
    [string]$reader.successor_series_id -cne [string]$t.series_id -or
    [string]$reader.plan_sha256 -cne [string]$plan.previous_plan_sha256){
  throw 'V3_REBIND_INDEPENDENT_PREVIOUS_READER_HOLD'
 }
 foreach($key in @('repo_sha','bundle_sha256','strategy_sha256')){
  if([string]$reader.$key -cne [string]$t.previous.$key){throw 'V3_REBIND_READER_PREVIOUS_IDENTITY_HOLD'}
 }
 Assert-V3PaperEpochReceipt $reader $old.cas_epoch
 foreach($key in @('preinvoke_epoch_id','preinvoke_intent_id','preinvoke_request_sha256',
    'preinvoke_source_sha256','preinvoke_fence_sha256','preinvoke_inhibit_receipt_sha256')){
  if(-not [string]$old.cas_request.new_v3_config.$key -or
     [string]$reader.$key -cne [string]$old.cas_request.new_v3_config.$key){throw 'V3_REBIND_HISTORICAL_CAS_BINDING_HOLD'}
 }
 $ctx=[pscustomobject]@{authorization=$Auth;commit=$old.repo_sha;plan=$old;fence=(Get-V3PaperFencePath)}
 Import-Module (Join-Path $PSScriptRoot 'v3-one-time-originalhost-release.psm1') -Force
 Import-Module (Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1') -Scope Local
 $mutex=[Threading.Mutex]::new($false,'Global\V3Pr661OriginalhostOneShotOperator')
 $held=$false;$intakePair=$null
 try{
  try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{throw 'V3_REBIND_ABANDONED_OPERATOR_HOLD'}
  if(-not $held){throw 'V3_REBIND_CONCURRENT_OPERATOR_HOLD'}
  $base=Get-V3PaperStateBase $Auth.claims.release_id
  $stopPath=$base+'.same-series.stop.completed.json'
  $casLatch=$base+'.cas.attempted.json'
  Assert-V3PaperDeadline $ctx
  Assert-V3SameSeriesPreflightPacket $PackageRoot $plan $t $Inventory
  $intakePair=Open-V3PaperIntakePair
  if($Mode -ceq 'PaperSameSeriesStop'){
   if([IO.File]::Exists($casLatch)){throw 'V3_REBIND_CAS_ALREADY_ATTEMPTED_HOLD'}
   $writer=Assert-V3SameSeriesHost $ctx $plan
   $hb=Read-V3ReleaseJson (Read-V3ReleaseLocalBytes 'C:\Users\ADMIN\Trading\State\v3-paper-single-writer-heartbeat.json')
   $hbAge=([datetimeoffset]::UtcNow-[datetimeoffset]::Parse([string]$hb.checked_at_utc)).TotalSeconds
   if($hbAge -lt -30 -or $hbAge -gt 180 -or [string]$hb.status -cne 'HEALTHY' -or
      [string]$hb.series_id -cne [string]$t.series_id -or
      [string]$hb.release_repo_sha -cne [string]$t.previous.repo_sha -or
      [string]$hb.runtime_bundle_sha256 -cne [string]$t.previous.bundle_sha256 -or
      [string]$hb.strategy_sha256 -cne [string]$t.previous.strategy_sha256 -or
      [string]$hb.runtime_approval_sha256 -cne [string]$plan.previous_runtime_approval_sha256 -or
      [string]$hb.runtime_scope -cne 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -or $null -ne $hb.expires_at_utc -or
      $hb.paper_only -ne $true -or $hb.orders -ne $false -or $hb.real_money_actions -ne $false){
    throw 'V3_REBIND_PREVIOUS_HEARTBEAT_HOLD'
   }
   Assert-V3PaperDeadline $ctx
   if(([datetimeoffset]::UtcNow-[datetimeoffset]::Parse([string]$reader.observed_at_utc)).TotalSeconds -gt 90){
    throw 'V3_REBIND_READER_STALE_BEFORE_STOP_HOLD'
   }
   Write-V3PaperReceipt ($base+'.same-series.stop.attempted.json') @{
    approval_sha256=$Auth.approval_sha256;transition_sha256=$plan.transition_sha256;
    release_packet_sha256=$plan.release_packet_sha256}
   Disable-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop|Out-Null
   Stop-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter' -ErrorAction Stop
   $until=[datetimeoffset]::UtcNow.AddSeconds(40)
   do{
    $task=Get-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'
    if($task.State -ceq 'Disabled' -and -not $task.Settings.Enabled -and @(Get-V3SameSeriesWriterProcesses).Count -eq 0){break}
    Start-Sleep -Seconds 1
   }while([datetimeoffset]::UtcNow -lt $until)
   $null=Assert-V3SameSeriesHost $ctx $plan -Stopped
   $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'))
   Write-V3PaperReceipt $stopPath ([ordered]@{
    kind='V3_SAME_SERIES_STOP_ORIGINALHOST_V1';state='DISABLED_NO_WRITER_PROCESS';
    release_id=$Auth.claims.release_id;series_id=$t.series_id;transition_sha256=$plan.transition_sha256;
    release_packet_sha256=$plan.release_packet_sha256;stop_approval_sha256=$Auth.approval_sha256;
    previous_fence_sha256=$plan.previous_fence_sha256;previous_writer_action_sha256=$plan.previous_writer_action_sha256;
    disabled_writer_xml_sha256=(Get-V3ReleaseSha256 $xml);observed_at_utc=[datetimeoffset]::UtcNow.ToString('o');
    cloud_cas_performed=$false;writer_started=$false;real_money_actions=$false})
   return @{kind='V3_SAME_SERIES_STOP_RETURNED';stop_receipt_path=$stopPath;
    stop_receipt_sha256=(Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes $stopPath));cloud_cas_performed=$false;writer_started=$false}
  }
  if($Mode -cne 'PaperSameSeriesRebind'){throw 'V3_REBIND_UNKNOWN_MODE'}
  if($null -eq $PostgresPassword){throw 'V3_REBIND_EXISTING_ADMIN_CREDENTIAL_REQUIRED'}
  $stopRaw=Read-V3ReleaseLocalBytes $stopPath
  $stopSha=Get-V3ReleaseSha256 $stopRaw
  if($stopSha -cne [string]$b.stop_receipt_sha256){throw 'V3_REBIND_SIGNED_STOP_RECEIPT_HOLD'}
  $stop=Read-V3ReleaseJson $stopRaw
  if([string]$stop.kind -cne 'V3_SAME_SERIES_STOP_ORIGINALHOST_V1' -or
     [string]$stop.state -cne 'DISABLED_NO_WRITER_PROCESS' -or
     [string]$stop.release_id -cne [string]$Auth.claims.release_id -or
     [string]$stop.series_id -cne [string]$t.series_id -or
     $stop.cloud_cas_performed -ne $false -or $stop.writer_started -ne $false -or $stop.real_money_actions -ne $false){
   throw 'V3_REBIND_STOP_RECEIPT_SCOPE_HOLD'
  }
  foreach($key in @('transition_sha256','release_packet_sha256','previous_fence_sha256','previous_writer_action_sha256')){
   if([string]$stop.$key -cne [string]$plan.$key){throw 'V3_REBIND_STOP_RECEIPT_BINDING_HOLD'}
  }
  $null=Assert-V3SameSeriesHost $ctx $plan -Stopped
  $xml=[Text.Encoding]::UTF8.GetBytes([string](Export-ScheduledTask -TaskPath '\' -TaskName 'CryptoMiniPC-V3PaperSingleWriter'))
  if((Get-V3ReleaseSha256 $xml) -cne [string]$stop.disabled_writer_xml_sha256){throw 'V3_REBIND_DISABLED_TASK_DRIFT_HOLD'}
  $sqlRel='supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql'
  $sqlBytes=Read-V3ReleaseLocalBytes (Join-Path $PackageRoot $sqlRel) 1048576
  if((Get-V3ReleaseSha256 $sqlBytes) -cne $Inventory[$sqlRel]){throw 'V3_REBIND_SQL_ARTIFACT_HOLD'}
  $sql=[Text.UTF8Encoding]::new($false,$true).GetString($sqlBytes)
  if($plan.cloud_install_required){
   $lock="RAISE EXCEPTION 'V3_SAME_SERIES_SOURCE_INACTIVE_SIGNED_OPERATOR_REQUIRED';"
   if(([regex]::Matches($sql,[regex]::Escape($lock))).Count -ne 1 -or
      ([regex]::Matches($sql,'(?m)^BEGIN;\s*$')).Count -ne 1 -or
      -not $sql.TrimEnd().EndsWith('COMMIT;')){throw 'V3_REBIND_INACTIVE_SQL_ANCHOR_HOLD'}
   $sql=$sql.Replace($lock,'-- Exact signed same-series installation admitted by existing operator.')
   $sql=$sql.Replace('BEGIN;','BEGIN;'+[char]10+"SET LOCAL v3_same_series.scope='V3_PAPER_SAME_SERIES_INSTALL';")
   $sql=$sql.TrimEnd().Substring(0,$sql.TrimEnd().Length-7)
  }else{
   foreach($key in @('rebind_definition_sha256','reader_definition_sha256')){
    if([string]$plan.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_REBIND_INSTALLED_DEFINITION_PIN_HOLD'}
   }
   $sql=@'
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';
DO $installed$
BEGIN
 IF NOT pg_try_advisory_xact_lock(82314,4) OR NOT EXISTS (
   SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure('v3_cas_audit.rebind_paper_runtime_v1(text,text,text,text,text,text)')
   AND pg_get_userbyid(p.proowner)='postgres' AND NOT p.prosecdef
   AND encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')='__REBIND_PIN__'
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee<>p.proowner)
 ) OR NOT EXISTS (
   SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure('v3_cas_audit.read_paper_release_epoch_v1(text)')
   AND pg_get_userbyid(p.proowner)='postgres' AND p.prosecdef AND p.provolatile='s'
   AND p.proacl::text='{postgres=X/postgres,v3_cas_audit_reader=X/postgres}'
   AND encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')='__READER_PIN__'
 ) OR NOT EXISTS (
   SELECT 1 FROM pg_class c WHERE c.oid=to_regclass('v3_cas_audit.runtime_rebind_v1')
   AND pg_get_userbyid(c.relowner)='postgres' AND c.relrowsecurity
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a WHERE a.grantee<>c.relowner)
 ) THEN RAISE EXCEPTION 'V3_REBIND_INSTALLED_DEFINITION_OR_ACL_HOLD'; END IF;
END $installed$;
'@
   $sql=$sql.Replace('__REBIND_PIN__',[string]$plan.rebind_definition_sha256).Replace('__READER_PIN__',[string]$plan.reader_definition_sha256)
  }
  $encoded=[Convert]::ToBase64String($raw)
  $expiry=$Auth.expires_at.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
  $epoch=[string]$old.cas_epoch.epoch_id
  $tail=@'

SET LOCAL v3_same_series.scope='V3_PAPER_SAME_SERIES_REBIND';
DO $deadline$ BEGIN IF clock_timestamp()>='__EXPIRY__'::timestamptz THEN RAISE EXCEPTION 'V3_REBIND_EXPIRED'; END IF; END $deadline$;
SELECT v3_cas_audit.rebind_paper_runtime_v1('__EPOCH__',convert_from(decode('__ENCODED__','base64'),'UTF8'),'__TRANSITION__','__APPROVAL__','__STOP__','__PACKET__')::text;
DO $deadline$ BEGIN IF clock_timestamp()>='__EXPIRY__'::timestamptz THEN RAISE EXCEPTION 'V3_REBIND_EXPIRED'; END IF; END $deadline$;
COMMIT;
'@
  $tail=$tail.Replace('__EXPIRY__',$expiry).Replace('__EPOCH__',$epoch).Replace('__ENCODED__',$encoded)
  $tail=$tail.Replace('__TRANSITION__',[string]$plan.transition_sha256).Replace('__APPROVAL__',[string]$Auth.approval_sha256)
  $sql += $tail.Replace('__STOP__',$stopSha).Replace('__PACKET__',[string]$plan.release_packet_sha256)
  Assert-V3PaperDeadline $ctx
  if(([datetimeoffset]::UtcNow-[datetimeoffset]::Parse([string]$reader.observed_at_utc)).TotalSeconds -gt 90){
   throw 'V3_REBIND_READER_STALE_BEFORE_DISPATCH_HOLD'
  }
  $null=Assert-V3SameSeriesHost $ctx $plan -Stopped
  Write-V3PaperReceipt $casLatch ([ordered]@{state='DISPATCH_UNKNOWN';approval_sha256=$Auth.approval_sha256;
   transition_sha256=$plan.transition_sha256;stop_receipt_sha256=$stopSha;release_packet_sha256=$plan.release_packet_sha256})
  $wire=Invoke-V3ReleasePg -Sql $sql -Password $PostgresPassword -Ca $CaFile
  $row=$wire|ConvertFrom-Json -ErrorAction Stop
  if([string]$row.kind -cne 'V3_SAME_SERIES_RUNTIME_REBIND_V1' -or
     [string]$row.series_id -cne [string]$t.series_id -or [string]$row.epoch_id -cne $epoch -or
     [string]$row.transition_sha256 -cne [string]$plan.transition_sha256 -or
     [string]$row.approval_sha256 -cne [string]$Auth.approval_sha256 -or
     [string]$row.stop_receipt_sha256 -cne $stopSha -or
     [string]$row.release_packet_sha256 -cne [string]$plan.release_packet_sha256){
   throw 'V3_REBIND_RESULT_UNKNOWN_NO_RETRY'
  }
  foreach($side in @('previous','next')){
   foreach($key in @('repo_sha','bundle_sha256','strategy_sha256','manifest_sha256')){
    if([string]$row.$side.$key -cne [string]$t.$side.$key){throw 'V3_REBIND_RESULT_UNKNOWN_NO_RETRY'}
   }
  }
  Write-V3PaperReceipt ($base+'.cas.returned.json') $row
  return @{kind='V3_SAME_SERIES_CAS_RETURNED_INDEPENDENT_READER_REQUIRED';writer_started=$false;retry_authorized=$false}
 }finally{
  if($null -ne $intakePair){foreach($lease in $intakePair.leases){$lease.readonly_definition_handle.Dispose()}}
  if($held){$mutex.ReleaseMutex()};$mutex.Dispose()
 }
}
