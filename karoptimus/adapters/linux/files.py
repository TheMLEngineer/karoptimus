"""Reading the small text files of /sys and /proc. A missing file is a normal answer, a locked one is another."""

import os
from pathlib import Path


def text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def number(path: Path, divide_by: float = 1) -> float | None:
    try:
        return float(text(path) or "") / divide_by
    except ValueError:
        return None


def why_missing(path: Path) -> str:
    """PRIVILEGE if the file is there but locked, else NO_SENSOR."""
    return "PRIVILEGE" if path.exists() and not os.access(path, os.R_OK) else "NO_SENSOR"


def cpu_list(words: str) -> list[int]:
    """Reads lists such as "0-3,8"."""
    found: list[int] = []
    for part in filter(None, words.strip().split(",")):
        first, _, last = part.partition("-")
        found += range(int(first), int(last or first) + 1)
    return found
