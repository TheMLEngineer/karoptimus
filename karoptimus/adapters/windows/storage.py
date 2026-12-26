"""Files past the cache of Windows, and what the drive says about its health, both without an administrator."""

import ctypes
import json
import struct
import threading
from ctypes import wintypes
from pathlib import Path

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.shared.spoiled import SpoiledFile as FlippedCopy
from karoptimus.adapters.windows import api

__all__ = ["SMALL", "DirectFile", "FlippedCopy", "bus", "drive_heat", "drive_record"]
SMALL = 4096        # the smallest piece that a direct read may have. No drive has larger sectors
OWN_ROOM = False    # nothing is written before the drive has told its health
READ, WRITE = 0x80000000, 0x40000000
DIRECT = 0x20000000 | 0x80000000 | 0x40000000       # no cache, through to the drive, and several at the same time
GONE_AT_CLOSE = 0x04000000
WHICH_DRIVE, ASK_DRIVE = 0x00560000, 0x002D1400     # which drives hold this volume; a question about a drive
DEVICE, PROTOCOL, HEAT = 0, 50, 52                  # what the drive is; its own pages; its temperature
BUSES = {17: "nvme", 11: "sata", 3: "sata", 7: "usb", 8: "raid", 1: "scsi", 10: "sas", 14: "virtual", 15: "virtual"}


class _Overlapped(ctypes.Structure):
    _fields_ = [("internal", ctypes.c_size_t), ("internal_high", ctypes.c_size_t), ("low", wintypes.DWORD),
                ("high", wintypes.DWORD), ("event", ctypes.c_void_p)]


class DirectFile:
    """Reads and writes past the cache. Blocks must start at a page of the memory, as those of mmap do.

    Several threads may use one file at once. Each question carries its own place and its own bell."""

    def __init__(self, path: Path, new: bool = False):
        """A new file is gone as soon as it's closed, also after a crash."""
        self._file = api.open_file(str(path), READ | WRITE if new else READ, 1 if new else 3,
                                   DIRECT | (GONE_AT_CLOSE if new else 0))
        self._own, self._bells, self._lock = threading.local(), [], threading.Lock()

    def _bell(self) -> int:
        if not hasattr(self._own, "bell"):
            self._own.bell = api.function("kernel32", "CreateEventW", ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
                                          wintypes.BOOL, wintypes.LPCWSTR)(None, True, False, None)
            with self._lock:
                self._bells.append(self._own.bell)
        return self._own.bell

    def _move(self, name: str, block, at: int) -> int:
        window, done = (ctypes.c_char * len(block)).from_buffer(block), wintypes.DWORD()
        place = _Overlapped(low=at & 0xFFFFFFFF, high=at >> 32, event=self._bell())
        kinds = ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p
        begun = api.function("kernel32", name, wintypes.BOOL, *kinds)(
            self._file, ctypes.addressof(window), len(block), None, ctypes.byref(place))
        if not begun and api.last_error() != api.PENDING:
            raise api.failed(name)
        if not api.function("kernel32", "GetOverlappedResult", wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p,
                            ctypes.c_void_p, wintypes.BOOL)(self._file, ctypes.byref(place), ctypes.byref(done), True):
            raise api.failed(name)
        return done.value

    def read(self, block, at: int) -> int:
        return self._move("ReadFile", block, at)

    def write(self, block, at: int) -> None:
        if self._move("WriteFile", block, at) != len(block):
            raise OSError("the drive took only a part of the block")

    def flush(self) -> None:
        if not api.function("kernel32", "FlushFileBuffers", wintypes.BOOL, ctypes.c_void_p)(self._file):
            raise api.failed("flush")

    def close(self) -> None:
        for handle in (self._file, *self._bells):
            api.close(handle)
        self._bells = []


# ---- The drive that holds the home folder ----

def _drive_number() -> int:
    volume = api.open_file(rf"\\.\{Path.home().drive}")
    try:
        told = api.control(volume, WHICH_DRIVE, b"", 1024)
        return struct.unpack_from("<I", told, 8)[0]
    finally:
        api.close(volume)


def _ask_drive(what: int, more: bytes = b"\0" * 4, most: int = 4096) -> bytes:
    drive = api.open_file(rf"\\.\PhysicalDrive{_drive_number()}")       # access 0: only questions, no data
    try:
        return api.control(drive, ASK_DRIVE, struct.pack("<II", what, 0) + more, most)
    finally:
        api.close(drive)


def bus() -> str:
    """How the drive is connected: nvme, sata, or the name of another way."""
    try:
        return read_bus(_ask_drive(DEVICE))
    except OSError:
        return "unknown"


def read_bus(told: bytes) -> str:
    return BUSES.get(struct.unpack_from("<I", told, 28)[0], "unknown")


def read_health_page(told: bytes) -> dict | None:
    """Log page 2 of an NVMe drive, in the envelope of Windows. A page without any temperature is an empty one."""
    if len(told) < 48:
        return None
    start, size = struct.unpack_from("<II", told, 8 + 16)
    page = told[8 + start:8 + start + size]
    if len(page) < 512 or not struct.unpack_from("<H", page, 1)[0]:
        return None
    return {"critical_warning": page[0].bit_count(), "avail_spare": page[3], "spare_thresh": page[4],
            "percent_used": page[5], "media_errors": int.from_bytes(page[160:176], "little"),
            "source": "the drive's own record, read through the NVMe driver of Windows"}


def read_heat(told: bytes) -> tuple[float, float | None] | None:
    """Now, and where the drive itself warns."""
    if len(told) < 40:
        return None
    critical, warning, count = struct.unpack_from("<hhH", told, 8)
    now, = struct.unpack_from("<h", told, 26)
    if not count or not 0 < now < 200:
        return None
    limit = critical if 0 < critical < 200 else warning if 0 < warning < 200 else None
    return float(now), None if limit is None else float(limit)


def drive_heat() -> tuple[float, float | None] | None:
    try:
        return read_heat(_ask_drive(HEAT))
    except OSError:
        return None


def read_health_status(told: str | None, number: int) -> bool | None:
    """WMI's word for the drive with this number: 0 healthy, 1 warning, 2 unhealthy, 5 unknown."""
    try:
        drives = json.loads(told or "null") or []
    except ValueError:
        return None
    for drive in drives if isinstance(drives, list) else [drives]:
        if str(drive.get("DeviceId")) == str(number) and drive.get("HealthStatus") in (0, 1, 2):
            return drive["HealthStatus"] == 0
    return None


def drive_record() -> dict:
    """The full record of an NVMe drive. For all others, and where a driver keeps it for itself, WMI's one word."""
    question = struct.pack("<10I", 3, 2, 2, 0, 40, 512, 0, 0, 0, 0)     # NVMe, a log page, the one about health
    try:
        if record := read_health_page(_ask_drive(PROTOCOL, question)):
            return record
    except OSError:
        pass        # refused, SATA, or a RAID driver in between
    try:
        number = _drive_number()
    except OSError as error:
        raise NotChecked("NO_SENSOR", "Windows doesn't say which drive this is") from error
    fine = read_health_status(api.powershell(
        "Get-CimInstance -Namespace root/Microsoft/Windows/Storage -ClassName MSFT_PhysicalDisk | "
        "Select-Object DeviceId, @{n='HealthStatus';e={[int]$_.HealthStatus}} | ConvertTo-Json -Compress"), number)
    if fine is None:
        raise NotChecked("NO_SENSOR", "neither the drive nor Windows tells about its health")
    return {"health_ok": fine, "source": "what Windows says about the drive"}
