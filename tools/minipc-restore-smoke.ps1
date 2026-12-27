param(
  [string]$TradingRoot = (Join-Path $env:USERPROFILE "Trading"),
  [string]$PythonExe = ''
)

$ErrorActionPreference = "Stop"
$backupDir = Join-Path $TradingRoot "Backup"
# Use only a content-verified archive with its original dual-copy receipt.
# The smoke remains an explicitly invoked restore-to-temp, never live State.
if (-not $PythonExe) { $PythonExe = Join-Path $TradingRoot 'Runtime\kraken-eur-scanner-venv\Scripts\python.exe' }
if (-not [IO.Path]::IsPathRooted($PythonExe) -or -not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) { throw 'BACKUP_PYTHON_BINDING_HOLD' }
$helper = Join-Path $PSScriptRoot 'minipc-backup.py'
$mirror = 'D:\V3-Shadow-Archive-Automatic\State-Backups'
# A lost Mistral drive must not prohibit restoring from a good local copy.
$restoreArgs = @('--backup', $backupDir, '--verify-latest-for-restore')
$volume = Get-Volume -DriveLetter D -ErrorAction SilentlyContinue
if ($volume -and $volume.FileSystemLabel -eq 'MISTRAL_450') { $restoreArgs += @('--mirror', $mirror) }
$selected = & $PythonExe -u $helper @restoreArgs
if ($LASTEXITCODE -ne 0 -or @($selected).Count -ne 1) { throw 'BACKUP_NO_VERIFIED_RESTORE_SOURCE' }
$latest = Get-Item -LiteralPath ([string]$selected) -ErrorAction Stop

$testDir = Join-Path $env:TEMP ("minipc-restore-smoke-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $testDir | Out-Null
try {
  Expand-Archive -LiteralPath $latest.FullName -DestinationPath $testDir -Force
  $manifestPath = Join-Path $testDir "manifest.json"
  if (-not (Test-Path $manifestPath)) { throw "manifest.json missing from backup" }
  $manifest = Get-Content $manifestPath -Raw | ConvertFrom-Json
  if ($manifest.kind -ne "MINIPC_STATE_BACKUP_V1") { throw "unexpected backup manifest kind" }
  $statePath = Join-Path $testDir "State"
  if (-not (Test-Path $statePath)) { throw "State folder missing from backup" }

  $restored = @(Get-ChildItem $statePath -File -Recurse -ErrorAction SilentlyContinue).Count
  if ($restored -ne [int]$manifest.file_count) {
    throw "restore file count mismatch: restored=$restored manifest=$($manifest.file_count)"
  }

  [ordered]@{
    kind = "MINIPC_RESTORE_SMOKE_V1"
    backup = $latest.FullName
    backup_age_hours = [math]::Round(((Get-Date) - $latest.LastWriteTime).TotalHours,2)
    manifest_file_count = [int]$manifest.file_count
    restored_file_count = $restored
    result = "PASS"
    live_state_modified = $false
  } | ConvertTo-Json -Depth 4
} finally {
  Remove-Item -LiteralPath $testDir -Recurse -Force -ErrorAction SilentlyContinue
}
