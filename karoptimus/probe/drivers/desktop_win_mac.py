"""What Windows and macOS say about themselves, through programs that come with them. Read only, no shell."""

import json
import shutil
import subprocess
import sys
from collections.abc import Callable

SECONDS = 15
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def ask(command: list[str]) -> str | None:
    if shutil.which(command[0]) is None:
        return None
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=SECONDS, check=False,
                              creationflags=HIDDEN)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def _objects(told: str | None) -> list[dict]:
    try:
        found = json.loads(told or "[]")
    except ValueError:
        return []
    return [one for one in (found if isinstance(found, list) else [found]) if isinstance(one, dict)]


def windows_drives(ask: Callable[[list[str]], str | None] = ask) -> dict[str, str]:
    """Name of each drive and what Windows calls its health."""
    query = ("Get-CimInstance -Namespace root/Microsoft/Windows/Storage -ClassName MSFT_PhysicalDisk | "
             "Select-Object FriendlyName,HealthStatus | ConvertTo-Json -Compress")
    words = {0: "fine", 1: "warning", 2: "bad"}
    return {str(one.get("FriendlyName")): words.get(one.get("HealthStatus"), "unknown")
            for one in _objects(ask(["powershell", "-NoProfile", "-NonInteractive", "-Command", query]))}


def mac_graphics(ask: Callable[[list[str]], str | None] = ask) -> dict[str, bool]:
    """Name of each chip, and whether it can do Metal."""
    found = _objects(ask(["system_profiler", "SPDisplaysDataType", "-json"]))
    cards = found[0].get("SPDisplaysDataType", []) if found else []
    return {str(card.get("sppci_model", "graphics")): any("metal" in str(value).lower() for value in card.values())
            for card in cards if isinstance(card, dict)}


def graphics() -> dict[str, bool]:
    return mac_graphics() if sys.platform == "darwin" else {}
