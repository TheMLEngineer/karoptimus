"""Tests of the processor and the memory: right sums on every core, and memory that keeps what it's given."""

import hashlib
import queue
import statistics
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from karoptimus.adapters import cpu
from karoptimus.adapters.base import Context, Measurement, NotChecked, Probe, metric
from karoptimus.adapters.load import Crew, for_seconds

MIB = 1024 * 1024


class Sums:
    """Three kinds of work with a known answer: SHA-256, a whole-number product, and unpacking."""

    def __init__(self, seed: int = 5):
        rng = np.random.default_rng(seed)
        self.block = rng.integers(0, 64, size=512 * 1024, dtype=np.uint8).tobytes()
        self.packed = zlib.compress(self.block, 6)
        self.a, self.b = (rng.integers(-1000, 1000, size=(96, 96)) for _ in range(2))
        self.known = self.work()
        if self.work() != self.known:
            raise RuntimeError("two runs of the same sum disagree before the test began")

    def work(self, flip: bool = False) -> tuple:
        product = self.a @ self.b
        if flip:
            product[3, 7] ^= 1      # the planted fault: one bit of one result
        return (hashlib.sha256(self.block).digest(), hashlib.sha256(product.tobytes()).digest(),
                zlib.crc32(zlib.decompress(self.packed)))


def _wrong_cores(sums: Sums, context: Context, seconds: float, flip_on: int | None = None) -> tuple[dict, int]:
    """Wrong answers per core, and how many rounds all cores did together."""
    wrong = dict.fromkeys(cpu.one_per_core(), 0)
    waiting = {flip_on}

    def work(number: int) -> None:
        flip = number in waiting
        waiting.discard(number)
        wrong[number] += sums.work(flip) != sums.known
    with Crew(wrong, work) as crew:
        for_seconds(context.go_on, seconds, crew)
    if not all(crew.rounds.values()):
        raise RuntimeError("one core never got to work")
    return wrong, sum(crew.rounds.values())


def cpu_01(context: Context, seconds: float = 20) -> Probe:
    sums = Sums()

    def measured(found: tuple[dict, int], took: float) -> Measurement:
        wrong, rounds = found
        worst = max(wrong, key=wrong.get)
        return Measurement([metric("mismatches", sum(wrong.values()), "count", expected=0),
                            *([metric("core_id", worst, "count")] if wrong[worst] else [])], took,
                           f"{rounds} rounds of three sums on {len(wrong)} cores in {took:g} s")
    marked = list(cpu.one_per_core())[-1]
    plant = measured(_wrong_cores(sums, context, 1, marked), 1)
    if {"name": "core_id", "value": marked, "unit": "count"} not in plant.metrics:
        plant = Measurement([metric("mismatches", 0, "count")], 1, "the wrong core was named")
    return Probe(plant, measured(_wrong_cores(sums, context, seconds), seconds))


def _passed_on(context: Context, seconds: float, spoil: bool = False) -> tuple[int, int]:
    """Every core hands blocks to the next one, which checks them. Returns wrong blocks and all blocks."""
    cpus = list(cpu.one_per_core())
    boxes = {number: queue.Queue(2) for number in cpus}
    after = dict(zip(cpus, cpus[1:] + cpus[:1], strict=True))
    wrong, rngs = dict.fromkeys(cpus, 0), {number: np.random.default_rng(number) for number in cpus}
    spoiled = threading.Event()

    def work(number: int) -> None:
        block = rngs[number].integers(0, 256, size=256 * 1024, dtype=np.uint8)      # larger than the first cache
        told = zlib.crc32(block)
        if spoil and not spoiled.is_set():
            spoiled.set()
            block[1000] ^= 0x10
        try:
            boxes[after[number]].put((block, told), timeout=0.05)
            got, crc = boxes[number].get(timeout=0.05)
        except (queue.Full, queue.Empty):
            return
        wrong[number] += zlib.crc32(got) != crc
    with Crew(cpus, work) as crew:
        for_seconds(context.go_on, seconds, crew)
    for number in cpus:         # blocks that were still on their way
        while not boxes[number].empty():
            got, crc = boxes[number].get()
            wrong[number] += zlib.crc32(got) != crc
    return sum(wrong.values()), sum(crew.rounds.values())


def cpu_03(context: Context, seconds: float = 15) -> Probe:
    def measured(found: tuple[int, int], took: float) -> Measurement:
        return Measurement([metric("mismatches", found[0], "count", expected=0)], took,
                           f"{found[1]} blocks of 256 KiB passed from core to core in {took:g} s")
    return Probe(measured(_passed_on(context, 1, spoil=True), 1), measured(_passed_on(context, seconds), seconds))


def weakest(found: dict[int, tuple], kinds: dict[int, str]) -> tuple[int, float]:
    """The core that is slowest compared with the middle of its own kind."""
    middle = {kind: statistics.median(found[number][0] for number in found if kinds[number] == kind)
              for kind in set(kinds.values())}
    ratios = {number: ns / middle[kinds[number]] for number, (ns, _) in found.items()}
    slowest = max(ratios, key=ratios.get)
    return slowest, ratios[slowest]


def cpu_05(context: Context, seconds: float = 5) -> Probe:
    kinds = cpu.one_per_core()
    params = context.params("CPU-04")
    lengths = params["n_short"], params["n_long"]
    context.go_on()
    real = cpu.ns_per_add(list(kinds), *lengths, seconds)
    marked = list(kinds)[1]
    slowed = cpu.ns_per_add(list(kinds), *lengths, 1, stretch={marked: 1.3})

    def measured(found: dict, took: float) -> Measurement:
        core, ratio = weakest(found, kinds)
        return Measurement([metric("slowest_core_ratio", round(ratio, 3), "ratio"), metric("core_id", core, "count")],
                           took, f"{len(kinds)} cores at the same time for {took:g} s, each against its own kind")
    plant = measured(slowed, 1)
    if weakest(slowed, kinds)[0] != marked:
        plant = Measurement([metric("slowest_core_ratio", 1.0, "ratio")], 1, "the wrong core was named")
    return Probe(plant, measured(real, seconds))


def cpu_06(context: Context, cycles: int = 20) -> Probe:
    sums = Sums()

    def bursts(count: int, flip: bool) -> Measurement:
        wrong = rounds = 0
        for number in range(count):
            found, done = _wrong_cores(sums, context, 1, next(iter(cpu.one_per_core())) if flip else None)
            wrong, rounds = wrong + sum(found.values()), rounds + done
            if number < count - 1:
                for_seconds(context.go_on, 1)
        return Measurement([metric("mismatches", wrong, "count", expected=0)], 2 * count,
                           f"{count} times 1 s of full load and 1 s of rest, {rounds} rounds of three sums")
    return Probe(bursts(1, True), bursts(cycles, False))


# ---- Memory ----

class Pattern:
    """A large piece of memory, filled with numbers that follow from their place, in pieces and with many threads."""

    piece = 32 * MIB // 8

    def __init__(self, size_gb: float, threads: int):
        self.words = max(1, int(size_gb * 1e9 / 8 / self.piece)) * self.piece
        self.memory = np.empty(self.words, dtype=np.uint64)
        self.pool = ThreadPoolExecutor(threads)
        self.gb = self.words * 8 / 1e9

    def _expected(self, start: int, seed: int, invert: bool) -> np.ndarray:
        place = np.arange(start, start + self.piece, dtype=np.uint64)
        place += np.uint64(seed)
        place *= np.uint64(0x9E3779B97F4A7C15)
        place ^= place >> np.uint64(31)
        return ~place if invert else place

    def _each(self, work, go_on) -> list:
        waiting = [self.pool.submit(work, start) for start in range(0, self.words, self.piece)]
        done = []
        for job in waiting:
            go_on()
            done.append(job.result())
        return done

    def fill(self, seed: int, invert: bool, go_on) -> None:
        def one(start: int) -> None:
            self.memory[start:start + self.piece] = self._expected(start, seed, invert)
        self._each(one, go_on)

    def wrong_bits(self, seed: int, invert: bool, go_on) -> int:
        def one(start: int) -> int:
            differ = self.memory[start:start + self.piece] ^ self._expected(start, seed, invert)
            return int(np.bitwise_count(differ).sum())
        return sum(self._each(one, go_on))

    def flip(self) -> None:
        self.memory[self.words // 3] ^= np.uint64(1 << 41)

    def close(self) -> None:
        self.pool.shutdown(cancel_futures=True)
        self.memory = None


def size_to_test(available_gb: float, total_gb: float, most_gb: float = 8) -> float:
    """Half of what's free, and always clear of the watchdog's limits."""
    size = min(available_gb / 2, available_gb - 2 - 0.1 * total_gb, most_gb)
    if size < 0.5:
        raise NotChecked("LOW_MEMORY", f"only {available_gb:.1f} GB are free")
    return size


def _bits(wrong: int, tested_gb: float, total_gb: float, took: float, told: str) -> Measurement:
    return Measurement([metric("mismatched_bits", wrong, "count", expected=0),
                        metric("gb_tested", round(tested_gb, 2), "GB"),
                        metric("gb_fitted", round(total_gb, 2), "GB")], round(took, 1), told)


def ram_01(context: Context, memory: tuple[float, float], seconds: float = 20) -> Probe:
    available, total = memory
    pattern = Pattern(size_to_test(available, total), len(cpu.one_per_core()))
    try:
        start = time.perf_counter()
        pattern.fill(1, False, context.go_on)
        pattern.flip()
        plant = _bits(pattern.wrong_bits(1, False, context.go_on), pattern.gb, total, time.perf_counter() - start,
                      f"{pattern.gb:.1f} GB once")
        start, wrong, seed = time.perf_counter(), 0, 2
        while seed == 2 or time.perf_counter() - start < seconds:
            for invert in (False, True):
                pattern.fill(seed, invert, context.go_on)
                wrong += pattern.wrong_bits(seed, invert, context.go_on)
            seed += 1
        took = time.perf_counter() - start
        return Probe(plant, _bits(wrong, pattern.gb, total, took,
                                  f"{pattern.gb:.1f} of {total:.1f} GB, {2 * (seed - 2)} times written and compared"))
    finally:
        pattern.close()


def ram_02(context: Context, memory: tuple[float, float], hold_s: float = 240) -> Probe:
    """The plant lies in a small block of its own, which is held just as long and flipped halfway."""
    available, total = memory
    big, small = Pattern(size_to_test(available, total), len(cpu.one_per_core())), Pattern(0.1, 2)
    sums = Sums()
    try:
        big.fill(9, False, context.go_on)
        small.fill(9, False, context.go_on)
        with Crew(cpu.one_per_core(), lambda number: sums.work()) as crew:
            for_seconds(context.go_on, hold_s / 2, crew)
            small.flip()
            for_seconds(context.go_on, hold_s / 2, crew)
        told = f"held for {hold_s:g} s while all cores worked"
        return Probe(_bits(small.wrong_bits(9, False, context.go_on), small.gb, total, hold_s, told),
                     _bits(big.wrong_bits(9, False, context.go_on), big.gb, total, hold_s,
                           f"{big.gb:.1f} of {total:.1f} GB, {told}"))
    finally:
        big.close()
        small.close()


def ram_03(context: Context, available_gb: float, seconds: float = 20) -> Probe:
    """All cores copy and compare at once. Each has blocks of its own, larger than its share of the caches."""
    cpus = list(cpu.one_per_core())
    if available_gb < 4:
        raise NotChecked("LOW_MEMORY", f"only {available_gb:.1f} GB are free")
    rng = np.random.default_rng()
    sources = {number: rng.integers(0, 2 ** 63, size=16 * MIB // 8, dtype=np.uint64) for number in cpus}
    targets = {number: np.empty_like(sources[number]) for number in cpus}

    def rush(took: float, spoil: bool) -> Measurement:
        wrong, spoiled = dict.fromkeys(cpus, 0), threading.Event()

        def work(number: int) -> None:
            np.copyto(targets[number], sources[number])
            if spoil and not spoiled.is_set():
                spoiled.set()
                targets[number].view(np.uint8)[12345] ^= 0xFF
            wrong[number] += not np.array_equal(targets[number], sources[number])
        with Crew(cpus, work) as crew:
            for_seconds(context.go_on, took, crew)
        rounds = sum(crew.rounds.values())
        return Measurement([metric("mismatches", sum(wrong.values()), "count", expected=0)], took,
                           f"{rounds} copies of 16 MiB on {len(cpus)} cores in {took:g} s")
    return Probe(rush(1, True), rush(seconds, False))


def ram_04(context: Context, available_gb: float, cache_bytes: int, rated_gb_s: float | None,
           rounds: int = 15) -> Probe:
    """STREAM Copy with one thread per core. Counted are 8 bytes read and 8 written per element."""
    params = context.params("RAM-04")
    cpus = list(cpu.one_per_core())
    share = max(params["min_llc_multiple"] * cache_bytes, 256 * MIB) // 8 // len(cpus) + 1
    count = share * len(cpus)
    if 2 * count * 8 / 1e9 > available_gb / 2:
        raise NotChecked("LOW_MEMORY", f"only {available_gb:.1f} GB are free")
    source, target = np.ones(count), np.zeros(count)

    def once(pool: ThreadPoolExecutor, wait: bool) -> float:
        context.go_on()
        start = time.perf_counter()
        list(pool.map(lambda at: np.copyto(target[at:at + share], source[at:at + share]), range(0, count, share)))
        if wait:
            time.sleep(time.perf_counter() - start)
        return params["bytes_per_elem"] * count / (time.perf_counter() - start) / 1e9
    with ThreadPoolExecutor(len(cpus)) as pool:
        once(pool, False)
        slow = max(once(pool, True) for _ in range(5))
        fast = max(once(pool, False) for _ in range(rounds))        # STREAM counts the best round
    context.remember["ram_gb_s"] = fast
    best = context.history.reference("ram_gb_s")
    if rated_gb_s is None and best is None:
        raise NotChecked("NO_BASELINE", "the rated speed needs karoptimus-sysprobe, and there is no earlier run",
                         [metric("measured_gb_s", round(fast, 1), "GB/s")])

    def measured(gb_s: float) -> Measurement:
        now, told = metric("measured_gb_s", round(gb_s, 1), "GB/s"), f"{rounds} copies of {count * 8 / 1e9:.2f} GB"
        if rated_gb_s:
            return Measurement([metric("bandwidth_ratio", round(gb_s / rated_gb_s, 3), "ratio"), now,
                                metric("rated_gb_s", rated_gb_s, "GB/s")], 0, told)
        return Measurement([metric("bandwidth_vs_baseline", round(gb_s / best, 3), "ratio"), now,
                            metric("baseline_ref_gb_s", round(best, 1), "GB/s")], 0, told, mode="RUN:LIMITED",
                           limited="the rated speed of the memory needs root", reference="baseline")
    return Probe(measured(slow), measured(fast))


def ram_05(context: Context, memory: tuple[float, float], needed_gb: float) -> Probe:
    available, total = memory
    fill_gb = min(needed_gb, size_to_test(available, total))
    started = context.sidecar.now()
    pattern = Pattern(fill_gb, 8)
    try:
        pattern.fill(1, False, context.go_on)
        for_seconds(context.go_on, 2)
    finally:
        pattern.close()
    rates = [values["swap_in_mb_s"] for values in context.sidecar.since(started, "machine")
             if "swap_in_mb_s" in values]

    def measured(swapped: list[float]) -> Measurement:
        return Measurement([
            metric("swap_in_mb_s", round(statistics.mean(swapped), 2) if swapped else None, "MB/s"),
            metric("free_gb", round(available, 2), "GB"), metric("needed_gb", round(needed_gb, 2), "GB"),
            metric("filled_gb", round(fill_gb, 2), "GB")], 0,
            f"{fill_gb:.1f} GB filled, {len(swapped)} readings of the swap counter")
    return Probe(measured([200.0] * max(1, len(rates))), measured(rates))
