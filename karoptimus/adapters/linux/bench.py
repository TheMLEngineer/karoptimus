"""The workbench of one run on Linux: sensors, card, model and everything else that several tests share.

A test is a function that takes the bench and returns `Found`. It registers itself with `@probe("CPU-02")`.
"""

import importlib
import importlib.metadata
import os
import platform
import shutil
import time
from collections.abc import Callable
from pathlib import Path

from karoptimus import __version__
from karoptimus.adapters.base import Found, NotChecked
from karoptimus.adapters.linux import models
from karoptimus.adapters.linux.card import Card, NoCard
from karoptimus.adapters.linux.engine import Engine, NoEngine
from karoptimus.adapters.linux.files import text
from karoptimus.adapters.linux.nvidia import NoNvidia, Nvidia
from karoptimus.adapters.linux.sensors import Sensors, card_source, link_errors, words

PROBES: dict[str, Callable[["Linux"], Found]] = {}
MODULES = ("readings", "processor", "host", "heat", "power", "graphics", "circuits", "roads", "drive", "network",
           "ai", "chat", "training", "together", "past")
# Health before writes and room before a load come first. What looks back at the run comes last.
FIRST, LAST = ("PWR-01", "SSD-01", "VRAM-01"), ("COOL-03", "SYS-03")
LATE = ("CPU-06", "PWR-02", "COOL-01", "COOL-02", "COOL-04", "COOL-05", "COOL-06", "MIX-03", "MIX-01", "MIX-05")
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
        self.pid = os.getpid()
        self.shorter = 1.0      # below 1 all long tests take less time, and their coverage says so
        self.heat = None        # the one heat run, see probes/heat.py
        self._card: Card | None = None
        self._engine: Engine | None = None
        self._header: models.Header | None = None

    def attach(self, run) -> None:
        self.run, self.started = run, run.sidecar.now()
        self.started_epoch = time.time()
        self.link_errors_before = self.link_errors()
        self.brakes_before = self.sensors.processor_brakes()
        self.fans_before = self.sensors.fans()
        self.boot = self.boot_id()

    def boot_id(self) -> str:
        return text(Path("/proc/sys/kernel/random/boot_id")) or ""

    def sources(self) -> list:
        return [*self.sensors.sources(), *([card_source(self.nvidia)] if self.nvidia else [])]

    def link_errors(self) -> dict[str, int]:
        """Of all PCIe devices together. The drive sits on this bus too."""
        total = {"aer_correctable": 0, "aer_uncorrectable": 0}
        for device in Path("/sys/bus/pci/devices").glob("*"):
            for name, count in link_errors(device).items():
                total[name] += count
        return total

    def card(self) -> Card:
        if self._card is None:
            try:
                self._card = Card(half_floats=True)
            except NoCard as error:
                raise NotChecked("NO_GPU", str(error)) from error
        return self._card

    def lasting(self, seconds: float) -> float:
        return max(1.0, round(seconds * self.shorter, 1))

    def pci_folder(self) -> Path:
        return Path("/sys/bus/pci/devices") / self.nvidia.pci_address()

    def drive_bus(self) -> str:
        """nvme or sata, for the drive that holds the home folder."""
        number_ = os.stat(Path.home()).st_dev
        device = Path(f"/sys/dev/block/{os.major(number_)}:{os.minor(number_)}").resolve()
        return "nvme" if "nvme" in str(device) else "sata"

    def cache_bytes(self) -> int:
        """The largest cache of the processor."""
        sizes = [text(file) or "" for file in Path("/sys/devices/system/cpu/cpu0/cache").glob("index*/size")]
        return max((int(size[:-1]) * 1024 for size in sizes if size.endswith("K")), default=32 * 1024 ** 2)

    def model_gb(self) -> float:
        """The size of the model, or of the reference model while none is here."""
        try:
            return (self.header().file_bytes + self.header().cache_bytes()) / 1e9
        except NotChecked:
            return models.SIZE / 1e9

    def model(self) -> Path:
        """The model that the user named, or the small reference model."""
        if self.run.model:
            return self.run.model
        found = models.cached()
        if found is None and self.run.download:
            found = models.fetch(go_on=self.run.go_on)
        if found is None:
            raise NotChecked("USER_SKIPPED", "no model here. Name one with --model or use --download-ref-model")
        return found

    def model_name(self) -> str:
        return self.model().name

    def header(self) -> models.Header:
        if self._header is None:
            self._header = models.read_header(self.model())
        return self._header

    def engine(self) -> Engine:
        if self._engine is None:
            try:
                self._engine = Engine(self.model())
            except NoEngine as error:
                raise NotChecked("USER_SKIPPED", str(error)) from error
        return self._engine

    # ---- What the runner asks ----

    def has_graphics(self) -> bool:
        return self.nvidia is not None

    def power_saver(self) -> bool | None:
        profile = text(Path("/sys/firmware/acpi/platform_profile"))
        return None if profile is None else profile in ("low-power", "quiet", "cool")

    def speed_must_wait(self) -> bool:
        return self.sensors.on_mains() is False or self.power_saver() is True

    def order(self, test_ids: list[str]) -> list[str]:
        """The tests that make the machine hot come late, so that they don't slow the others down."""
        fixed = (*FIRST, None, *LATE, *LAST)
        return sorted(test_ids, key=lambda test_id: fixed.index(test_id if test_id in fixed else None))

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
        if self._engine:
            self._engine.close()
        if self._card:
            self._card.close()
        if self.nvidia:
            self.nvidia.close()


def words_of_first_core() -> dict[str, str]:
    return words(Path("/proc/cpuinfo"))

