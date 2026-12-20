param(
  [string]$TradingRoot = '',
  [ValidateRange(2,36500)][int]$RetentionDays = 14,
  [string]$PythonExe = ''
)
$ErrorActionPreference = 'Stop'
# The unchanged task runs as SYSTEM; never derive TradingRoot from its user profile.
if (-not $TradingRoot) {
  # Task action: <Trading>\Repos\kraken-eur-scanner\tools\minipc-backup.ps1.
  # Resolve tools\..\..\.. directly to <Trading>, independently of CWD and SYSTEM profile.
  $TradingRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..'))
}
$state = Join-Path $TradingRoot 'State'
$backup = Join-Path $TradingRoot 'Backup'
$helper = Join-Path $PSScriptRoot 'minipc-backup.py'
foreach ($path in @($state,$backup,$helper)) {
  if (-not (Test-Path -LiteralPath $path)) { throw "BACKUP_BINDING_HOLD: $path" }
}
# Reuse the same already installed SYSTEM interpreter as StatusSync/watchdog.
if (-not $PythonExe) {
  $PythonExe = Join-Path $TradingRoot 'Runtime\kraken-eur-scanner-venv\Scripts\python.exe'
}
if (-not $PythonExe -or -not [IO.Path]::IsPathRooted($PythonExe) -or -not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) {
  throw 'BACKUP_PYTHON_BINDING_HOLD'
}
$volume = Get-Volume -DriveLetter D -ErrorAction Stop
if ($volume.FileSystemLabel -ne 'MISTRAL_450') { throw 'BACKUP_MISTRAL_VOLUME_HOLD' }
$archiveRoot = 'D:\V3-Shadow-Archive-Automatic'
if (-not (Test-Path -LiteralPath $archiveRoot -PathType Container)) { throw 'BACKUP_MISTRAL_ARCHIVE_ROOT_HOLD' }
$mirror = Join-Path $archiveRoot 'State-Backups'
New-Item -ItemType Directory -Force -Path $mirror | Out-Null
& $PythonExe -u $helper --state $state --backup $backup --mirror $mirror --retention-days $RetentionDays
if ($LASTEXITCODE -ne 0) { exit 1 }
exit 0
