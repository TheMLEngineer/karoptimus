"""What a phone tells an app: battery, a forecast of the heat, memory, and room in the app's own storage. No degrees,
no watts and no fans."""

import mmap
import time
from collections.abc import Callable
from pathlib import Path

from karoptimus.adapters.android import api
from karoptimus.adapters.android.files import kilobytes, text, words
from karoptimus.engine.telemetry import Look, Source
from karoptimus.engine.watchdog import Reading
from karoptimus.runtime.room import room

PROC = Path("/proc")
MODERATE, CRITICAL = 2, 4   # PowerManager.THERMAL_STATUS_...: 0 none, 1 light, 2 moderate, 3 severe, 4 critical
SEVERE_HEADROOM = 1.0       # the forecast says: severe throttling
HEAT_EVERY_S = api.HEAT_EVERY_S * 1.02      # the beat may come a hair early, and then it still is ten seconds
MACHINE_EVERY_S = 0.5       # each look asks another program of the system


def read_heat(headroom: float | None, state: int | None) -> list[str] | None:
    """Is the phone holding itself back? None if it tells neither. Light is only a warm phone: nobody notices it."""
    if headroom is None and state is None:
        return None
    return ["THERMAL"] if (state or 0) >= MODERATE or (headroom or 0) >= SEVERE_HEADROOM else []


def read_faults(told: str) -> int:
    """Pages that this program had to wait for, field 12 of /proc/self/stat. The name in brackets may hold spaces."""
    fields = told.rpartition(")")[2].split()
    return int(fields[9]) if len(fields) > 9 else 0


class Sensors:
    def __init__(self, home: Path | None = None, clock: Callable[[], float] = time.monotonic,
                 proc: Path | None = None):
        self.home, self._clock, self._proc = home or Path.home(), clock, proc or PROC
        self._swap: tuple[float, int, int] | None = None
        self.hottest: dict[str, float] = {}     # the highest forecast and the highest state of this run
        told = api.battery()
        self.battery = "BatteryManager" if told and told["present"] else None

    # ---- Processor ----

    def cpu(self) -> Look:
        headroom, state = api.heat()
        for name, value in (("headroom", headroom), ("status", state)):
            if value is not None:
                self.hottest[name] = max(value, self.hottest.get(name, value))
        missing = {"temp_c": "SANDBOX", "power_w": "SANDBOX", "clock_mhz": "SANDBOX"}
        values = {} if headroom is None else {"thermal_headroom": headroom}
        if (flags := read_heat(headroom, state)) is None:
            missing["throttle"] = "NO_SENSOR"
        else:
            values["throttle"] = flags
        if headroom is None:
            missing["thermal_headroom"] = "NO_SENSOR"
        alarm = None if state is None else state >= CRITICAL
        return Look(values, missing, (Reading("cpu", heat_alarm=alarm),))

    def heat_limit_c(self) -> None:
        return None

    def processor_brakes(self) -> int:
        return 0        # not counted here. The looks at the state of heat take its place

    def fans(self) -> dict[str, float]:
        return {}

    # ---- Power and memory ----

    def on_mains(self) -> bool | None:
        told = api.battery()
        return told["on_mains"] if told else None

    def battery_wh(self) -> None:
        return None

    def lid_closed(self) -> None:
        return None

    def memory_gb(self) -> tuple[float, float] | None:
        """Free for new programs, and all."""
        if told := api.memory():
            return told[0] / 1e9, told[1] / 1e9
        table = words(self._proc / "meminfo")
        free, total = kilobytes(table, "MemAvailable"), kilobytes(table, "MemTotal")
        return (free / 1e9, total / 1e9) if free is not None and total else None

    def swap_in_mb_s(self) -> float | None:
        """How fast this app's own memory comes back. Android hides the counters of the whole phone.

        A page that had to be waited for may also belong to a file. So only as much counts as was swapped out before."""
        now, out = self._clock(), kilobytes(words(self._proc / "self/status"), "VmSwap")
        told = text(self._proc / "self/stat")
        if out is None or told is None:
            return None
        faults, before = read_faults(told), self._swap
        self._swap = (now, faults, out)
        if before is None or now <= before[0]:
            return None
        back = min((faults - before[1]) * mmap.PAGESIZE, before[2])
        return round(back / 1e6 / (now - before[0]), 3)

    def machine(self) -> Look:
        """Battery and memory. The watchdog needs both."""
        memory, values, missing = self.memory_gb() or (None, None), {}, {}
        told = api.battery() if self.battery else None
        charge = told["charge_pct"] if told else None
        if charge is not None:
            values["charge_pct"] = charge
        else:
            missing["charge_pct"] = "NO_SENSOR" if self.battery else "NO_BATTERY"
        if (swapped := self.swap_in_mb_s()) is not None:
            values["swap_in_mb_s"] = swapped
        if memory[0] is not None:
            values["mem_used_gb"] = round(memory[1] - memory[0], 2)
        return Look(values, missing, (Reading(charge_pct=charge, on_mains=told["on_mains"] if told else None,
                                              memory_free_gb=memory[0], memory_total_gb=memory[1]),))

    # ---- The app's own storage ----

    def room(self) -> Reading:
        found = room(self.home)
        return Reading("ssd0", drive_free_gb=found.usable_gb, drive_total_gb=found.total_gb,
                       drive_read_only=found.read_only, drive_files_free=found.files_free)

    def drive(self) -> Look:
        return Look({}, {"temp_c": "SANDBOX"}, (self.room(),))

    def sources(self) -> list[Source]:
        return [Source("PowerManager", "cpu", self.cpu, every_s=HEAT_EVERY_S),
                Source("BatteryManager and ActivityManager", "machine", self.machine, every_s=MACHINE_EVERY_S),
                Source("statvfs", "ssd0", self.drive, every_s=1.0)]


def find_card() -> None:
    """Version 1.0 uses no graphics chip of a phone."""
    return None


def card_source(card) -> Source:
    raise LookupError("no graphics chip is used here")
