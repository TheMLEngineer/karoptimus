"""The workbench of one run on Linux: sensors, card, model and everything else that several tests share.

A test is a function that takes the bench and returns `Found`. It registers itself with `@probe("CPU-02")`.
"""

import importlib
import importlib.metadata
import platform
import shutil
from collections.abc import Callable
from pathlib import Path

from karoptimus import __version__
from karoptimus.adapters.base import Found, NotChecked
from karoptimus.adapters.linux.card import Card, NoCard
from karoptimus.adapters.linux.files import text
from karoptimus.adapters.linux.nvidia import NoNvidia, Nvidia
from karoptimus.adapters.linux.sensors import Sensors, card_source, words

PROBES: dict[str, Callable[["Linux"], Found]] = {}
MODULES = ("readings", "processor")
FIRST, LAST = ("PWR-01", "SSD-01"), ("COOL-03", "SYS-03")   # health before writes, and what looks back at the run
ON_CARD = ("GPU", "VRAM", "PCIE", "AI", "TRAIN", "MIX", "COOL")


def probe(test_id: str) -> Callable:
    def register(function: Callable[["Linux"], Found]) -> Callable:
        if test_id in PROBES:
            raise ValueError(f"{test_id} is registered twice")
        PROBES[test_id] = function
        return function
    return register


class Linux:
    name, platform = "linux", "linux"

    def __init__(self) -> None:
        for module in MODULES:
            importlib.import_module(f"karoptimus.adapters.linux.probes.{module}")
        self.sensors = Sensors()
        try:
            self.nvidia: Nvidia | None = Nvidia()
        except NoNvidia:
            self.nvidia = None
        self.run = None
        self.started, self.brakes_before = 0.0, 0
        self._card: Card | None = None

    def attach(self, run) -> None:
        self.run, self.started = run, run.sidecar.now()
        self.brakes_before = self.sensors.processor_brakes()

    def sources(self) -> list:
        return [*self.sensors.sources(), *([card_source(self.nvidia)] if self.nvidia else [])]

    def card(self) -> Card:
        if self._card is None:
            try:
                self._card = Card(half_floats=True)
            except NoCard as error:
                raise NotChecked("NO_GPU", str(error)) from error
        return self._card

    # ---- What the runner asks ----

    def has_graphics(self) -> bool:
        return self.nvidia is not None

    def power_saver(self) -> bool | None:
        profile = text(Path("/sys/firmware/acpi/platform_profile"))
        return None if profile is None else profile in ("low-power", "quiet", "cool")

    def speed_must_wait(self) -> bool:
        return self.sensors.on_mains() is False or self.power_saver() is True

    def order(self, test_ids: list[str]) -> list[str]:
        return sorted(test_ids, key=lambda test_id: (FIRST + (test_id,)).index(test_id) if test_id in FIRST
                      else len(FIRST) + 1 + LAST.index(test_id) if test_id in LAST else len(FIRST))

    def loads(self, test_id: str) -> tuple[str, ...]:
        return ("gpu0",) if self.nvidia and test_id.split("-")[0] in ON_CARD else ()

    def probe(self, test_id: str) -> Found:
        if test_id not in PROBES:
            raise NotChecked("NO_ADAPTER", "not built yet")
        return PROBES[test_id](self)

    # ---- What the report says about the machine ----

    def describe(self) -> dict:
        memory, told = self.sensors.memory_gb(), {}
        if self.nvidia:
            size = self.nvidia.memory_gb()
            told = {"name": self.nvidia.name(), "vram_gb": round(size[1], 1) if size else None,
                    "ecc": self.nvidia.get("nvmlDeviceGetEccMode") is not None,
                    "pcie_gen_max": self.nvidia.get("nvmlDeviceGetMaxPcieLinkGeneration"),
                    "pcie_lanes_max": self.nvidia.get("nvmlDeviceGetMaxPcieLinkWidth")}
        return {"os": f"{self._system()}, Linux {platform.release()}", "cpu": self._processor(),
                "ram_gb": round(memory[1], 1) if memory else 0, "gpus": [told] if told else [],
                "storage": [f"{shutil.disk_usage(Path.home()).total / 1e9:.0f} GB"],
                "drivers": {name: version for name, version in self.versions().items() if name in ("gpu", "vbios")}}

    @staticmethod
    def _system() -> str:
        for line in (text(Path("/etc/os-release")) or "").splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip('"')
        return "Linux"

    @staticmethod
    def _processor() -> str:
        for line in (text(Path("/proc/cpuinfo")) or "").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
        return platform.machine()

    def versions(self) -> dict[str, str]:
        """Everything whose change could explain a different result."""
        found = {"kernel": platform.release(), "system": self._system(), "karoptimus": __version__,
                 "bios": text(Path("/sys/class/dmi/id/bios_version")),
                 "microcode": words_of_first_core().get("microcode")}
        if self.nvidia:
            driver = self.nvidia.nvml.nvmlSystemGetDriverVersion()
            found |= {"gpu": driver.decode() if isinstance(driver, bytes) else driver,
                      "vbios": self.nvidia.get("nvmlDeviceGetVbiosVersion")}
        for package in ("wgpu", "llama-cpp-python", "numpy"):
            try:
                found[package] = importlib.metadata.version(package)
            except importlib.metadata.PackageNotFoundError:
                continue
        return {name: str(version) for name, version in found.items() if version}

    def close(self) -> None:
        if self._card:
            self._card.close()
        if self.nvidia:
            self.nvidia.close()


def words_of_first_core() -> dict[str, str]:
    return words(Path("/proc/cpuinfo"))

