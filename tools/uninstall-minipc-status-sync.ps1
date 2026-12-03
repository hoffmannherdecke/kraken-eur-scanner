param([string]$TradingRoot = (Join-Path $env:USERPROFILE "Trading"))
$ErrorActionPreference = "Stop"
$taskName = "CryptoMiniPC-StatusSync"
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task) {
  Import-Module (Join-Path $PSScriptRoot 'v3-one-time-release-authorization.psm1') -ErrorAction Stop
  Confirm-V3PaperOperationCode 'UninstallStatusSync' '' $taskName
  try { Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue } catch {}
  Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
  Write-Host ("Removed scheduled task " + $taskName)
} else {
  Write-Host ($taskName + " is not installed.")
}
Write-Host "Local status heartbeat and remote last-known status were intentionally retained."
