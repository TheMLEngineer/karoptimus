"""The road from the drive to the card and back, and the card's memory over a longer time."""

import hashlib
import statistics
import time
import zlib

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.linux.bench import Linux, probe
from karoptimus.adapters.linux.card import SLAB, Product, exact_matrices
from karoptimus.adapters.linux.cells import Cells
from karoptimus.adapters.linux.probes.graphics import SPARE_GB, link_limits

GB_S_PER_LANE = {1: 0.25, 2: 0.5, 3: 0.985, 4: 1.969, 5: 3.938}


@probe("VRAM-03")
def long_hold(bench: Linux) -> Found:
    """The card works all the time, so that its memory stays hot. The plant is a small field that is held as long."""
    if not bench.nvidia:
        raise NotChecked("NO_SENSOR", "the card doesn't tell how much memory is free")
    card, (free, total), go_on = bench.card(), bench.nvidia.memory_gb(), bench.run.go_on
    seconds, size = bench.lasting(240), free - SPARE_GB - 0.8
    if size < 0.5:
        raise NotChecked("LOW_MEMORY", f"only {free:.1f} GB are free on the card")
    card.longest_s = 0.0
    things: list = []       # everything that holds memory on the card, from the moment it does
    try:
        things.append(big := Cells(card, size))
        things.append(small := Cells(card, 0.27))
        things.append(job := Product(card, *exact_matrices(2048, 16_777_216, np.random.default_rng(1))))
        for cells in (big, small):
            cells.fill(3, False, go_on)
        start, flipped = time.perf_counter(), False
        while time.perf_counter() - start < seconds:
            go_on()
            job.run()
            if not flipped and time.perf_counter() - start > seconds / 2:
                small.flip()
                flipped = True

        def measured(cells: Cells) -> Measurement:
            return Measurement([metric("mismatched_bits", cells.wrong_bits(3, False, go_on), "count"),
                                metric("gb_tested", cells.gb, "GB", 2), metric("gb_fitted", total, "GB", 2),
                                metric("longest_dispatch_ms", card.longest_s * 1000, "ms", 1)], seconds,
                               f"{cells.gb:.1f} of {total:.1f} GB, held for {seconds:g} s while the card worked")
        return Found(measured(small), measured(big))
    finally:
        for thing in things:
            thing.close()


@probe("VRAM-05")
def the_cliff(bench: Linux) -> Found:
    """Fills block after block and times each one. A driver that moves data to the computer's memory shows as a jump.

    It stops shortly before the free memory ends, so that no other program loses its place on the card.
    """
    if not bench.nvidia:
        raise NotChecked("NO_SENSOR", "the card doesn't tell how much memory is free")
    card, free = bench.card(), bench.nvidia.memory_gb()[0]
    scratch, blocks = card.buffer(SLAB), []
    try:
        while (len(blocks) + 2) * SLAB / 1e9 < free - 0.4:
            bench.run.go_on()
            blocks.append(card.buffer(SLAB))
            card.copy(scratch, blocks[-1], 1)       # memory counts only after somebody has written to it

        def climb(slow_from: float) -> Measurement:
            times = []
            for place, block in enumerate(blocks):
                bench.run.go_on()
                copies = 40 if place >= slow_from * len(blocks) else 8
                times.append(statistics.median(card.copy(block, scratch, copies) for _ in range(5)) * 1000)
            usual = statistics.median(times[:max(1, len(times) // 2)])
            place = int(np.argmax(times))
            filled = (place + 2) * SLAB / 1e9
            return Measurement([metric("block_slowdown", times[place] / usual, "ratio", 3),
                                metric("slowdown_at_share_of_free", filled / free, "ratio", 3),
                                metric("slowest_block_ms", times[place], "ms", 3),
                                metric("usual_block_ms", usual, "ms", 3), metric("filled_gb", filled, "GB", 2),
                                metric("free_gb", free, "GB", 2)], 2,
                               f"{len(blocks)} blocks of 256 MiB, {len(blocks) * SLAB / 1e9:.1f} of {free:.1f} free GB")
        return Found(climb(0.5), climb(2.0))
    finally:
        for block in (scratch, *blocks):
            block.destroy()


@probe("PCIE-02")
def round_trip(bench: Linux) -> Found:
    card, seconds, rng = bench.card(), bench.lasting(15), np.random.default_rng()
    buffer = card.buffer(SLAB)

    def trips(for_s: float, spoil: bool) -> Measurement:
        wrong = count = 0
        start = time.perf_counter()
        while count == 0 or time.perf_counter() - start < for_s:
            bench.run.go_on()
            data = rng.integers(0, 2 ** 63, size=SLAB // 8, dtype=np.uint64)
            card.device.queue.write_buffer(buffer, 0, data)
            back = card.read(buffer, np.uint8)
            if spoil:
                back = back.copy()
                back[1_000_003] ^= 0x04
            wrong, count = wrong + (zlib.crc32(back) != zlib.crc32(data)), count + 1
        took = time.perf_counter() - start
        return Measurement([metric("mismatches", wrong, "count")], round(took, 1),
                           f"{count} times 256 MiB to the card and back in {took:.0f} s")
    try:
        return Found(trips(0, True), trips(seconds, False))
    finally:
        buffer.destroy()


@probe("PCIE-03")
def link_speed(bench: Linux) -> Found:
    """Both ways are timed from the processor's memory to the card's memory, and back.

    The card's own clock isn't enough on the way there. This driver puts upload memory on the card itself, so the
    bytes cross the link while the processor writes them, and the copy after that never touches the link.
    """
    if not bench.nvidia:
        raise NotChecked("NO_LINK", "no card that tells about its link")
    card, usage = bench.card(), bench.card().wgpu.BufferUsage
    lanes, gen = link_limits(bench.pci_folder())
    link = lanes * GB_S_PER_LANE[min(gen, 5)]
    here = card.buffer(SLAB)
    up = card.device.create_buffer(size=SLAB, usage=usage.MAP_WRITE | usage.COPY_SRC)
    down = card.device.create_buffer(size=SLAB, usage=usage.MAP_READ | usage.COPY_DST)

    data = np.random.default_rng().integers(0, 256, SLAB, dtype=np.uint8)

    def send() -> float:
        up.map_sync("WRITE")
        start = time.perf_counter()
        up.write_mapped(data)
        up.unmap()
        card.copy(up, here, 1)
        return time.perf_counter() - start

    def best(way) -> float:
        times = []
        for _ in range(12):
            bench.run.go_on()
            times.append(way())
        return SLAB / min(times[2:]) / 1e9      # the first ones wake the link up

    def measured(copies: int) -> Measurement:
        to = best(lambda: sum(send() for _ in range(copies)))
        back = best(lambda: card.copy(here, down, copies))
        if max(to, back) > link:
            raise NotChecked("NO_SENSOR", f"{max(to, back):.0f} GB/s is more than the link can carry, so the timing "
                                          "missed it")
        return Measurement([metric("to_card_ratio", to / link, "ratio", 3),
                            metric("from_card_ratio", back / link, "ratio", 3),
                            metric("to_card_gb_s", to, "GB/s", 2), metric("from_card_gb_s", back, "GB/s", 2),
                            metric("link_gb_s", link, "GB/s", 2)], 2,
                           f"256 MiB each way, best of 10, link with {lanes} lanes of generation {gen}")
    try:
        return Found(measured(2), measured(1))
    finally:
        for buffer in (here, up, down):
            buffer.destroy()


@probe("PCIE-04")
def quiet_repairs(bench: Linux) -> Found:
    if not bench.nvidia:
        raise NotChecked("NO_LINK", "no card that tells about its link")
    card, seconds = bench.card(), bench.lasting(20)
    data, buffer = np.ones(SLAB // 8), card.buffer(SLAB)

    def counters() -> dict[str, int]:
        return bench.link_errors() | {"replays": bench.nvidia.get("nvmlDeviceGetPcieReplayCounter")}
    before, start, moved = counters(), time.perf_counter(), 0
    if before["replays"] is None:
        raise NotChecked("NO_SENSOR", "the card doesn't count its replays")
    try:
        while time.perf_counter() - start < seconds:
            bench.run.go_on()
            card.device.queue.write_buffer(buffer, 0, data)
            card.read(buffer, np.uint8)
            moved += 2 * SLAB
    finally:
        buffer.destroy()
    after = counters()

    def measured(now: dict[str, int]) -> Measurement:
        new = {name: now[name] - before[name] for name in now}
        return Measurement([metric("new_replays", new["replays"], "count"),
                            metric("new_aer_correctable", new["aer_correctable"], "count"),
                            metric("new_aer_uncorrectable", new["aer_uncorrectable"], "count")], seconds,
                           f"{moved / 1e9:.0f} GB moved both ways in {seconds:g} s")
    return Found(measured(after | {"replays": after["replays"] + 5}), measured(after))


@probe("PCIE-05")
def drive_to_card(bench: Linux) -> Found:
    card, path, go_on = bench.card(), bench.model(), bench.run.go_on
    buffer = card.buffer(SLAB)

    def through_the_card(spoil: bool) -> str:
        total = hashlib.sha256()
        with open(path, "rb") as file:
            while piece := file.read(SLAB):
                go_on()
                padded = np.frombuffer(piece + bytes(-len(piece) % 4), dtype=np.uint8)
                if spoil:
                    padded = padded.copy()
                    padded[99_999] ^= 0x01
                    spoil = False
                card.device.queue.write_buffer(buffer, 0, padded)
                total.update(card.read(buffer, np.uint8, 0, padded.nbytes)[:len(piece)].tobytes())
        return total.hexdigest()

    with open(path, "rb") as file:
        known = hashlib.file_digest(file, "sha256").hexdigest()

    def measured(got: str) -> Measurement:
        return Measurement([metric("sha256_equal", got == known, "bool")], 2,
                           f"a model of {path.stat().st_size / 1e9:.2f} GB from the drive to the card and back")
    try:
        return Found(measured(through_the_card(True)), measured(through_the_card(False)))
    finally:
        buffer.destroy()
