"""Training on the card, with the small net of net.py."""

import hashlib
import os
import queue
import statistics
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.linux.bench import Linux, probe
from karoptimus.adapters.linux.files import text
from karoptimus.adapters.linux.net import Net, gradients_on_the_processor
from karoptimus.adapters.linux.probes.circuits import half_floats
from karoptimus.adapters.linux.probes.drive import aligned

SPARE_GB = 0.8


def fingerprint(net: Net) -> str:
    """Two nets full of NaN would look like twins. So a net that ran away is an error and never a match."""
    weights = net.weights()
    if not np.isfinite(weights).all():
        raise RuntimeError("the net ran away, so its weights prove nothing")
    return hashlib.sha256(weights.tobytes()).hexdigest()


@probe("TRAIN-01")
def twins(bench: Linux, steps: int = 200) -> Found:
    if not bench.run.writes_allowed:
        raise NotChecked("WEAR", "SSD-01 found damage, so no checkpoint is written")
    card, half = bench.card(), steps // 2

    def train(net: Net, first: int, last: int, flip_at: int | None = None) -> None:
        for step in range(first, last):
            bench.run.go_on()
            net.feed(*net.data(1000 + step))
            net.step()
            if step == flip_at:
                card.flip_bit(net.w1, 321, 12)

    def whole(flip_at: int | None = None) -> str:
        net = Net(card)
        train(net, 0, steps, flip_at)
        found = fingerprint(net)
        net.close()
        return found

    def interrupted() -> str:
        net = Net(card)
        train(net, 0, half)
        with tempfile.TemporaryDirectory(prefix="karoptimus-") as folder:
            path = Path(folder) / "checkpoint.npy"
            with open(path, "wb") as file:
                np.save(file, net.weights())
                file.flush()
                os.fsync(file.fileno())
            net.close()
            net = Net(card, weights=np.load(path))
        train(net, half, steps)
        found = fingerprint(net)
        net.close()
        return found
    second = interrupted()

    def measured(first: str) -> Measurement:
        return Measurement([metric("sha256_equal", first == second, "bool")], 3,
                           f"{steps} steps without a break against {half} steps, a checkpoint and {steps - half} more")
    return Found(measured(whole(flip_at=50)), measured(whole()))


@probe("TRAIN-02")
def full_house(bench: Linux) -> Found:
    """Predicts from free memory how many samples fit at once. Then all of them go through the net."""
    if not bench.nvidia:
        raise NotChecked("NO_SENSOR", "the card doesn't tell how much memory is free")
    card, go_on = bench.card(), bench.run.go_on
    net = Net(card, batch=16384)
    free = bench.nvidia.memory_gb()[0]
    count = int((free - SPARE_GB) * 1e9 / net.batch_bytes)
    if count < 2:
        net.close()
        raise NotChecked("LOW_MEMORY", f"only {free:.1f} GB are free on the card")
    rooms, failed, peak = [], False, 0.0
    try:
        x, t = net.data(1)
        try:
            for _ in range(count):
                go_on()
                rooms.append(net.room())
                net.feed(x, t, rooms[-1])
                net.forward(rooms[-1])
            peak = free - bench.nvidia.memory_gb()[0]
            for room in rooms:
                go_on()
                net.backward(room)
        except (RuntimeError, MemoryError) as error:
            if "memory" not in str(error).lower():
                raise
            failed = True
    finally:
        for room in rooms:
            for buffer in room.values():
                buffer.destroy()
        net.close()
    # Memory that the card doesn't show has gone to the computer's memory
    spilled = peak < 0.9 * count * net.batch_bytes / 1e9

    def measured(overflow: bool) -> Measurement:
        return Measurement([metric("overflow", overflow, "bool"), metric("largest_batch", count * net.batch, "count"),
                            metric("peak_gb", peak, "GB", 2), metric("free_gb", free, "GB", 2)], 3,
                           f"{count * net.batch} samples forward and back, predicted from {free:.1f} GB free")
    return Found(measured(True), measured(failed or spilled))


def straight_line(minutes: list[float], sizes: list[float]) -> tuple[float, float]:
    """Slope and R squared. A memory that never moved has no slope and no R squared."""
    if len(sizes) < 3 or max(sizes) == min(sizes):
        return 0.0, 0.0
    slope, start = np.polyfit(minutes, sizes, 1)
    left = np.array(sizes) - (slope * np.array(minutes) + start)
    return float(slope), float(1 - (left ** 2).sum() / ((np.array(sizes) - np.mean(sizes)) ** 2).sum())


def own_memory_mib(bench: Linux) -> float:
    """Main memory and card memory of this program."""
    pages = int((text(Path("/proc/self/statm")) or "0 0").split()[1])
    card = bench.nvidia.programs().get(bench.pid, 0.0) if bench.nvidia else 0.0
    return pages * os.sysconf("SC_PAGE_SIZE") / 1024 ** 2 + card * 1e9 / 1024 ** 2


@probe("TRAIN-03")
def long_haul(bench: Linux) -> Found:
    card, seconds = bench.card(), bench.lasting(300)
    warm_s = seconds / 10

    def not_finite(net: Net) -> int:
        return int(sum((~np.isfinite(values)).sum() for values in (net.weights(), net.gradients())))

    def haul() -> tuple[int, list[tuple[float, float, float]], int]:
        net, looks, wrong, step = Net(card), [], 0, 0
        batches = [net.data(seed) for seed in range(16)]
        start = time.perf_counter()
        while (passed := time.perf_counter() - start) < seconds:
            bench.run.go_on()
            times = []
            for _ in range(40):
                net.feed(*batches[step % 16])
                times.append(net.step())
                step += 1
            wrong += not_finite(net)
            looks.append((passed, statistics.median(times) * 1000, own_memory_mib(bench)))
        net.close()
        return wrong, [look for look in looks if look[0] >= warm_s], step

    def measured(wrong: int) -> Measurement:
        edge = max(1, len(looks) // 5)
        first, last = (statistics.median(time_ for _, time_, _ in part) for part in (looks[:edge], looks[-edge:]))
        sizes = [size for _, _, size in looks]
        growth = statistics.median(sizes[-edge:]) - statistics.median(sizes[:edge])
        slope, r2 = straight_line([passed / 60 for passed, _, _ in looks], sizes)
        return Measurement([metric("non_finite_values", wrong, "count"),
                            metric("step_time_drift", (last - first) / first, "ratio", 3),
                            metric("step_change_ms", last - first, "ms", 4), metric("step_start_ms", first, "ms", 4),
                            metric("mem_net_growth_mib", growth, "MiB", 1),
                            metric("mem_growth_ratio", growth / sizes[0], "ratio", 4),
                            metric("working_set_mib", sizes[0], "MiB", 1),
                            metric("mem_slope_mib_per_min", slope, "MiB/min", 2),
                            metric("mem_slope_r2", r2, "ratio", 3)],
                           seconds, f"{steps} steps in {seconds:g} s, looked at from second {warm_s:g} on")
    wrong, looks, steps = haul()
    short = Net(card)
    short.feed(*short.data(0))
    short.forward()
    short.backward()
    card.device.queue.write_buffer(short.g1, 4000, np.array([np.nan], dtype=np.float32))
    short.learn()
    planted = not_finite(short)
    short.close()
    return Found(measured(planted), measured(wrong))


@probe("TRAIN-04")
def gradient_drift(bench: Linux) -> Found:
    """The gradients of one step in FP16 on the card against FP32 on the processor."""
    card = half_floats(bench)
    probe_net = Net(card, kind=np.float16)
    x, t = probe_net.data(3)
    weights = probe_net.weights()
    known = gradients_on_the_processor(probe_net, weights, x, t)
    probe_net.close()
    # Loss scale: a power of two that brings the largest gradient just below 1
    scale = float(2 ** np.floor(np.log2(0.99 / np.abs(known).max())))
    net = Net(card, kind=np.float16, scale=scale, weights=weights)
    net.feed(x, t)
    net.forward()
    net.backward()

    def measured() -> Measurement:
        bench.run.go_on()
        found = net.gradients().astype(np.float64) / scale
        apart, size = float(np.linalg.norm(found - known)), float(np.linalg.norm(known.astype(np.float64)))
        return Measurement([metric("rel_l2_grad_diff", apart / size, "ratio", 6),
                            metric("all_finite", bool(np.isfinite(found).all()), "bool"),
                            metric("grad_diff_l2", apart, "ratio", 8), metric("grad_ref_l2", size, "ratio", 6)], 1,
                           f"{found.size} gradients, FP16 on the card against FP32 on the processor, scale {scale:g}")
    real = measured()
    raw = net.card.read(net.g1, np.float16)
    largest = int(np.argmax(np.abs(raw)))
    card.flip_bit(net.g1, largest // 2, 14 + 16 * (largest % 2))
    plant = measured()
    net.close()
    return Found(plant, real)


@probe("TRAIN-05")
def starvation(bench: Linux, steps: int = 150) -> Found:
    """The same step with a batch that already lies on the card, and with batches that come from the drive."""
    card, path = bench.card(), bench.model()
    net = Net(card, batch=1024, width=256, hidden=2048)
    piece, room = net.batch * net.width, path.stat().st_size
    net.feed(*net.data(0))

    def from_the_drive(late_s: float, seen: queue.Queue, stop: threading.Event) -> None:
        file, block, place = os.open(path, os.O_RDONLY | os.O_DIRECT), aligned(piece), 0
        try:
            while not stop.is_set():
                os.preadv(file, [block], place)
                place = (place + piece) % (room // piece * piece)
                batch = np.frombuffer(block, dtype=np.uint8).astype(np.float32)
                batch *= 1 / 255
                time.sleep(late_s)
                while not stop.is_set():
                    try:
                        seen.put(batch, timeout=0.1)
                        break
                    except queue.Full:
                        continue
        finally:
            os.close(file)

    def step_ms(late_s: float | None) -> float:
        """`late_s` None means without the drive."""
        seen, stop, times = queue.Queue(4), threading.Event(), []
        crew = threading.Thread(target=from_the_drive, args=(late_s, seen, stop), daemon=True)
        if late_s is not None:
            crew.start()
        try:
            for _ in range(steps):
                bench.run.go_on()
                start = time.perf_counter()
                if late_s is not None:
                    card.device.queue.write_buffer(net.work["x"], 0, seen.get(timeout=10))
                net.step()
                times.append(time.perf_counter() - start)
        finally:
            stop.set()
            if late_s is not None:
                crew.join(10)
        return statistics.mean(times[steps // 5:]) * 1000
    step_ms(None)
    alone = step_ms(None)
    staged, starved = step_ms(0.0), step_ms(2 * alone / 1000)
    net.close()

    def measured(ms: float) -> Measurement:
        return Measurement([metric("step_time_ratio", ms / alone, "ratio", 3), metric("staged_step_ms", ms, "ms", 3),
                            metric("vram_step_ms", alone, "ms", 3)], 2,
                           f"{steps} steps, {piece / 1024:.0f} KiB from the drive for each, past the system's cache")
    return Found(measured(starved), measured(staged))
