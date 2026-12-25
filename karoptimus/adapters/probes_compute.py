"""Tests that calculate something with a known answer, or time something real."""

import os
import statistics
import time
from collections.abc import Callable

import numpy as np

from karoptimus.adapters import cpu, graphics
from karoptimus.adapters.base import Context, Measurement, NotChecked, Probe, metric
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


# ---- CPU-04 ----

def cpu_04(context: Context, burst_s: float = 0.4, load_s: float = 3) -> Probe:
    """All cores at work, against one cold core on the first day, or against earlier runs of all cores later on."""
    params = context.params("CPU-04")
    lengths = params["n_short"], params["n_long"]
    if 2 * 8 * params["n_long"] > params["l1_max_kib"] * 1024:
        raise ValueError("the numbers don't fit into the smallest cache")
    kinds = cpu.one_per_core()
    first_day = context.history.reference("cpu_ns_per_add_all") is None
    alone = {}
    if first_day:
        for kind in sorted(set(kinds.values())):
            context.go_on()
            time.sleep(1)       # the core cools down, and the clock may jump up again
            one = next(number for number, its_kind in kinds.items() if its_kind == kind)
            alone[kind] = cpu.ns_per_add([one], *lengths, burst_s)[one][0]
    context.go_on()
    together = cpu.ns_per_add(list(kinds), *lengths, load_s)
    slow = cpu.ns_per_add(list(kinds), *lengths, 0.5, stretch=10)

    def by_kind(found: dict) -> dict[str, float]:
        return {kind: statistics.median(found[number][0] for number in kinds if kinds[number] == kind)
                for kind in set(kinds.values())}

    def judged(found: dict, seconds: float) -> Measurement:
        now = by_kind(found)
        if first_day:
            reference = alone
        else:
            reference = {kind: context.history.reference(f"cpu_ns_per_add_{kind}", higher_is_better=False)
                         or context.history.reference("cpu_ns_per_add_all", higher_is_better=False) for kind in now}
        worst = min(now, key=lambda kind: reference[kind] / now[kind])
        clocks = [clock for _, clock in found.values() if clock]
        claimed = f", the system claims {statistics.median(clocks):.1f} GHz" if clocks else ""
        return Measurement([
            metric("ratio_self", round(reference[worst] / now[worst], 3), "ratio"),
            metric("ns_per_add_ref", round(reference[worst], 4), "ns"),
            metric("ns_per_add_now", round(now[worst], 4), "ns"),
        ], seconds, f"{len(kinds)} cores for {seconds:g} s, judged by the {worst} ones{claimed}", mode="RUN:LIMITED",
            limited="the additions per clock of this processor are not calibrated",
            reference="first_day" if first_day else "baseline")

    real = by_kind(together)
    context.remember.update({f"cpu_ns_per_add_{kind}": value for kind, value in real.items()},
                            cpu_ns_per_add_all=max(real.values()))
    return Probe(judged(slow, 0.5), judged(together, load_s))


# ---- GPU-01 ----

def outside_bound(a: np.ndarray, b: np.ndarray, c: np.ndarray, rounds: int, rng: np.random.Generator) -> bool:
    """Path (b): general FP32 numbers, checked in FP64 against the largest error that rounding can explain."""
    if not np.isfinite(c).all():
        return True
    a, b, c = (matrix.astype(np.float64) for matrix in (a, b, c))
    n = a.shape[1]
    gamma = n * 2.0 ** -24 / (1 - n * 2.0 ** -24)
    bound = gamma * np.abs(a).sum(axis=1).max() * np.abs(b).sum(axis=1).max()       # and the largest r is 1
    for _ in range(rounds):
        r = rng.integers(0, 2, size=n).astype(np.float64)
        if np.abs(a @ (b @ r) - c @ r).max() > bound:
            return True
    return False


def gpu_01(context: Context, card: graphics.Card, seconds: float = 8, n: int = 4096) -> Probe:
    params, rng = context.params("GPU-01"), np.random.default_rng()
    if params["freivalds_rounds"] != faults.CHECKS or params["exact_max_partial_sum"] != faults.EXACT_LIMIT:
        raise ValueError("the check and the catalog disagree")

    def general() -> tuple[np.ndarray, np.ndarray]:
        a, b = (rng.uniform(-1, 1, size=(n, n)).astype(np.float32) for _ in range(2))
        return a, b

    def measured(exact: int, bounded: int, products: int, took: float) -> Measurement:
        return Measurement([
            metric("wrong_products", exact + bounded, "count", expected=0),
            metric("exact_wrong_products", exact, "count"), metric("bounded_wrong_products", bounded, "count"),
            metric("products_checked", products, "count"),
            metric("longest_dispatch_ms", round(card.longest_dispatch_ms, 1), "ms")], round(took, 1),
            f"{products} products of {n} by {n} in {took:.0f} s, {params['freivalds_rounds']} checks each")

    # The plants: one wrong bit in the card's own memory for each path.
    start = time.perf_counter()
    a, b = whole_numbers(n, rng)
    kept = card.product(a.astype(np.float32), b.astype(np.float32), keep=True)
    card.flip(kept, int(rng.integers(0, n * n)), 0)
    exact = faults.product_is_wrong(a, b, card.read(kept, np.float32).reshape(n, n), rng)
    card.free(kept)
    context.go_on()
    x, y = general()
    kept = card.product(x, y, keep=True)
    result = np.abs(card.read(kept, np.float32))
    small = np.flatnonzero((result > 0.01) & (result < 1))      # here, the top exponent bit makes the number huge
    card.flip(kept, int(rng.choice(small)), 30)
    bounded = outside_bound(x, y, card.read(kept, np.float32).reshape(n, n), params["freivalds_rounds"], rng)
    card.free(kept)
    # Each path must see its own fault. One of two would hide a blind check.
    plant = measured(int(exact and bounded), 0, 2, time.perf_counter() - start)

    exact = bounded = products = 0
    start = time.perf_counter()
    while products == 0 or time.perf_counter() - start < seconds:
        a, b = whole_numbers(n, rng)
        for kind in (np.float32, np.int32):
            context.go_on()
            exact += faults.product_is_wrong(a, b, card.product(a.astype(kind), b.astype(kind)), rng)
        context.go_on()
        x, y = general()
        bounded += outside_bound(x, y, card.product(x, y), params["freivalds_rounds"], rng)
        products += 3
    return Probe(plant, measured(exact, bounded, products, time.perf_counter() - start))


# ---- VRAM-01, VRAM-02, VRAM-04 ----

def room(free_gb: float, needed_gb: float, filled_gb: float, programs: str) -> Measurement:
    return Measurement([
        metric("headroom_gb", round(min(free_gb, filled_gb) - needed_gb, 2), "GB"),
        metric("free_gb", round(free_gb, 2), "GB"), metric("needed_gb", round(needed_gb, 2), "GB"),
        metric("filled_gb", round(filled_gb, 2), "GB"), metric("programs_on_card", programs, "text")], 0,
        f"{filled_gb:.1f} GB really taken and written")


def vram_01(context: Context, card: graphics.Card, free_gb: Callable[[], float], needed_gb: float,
            programs: str) -> Probe:
    """Takes the memory for real, because a driver may promise more than there is."""
    params = context.params("VRAM-02")
    free, slabs = free_gb(), []
    want = min(free * 0.9, max(needed_gb, free * 0.6))
    try:
        for _ in range(int(want * 1e9 / (params["slab_mib"] * graphics.MIB))):
            slabs.append(card.buffer(params["slab_mib"] * graphics.MIB))
        card.fill(slabs, params["max_window_mib"] * graphics.MIB, 1, False, _stopped(context))
        context.go_on()
        taken = free - free_gb()
    finally:
        card.free(*slabs)
    # Memory that was written shows up as used. If less is used than we wrote, the rest is somewhere else.
    wrote = len(slabs) * params["slab_mib"] * graphics.MIB / 1e9
    filled = free if taken > 0.95 * wrote else max(0.0, taken)
    held = max(6.0, free - needed_gb + 1)       # another program that leaves 1 GB too little
    real = room(free, needed_gb, filled, programs)
    real.coverage = f"{wrote:.1f} GB really taken and written"
    return Probe(room(free - held, needed_gb, filled, f"planted {held:.1f} GB"), real)


def _stopped(context: Context) -> Callable[[], bool]:
    return lambda: context.watchdog.look() is not None


def vram_02(context: Context, card: graphics.Card, free_gb: float, total_gb: float, seconds: float = 5) -> Probe:
    params, stop = context.params("VRAM-02"), _stopped(context)
    slab, window = (params[name] * graphics.MIB for name in ("slab_mib", "max_window_mib"))
    slabs = []
    card.longest_dispatch_ms = 0.0
    try:
        for _ in range(max(1, min(int(free_gb * 0.6 * 1e9 / slab), 32))):
            slabs.append(card.buffer(slab))
        size_gb = len(slabs) * slab / 1e9

        def measured(wrong: int, took: float, passes: int) -> Measurement:
            if card.longest_dispatch_ms > params["max_dispatch_ms"]:
                raise RuntimeError(f"one piece of work took {card.longest_dispatch_ms:.0f} ms")
            return Measurement([
                metric("mismatched_bits", wrong, "count", expected=0), metric("gb_tested", round(size_gb, 2), "GB"),
                metric("gb_fitted", round(total_gb, 2), "GB"),
                metric("longest_dispatch_ms", round(card.longest_dispatch_ms, 1), "ms")], round(took, 1),
                f"{size_gb:.1f} of {total_gb:.1f} GB, {passes} times written and compared in {took:.1f} s")

        start = time.perf_counter()
        seed = int(np.random.default_rng().integers(1, 2 ** 31))
        card.fill(slabs, window, seed, False, stop)
        card.flip(slabs[len(slabs) // 2], slab // 8 + 12345, 7)
        wrong = sum(card.wrong_bits(slabs, window, seed, False, stop))
        context.go_on()
        plant = measured(wrong, time.perf_counter() - start, 1)

        start, wrong = time.perf_counter(), 0
        number = 0
        while number == 0 or time.perf_counter() - start < seconds:
            for invert in (False, True):        # every cell holds a 0 once and a 1 once
                card.fill(slabs, window, seed + number, invert, stop)
                context.go_on()
                wrong += sum(card.wrong_bits(slabs, window, seed + number, invert, stop))
                context.go_on()
            number += 1
        return Probe(plant, measured(wrong, time.perf_counter() - start, 2 * number))
    finally:
        card.free(*slabs)


# Rated memory speeds in GB/s, checked on 2026-12-25: bus width × data rate ÷ 8. A card that isn't here is
# compared with itself, because a wrong number would be worse than none.
RATED_GB_S = {"NVIDIA GeForce RTX 4090 Laptop GPU": 576.0}      # 256 bit × 18 Gbit/s


def vram_04(context: Context, card: graphics.Card, rounds: int = 60, copies: int = 50) -> Probe:
    slab = context.params("VRAM-02")["slab_mib"] * graphics.MIB
    source, target = card.buffer(slab), card.buffer(slab)
    try:
        card.fill([source, target], slab // 2, 1, False, _stopped(context))     # memory that was never written cheats
        card.copy_seconds(source, target, copies)

        def speed(times: int, wait: bool) -> float:
            found = []
            for _ in range(times):
                context.go_on()
                start = time.perf_counter()
                took = card.copy_seconds(source, target, copies)
                if wait:
                    time.sleep(took)
                found.append(2 * slab * copies / (time.perf_counter() - start) / 1e9)   # every byte is read and written
            return statistics.median(found)

        start = time.perf_counter()
        slow = speed(5, True)
        middle = time.perf_counter()
        fast = speed(rounds, False)
        end = time.perf_counter()
    finally:
        card.free(source, target)
    context.remember["vram_gb_s"] = fast
    rated, best = RATED_GB_S.get(card.name), context.history.reference("vram_gb_s")
    if rated is None and best is None:
        raise NotChecked("NO_BASELINE", "no rated speed for this card, and no earlier run",
                         [metric("measured_gb_s", round(fast, 1), "GB/s")])

    def measured(gb_s: float, times: int, took: float) -> Measurement:
        told = f"{times} rounds of {copies} copies of 256 MiB in {took:.1f} s"
        now = metric("measured_gb_s", round(gb_s, 1), "GB/s")
        if rated:
            return Measurement([metric("bandwidth_ratio", round(gb_s / rated, 3), "ratio"), now,
                                metric("rated_gb_s", rated, "GB/s")], round(took, 1), told)
        return Measurement([metric("bandwidth_vs_baseline", round(gb_s / best, 3), "ratio"), now,
                            metric("baseline_ref_gb_s", round(best, 1), "GB/s")], round(took, 1), told,
                           mode="RUN:LIMITED", limited="the rated speed of this card isn't in our table",
                           reference="baseline")
    return Probe(measured(slow, 5, middle - start), measured(fast, rounds, end - middle))


def copy_to_card(context: Context, card: graphics.Card, seconds: float = 3) -> float:
    """Keeps the link busy, and the card, too. Returns the GB/s of the uploads alone.

    With only the link busy, the card may save power and put a perfect link into generation 3. A bad contact keeps
    the link slow even while the card works, so nothing is hidden by waking it up.
    """
    data = np.random.default_rng().integers(0, 256, size=128 * graphics.MIB, dtype=np.uint8)
    target, other = card.buffer(data.nbytes), card.buffer(data.nbytes)
    moved = uploading = 0
    end = time.perf_counter() + seconds
    try:
        while time.perf_counter() < end:
            context.go_on()
            start = time.perf_counter()
            card.device.queue.write_buffer(target, 0, data)
            card.device.queue.on_submitted_work_done_sync()
            uploading += time.perf_counter() - start
            moved += data.nbytes
            card.copy_seconds(target, other, 40)
    finally:
        card.free(target, other)
    return moved / uploading / 1e9
