"""Files in the app's own storage, past the cache where the phone allows it.

No app can read the health record of the drive, and that stays a secret on every phone. So the rule "nothing is
written to a drive that doesn't tell its health" has one exception here: the app's own storage (spec, section 15).
A FAIL of SSD-01 would still forbid it.
"""

import errno
import mmap
import os
from pathlib import Path

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.shared.spoiled import SpoiledFile

SMALL = mmap.PAGESIZE       # 4 KB, or 16 KB on newer phones. Smaller pieces can't go past the cache
OWN_ROOM = True             # the app may write to its own storage although nobody knows the health of the drive


class DirectFile:
    """With O_DIRECT where the file system takes it. Else the cache is told to forget what was just written or read."""

    def __init__(self, path: Path, new: bool = False):
        """A new file loses its name at once. It lives until it's closed, also after a crash."""
        how = os.O_RDWR | os.O_CREAT | os.O_EXCL if new else os.O_RDONLY
        try:
            self._file, self.past_the_cache = os.open(path, how | os.O_DIRECT, 0o600), True
        except OSError as error:
            if error.errno != errno.EINVAL:
                raise
            self._file, self.past_the_cache = os.open(path, how & ~os.O_EXCL, 0o600), False
        if new:
            os.unlink(path)
        elif not self.past_the_cache:
            self._forget()

    def _forget(self, at: int = 0, size: int = 0) -> None:
        os.posix_fadvise(self._file, at, size, os.POSIX_FADV_DONTNEED)

    def read(self, block, at: int) -> int:
        count = os.preadv(self._file, [block], at)
        if not self.past_the_cache:
            self._forget(at, count)
        return count

    def write(self, block, at: int) -> None:
        if os.pwrite(self._file, block, at) != len(block):
            raise OSError("the storage took only a part of the block")

    def flush(self) -> None:
        os.fsync(self._file)
        if not self.past_the_cache:
            self._forget()

    def close(self) -> None:
        os.close(self._file)


FlippedCopy = SpoiledFile


def bus() -> str:
    return "the phone's own storage"


def drive_record() -> dict:
    raise NotChecked("SANDBOX", "no app may read the health record of the phone's storage")
