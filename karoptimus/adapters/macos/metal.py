"""Apple's graphics chip. It has no memory of its own: Metal says how much of the common one it may use."""

import ctypes
import plistlib

from karoptimus.adapters.macos import api
from karoptimus.adapters.shared.nvidia import HeatLimits

METAL = "/System/Library/Frameworks/Metal.framework/Metal"
UNKNOWN = {"temp_c": "NO_SENSOR", "power_w": "PRIVILEGE", "clock_mhz": "PRIVILEGE", "mem_clock_mhz": "NO_SENSOR",
           "pcie_gen": "NO_LINK", "pcie_lanes": "NO_LINK", "pcie_replays": "NO_LINK", "ecc_corrected": "NO_SENSOR",
           "ecc_uncorrected": "NO_SENSOR", "throttle": "NO_SENSOR"}


def read_statistics(told: bytes) -> dict[str, int]:
    """What `ioreg` prints about the graphics chip: how busy it is, and how much memory it uses."""
    try:
        chips = plistlib.loads(told) if told else []
    except (plistlib.InvalidFileException, ValueError):
        return {}
    for chip in chips if isinstance(chips, list) else [chips]:
        if isinstance(found := chip.get("PerformanceStatistics"), dict):
            return {name: value for name, value in found.items() if isinstance(value, int)}
    return {}


def _statistics() -> dict[str, int]:
    for kind in ("IOGPU", "IOAccelerator"):
        told = api.text("/usr/sbin/ioreg", "-r", "-c", kind, "-d", "1", "-a", timeout=10)
        if found := read_statistics(told.encode()):
            return found
    return {}


class MacCard:
    shares_memory = True        # macOS clears its caches while the chip takes memory, so free memory proves nothing

    def __init__(self, device: int, available):
        """`available` tells the free memory of the whole machine: nobody gets more than that."""
        self._device, self._available = device, available

    def name(self) -> str:
        told = api.send(api.send(self._device, "name"), "UTF8String", ctypes.c_char_p)
        return told.decode() if told else "Apple graphics"

    def limit_gb(self) -> float:
        """What the chip may use: the owner's own setting, else what Metal recommends."""
        for setting in ("iogpu.wired_limit_mb", "debug.iogpu.wired_limit"):
            if size := api.number(setting):
                return size * 1024 ** 2 / 1e9 if setting.endswith("_mb") else size / 1e9
        return (api.send(self._device, "recommendedMaxWorkingSetSize", ctypes.c_uint64) or 0) / 1e9

    def look(self) -> tuple[dict, dict]:
        told, missing = _statistics(), dict(UNKNOWN)
        values = {"util_pct": told.get("Device Utilization %"), "mem_used_gb": told.get("In use system memory")}
        missing |= {name: "NO_SENSOR" for name, value in values.items() if value is None}
        values = {name: value for name, value in values.items() if value is not None}
        if "mem_used_gb" in values:
            values["mem_used_gb"] = round(values["mem_used_gb"] / 1e9, 3)
        return values, missing

    def heat_limits(self) -> HeatLimits:
        return HeatLimits(None, None)

    def memory_gb(self) -> tuple[float, float] | None:
        """Free and total. All programs share this memory, so the smaller one of two limits counts."""
        total, machine = self.limit_gb(), self._available()
        if not total or machine is None:
            return None
        return max(0.0, min(total - _statistics().get("In use system memory", 0) / 1e9, machine[0])), total

    def programs(self) -> dict[int, float]:
        """macOS counts this memory with the rest of each program."""
        return {}

    def replays(self) -> None:
        return None

    def describe(self) -> dict:
        return {"name": self.name(), "vram_gb": round(self.limit_gb(), 1), "ecc": False, "pcie_gen_max": None,
                "pcie_lanes_max": None}

    def versions(self) -> dict[str, str | None]:
        return {"gpu": api.words("kern.osversion")}        # the driver is part of the system

    def close(self) -> None:
        api.send(self._device, "release", None)
        self._device = 0


def find_device() -> int | None:
    """None in a session without a screen or in a sandbox. Metal then gives nil, and nil must never be asked."""
    try:
        return api.function(METAL, "MTLCreateSystemDefaultDevice", ctypes.c_void_p)() or None
    except (OSError, AttributeError):
        return None
