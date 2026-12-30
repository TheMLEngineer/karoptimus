"""Small reads from the phone's storage. An app can't start 32 programs, so 32 threads ask."""

import contextlib
import statistics
import threading
import time
import zlib

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.here import storage
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.probes import drive
from karoptimus.adapters.shared.probes.drive import aligned

READERS, LATE_S = 32, 0.03      # the planted fault waits longer than the mark of the first day allows,
LATE_BESTS = 2.0                # and twice as long as the best day, as the catalog says. Slow storage needs 60 ms
P99 = "drive_p99_ms"
QUICK_MIB, QUICK_GB_S = 48, "drive_quick_read_gb_s"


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


@probe("SSD-04", "android")
def loading_speed(bench: Bench) -> Found:
    """The long check reads the AI model, which has been lying here for a while. The quick one needs no model: it writes
    a small file, reads it back past the cache and compares every piece. The file has no name from its first moment on,
    so nothing of it can stay."""
    if bench.run.level != "L1_SMOKE":
        with contextlib.suppress(NotChecked):
            bench.model()
            return drive.loading_speed(bench)
    size = QUICK_MIB * drive.MIB
    free, best = drive.check_room(bench, size / 1e9), bench.run.history.reference(QUICK_GB_S)
    with drive.scratch_file(bench, size / 1e9) as file:
        sums, back, wrong = drive.write_random(bench, file, size), aligned(drive.PIECE), 0
        fast = max(drive.read_gb_s(bench, file, size) for _ in range(3))
        for place, known in enumerate(sums):
            file.read(back, place * drive.PIECE)
            wrong += zlib.crc32(back) != known
        slow = drive.read_gb_s(bench, file, size, held_to=min(fast, best or fast, 2 * drive.FIRST_DAY_PLANT) / 2)
    if wrong:       # no speed for wrong data. SSD-03 is the check that calls it a fault
        raise NotChecked("NO_SENSOR", f"{wrong} of {len(sums)} pieces came back changed, so their speed says nothing")
    bench.run.values[QUICK_GB_S] = fast

    def measured(gb_s: float) -> Measurement:
        values = [metric("read_gb_s", gb_s, "GB/s", 3), metric("mismatches", wrong, "count"),
                  metric("free_gb", free, "GB", 1)]
        if best:
            values += [metric("read_vs_baseline", gb_s / best, "ratio", 3),
                       metric("baseline_ref_gb_s", best, "GB/s", 3)]
        return Measurement(values, 1, f"{QUICK_MIB} MiB written, read back past the cache and compared, best of 3",
                           mode="RUN:LIMITED", limited=f"no rated speed for a drive on the bus {storage.bus()}",
                           reference="baseline" if best else "first_day")
    return Found(measured(slow), measured(fast))
