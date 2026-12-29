"""How much room a drive really offers to this user. The system often keeps some for itself."""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Room:
    usable_gb: float
    total_gb: float
    read_only: bool | None = None       # None: this system doesn't say
    files_free: int | None = None       # new files that still fit. None: not counted here


def room(folder: Path) -> Room:
    if not hasattr(os, "statvfs"):      # Windows
        found = shutil.disk_usage(folder)
        return Room(found.free / 1e9, found.total / 1e9)
    told = os.statvfs(folder)
    return Room(told.f_bavail * told.f_frsize / 1e9, told.f_blocks * told.f_frsize / 1e9,
                bool(told.f_flag & os.ST_RDONLY), told.f_favail if told.f_files else None)   # btrfs counts no files


def heavy_write_gb(params: dict, usable_gb: float) -> float:
    """The most that SSD-06 may write. The runner wants a yes first, and whoever asks for it names this number."""
    return min(params["write_share"] * usable_gb, params["write_most_gb"])


def enough_for(folder: Path, size: int, already: int = 0) -> str | None:
    """Half as much again as the file, and 2 GB for everybody else. What is `already` there needs no new room.
    Returns what is wrong, or None."""
    found, needed = room(folder), (1.5 * size - already) / 1e9 + 2
    if found.read_only:
        return "the drive is read-only"
    if found.usable_gb < needed:
        return f"{size / 1e9:.1f} GB need {needed:.1f} GB of room on the drive, and {found.usable_gb:.1f} GB are usable"
    return None
