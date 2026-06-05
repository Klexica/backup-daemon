"""
notify.py — Windows toast notifications via PowerShell.

No third-party dependencies. Shells out to PowerShell's
Windows.UI.Notifications WinRT API, which is available on
Windows 10 and later with no extra setup.

Only call this on failure — success is silent.
"""

import logging
import subprocess

logger = logging.getLogger(__name__)

APP_ID = "BackupDaemon"


def notify_failure(title: str, message: str) -> None:
    """Show a Windows toast notification for a backup failure."""
    _toast(title, message)


def _toast(title: str, message: str) -> None:
    # Escape single quotes for PowerShell string interpolation
    title   = title.replace("'", "\\'")
    message = message.replace("'", "\\'")

    # PowerShell script that fires a toast using WinRT via Add-Type
    ps = f"""
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]

$template = @'
<toast>
  <visual>
    <binding template="ToastGeneric">
      <text>{title}</text>
      <text>{message}</text>
    </binding>
  </visual>
</toast>
'@

$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($template)
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{APP_ID}').Show($toast)
"""

    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            timeout=10,
            check=False,        # don't raise on non-zero exit — notification failing
            capture_output=True, # shouldn't break the backup process
        )
    except Exception as e:
        # Notification failure should never crash the backup
        logger.warning("Toast notification failed to send: %s", e)