"""Tests of the processor."""

import time

import numpy as np

from karoptimus.adapters.base import Found, Measurement, metric
from karoptimus.adapters.linux.bench import Linux, probe
from karoptimus.adapters.linux.card import exact_matrices

EXACT = 16_777_216


@probe("CPU-02")
def exact_product(bench: Linux, seconds: float = 8, n: int = 768) -> Found:
    """FP32 matrix products of whole numbers on all cores, compared value by value with integer arithmetic."""
    a, b = exact_matrices(n, EXACT, np.random.default_rng())
    known = a @ b
    fast_a, fast_b = a.astype(np.float32), b.astype(np.float32)

    def compare(for_s: float, plant: bool) -> Measurement:
        wrong = products = 0
        start = time.perf_counter()
        while products == 0 or time.perf_counter() - start < for_s:
            bench.run.go_on()
            product = fast_a @ fast_b
            if plant:       # the lowest bit of one element that isn't zero
                row, column = np.argwhere(product)[0]
                product.view(np.uint32)[row, column] ^= 1
            wrong += int((product != known).sum())
            products += 1
        took = time.perf_counter() - start
        return Measurement([metric("mismatches", wrong, "count")], round(took, 1),
                           f"{products} products of {n} by {n} in {took:.0f} s on all cores")
    return Found(compare(0, True), compare(seconds, False))
