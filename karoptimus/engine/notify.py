"""One small message on the desktop, through a program that every system brings along. Nothing leaves the machine.

The words never become part of a command: they are arguments of their own, or variables that the command reads.
"""

import os
import shutil
import subprocess
from collections.abc import Callable

from karoptimus.adapters.process import for_others

LONGEST_S = 20
# Windows shows a toast only for a program it knows, and PowerShell is one of them.
POWERSHELL_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
TOAST = f"""
$ErrorActionPreference = 'Stop'
$manager = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$page = $manager::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$lines = $page.GetElementsByTagName('text')
$null = $lines.Item(0).AppendChild($page.CreateTextNode($env:KAROPTIMUS_TITLE))
$null = $lines.Item(1).AppendChild($page.CreateTextNode($env:KAROPTIMUS_TEXT))
$kind = [Windows.UI.Notifications.ToastNotification, Windows.UI.Notifications, ContentType = WindowsRuntime]
$toast = $kind::new($page)
$manager::CreateToastNotifier('{POWERSHELL_ID}').Show($toast)
"""
SCRIPT = ("on run words", "display notification (item 2 of words) with title (item 1 of words)", "end run")


def command(system: str, title: str, text: str) -> tuple[list[str], dict[str, str]] | None:
    """The program with its arguments, and the variables it needs. None: this system shows no message from here."""
    if system == "linux":
        plain = text.replace("&", "&amp;").replace("<", "&lt;")         # some desktops read the text as markup
        return ["notify-send", "--app-name=KarOptimus", "--icon=dialog-information", "--", title, plain], {}
    if system == "windows":
        return (["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", TOAST],
                {"KAROPTIMUS_TITLE": title, "KAROPTIMUS_TEXT": text})
    if system == "macos":
        return ["/usr/bin/osascript", *(word for line in SCRIPT for word in ("-e", line)), title, text], {}
    return None


def send(title: str, text: str, system: str | None = None, run: Callable = subprocess.run) -> bool:
    """True if the desktop took it. A machine without a desktop is no error: the log has every result anyway."""
    if system is None:
        from karoptimus.adapters import here
        system = here.NAME
    asked = command(system, title, text)
    if asked is None or (run is subprocess.run and shutil.which(asked[0][0]) is None):
        return False
    words, more = asked
    try:
        done = run(words, env=for_others(os.environ) | more, stdin=subprocess.DEVNULL, capture_output=True,
                   timeout=LONGEST_S, shell=False, check=False,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0
