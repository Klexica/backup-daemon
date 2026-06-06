# ============================================================
# install_task.ps1 (Fully Corrected for PowerShell 7)
# Registers ONE Windows Scheduled Task: BackupDaemon_Monthly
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
    Unregister-ScheduledTask -TaskName 'BackupDaemon_Monthly' -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host 'Removed: BackupDaemon_Monthly' -ForegroundColor Yellow
    exit 0
}

# Fix: Using a pristine literal Here-Doc block with the correct lowercase schema markers
$taskXml = @'
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>2026-01-01T21:00:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByMonth>
        <DaysOfMonth>
          <Day>1</Day>
        </DaysOfMonth>
        <Months>
          <January/><February/><March/><April/>
          <May/><June/><July/><August/>
          <September/><October/><November/><December/>
        </Months>
      </ScheduleByMonth>
    </CalendarTrigger>
  </Triggers>
  <Actions Context="Author">
    <Exec>
      <Command>__PYTHON_EXE__</Command>
      <Arguments>"__SCRIPT_PATH__" --monthly</Arguments>
      <WorkingDirectory>__WORKING_DIR__</WorkingDirectory>
    </Exec>
  </Actions>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <Duration>PT10M</Duration>
      <WaitTimeout>PT1H</WaitTimeout>
      <StopOnIdleEnd>true</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <DisallowStartOnRemoteAppSession>false</DisallowStartOnRemoteAppSession>
    <UseUnifiedSchedulingEngine>true</UseUnifiedSchedulingEngine>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT30M</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Principals>
    <Principal id="Author">
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
</Task>
'@

# Inject your variables safely using string replacement rules
$taskXml = $taskXml.Replace('__PYTHON_EXE__', $PythonW)
$taskXml = $taskXml.Replace('__SCRIPT_PATH__', $DaemonScript)
$taskXml = $taskXml.Replace('__WORKING_DIR__', $ScriptDir)

# Register the clean schema configuration
Register-ScheduledTask -TaskName 'BackupDaemon_Monthly' -Xml $taskXml -Force | Out-Null

Write-Host 'Registered: BackupDaemon_Monthly (1st of every month at 9PM)' -ForegroundColor Green
Write-Host ''
Write-Host 'To test the monthly backup manually:' -ForegroundColor Cyan
Write-Host '  python daemon.py --monthly' -ForegroundColor White