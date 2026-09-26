"""A Windows toast: "your job is done", "a trigger noticed something" (plan sections 11, 24).

No new dependency: Windows' own toast API (``Windows.UI.Notifications``) through Windows
PowerShell, resolved by ``core/binaries`` from ``SystemRoot``, never ``PATH``. The title and
message travel as **environment variables** and are XML-escaped inside the script, so nothing a
person typed (or a file was called) is ever parsed as PowerShell or as toast XML.

A toast changes nothing on disk and cannot be undone or needs undoing: it is a notification,
not an ACTION. It is shown asynchronously (the process is started and not waited for), so a
slow PowerShell start (~1 s) never holds a worker. ``NOTIFY_ONLY`` triggers and finished jobs
use it; tests inject a recorder instead (``Notifier`` is any callable ``(title, message)``).
"""

import os
import subprocess
from collections.abc import Callable
from typing import Any

Notifier = Callable[[str, str], Any]

# PowerShell's own AppUserModelID: a toast needs a registered app to come from.
_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
_SCRIPT = (
    "$ErrorActionPreference = 'Stop';"
    "[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications,"
    " ContentType = WindowsRuntime];"
    "[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument,"
    " ContentType = WindowsRuntime];"
    "$t = [System.Security.SecurityElement]::Escape($env:VESPER_TOAST_TITLE);"
    "$m = [System.Security.SecurityElement]::Escape($env:VESPER_TOAST_TEXT);"
    "$x = New-Object Windows.Data.Xml.Dom.XmlDocument;"
    "$x.LoadXml(\"<toast><visual><binding template='ToastGeneric'><text>$t</text>"
    '<text>$m</text></binding></visual></toast>");'
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:VESPER_TOAST_APP)"
    ".Show([Windows.UI.Notifications.ToastNotification]::new($x))"
)
_MAX = 200
_CREATE_NO_WINDOW = 0x08000000


def toast(title: str, message: str) -> bool:
    """Show a toast; True if PowerShell was started. Never raises: a notification that fails
    must not fail the work it reports."""
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    try:
        powershell = resolve_binary("powershell")
    except BinaryUnavailableError:
        return False
    environment = {
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "VESPER_TOAST_TITLE": _clean(title),
        "VESPER_TOAST_TEXT": _clean(message),
        "VESPER_TOAST_APP": _APP_ID,
    }
    try:
        subprocess.Popen(  # noqa: S603 - a fixed program and script; the words are data in env
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
    except OSError:
        return False
    return True


def _clean(text: str) -> str:
    """One line, printable, bounded: control characters never reach the toast."""
    flat = " ".join(str(text).split())
    return "".join(ch for ch in flat if ch.isprintable())[:_MAX]
