# ============================================================
# install_task.ps1
# Registers ONE Windows Scheduled Task:
#
#   BackupDaemon_Startup — runs at user login, drains any jobs
#                          that were queued at last shutdown
#                          because the share was unreachable.
#
# The shutdown backup is handled by the Windows Service (service.py),
# NOT by a scheduled task. Install the service separately:
#
#   python service.py install
#   python service.py start
#
# Run once:   powershell -ExecutionPolicy Bypass -File install_task.ps1
# Uninstall:  powershell -ExecutionPolicy Bypass -File install_task.ps1 -Uninstall
# ============================================================

param([switch]$Uninstall)

$ErrorActionPreference = "Stop"
$ScriptDir    = Split-Path -Parent $MyInvocation.MyCommand.Path
$DaemonScript = Join-Path $ScriptDir "daemon.py"

$PythonW = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (!$PythonW) {
    Write-Warning "pythonw.exe not found in PATH — falling back to standard python.exe."
     $PythonW = (Get-Command python.exe).Source 
}

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName "BackupDaemon_Startup" -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed: BackupDaemon_Startup" -ForegroundColor Yellow
    exit 0
}

$settings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 5) `
    -MultipleInstances IgnoreNew

$action  = New-ScheduledTaskAction `
    -Execute $PythonW `
    -Argument "`"$DaemonScript`" --startup" `
    -WorkingDirectory $ScriptDir

$trigger = New-ScheduledTaskTrigger -AtLogOn

Register-ScheduledTask `
    -TaskName "BackupDaemon_Startup" `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -RunLevel Highest `
    -Force | Out-Null

Write-Host "Registered: BackupDaemon_Startup (at login)" -ForegroundColor Green
Write-Host ""
Write-Host "Don't forget to install and start the service for shutdown backups:" -ForegroundColor Cyan
Write-Host "  python service.py install" -ForegroundColor White
Write-Host "  python service.py start" -ForegroundColor White