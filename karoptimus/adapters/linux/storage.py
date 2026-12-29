"""Files past the system's cache, and what the drive says about its health."""

import json
import os
import subprocess
from pathlib import Path

from karoptimus.adapters.base import NotChecked

SMALL = 4096        # the smallest piece that a direct read may have
OWN_ROOM = False    # nothing is written before the drive has told its health


class DirectFile:
    """Reads and writes past the system's cache, with O_DIRECT. Blocks must start at a page of the memory."""

    def __init__(self, path: Path, new: bool = False):
        """A new file loses its name at once. It lives until it's closed, also after a crash."""
        self._file = os.open(path, os.O_DIRECT | (os.O_RDWR | os.O_CREAT | os.O_EXCL if new else os.O_RDONLY), 0o600)
        if new:
            os.unlink(path)

    def read(self, block, at: int) -> int:
        return os.preadv(self._file, [block], at)

    def write(self, block, at: int) -> None:
        if os.pwrite(self._file, block, at) != len(block):
            raise OSError("the drive took only a part of the block")

    def flush(self) -> None:
        os.fsync(self._file)

    def close(self) -> None:
        os.close(self._file)


class FlippedCopy:
    """The planted fault of AI-02: the same model with one flipped bit, in memory and never on the drive."""
    where = "a copy in memory"
    on_drive = False

    def __init__(self, path: Path, place: int, bit: int):
        self._file = os.memfd_create("karoptimus")
        with open(path, "rb") as source:
            left = path.stat().st_size
            while left:
                left -= os.sendfile(self._file, source.fileno(), path.stat().st_size - left, left)
        old = os.pread(self._file, 1, place + bit // 8)[0]
        os.pwrite(self._file, bytes([old ^ 1 << bit % 8]), place + bit // 8)
        self.path = Path(f"/proc/self/fd/{self._file}")

    def __enter__(self) -> Path:
        return self.path

    def __exit__(self, *_: object) -> None:
        os.close(self._file)


def bus() -> str:
    """nvme or sata, for the drive that holds the home folder."""
    number_ = os.stat(Path.home()).st_dev
    device = Path(f"/sys/dev/block/{os.major(number_)}:{os.minor(number_)}").resolve()
    return "nvme" if "nvme" in str(device) else "sata"


def drive_record() -> dict:
    """The health record of the first NVMe drive. UDisks2 reads it as root and tells everybody."""
    def ask(*question: str) -> object:
        answer = subprocess.run(["busctl", "--system", "--json=short", "call", "org.freedesktop.UDisks2", *question],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
        if answer.returncode:
            raise NotChecked("NO_SENSOR", "UDisks2 gives no answer")
        return json.loads(answer.stdout)["data"][0]
    controller = "org.freedesktop.UDisks2.NVMe.Controller"
    try:
        things = ask("/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        path, parts = next((path, parts) for path, parts in things.items() if controller in parts)
        details = ask(path, controller, "SmartGetAttributes", "a{sv}", "0")
    except (StopIteration, OSError) as error:
        raise NotChecked("NO_SENSOR", "no NVMe drive that UDisks2 knows") from error
    except (subprocess.TimeoutExpired, ValueError) as error:
        raise NotChecked("NO_SENSOR", "UDisks2 gives no answer") from error
    warnings = parts[controller]["SmartCriticalWarning"]["data"]
    return {name: entry["data"] for name, entry in details.items()} | {
        "critical_warning": len(warnings), "source": "the drive's own record, read through UDisks2"}
