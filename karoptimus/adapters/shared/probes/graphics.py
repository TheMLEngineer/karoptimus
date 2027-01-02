"""Tests of the graphics card and its memory."""

import threading
import time
from collections.abc import Callable

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.here import system
from karoptimus.adapters.shared import models
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.card import SLAB, Product, exact_matrices, freivalds
from karoptimus.adapters.shared.cells import Cells
from karoptimus.engine import reference
from karoptimus.probe import physics, soak

SPARE_GB = 1.0      # what the plan leaves free next to the model


def outside_the_bound(a: np.ndarray, b: np.ndarray, c: np.ndarray, rounds: int, rng: np.random.Generator) -> int:
    """Path (b): general FP32 numbers. Rounding is allowed up to Higham's bound and no further. Checked in FP64."""
    a, b, c = (matrix.astype(np.float64) for matrix in (a, b, c))
    n, unit = len(a), 2.0 ** -24
    gamma = n * unit / (1 - n * unit)
    x = rng.integers(0, 2, size=(n, rounds)).astype(np.float64)
    error = np.abs(a @ (b @ x) - c @ x).max(axis=0)
    most = gamma * np.abs(a).sum(axis=1).max() * np.abs(b).sum(axis=1).max() * np.abs(x).max(axis=0)
    return int((~(error <= most)).sum())        # written this way, NaN counts as wrong


def growing_bit(word: int) -> int:
    """The highest exponent bit of an FP32 number that is still 0. Flipping it makes the number far too large.

    The other direction would only turn a number into almost zero, and that can stay inside the bound of path (b).
    """
    return next(bit for bit in range(30, 22, -1) if not word >> bit & 1)


@probe("GPU-01")
def checked_products(bench: Bench, seconds: float = 6, n: int = 2048) -> Found:
    card, rng, params = bench.card(), np.random.default_rng(), bench.run.params("GPU-01")
    rounds = params["freivalds_rounds"]
    whole = exact_matrices(n, params["exact_max_partial_sum"], rng)
    broken = tuple(rng.standard_normal((n, n), dtype=np.float32) for _ in range(2))
    jobs = [("exact", Product(card, *whole)), ("exact", Product(card, *whole, np.int32)),
            ("bounded", Product(card, *broken))]
    card.longest_s = 0.0

    def check(plant: bool) -> tuple[int, int]:
        wrong = {"exact": 0, "bounded": 0}
        for path, job in jobs:
            bench.run.go_on()
            job.run()
            if plant:       # path (a): a low bit. Path (b): a bit of the exponent
                word = n * 7 + 3
                card.flip_bit(job.c, word, 1 if path == "exact" else growing_bit(
                    int(card.read(job.c, np.uint32, word * 4, 4)[0])))
            tell = freivalds(*whole, job.result(), rounds, rng) if path == "exact" else outside_the_bound(
                *broken, job.result(), rounds, rng)
            wrong[path] += tell > 0
        return wrong["exact"], wrong["bounded"]

    def measured(exact: int, bounded: int, products: int, took: float) -> Measurement:
        return Measurement([metric("wrong_products", exact + bounded, "count"),
                            metric("exact_wrong_products", exact, "count"),
                            metric("bounded_wrong_products", bounded, "count"),
                            metric("products_checked", products, "count"),
                            metric("longest_dispatch_ms", card.longest_s * 1000, "ms", 1)], round(took, 1),
                           f"{products} products of {n} by {n} on the FP32 and whole-number units in {took:.0f} s")
    try:
        exact, bounded = check(True)
        # Both paths must have seen their own flip: a dead path must not hide behind a living one.
        plant = measured(exact, bounded, 3, 1) if exact == 2 and bounded == 1 else measured(0, 0, 3, 1)
        exact = bounded = products = 0
        start = time.perf_counter()
        while products == 0 or time.perf_counter() - start < seconds:
            one, two = check(False)
            exact, bounded, products = exact + one, bounded + two, products + 3
        return Found(plant, measured(exact, bounded, products, time.perf_counter() - start))
    finally:
        for _, job in jobs:
            job.close()


def room(free_gb: float, needed_gb: float, filled_gb: float, coverage: str) -> Measurement:
    return Measurement([metric("headroom_gb", free_gb - needed_gb, "GB", 2), metric("free_gb", free_gb, "GB", 2),
                        metric("needed_gb", needed_gb, "GB", 2), metric("filled_gb", filled_gb, "GB", 2)],
                       coverage=coverage)


def program_names(held: dict[int, float], called: Callable[[str], str]) -> str:
    """Who else holds memory on the card. Only names, never command lines, and nothing under 100 MB."""
    names = [(gb, called(system.program_name(pid))) for pid, gb in held.items() if gb >= 0.1]
    return ", ".join(f"{name} {gb:.1f} GB" for gb, name in sorted(names, reverse=True)[:5])


@probe("VRAM-01")
def room_for_the_model(bench: Bench) -> Found:
    """Really fills as much as the model will need, and asks the card whether that much is gone afterwards.

    On a card that is nearly full it stops before the end, so that no other program runs out of memory."""
    if not bench.gpu:
        bench.card()        # says NO_GPU if there's none at all
        raise NotChecked("NO_SENSOR", "the card doesn't tell how much memory is free")
    needed, before = needed_gb(bench.header()), bench.gpu.memory_gb()[0]
    others = {pid: gb for pid, gb in bench.gpu.programs().items() if pid != bench.pid}
    size = min(needed + SLAB / 1e9, before - 0.4)
    if size < SLAB / 1e9:
        raise NotChecked("LOW_MEMORY", f"only {before:.1f} GB are free on the card")
    cells = Cells(bench.card(), size)
    try:
        cells.fill(1, False, bench.run.go_on)
        taken = before - bench.gpu.memory_gb()[0]
        wrong = cells.wrong_bits(1, False, bench.run.go_on)
    finally:
        cells.close()
    # What didn't land on the card went to the computer's memory, and there a model would crawl. With one memory for
    # both there's no such place: all of it was written and read back, so it was there.
    landed = bench.gpu.shares_memory or taken >= 0.9 * cells.gb
    free = before if landed and not wrong else max(0.0, taken)
    names = program_names(others, bench.called)
    planted = free - 6.0        # another program that holds 6 GB
    if planted >= needed:       # on a card so large that 6 GB don't matter, it holds as much as it takes
        planted = needed - 1.0
    told = f"{cells.gb:.1f} GB really filled" + (f"; also on the card: {names}" if names else "")
    return Found(room(planted, needed, cells.gb, f"as if another program held {free - planted:.1f} GB"),
                 room(free, needed, cells.gb, told))


@probe("VRAM-02")
def write_read_compare(bench: Bench, seconds: float = 15) -> Found:
    return memory_cells(bench, seconds, hold_s=0)


def memory_cells(bench: Bench, seconds: float, hold_s: float) -> Found:
    if not bench.gpu:
        bench.card()        # says NO_GPU if there's none at all
        raise NotChecked("NO_SENSOR", "the card doesn't tell how much memory is free")
    card, (free, total) = bench.card(), bench.gpu.memory_gb()
    size = free - SPARE_GB - 0.5
    if size < 0.5:
        raise NotChecked("LOW_MEMORY", f"only {free:.1f} GB are free on the card")
    ecc_before = bench.gpu.look()[0].get("ecc_uncorrected")
    cells, card.longest_s = Cells(card, size), 0.0

    def measured(wrong: int, passes: int, took: float) -> Measurement:
        return Measurement([metric("mismatched_bits", wrong, "count"), metric("gb_tested", cells.gb, "GB", 2),
                            metric("gb_fitted", total, "GB", 2),
                            metric("longest_dispatch_ms", card.longest_s * 1000, "ms", 1)], round(took, 1),
                           f"{cells.gb:.1f} of {total:.1f} GB, {passes} times written, held {hold_s:g} s and compared")
    go_on = bench.run.go_on
    try:
        cells.fill(7, False, go_on)
        cells.flip()
        plant = measured(cells.wrong_bits(7, False, go_on), 1, 1)
        wrong, passes, start = 0, 0, time.perf_counter()
        while passes < 2 or time.perf_counter() - start < seconds:
            seed, invert = 100 + passes // 2, passes % 2 == 1       # each pattern also upside down
            cells.fill(seed, invert, go_on)
            until = time.perf_counter() + hold_s
            while time.perf_counter() < until:
                go_on()
                time.sleep(0.1)
            wrong, passes = wrong + cells.wrong_bits(seed, invert, go_on), passes + 1
        ecc = bench.gpu.look()[0].get("ecc_uncorrected")
        if ecc is not None and ecc_before is not None:
            wrong += ecc - ecc_before       # an error that the card itself has counted is an error
        return Found(plant, measured(wrong, passes, time.perf_counter() - start))
    finally:
        cells.close()


@probe("VRAM-04")
def memory_speed(bench: Bench) -> Found:
    card = bench.card()
    bench.run.go_on()
    fast = card.copy_gb_s()
    bench.run.go_on()
    slow = card.copy_gb_s(stretch=2)
    bench.run.values["vram_gb_s"] = fast
    rated, source = physics.rated_memory(bench.gpu, reference.profile("graphics", card.name).get("rated_gb_s"))
    best = bench.run.history.reference("vram_gb_s")
    if rated is None and best is None:
        return against_its_own_peak(bench, card, fast, slow)

    def measured(gb_s: float) -> Measurement:
        told = f"copies of {SLAB >> 20} MiB inside the card, best of 10 rounds"
        if rated:
            return Measurement([metric("bandwidth_ratio", gb_s / rated, "ratio", 3),
                                metric("measured_gb_s", gb_s, "GB/s", 1), metric("rated_gb_s", rated, "GB/s")], 2,
                               f"{told}. {physics.SAID[source]}")
        return Measurement([metric("bandwidth_vs_baseline", gb_s / best, "ratio", 3),
                            metric("measured_gb_s", gb_s, "GB/s", 1),
                            metric("baseline_ref_gb_s", best, "GB/s", 1)], 2, told, mode="RUN:LIMITED",
                           limited="the rated speed of this card isn't known", reference="baseline")
    return Found(measured(slow), measured(fast))


def against_its_own_peak(bench: Bench, card, fast: float, slow: float) -> Found:
    """No register, no page of a maker and no earlier day: ten seconds of copies, and the end against the best one."""
    rates, start = [fast], time.perf_counter()
    while len(rates) < 3 or time.perf_counter() - start < bench.lasting(soak.PEAK_S):
        bench.run.go_on()
        rates.append(card.copy_gb_s(rounds=2))
    held = soak.judge_steps(rates, 1)

    def measured(sustained: float) -> Measurement:
        return Measurement([metric("sustained_vs_peak", sustained / held.peak, "ratio", 3),
                            metric("sustained_gb_s", sustained, "GB/s", 1),
                            metric("measured_gb_s", held.peak, "GB/s", 1)], round(time.perf_counter() - start, 1),
                           f"{len(rates)} rounds of copies inside the card, the last third against the best one",
                           mode="RUN:LIMITED", limited="the rated speed of this card isn't known",
                           reference="first_day")
    return Found(measured(min(slow, held.peak / 2)), measured(held.sustained))


def link(lanes: int, lanes_max: int, gen: int, gen_max: int, coverage: str) -> Measurement:
    return Measurement([metric("lanes_ratio", lanes / lanes_max, "ratio", 3),
                        metric("gen_ratio", gen / gen_max, "ratio", 3),
                        metric("lanes_now", lanes, "count"), metric("lanes_max", lanes_max, "count"),
                        metric("gen_now", gen, "count"), metric("gen_max", gen_max, "count")], 3, coverage)


@probe("PCIE-01")
def link_under_load(bench: Bench, seconds: float = 3) -> Found:
    """An idle card lets the link fall asleep. So the card works and data flows while the link is read."""
    if not bench.gpu:
        raise NotChecked("NO_LINK", "no card that tells about its link")
    card, stop = bench.card(), threading.Event()
    data, target, other = np.ones(SLAB // 8), card.buffer(SLAB), card.buffer(SLAB)
    seen: list[tuple[int, int]] = []

    def watch() -> None:
        while not stop.wait(0.05):
            values, _ = bench.gpu.look()
            if "pcie_lanes" in values and "pcie_gen" in values:
                seen.append((values["pcie_lanes"], values["pcie_gen"]))
    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        start = time.perf_counter()
        while time.perf_counter() - start < seconds:
            bench.run.go_on()
            card.device.queue.write_buffer(target, 0, data)
            card.copy(target, other, 20)
    finally:
        stop.set()
        watcher.join(10)
        target.destroy()
        other.destroy()
    if not seen:
        raise NotChecked("NO_SENSOR", "the card doesn't tell about its link")
    lanes_max, gen_max = bench.link_limits()
    lanes, gen = max(seen[len(seen) // 3:])     # the first third may still be waking up
    return Found(link(lanes_max, lanes_max * 2, gen_max, gen_max, "as if the slot had twice the lanes"),
                 link(lanes, lanes_max, gen, gen_max, f"{len(seen)} looks at the link while copying"))


def needed_gb(header: models.Header) -> float:
    return (header.file_bytes + header.cache_bytes()) / 1e9 + SPARE_GB
