param(
  [string]$TradingRoot = (Join-Path $env:USERPROFILE "Trading"),
  [switch]$BackupScheduleOnly
)

$ErrorActionPreference = "Stop"

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  throw "Bitte dieses Installationsskript einmal in einer als Administrator gestarteten PowerShell ausführen."
}

$repo = Join-Path $TradingRoot "Repos\kraken-eur-scanner"
$watchdog = Join-Path $repo "tools\minipc-watchdog.ps1"
$cleanup = Join-Path $repo "tools\minipc-log-cleanup.ps1"
$backup = Join-Path $repo "tools\minipc-backup.ps1"
$restoreSmoke = Join-Path $repo "tools\minipc-restore-smoke.ps1"

# Update only the existing Backup task, NEVER run the baseline seed backup.
# Retain its exact action/principal; use the next existing future 03:00 boundary.
function New-BackupScheduleTrigger {
  param([datetime]$ExistingNextRun = [datetime]::MinValue)
  $at = (Get-Date).Date.AddHours(3)
  if ($at -le (Get-Date)) { $at = $at.AddDays(1) }
  if ($ExistingNextRun -gt (Get-Date) -and $ExistingNextRun.TimeOfDay -eq [TimeSpan]::FromHours(3)) { $at = $ExistingNextRun }
  New-ScheduledTaskTrigger -Daily -DaysInterval 3 -At $at
}

if ($BackupScheduleOnly) {
  if (-not (Test-Path -LiteralPath $backup -PathType Leaf)) { throw 'BACKUP_SCHEDULE_BINDING_HOLD' }
  $task = Get-ScheduledTask -TaskName 'CryptoMiniPC-Backup' -TaskPath '\' -ErrorAction Stop
  if (@($task).Count -ne 1 -or [string]$task.State -ne 'Ready') { throw 'BACKUP_SCHEDULE_TASK_NOT_READY' }
  $actions = @($task.Actions)
  $expectedExe = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
  $escaped = [regex]::Escape($backup)
  $fileBinding = '(?i)(?:^|\s)-File\s+(?:"' + $escaped + '"|' + $escaped + ')(?=\s|$)'
  if ($actions.Count -ne 1 -or $actions[0].Execute -ine $expectedExe -or $actions[0].Arguments -notmatch $fileBinding -or
      $actions[0].Arguments -match '(?i)(?:^|\s)-RetentionDays(?:\s|:|$)') { throw 'BACKUP_SCHEDULE_ACTION_HOLD' }
  $userId = [string]$task.Principal.UserId
  $sid = if ($userId -eq 'S-1-5-18') { $userId } else { ([Security.Principal.NTAccount]$userId).Translate([Security.Principal.SecurityIdentifier]).Value }
  if ($sid -ne 'S-1-5-18') { throw 'BACKUP_SCHEDULE_PRINCIPAL_HOLD' }
  $before = Get-ScheduledTaskInfo -TaskName $task.TaskName -TaskPath $task.TaskPath
  $trigger = New-BackupScheduleTrigger -ExistingNextRun $before.NextRunTime
  $settings = $task.Settings
  $settings.ExecutionTimeLimit = 'PT4H'
  $settings.StartWhenAvailable = $false
  $settings.MultipleInstances = 2 # IgnoreNew
  $settings.RestartCount = 0
  Set-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath -Trigger $trigger -Settings $settings | Out-Null
  $updated = Get-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath
  $after = Get-ScheduledTaskInfo -TaskName $task.TaskName -TaskPath $task.TaskPath
  if (@($updated.Triggers).Count -ne 1 -or $updated.Triggers[0].DaysInterval -ne 3 -or
      $updated.Settings.ExecutionTimeLimit -ne 'PT4H' -or $updated.Settings.StartWhenAvailable -or
      $updated.Settings.RestartCount -ne 0 -or [int]$updated.Settings.MultipleInstances -ne 2 -or
      $after.LastRunTime -ne $before.LastRunTime -or $after.NextRunTime -le (Get-Date) -or
      $after.NextRunTime.TimeOfDay -ne [TimeSpan]::FromHours(3) -or
      $updated.Actions[0].Execute -ine $actions[0].Execute -or $updated.Actions[0].Arguments -cne $actions[0].Arguments -or
      [string]$updated.Principal.UserId -ne $userId) { throw 'BACKUP_SCHEDULE_READBACK_HOLD' }
  [pscustomobject]@{Status='BACKUP_SCHEDULE_UPDATED_NO_START'; NextRun=$after.NextRunTime; LastRun=$after.LastRunTime; DaysInterval=3; ExecutionTimeLimit='PT4H'; StartWhenAvailable=$false} | ConvertTo-Json -Compress
  return
}

foreach ($p in @($watchdog,$cleanup,$backup,$restoreSmoke)) {
  if (-not (Test-Path $p)) { throw "Fehlende Datei: $p" }
}
foreach ($d in @("Runtime","State","Logs","Temp","Archive","Backup","Secrets","Repos")) {
  New-Item -ItemType Directory -Force -Path (Join-Path $TradingRoot $d) | Out-Null
}

$ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$healthArgs = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$watchdog`" -TradingRoot `"$TradingRoot`""
$cleanupArgs = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$cleanup`" -TradingRoot `"$TradingRoot`""
$backupArgs = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$backup`" -TradingRoot `"$TradingRoot`""

$healthAction = New-ScheduledTaskAction -Execute $ps -Argument $healthArgs
$healthTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$healthStartup = New-ScheduledTaskTrigger -AtStartup
$healthSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 3)
Register-ScheduledTask -TaskName "CryptoMiniPC-Health" -Action $healthAction -Trigger @($healthTrigger,$healthStartup) -Settings $healthSettings -User "SYSTEM" -RunLevel Highest -Force | Out-Null

$cleanupAction = New-ScheduledTaskAction -Execute $ps -Argument $cleanupArgs
$cleanupTrigger = New-ScheduledTaskTrigger -Daily -At "04:20"
$cleanupSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName "CryptoMiniPC-LogCleanup" -Action $cleanupAction -Trigger $cleanupTrigger -Settings $cleanupSettings -User "SYSTEM" -RunLevel Highest -Force | Out-Null

$backupAction = New-ScheduledTaskAction -Execute $ps -Argument $backupArgs
$backupTrigger = New-BackupScheduleTrigger
$backupSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4)
Register-ScheduledTask -TaskName "CryptoMiniPC-Backup" -Action $backupAction -Trigger $backupTrigger -Settings $backupSettings -User "SYSTEM" -RunLevel Highest -Force | Out-Null

# Seed one backup and prove that it can be expanded without touching live State.
& $ps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $backup -TradingRoot $TradingRoot
if ($LASTEXITCODE -ne 0) { throw "Immediate backup failed with exit code $LASTEXITCODE" }
& $ps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $restoreSmoke -TradingRoot $TradingRoot
if ($LASTEXITCODE -ne 0) { throw "Restore smoke failed with exit code $LASTEXITCODE" }

# Run one health check immediately in a child PowerShell so its exit code cannot terminate this installer.
& $ps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $watchdog -TradingRoot $TradingRoot
$exit = $LASTEXITCODE

Write-Host ""
Write-Host "Installiert:"
Write-Host "  CryptoMiniPC-Health      -> jede Minute + bei Systemstart"
Write-Host "  CryptoMiniPC-LogCleanup  -> täglich 04:20"
Write-Host "  CryptoMiniPC-Backup      -> alle drei Tage 03:00"
Write-Host "Health state: $(Join-Path $TradingRoot 'State\minipc-health.json')"
Write-Host "Health log:   $(Join-Path $TradingRoot 'Logs\minipc-watchdog.log')"
Write-Host "Immediate health exit code: $exit"
