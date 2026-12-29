"""The road from the drive to the card and back, and the card's memory over a longer time."""

import hashlib
import logging
import statistics
import time
import zlib

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.card import SLAB, Card, Product, exact_matrices
from karoptimus.adapters.shared.cells import Cells
from karoptimus.adapters.shared.probes.graphics import SPARE_GB

GB_S_PER_LANE = {1: 0.25, 2: 0.5, 3: 0.985, 4: 1.969, 5: 3.938}


@probe("VRAM-03")
def long_hold(bench: Bench) -> Found:
    """The card works all the time, so that its memory stays hot. The plant is a small field that is held as long."""
    if not bench.gpu:
        bench.card()        # says NO_GPU if there's none at all
        raise NotChecked("NO_SENSOR", "the card doesn't tell how much memory is free")
    card, (free, total), go_on = bench.card(), bench.gpu.memory_gb(), bench.run.go_on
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
def the_cliff(bench: Bench) -> Found:
    """Fills block after block and times each one. A driver that moves data to the computer's memory shows as a jump.

    It stops shortly before the free memory ends, so that no other program loses its place on the card.
    """
    if not bench.gpu:
        bench.card()        # says NO_GPU if there's none at all
        raise NotChecked("NO_SENSOR", "the card doesn't tell how much memory is free")
    card, free = bench.card(), bench.gpu.memory_gb()[0]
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
def round_trip(bench: Bench) -> Found:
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


class Road:
    """256 MiB in the computer's memory and 256 MiB on the card.

    The buffer in the computer's memory is one for reading back, because the driver keeps those there for certain.
    Upload buffers may lie on the card itself: then the bytes cross the link while the processor writes them, and a
    clock around the copy shows an impossible 219 GB/s. With the feature `mappable-primary-buffers` the card may also
    copy from such a buffer, and both ways are the card's own work, without the processor. Without the feature the way
    to the card goes through an upload buffer, and the processor's writing is on the clock.
    """
    FEATURE = "mappable-primary-buffers"

    def __init__(self, card: Card):
        adapter, usage = card.adapter, card.wgpu.BufferUsage
        self.direct = self.FEATURE in adapter.features
        quiet = logging.getLogger("wgpu")
        level = quiet.level
        quiet.setLevel(logging.ERROR)       # it warns that this is slow for normal programs. Here it's the point
        try:
            self._device = adapter.request_device_sync(required_features=[self.FEATURE] if self.direct else [])
        finally:
            quiet.setLevel(level)
        self._data = np.random.default_rng().integers(0, 256, SLAB, dtype=np.uint8)
        self._there = self._device.create_buffer(size=SLAB, usage=usage.COPY_SRC | usage.COPY_DST)
        self._here = self._device.create_buffer(size=SLAB, usage=usage.MAP_READ | usage.COPY_DST
                                                | (usage.COPY_SRC if self.direct else 0))
        self._up = None if self.direct else self._device.create_buffer(
            size=SLAB, usage=usage.MAP_WRITE | usage.COPY_SRC)
        self._device.queue.write_buffer(self._there, 0, self._data)
        self._copy(self._there, self._here, 1)      # fills the memory here before any clock runs

    def _copy(self, source: object, target: object, copies: int) -> float:
        encoder = self._device.create_command_encoder()
        for _ in range(copies):
            encoder.copy_buffer_to_buffer(source, 0, target, 0, SLAB)
        work = encoder.finish()
        start = time.perf_counter()
        self._device.queue.submit([work])
        self._device.queue.on_submitted_work_done_sync()
        return time.perf_counter() - start

    def _staged(self) -> float:
        self._up.map_sync("WRITE")
        start = time.perf_counter()
        self._up.write_mapped(self._data)
        self._up.unmap()
        self._copy(self._up, self._there, 1)
        return time.perf_counter() - start

    def to_card(self, copies: int) -> float:
        if self.direct:
            return self._copy(self._here, self._there, copies)
        return sum(self._staged() for _ in range(copies))

    def from_card(self, copies: int) -> float:
        return self._copy(self._there, self._here, copies)

    def arrived(self) -> bool:
        """After all the copies, the memory here must still hold what was sent at first."""
        self._here.map_sync("READ")
        try:
            return zlib.crc32(self._here.read_mapped(copy=False)) == zlib.crc32(self._data)
        finally:
            self._here.unmap()

    def close(self) -> None:
        self._device.destroy()


@probe("PCIE-03")
def link_speed(bench: Bench) -> Found:
    if not bench.gpu:
        raise NotChecked("NO_LINK", "no card that tells about its link")
    lanes, gen = bench.link_limits()
    link, road = lanes * GB_S_PER_LANE[min(gen, 5)], Road(bench.card())

    def best(way, copies: int) -> float:
        times = []
        for _ in range(12):
            bench.run.go_on()
            times.append(way(copies))
        return SLAB / min(times[2:]) / 1e9      # the first ones wake the link up

    def measured(copies: int) -> Measurement:
        to, back = best(road.to_card, copies), best(road.from_card, copies)
        if max(to, back) > link:
            raise NotChecked("NO_SENSOR", f"{max(to, back):.0f} GB/s is more than the link can carry, so the timing "
                                          "missed it")
        how = "copied by the card itself" if road.direct else "through a staging buffer"
        less = {} if road.direct else {"mode": "RUN:LIMITED", "limited": "the processor's writing is on the clock too"}
        return Measurement([metric("to_card_ratio", to / link, "ratio", 3),
                            metric("from_card_ratio", back / link, "ratio", 3),
                            metric("to_card_gb_s", to, "GB/s", 2), metric("from_card_gb_s", back, "GB/s", 2),
                            metric("link_gb_s", link, "GB/s", 2)], 2,
                           f"256 MiB each way, {how}, best of 10, link with {lanes} lanes of generation {gen}", **less)
    try:
        found = Found(measured(2), measured(1))
        if not road.arrived():
            raise NotChecked("NO_SENSOR", "the copied data isn't what was sent, so its time says nothing")
        return found
    finally:
        road.close()


@probe("PCIE-04")
def quiet_repairs(bench: Bench) -> Found:
    if not bench.gpu:
        raise NotChecked("NO_LINK", "no card that tells about its link")
    card, seconds = bench.card(), bench.lasting(20)
    data, buffer = np.ones(SLAB // 8), card.buffer(SLAB)

    def counters() -> dict[str, int]:
        return bench.link_errors() | {"replays": bench.gpu.replays()}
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
def drive_to_card(bench: Bench) -> Found:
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
