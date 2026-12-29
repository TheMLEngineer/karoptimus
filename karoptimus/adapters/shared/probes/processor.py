"""Tests of the processor."""

import statistics
import time

import numpy as np

from karoptimus.adapters.base import Found, Measurement, metric
from karoptimus.adapters.here import system
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.card import exact_matrices
from karoptimus.adapters.shared.clock import pace

EXACT = 16_777_216
CHAIN = "ns_per_accumulate"     # name in the history. Runs before December 26, 2026 timed another chain


@probe("CPU-02")
def exact_product(bench: Bench, n: int = 768) -> Found:
    """FP32 matrix products of whole numbers on all cores, compared value by value with integer arithmetic."""
    a, b = exact_matrices(n, EXACT, np.random.default_rng())
    known = a @ b
    fast_a, fast_b = a.astype(np.float32), b.astype(np.float32)

    def compare(for_s: float, plant: bool) -> Measurement:
        wrong = products = 0
        start = time.perf_counter()
        while products == 0 or time.perf_counter() - start < for_s:
            bench.run.go_on()
            product = bench.multiply(fast_a, fast_b)
            if plant:       # the lowest bit of one element that isn't zero
                row, column = np.argwhere(product)[0]
                product.view(np.uint32)[row, column] ^= 1
            wrong += int((product != known).sum())
            products += 1
        took = time.perf_counter() - start
        return Measurement([metric("mismatches", wrong, "count")], round(took, 1),
                           f"{products} products of {n} by {n} in {took:.0f} s on all cores")
    return Found(compare(0, True), compare(bench.lasting(8), False))


@probe("CPU-04")
def true_clock(bench: Bench) -> Found:
    """All cores against one cold core, or against the best runs. The weaker kind of core decides."""
    params, kinds, seconds = bench.run.params("CPU-04"), system.cores(), bench.lasting(4)
    lengths = params["n_short"], params["n_long"]
    if 2 * 8 * lengths[1] > params["l1_max_kib"] * 1024:
        raise ValueError("the chain doesn't fit into the first cache")
    first = {kind: next(number for number in kinds if kinds[number] == kind) for kind in sorted(set(kinds.values()))}
    alone = {kind: pace([number], lengths, 1)[number].ns_per_step for kind, number in first.items()}
    bench.run.go_on()

    def together(for_s: float, stretch: float) -> dict[str, float]:
        found = pace(list(kinds), lengths, for_s, stretch)
        bench.run.go_on()
        return {kind: statistics.median(found[number].ns_per_step for number in kinds if kinds[number] == kind)
                for kind in first}
    slow, now = together(1, 10), together(seconds, 1)
    best = {kind: bench.run.history.reference(f"{CHAIN}_{kind}", higher_is_better=False) for kind in first}
    bench.run.values |= {f"{CHAIN}_{kind}": ns for kind, ns in now.items()}
    known = all(best.values())
    reference = best if known else alone

    def measured(ns: dict[str, float], took: float) -> Measurement:
        worst = min(first, key=lambda kind: reference[kind] / ns[kind])
        ratios = ", ".join(f"{kind} {reference[kind] / ns[kind]:.2f}" for kind in first)
        return Measurement([metric("ratio_self", reference[worst] / ns[worst], "ratio", 3),
                            metric("ns_per_add_ref", reference[worst], "ns", 4),
                            metric("ns_per_add_now", ns[worst], "ns", 4)], took,
                           f"{len(kinds)} cores for {took:g} s, by kind: {ratios}", mode="RUN:LIMITED",
                           limited="cycles per addition aren't calibrated for this processor",
                           reference="baseline" if known else "first_day")
    return Found(measured(slow, 1), measured(now, seconds))
