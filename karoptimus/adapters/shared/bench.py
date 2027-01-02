"""The workbench of one run: sensors, card, model and everything else that several tests share.

A test is a function that takes the bench and returns `Found`. It registers itself with `@probe("CPU-02")` for every
system, or with `@probe("COOL-03", "macos")` for one system that needs another way to the same answer.
"""

import importlib
import importlib.metadata
import os
import shutil
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from karoptimus import __version__
from karoptimus.adapters.base import Found, NotChecked
from karoptimus.adapters.shared import models
from karoptimus.adapters.shared.card import Card, NoCard
from karoptimus.adapters.shared.engine import Engine, NoEngine
from karoptimus.probe import capabilities
from karoptimus.runtime.assets import COSTS

OFFLINE = "offline, as asked"
PROBES: dict[str, Callable[["Bench"], Found]] = {}
OWN_WAYS: dict[tuple[str, str], Callable[["Bench"], Found]] = {}        # (system, test): what replaces the shared way
MODULES = ("readings", "processor", "host", "heat", "power", "graphics", "circuits", "roads", "drive", "network",
           "ai", "chat", "training", "together", "past")
# Health before writes and room before a load come first. What looks back at the run comes last.
FIRST, LAST = ("PWR-01", "SSD-01", "VRAM-01"), ("COOL-03", "SYS-03")
LATE = ("CPU-06", "PWR-02", "COOL-01", "COOL-02", "COOL-04", "COOL-05", "COOL-06", "MIX-03", "MIX-01", "MIX-05")
ON_CARD = ("GPU", "VRAM", "PCIE", "AI", "TRAIN", "MIX", "COOL")


def probe(test_id: str, system: str | None = None) -> Callable:
    def register(function: Callable[["Bench"], Found]) -> Callable:
        book, key = (PROBES, test_id) if system is None else (OWN_WAYS, (system, test_id))
        if key in book:
            raise ValueError(f"{key} is registered twice")
        book[key] = function
        return function
    return register


class Bench:
    """One class for each system fills in the rest: `name`, the sensors, and what only that system knows."""
    name = platform = ""
    system = None                   # the module with cores, memory and programs
    own_modules: tuple[str, ...] = ()
    errors_from = "the system log"      # where SYS-03 looks, for the report
    rated_ram = "the rated speed of the memory can't be read"       # said when a run has only itself to compare with
    less: dict[str, str] = {}       # test: what this system never tells, in words. Each line then says RUN:LIMITED
    # What a small device does with less. A phone fills in its own numbers.
    ram_most_gb, ram_least_gb, ram_left_gb, ram_left_share = 12.0, 0.5, 2.0, 0.1
    file_gb, chat_tokens = 4.0, 16384
    quick: dict[str, dict[str, int]] = {}       # test: smaller numbers for the quick check, on a device that is slow
    speed_waits = "speed is judged only on mains and without a power saver"
    engine_kind = Engine
    on_card = True                  # the model runs on a graphics chip
    ai_inside = False               # the AI has no program of its own and runs inside this one
    everything = "processor, card, main memory and drive"

    def __init__(self) -> None:
        for module in MODULES:
            importlib.import_module(f"karoptimus.adapters.shared.probes.{module}")
        for module in self.own_modules:
            importlib.import_module(f"karoptimus.adapters.{self.platform}.probes.{module}")
        parts = importlib.import_module(f"karoptimus.adapters.{self.platform}.sensors")
        self.sensors, self.gpu = parts.Sensors(), parts.find_card()
        self._card_source = parts.card_source
        self.run = None
        self.started, self.brakes_before = 0.0, 0
        self.pid = os.getpid()
        self.shorter = 1.0      # below 1 all long tests take less time, and their coverage says so
        self.heat = None        # the one heat run, see probes/heat.py
        self._card: Card | None = None
        self._engine: Engine | None = None
        self._header: models.Header | None = None

    def attach(self, run) -> None:
        self.link_errors_before = self.link_errors()
        self.run, self.started = run, run.sidecar.now()
        self.started_epoch = time.time()
        self.brakes_before = self.sensors.processor_brakes()
        self.fans_before = self.sensors.fans()
        self.boot = self.boot_id()

    def boot_id(self) -> str:
        return self.system.boot_id()

    def sources(self) -> list:
        return [*self.sensors.sources(), *([self._card_source(self.gpu)] if self.gpu else [])]

    def link_errors(self) -> dict[str, int]:
        """What the system has counted on all links together: since its start, or since the start of this run."""
        return {"aer_correctable": 0, "aer_uncorrectable": 0}

    def link_limits(self) -> tuple[int, int]:
        """Lanes and generation that both ends of the card's link can do."""
        raise NotChecked("NO_LINK", "no card that tells about its link")

    def card(self) -> Card:
        if self._card is None:
            try:
                self._card = Card(half_floats=True)
            except NoCard as error:
                raise NotChecked("NO_GPU", str(error)) from error
        return self._card

    def ai_memory_gb(self) -> tuple[float, float]:
        """Free and all memory of the chip that runs the model."""
        if not self.gpu:
            self.card()        # says NO_GPU if there's none at all
            raise NotChecked("NO_SENSOR", "the card doesn't tell how much memory is free")
        return self.gpu.memory_gb()

    def ai_held_gb(self) -> float | None:
        return importlib.import_module("karoptimus.adapters.shared.probes.chat").held_gb(self.gpu)

    def metered(self) -> bool | None:
        """Does the line cost money by the megabyte? None: this system doesn't say."""
        return None

    def sent_bytes(self) -> int | None:
        """What this program has sent so far, if the system counts it for each program."""
        return None

    def multiply(self, a, b):
        """A product on all cores. NumPy's own library spreads it."""
        return a @ b

    def bursts(self):
        """Exact products in short bursts on the graphics chip."""
        return importlib.import_module("karoptimus.adapters.shared.probes.circuits").Bursts(self)

    def called(self, name: str) -> str:
        """How a report names a program of somebody else. Which ones run here is nobody's business if the person says
        so. The gigabytes stay, because the forecast needs them."""
        return name if self.run.name_programs else "a program"

    def numbers(self, test_id: str, **usual: int) -> dict[str, int]:
        """How often and how much a test asks."""
        return usual | (self.quick.get(test_id, {}) if self.run.level == "L1_SMOKE" else {})

    def lasting(self, seconds: float) -> float:
        return max(1.0, round(seconds * self.shorter, 1))

    def cache_bytes(self) -> int:
        return self.system.cache_bytes() or 32 * 1024 ** 2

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
            if self.run.offline:
                raise NotChecked("USER_SKIPPED", f"{OFFLINE}, and the model isn't here yet")
            if self.metered():
                raise NotChecked("USER_SKIPPED", f"{COSTS}. Connect to Wi-Fi to fetch the model")
            found = models.fetch(go_on=self.run.go_on, metered=self.metered)
        if found is None:
            raise NotChecked("USER_SKIPPED", "No AI model is here. Name one with --model, or fetch the small test "
                                             "model with --download-ref-model")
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
                self._engine = self.engine_kind(self.model())
            except NoEngine as error:
                raise NotChecked("USER_SKIPPED", str(error)) from error
        return self._engine

    # ---- What the runner asks ----

    def has_graphics(self) -> bool:
        return self.gpu is not None

    def power_saver(self) -> bool | None:
        return self.system.power_saver()

    def speed_must_wait(self) -> bool:
        return self.sensors.on_mains() is False or self.power_saver() is True

    def order(self, test_ids: list[str]) -> list[str]:
        """The tests that make the machine hot come late, so that they don't slow the others down."""
        fixed = (*FIRST, None, *LATE, *LAST)
        return sorted(test_ids, key=lambda test_id: fixed.index(test_id if test_id in fixed else None))

    def loads(self, test_id: str) -> tuple[str, ...]:
        return ("gpu0",) if self.gpu and test_id.split("-")[0] in ON_CARD else ()

    def probe(self, test_id: str) -> Found:
        way = OWN_WAYS.get((self.platform, test_id)) or PROBES.get(test_id)
        if way is None:
            raise NotChecked("NO_ADAPTER", "not built yet")
        found = way(self)
        if test_id not in self.less:
            return found
        return Found(*(result if result.mode else replace(result, mode="RUN:LIMITED", limited=self.less[test_id])
                       for result in (found.plant, found.real)))

    # ---- What the report says about the machine ----

    def limits(self) -> dict[str, float]:
        """The degrees at which each chip begins to protect itself, as this system tells them."""
        told = {"cpu": self.sensors.heat_limit_c(), "gpu0": self.gpu.heat_limits().target_c if self.gpu else None}
        return {device: degrees for device, degrees in told.items() if degrees}

    def describe(self) -> dict:
        memory = self.sensors.memory_gb()
        return {"os": self.system.full_name(), "cpu": self.system.processor(),
                "form_factor": self.system.form_factor(), "cores": os.cpu_count() or 1,
                "ram_gb": round(memory[1], 1) if memory else 0, "gpus": [self.gpu.describe()] if self.gpu else [],
                "storage": [f"{shutil.disk_usage(Path.home()).total / 1e9:.0f} GB"],
                "drivers": {name: version for name, version in self.versions().items() if name in ("gpu", "vbios")}}

    def abilities(self) -> dict[str, str]:
        """What this program may read here, asked and not guessed."""
        return capabilities.of_desktop() | (capabilities.of_server() if sys.platform.startswith("linux") else {})

    def versions(self) -> dict[str, str]:
        """Everything whose change could explain a different result."""
        found = {**self.system.versions(), "karoptimus": __version__, **(self.gpu.versions() if self.gpu else {})}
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
        if self.gpu:
            self.gpu.close()
