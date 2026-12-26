"""Files past the cache of macOS, and what the drive says about its health."""

import ctypes
import json
import mmap
import os
import plistlib
import shutil
from pathlib import Path

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.macos import api
from karoptimus.adapters.shared.spoiled import SpoiledFile

SMALL = 16384           # one page of Apple Silicon. Smaller pieces would go through the cache again
OWN_ROOM = False    # nothing is written before the drive has told its health
NO_CACHE, FULL_SYNC = 48, 51        # F_NOCACHE and F_FULLFSYNC of XNU. Python knows only the second one by name
FORGET = 2              # MS_INVALIDATE
BUSES = {"Apple Fabric": "nvme", "PCI-Express": "nvme", "PCI": "nvme", "SATA": "sata"}
SMARTCTL = {"critical_warning": "critical_warning", "media_errors": "media_errors", "avail_spare": "available_spare",
            "spare_thresh": "available_spare_threshold", "percent_used": "percentage_used"}


class DirectFile:
    """Reads and writes past the cache. macOS has no O_DIRECT, but a file can be told not to use the cache."""

    def __init__(self, path: Path, new: bool = False):
        """A new file loses its name at once. It lives until it's closed, also after a crash."""
        import fcntl  # Windows has none, and the tests read this file there too
        self._control = fcntl.fcntl
        self._file = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL if new else os.O_RDONLY, 0o600)
        self._control(self._file, NO_CACHE, 1)
        if new:
            os.unlink(path)
        else:
            self._forget()

    def _forget(self) -> None:
        """What is in the cache already would still be read from there, and a slow drive would look fast."""
        size = os.fstat(self._file).st_size
        if not size:
            return
        with mmap.mmap(self._file, size, flags=mmap.MAP_PRIVATE, prot=mmap.PROT_READ | mmap.PROT_WRITE) as pages:
            window = ctypes.c_char.from_buffer(pages)
            api.libc("msync", ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int)(
                ctypes.addressof(window), size, FORGET)
            del window      # else the memory can't be given back

    def read(self, block, at: int) -> int:
        return os.preadv(self._file, [block], at)

    def write(self, block, at: int) -> None:
        if os.pwrite(self._file, block, at) != len(block):
            raise OSError("the drive took only a part of the block")

    def flush(self) -> None:
        """fsync only hands the data to the drive here. This one waits until the drive has really kept it."""
        self._control(self._file, FULL_SYNC, 0)

    def close(self) -> None:
        os.close(self._file)


def _clone(source: Path, target: Path) -> None:
    """APFS copies a file without writing it a second time. Only the changed block needs new room."""
    if api.libc("clonefile", ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32)(
            os.fsencode(source), os.fsencode(target), 0):
        shutil.copyfile(source, target)


class FlippedCopy(SpoiledFile):
    def __init__(self, path: Path, place: int, bit: int):
        super().__init__(path, place, bit, _clone)


# ---- The drive that holds the home folder ----

def _about(what: str) -> dict:
    told = api.text("/usr/sbin/diskutil", "info", "-plist", what).encode()
    try:
        return plistlib.loads(told) if told else {}
    except (plistlib.InvalidFileException, ValueError):
        return {}


def _drive() -> dict:
    """The whole drive below the volume. A volume of APFS lies in a container, and that lies on the drive."""
    place = Path.home()
    while not os.path.ismount(place) and place != place.parent:
        place = place.parent
    volume = _about(str(place))
    stores = volume.get("APFSPhysicalStores") or []
    below = stores[0].get("APFSPhysicalStore") if stores else volume.get("ParentWholeDisk")
    drive = _about(below) if below else {}
    if drive.get("ParentWholeDisk") and not drive.get("WholeDisk"):
        drive = _about(drive["ParentWholeDisk"])
    return drive or volume


def read_bus(drive: dict) -> str:
    told = str(drive.get("BusProtocol") or "unknown")
    return BUSES.get(told, told.lower())


def bus() -> str:
    return read_bus(_drive())


def read_smart_status(drive: dict) -> bool | None:
    """Verified, Failing, or not supported, as from most drives on a cable."""
    return {"Verified": True, "Failing": False}.get(str(drive.get("SMARTStatus")))


def read_smartctl(told: str) -> dict | None:
    """The full record, if somebody has installed smartmontools."""
    try:
        page = json.loads(told or "{}").get("nvme_smart_health_information_log") or {}
    except ValueError:
        return None
    if not all(isinstance(page.get(theirs), int) for theirs in SMARTCTL.values()):
        return None
    return {ours: page[theirs] for ours, theirs in SMARTCTL.items()} | {
        "source": "the drive's own record, read by smartctl"}


def drive_record() -> dict:
    drive = _drive()
    if (program := shutil.which("smartctl")) and (name := drive.get("DeviceIdentifier")):
        if record := read_smartctl(api.text(program, "-j", "-A", f"/dev/{name}")):
            return record
    if (fine := read_smart_status(drive)) is None:
        raise NotChecked("NO_SENSOR", "macOS doesn't tell about the health of this drive")
    return {"health_ok": fine, "source": "what macOS says about the drive"}
