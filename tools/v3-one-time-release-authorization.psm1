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
 $value=$wire|ConvertFrom-Json -ErrorAction Stop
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
 $times=@{expires_at_utc=$null}
 $timeFields=@('not_before_utc','expires_at_utc')
 if($untilRevoked){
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
 if($Now -lt $times.not_before_utc -or (-not $untilRevoked -and (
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

function Read-V3ExistingCadenceOwnerComment([string]$CommentId) {
 if($env:GITHUB_ACTIONS -eq 'true' -or $env:V3_GITHUB_OFFLINE -eq '1'){throw 'V3_RELEASE_GITHUB_OFFLINE_TRANSPORT_HOLD'}
 if($env:COMPUTERNAME -ine 'MINI-PC' -or
    [Security.Principal.WindowsIdentity]::GetCurrent().User.Value -cne 'S-1-5-18' -or
    $CommentId -cnotmatch '^[1-9][0-9]{0,18}$'){throw 'V3_RELEASE_CADENCE_OWNER_SCOPE_HOLD'}
 $guard='C:\Users\ADMIN\Trading\Repos\kraken-eur-scanner\tools\minipc-github-cadence-guard.py'
 $python='C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe'
 $null=Read-V3ReleaseLocalBytes $guard 1048576
 $null=Read-V3ReleaseLocalBytes $python 16777216
 $guardLease=[IO.File]::Open($guard,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
 $pythonLease=$null
 try{
  $pythonLease=[IO.File]::Open($python,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
  $h=[Security.Cryptography.SHA256]::Create()
  try{
   $guardSha=([BitConverter]::ToString($h.ComputeHash($guardLease))).Replace('-','').ToLowerInvariant()
   $pythonSha=([BitConverter]::ToString($h.ComputeHash($pythonLease))).Replace('-','').ToLowerInvariant()
  }finally{$h.Dispose()}
  if($guardSha -cnotin @('1944e9cc3af3550383803acbe748bd9a59860106a5bca712793ce0373c0e0ae5','c52ea05f6102d90e83c187c4a2d7f8c4fd83fdcfbafa45d20a2516e5afc25814') -or
     $pythonSha -cne '72b29481593c5da37c99248c82777fbfb56217ea7809b771bc760d0a9ecb179b'){throw 'V3_RELEASE_CADENCE_SOURCE_PIN_HOLD'}
  $psi=[Diagnostics.ProcessStartInfo]::new()
  $psi.FileName=$python
  $psi.Arguments='-I -B "'+$guard+'" --read-owner-admission '+$CommentId
  $psi.WorkingDirectory=[IO.Path]::GetDirectoryName($guard)
  $psi.UseShellExecute=$false;$psi.CreateNoWindow=$true
  $psi.RedirectStandardOutput=$true;$psi.RedirectStandardError=$true
  foreach($key in @($psi.EnvironmentVariables.Keys)){
   if([string]$key -match '(?i)SECRET|TOKEN|PASSWORD|API_KEY|PRIVATE_KEY|^PG'){$psi.EnvironmentVariables.Remove([string]$key)}
  }
  $p=[Diagnostics.Process]::new();$p.StartInfo=$psi
  try{
   if(-not $p.Start()){throw 'V3_RELEASE_CADENCE_READ_START_HOLD'}
   $stdout=$p.StandardOutput.ReadToEndAsync();$stderr=$p.StandardError.ReadToEndAsync()
   if(-not $p.WaitForExit(15000)){$p.Kill();[void]$p.WaitForExit(3000);throw 'V3_RELEASE_CADENCE_READ_TIMEOUT_HOLD'}
   $p.WaitForExit();$wire=$stdout.GetAwaiter().GetResult();$err=$stderr.GetAwaiter().GetResult()
   if($p.ExitCode -ne 0 -or $wire.Length -gt 65536 -or $err.Length -ne 0){throw 'V3_RELEASE_CADENCE_READ_OUTPUT_HOLD'}
   $r=$wire|ConvertFrom-Json -ErrorAction Stop
  }finally{$p.Dispose()}
  if($r.ok -isnot [bool]){throw 'V3_RELEASE_CADENCE_READ_SCHEMA_HOLD'}
  if(-not $r.ok){
   if('failure' -cin @($r.PSObject.Properties.Name)){
    $f=$r.failure
    $expectedFailureFields=@('status','remaining','reset_epoch','retry_after_sec','web_status')
    $actualFailureFields=@($f.PSObject.Properties.Name)
    if($actualFailureFields.Count -ne 5 -or
       @($expectedFailureFields|Where-Object {$_ -cnotin $actualFailureFields}).Count -ne 0){throw 'V3_RELEASE_CADENCE_FAILURE_SCHEMA_HOLD'}
    if($f.web_status -ceq 'ProtocolError'){
     if($null -eq $f.status){throw 'V3_RELEASE_CADENCE_FAILURE_SCHEMA_HOLD'}
    }elseif($f.web_status -cin @('NameResolutionFailure','ConnectFailure','ConnectionClosed','SendFailure','Timeout')){
     if($null -ne $f.status -or $null -ne $f.remaining -or $null -ne $f.reset_epoch -or $null -ne $f.retry_after_sec){throw 'V3_RELEASE_CADENCE_FAILURE_SCHEMA_HOLD'}
    }else{throw 'V3_RELEASE_CADENCE_FAILURE_SCHEMA_HOLD'}
    # The existing Python classifier independently validates all five fields.
    [Console]::Error.WriteLine('V3_OWNER_HTTP_FAILURE_V1 '+($f|ConvertTo-Json -Compress))
    throw 'Authenticated GitHub owner HTTP read failed.'
   }
   throw 'V3_RELEASE_CADENCE_OWNER_READ_HOLD'
  }
  if([long]$r.limit -lt 1000 -or [long]$r.remaining -lt 0 -or [long]$r.remaining -gt [long]$r.limit){throw 'V3_RELEASE_CADENCE_QUOTA_HOLD'}
  return $r.original
 }finally{if($null -ne $pythonLease){$pythonLease.Dispose()};$guardLease.Dispose()}
}

function Test-V3RoutineOwnerReadTransient([string]$WebStatus,[int]$HttpStatus) {
 if($HttpStatus -ne 0){return ($HttpStatus -in @(408,500,502,503,504))}
 return ($WebStatus -cin @('NameResolutionFailure','ConnectFailure','ReceiveFailure','SendFailure','ConnectionClosed','KeepAliveFailure','Timeout','ProxyNameResolutionFailure'))
}
function Get-V3RoutineOwnerRateLimitDelay([int]$Status,[string]$Remaining,[string]$Reset,[string]$RetryAfter,[long]$NowEpoch,[int]$Budget) {
 if($Status -notin @(403,429) -or $Budget -lt 1){return -1}
 $delay=[long]0
 if($Remaining -ceq '0'){
  $epoch=[long]0
  if($Reset -cnotmatch '^[0-9]{1,12}$' -or -not [long]::TryParse($Reset,[ref]$epoch) -or $epoch -lt $NowEpoch){return -1}
  $delay=$epoch-$NowEpoch+2
 }elseif($Status -eq 403){return -1}
 if($RetryAfter){
  $retry=[long]0
  if($RetryAfter -cnotmatch '^[0-9]{1,5}$' -or -not [long]::TryParse($RetryAfter,[ref]$retry) -or $retry -lt 1){return -1}
  $delay=[Math]::Max($delay,$retry)
 }
 if($delay -lt 1 -or $delay -gt $Budget){return -1}
 return [int]$delay
}
# Quota state is transport metadata only, never cached owner/review authority.
function Get-V3RoutineOwnerHeader($Headers,[string]$Name) {
 if($null -eq $Headers){return ''}
 if($Headers -is [Net.WebHeaderCollection]){return [string]$Headers[$Name]}
 if($Headers -is [Collections.IDictionary]){
  foreach($key in $Headers.Keys){if([string]$key -ieq $Name){return [string](@($Headers[$key]) -join ',')}}
  return ''
 }
 $values=$null
 if($Headers.PSObject.Methods['TryGetValues'] -and $Headers.TryGetValues($Name,[ref]$values)){
  return [string](@($values) -join ',')
 }
 return ''
}
function Get-V3RoutineOwnerQuota($Headers,[datetimeoffset]$Now) {
 $remaining=$null;$reset=$null;$retry=$null;$n=[long]0
 if($null -ne $Headers){
  if([long]::TryParse((Get-V3RoutineOwnerHeader $Headers 'X-RateLimit-Remaining'),[ref]$n) -and $n -ge 0 -and $n -le 10000000){$remaining=$n}
  if([long]::TryParse((Get-V3RoutineOwnerHeader $Headers 'X-RateLimit-Reset'),[ref]$n) -and $n -ge 0 -and $n -le 4102444800){$reset=[datetimeoffset]::FromUnixTimeSeconds($n)}
  $raw=Get-V3RoutineOwnerHeader $Headers 'Retry-After';$date=[datetimeoffset]::MinValue
  if([long]::TryParse($raw,[ref]$n) -and $n -ge 0 -and $n -le 86400){$retry=$Now.AddSeconds($n)}
  elseif([datetimeoffset]::TryParseExact($raw,'r',[Globalization.CultureInfo]::InvariantCulture,[Globalization.DateTimeStyles]::AssumeUniversal,[ref]$date)){$retry=$date.ToUniversalTime()}
 }
 return [pscustomobject]@{remaining=$remaining;reset=$reset;retry=$retry}
}
function Wait-V3RoutineOwnerQuota([datetimeoffset]$Until,[Diagnostics.Stopwatch]$ReviewClock,[scriptblock]$QuotaWait,[Diagnostics.Stopwatch]$BudgetClock,[int]$ReadBudgetSeconds) {
 # Only unsigned preparation may pause its clock; signed/native phase budgets
 # remain elapsed wall-clock budgets. Never authorize a native replay.
 $seconds=[Math]::Ceiling(($Until-[datetimeoffset]::UtcNow).TotalSeconds)
 if($seconds -le 0){return}
 if($seconds -gt 86405){throw 'V3_ROUTINE_OWNER_READ_BUDGET_HOLD'}
 $unsigned=$null -ne $QuotaWait
 if(-not $unsigned -and $seconds -ge ($ReadBudgetSeconds-$BudgetClock.Elapsed.TotalSeconds)){throw 'V3_ROUTINE_OWNER_READ_BUDGET_HOLD'}
 $running=$unsigned -and $null -ne $ReviewClock -and $ReviewClock.IsRunning
 if($running){$ReviewClock.Stop()}
 if($unsigned){$BudgetClock.Stop()}
 try{
  if($unsigned){$null=& $QuotaWait $Until}
  Write-Verbose ('GitHub GET wartet bis '+$Until.UtcDateTime.ToString('o'))
  while($seconds -gt 0){
   Start-Sleep -Seconds ([int][Math]::Min(60,$seconds))
   $seconds=[Math]::Ceiling(($Until-[datetimeoffset]::UtcNow).TotalSeconds)
  }
 }finally{
  if($unsigned){$BudgetClock.Start()}
  if($running){$ReviewClock.Start()}
 }
}
function Invoke-V3InteractiveAuthenticatedGitHubGet([string]$Url,[int]$TimeoutSec) {
 $gh=Get-Command gh.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1
 $endpoint=$Url.Substring('https://api.github.com/'.Length)
 $psi=[Diagnostics.ProcessStartInfo]::new()
 $psi.FileName=$gh.Source
 $psi.Arguments='api --hostname github.com --method GET --include -H "Accept: application/vnd.github+json" -H "X-GitHub-Api-Version: 2022-11-28" "'+$endpoint+'"'
 $psi.UseShellExecute=$false
 $psi.CreateNoWindow=$true
 $psi.RedirectStandardOutput=$true
 $psi.RedirectStandardError=$true
 $psi.StandardOutputEncoding=[Text.UTF8Encoding]::new($false,$true)
 foreach($name in @('GH_TOKEN','GITHUB_TOKEN','GH_ENTERPRISE_TOKEN','GITHUB_ENTERPRISE_TOKEN','GH_DEBUG','GH_FORCE_TTY','CLICOLOR_FORCE','GH_CONFIG_DIR')){
  $psi.EnvironmentVariables.Remove($name)
 }
 $psi.EnvironmentVariables['GH_PROMPT_DISABLED']='1'
 $psi.EnvironmentVariables['NO_COLOR']='1'
 $p=[Diagnostics.Process]::new()
 $p.StartInfo=$psi
 try{
  if(-not $p.Start()){throw 'V3_RELEASE_GITHUB_CLI_START_HOLD'}
  $output=$p.StandardOutput.ReadToEndAsync()
  $errors=$p.StandardError.ReadToEndAsync()
  if(-not $p.WaitForExit($TimeoutSec*1000)){
   try{$p.Kill()}catch [InvalidOperationException]{}
   throw [Net.WebException]::new('V3_RELEASE_GITHUB_CLI_TIMEOUT_HOLD',[Net.WebExceptionStatus]::Timeout)
  }
  $wire=$output.GetAwaiter().GetResult()
  $null=$errors.GetAwaiter().GetResult()
  $exitCode=$p.ExitCode
 }finally{$p.Dispose()}
 $parts=$wire -split '\r?\n\r?\n',2
 if($wire.Length -gt 262144 -or $parts.Count -ne 2){throw 'V3_RELEASE_GITHUB_CLI_RESPONSE_HOLD'}
 $head=$parts[0] -split '\r?\n'
 if($head[0] -cnotmatch '^HTTP/[0-9.]+ ([1-5][0-9]{2})(?:\s|$)'){throw 'V3_RELEASE_GITHUB_CLI_STATUS_HOLD'}
 $status=[int]$Matches[1]
 $headers=@{}
 foreach($line in $head | Select-Object -Skip 1){
  if($line -match '^(X-RateLimit-Remaining|X-RateLimit-Reset|Retry-After):\s*(.+)$'){
   if($headers.ContainsKey($Matches[1])){throw 'V3_RELEASE_GITHUB_CLI_HEADER_HOLD'}
   $headers[$Matches[1]]=$Matches[2]
  }
 }
 if($status -ne 200 -or $exitCode -ne 0){
  $failure=[InvalidOperationException]::new('V3_RELEASE_GITHUB_CLI_HTTP_HOLD')
  $failure.Data['V3GitHubStatus']=$status
  $failure.Data['V3GitHubHeaders']=$headers
  $failure.Data['V3GitHubRateLimited']=$parts[1] -match '(?i)secondary rate limit|API rate limit exceeded'
  throw $failure
 }
 return [pscustomobject]@{Headers=$headers;Body=$parts[1]}
}
function Invoke-V3ReleaseGitHubRead([string]$Url,[int]$TimeoutSec=30,[Diagnostics.Stopwatch]$ReviewClock,[switch]$RetryTransient,[scriptblock]$QuotaWait,[ValidateRange(1,3600)][int]$ReadBudgetSeconds=300,[scriptblock]$OfflineTransport) {
 $offline=$env:GITHUB_ACTIONS -eq 'true' -or $env:V3_GITHUB_OFFLINE -eq '1'
 if($offline -and $null -eq $OfflineTransport){throw 'V3_RELEASE_GITHUB_OFFLINE_TRANSPORT_HOLD'}
 if(-not $offline -and $null -ne $OfflineTransport){throw 'V3_RELEASE_GITHUB_TEST_TRANSPORT_OUTSIDE_OFFLINE_HOLD'}
 if($Url -cnotmatch '^https://api\.github\.com/repos/hoffmannherdecke/kraken-eur-scanner/issues/comments/[1-9][0-9]{0,18}$'){throw 'V3_RELEASE_GITHUB_READ_URL_HOLD'}
 $budgetClock=[Diagnostics.Stopwatch]::StartNew()
 for($attempt=0;$attempt -lt 4;$attempt++){
  $quotaVar=Get-Variable -Name V3RoutineOwnerReadQuota -Scope Global -ErrorAction SilentlyContinue
  if($null -ne $quotaVar -and $null -ne $quotaVar.Value){
   $quota=$quotaVar.Value;$now=[datetimeoffset]::UtcNow
   if($null -ne $quota.reset -and $quota.reset -gt $now -and
      $quota.remaining -eq 0){
    Wait-V3RoutineOwnerQuota ($quota.reset.AddSeconds(2)) $ReviewClock $QuotaWait $budgetClock $ReadBudgetSeconds
   }
   if($null -ne $quota.retry -and $quota.retry -gt [datetimeoffset]::UtcNow){
    Wait-V3RoutineOwnerQuota ($quota.retry.AddSeconds(2)) $ReviewClock $QuotaWait $budgetClock $ReadBudgetSeconds
   }
  }
  $remaining=[int][Math]::Floor($ReadBudgetSeconds-$budgetClock.Elapsed.TotalSeconds)
  if($remaining -lt 1){throw 'V3_ROUTINE_OWNER_READ_BUDGET_HOLD'}
  try{
   $request=@{UseBasicParsing=$true;Uri=$Url;Method='Get';TimeoutSec=[Math]::Min($TimeoutSec,$remaining);
    MaximumRedirection=0;Headers=@{Accept='application/vnd.github+json';'X-GitHub-Api-Version'='2022-11-28'};ErrorAction='Stop'}
   if(-not $offline){
    if($env:OS -cne 'Windows_NT' -or -not [Environment]::UserInteractive){throw 'V3_RELEASE_GITHUB_INTERACTIVE_WINDOWS_REQUIRED'}
    $response=Invoke-V3InteractiveAuthenticatedGitHubGet $Url $request.TimeoutSec
    $wire=$response.Body
   }else{
    $response=& $OfflineTransport $request
    $wire=[Text.UTF8Encoding]::new($false,$true).GetString($response.RawContentStream.ToArray())
   }
   $global:V3RoutineOwnerReadQuota=Get-V3RoutineOwnerQuota $response.Headers ([datetimeoffset]::UtcNow)
   return ($wire|ConvertFrom-Json -ErrorAction Stop)
  }catch{
   $e=$_.Exception;$status=0;$headers=$null;$webStatus='OTHER'
   if($e.Data.Contains('V3GitHubStatus')){
    $status=[int]$e.Data['V3GitHubStatus'];$headers=$e.Data['V3GitHubHeaders'];$webStatus='ProtocolError'
   }elseif($e -is [Net.WebException]){
    $webStatus=[string]$e.Status
    if($null -ne $e.Response){$status=[int]$e.Response.StatusCode;$headers=$e.Response.Headers}
   }elseif($e.GetType().FullName -ceq 'Microsoft.PowerShell.Commands.HttpResponseException' -and $null -ne $e.Response){
    $status=[int]$e.Response.StatusCode;$headers=$e.Response.Headers
   }else{throw}
   $now=[datetimeoffset]::UtcNow;$quota=Get-V3RoutineOwnerQuota $headers $now
   $details=if($null -ne $_.ErrorDetails){[string]$_.ErrorDetails.Message}else{''}
   $rateLimited=$status -eq 429 -or ($status -eq 403 -and
     ($quota.remaining -eq 0 -or $details -match '(?i)secondary rate limit|API rate limit exceeded' -or $e.Data['V3GitHubRateLimited'] -eq $true))
   if($rateLimited){
    # PR839's stricter finite budget remains mandatory outside unsigned preparation.
    if($null -eq $QuotaWait){
     $remaining=[int][Math]::Floor($ReadBudgetSeconds-$budgetClock.Elapsed.TotalSeconds)
     $rawRetry=Get-V3RoutineOwnerHeader $headers 'Retry-After'
     if($null -ne $quota.retry -and $rawRetry -notmatch '^\d+$'){
      $rawRetry=[string][long][Math]::Ceiling(($quota.retry-$now).TotalSeconds)
     }
     $bounded=Get-V3RoutineOwnerRateLimitDelay $status (Get-V3RoutineOwnerHeader $headers 'X-RateLimit-Remaining') (Get-V3RoutineOwnerHeader $headers 'X-RateLimit-Reset') $rawRetry ($now.ToUnixTimeSeconds()) ($remaining-1)
     if($bounded -lt 1 -or $attempt -ge 3){throw}
     $until=$now.AddSeconds([Math]::Max($bounded,@(5,15,30)[$attempt]))
     $quota.retry=$until;$global:V3RoutineOwnerReadQuota=$quota
     Wait-V3RoutineOwnerQuota $until $ReviewClock $QuotaWait $budgetClock $ReadBudgetSeconds
     continue
    }
    $until=$now;$hint=$false
    if($null -ne $quota.retry -and $quota.retry -gt $now){$until=$quota.retry;$hint=$true}
    if(($quota.remaining -eq 0 -or ($status -eq 429 -and $null -eq $quota.remaining)) -and $null -ne $quota.reset -and $quota.reset -gt $now){
     if($quota.reset -gt $until){$until=$quota.reset};$hint=$true
    }
    if(-not $hint){$until=$now.AddSeconds([Math]::Min(900,60*[Math]::Pow(2,$attempt)))}
    $quota.retry=$until;$global:V3RoutineOwnerReadQuota=$quota
    if($attempt -ge 3){throw}
    Wait-V3RoutineOwnerQuota ($until.AddSeconds(2)) $ReviewClock $QuotaWait $budgetClock $ReadBudgetSeconds
    continue
   }
   if(-not $RetryTransient -or $attempt -ge 3 -or -not (Test-V3RoutineOwnerReadTransient $webStatus $status)){throw}
   $delay=@(5,15,30)[$attempt]
   if($delay -ge ($ReadBudgetSeconds-$budgetClock.Elapsed.TotalSeconds)){throw}
   Start-Sleep -Seconds $delay
  }
 }
 throw 'V3_ROUTINE_OWNER_READ_RETRY_EXHAUSTED'
}
Export-ModuleMember -Function Invoke-V3ReleaseGitHubRead

# Same fixed owner/issue lookup and existing diagnostic transport for both formats.
function Read-V3ReleaseOriginalOwnerDecision([string]$OriginalUrl,[switch]$UseExistingCadenceRead,[scriptblock]$QuotaWait,[scriptblock]$OfflineTransport) {
 if($OriginalUrl -cnotmatch '^https://github\.com/hoffmannherdecke/kraken-eur-scanner/issues/99#issuecomment-[1-9][0-9]{0,18}$'){throw 'V3_RELEASE_ORIGINAL_OWNER_URL_HOLD'}
 # A file digest and a local accepted=true flag are NOT original authority.
 # Re-read the existing #99 decision itself from GitHub over authenticated
 # HTTPS. No redirects, arbitrary URL, token, secondary owner or new service.
 $id=([regex]::Match($OriginalUrl,'issuecomment-([0-9]+)$')).Groups[1].Value
 $url='https://api.github.com/repos/hoffmannherdecke/kraken-eur-scanner/issues/comments/'+$id
 if($UseExistingCadenceRead){
  # Only the existing credential owner's fixed GET mode. No fallback to
  # anonymous or a cached admission, and no secret in V3's process or output.
  $original=Read-V3ExistingCadenceOwnerComment $id
 }else{
 try{
 $original=Invoke-V3ReleaseGitHubRead -Url $url -TimeoutSec 10 -QuotaWait $QuotaWait -OfflineTransport $OfflineTransport
 }catch{
  $ownerError=$_
  try{
   $row=[ordered]@{status=$null;remaining=$null;reset_epoch=$null;retry_after_sec=$null;web_status='OTHER'}
   $e=$ownerError.Exception
   for($i=0;$i -lt 8 -and $null -ne $e;$i++){
    if($e -is [System.Net.WebException]){
     $row.web_status=[string]$e.Status
     if($e.Response -is [System.Net.HttpWebResponse]){
      $row.status=[int]$e.Response.StatusCode
      foreach($pair in @(
       @{header='X-RateLimit-Remaining';key='remaining';max=10000000}
       @{header='X-RateLimit-Reset';key='reset_epoch';max=4102444800}
       @{header='Retry-After';key='retry_after_sec';max=86400}
      )){
       $raw=[string]$e.Response.Headers[[string]$pair.header]
       $num=[long]0
       if($raw -cmatch '^\d{1,12}$' -and [long]::TryParse($raw,[ref]$num) -and $num -ge 0 -and $num -le $pair.max){$row[[string]$pair.key]=$num}
      }
     }
     break
    }
    # Only the existing read-only GET catch can emit this marker. A typed
    # TLS/certificate failure is never a temporary network retry signal.
    if($e -is [System.Security.Authentication.AuthenticationException] -or
       $e -is [System.Security.Cryptography.CryptographicException]){break}
    if($null -eq $e.InnerException){
     if($e -is [System.TimeoutException]){$row.web_status='Timeout';break}
     if($e -is [System.Net.Sockets.SocketException]){
      switch -CaseSensitive ([string]$e.SocketErrorCode){
       'HostNotFound'{$row.web_status='NameResolutionFailure'}
       'TryAgain'{$row.web_status='NameResolutionFailure'}
       'ConnectionRefused'{$row.web_status='ConnectFailure'}
       'NetworkDown'{$row.web_status='ConnectFailure'}
       'NetworkUnreachable'{$row.web_status='ConnectFailure'}
       'HostUnreachable'{$row.web_status='ConnectFailure'}
       'ConnectionReset'{$row.web_status='ConnectionClosed'}
       'ConnectionAborted'{$row.web_status='ConnectionClosed'}
       'TimedOut'{$row.web_status='Timeout'}
      }
      break
     }
    }
    $e=$e.InnerException
   }
   [Console]::Error.WriteLine('V3_OWNER_HTTP_FAILURE_V1 '+($row|ConvertTo-Json -Compress))
  }catch{}
  throw
 }
 }
 if([string]$original.id -cne $id -or [string]$original.user.login -cne 'hoffmannherdecke' -or
    [string]$original.user.id -cne '331995561' -or
    [string]$original.issue_url -cne 'https://api.github.com/repos/hoffmannherdecke/kraken-eur-scanner/issues/99'){
  throw 'V3_RELEASE_ORIGINAL_OWNER_IDENTITY_HOLD'
 }
 return Read-V3ReleaseJson ([Text.Encoding]::UTF8.GetBytes([string]$original.body))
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
function Get-V3PaperRoutineSignerDecision([string]$Certificate) {
 if($Certificate -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_RELEASE_ROUTINE_SIGNER_PIN_HOLD'}
 return [ordered]@{kind='V3_PAPER_ROUTINE_SIGNER_ADMISSION_V1';certificate_sha256=$Certificate;
  scope='V3_PAPER_SAME_SERIES_SIGNING_ONLY';authorized=$true;expires_at_utc=$null;
  paper_only=$true;real_money_actions=$false}
}
function Assert-V3PaperRoutineSignerAdmission([string]$Url,[string]$Certificate,[scriptblock]$QuotaWait,[scriptblock]$OfflineTransport) {
 $decision=Read-V3ReleaseOriginalOwnerDecision $Url -QuotaWait $QuotaWait -OfflineTransport $OfflineTransport
 Assert-V3ReleaseExactAdmissionFields $decision (Get-V3PaperRoutineSignerDecision $Certificate)
}
# Flat package-specific owner decision. The independent durable signer
# admission is not a package approval; the owner must still approve these
# exact bytes and the new CMS must bind the actual later prepared receipt.
function Get-V3PaperRoutinePackageDecision($Admission,[string]$ReleaseCommit) {
 $fields=@('kind','release_commit','certificate_sha256','signer_admission_url','release_id','series_id',
  'precommit_plan_sha256','transition_sha256','release_packet_sha256','manifest_sha256','bundle_sha256',
  'strategy_sha256','previous_maintenance_receipt_sha256','runtime_scope','expires_at_utc',
  'existing_maintenance_continuity_accepted','paper_only','real_money_actions')
 $actual=@($Admission.PSObject.Properties.Name)
 if($actual.Count -ne ($fields.Count+1) -or @($actual|Where-Object {$_ -cnotin ($fields+@('original_approval_url'))}).Count -or
    [string]$Admission.kind -cne 'V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2' -or
    [string]$Admission.release_commit -cne $ReleaseCommit -or $ReleaseCommit -cnotmatch '^[a-f0-9]{40}$' -or
    [string]$Admission.release_id -cnotmatch '^V3-ONETIME-[a-f0-9]{32}$' -or
    [string]$Admission.series_id -cnotmatch '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$' -or
    [string]$Admission.runtime_scope -cne 'V3_PAPER_RUNTIME_UNTIL_REVOKED' -or
    $null -ne $Admission.expires_at_utc -or
    $Admission.existing_maintenance_continuity_accepted -isnot [bool] -or -not $Admission.existing_maintenance_continuity_accepted -or
    $Admission.paper_only -isnot [bool] -or -not $Admission.paper_only -or
    $Admission.real_money_actions -isnot [bool] -or $Admission.real_money_actions){
  throw 'V3_RELEASE_ROUTINE_PACKAGE_ADMISSION_HOLD'
 }
 foreach($key in @('certificate_sha256','precommit_plan_sha256','transition_sha256','release_packet_sha256',
                  'manifest_sha256','bundle_sha256','strategy_sha256','previous_maintenance_receipt_sha256')){
  if($Admission.$key -isnot [string] -or [string]$Admission.$key -cnotmatch '^[a-f0-9]{64}$'){throw 'V3_RELEASE_ROUTINE_PACKAGE_HASH_HOLD'}
 }
 foreach($key in @('signer_admission_url','original_approval_url')){
  if($Admission.$key -isnot [string] -or [string]$Admission.$key -cnotmatch '^https://github\.com/hoffmannherdecke/kraken-eur-scanner/issues/99#issuecomment-[1-9][0-9]{0,18}$'){
   throw 'V3_RELEASE_ROUTINE_PACKAGE_REFERENCE_HOLD'
  }
 }
 if($Admission.signer_admission_url -ceq $Admission.original_approval_url){throw 'V3_RELEASE_ROUTINE_SEPARATE_OWNER_DECISIONS_HOLD'}
 $out=[ordered]@{}
 foreach($field in $fields){$out[$field]=$Admission.$field}
 return $out
}
# Called only after mathematical CMS, artifact, scope and release verification.
# Legacy records retain their original semantics. New grants are never valid
# for Cloud DDL, initial activation, generic restore, or other authority scopes.
function Assert-V3PaperRoutineAdmissionCmsBinding($Admission,$Auth) {
 if([string]$Admission.kind -cne 'V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2'){return}
 $a=$Auth.claims;$b=$a.bindings
 if([string]$a.release_id -cne [string]$Admission.release_id -or [string]$a.release_commit -cne [string]$Admission.release_commit){
  throw 'V3_RELEASE_ROUTINE_CMS_PACKAGE_HOLD'
 }
 if([string]$a.scope -cin @('V3_PAPER_SAME_SERIES_STOP','V3_PAPER_SAME_SERIES_REBIND')){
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
  if([string]$s.approved_six_proof_release_packet_sha256 -cne [string]$Admission.release_packet_sha256 -or
     [string]$x.independent_decision_reference -cne [string]$Admission.original_approval_url -or
     [string]$x.successor_series_id -cne [string]$Admission.series_id -or
     [string]$x.repo_sha -cne [string]$Admission.release_commit -or
     [string]$x.code_fingerprint_sha256 -cne [string]$Admission.bundle_sha256 -or
     [string]$x.strategy_fingerprint_sha256 -cne [string]$Admission.strategy_sha256){
   throw 'V3_RELEASE_ROUTINE_CMS_START_AUTHORITY_HOLD'
  }
 }
}
function Assert-V3ReleaseAuthorityAdmission([byte[]]$Bytes,[string]$ExpectedSha256,[string]$ReleaseCommit,[switch]$UseExistingCadenceRead,[switch]$AllowPaperRoutineAdmission,[scriptblock]$QuotaWait,[scriptblock]$OfflineTransport) {
 if($ExpectedSha256 -cnotmatch '^[a-f0-9]{64}$' -or
    (Get-V3ReleaseSha256 $Bytes) -cne $ExpectedSha256){throw 'V3_RELEASE_INDEPENDENT_ADMISSION_HASH_HOLD'}
 $a=Read-V3ReleaseJson $Bytes
 if([string]$a.kind -ceq 'V3_PAPER_ROUTINE_PACKAGE_ADMISSION_V2'){
  if(-not $AllowPaperRoutineAdmission){throw 'V3_RELEASE_ROUTINE_ADMISSION_SCOPE_HOLD'}
  $expected=Get-V3PaperRoutinePackageDecision $a $ReleaseCommit
  # The running, separately released runtime checks its own revocable package
  # decision via the existing cadence, not a second GET on every worker cycle.
  # Fresh signing/installation checks the currently authorized signer as well.
  if(-not $UseExistingCadenceRead){
   Assert-V3PaperRoutineSignerAdmission $a.signer_admission_url $a.certificate_sha256 -QuotaWait $QuotaWait -OfflineTransport $OfflineTransport
  }
  $decision=Read-V3ReleaseOriginalOwnerDecision $a.original_approval_url -UseExistingCadenceRead:$UseExistingCadenceRead -QuotaWait $QuotaWait -OfflineTransport $OfflineTransport
  Assert-V3ReleaseExactAdmissionFields $decision $expected
  return [string]$a.certificate_sha256
 }
 $fields=@('kind','certificate_sha256','release_commit','independent_key_custody_accepted','original_approval_url')
 if(@($a.PSObject.Properties).Count -ne $fields.Count -or
    @($a.PSObject.Properties.Name|Where-Object {$_ -cnotin $fields}).Count -or
    [string]$a.kind -cne 'V3_INDEPENDENT_RELEASE_AUTHORITY_ADMISSION_V1' -or
    [string]$a.certificate_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
    $ReleaseCommit -cnotmatch '^[a-f0-9]{40}$' -or [string]$a.release_commit -cne $ReleaseCommit -or
    $a.independent_key_custody_accepted -isnot [bool] -or $a.independent_key_custody_accepted -ne $true -or
    [string]$a.original_approval_url -cnotmatch '^https://github\.com/hoffmannherdecke/kraken-eur-scanner/issues/99#issuecomment-[0-9]+$'){
  throw 'V3_RELEASE_INDEPENDENT_AUTHORITY_NOT_ADMITTED'
 }
 $decision=Read-V3ReleaseOriginalOwnerDecision ([string]$a.original_approval_url) -UseExistingCadenceRead:$UseExistingCadenceRead -QuotaWait $QuotaWait -OfflineTransport $OfflineTransport
 $decisionFields=@('kind','release_commit','certificate_sha256','independent_key_custody_accepted')
 if(@($decision.PSObject.Properties).Count -ne $decisionFields.Count -or
    @($decision.PSObject.Properties.Name|Where-Object {$_ -cnotin $decisionFields}).Count -or
    [string]$decision.kind -cne 'V3_INDEPENDENT_RELEASE_AUTHORITY_ADMISSION_V1' -or
    [string]$decision.release_commit -cne $ReleaseCommit -or
    [string]$decision.certificate_sha256 -cne [string]$a.certificate_sha256 -or
    $decision.independent_key_custody_accepted -isnot [bool] -or
    $decision.independent_key_custody_accepted -ne $true){throw 'V3_RELEASE_ORIGINAL_OWNER_ADMISSION_NOT_MATCHED'}
 # ExpectedSha256 is a separate trust input from the reviewed execution
 # instruction. This code never creates/posts the independent owner decision.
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

Export-ModuleMember -Function Get-V3ReleaseSha256,Read-V3ReleaseJson,Assert-V3ReleaseCms,Assert-V3OneTimeReleaseAuthorization,Read-V3ReleaseLocalBytes,Get-V3OneTimeReleaseArtifactInventory,Assert-V3ReleaseAuthorityAdmission,Open-V3ReleasePackageReadLease,Get-V3PaperRoutineSignerDecision,Assert-V3PaperRoutineSignerAdmission,Get-V3PaperRoutinePackageDecision,Assert-V3ReleaseExactAdmissionFields,Assert-V3PaperRoutineAdmissionCmsBinding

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
