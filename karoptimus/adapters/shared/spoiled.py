"""The planted fault of AI-02 where a system can't keep a file in memory only: a spoiled copy on the drive."""

import contextlib
import os
import shutil
from collections.abc import Callable
from pathlib import Path

from karoptimus.adapters.shared import models
from karoptimus.engine.gpu_lease import born

ENDING = ".spoiled.gguf"


class SpoiledFile:
    """The same model with one flipped bit. It's gone as soon as the test ends. What a crash left goes first."""
    where = "a copy on the drive"
    on_drive = True

    def __init__(self, path: Path, place: int, bit: int, copy: Callable[[Path, Path], object] = shutil.copyfile):
        folder = models.folder().parent / "scratch"
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob(f"*{ENDING}"):
            number = old.name.removesuffix(ENDING)
            if number.isdigit() and int(number) != os.getpid() and born(int(number)) is None:
                old.unlink(missing_ok=True)
        self.path = folder / f"{os.getpid()}{ENDING}"
        try:
            self.path.unlink(missing_ok=True)
            copy(path, self.path)
            with open(self.path, "r+b") as file:
                file.seek(place + bit // 8)
                old_byte = file.read(1)[0]
                file.seek(place + bit // 8)
                file.write(bytes([old_byte ^ 1 << bit % 8]))
        except BaseException:
            self._remove()
            raise

    def _remove(self) -> None:
        with contextlib.suppress(OSError):      # Windows keeps what somebody still reads. The next run removes it
            self.path.unlink(missing_ok=True)

    def __enter__(self) -> Path:
        return self.path

    def __exit__(self, *_: object) -> None:
        self._remove()
