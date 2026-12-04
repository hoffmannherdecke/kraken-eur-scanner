# Shared authorization boundary for the existing #99 one-time release.
# No credentials, database, scheduler or marker operations in this module.
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'

function Get-V3ReleaseSha256([byte[]]$Bytes) {
 $hash=[Security.Cryptography.SHA256]::Create()
 try {return ([BitConverter]::ToString($hash.ComputeHash($Bytes))).Replace('-','').ToLowerInvariant()}
 finally {$hash.Dispose()}
}

# Explicitly scoped JSON for the nested same-series evidence format only.
# Keep the historical global-key admission for the personal CMS claims:
# their original literal timestamp validation relies on global uniqueness.
function Assert-V3ReleaseObjectScopedKeys([string]$Wire) {
 $pattern='\G[ \t\r\n]*(?<token>"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9A-Fa-f]{4}))*"|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|true|false|null|[{}\[\]:,])'
 $lexer=[regex]::new($pattern,[Text.RegularExpressions.RegexOptions]::CultureInvariant,[timespan]::FromSeconds(5))
 $tokens=$lexer.Matches($Wire)
 if($tokens.Count -lt 2){throw 'V3_RELEASE_JSON_SYNTAX_HOLD'}
 $last=$tokens[$tokens.Count-1]
 if($Wire.Substring($last.Index+$last.Length) -cnotmatch '\A[ \t\r\n]*\z'){throw 'V3_RELEASE_JSON_SYNTAX_HOLD'}
 $cursor=@{index=0}
 function Peek-V3ReleaseScopedToken {
  if($cursor.index -ge $tokens.Count){throw 'V3_RELEASE_JSON_SYNTAX_HOLD'}
  return $tokens[$cursor.index].Groups['token'].Value
 }
 function Take-V3ReleaseScopedToken {
  $token=Peek-V3ReleaseScopedToken
  $cursor.index++
  return $token
 }
 function Read-V3ReleaseScopedValue([int]$Depth) {
  if($Depth -gt 64){throw 'V3_RELEASE_JSON_DEPTH_HOLD'}
  $token=Take-V3ReleaseScopedToken
  if($token -ceq '{'){
   $keys=[Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
   if((Peek-V3ReleaseScopedToken) -ceq '}'){$null=Take-V3ReleaseScopedToken;return}
   while($true){
    $key=Take-V3ReleaseScopedToken
    if($key -cnotmatch '\A"[A-Za-z0-9_./-]+"\z'){throw 'V3_RELEASE_JSON_KEY_HOLD'}
    if(-not $keys.Add($key.Substring(1,$key.Length-2))){throw 'V3_RELEASE_DUPLICATE_KEY_HOLD'}
    if((Take-V3ReleaseScopedToken) -cne ':'){throw 'V3_RELEASE_JSON_SYNTAX_HOLD'}
    Read-V3ReleaseScopedValue ($Depth+1)
    $delimiter=Take-V3ReleaseScopedToken
    if($delimiter -ceq '}'){return}
    if($delimiter -cne ','){throw 'V3_RELEASE_JSON_SYNTAX_HOLD'}
   }
  }
  if($token -ceq '['){
   if((Peek-V3ReleaseScopedToken) -ceq ']'){$null=Take-V3ReleaseScopedToken;return}
   while($true){
    Read-V3ReleaseScopedValue ($Depth+1)
    $delimiter=Take-V3ReleaseScopedToken
    if($delimiter -ceq ']'){return}
    if($delimiter -cne ','){throw 'V3_RELEASE_JSON_SYNTAX_HOLD'}
   }
  }
  # The contiguous lexer has already validated each scalar's entire syntax.
  if($token.StartsWith('"') -or $token -cmatch '\A[-0-9]' -or $token -cin @('true','false','null')){return}
  throw 'V3_RELEASE_JSON_SYNTAX_HOLD'
 }
 Read-V3ReleaseScopedValue 0
 if($cursor.index -ne $tokens.Count){throw 'V3_RELEASE_JSON_SYNTAX_HOLD'}
}
function Read-V3ReleaseJson([byte[]]$Bytes,[switch]$ObjectScopedKeys) {
 if($null -eq $Bytes -or $Bytes.Length -lt 2 -or $Bytes.Length -gt 65536){throw 'V3_RELEASE_JSON_SIZE_HOLD'}
 $wire=[Text.UTF8Encoding]::new($false,$true).GetString($Bytes)
 if($ObjectScopedKeys){Assert-V3ReleaseObjectScopedKeys $wire}
 else{
 # Restrict field names to literal ASCII. This disallows escaped-key aliases
 # as well as duplicate properties at any nesting level before deserialization.
 $keys=[regex]::Matches($wire,'"(?<key>(?:[^"\\]|\\.)*)"\s*:')
 foreach($key in $keys){
  if($key.Groups['key'].Value -cnotmatch '^[A-Za-z0-9_./-]+$'){throw 'V3_RELEASE_JSON_KEY_HOLD'}
 }
 if(@($keys|Group-Object {$_.Groups['key'].Value}|Where-Object Count -gt 1).Count){throw 'V3_RELEASE_DUPLICATE_KEY_HOLD'}
 }
 # The wire contract uses strings for timestamps, including explicit offsets.
 # PowerShell versions offering DateKind must preserve those JSON strings,
 # just as the original Windows PowerShell 5.1 parser does. In particular,
 # do not silently normalize native ACK/heartbeat chronology before validation.
 if((Get-Command ConvertFrom-Json -CommandType Cmdlet).Parameters.ContainsKey('DateKind')){
  $value=$wire|ConvertFrom-Json -DateKind String -ErrorAction Stop
 }else{$value=$wire|ConvertFrom-Json -ErrorAction Stop}
 if($value -isnot [pscustomobject]){throw 'V3_RELEASE_JSON_OBJECT_HOLD'}
 return $value
}

function Assert-V3ReleaseCms([byte[]]$Payload,[byte[]]$Cms,[string]$ReviewedAuthorityCertificateSha256) {
 if($ReviewedAuthorityCertificateSha256 -cnotmatch '^[a-f0-9]{64}$' -or
    $null -eq $Cms -or $Cms.Length -lt 32 -or $Cms.Length -gt 32768){throw 'V3_RELEASE_AUTHORITY_PIN_OR_CMS_HOLD'}
 # Windows PowerShell 5.1 resolves SignedCms from System.Security; modern
 # PowerShell uses the separate Pkcs assembly. Reuse the built-in framework.
 if($null -eq ('System.Security.Cryptography.Pkcs.SignedCms' -as [type])){
  Add-Type -AssemblyName System.Security -ErrorAction Stop
 }
 if($null -eq ('System.Security.Cryptography.Pkcs.SignedCms' -as [type])){
  Add-Type -AssemblyName System.Security.Cryptography.Pkcs -ErrorAction Stop
 }
 $signed=[Security.Cryptography.Pkcs.SignedCms]::new([Security.Cryptography.Pkcs.ContentInfo]::new($Payload),$true)
 $signed.Decode($Cms)
 if(-not $signed.Detached -or $signed.SignerInfos.Count -ne 1){throw 'V3_RELEASE_SINGLE_DETACHED_SIGNER_REQUIRED'}
 $signer=$signed.SignerInfos[0]
 $cert=$signer.Certificate
 if($null -eq $cert -or [string]$signer.DigestAlgorithm.Value -cne '2.16.840.1.101.3.4.2.1' -or
    (Get-V3ReleaseSha256 $cert.RawData) -cne $ReviewedAuthorityCertificateSha256 -or
    $cert.NotBefore.ToUniversalTime() -gt [datetime]::UtcNow -or
    $cert.NotAfter.ToUniversalTime() -lt [datetime]::UtcNow){throw 'V3_RELEASE_SIGNER_OR_VALIDITY_HOLD'}
 # Mathematical verification against the independently reviewed exact DER pin.
 # A caller-selected certificate is NOT an independently approved trust root.
 $signed.CheckSignature($true)
}

function Assert-V3OneTimeReleaseAuthorization {
 param([byte[]]$Payload,[byte[]]$Cms,[string]$ReviewedAuthorityCertificateSha256,
       [ValidateSet('CLOUD_ABORT_INSTALL','ORIGINALHOST_ABORT_RESTORE','ORIGINALHOST_ABORT_RECONCILE','CLOUD_STAGE4_EPOCH_OPEN','CLOUD_STAGE5_EPOCH_SEAL','CLOUD_PREPARED_FENCE_ABORT','V3_PAPER_PREPARE','V3_PAPER_STOP','V3_PAPER_CAS_INSTALL','V3_PAPER_CAS','V3_PAPER_ACTIVATE','V3_PAPER_ROLLBACK','V3_PAPER_POSTSTOP_FENCE_ARCHIVE','V3_PAPER_POSTARCHIVE_RESTORE','V3_PAPER_RUNTIME','V3_PAPER_RUNTIME_REPEATED','V3_PAPER_RUNTIME_UNTIL_REVOKED','V3_PAPER_RESUME','V3_PAPER_SAME_SERIES_STOP','V3_PAPER_SAME_SERIES_REBIND','V3_PAPER_SAME_SERIES_PREPARE_START','V3_PAPER_SAME_SERIES_PRECOMMIT_RESTORE')][string]$Scope,
       [string]$ExpectedReleaseCommit,[hashtable]$ExpectedArtifacts,
       [datetimeoffset]$Now=[datetimeoffset]::UtcNow)
 Assert-V3ReleaseCms $Payload $Cms $ReviewedAuthorityCertificateSha256
 $a=Read-V3ReleaseJson $Payload
 $fields=@('kind','release_id','scope','base_commit','release_commit','not_before_utc',
           'expires_at_utc','project_ref','computer_name','trading_root','artifacts','bindings')
 $actual=@($a.PSObject.Properties.Name)
 if($actual.Count -ne $fields.Count -or @($actual|Where-Object {$_ -cnotin $fields}).Count){throw 'V3_RELEASE_APPROVAL_FIELDS_HOLD'}
 if([string]$a.kind -cne 'V3_ONE_TIME_RELEASE_AUTHORIZATION_V1' -or
    [string]$a.release_id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or
    [string]$a.scope -cne $Scope -or
    [string]$a.base_commit -cne '5b1789e349b157d06d3109c5f0ff10d95154bf81' -or
    $ExpectedReleaseCommit -cnotmatch '^[a-f0-9]{40}$' -or
    [string]$a.release_commit -cne $ExpectedReleaseCommit -or
    [string]$a.project_ref -cne 'nlgzjmqgwueojlyqmoru' -or
    [string]$a.computer_name -cne 'MINI-PC' -or
    [string]$a.trading_root -cne 'C:\Users\ADMIN\Trading'){
  throw 'V3_RELEASE_SCOPE_OR_IDENTITY_HOLD'
 }
 $untilRevoked=$Scope -ceq 'V3_PAPER_RUNTIME_UNTIL_REVOKED'
 $stateBoundPhase=$Scope -cin @('V3_PAPER_SAME_SERIES_STOP','V3_PAPER_SAME_SERIES_REBIND',
  'V3_PAPER_SAME_SERIES_PREPARE_START','V3_PAPER_SAME_SERIES_PRECOMMIT_RESTORE','V3_PAPER_ACTIVATE') -and
  $null -eq $a.expires_at_utc -and
  $a.bindings.PSObject.Properties['same_series_package_binding_sha256'] -and
  [string]$a.bindings.same_series_package_binding_sha256 -cmatch '^[a-f0-9]{64}$'
 $stateBoundRollback=$Scope -ceq 'V3_PAPER_ROLLBACK' -and $null -eq $a.expires_at_utc -and
  [string]$a.bindings.plan_sha256 -cmatch '^[a-f0-9]{64}$' -and
  [string]$a.bindings.reader_certificate_sha256 -cmatch '^[a-f0-9]{64}$'
 $times=@{expires_at_utc=$null}
 $timeFields=@('not_before_utc','expires_at_utc')
 if($untilRevoked -or $stateBoundPhase -or $stateBoundRollback){
  if($null -ne $a.expires_at_utc){throw 'V3_RELEASE_APPROVAL_TIME_FORMAT_HOLD'}
  $timeFields=@('not_before_utc')
 }
 # Read the original JSON literals: PowerShell 7 can coerce ISO dates.
 foreach($field in $timeFields){
  $m=[regex]::Match([Text.Encoding]::UTF8.GetString($Payload),'"'+$field+'"\s*:\s*"(?<t>[^"\\]*)"')
  $at=[datetimeoffset]::MinValue
  if(-not $m.Success -or -not [datetimeoffset]::TryParseExact($m.Groups['t'].Value,
     "yyyy-MM-dd'T'HH:mm:ss'Z'",[Globalization.CultureInfo]::InvariantCulture,
     [Globalization.DateTimeStyles]::AssumeUniversal,[ref]$at)){throw 'V3_RELEASE_APPROVAL_TIME_FORMAT_HOLD'}
  $times[$field]=$at
 }
 # Only the separately signed operating scope can cover a multi-day
 # Paper observation. Existing effectful cutover scopes keep 15 minutes.
 $maxMinutes=if($Scope -ceq 'V3_PAPER_RUNTIME_REPEATED'){4*24*60}else{15}
 if($Now -lt $times.not_before_utc -or (-not ($untilRevoked -or $stateBoundPhase -or $stateBoundRollback) -and (
    $times.expires_at_utc -le $times.not_before_utc -or
    ($times.expires_at_utc-$times.not_before_utc).TotalMinutes -gt $maxMinutes -or
    $Now -ge $times.expires_at_utc))){throw 'V3_RELEASE_APPROVAL_EXPIRED_OR_FUTURE_HOLD'}
 if($a.artifacts -isnot [pscustomobject] -or $null -eq $ExpectedArtifacts -or $ExpectedArtifacts.Count -lt 2 -or
    @($a.artifacts.PSObject.Properties).Count -ne $ExpectedArtifacts.Count){throw 'V3_RELEASE_ARTIFACT_SET_HOLD'}
 foreach($path in $ExpectedArtifacts.Keys){
  if($path -cnotmatch '^(tools|supabase|paper_evaluator)/[A-Za-z0-9_./-]+$' -or $path.Contains('..') -or
     [string]$ExpectedArtifacts[$path] -cnotmatch '^[a-f0-9]{64}$' -or
     [string]$a.artifacts.$path -cne [string]$ExpectedArtifacts[$path]){throw 'V3_RELEASE_ARTIFACT_HASH_HOLD'}
 }
 if($a.bindings -isnot [pscustomobject]){throw 'V3_RELEASE_BINDINGS_HOLD'}
 return [pscustomobject]@{claims=$a;approval_sha256=(Get-V3ReleaseSha256 $Payload);
                         not_before=$times.not_before_utc;expires_at=$times.expires_at_utc}
}

function Read-V3ReleaseLocalBytes([string]$Path,[int]$MaxBytes=65536) {
 if(-not [IO.Path]::IsPathRooted($Path) -or $Path.StartsWith('\\') -or $Path.StartsWith('//')){
  throw 'V3_RELEASE_LOCAL_PATH_REQUIRED'
 }
 $full=[IO.Path]::GetFullPath($Path)
 $walk=$full
 while($walk){
  $item=Get-Item -LiteralPath $walk -Force -ErrorAction Stop
  if([bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'V3_RELEASE_REPARSE_PATH_HOLD'}
  $walk=[IO.Path]::GetDirectoryName($walk)
 }
 $item=Get-Item -LiteralPath $full -Force -ErrorAction Stop
 if($item.PSIsContainer -or $item.Length -lt 1 -or $item.Length -gt $MaxBytes){throw 'V3_RELEASE_FILE_SIZE_HOLD'}
 return ,[IO.File]::ReadAllBytes($full)
}

function Get-V3OneTimeReleaseArtifactInventory([string]$PackageRoot) {
 $paths=@('tools/v3-one-time-release.ps1','tools/v3-one-time-release-authorization.psm1',
  'tools/v3-one-time-originalhost-release.psm1','tools/check-minipc-v3-physical-writer-readiness.ps1',
  'tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1',
  'supabase/v3-cas-prepared-fence-abort-INACTIVE.sql',
  'supabase/v3-cas-prepared-fence-abort-release.sql',
  'supabase/v3-cas-prepared-fence-abort-release-readback.sql')
 $out=@{}
 foreach($path in $paths){
  $out[$path]=Get-V3ReleaseSha256 (Read-V3ReleaseLocalBytes -Path (Join-Path $PackageRoot $path) -MaxBytes 1048576)
 }
 return $out
}

function Assert-V3ReleaseExactAdmissionFields($Actual,$Expected) {
 if($Actual -isnot [pscustomobject] -or @($Actual.PSObject.Properties).Count -ne $Expected.Count -or
    @($Actual.PSObject.Properties.Name|Where-Object {$_ -cnotin @($Expected.Keys)}).Count){throw 'V3_RELEASE_ROUTINE_ADMISSION_FIELDS_HOLD'}
 foreach($key in $Expected.Keys){
  $p=$Actual.PSObject.Properties[$key];$v=$Expected[$key]
  if($null -eq $p -or ($null -eq $v -and $null -ne $p.Value) -or
     ($v -is [bool] -and ($p.Value -isnot [bool] -or $p.Value -ne $v)) -or
     ($v -is [string] -and ($p.Value -isnot [string] -or $p.Value -cne $v))){
   throw 'V3_RELEASE_ROUTINE_ADMISSION_VALUE_HOLD'
  }
 }
}
# Exact package identity carried into the Notebook CMS-signed phase payloads.
# V2 is accepted only as a historical predecessor record; neither version
# requires or reads a GitHub comment.
function Get-V3PaperRoutinePackageDecision($Admission,[string]$ReleaseCommit) {
 $fields=@('kind','release_commit','certificate_sha256','release_id','series_id',
  'precommit_plan_sha256','transition_sha256','release_packet_sha256','manifest_sha256','bundle_sha256',
  'strategy_sha256','runtime_scope','expires_at_utc','paper_only','real_money_actions')
 $kind=[string]$Admission.kind
 $legacy=$kind -ceq 'V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2'
 $expectedKind=if($legacy){'V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2'}else{'V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1'}
 $actual=@($Admission.PSObject.Properties.Name | Where-Object {$_ -cnotin @('previous_maintenance_receipt_sha256','existing_maintenance_continuity_accepted')})
 $allowed=$fields
 if($legacy){$allowed=$fields+@('signer_admission_url','original_approval_url')}
 if($actual.Count -ne $allowed.Count -or @($actual|Where-Object {$_ -cnotin $allowed}).Count -or
    $kind -cne $expectedKind -or
    [string]$Admission.release_commit -cne $ReleaseCommit -or $ReleaseCommit -cnotmatch '^[a-f0-9]{40}$' -or
    [string]$Admission.release_id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or
    [string]$Admission.series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$' -or
    [string]$Admission.runtime_scope -cne 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -or
    $null -ne $Admission.expires_at_utc -or
    $Admission.paper_only -isnot [bool] -or -not $Admission.paper_only -or
    $Admission.real_money_actions -isnot [bool] -or $Admission.real_money_actions){
  throw 'V3_RELEASE_ROUTINE_PACKAGE_ADMISSION_HOLD'
 }
 foreach($key in @('certificate_sha256','precommit_plan_sha256','transition_sha256','release_packet_sha256',
                  'manifest_sha256','bundle_sha256','strategy_sha256')){
  if($Admission.$key -isnot [string] -or [string]$Admission.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_RELEASE_ROUTINE_PACKAGE_HASH_HOLD'}
 }
 $out=[ordered]@{}
 foreach($field in $fields){$out[$field]=if($field -ceq 'kind'){$expectedKind}else{$Admission.$field}}
 return $out
}
# Called only after mathematical CMS, artifact, scope and release verification.
# Legacy records retain their original semantics. New grants are never valid
# for Cloud DDL, initial activation, generic restore, or other authority scopes.
function Assert-V3PaperRoutineAdmissionCmsBinding($Admission,$Auth,[string]$ExpectedAdmissionSha256='') {
 $kind=[string]$Admission.kind
 if($kind -cnotin @('V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2','V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1')){return}
 $a=$Auth.claims;$b=$a.bindings
 if([string]$a.release_id -cne [string]$Admission.release_id -or [string]$a.release_commit -cne [string]$Admission.release_commit){
  throw 'V3_RELEASE_ROUTINE_CMS_PACKAGE_HOLD'
 }
 if($kind -ceq 'V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1' -and
    ($ExpectedAdmissionSha256 -cnotmatch '^[a-f0-9]{64}$' -or
     [string]$b.same_series_package_binding_sha256 -cne $ExpectedAdmissionSha256)){
  throw 'V3_RELEASE_ROUTINE_CMS_PACKAGE_BINDING_HOLD'
 }
 if([string]$a.scope -cin @('V3_PAPER_SAME_SERIES_STOP','V3_PAPER_SAME_SERIES_REBIND') -or
    ($kind -ceq 'V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1' -and [string]$a.scope -ceq 'V3_PAPER_SAME_SERIES_PRECOMMIT_RESTORE')){
  if([string]$b.plan_sha256 -cne [string]$Admission.precommit_plan_sha256){throw 'V3_RELEASE_ROUTINE_CMS_PRECOMMIT_HOLD'}
  return
 }
 if([string]$a.scope -cnotin @('V3_PAPER_SAME_SERIES_PREPARE_START','V3_PAPER_ACTIVATE','V3_PAPER_RUNTIME_UNTIL_REVOKED') -or
    [string]$b.same_series_precommit_plan_sha256 -cne [string]$Admission.precommit_plan_sha256 -or
    [string]$b.same_series_runtime_transition_binding.transition_sha256 -cne [string]$Admission.transition_sha256 -or
    [string]$b.same_series_runtime_transition_binding.release_packet_sha256 -cne [string]$Admission.release_packet_sha256){
  throw 'V3_RELEASE_ROUTINE_CMS_TRANSITION_HOLD'
 }
 if([string]$a.scope -cin @('V3_PAPER_ACTIVATE','V3_PAPER_RUNTIME_UNTIL_REVOKED') -and
    [string]$b.same_series_prepared_receipt_sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_RELEASE_ROUTINE_CMS_PREPARED_RECEIPT_HOLD'}
 if([string]$a.scope -ceq 'V3_PAPER_RUNTIME_UNTIL_REVOKED'){
  $s=$b.start_authority;$x=$s.successor_series_assignment
  if([string]$s.runtime_release_packet_file_sha256 -cne [string]$Admission.release_packet_sha256 -or
     [string]$x.successor_series_id -cne [string]$Admission.series_id -or
     [string]$x.repo_sha -cne [string]$Admission.release_commit -or
     [string]$x.code_fingerprint_sha256 -cne [string]$Admission.bundle_sha256 -or
     [string]$x.strategy_fingerprint_sha256 -cne [string]$Admission.strategy_sha256){
   throw 'V3_RELEASE_ROUTINE_CMS_START_AUTHORITY_HOLD'
  }
 }
}
function Assert-V3ReleaseAuthorityAdmission([byte[]]$Bytes,[string]$ExpectedSha256,[string]$ReleaseCommit,[switch]$AllowPaperRoutineAdmission) {
 if($ExpectedSha256 -cnotmatch '^[a-f0-9]{64}$' -or
    (Get-V3ReleaseSha256 $Bytes) -cne $ExpectedSha256){throw 'V3_RELEASE_INDEPENDENT_ADMISSION_HASH_HOLD'}
 $a=Read-V3ReleaseJson $Bytes
 if([string]$a.kind -cin @('V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2','V3_PAPER_ROUTINE_CMS_PACKAGE_BINDING_V1')){
  if(-not $AllowPaperRoutineAdmission){throw 'V3_RELEASE_ROUTINE_ADMISSION_SCOPE_HOLD'}
  $null=Get-V3PaperRoutinePackageDecision $a $ReleaseCommit
  return [string]$a.certificate_sha256
 }
 # The expected digest is supplied separately from these certificate bytes.
 $fields=@('kind','certificate_sha256','release_commit','independent_key_custody_accepted','original_approval_url')
 if(@($a.PSObject.Properties.Name|Where-Object {$_ -cnotin $fields}).Count -or
    [string]$a.kind -cne 'V3_INDEPENDENT_RELEASE_AUTHORITY_ADMISSION_V1' -or
    [string]$a.certificate_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    $ReleaseCommit -cnotmatch '^[a-f0-9]{40}$' -or [string]$a.release_commit -cne $ReleaseCommit){
  throw 'V3_RELEASE_INDEPENDENT_AUTHORITY_NOT_ADMITTED'
 }
 return [string]$a.certificate_sha256
}

function Open-V3ReleasePackageReadLease([string]$PackageRoot,[hashtable]$Inventory) {
 $streams=[Collections.Generic.List[IO.FileStream]]::new()
 try {
  foreach($path in $Inventory.Keys){
   $full=Join-Path $PackageRoot $path
   $null=Read-V3ReleaseLocalBytes -Path $full -MaxBytes 1048576
   $stream=[IO.File]::Open($full,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
   $streams.Add($stream)
   $sha=[Security.Cryptography.SHA256]::Create()
   try{$actual=([BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-','').ToLowerInvariant()}
   finally{$sha.Dispose();$stream.Position=0}
   if($actual -cne [string]$Inventory[$path]){throw 'V3_RELEASE_PACKAGE_CHANGED_BEFORE_READ_LEASE'}
  }
  return ,$streams
 }catch{foreach($stream in $streams){$stream.Dispose()};throw}
}

Export-ModuleMember -Function Get-V3ReleaseSha256,Read-V3ReleaseJson,Assert-V3ReleaseCms,Assert-V3OneTimeReleaseAuthorization,Read-V3ReleaseLocalBytes,Get-V3OneTimeReleaseArtifactInventory,Assert-V3ReleaseAuthorityAdmission,Open-V3ReleasePackageReadLease,Get-V3PaperRoutinePackageDecision,Assert-V3ReleaseExactAdmissionFields,Assert-V3PaperRoutineAdmissionCmsBinding

# Existing signed issuer-prestop reader receipt is the only accepted source.
# Its original exact UTF-8 bytes are durable evidence; freshness is separately
# enforced by the existing 30-second prestop reader before dispatch.
function Assert-V3GateAReceipt([object]$Bindings,[byte[]]$Payload,[byte[]]$Cms) {
 $fields=@('epoch_id','source_sha256','fence_sha256','caller_acl_sha256','receipt_sha256','reader_certificate_sha256')
 if($null -eq $Bindings -or @($Bindings.PSObject.Properties).Count -ne $fields.Count -or
    @($Bindings.PSObject.Properties.Name|Where-Object {$_ -cnotin $fields}).Count -or
    [string]$Bindings.epoch_id -cnotmatch '^V3CAS-AUDIT-[a-f0-9]{32}$'){throw 'V3_GATE_A_BINDINGS_HOLD'}
 foreach($field in $fields|Where-Object {$_ -ne 'epoch_id'}){
  if([string]$Bindings.$field -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_GATE_A_HASH_BINDING_HOLD'}
 }
 Assert-V3ReleaseCms -Payload $Payload -Cms $Cms -ReviewedAuthorityCertificateSha256 $Bindings.reader_certificate_sha256
 $r=Read-V3ReleaseJson $Payload
 if((Get-V3ReleaseSha256 $Payload) -cne [string]$Bindings.receipt_sha256 -or
    [string]$r.kind -cne 'V3_CAS_ISSUER_COMMITTED_PRESTOP_READER_V1' -or
    [string]$r.epoch_id -cne [string]$Bindings.epoch_id -or
    [string]$r.source_sha256 -cne [string]$Bindings.source_sha256 -or
    [string]$r.original_fence_sha256 -cne [string]$Bindings.fence_sha256 -or
    [string]$r.caller_acl_sha256 -cne [string]$Bindings.caller_acl_sha256 -or
    [string]$r.issuer_actor -cne 'v3_cas_inhibit_issuer_actor' -or
    [string]$r.actor -cne 'v3_cas_audit_reader_actor' -or
    [string]$r.requested_role -cne 'v3_cas_audit_reader' -or
    $r.unknown_count -ne 0 -or
    [string]$r.state -cne 'INHIBITED' -or $r.native_stop_done -ne $false -or
    $r.cas_or_paper_authorized -ne $false){throw 'V3_GATE_A_ORIGINAL_RECEIPT_HOLD'}
 return Get-V3ReleaseSha256 $Payload
}
function Get-V3GateATransaction([object]$Bindings,[datetimeoffset]$ExpiresAt) {
 # No caller SQL or unvalidated interpolation; only typed immutable identities.
 if([string]$Bindings.epoch_id -cnotmatch '^V3CAS-AUDIT-[a-f0-9]{32}$'){throw 'V3_GATE_A_SQL_EPOCH_HOLD'}
 foreach($field in @('source_sha256','fence_sha256','caller_acl_sha256','receipt_sha256')){
  if([string]$Bindings.$field -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_GATE_A_SQL_HASH_HOLD'}
 }
 $expires=$ExpiresAt.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
 return @"
BEGIN;
SET LOCAL statement_timeout='15s';
SET LOCAL lock_timeout='5s';
DO `$gate_a`$
BEGIN
 IF session_user <> 'v3_cas_inhibit_issuer_actor' OR clock_timestamp() >= '$expires'::timestamptz
 THEN RAISE EXCEPTION 'V3_GATE_A_ACTOR_OR_AUTHORIZATION_EXPIRED'; END IF;
END `$gate_a`$;
SELECT v3_cas_audit.record_prepared_fence_abort_v1('$($Bindings.epoch_id)',
 '$($Bindings.source_sha256)','$($Bindings.fence_sha256)',
 '$($Bindings.caller_acl_sha256)','$($Bindings.receipt_sha256)');
COMMIT;
"@
}
Export-ModuleMember -Function Assert-V3GateAReceipt,Get-V3GateATransaction

# Cross-release recovery is permitted only for the exact signed, durable
# pre-archive attempt. The new authority must explicitly bind its immutable
# latch SHA; an arbitrary new release signature is never sufficient.
function Assert-V3ReconciliationPreArchiveAttemptAuthority(
 [byte[]]$InterruptedPayload,[byte[]]$InterruptedCms,[byte[]]$Attempt,
 [string]$AuthorityPin,[object]$Current) {
 Assert-V3ReleaseCms -Payload $InterruptedPayload -Cms $InterruptedCms -ReviewedAuthorityCertificateSha256 $AuthorityPin
 $old=Read-V3ReleaseJson $InterruptedPayload
 $latch=Read-V3ReleaseJson $Attempt
 $attemptSha=Get-V3ReleaseSha256 $Attempt
 if([string]$Current.bindings.pre_archive_attempt_sha256 -cne $attemptSha -or
    [string]$latch.kind -cne 'V3_EXISTING_GATE_B_RECONCILIATION_ATTEMPT_V1' -or
    [string]$latch.state -cne 'RECONCILIATION_ATTEMPTED_UNKNOWN_UNTIL_FINAL_ACK' -or
    $latch.stop_requested -ne $false -or
    [string]$latch.approval_sha256 -cne (Get-V3ReleaseSha256 $InterruptedPayload) -or
    [string]$old.release_commit -ceq [string]$Current.release_commit -or
    [string]$old.scope -cne 'ORIGINALHOST_ABORT_RECONCILE'){
  throw 'V3_RECONCILE_PRE_ARCHIVE_ATTEMPT_AUTHORITY_HOLD'
 }
 foreach($field in @('kind','scope','release_id','base_commit','computer_name','trading_root','project_ref')){
  if([string]$old.$field -cne [string]$Current.$field){throw 'V3_RECONCILE_PRE_ARCHIVE_IDENTITY_HOLD'}
 }
 if([string]$latch.release_id -cne [string]$Current.release_id -or
    [string]$latch.journal_sha256 -cne [string]$Current.bindings.journal_sha256){
  throw 'V3_RECONCILE_PRE_ARCHIVE_LATCH_HOLD'
 }
 $prior=@($old.bindings.PSObject.Properties)
 $currentProperties=@($Current.bindings.PSObject.Properties)
 if($prior.Count -ne 22 -or $currentProperties.Count -notin @(23,24) -or
    @($currentProperties|Where-Object {$_.Name -cnotin (@($prior.Name)+@('pre_archive_attempt_sha256','post_archive_receipt_sha256'))}).Count -or
    @($currentProperties|Where-Object {$_.Name -ceq 'pre_archive_attempt_sha256'}).Count -ne 1 -or
    ($currentProperties.Count -eq 24 -and @($currentProperties|Where-Object {$_.Name -ceq 'post_archive_receipt_sha256'}).Count -ne 1)){
  throw 'V3_RECONCILE_PRE_ARCHIVE_BINDINGS_HOLD'
 }
 foreach($p in $prior){
  if([string]$Current.bindings.($p.Name) -cne [string]$p.Value){
   throw 'V3_RECONCILE_PRE_ARCHIVE_BINDINGS_HOLD'
  }
 }
 $priorArtifacts=@($old.artifacts.PSObject.Properties)
 $newArtifacts=@($Current.artifacts.PSObject.Properties)
 $repairPaths=@('tools/v3-one-time-originalhost-release.psm1','tools/v3-one-time-release.ps1','tools/v3-one-time-release-authorization.psm1')
 if($priorArtifacts.Count -ne 8 -or $newArtifacts.Count -ne 8 -or
    @($priorArtifacts|Where-Object {$_.Name -cnotin @($newArtifacts.Name)}).Count){
  throw 'V3_RECONCILE_PRE_ARCHIVE_ARTIFACTS_HOLD'
 }
 foreach($p in $priorArtifacts){
  $next=[string]$Current.artifacts.($p.Name)
  if($p.Name -cin $repairPaths){
   if($next -ceq [string]$p.Value){throw 'V3_RECONCILE_PRE_ARCHIVE_NO_REPAIR_HOLD'}
  }elseif($next -cne [string]$p.Value){
   throw 'V3_RECONCILE_PRE_ARCHIVE_ARTIFACT_DRIFT'
  }
 }
}
Export-ModuleMember -Function Assert-V3ReconciliationPreArchiveAttemptAuthority

# Historical attempt authorization is evidence, never a renewed clock window.
# A new live CMS can finalize only the exact same release and transaction.
function Assert-V3ReconciliationContinuationAuthority(
 [byte[]]$HistoricalPayload,[byte[]]$HistoricalCms,[string]$AuthorityPin,[object]$Current) {
 Assert-V3ReleaseCms -Payload $HistoricalPayload -Cms $HistoricalCms -ReviewedAuthorityCertificateSha256 $AuthorityPin
 $old=Read-V3ReleaseJson $HistoricalPayload
 foreach($field in @('kind','scope','release_id','base_commit','release_commit','computer_name','trading_root','project_ref')){
  if([string]$old.$field -cne [string]$Current.$field){throw 'V3_RECONCILE_CONTINUATION_AUTHORITY_DRIFT'}
 }
 foreach($group in @('bindings','artifacts')){
  $left=@($old.$group.PSObject.Properties);$right=@($Current.$group.PSObject.Properties|Where-Object {$_.Name -cne 'post_archive_receipt_sha256'})
  if($left.Count -ne $right.Count){throw 'V3_RECONCILE_CONTINUATION_BINDING_DRIFT'}
  foreach($p in $left){
   if([string]$p.Value -cne [string]$Current.$group.($p.Name)){throw 'V3_RECONCILE_CONTINUATION_BINDING_DRIFT'}
  }
 }
}
Export-ModuleMember -Function Assert-V3ReconciliationContinuationAuthority

# A restarted process cannot trust a mutable local timestamp alone. The existing
# independent authority must pin the persisted continuation receipt (which in
# turn pins the pre-archive checkpoint and the original signed attempt).
function Assert-V3ReconciliationResumeReceipt([object]$Claims,[byte[]]$Receipt) {
 $pin=@($Claims.bindings.PSObject.Properties|Where-Object Name -CEQ 'post_archive_receipt_sha256')
 if($pin.Count -ne 1 -or [string]$pin[0].Value -cnotmatch '^[a-f0-9]{64}$' -or
    [string]$pin[0].Value -cne (Get-V3ReleaseSha256 $Receipt)){
  throw ('V3_RECONCILE_SPECIFIC_CONTINUATION_AUTHORITY_REQUIRED receipt_sha256='+ (Get-V3ReleaseSha256 $Receipt))
 }
}
Export-ModuleMember -Function Assert-V3ReconciliationResumeReceipt

function Confirm-V3PaperOperationCode([string]$Operation,[string]$Commit,[string]$Detail) {
 $rng=[Security.Cryptography.RandomNumberGenerator]::Create()
 try {
  $bytes=[byte[]]::new(2)
  do {
   $rng.GetBytes($bytes)
   $number=[BitConverter]::ToUInt16($bytes,0)
  } while($number -ge 60000)
 } finally {$rng.Dispose()}
 $code=($number % 10000).ToString('D4',[Globalization.CultureInfo]::InvariantCulture)
 Write-Host ('PAPER {0} / {1} / {2}' -f $Operation,$Commit,$Detail)
 $answer=Read-Host ('Vorgang einmalig bestaetigen. Vierstelligen Code {0} eingeben' -f $code)
 if($answer -cnotmatch '^[0-9]{4}$' -or $answer -cne $code){throw 'V3_ENTRY_OPERATION_CODE_MISMATCH'}
}
Export-ModuleMember -Function Confirm-V3PaperOperationCode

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
  $output=$out.GetAwaiter().GetResult();$detail=$err.GetAwaiter().GetResult()
  if($proc.ExitCode -ne 0){
   $reason='UNSPECIFIED'
   if($detail -match '(?i)certificate verify failed|certificate verification|root certificate|SSL error|TLS error'){
    $reason='TLS'
   }elseif($detail -match '(?i)password authentication failed|no password supplied|tenant or user not found'){
    $reason='AUTHENTICATION'
   }elseif($detail -cmatch '(?m)^psql:<stdin>:[0-9]+: ERROR:\s+(V3_(?:SAME_SERIES_(?:AUTHORITY_OR_INPUT|TRANSITION|RUNTIME_PIN|EPOCH|CHAIN|HISTORICAL_ANCHOR|CAS)_HOLD|SAME_SERIES_STALE_OR_UNSAFE_RUNTIME|REBIND_(?:EXPIRED|INSTALLED_DEFINITION_OR_ACL_HOLD)))\s*$'){
    $reason=$Matches[1]
   }
   throw ('V3_RELEASE_PG_FAILED_OUTCOME_UNCONFIRMED_READBACK_REQUIRED_NO_RETRY;REASON='+$reason)
  }
  return $output.Trim()
 }finally {
  if($ptr -ne [IntPtr]::Zero){[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)}
  $start.EnvironmentVariables.Remove('PGPASSWORD');$proc.Dispose()
 }
}
Export-ModuleMember -Function Invoke-V3ReleasePg

function Assert-V3OriginalInteractiveOwner {
 if($env:OS -cne 'Windows_NT' -or $env:COMPUTERNAME -cne 'MINI-PC' -or
    $env:GITHUB_ACTIONS -eq 'true' -or -not [Environment]::UserInteractive){throw 'V3_RELEASE_ORIGINAL_INTERACTIVE_MINIPC_REQUIRED'}
 $principal=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
 if(-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){
  throw 'V3_RELEASE_EXISTING_ADMIN_OPERATOR_REQUIRED'
 }
}
Export-ModuleMember -Function Assert-V3OriginalInteractiveOwner
