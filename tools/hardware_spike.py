"""Step 13: tries the graphics card and the sensors once, for real, and prints what it saw.

    python tools/hardware_spike.py

It needs the extra `linux`. It judges nothing. It loads the card for a few seconds.
"""

import json
import statistics
import threading
import time

import numpy as np

from karoptimus.adapters.graphics import MIB, Card
from karoptimus.adapters.nvidia import Nvidia
from karoptimus.engine import faults


def main() -> None:
    nvidia, card = Nvidia(), Card("NVIDIA")
    out: dict = {"adapter": card.name, "driver": card.driver, "backend": card.backend,
                 "heat_limits_c": nvidia.heat_limits()}
    out["idle"], out["missing"] = nvidia.sample()

    samples, done = [], threading.Event()

    def poll() -> None:
        while not done.wait(0.1):
            start = time.perf_counter()
            values, _ = nvidia.sample()
            samples.append({**values, "asking_ms": round((time.perf_counter() - start) * 1000, 2)})

    thread = threading.Thread(target=poll)
    thread.start()
    try:
        n, largest = 2048, 90       # 2048 * 90 * 90 stays below 2^24
        assert n * largest * largest <= faults.EXACT_LIMIT
        rng = np.random.default_rng(1)
        whole = [rng.integers(0, largest + 1, size=(n, n)) for _ in range(2)]
        for kind in (np.float32, np.int32):
            a, b = (matrix.astype(kind) for matrix in whole)
            card.product(a, b)      # the first one also compiles the shader and wakes the card
            card.longest_dispatch_ms = 0
            start = time.perf_counter()
            c = card.product(a, b)
            seconds = time.perf_counter() - start
            clean = faults.product_is_wrong(a, b, c.astype(np.float32), rng)
            c[17, 23] += 1
            out[f"product_{kind.__name__}"] = {
                "n": n, "seconds_with_transfer": round(seconds, 3),
                "longest_dispatch_ms": round(card.longest_dispatch_ms, 1), "wrong": clean,
                "one_changed_value_noticed": faults.product_is_wrong(a, b, c.astype(np.float32), rng)}

        slabs = [card.buffer(256 * MIB) for _ in range(8)]
        card.longest_dispatch_ms = 0
        start = time.perf_counter()
        card.fill(slabs, 128 * MIB, 7, False, lambda: False)
        clean = sum(card.wrong_bits(slabs, 128 * MIB, 7, False, lambda: False))
        seconds = time.perf_counter() - start
        card.flip(slabs[5], 40 * MIB // 4 + 3, 9)
        out["memory"] = {"gib": 2, "windows_mib": 128, "seconds": round(seconds, 3), "wrong_bits": clean,
                         "after_one_flip": sum(card.wrong_bits(slabs, 128 * MIB, 7, False, lambda: False)),
                         "longest_dispatch_ms": round(card.longest_dispatch_ms, 1)}

        card.copy_seconds(slabs[0], slabs[1], 50)
        times, card.longest_dispatch_ms = 50, 0
        rounds = [2 * times * 256 * MIB / card.copy_seconds(slabs[0], slabs[1], times) / 1e9 for _ in range(30)]
        out["copy"] = {"gb_s_median": round(statistics.median(rounds), 1), "gb_s_min": round(min(rounds), 1),
                       "gb_s_max": round(max(rounds), 1), "counted": "read plus written bytes",
                       "longest_dispatch_ms": round(card.longest_dispatch_ms, 1)}
    finally:
        done.set()
        thread.join()
        card.close()
    out["samples"] = len(samples)
    out["under_load"] = samples[-3:]
    out["asking_ms_max"] = max(sample["asking_ms"] for sample in samples)
    out["brakes_seen"] = sorted({brake for sample in samples for brake in sample.get("throttle", [])})
    nvidia.close()
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
