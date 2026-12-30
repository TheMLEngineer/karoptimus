"""The safety watchdog. It stops a run before the test hurts the machine, and it stops when it can't see.

All limits come from the catalog. The clock is a parameter, so a test can wait an hour in a millisecond.
"""

import math
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass

HOST = frozenset({"machine", "cpu"})    # the host's own temperature must never go missing, whatever is tested


@dataclass(frozen=True)
class Reading:
    """One look at the machine. None means: this source didn't say."""
    device: str = "machine"
    temp_c: float | None = None
    temp_limit_c: float | None = None    # the chip's own limit, where it begins to protect itself
    shutdown_c: float | None = None      # where it switches off, if anybody says so
    charge_pct: float | None = None
    on_mains: bool | None = None
    memory_free_gb: float | None = None
    memory_total_gb: float | None = None
    drive_free_gb: float | None = None
    drive_total_gb: float | None = None
    drive_read_only: bool | None = None
    drive_files_free: int | None = None
    lid_closed: bool | None = None
    heat_alarm: bool | None = None       # a system without degrees says that the heat is critical
    planted: bool = False


class PlantedInRealPhase(RuntimeError):
    """A planted reading turned up while the real test was running. That is our own error."""


def _known(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


def drive_tier(platform: str, wanted: str = "light") -> str:
    """Which reserve counts. A phone has one for everything, because 8 GB would be half of what a small one has."""
    return "phone" if platform == "android" else wanted


def drive_floor_gb(limits: dict, total_gb: float | None, tier: str = "light") -> float:
    """A share of the drive, but never less than a run needs and never more than it could use. Phones: a fixed size."""
    least, share = limits[f"drive_{tier}_least_gb"], limits.get(f"drive_{tier}_share")
    if share is None or not _known(total_gb):
        return least
    return max(least, min(share * total_gb, limits[f"drive_{tier}_most_gb"]))


def _too_little(free: float | None, total: float | None, min_gb: float, min_share: float) -> bool:
    if not _known(free):
        return False
    return free < min_gb or (_known(total) and free < min_share * total)


class Watchdog:
    """Feed it with `see` and ask it with `look`. Both return the reason for a stop, or None."""

    def __init__(self, limits: dict, clock: Callable[[], float] = time.monotonic, drive_tier: str = "light",
                 quick_phone: bool = False):
        self.limits, self._clock, self._drive_tier = limits, clock, drive_tier
        # Three minutes on a phone that isn't plugged in are its everyday life. Every longer run keeps the usual limit.
        self._battery_min = limits.get("battery_phone_quick_min_pct" if quick_phone else "",
                                       limits["battery_min_pct"])
        self._lock = threading.Lock()
        self._last_seen = clock()
        self._hot_since: dict[str, float] = {}
        self._temp_seen: dict[str, float] = {}
        self._active: dict[str, float] = dict.fromkeys(HOST, self._last_seen)    # device: under load since
        self._recorded = False
        self.reason: str | None = None

    def set_active(self, devices: Iterable[str]) -> None:
        """Names the devices that the next test loads. Call it before every test.

        Only these and the host must keep sending their temperature. An idle laptop graphics chip switches itself
        off, and its silence is no danger. Too much heat stops the run on every device, active or not.
        """
        with self._lock:
            now = self._clock()
            self._active = {device: self._active.get(device, now) for device in HOST | set(devices)}

    def see(self, reading: Reading, phase: str = "real") -> str | None:
        """Takes one reading. The first reason to stop stays, whatever comes later."""
        if reading.planted:
            if phase == "real":
                raise PlantedInRealPhase("a planted reading during a real test")
            return self.look()    # planted values neither stop a run nor count as a sign of life
        with self._lock:
            now = self._clock()
            self._note_silence(now)
            if self._says_something(reading):
                self._last_seen = now
            self.reason = self.reason or self._judge(reading, now)
            return self.reason

    def look(self) -> str | None:
        """Checks for silence. Call it at least once a second, also when no reading comes in."""
        with self._lock:
            self._note_silence(self._clock())
            return self.reason

    def _note_silence(self, now: float) -> None:
        silence = self.limits["max_silence_s"]
        if self.reason is None and now - self._last_seen >= silence:
            self.reason = f"no sensor reading for {silence:g} s"
        for device, seen in self._temp_seen.items():
            # A device that slept until this test gets the full time to answer, counted from the start of its load.
            if self.reason is None and device in self._active and now - max(seen, self._active[device]) >= silence:
                self.reason = f"temperature of {device} missing for {silence:g} s"

    @staticmethod
    def _says_something(reading: Reading) -> bool:
        numbers = (reading.temp_c, reading.charge_pct, reading.memory_free_gb, reading.drive_free_gb)
        return any(_known(number) for number in numbers) or reading.lid_closed is not None

    def _judge(self, reading: Reading, now: float) -> str | None:
        limits = self.limits
        if reading.heat_alarm:
            return f"{reading.device}: the system calls the heat critical"
        if _known(reading.temp_c) and _known(reading.temp_limit_c):
            if now - self._temp_seen.get(reading.device, now) >= limits["max_silence_s"]:
                self._hot_since.pop(reading.device, None)    # nobody knows how hot it was during the gap
            self._temp_seen[reading.device] = now
            if _known(reading.shutdown_c) and reading.temp_c >= reading.shutdown_c - limits["temp_shutdown_margin_c"]:
                return (f"{reading.device} at {reading.temp_c:g} °C, less than {limits['temp_shutdown_margin_c']:g} °C "
                        "below its shutdown")
            if reading.temp_c >= reading.temp_limit_c:
                hot_since = self._hot_since.setdefault(reading.device, now)
                if now - hot_since >= limits["temp_hold_s"]:
                    return f"{reading.device} at its own heat limit for {limits['temp_hold_s']:g} s"
            else:
                self._hot_since.pop(reading.device, None)
        if _known(reading.charge_pct) and reading.charge_pct < self._battery_min and not reading.on_mains:
            return f"battery below {self._battery_min:g}% and not on mains"
        if _too_little(reading.memory_free_gb, reading.memory_total_gb,
                       limits["memory_free_min_gb"], limits["memory_free_min_share"]):
            return "too little memory free"
        if reading.drive_read_only:
            return "the drive has become read-only"
        floor = drive_floor_gb(limits, reading.drive_total_gb, self._drive_tier)
        if _known(reading.drive_free_gb) and reading.drive_free_gb < floor:
            return f"less than {floor:g} GB of room on the drive"
        if _known(reading.drive_files_free) and reading.drive_files_free < limits["drive_files_min"]:
            return "no room for new files on the drive"
        return "the lid is closed" if reading.lid_closed else None

    def record_stop(self, recorder, unfinished: Iterable[str], running: str | None = None) -> None:
        """Writes one WATCHDOG_ABORT event and a NOT_CHECKED line for every unfinished test. Only once."""
        with self._lock:
            if self.reason is None:
                raise ValueError("nothing stopped this run")
            if self._recorded:
                return
            self._recorded = True
        recorder.event("WATCHDOG_ABORT", running, detail=self.reason)
        for test_id in unfinished:
            recorder.measure("real", test_id, [], reason_code="WATCHDOG_ABORT")
