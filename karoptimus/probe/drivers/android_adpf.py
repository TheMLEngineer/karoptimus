"""Heat and storage on Android, without a word that the phone didn't say.

An app may ask PowerManager for a forecast of the heat (ADPF) and for a state from 0 to 6. The forecast may be asked
only every ten seconds and from one thread, or it answers NaN. Some phones answer 0 whatever happens. Such an answer
is worth nothing, and it's never shown as a cool phone.
"""

import contextlib
import math
import os
import shutil
import threading
import time
import uuid
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from karoptimus.contracts.types import EngineeringNote, Provenance

EVERY_S = 10.0
HOT, SEVERE = 0.85, 1.0     # shares of the heat at which Android throttles severely
SLOWER = 0.15
MIB = 1024 ** 2

SUMMARY = "Thermal sensor is restricted by Android on this device."
VERIFIED = " Stability was verified using sustained speed testing."
NOT_VERIFIED = " This run was too short to say more about stability."
REASON = "Non-rooted Android SELinux policy blocks /sys/class/thermal; CPU die temperature cannot be read directly."
STUB = ("PowerManager.getCurrentThermalStatus() stayed 0 (THERMAL_STATUS_NONE) while the phone was hot or slowed down, "
        "so its answer isn't used.")


class EveryTenSeconds:
    """Asks for the forecast and the state, at most that often, whoever wants to know. Who comes too early gets the last
    answer again. The first answer decides whether this phone has a forecast at all: 0.0 and NaN mean that it hasn't."""

    def __init__(self, ask: Callable[[], tuple], clock: Callable[[], float] = time.monotonic):
        self._ask, self._clock, self._lock = ask, clock, threading.Lock()
        self._last: tuple[float, tuple] | None = None
        self.supported: bool | None = None      # None: nobody has asked yet

    def __call__(self) -> tuple[float | None, int | None]:
        with self._lock:
            now = self._clock()
            if self._last is None or now - self._last[0] >= EVERY_S:
                headroom, state = self._ask()
                known = headroom is not None and math.isfinite(headroom)
                if self.supported is None:
                    self.supported = known and headroom > 0
                self._last = now, (headroom if known and self.supported else None, state)
            return self._last[1]


@dataclass(frozen=True)
class Heat:
    """What can be said about the heat of a phone after a while of looking."""
    headroom: float | None              # the highest forecast
    status: int | None                  # the highest state that the system told
    kept: float | None = None           # what a soak kept of its own peak

    @property
    def lied(self) -> bool:
        """The state stayed 0 although the forecast or the speed says otherwise."""
        slower = self.kept is not None and self.kept < 1 - SLOWER
        return self.status == 0 and ((self.headroom or 0) > HOT or slower)

    @property
    def status_provenance(self) -> Provenance:
        if self.status is None:
            return Provenance.UNAVAILABLE
        return Provenance.OEM_UNTRUSTED if self.lied else Provenance.OS_ABSTRACTED

    @property
    def held_back(self) -> bool | None:
        """Did the phone slow itself down? None if nothing here can tell."""
        if self.headroom is None and self.kept is None and self.status is None:
            return None
        return ((self.headroom or 0) >= SEVERE or (self.kept is not None and self.kept < 1 - SLOWER)
                or (not self.lied and (self.status or 0) >= 2))


def note(heat: Heat, soak_s: float) -> EngineeringNote:
    """Why there are no degrees, and what was looked at instead. It never claims a longer test than there was."""
    looked = [] if heat.headroom is None else ["ADPF thermal headroom (10s cadence)"]
    if soak_s:
        looked.append(f"{soak_s:.0f}s sustained compute soak")
    return EngineeringNote(SUMMARY + (VERIFIED if soak_s >= 60 and not heat.held_back else
                                      "" if soak_s >= 60 else NOT_VERIFIED),
                           f"{REASON} {STUB}" if heat.lied else REASON,
                           f"Monitored {' and '.join(looked)}." if looked else "Nothing on this phone could stand in.")


@dataclass(frozen=True)
class Storage:
    total_gb: float
    free_gb: float
    write_gb_s: float | None = None
    read_gb_s: float | None = None
    small_reads_s: float | None = None
    wrong_blocks: int = 0


def capacity(app_data_dir: Path) -> Storage:
    """The room for this app. A raw drive under /dev is closed to every app."""
    told = shutil.disk_usage(app_data_dir)
    return Storage(told.total / 1e9, told.free / 1e9)


def storage(app_data_dir: Path, go_on: Callable[[], None] = lambda: None, mib: int = 32) -> Storage:
    """Writes a small file into the app's own folder, reads it back and takes it away again, whatever happens. The
    system may answer reads from its memory, so these are upper limits. The marks are for SSD-04 and its own reader."""
    room, path = capacity(app_data_dir), app_data_dir / f".karoptimus-{uuid.uuid4().hex}.tmp"
    if room.free_gb * 1e9 < 4 * mib * MIB:
        return room
    blocks = [os.urandom(MIB) for _ in range(4)]
    sums, wrong = [zlib.crc32(block) for block in blocks], 0
    try:
        start = time.perf_counter()
        with path.open("wb") as file:
            for place in range(mib):
                go_on()
                file.write(blocks[place % 4])
            file.flush()
            os.fsync(file.fileno())
        wrote = time.perf_counter() - start
        with path.open("rb", buffering=0) as file:
            if hasattr(os, "posix_fadvise"):
                os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            start = time.perf_counter()
            for place in range(mib):
                go_on()
                wrong += zlib.crc32(file.read(MIB)) != sums[place % 4]
            read, count = time.perf_counter() - start, 256
            start = time.perf_counter()
            for place in range(count):
                file.seek(place * 7919 % (mib * 256) * 4096)
                file.read(4096)
            small = time.perf_counter() - start
    finally:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
    return Storage(room.total_gb, room.free_gb, mib * MIB / 1e9 / wrote, mib * MIB / 1e9 / read, count / small, wrong)
