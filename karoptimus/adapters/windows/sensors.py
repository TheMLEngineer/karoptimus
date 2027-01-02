"""What Windows tells every user: clock, mains, battery, memory and drive. The processor's heat isn't part of it."""

import ctypes
import re
import statistics
import tempfile
from ctypes import wintypes
from pathlib import Path

from karoptimus.adapters.windows import api, storage, system
from karoptimus.adapters.windows.gpu import find_card
from karoptimus.engine.telemetry import Look, Source
from karoptimus.engine.watchdog import Reading
from karoptimus.runtime.room import room

__all__ = ["Sensors", "card_source", "find_card"]
UNKNOWN, NO_BATTERY = 255, 128
PAGE = 4096


class _Memory(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("load", wintypes.DWORD), *((name, ctypes.c_ulonglong) for name in (
        "total", "free", "paged_total", "paged_free", "virtual_total", "virtual_free", "extended"))]


def read_battery_report(text: str) -> tuple[float, float] | None:
    """What all batteries hold now, and what they held when they were new, in Wh. From powercfg /batteryreport /xml."""
    full, design = ([int(size) for size in re.findall(rf"<{name}>(\d+)</{name}>", text)]
                    for name in ("FullChargeCapacity", "DesignCapacity"))
    count = text.count("<Battery>") or len(design)
    full, design = sum(full[:count]), sum(design[:count])
    return (full / 1000, design / 1000) if full and design else None


def held_back(processor: list[float], zones: list[float]) -> list[str] | None:
    """Two counters in percent, 100 means nothing holds the processor back. The first one doesn't tell the reason,
    the second one is about heat only. A counter that isn't kept reads 0, and that says nothing."""
    processor, zones = ([share for share in shares if share > 0] for shares in (processor, zones))
    if not processor and not zones:
        return None
    return ["THERMAL"] if min(zones, default=100) < 100 else ["OTHER"] if min(processor, default=100) < 100 else []


def came_back(pages_a_s: float, file_share: float, before: float | None) -> float:
    """MB/s that came back from the page file.

    Windows counts these pages together with those of ordinary files that programs read through the memory. So they
    only count while the page file is growing, because that's when the memory is really too small."""
    return round(pages_a_s * PAGE / 1e6, 3) if before is not None and file_share > before + 1e-6 else 0.0


class Sensors:
    def __init__(self, home: Path | None = None):
        self.home = home or Path.home()
        self.battery = system.power().battery not in (UNKNOWN, NO_BATTERY) or None      # None: there is none
        self._paged = api.Counters(pages=r"\Memory\Pages Input/sec", file=r"\Paging File(_Total)\% Usage")
        self._page_file: float | None = None
        self._limits = api.Counters(processor=r"\Processor Information(_Total)\% Performance Limit",
                                    zones=r"\Thermal Zone Information(*)\% Passive Limit")

    # ---- Processor ----

    def cpu(self) -> Look:
        clocks = [clock for clock in system.clocks_mhz() if clock]
        values, missing = {}, {"temp_c": "PRIVILEGE", "power_w": "PRIVILEGE"}
        if clocks:
            values["clock_mhz"] = round(statistics.median(clocks))
        else:
            missing["clock_mhz"] = "NO_SENSOR"
        told = self._limits.read()
        held = held_back(*(list(told.get(name, {}).values()) for name in ("processor", "zones")))
        if held is None:
            missing["throttle"] = "NO_SENSOR"
        else:
            values["throttle"] = held
        return Look(values, missing, (Reading("cpu"),))

    def heat_limit_c(self) -> None:
        return None

    def processor_brakes(self) -> int:
        """Windows keeps this for administrators. Test CPU-04 shows a brake by its true clock."""
        return 0

    def fans(self) -> dict[str, float]:
        return {}

    # ---- Power, lid, memory ----

    def on_mains(self) -> bool | None:
        mains = system.power().mains
        return None if mains == UNKNOWN else mains == 1

    def battery_wh(self) -> tuple[float, float] | None:
        told = api.powershell(
            "$f = (Get-CimInstance -Namespace root/wmi BatteryFullChargedCapacity | "
            "Measure-Object FullChargedCapacity -Sum).Sum; $d = (Get-CimInstance -Namespace root/wmi BatteryStaticData "
            "| Measure-Object DesignedCapacity -Sum).Sum; \"$f $d\"")
        numbers = [int(word) for word in (told or "").split() if word.isdigit()]
        if len(numbers) == 2 and all(numbers):
            return numbers[0] / 1000, numbers[1] / 1000
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "battery.xml"
            try:
                api.tool("powercfg.exe", "/batteryreport", "/xml", "/output", str(report))
                return read_battery_report(report.read_text(encoding="utf-8-sig", errors="replace"))
            except OSError:
                return None

    def lid_closed(self) -> bool | None:
        return None         # Windows only tells programs with a window, and only when it changes

    def memory_gb(self) -> tuple[float, float] | None:
        """Free for new programs, and all."""
        told = _Memory(ctypes.sizeof(_Memory))
        if not api.function("kernel32", "GlobalMemoryStatusEx", wintypes.BOOL, ctypes.c_void_p)(ctypes.byref(told)):
            return None
        return told.free / 1e9, told.total / 1e9

    def swap_in_mb_s(self) -> float | None:
        told = self._paged.read()
        pages, share = (next(iter(told.get(name, {}).values()), None) for name in ("pages", "file"))
        if pages is None:
            return None
        before, self._page_file = self._page_file, share or 0.0
        return came_back(pages, self._page_file, before)

    def machine(self) -> Look:
        """Battery and memory. The watchdog needs both."""
        now, memory, values, missing = system.power(), self.memory_gb() or (None, None), {}, {}
        charge = float(now.percent) if self.battery and now.percent <= 100 else None
        if charge is not None:
            values["charge_pct"] = charge
        else:
            missing["charge_pct"] = "NO_SENSOR" if self.battery else "NO_BATTERY"
        if (swapped := self.swap_in_mb_s()) is not None:
            values["swap_in_mb_s"] = swapped
        if memory[0] is not None:
            values["mem_used_gb"] = round(memory[1] - memory[0], 2)
        return Look(values, missing, (Reading(charge_pct=charge, on_mains=self.on_mains(), memory_free_gb=memory[0],
                                              memory_total_gb=memory[1], lid_closed=None),))

    # ---- Drive ----

    def room(self) -> Reading:
        found = room(self.home)
        return Reading("ssd0", drive_free_gb=found.usable_gb, drive_total_gb=found.total_gb,
                       drive_read_only=found.read_only, drive_files_free=found.files_free)

    def drive(self) -> Look:
        readings, heat = [self.room()], storage.drive_heat()
        if heat is None:
            return Look({}, {"temp_c": "NO_SENSOR"}, tuple(readings))
        return Look({"temp_c": heat[0]}, {}, (*readings, Reading("ssd0", temp_c=heat[0], temp_limit_c=heat[1])))

    def sources(self) -> list[Source]:
        return [Source("CallNtPowerInformation", "cpu", self.cpu), Source("Win32 memory and power", "machine",
                                                                          self.machine),
                Source("Win32 storage", "ssd0", self.drive, every_s=1.0)]


def card_source(card) -> Source:
    limits = card.heat_limits()

    def ask() -> Look:
        values, missing = card.look()
        missing |= dict.fromkeys(("aer_correctable", "aer_uncorrectable"), "NO_SENSOR")     # the System log has them
        return Look(values, missing, (Reading("gpu0", temp_c=values.get("temp_c"), temp_limit_c=limits.stop_c,
                                              shutdown_c=limits.shutdown_c),))
    return Source("pynvml" if limits.stop_c else "Windows PDH", "gpu0", ask, every_s=0.0 if limits.stop_c else 1.0)
