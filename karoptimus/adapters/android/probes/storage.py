"""Small reads from the phone's storage. An app can't start 32 programs, so 32 threads ask."""

import statistics
import threading
import time

import numpy as np

from karoptimus.adapters.base import Found, Measurement, metric
from karoptimus.adapters.here import storage
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.probes.drive import aligned

READERS, LATE_S = 32, 0.03      # the planted fault waits longer than the mark of the first day allows,
LATE_BESTS = 2.0                # and twice as long as the best day, as the catalog says. Slow storage needs 60 ms
P99 = "drive_p99_ms"


def read_times(path, size: int, seconds: float, late_share: float, late_s: float, go_on) -> list[float]:
    """The system call lets go of Python's lock, but getting the lock back takes time too. So these times are a little
    too long, never too short, and the best day was measured the same way."""
    small, gate = storage.SMALL, threading.Barrier(READERS)
    found: list[list[float]] = [[] for _ in range(READERS)]
    broken: list[BaseException] = []

    def reader(place: int) -> None:
        try:
            rng, block, file = np.random.default_rng(place), aligned(small), storage.DirectFile(path)
            try:
                gate.wait(30)
                end = time.perf_counter() + seconds
                while (start := time.perf_counter()) < end:
                    file.read(block, int(rng.integers(size // small)) * small)
                    if rng.random() < late_share:
                        time.sleep(late_s)
                    found[place].append(time.perf_counter() - start)
            finally:
                file.close()
        except BaseException as error:
            broken.append(error)
            gate.abort()
    crew = [threading.Thread(target=reader, args=(place,), daemon=True) for place in range(READERS)]
    for one in crew:
        one.start()
    while any(one.is_alive() for one in crew):
        go_on()
        time.sleep(0.05)
    if broken:
        raise RuntimeError(f"a reader broke off: {broken[0]}") from broken[0]
    return [took for one in found for took in one]


@probe("SSD-05", "android")
def slowest_small_reads(bench: Bench) -> Found:
    path = bench.model()
    size, best = path.stat().st_size, bench.run.history.reference(P99, higher_is_better=False)
    late_s = max(LATE_S, LATE_BESTS * best / 1000) if best else LATE_S

    def measured(seconds: float, late_share: float) -> Measurement:
        times = read_times(path, size, seconds, late_share, late_s, bench.run.go_on)
        p99 = float(np.percentile(times, 99)) * 1000
        values = [metric("p99_ms", p99, "ms", 3), metric("p50_ms", statistics.median(times) * 1000, "ms", 3)]
        if best:
            values += [metric("p99_vs_baseline", p99 / best, "ratio", 3), metric("baseline_ref_ms", best, "ms", 3)]
        return Measurement(values, seconds, f"{len(times)} reads of {storage.SMALL // 1024} KB by {READERS} threads at "
                                            f"once in {seconds:g} s", mode="RUN:LIMITED",
                           limited="the marks for drives of computers don't fit the storage of a phone",
                           reference="baseline" if best else "first_day")
    plant, real = measured(1, 0.05), measured(max(2, bench.lasting(10)), 0)
    bench.run.values[P99] = real.metrics[0]["value"]
    return Found(plant, real)
