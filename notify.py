"""
notify.py — Windows toast notifications via PowerShell.

Uses the Windows PowerShell app ID which is always registered,
avoiding the need to register a custom app in the Start Menu.
Only call this on failure — success is silent.
"""

import logging
import subprocess

logger = logging.getLogger(__name__)

# Using PowerShell's app ID since it's always registered in Windows.
# Custom app IDs require Start Menu registration which is overkill here.
APP_ID = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"


def notify_failure(title: str, message: str) -> None:
    """Show a Windows toast notification for a backup failure."""
    _toast(title, message)


def _toast(title: str, message: str) -> None:
    # Escape XML special characters to avoid breaking the toast XML
    title   = _xml_escape(title)
    message = _xml_escape(message)

    ps = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] | Out-Null

$template = '<toast><visual><binding template="ToastGeneric"><text>{title}</text><text>{message}</text></binding></visual></toast>'
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($template)
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{APP_ID}').Show($toast)
"""

    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            timeout=10,
            check=False,
            capture_output=True,
        )
    except Exception as e:
        logger.warning("Toast notification failed to send: %s", e)


def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("'", "&apos;")
    )