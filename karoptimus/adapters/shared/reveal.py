"""Shows a file in the system's own file window, so that somebody can drag it to where they want it."""

import contextlib
import os
import subprocess
from pathlib import Path

from karoptimus.adapters.process import for_others

WAIT_S = 10.0
FILES = ("dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.FileManager1",
         "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems")


def ways(file: Path, system: str) -> list[tuple[str, ...]]:
    """What to try, the best first. A desktop without a file service still opens the folder."""
    if system == "macos":
        return [("open", "-R", str(file))]
    if system == "linux":
        return [(*FILES, f"array:string:{file.as_uri()}", "string:"), ("xdg-open", str(file.parent))]
    return []


def show(file: Path, system: str) -> bool:
    """False if nothing could show it. The person is told the name of the folder anyway."""
    if system == "windows":
        with contextlib.suppress(OSError, AttributeError):
            os.startfile(file.parent)       # the folder. Explorer's own switch for one file breaks at a blank
            return True
        return False
    for line in ways(file, system):
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            if subprocess.run(line, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=WAIT_S, check=False, env=for_others(), shell=False).returncode == 0:
                return True
    return False
