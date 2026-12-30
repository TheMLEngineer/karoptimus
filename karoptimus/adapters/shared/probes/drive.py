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
from karoptimus.adapters.here import storage
from karoptimus.adapters.shared import models
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.probes.readings import damaged
from karoptimus.engine.downloader import file_sha256
from karoptimus.engine.room import heavy_write_gb
from karoptimus.engine.watchdog import drive_floor_gb, drive_tier

MIB = 1024 ** 2
PIECE = 8 * MIB


def aligned(size: int) -> mmap.mmap:
    """O_DIRECT, the way past the system's cache, needs memory that starts at a page."""
    return mmap.mmap(-1, size)


def check_room(bench: Bench, gb: float) -> float:
    """The room that this user may use. A file must leave enough of it for the watchdog and for everybody else."""
    room, limits = bench.sensors.room(), bench.run.catalog["watchdog"]
    usable, floor = room.drive_free_gb, drive_floor_gb(limits, room.drive_total_gb, drive_tier(bench.platform, "heavy"))
    if room.drive_read_only:
        raise NotChecked("LOW_STORAGE", "the drive is read-only")
    if usable < floor or usable - gb < floor + 1:
        raise NotChecked("LOW_STORAGE", f"{gb:.1f} GB on the drive are too much: {usable:.1f} GB are usable, "
                                        f"and {floor:.0f} GB have to stay free")
    return usable


@contextlib.contextmanager
def scratch_file(bench: Bench, gb: float):
    """An open file for direct access that is gone afterwards, whatever happens."""
    if not bench.run.writes_allowed:
        raise NotChecked("WEAR", "SSD-01 found damage, so nothing is written to this drive")
    if "SSD-01" not in bench.run.seen and not storage.OWN_ROOM:      # this run hasn't asked the drive yet
        if damaged(storage.drive_record()):
            raise NotChecked("WEAR", "the drive reports damage, so nothing is written to it")
    check_room(bench, gb)
    folder = models.folder().parent / "scratch"
    folder.mkdir(parents=True, exist_ok=True)
    file = storage.DirectFile(folder / f"{os.getpid()}.bin", new=True)
    try:
        yield file
    finally:
        file.close()


def room_for_a_copy(bench: Bench, path: Path) -> None:
    """Some systems can keep a spoiled copy of a model only in a file, and a file needs room. A test asks this before
    its work begins: without the planted fault it would have no verdict in the end, and the time would be lost."""
    if storage.FlippedCopy.on_drive:
        if not bench.run.writes_allowed:
            raise NotChecked("WEAR", "SSD-01 found damage, so no spoiled copy of the model is written")
        check_room(bench, path.stat().st_size / 1e9)


def flipped_copy(bench: Bench, path: Path, place: int, bit: int) -> storage.FlippedCopy:
    """The same model with one flipped bit."""
    room_for_a_copy(bench, path)
    return storage.FlippedCopy(path, place, bit)


def write_random(bench: Bench, file: storage.DirectFile, size: int) -> list[int]:
    """Random data, new for every piece. Returns the checksums."""
    rng, block, sums = np.random.default_rng(), aligned(PIECE), []
    view = np.frombuffer(block, dtype=np.uint64)
    for at in range(0, size, PIECE):
        bench.run.go_on()
        view[:] = rng.integers(0, 2 ** 63, size=PIECE // 8, dtype=np.uint64)
        sums.append(zlib.crc32(block))
        file.write(block, at)
    file.flush()
    return sums


@probe("SSD-02")
def models_intact(bench: Bench) -> Found:
    path = models.cached()
    if path is None:
        raise NotChecked("USER_SKIPPED", "no model here whose published checksum is known")

    def measured(file: Path, planted: bool) -> Measurement:
        told = (f"{storage.FlippedCopy.where} with one changed bit" if planted
                else f"{path.name}, {models.SIZE / 1e9:.2f} GB")
        return Measurement([metric("sha256_equal", file_sha256(file) == models.SHA256, "bool")], 1, told)
    with flipped_copy(bench, path, models.SIZE // 2, 5) as spoiled:
        plant = measured(spoiled, True)
    return Found(plant, measured(path, False))


@probe("SSD-03")
def write_and_read_back(bench: Bench) -> Found:
    small = bench.numbers("SSD-03").get("mib")
    gb = small * MIB / 1e9 if small else max(0.25, bench.file_gb * bench.shorter)

    def compare(size: int, spoil: bool) -> Measurement:
        start = time.perf_counter()
        with scratch_file(bench, size / 1e9) as file:
            sums = write_random(bench, file, size)
            if spoil:       # one byte, on the drive itself
                block = aligned(storage.SMALL)
                file.read(block, 5 * storage.SMALL)
                block[17] ^= 0x40
                file.write(block, 5 * storage.SMALL)
                file.flush()
            back, wrong = aligned(PIECE), 0
            for place, known in enumerate(sums):
                bench.run.go_on()
                file.read(back, place * PIECE)
                wrong += zlib.crc32(back) != known
        return Measurement([metric("mismatches", wrong, "count"), metric("gb_tested", size / 1e9, "GB", 2)],
                           round(time.perf_counter() - start, 1),
                           f"{size / 1e9:.1f} GB of random data, written and read back past the system's cache")
    return Found(compare(64 * MIB, True), compare(round(gb * 1e9) // PIECE * PIECE, False))


def read_gb_s(bench: Bench, file: storage.DirectFile, size: int, held_to: float | None = None) -> float:
    """Large direct reads, four at a time, at most 4 GB. `held_to` is the planted fault: each read is held up until it's
    as slow as that, for about 2 s in all. To read everything twice isn't enough: some storage answers the second time
    from a cache."""
    places = range(0, size - PIECE + 1, PIECE)[:512]
    lasts = 4 * PIECE / 1e9 / held_to if held_to else 0
    if lasts:
        places = places[:4 * max(1, int(2 / lasts))]

    def one(at: int) -> None:
        end = time.perf_counter() + lasts
        block = aligned(PIECE)
        file.read(block, at)
        block.close()
        time.sleep(max(0, end - time.perf_counter()))
    bench.run.go_on()
    start = time.perf_counter()
    with ThreadPoolExecutor(4) as pool:
        for _ in pool.map(one, places):
            bench.run.go_on()
    return len(places) * PIECE / (time.perf_counter() - start) / 1e9


@probe("SSD-04")
def loading_speed(bench: Bench) -> Found:
    """The model file, which has been lying here for a while, against a file that was just written."""
    path = bench.model()
    old = storage.DirectFile(path)
    size = path.stat().st_size // PIECE * PIECE
    bus, best = storage.bus(), bench.run.history.reference("drive_read_gb_s")
    try:
        with scratch_file(bench, size / 1e9) as fresh:
            write_random(bench, fresh, size)
            fresh_gb_s = max(read_gb_s(bench, fresh, size) for _ in range(3))
        old_gb_s = max(read_gb_s(bench, old, size) for _ in range(3))
        # Without a rated speed and a best day, the mark is far below most drives, so half the speed is not slow enough
        half = min(old_gb_s, best or old_gb_s) / 2
        slow_gb_s = read_gb_s(bench, old, size,
                              held_to=half if bus in KNOWN_BUSES or best else min(half, FIRST_DAY_PLANT))
    finally:
        old.close()
    bench.run.values["drive_read_gb_s"] = old_gb_s

    def measured(gb_s: float) -> Measurement:
        values = [metric("bus", bus, "text"), metric("read_gb_s", gb_s, "GB/s", 2),
                  metric("old_over_fresh", gb_s / fresh_gb_s, "ratio", 3), metric("old_gb_s", gb_s, "GB/s", 2),
                  metric("fresh_gb_s", fresh_gb_s, "GB/s", 2)]
        told = f"reads of 8 MiB from two files of {size / 1e9:.2f} GB, best of 3"
        if bus in KNOWN_BUSES:
            return Measurement(values, 2, told)
        if best:
            values += [metric("read_vs_baseline", gb_s / best, "ratio", 3),
                       metric("baseline_ref_gb_s", best, "GB/s", 2)]
        return Measurement(values, 2, told, mode="RUN:LIMITED", limited=f"no rated speed for a drive on the bus {bus}",
                           reference="baseline" if best else "first_day")
    return Found(measured(slow_gb_s), measured(old_gb_s))


def _reader(path: str, size: int, seconds: float, late_share: float, seed: int, gate, answers) -> None:
    """One of 32 programs. Threads would wait for Python's lock, and that would look like a slow drive."""
    small = storage.SMALL
    rng, block, times = np.random.default_rng(seed), aligned(small), []
    file = storage.DirectFile(Path(path))
    gate.wait(60)
    end = time.perf_counter() + seconds
    while (start := time.perf_counter()) < end:
        file.read(block, int(rng.integers(size // small)) * small)
        if rng.random() < late_share:
            time.sleep(0.005)
        times.append(time.perf_counter() - start)
    answers.put(times)


@probe("SSD-05")
def slowest_small_reads(bench: Bench) -> Found:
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
        size_kb = storage.SMALL // 1024
        return Measurement([metric("p99_ms", float(np.percentile(times, 99)) * 1000, "ms", 3),
                            metric("p50_ms", statistics.median(times) * 1000, "ms", 3)], seconds,
                           f"{len(times)} reads of {size_kb} KB by {readers} readers at once in {seconds:g} s")
    return Found(measured(1, 0.02), measured(max(2, bench.lasting(10)), 0))


KNOWN_BUSES = ("nvme", "sata")     # the marks know what these can do
FIRST_DAY_PLANT = 0.10      # GB/s, as the catalog plants it for a drive without a rated speed
ROUNDS = 16     # so many at most. Together they stay within the writes that SSD-06 allows


def wobble(rounds: list[float]) -> tuple[float, float, float]:
    """Mean, largest minus smallest, and how far the straight line through the rounds climbs or falls in all."""
    slope = float(np.polyfit(range(len(rounds)), rounds, 1)[0])
    return statistics.mean(rounds), max(rounds) - min(rounds), abs(slope) * (len(rounds) - 1)


def steady(rounds: list[float], window: int) -> bool:
    if len(rounds) < window:
        return False
    mean, spread, drift = wobble(rounds)
    return spread <= 0.20 * mean and drift <= 0.10 * mean


@probe("SSD-06")
def after_the_fast_lane(bench: Bench) -> Found:
    """Rounds over the same file until five in a row are steady, as SNIA's test specification has it, or until as much
    is written as this drive may take."""
    params, usable = bench.run.params("SSD-06"), check_room(bench, 0)
    window = params["window_rounds"]
    most_gb = heavy_write_gb(params, usable) * max(bench.shorter, 0.05)
    size = int(most_gb * 1e9 / ROUNDS) // PIECE * PIECE
    if size < 8 * PIECE or usable - size / 1e9 < params["left_min_gb"]:
        raise NotChecked("LOW_STORAGE", f"{usable:.0f} GB of room are too few to fill the drive's fast lane")
    speeds: list[float] = []
    with scratch_file(bench, size / 1e9) as file:
        block = aligned(PIECE)
        np.frombuffer(block, dtype=np.uint64)[:] = np.random.default_rng().integers(0, 2 ** 63, PIECE // 8, np.uint64)
        while len(speeds) < ROUNDS and not steady(speeds[-window:], window):
            start = time.perf_counter()
            for at in range(0, size, PIECE):
                bench.run.go_on()
                file.write(block, at)
            file.flush()
            speeds.append(size / (time.perf_counter() - start) / 1e6)

    def measured(rounds: list[float]) -> Measurement:
        mean, spread, drift = wobble(rounds)
        return Measurement([metric("round_spread", spread / mean, "ratio", 3),
                            metric("round_trend", drift / mean, "ratio", 3),
                            metric("round_range_mb_s", spread, "MB/s", 1), metric("round_drift_mb_s", drift, "MB/s", 1),
                            metric("round_mean_mb_s", mean, "MB/s", 1)], round(len(speeds) * size / 1e6 / mean, 1),
                           f"the last {window} of {len(speeds)} rounds of {size / 1e9:.1f} GB: "
                           f"{', '.join(f'{speed:.0f}' for speed in rounds)} MB/s")
    last = speeds[-window:]
    return Found(measured([*last[:2], *(speed / 2 for speed in last[2:])]), measured(last))
