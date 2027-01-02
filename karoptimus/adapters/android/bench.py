"""The workbench on a phone. No graphics chip is used, so the processor does all the work, also for the AI."""

import importlib
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from karoptimus.adapters.android import api, system
from karoptimus.adapters.base import Found, NotChecked
from karoptimus.adapters.shared.bench import Bench
from karoptimus.adapters.shared.card import exact_matrices
from karoptimus.adapters.shared.engine import Engine
from karoptimus.probe import capabilities
from karoptimus.runtime.assets import COSTS

EXACT = 16_777_216
THERMAL = Path("/sys/class/thermal")
CHARGE_LEAST_PCT = 20       # as in the marks of PWR-01
COSTLY = ("NIC-01", "NIC-02")       # they fetch 18 MB, and nobody pays for that without being asked


class HostBursts:
    """The same exact products as on a graphics chip, but worked out by the processor."""
    part, short = "Processor", "matrix products"

    def __init__(self, bench: Bench, n: int = 384):
        a, b = exact_matrices(n, EXACT, np.random.default_rng())
        self._bench, self._a, self._b = bench, a.astype(np.float32), b.astype(np.float32)
        self._known = a.astype(np.float64) @ b.astype(np.float64)       # exact in FP64 too

    def one(self, seconds: float, flip: bool = False) -> tuple[int, int]:
        """Wrong values and products of one burst. Every product is compared, because reading costs nothing here."""
        wrong = products = 0
        start = self._bench.run.sidecar.now()
        while products == 0 or self._bench.run.sidecar.now() - start < seconds:
            self._bench.run.go_on()
            found = self._a @ self._b
            if flip:
                row, column = np.argwhere(found)[0]
                found.view(np.uint32)[row, column] ^= 1
                flip = False
            wrong, products = wrong + int((found != self._known).sum()), products + 1
        return wrong, products

    def __enter__(self) -> "HostBursts":
        return self

    def __exit__(self, *_: object) -> None:
        return None


class HostEngine(Engine):
    def placement(self) -> tuple[int, int, str]:
        """Without a graphics chip nothing is offloaded, and the engine doesn't count it. But it writes down where the
        chat memory of each layer lies, and that is where the layer is worked out."""
        layers = dict(re.findall(r"layer\s+(\d+): dev = (\w+)", self.log))
        elsewhere = next((chip for chip in layers.values() if chip != "CPU"), None)
        return (sum(chip == "CPU" for chip in layers.values()), len(layers),
                elsewhere or (system.processor() if layers else "unknown"))


class HostChip:
    """The chip that runs the model. It reads the weights from main memory, so the copy speed there is the limit."""

    def __init__(self, bench: Bench):
        self.name, self._bench = system.processor(), bench

    def copy_gb_s(self) -> float:
        known = self._bench.run.values
        if "ram_gb_s" not in known:
            known["ram_gb_s"] = importlib.import_module("karoptimus.adapters.shared.probes.host").copier(
                self._bench)[0](5, 1)
        return known["ram_gb_s"]


class Phone(Bench):
    name, platform, system = "android", "android", system
    own_modules = ("storage", "ai", "past", "everyday")
    errors_from = "nowhere, because Android shows no app the system log"
    rated_ram = "Android doesn't tell the rated speed of the memory"
    ram_most_gb, ram_least_gb, ram_left_gb, ram_left_share = 2.0, 0.25, 1.1, 0.06      # above the watchdog's 1 GB
    file_gb, chat_tokens = 1.0, 4096
    # With the numbers of a computer these two alone took three and a half minutes at 15 tokens per second
    quick = {"AI-01": {"tokens": 96, "runs": 2, "warm_up": 16}, "AI-02": {"tokens": 32, "runs": 8},
             "SSD-03": {"mib": 64}}
    speed_waits = "speed is judged without Battery Saver and from 20% charge on"
    engine_kind, on_card, ai_inside = HostEngine, False, True
    everything = "processor, main memory and storage, without the graphics chip,"
    less = {
        "PWR-02": "Android tells an app the charge in whole percent only",
        "PWR-05": "the products run on the processor only, not on the graphics chip",
        "COOL-02": "Android tells an app its state of heat and not the degrees",
        "COOL-03": "Android tells an app that it slows down, but not which brake it was and at how many degrees",
        "CPU-01": "Android may take a core away at any moment, so a wrong one is named by its wish only",
        "CPU-05": "Android may take a core away at any moment, so a slow one is named by its wish only",
        "NIC-04": "Android shows an app only its own connections",
        "SYS-02": "Android tells an app only how the app itself ended, and nothing about failing hardware",
        "AI-05": "the model runs on the processor, and the chat has 4,096 tokens at most",
        "MIX-01": "the graphics chip isn't used",
    }

    def _free_gb(self) -> tuple[float, float]:
        if (told := self.sensors.memory_gb()) is None:
            raise NotChecked("NO_SENSOR", "the phone doesn't tell how much memory is free")
        return told

    def card(self) -> HostChip:
        return HostChip(self)

    def speed_must_wait(self) -> bool:
        """A phone lives on its battery, so nobody has to plug it in for a verdict."""
        told = api.battery() or {}
        charge = told.get("charge_pct")
        return self.power_saver() is True or (charge is not None and charge < CHARGE_LEAST_PCT)

    def ai_memory_gb(self) -> tuple[float, float]:
        return self._free_gb()

    def ai_held_gb(self) -> float:
        """What this app itself holds. The free memory of a phone changes all the time because of other apps."""
        return system.own_memory_mib() * 1024 ** 2 / 1e9

    def multiply(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """The rows are spread over all cores here, because NumPy for phones works with one."""
        found = np.empty((a.shape[0], b.shape[1]), dtype=a.dtype)
        cores = list(system.cores())
        rows = np.array_split(np.arange(a.shape[0]), len(cores))

        def part(job: tuple[int, np.ndarray]) -> None:
            cpu, mine = job
            system.pin(cpu)
            if len(mine):
                np.matmul(a[mine[0]:mine[-1] + 1], b, out=found[mine[0]:mine[-1] + 1])
        with ThreadPoolExecutor(len(cores)) as pool:
            list(pool.map(part, zip(cores, rows, strict=True)))
        return found

    def abilities(self) -> dict[str, str]:
        return capabilities.of_android(api.sdk(), api.memory(), api.heat()[0], THERMAL)

    def metered(self) -> bool | None:
        return api.metered()

    def sent_bytes(self) -> int | None:
        return api.sent_bytes()

    def bursts(self) -> HostBursts:
        return HostBursts(self)

    def probe(self, test_id: str) -> Found:
        if test_id in COSTLY and self.metered():
            raise NotChecked("USER_SKIPPED", f"{COSTS}. Connect to Wi-Fi for this test")
        return super().probe(test_id)


Machine = Phone
