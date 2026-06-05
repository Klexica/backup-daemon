# ============================================================
# install_task.ps1
# Registers two Windows Scheduled Tasks:
#
#   BackupDaemon_Shutdown  — runs at system shutdown
#                            checks each job, backs up if changed
#
#   BackupDaemon_Startup   — runs at user login
#                            drains any jobs queued from last shutdown
#
# Run once:   powershell -ExecutionPolicy Bypass -File install_task.ps1
# Uninstall:  powershell -ExecutionPolicy Bypass -File install_task.ps1 -Uninstall
# ============================================================

param([switch]$Uninstall)

$ErrorActionPreference = "Stop"
$ScriptDir    = Split-Path -Parent $MyInvocation.MyCommand.Path
$DaemonScript = Join-Path $ScriptDir "daemon.py"

# Use venv python if available, fall back to system python
$PythonExe = Join-Path $ScriptDir ".venv\Scripts\python.exe"
if (!(Test-Path $PythonExe)) {
    Write-Warning ".venv not found — falling back to system Python."
    $PythonExe = (Get-Command python.exe).Source
}

# ---- Uninstall ----
if ($Uninstall) {
    "BackupDaemon_Shutdown", "BackupDaemon_Startup" | ForEach-Object {
        Unregister-ScheduledTask -TaskName $_ -Confirm:$false -ErrorAction SilentlyContinue
        Write-Host "Removed: $_" -ForegroundColor Yellow
    }
    exit 0
}

$commonSettings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 5) `
    -MultipleInstances IgnoreNew

# ================================================================
# 1. Shutdown task
# ================================================================
# Triggered by Windows shutdown event (Event ID 1074 in System log).
# We use an event-based trigger so it fires reliably at shutdown
# regardless of whether the user is logged in.
#
# Note: Windows gives shutdown tasks limited time. The 5-minute
# ExecutionTimeLimit above is the practical ceiling.
# ================================================================

$shutdownTrigger = Get-CimClass `
    -ClassName MSFT_TaskEventTrigger `
    -Namespace Root/Microsoft/Windows/TaskScheduler |
    New-CimInstance -ClientOnly -Property @{
        Enabled       = $true
        Subscription  = "<QueryList><Query Id='0' Path='System'>" +
                        "<Select Path='System'>*[System[Provider[@Name='User32'] and EventID=1074]]" +
                        "</Select></Query></QueryList>"
    }

$shutdownAction = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "`"$DaemonScript`" --shutdown" `
    -WorkingDirectory $ScriptDir

Register-ScheduledTask `
    -TaskName "BackupDaemon_Shutdown" `
    -Action $shutdownAction `
    -Trigger $shutdownTrigger `
    -Settings $commonSettings `
    -RunLevel Highest `
    -Force | Out-Null

Write-Host "Registered: BackupDaemon_Shutdown (on system shutdown)" -ForegroundColor Green

# ================================================================
# 2. Startup task — drains queued jobs from last shutdown
# ================================================================
# Runs at user login, exits quickly if queue is empty.
# Uses pythonw.exe (no console flash) since it's non-critical.
# ================================================================

$PythonW = $PythonExe -replace "python\.exe$", "pythonw.exe"
if (!(Test-Path $PythonW)) { $PythonW = $PythonExe }

$startupAction = New-ScheduledTaskAction `
    -Execute $PythonW `
    -Argument "`"$DaemonScript`" --startup" `
    -WorkingDirectory $ScriptDir

$startupTrigger = New-ScheduledTaskTrigger -AtLogOn

Register-ScheduledTask `
    -TaskName "BackupDaemon_Startup" `
    -Action $startupAction `
    -Trigger $startupTrigger `
    -Settings $commonSettings `
    -RunLevel Highest `
    -Force | Out-Null

Write-Host "Registered: BackupDaemon_Startup (at login)" -ForegroundColor Green

# ================================================================
# Summary
# ================================================================
Write-Host ""
Write-Host "Registered tasks:" -ForegroundColor Cyan
Get-ScheduledTask | Where-Object { $_.TaskName -like "BackupDaemon*" } |
    Format-Table TaskName, State -AutoSize

Write-Host "To test the shutdown pass manually (won't actually shut down):"
Write-Host "  python daemon.py --shutdown" -ForegroundColor White
Write-Host "To test the startup pass:"
Write-Host "  python daemon.py --startup" -ForegroundColor White
