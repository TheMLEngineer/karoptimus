"""Four planted faults that prove the detector is awake before it judges anything.

Three are real: a flipped bit, a real delay, a changed byte on the disk. The fourth is a false reading in a
stream of sensor values, planted and simulated. Nothing is heated.

Every check runs on clean data first, and that result travels along. A check that shouts at everything proves
nothing. This module only measures. Whether a fault counts as caught is decided by the judge and the catalog.
"""

import hashlib
import math
import statistics
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

import numpy as np

SEED = 20270206
SIZE = 64               # the matrices are 64 by 64
LARGEST = 15            # and hold whole numbers from -15 to 15
EXACT_LIMIT = 2 ** 24   # up to here FP32 holds every whole number exactly
CHECKS = 20             # random lists of zeros and ones per product, p(miss) <= 2^-20


@dataclass
class PlantedFault:
    fault_class: str
    metrics: list[dict]
    ms_to_detect: float
    simulated: bool = False
    samples: list[dict] = field(default_factory=list)

    def line(self) -> dict:
        """The part of a measurement line that the judge reads."""
        return {"phase": "detector", "test_id": None, "fault_class": self.fault_class, "metrics": self.metrics,
                "ms_to_detect": self.ms_to_detect}


def _metric(name: str, value: object, unit: str) -> dict:
    return {"name": name, "value": value, "unit": unit}


def _timed(check: Callable[[], object]) -> tuple[object, float]:
    start = time.perf_counter()
    result = check()
    return result, round((time.perf_counter() - start) * 1000, 3)


# ---- BITFLIP ----

def flip_bit(matrix: np.ndarray, row: int, column: int, bit: int) -> None:
    """Flips one bit of one FP32 number, in place."""
    matrix.view(np.uint32)[row, column] ^= np.uint32(1 << bit)


def product_is_wrong(a: np.ndarray, b: np.ndarray, c: np.ndarray, rng: np.random.Generator) -> bool:
    """The exact check of GPU-01, path (a): does A·(B·r) equal C·r for 20 random lists r of zeros and ones?

    It costs a few matrix-vector products instead of a second matrix product. Whole numbers leave no room
    for rounding, so there is no tolerance: equal or wrong.
    """
    if not np.isfinite(c).all() or (c != np.rint(c)).any() or (np.abs(c) > EXACT_LIMIT).any():
        return True     # a correct product of whole numbers holds only small whole numbers
    a, b, c = (matrix.astype(np.int64) for matrix in (a, b, c))
    for _ in range(CHECKS):
        r = rng.integers(0, 2, size=c.shape[1])
        if (a @ (b @ r) != c @ r).any():
            return True
    return False


def _quiet_bit(value: np.float32, rng: np.random.Generator) -> int:
    """A bit whose flip leaves a small whole number, so that only the random lists can notice it."""
    def flipped(bit: int) -> float:
        cell = np.array([[value]], dtype=np.float32)
        flip_bit(cell, 0, 0, bit)
        return float(cell[0, 0])
    quiet = [bit for bit in range(32) if flipped(bit).is_integer() and abs(flipped(bit)) <= EXACT_LIMIT]
    return int(rng.choice(quiet))


def bitflip(seed: int = SEED) -> PlantedFault:
    if SIZE * SIZE * LARGEST * LARGEST > EXACT_LIMIT:
        raise ValueError("a partial sum could pass 2^24, and the check would not be exact")
    rng = np.random.default_rng(seed)
    a, b = (rng.integers(-LARGEST, LARGEST + 1, size=(SIZE, SIZE)).astype(np.float32) for _ in range(2))
    c = a @ b
    clean = product_is_wrong(a, b, c, rng)
    rows, columns = np.nonzero(c)    # a flipped sign on a zero changes nothing, so the flip goes elsewhere
    place = int(rng.integers(len(rows)))
    row, column = int(rows[place]), int(columns[place])
    flip_bit(c, row, column, _quiet_bit(c[row, column], rng))
    wrong, ms = _timed(lambda: product_is_wrong(a, b, c, rng))
    return PlantedFault("BITFLIP", [_metric("wrong_products", int(wrong), "count"),
                                    _metric("clean_wrong_products", int(clean), "count")], ms)


# ---- STALL ----

def _step(delay: float = 0.0) -> float:
    """A small real piece of work, timed. The delay sits inside the timed path."""
    start = time.perf_counter()
    hashlib.sha256(b"karoptimus" * 200_000).digest()
    if delay:
        time.sleep(delay)
    return time.perf_counter() - start


def stall() -> PlantedFault:
    _step()     # the first call also pays for warming up
    # Each control is compared with its neighbour, so a load that comes or goes in between can't look like a stall.
    steps = [_step() for _ in range(18)]
    usual = statistics.median(steps[::2])
    clean = statistics.median(after / before for before, after in zip(steps[::2], steps[1::2], strict=True))
    slow, ms = _timed(lambda: _step(delay=max(0.05, 9 * usual)) / usual)
    return PlantedFault("STALL", [_metric("slowdown", round(slow, 3), "ratio"),
                                  _metric("clean_slowdown", round(clean, 3), "ratio")], ms)


# ---- CORRUPT ----

def _sha256(path: Path) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def corrupt(seed: int = SEED) -> PlantedFault:
    rng = np.random.default_rng(seed)
    with tempfile.TemporaryDirectory(prefix="karoptimus-") as folder:
        path = Path(folder) / "model.bin"
        content = rng.bytes(256 * 1024)
        path.write_bytes(content)
        published = hashlib.sha256(content).hexdigest()
        clean = _sha256(path) == published
        place = int(rng.integers(len(content)))
        with open(path, "r+b") as file:
            file.seek(place)
            file.write(bytes([content[place] ^ int(rng.integers(1, 256))]))
        equal, ms = _timed(lambda: _sha256(path) == published)
    return PlantedFault("CORRUPT", [_metric("sha256_equal", equal, "bool"),
                                    _metric("clean_sha256_equal", clean, "bool")], ms)


# ---- READING ----

def largest_jump(temperatures: list[float]) -> float:
    """The largest step between two neighbouring readings. Silicon doesn't jump by 20 °C in 100 ms, readings do."""
    return max(abs(after - before) for before, after in pairwise(temperatures))


def reading(seed: int = SEED) -> PlantedFault:
    rng = np.random.default_rng(seed)
    calm = [round(60 + float(step), 1) for step in rng.uniform(-1, 1, size=40)]
    clean = largest_jump(calm)
    spiked = list(calm)
    place = int(rng.integers(5, 35))
    spiked[place] += 35
    jump, ms = _timed(lambda: largest_jump(spiked))
    samples = [{"source": "planted stream", "device": "cpu", "period_ms": 100, "fresh": True, "planted": True,
                "values": {"temp_c": round(value, 1)}} for value in spiked]
    return PlantedFault("READING", [_metric("largest_jump_c", round(jump, 1), "C"),
                                    _metric("clean_largest_jump_c", round(clean, 1), "C")],
                        ms, simulated=True, samples=samples)


def separation(planted: float, clean: float) -> list[dict]:
    """The plant line of AI-03: how far does one flipped bit push the answers away from those of a clean run?

    The marks in the catalog ask for a clear distance. A dead check, which sees the same in both runs, can't pass.
    """
    def value(number: float) -> object:
        if math.isnan(number):
            return "NaN"
        return number if math.isfinite(number) else "Infinity"
    return [_metric("kl_planted", value(planted), "nats"), _metric("kl_clean", value(clean), "nats"),
            _metric("kl_separation", value(planted / max(clean, 1e-6)), "ratio")]


def plant_all() -> list[PlantedFault]:
    return [bitflip(), stall(), corrupt(), reading()]


def record(recorder, faults: list[PlantedFault]) -> None:
    """Writes the four results, and the planted sensor stream with its mark, into a run."""
    for fault in faults:
        for sample in fault.samples:
            recorder.sample(None, **sample)
        recorder.measure("detector", None, fault.metrics, fault.fault_class, ms_to_detect=fault.ms_to_detect)
