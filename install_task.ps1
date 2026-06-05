# ============================================================
# install_task.ps1
# Registers ONE Windows Scheduled Task: BackupDaemon_Startup
# ============================================================

param([switch]$Uninstall)

$ErrorActionPreference = 'Stop'
$ScriptDir    = Split-Path -Parent $MyInvocation.MyCommand.Path
$DaemonScript = Join-Path $ScriptDir 'daemon.py'

$PythonW = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (!$PythonW) {
    Write-Warning 'pythonw.exe not found in PATH — falling back to standard python.exe.'
    $PythonW = (Get-Command python.exe).Source 
}

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName BackupDaemon_Startup -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host 'Removed: BackupDaemon_Startup' -ForegroundColor Yellow
    exit 0
}

$settings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 5) `
    -MultipleInstances IgnoreNew

# Fix: Using pure single quotes with a subexpression string join
$action  = New-ScheduledTaskAction `
    -Execute $PythonW `
    -Argument ('{0}{1}{0} --startup' -f [char]34, $DaemonScript) `
    -WorkingDirectory $ScriptDir

$trigger = New-ScheduledTaskTrigger -AtLogOn

Register-ScheduledTask `
    -TaskName BackupDaemon_Startup `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -RunLevel Highest `
    -Force | Out-Null

Write-Host 'Registered: BackupDaemon_Startup (at login)' -ForegroundColor Green
Write-Host ''
Write-Host 'Dont forget to install and start the service for shutdown backups:' -ForegroundColor Cyan
Write-Host '  python service.py install' -ForegroundColor White
Write-Host '  python service.py start' -ForegroundColor White
