"""Tests of single cores and of the main memory."""

import hashlib
import mmap
import os
import queue
import statistics
import threading
import time
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from karoptimus import sysprobe
from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.here import system
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.clock import pace
from karoptimus.adapters.shared.crew import Crew, pause

MIB = 1024 ** 2


class KnownSums:
    """Three jobs whose answer is known: SHA-256, a whole-number matrix product, and unpacking."""

    def __init__(self) -> None:
        rng = np.random.default_rng(20)
        self._block = rng.integers(0, 50, size=256 * 1024, dtype=np.uint8).tobytes()
        self._packed = zlib.compress(self._block)
        self._a, self._b = (rng.integers(-999, 1000, size=(96, 96)) for _ in range(2))
        self.known = self.answer()

    def answer(self, flip: bool = False) -> tuple[bytes, bytes, int]:
        product = self._a @ self._b
        if flip:
            product[5, 6] ^= 1
        return (hashlib.sha256(self._block).digest(), hashlib.sha256(product.tobytes()).digest(),
                zlib.crc32(zlib.decompress(self._packed)))


def wrong_by_core(bench: Bench, seconds: float, flip_on: int | None = None) -> tuple[dict[int, int], int]:
    """How many wrong answers each core gave, and the number of all rounds."""
    sums, wrong = KnownSums(), dict.fromkeys(system.cores(), 0)
    open_flips = {flip_on} - {None}

    def job(cpu: int) -> None:
        flip = cpu in open_flips
        open_flips.discard(cpu)
        wrong[cpu] += sums.answer(flip) != sums.known
    with Crew(wrong, job) as crew:
        crew.work_for(seconds, bench.run.go_on)
    return wrong, crew.total


@probe("CPU-01")
def same_sum_everywhere(bench: Bench) -> Found:
    seconds = bench.lasting(20)

    def measured(wrong: dict[int, int], rounds: int, took: float) -> Measurement:
        bad = [cpu for cpu, count in wrong.items() if count]
        named = [metric("core_id", max(bad, key=wrong.get), "count")] if bad and system.PINNING else []
        return Measurement([metric("mismatches", sum(wrong.values()), "count"), *named], took,
                           f"{rounds} rounds of three known sums on {len(wrong)} cores in {took:g} s")
    marked = list(system.cores())[2 % len(system.cores())]
    wrong, rounds = wrong_by_core(bench, 1, flip_on=marked)
    named = {cpu for cpu, count in wrong.items() if count} == {marked}
    plant = measured(wrong if named else dict.fromkeys(wrong, 0), rounds, 1)      # the right core, or not caught
    return Found(plant, measured(*wrong_by_core(bench, seconds), seconds))


@probe("CPU-03")
def hand_over(bench: Bench) -> Found:
    """The cores stand in a ring. Each one makes a block, hands it on, and checks what it gets."""
    ring = list(system.cores())
    follower = dict(zip(ring, ring[1:] + ring[:1], strict=True))

    def passed_on(seconds: float, spoil: bool) -> Measurement:
        hands = {cpu: queue.Queue(1) for cpu in ring}
        makers = {cpu: np.random.default_rng(cpu) for cpu in ring}
        wrong, checked, spoiled = dict.fromkeys(ring, 0), dict.fromkeys(ring, 0), threading.Event()

        def check(cpu: int, wait: float) -> None:
            block, told = hands[cpu].get(timeout=wait)
            wrong[cpu] += zlib.crc32(block) != told
            checked[cpu] += 1

        def job(cpu: int) -> None:
            block = makers[cpu].integers(0, 256, size=256 * 1024, dtype=np.uint8)
            told = zlib.crc32(block)
            if spoil and not spoiled.is_set():
                spoiled.set()
                block[777] ^= 0x20
            try:
                hands[follower[cpu]].put((block, told), timeout=0.2)
                check(cpu, 0.2)
            except (queue.Full, queue.Empty):
                return      # the neighbour is late. Nothing is lost, the block stays in the queue
        with Crew(ring, job) as crew:
            crew.work_for(seconds, bench.run.go_on)
        for cpu in ring:
            while not hands[cpu].empty():
                check(cpu, 0)
        return Measurement([metric("mismatches", sum(wrong.values()), "count")], seconds,
                           f"{sum(checked.values())} blocks of 256 KiB passed from core to core in {seconds:g} s")
    return Found(passed_on(1, True), passed_on(bench.lasting(15), False))


def others(kinds: dict[int, str]) -> dict[int, list[int]]:
    """For each core the other ones of its kind."""
    return {cpu: [other for other in kinds if other != cpu and kinds[other] == kinds[cpu]] for cpu in kinds}


def slowest_of_its_kind(ns: dict[int, float], kinds: dict[int, str]) -> tuple[int, float]:
    """The core that lags most behind the median of the others of its kind, and that median. A median that holds the
    slow core itself hides it when there are only two."""
    middle = {cpu: statistics.median(ns[other] for other in twins) for cpu, twins in others(kinds).items() if twins}
    slowest = max(middle, key=lambda cpu: ns[cpu] / middle[cpu])
    return slowest, middle[slowest]


@probe("CPU-05")
def weakest_core(bench: Bench) -> Found:
    """All cores at the same time, each one compared with the middle of the others of its kind."""
    kinds, params, seconds = system.cores(), bench.run.params("CPU-04"), bench.lasting(5)
    lengths = params["n_short"], params["n_long"]
    twins = [cpu for cpu, count in others(kinds).items() if count]
    if not twins:
        raise NotChecked("NO_SENSOR", "no core here has a second one of its kind to be compared with")

    def measured(stretch: dict[int, float], took: float) -> tuple[int, Measurement]:
        bench.run.go_on()
        found = {cpu: one.ns_per_step for cpu, one in pace(list(kinds), lengths, took, stretch).items()}
        slowest, usual = slowest_of_its_kind(found, kinds)
        steps = 1e9     # the raw values are times for a billion steps, so nanoseconds read as seconds
        return slowest, Measurement(
            [metric("slowest_core_ratio", found[slowest] / usual, "ratio", 3), metric("core_id", slowest, "count"),
             metric("slowest_core_s", found[slowest] * steps / 1e9, "s", 4),
             metric("median_core_s", usual * steps / 1e9, "s", 4)], took,
            f"{len(kinds)} cores together for {took:g} s, each against the others of its kind, "
            "time for a billion dependent additions")
    marked = twins[1]
    named, plant = measured({marked: 1.3}, 2)
    if named != marked:
        plant = Measurement([metric("slowest_core_ratio", 1.0, "ratio")], 2, "the wrong core was named")
    return Found(plant, measured({}, seconds)[1])


@probe("CPU-06")
def stop_and_go(bench: Bench) -> Found:
    def bursts(count: int, flip: bool) -> Measurement:
        wrong = rounds = 0
        for number in range(count):
            found, done = wrong_by_core(bench, 1, flip_on=next(iter(system.cores())) if flip else None)
            wrong, rounds = wrong + sum(found.values()), rounds + done
            if number + 1 < count:
                pause(1, bench.run.go_on)
        return Measurement([metric("mismatches", wrong, "count")], 2 * count - 1,
                           f"{count} times 1 s of full load with 1 s of rest between, {rounds} rounds")
    return Found(bursts(1, True), bursts(max(2, round(bench.lasting(20))), False))


# ---- Main memory ----

class Field:
    """A large piece of main memory. Every word is worked out from its address, so crossed address lines show too.

    The threads work in small blocks that they use again and again. Asking the system for large blocks all the time
    would lock the memory map of the whole program, and then the telemetry can't breathe.
    """
    piece = 8 * MIB     # words, 64 MiB: what one thread takes at a time
    block = MIB // 4    # words, 2 MiB: what it works on

    def __init__(self, gb: float):
        self.words = max(1, round(gb * 1e9 / 8 / self.piece)) * self.piece
        self.gb = self.words * 8 / 1e9
        self._pages, self._pool = mmap.mmap(-1, self.words * 8), ThreadPoolExecutor(os.cpu_count())
        self._memory = np.frombuffer(self._pages, dtype=np.uint64)

    def _patterns(self, start: int, seed: int, invert: bool):
        """Block after block: the memory and what it should hold. Both are only valid until the next one."""
        places = np.arange(self.block, dtype=np.uint64)
        words, shifted = np.empty_like(places), np.empty_like(places)
        for at in range(start, start + self.piece, self.block):
            np.add(places, np.uint64(at), out=words)
            np.bitwise_xor(words, np.uint64(seed * 0x9E3779B9), out=words)
            np.multiply(words, np.uint64(0xBF58476D1CE4E5B9), out=words)
            np.right_shift(words, np.uint64(29), out=shifted)
            np.bitwise_xor(words, shifted, out=words)
            if invert:
                np.invert(words, out=words)
            yield self._memory[at:at + self.block], words

    def _all(self, job, go_on) -> list:
        found = []
        for done in [self._pool.submit(job, start) for start in range(0, self.words, self.piece)]:
            go_on()
            found.append(done.result())
        return found

    def fill(self, seed: int, invert: bool, go_on) -> None:
        def job(start: int) -> None:
            for memory, words in self._patterns(start, seed, invert):
                np.copyto(memory, words)
        self._all(job, go_on)

    def wrong_bits(self, seed: int, invert: bool, go_on) -> int:
        def job(start: int) -> int:
            wrong = 0
            for memory, words in self._patterns(start, seed, invert):
                np.bitwise_xor(words, memory, out=words)
                if words.any():
                    wrong += int(np.bitwise_count(words).sum())
            return wrong
        return sum(self._all(job, go_on))

    def flip(self) -> None:
        self._memory[self.words // 3] ^= np.uint64(1 << 41)

    def __enter__(self) -> "Field":
        return self

    def __exit__(self, *_: object) -> None:
        """Gives the memory back piece by piece. All at once would take seconds, and nothing else could run then."""
        self._pool.shutdown(cancel_futures=True)
        self._memory = None
        for at in range(0, self.words * 8, 64 * MIB) if hasattr(mmap, "MADV_DONTNEED") else ():
            self._pages.madvise(mmap.MADV_DONTNEED, at, 64 * MIB)


def testable_gb(bench: Bench) -> tuple[float, float]:
    """What a test may take, and all memory. Two GB and a tenth of all stay free, far from the watchdog's limit, and
    less on a phone."""
    memory = bench.sensors.memory_gb()
    if memory is None:
        raise NotChecked("NO_SENSOR", "the system doesn't tell how much memory is free")
    left = bench.ram_left_gb + bench.ram_left_share * memory[1]
    size = min(memory[0] * 0.6, memory[0] - left, bench.ram_most_gb)
    if size < bench.ram_least_gb:
        raise NotChecked("LOW_MEMORY", f"only {memory[0]:.1f} GB are free")
    return size, memory[1]


def bits(wrong: int, field: Field, total: float, seconds: float, told: str) -> Measurement:
    return Measurement([metric("mismatched_bits", wrong, "count"), metric("gb_tested", field.gb, "GB", 2),
                        metric("gb_fitted", total, "GB", 2)], round(seconds, 1),
                       f"{field.gb:.1f} of {total:.1f} GB, {told}")


@probe("RAM-01")
def main_memory(bench: Bench) -> Found:
    size, total = testable_gb(bench)
    go_on, seconds = bench.run.go_on, bench.lasting(20)
    with Field(size) as field:
        start = time.perf_counter()
        field.fill(1, False, go_on)
        field.flip()
        plant = bits(field.wrong_bits(1, False, go_on), field, total, time.perf_counter() - start, "once")
        wrong, passes, start = 0, 0, time.perf_counter()
        while passes < 2 or time.perf_counter() - start < seconds:
            seed, invert = 2 + passes // 2, passes % 2 == 1
            field.fill(seed, invert, go_on)
            wrong, passes = wrong + field.wrong_bits(seed, invert, go_on), passes + 1
        return Found(plant, bits(wrong, field, total, time.perf_counter() - start,
                                 f"{passes} times written and compared, each pattern also upside down"))


@probe("RAM-02")
def long_hold(bench: Bench) -> Found:
    """The plant sits in a small field of its own that is held just as long. Its bit flips in the middle of the hold."""
    size, total = testable_gb(bench)
    go_on, seconds, sums = bench.run.go_on, bench.lasting(240), KnownSums()
    with Field(size) as field, Field(0.1) as small:
        for one in (field, small):
            one.fill(9, False, go_on)
        with Crew(system.cores(), lambda _: sums.answer()) as crew:
            crew.work_for(seconds / 2, go_on)
            small.flip()
            crew.work_for(seconds / 2, go_on)
        told = f"held for {seconds:g} s while all cores worked"
        return Found(bits(small.wrong_bits(9, False, go_on), small, total, seconds, told),
                     bits(field.wrong_bits(9, False, go_on), field, total, seconds, told))


@probe("RAM-03")
def rush_hour(bench: Bench) -> Found:
    """All cores copy and compare at the same time, 32 MiB each, so that the caches can't help."""
    testable_gb(bench)
    cpus, size = list(system.cores()), 32 * MIB
    rng = np.random.default_rng()
    here = {cpu: rng.integers(0, 256, size=size, dtype=np.uint8) for cpu in cpus}
    there = {cpu: np.empty(size, dtype=np.uint8) for cpu in cpus}
    notes = {cpu: np.empty(MIB, dtype=bool) for cpu in cpus}        # used again and again, see Field

    def rush(seconds: float, spoil: bool) -> Measurement:
        wrong, spoiled = dict.fromkeys(cpus, 0), threading.Event()

        def job(cpu: int) -> None:
            np.copyto(there[cpu], here[cpu])
            if spoil and not spoiled.is_set():
                spoiled.set()
                there[cpu][4321] ^= 0xFF
            for at in range(0, size, MIB):
                np.not_equal(there[cpu][at:at + MIB], here[cpu][at:at + MIB], out=notes[cpu])
                wrong[cpu] += bool(notes[cpu].any())
        with Crew(cpus, job) as crew:
            crew.work_for(seconds, bench.run.go_on)
        return Measurement([metric("mismatches", sum(wrong.values()), "count")], seconds,
                           f"{crew.total} copies of 32 MiB on {len(cpus)} cores in {seconds:g} s")
    return Found(rush(1, True), rush(bench.lasting(20), False))


def copier(bench: Bench):
    """Two arrays far larger than the last cache, and a function that times copies of one into the other."""
    params, cpus = bench.run.params("RAM-04"), list(system.cores())
    elements = max(params["min_llc_multiple"] * bench.cache_bytes(), 256 * MIB) // 8
    share = elements // len(cpus) + 1
    if 2 * share * len(cpus) * 8 / 1e9 > testable_gb(bench)[0]:
        raise NotChecked("LOW_MEMORY", "the two arrays don't fit into free memory")
    source, target = np.ones(share * len(cpus)), np.zeros(share * len(cpus))

    def best_of(rounds: int, copies: int) -> float:
        """As STREAM does: the best round counts. `copies` 2 is the planted fault, the work is really done twice."""
        def one(start: int) -> None:
            for _ in range(copies):
                np.copyto(target[start:start + share], source[start:start + share])
        times = []
        with ThreadPoolExecutor(len(cpus)) as pool:
            for _ in range(rounds + 1):
                bench.run.go_on()
                start = time.perf_counter()
                list(pool.map(one, range(0, len(source), share)))
                times.append(time.perf_counter() - start)
        return params["bytes_per_elem"] * len(source) / min(times[1:]) / 1e9     # the first round wakes up the threads
    return best_of, len(source) * 8 / 1e9


@probe("RAM-04")
def stream_copy(bench: Bench) -> Found:
    best_of, array_gb = copier(bench)
    fast, slow = best_of(15, 1), best_of(5, 2)
    best = bench.run.history.reference("ram_gb_s")
    bench.run.values["ram_gb_s"] = fast
    told = system.memory_modules() or sysprobe.stored(bench.run.history.path.parent)
    if rated := sysprobe.rated_gb_s(told):
        def against_rated(gb_s: float) -> Measurement:
            return Measurement([metric("bandwidth_ratio", gb_s / rated, "ratio", 3),
                                metric("measured_gb_s", gb_s, "GB/s", 1), metric("rated_gb_s", rated, "GB/s", 1)], 2,
                               f"STREAM Copy of {array_gb:.2f} GB with one thread per core")
        return Found(against_rated(slow), against_rated(fast))
    if best is None:
        raise NotChecked("NO_BASELINE", f"{bench.rated_ram}, and there is no earlier run",
                         [metric("measured_gb_s", fast, "GB/s", 1)])

    def measured(gb_s: float) -> Measurement:
        return Measurement([metric("bandwidth_vs_baseline", gb_s / best, "ratio", 3),
                            metric("measured_gb_s", gb_s, "GB/s", 1), metric("baseline_ref_gb_s", best, "GB/s", 1)], 2,
                           f"STREAM Copy of {array_gb:.2f} GB with one thread per core",
                           mode="RUN:LIMITED", limited=bench.rated_ram,
                           reference="baseline")
    return Found(measured(slow), measured(fast))


def largest_programs(called: Callable[[str], str], most: int = 5) -> str:
    """Who holds most of the memory. Only names, never command lines. Programs of the same name count together."""
    names = sorted(((gb, name) for name, gb in system.memory_by_program().items() if gb >= 0.3), reverse=True)
    return ", ".join(f"{called(name)} {gb:.1f} GB" for gb, name in names[:most])


@probe("RAM-05")
def room_in_memory(bench: Bench) -> Found:
    """Fills as much as a model of this size needs, and watches whether the system starts to swap."""
    free = bench.sensors.memory_gb()[0]
    needed = bench.model_gb()
    size, start = min(needed, testable_gb(bench)[0]), bench.run.sidecar.now()
    with Field(size) as field:
        field.fill(1, False, bench.run.go_on)
        pause(max(2.0, 3 * bench.run.sidecar.period_s), bench.run.go_on)
    rates = [look["swap_in_mb_s"] for look in bench.run.sidecar.since(start, "machine") if "swap_in_mb_s" in look]

    names = largest_programs(bench.called)

    def measured(seen: list[float]) -> Measurement:
        return Measurement([metric("swap_in_mb_s", statistics.mean(seen) if seen else None, "MB/s", 2),
                            metric("free_gb", free, "GB", 2), metric("filled_gb", size, "GB", 2)], 2,
                           f"{size:.1f} GB filled, {len(seen)} readings of the swap counter"
                           + (f"; most memory: {names}" if names else ""))
    return Found(measured([200.0] * max(1, len(rates))), measured(rates))
