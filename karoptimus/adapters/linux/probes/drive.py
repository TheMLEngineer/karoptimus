"""Tests of the drive. Nothing is written before SSD-01 has allowed it, and every file is deleted afterwards."""

import contextlib
import mmap
import multiprocessing
import os
import statistics
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.linux import models
from karoptimus.adapters.linux.bench import Linux, probe
from karoptimus.adapters.linux.probes.readings import drive_record

MIB = 1024 ** 2
PIECE = 8 * MIB


def aligned(size: int) -> mmap.mmap:
    """O_DIRECT, the way past the system's cache, needs memory that starts at a page."""
    return mmap.mmap(-1, size)


@contextlib.contextmanager
def scratch_file(bench: Linux, gb: float):
    """An open file for direct access that is gone afterwards, whatever happens."""
    if not bench.run.writes_allowed:
        raise NotChecked("WEAR", "SSD-01 found damage, so nothing is written to this drive")
    if "SSD-01" not in bench.run.seen:      # this run hasn't asked the drive yet
        record = drive_record()
        if record["critical_warning"] or record["media_errors"]:
            raise NotChecked("WEAR", "the drive reports damage, so nothing is written to it")
    room = os.statvfs(models.folder().parent if models.folder().parent.exists() else Path.home())
    usable, limits = room.f_bavail * room.f_frsize / 1e9, bench.run.catalog["watchdog"]
    empty, total = room.f_bfree * room.f_frsize / 1e9, room.f_blocks * room.f_frsize / 1e9
    if gb > usable / 4 or usable - gb < limits["drive_free_min_gb"] + 5 or \
            empty - gb < limits["drive_free_min_share"] * total + 5:
        raise NotChecked("LOW_MEMORY", f"{gb:.0f} GB on the drive are too much for the {usable:.0f} GB that are free")
    folder = models.folder().parent / "scratch"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{os.getpid()}.bin"
    file = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_DIRECT, 0o600)
    path.unlink()       # the name is gone at once. The file lives until it's closed, also after a crash
    try:
        yield file
    finally:
        os.close(file)


def write_random(bench: Linux, file: int, size: int) -> list[int]:
    """Random data, new for every piece. Returns the checksums."""
    rng, block, sums = np.random.default_rng(), aligned(PIECE), []
    view = np.frombuffer(block, dtype=np.uint64)
    for at in range(0, size, PIECE):
        bench.run.go_on()
        view[:] = rng.integers(0, 2 ** 63, size=PIECE // 8, dtype=np.uint64)
        sums.append(zlib.crc32(block))
        os.pwrite(file, block, at)
    os.fsync(file)
    return sums


@probe("SSD-02")
def models_intact(bench: Linux) -> Found:
    path = models.cached()
    if path is None:
        raise NotChecked("USER_SKIPPED", "no model here whose published checksum is known")

    def measured(file: Path, planted: bool) -> Measurement:
        told = "a copy in memory with one changed bit" if planted else f"{path.name}, {models.SIZE / 1e9:.2f} GB"
        return Measurement([metric("sha256_equal", models.sha256(file) == models.SHA256, "bool")], 1, told)
    with models.FlippedCopy(path, models.SIZE // 2, 5) as spoiled:
        plant = measured(spoiled, True)
    return Found(plant, measured(path, False))


@probe("SSD-03")
def write_and_read_back(bench: Linux) -> Found:
    gb = max(0.25, 4 * bench.shorter)

    def compare(size: int, spoil: bool) -> Measurement:
        start = time.perf_counter()
        with scratch_file(bench, size / 1e9) as file:
            sums = write_random(bench, file, size)
            if spoil:       # one byte, on the drive itself
                block = aligned(4096)
                os.preadv(file, [block], 5 * 4096)
                block[17] ^= 0x40
                os.pwrite(file, block, 5 * 4096)
                os.fsync(file)
            back, wrong = aligned(PIECE), 0
            for place, known in enumerate(sums):
                bench.run.go_on()
                os.preadv(file, [back], place * PIECE)
                wrong += zlib.crc32(back) != known
        return Measurement([metric("mismatches", wrong, "count"), metric("gb_tested", size / 1e9, "GB", 2)],
                           round(time.perf_counter() - start, 1),
                           f"{size / 1e9:.1f} GB of random data, written and read back past the system's cache")
    return Found(compare(64 * MIB, True), compare(int(gb * 1e9) // PIECE * PIECE, False))


def read_gb_s(bench: Linux, file: int, size: int, repeat: int = 1) -> float:
    """Large direct reads, four at a time. `repeat` 2 is the planted fault: everything is read twice, counted once."""
    places = [at for at in range(0, size - PIECE + 1, PIECE)][:512]     # at most 4 GB

    def one(at: int) -> None:
        block = aligned(PIECE)
        for _ in range(repeat):
            os.preadv(file, [block], at)
        block.close()
    bench.run.go_on()
    start = time.perf_counter()
    with ThreadPoolExecutor(4) as pool:
        for _ in pool.map(one, places):
            bench.run.go_on()
    return len(places) * PIECE / (time.perf_counter() - start) / 1e9


@probe("SSD-04")
def loading_speed(bench: Linux) -> Found:
    """The model file, which has been lying here for a while, against a file that was just written."""
    path = bench.model()
    old = os.open(path, os.O_RDONLY | os.O_DIRECT)
    size = path.stat().st_size // PIECE * PIECE
    try:
        with scratch_file(bench, size / 1e9) as fresh:
            write_random(bench, fresh, size)
            fresh_gb_s = max(read_gb_s(bench, fresh, size) for _ in range(3))
        old_gb_s = max(read_gb_s(bench, old, size) for _ in range(3))
        slow_gb_s = read_gb_s(bench, old, size, repeat=2)
    finally:
        os.close(old)

    def measured(gb_s: float) -> Measurement:
        return Measurement([metric("bus", bench.drive_bus(), "text"), metric("read_gb_s", gb_s, "GB/s", 2),
                            metric("old_over_fresh", gb_s / fresh_gb_s, "ratio", 3),
                            metric("old_gb_s", gb_s, "GB/s", 2), metric("fresh_gb_s", fresh_gb_s, "GB/s", 2)], 2,
                           f"reads of 8 MiB from two files of {size / 1e9:.2f} GB, best of 3")
    return Found(measured(slow_gb_s), measured(old_gb_s))


def _reader(path: str, size: int, seconds: float, late_share: float, seed: int, gate, answers) -> None:
    """One of 32 programs. Threads would wait for Python's lock, and that would look like a slow drive."""
    rng, block, times = np.random.default_rng(seed), aligned(4096), []
    file = os.open(path, os.O_RDONLY | os.O_DIRECT)
    gate.wait()
    end = time.perf_counter() + seconds
    while (start := time.perf_counter()) < end:
        os.preadv(file, [block], int(rng.integers(size // 4096)) * 4096)
        if rng.random() < late_share:
            time.sleep(0.005)
        times.append(time.perf_counter() - start)
    answers.put(times)


@probe("SSD-05")
def slowest_small_reads(bench: Linux) -> Found:
    path, readers = bench.model(), 32
    size = path.stat().st_size

    def measured(seconds: float, late_share: float) -> Measurement:
        spawn = multiprocessing.get_context("spawn")
        gate, answers = spawn.Barrier(readers), spawn.Queue()
        crew = [spawn.Process(target=_reader, args=(str(path), size, seconds, late_share, seed, gate, answers),
                              daemon=True) for seed in range(readers)]
        for one in crew:
            one.start()
        times = []
        for _ in crew:
            times += answers.get(timeout=seconds + 60)
        for one in crew:
            one.join(10)
        bench.run.go_on()
        return Measurement([metric("p99_ms", float(np.percentile(times, 99)) * 1000, "ms", 3),
                            metric("p50_ms", statistics.median(times) * 1000, "ms", 3)], seconds,
                           f"{len(times)} reads of 4 KB by {readers} readers at once in {seconds:g} s")
    return Found(measured(1, 0.02), measured(max(2, bench.lasting(10)), 0))


@probe("SSD-06")
def after_the_fast_lane(bench: Linux) -> Found:
    """Five rounds over the same file. It never takes more than 8 GB of room, and writes five times that much."""
    size = int(max(0.5, 8 * bench.shorter) * 1e9) // PIECE * PIECE
    speeds = []
    with scratch_file(bench, size / 1e9) as file:
        block = aligned(PIECE)
        np.frombuffer(block, dtype=np.uint64)[:] = np.random.default_rng().integers(0, 2 ** 63, PIECE // 8, np.uint64)
        for _ in range(5):
            start = time.perf_counter()
            for at in range(0, size, PIECE):
                bench.run.go_on()
                os.pwrite(file, block, at)
            os.fsync(file)
            speeds.append(size / (time.perf_counter() - start) / 1e6)

    def measured(rounds: list[float]) -> Measurement:
        mean = statistics.mean(rounds)
        drift = abs(float(np.polyfit(range(5), rounds, 1)[0])) * 4
        spread = max(rounds) - min(rounds)
        return Measurement([metric("round_spread", spread / mean, "ratio", 3),
                            metric("round_trend", drift / mean, "ratio", 3),
                            metric("round_range_mb_s", spread, "MB/s", 1), metric("round_drift_mb_s", drift, "MB/s", 1),
                            metric("round_mean_mb_s", mean, "MB/s", 1)], round(5 * size / 1e6 / mean, 1),
                           f"5 rounds of {size / 1e9:.1f} GB: {', '.join(f'{speed:.0f}' for speed in rounds)} MB/s")
    return Found(measured([*speeds[:2], *(speed / 2 for speed in speeds[2:])]), measured(speeds))
