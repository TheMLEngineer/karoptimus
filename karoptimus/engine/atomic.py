"""One way to write a file: whole or not at all.

The new content goes into a file beside the target, onto the drive, and only then takes the name. A crash, a power cut
or a full drive leaves the old file as it was, and whoever reads at the same moment gets the old one or the new one,
never half of either. Every file that has to be there tomorrow is written with this.
"""

import contextlib
import os
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

PATIENCE_S = 5.0        # on Windows a virus scanner or a reader may hold a file for a moment


def write(path: Path, content: str | bytes) -> Path:
    """Text is written as UTF-8 with the line ends as they are, the same on every system."""
    data = content.encode("utf-8") if isinstance(content, str) else content
    return _whole(path, lambda file: file.write(data))


def copy(source: Path, target: Path) -> Path:
    def fill(file: BinaryIO) -> None:
        with open(source, "rb") as origin:
            shutil.copyfileobj(origin, file, 1 << 20)
    return _whole(target, fill)


def _whole(path: Path, fill: Callable[[BinaryIO], object]) -> Path:
    path = Path(os.path.realpath(path))         # a link stays a link, and the file behind it is replaced
    if path.exists() and not path.is_file():    # /dev/stdout and its like can't be replaced
        with open(path, "wb") as file:
            fill(file)
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f".{path.name}.{os.getpid()}-{threading.get_ident()}.new")
    try:
        with open(new, "xb") as file:
            fill(file)
            file.flush()
            os.fsync(file.fileno())
        take_the_name(new, path)
    except BaseException:
        with contextlib.suppress(OSError):
            new.unlink(missing_ok=True)
        raise
    return path


def take_the_name(new: Path, path: Path) -> None:
    until, pause_s = time.monotonic() + PATIENCE_S, 0.002
    while True:
        try:
            os.replace(new, path)
            break
        except PermissionError:
            if os.name != "nt" or time.monotonic() > until:
                raise
            time.sleep(pause_s)
            pause_s = min(0.05, pause_s * 1.5)
    if os.name == "posix":                      # the new name has to survive a power cut too
        with contextlib.suppress(OSError):      # some network drives know no such thing
            folder = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
