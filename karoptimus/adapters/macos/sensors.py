"""What macOS tells every user: the state of heat in words, mains, battery, lid, memory and room on the drive."""

import ctypes
import plistlib
import re
import struct
import time
from collections.abc import Callable
from pathlib import Path

from karoptimus.adapters.macos import api, metal
from karoptimus.engine.telemetry import Look, Source
from karoptimus.engine.watchdog import Reading
from karoptimus.runtime.room import room

TOOL_EVERY_S = 2.0      # each question to pmset or ioreg starts a program. Nobody needs that ten times a second
SERIOUS = 2             # nominal 0, fair 1, serious 2, critical 3. From "serious" on the system slows the chips down


def read_mains(told: str) -> bool | None:
    """The first line of `pmset -g batt`."""
    found = re.search(r"Now drawing from '(.+?)'", told)
    return found[1] == "AC Power" if found else None


def read_charge(told: str) -> float | None:
    found = re.search(r"InternalBattery.*?(\d+)%", told)
    return float(found[1]) if found else None


def read_speed_limit(told: str) -> int | None:
    """`pmset -g therm`: how much of its speed the processor may use. None while nothing has been recorded."""
    found = re.search(r"CPU_Speed_Limit\s*=\s*(\d+)", told)
    return int(found[1]) if found else None


def read_battery(told: bytes) -> tuple[float, float] | None:
    """What a full battery holds now, and what it held when it was new. It counts charge, so the volts of this moment
    make watt-hours of it. Their quotient doesn't depend on that."""
    try:
        batteries = plistlib.loads(told) if told else []
    except (plistlib.InvalidFileException, ValueError):
        return None
    for battery in batteries:
        full = battery.get("AppleRawMaxCapacity") or battery.get("NominalChargeCapacity")
        design, millivolts = battery.get("DesignCapacity"), battery.get("Voltage")
        if full and design and millivolts:
            return full * millivolts / 1e6, design * millivolts / 1e6
    return None


def read_lid(told: str) -> bool | None:
    found = re.search(r'"AppleClamshellState" = (Yes|No)', told)
    return found[1] == "Yes" if found else None


def read_memory(told: bytes, page: int) -> tuple[float, int]:
    """Free GB and all pages that ever came back from the drive, from the kernel's own counters. What programs haven't
    used for a while is given to a new one, so it counts as free."""
    fields = struct.unpack_from("<4I9Q2I4Q4IQ", told)
    return (fields[0] + fields[2]) * page / 1e9, fields[17]


class Sensors:
    def __init__(self, home: Path | None = None, clock: Callable[[], float] = time.monotonic):
        self.home, self._clock = home or Path.home(), clock
        self._told: dict[tuple[str, ...], tuple[float, str]] = {}
        self._swap: tuple[float, int] | None = None
        self.battery = read_charge(self._ask("/usr/bin/pmset", "-g", "batt")) is not None or None   # None: no battery

    def _ask(self, *command: str) -> str:
        now, known = self._clock(), self._told.get(command)
        if known is None or now - known[0] >= TOOL_EVERY_S:
            known = self._told[command] = (now, api.text(*command, timeout=10))
        return known[1]

    # ---- Processor ----

    def slowed_down(self) -> bool | None:
        """Does the system hold the chips back because of heat? None if it doesn't say."""
        state = api.machine_info("thermalState", ctypes.c_long)
        limit = read_speed_limit(self._ask("/usr/bin/pmset", "-g", "therm"))
        if state is None and limit is None:
            return None
        return (state or 0) >= SERIOUS or (limit is not None and limit < 100)

    def cpu(self) -> Look:
        missing = {"temp_c": "NO_SENSOR", "clock_mhz": "PRIVILEGE", "power_w": "PRIVILEGE"}
        slow = self.slowed_down()
        if slow is None:
            return Look({}, missing | {"throttle": "NO_SENSOR"}, (Reading("cpu"),))
        return Look({"throttle": ["THERMAL"] if slow else []}, missing, (Reading("cpu"),))

    def heat_limit_c(self) -> None:
        return None

    def processor_brakes(self) -> int:
        return 0        # not counted here. The looks at the state of heat take its place

    def fans(self) -> dict[str, float]:
        return {}

    # ---- Power, lid, memory ----

    def on_mains(self) -> bool | None:
        return read_mains(self._ask("/usr/bin/pmset", "-g", "batt"))

    def battery_wh(self) -> tuple[float, float] | None:
        return read_battery(api.text("/usr/sbin/ioreg", "-r", "-c", "AppleSmartBattery", "-a").encode())

    def lid_closed(self) -> bool | None:
        return read_lid(self._ask("/usr/sbin/ioreg", "-r", "-k", "AppleClamshellState", "-d", "1"))

    def _memory(self) -> tuple[float, int] | None:
        size, told = ctypes.c_uint32(38), ctypes.create_string_buffer(38 * 4)
        host = api.libc("mach_host_self", ctypes.c_uint32)()
        wrong = api.libc("host_statistics64", ctypes.c_int, ctypes.c_uint32, ctypes.c_int, ctypes.c_void_p,
                         ctypes.c_void_p)(host, 4, told, ctypes.byref(size))
        return None if wrong else read_memory(told.raw, api.number("hw.pagesize") or 16384)

    def memory_gb(self) -> tuple[float, float] | None:
        """Free for new programs, and all."""
        found, total = self._memory(), api.number("hw.memsize")
        return (found[0], total / 1e9) if found and total else None

    def swap_in_mb_s(self) -> float | None:
        """How fast memory comes back from the drive. The first look has nothing to compare with."""
        found, now = self._memory(), self._clock()
        if found is None:
            return None
        before, self._swap = self._swap, (now, found[1])
        if before is None or now <= before[0]:
            return None
        return round((found[1] - before[1]) * (api.number("hw.pagesize") or 16384) / 1e6 / (now - before[0]), 3)

    def machine(self) -> Look:
        """Battery, lid and memory. The watchdog needs all three."""
        memory, values, missing = self.memory_gb() or (None, None), {}, {}
        charge = read_charge(self._ask("/usr/bin/pmset", "-g", "batt")) if self.battery else None
        if charge is not None:
            values["charge_pct"] = charge
        else:
            missing["charge_pct"] = "NO_SENSOR" if self.battery else "NO_BATTERY"
        if (swapped := self.swap_in_mb_s()) is not None:
            values["swap_in_mb_s"] = swapped
        if memory[0] is not None:
            values["mem_used_gb"] = round(memory[1] - memory[0], 2)
        return Look(values, missing, (Reading(charge_pct=charge, on_mains=self.on_mains(), memory_free_gb=memory[0],
                                              memory_total_gb=memory[1], lid_closed=self.lid_closed()),))

    # ---- Drive ----

    def room(self) -> Reading:
        found = room(self.home)
        return Reading("ssd0", drive_free_gb=found.usable_gb, drive_total_gb=found.total_gb,
                       drive_read_only=found.read_only, drive_files_free=found.files_free)

    def drive(self) -> Look:
        return Look({}, {"temp_c": "NO_SENSOR"}, (self.room(),))

    def sources(self) -> list[Source]:
        return [Source("NSProcessInfo and pmset", "cpu", self.cpu), Source("mach and pmset", "machine", self.machine),
                Source("statvfs", "ssd0", self.drive, every_s=1.0)]


def find_card() -> metal.MacCard | None:
    device = metal.find_device()
    return metal.MacCard(device, Sensors().memory_gb) if device else None


def card_source(card) -> Source:
    def ask() -> Look:
        values, missing = card.look()
        return Look(values, missing | {"aer_correctable": "NO_LINK", "aer_uncorrectable": "NO_LINK"},
                    (Reading("gpu0"),))
    return Source("ioreg", "gpu0", ask, every_s=1.0)
