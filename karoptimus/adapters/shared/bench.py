"""The workbench of one run: sensors, card, model and everything else that several tests share.

A test is a function that takes the bench and returns `Found`. It registers itself with `@probe("CPU-02")` for every
system, or with `@probe("COOL-03", "macos")` for one system that needs another way to the same answer.
"""

import importlib
import importlib.metadata
import os
import shutil
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from karoptimus import __version__
from karoptimus.adapters.base import Found, NotChecked
from karoptimus.adapters.shared import models
from karoptimus.adapters.shared.card import Card, NoCard
from karoptimus.adapters.shared.engine import Engine, NoEngine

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

    def describe(self) -> dict:
        memory = self.sensors.memory_gb()
        return {"os": self.system.full_name(), "cpu": self.system.processor(),
                "ram_gb": round(memory[1], 1) if memory else 0, "gpus": [self.gpu.describe()] if self.gpu else [],
                "storage": [f"{shutil.disk_usage(Path.home()).total / 1e9:.0f} GB"],
                "drivers": {name: version for name, version in self.versions().items() if name in ("gpu", "vbios")}}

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
