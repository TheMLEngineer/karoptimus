"""The loudspeaker on Windows, through `winsound`, which comes with Python."""

import importlib
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from karoptimus.adapters.shared.speaker import WIDTH, GoOn, by_files

HEAD = 44               # bytes in front of the sound of a .wav file


def there() -> bool:
    try:
        return hasattr(importlib.import_module("winsound"), "PlaySound")
    except ImportError:
        return False


def play(pieces: Iterable[bytes], rate: int, go_on: GoOn) -> bool:
    if not there():
        return False
    windows = importlib.import_module("winsound")

    def begin(file: Path) -> Callable[[], bool]:
        until = time.monotonic() + (file.stat().st_size - HEAD) / WIDTH / rate
        windows.PlaySound(str(file), windows.SND_FILENAME | windows.SND_ASYNC | windows.SND_NODEFAULT)
        return lambda: time.monotonic() < until         # it says nothing about its end, and the length is known
    return by_files(pieces, rate, go_on, begin, lambda: windows.PlaySound(None, windows.SND_PURGE))
