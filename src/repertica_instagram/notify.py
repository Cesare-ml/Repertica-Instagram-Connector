"""A short Windows toast, so the owner sees what the unattended runner just did.

Best effort and silent when it cannot work: a missing notification must never get in the way of a
publication. Titles and captions travel through environment variables and are set as plain text,
so nothing a caption contains is ever interpreted as markup or as a command.
"""
from __future__ import annotations

import base64
import os
import subprocess

# Windows PowerShell's own application id: it lets an unregistered script show a toast.
APP_ID='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
CREATE_NO_WINDOW=0x08000000
TITLE_MAX=80
BODY_MAX=240

SCRIPT=r'''
$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast><visual><binding template="ToastGeneric"><text></text><text></text></binding></visual></toast>')
$texts = $xml.GetElementsByTagName('text')
$texts.Item(0).InnerText = $env:REPERTICA_TOAST_TITLE
$texts.Item(1).InnerText = $env:REPERTICA_TOAST_BODY
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:REPERTICA_TOAST_APP).Show($toast)
'''


def notify(title:str, body:str, *, run=subprocess.Popen) -> bool:
    """Show a toast. Returns False when it could not even be started (never raises)."""
    if os.name!='nt':
        return False
    environment={**os.environ,'REPERTICA_TOAST_TITLE':str(title)[:TITLE_MAX],
                 'REPERTICA_TOAST_BODY':str(body)[:BODY_MAX],'REPERTICA_TOAST_APP':APP_ID}
    encoded=base64.b64encode(SCRIPT.encode('utf-16-le')).decode('ascii')
    try:
        run(['powershell.exe','-NoProfile','-NonInteractive','-WindowStyle','Hidden','-EncodedCommand',encoded],
            env=environment,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW)
    except (OSError,ValueError):
        return False
    return True


def notifier_from_env():
    """The toast function, unless REPERTICA_NOTIFY=0 turns notifications off."""
    return None if os.getenv('REPERTICA_NOTIFY','1').strip()=='0' else notify
