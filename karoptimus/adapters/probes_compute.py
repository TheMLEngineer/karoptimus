"""Tests that calculate something with a known answer, or time something real."""

import os
import time

import numpy as np

from karoptimus.adapters.base import Context, Measurement, Probe, metric
from karoptimus.engine import faults


def whole_numbers(n: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Two matrices of whole numbers, as large as they may be while every partial sum stays within 2^24."""
    largest = int((faults.EXACT_LIMIT / n) ** 0.5)
    a, b = (rng.integers(-largest, largest + 1, size=(n, n)) for _ in range(2))
    return a, b


# ---- CPU-02 ----

def cpu_02(context: Context, seconds: float = 8, n: int = 1024) -> Probe:
    rng = np.random.default_rng()
    a, b = whole_numbers(n, rng)
    expected = (a @ b).astype(np.float32)       # with 64-bit whole numbers, on another part of the processor
    a, b = a.astype(np.float32), b.astype(np.float32)

    def measured(wrong: int, products: int, took: float) -> Measurement:
        return Measurement([metric("mismatches", wrong, "count", expected=0),
                            metric("products_checked", products, "count")], round(took, 1),
                           f"{products} products of {n} by {n} on up to {os.cpu_count()} threads in {took:.0f} s")

    product = a @ b
    row, column = (int(place) for place in rng.integers(0, n, size=2))
    start = time.perf_counter()
    faults.flip_bit(product, row, column, 0)
    plant = measured(int((product != expected).sum()), 1, time.perf_counter() - start)

    wrong = products = 0
    start = time.perf_counter()
    while time.perf_counter() - start < seconds:
        context.go_on()
        wrong += int(((a @ b) != expected).sum())
        products += 1
    return Probe(plant, measured(wrong, products, time.perf_counter() - start))
