"""The graphics card on Windows. NVIDIA's own library where it's there. For all others the counters of Windows, which
tell how busy a card is and who holds its memory, but neither heat nor power."""

import re

from karoptimus.adapters.shared.nvidia import HeatLimits, NoNvidia, Nvidia
from karoptimus.adapters.windows import api

CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"       # all display adapters
UNKNOWN = ("temp_c", "power_w", "clock_mhz", "mem_clock_mhz", "pcie_gen", "pcie_lanes", "pcie_replays",
           "ecc_corrected", "ecc_uncorrected", "throttle")
LEAST_GB = 2.0      # a processor's own graphics borrows the computer's memory and has less than this for itself


def memory_by_pid(told: dict[str, float]) -> dict[int, float]:
    """The names begin with the number of the program: pid_1234_luid_0x0_0xABCD_phys_0. Most hold nothing."""
    held: dict[int, float] = {}
    for name, size in told.items():
        if size and (found := re.match(r"pid_(\d+)_", name)):
            held[int(found[1])] = held.get(int(found[1]), 0) + size / 1e9
    return held


class _Memory:
    """Who holds how much of the cards' own memory."""

    def __init__(self) -> None:
        self._counters = api.Counters(programs=r"\GPU Process Memory(*)\Dedicated Usage",
                                      card=r"\GPU Adapter Memory(*)\Dedicated Usage",
                                      busy=r"\GPU Engine(*)\Utilization Percentage")

    def read(self) -> dict[str, dict[str, float]]:
        return self._counters.read()

    def close(self) -> None:
        self._counters.close()


class NvidiaOnWindows(Nvidia):
    """The driver knows who is on the card, but under Windows not how much each one holds. Windows itself knows that."""

    def __init__(self, index: int = 0):
        super().__init__(index)
        self._memory = _Memory()

    def programs(self) -> dict[int, float]:
        return super().programs() | memory_by_pid(self._memory.read().get("programs", {}))

    def close(self) -> None:
        self._memory.close()
        super().close()


class OtherCard:
    """A card of another maker. Its tests run through WebGPU, and its missing sensors are called missing."""

    shares_memory = False       # only cards with memory of their own are accepted

    def __init__(self, name: str, size_gb: float, driver: str | None):
        self._name, self._size_gb, self._driver, self._memory = name, size_gb, driver, _Memory()

    def name(self) -> str:
        return self._name

    def look(self) -> tuple[dict, dict]:
        told, missing = self._memory.read(), dict.fromkeys(UNKNOWN, "NO_SENSOR")
        busy = [share for engine, share in told.get("busy", {}).items() if engine.endswith(("_3D", "_Compute"))]
        values = {}
        if busy:
            values["util_pct"] = round(min(100.0, sum(busy)))
        else:
            missing["util_pct"] = "NO_SENSOR"
        if card := told.get("card"):
            values["mem_used_gb"] = round(max(card.values()) / 1e9, 3)
        else:
            missing["mem_used_gb"] = "NO_SENSOR"
        return values, missing

    def heat_limits(self) -> HeatLimits:
        return HeatLimits(None, None)

    def memory_gb(self) -> tuple[float, float] | None:
        """Free and total."""
        used = self._memory.read().get("card")
        return (max(0.0, self._size_gb - max(used.values()) / 1e9), self._size_gb) if used else None

    def programs(self) -> dict[int, float]:
        return memory_by_pid(self._memory.read().get("programs", {}))

    def replays(self) -> None:
        return None

    def describe(self) -> dict:
        return {"name": self._name, "vram_gb": round(self._size_gb, 1), "ecc": False, "pcie_gen_max": None,
                "pcie_lanes_max": None}

    def versions(self) -> dict[str, str | None]:
        return {"gpu": self._driver}

    def close(self) -> None:
        self._memory.close()


def adapters() -> list[tuple[str, float, str | None]]:
    """Name, memory in GB and driver of every card with memory of its own."""
    found = []
    for key in api.subkeys(CLASS):
        size = api.registry(rf"{CLASS}\{key}", "HardwareInformation.qwMemorySize")
        if isinstance(size, int) and size / 1e9 >= LEAST_GB:
            found.append((str(api.registry(rf"{CLASS}\{key}", "DriverDesc") or "graphics card"), size / 1e9,
                          api.registry(rf"{CLASS}\{key}", "DriverVersion")))
    return found


def find_card() -> Nvidia | OtherCard | None:
    try:
        return NvidiaOnWindows()
    except NoNvidia:
        pass
    others = adapters()
    return OtherCard(*others[0]) if others else None
