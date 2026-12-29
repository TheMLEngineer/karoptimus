"""How fast the main memory is, in a third of a second, for the forecast of a model that has to share it."""

import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from karoptimus.adapters.here import system
from karoptimus.engine.spill import RamLook

ROUNDS, LARGEST = 5, 256 * 2 ** 20 // 8         # values in each of the two arrays, so half a gigabyte in all


def copy_gb_s(values: int = LARGEST) -> float:
    """As STREAM does: one thread for each core, bytes read and written both count, and the best round tells."""
    cores = max(1, len(system.cores()))
    share = values // cores + 1
    source, target = np.ones(share * cores), np.zeros(share * cores)

    def one(start: int) -> None:
        np.copyto(target[start:start + share], source[start:start + share])
    times = []
    with ThreadPoolExecutor(cores) as pool:
        for _ in range(ROUNDS + 1):
            begin = time.perf_counter()
            list(pool.map(one, range(0, len(source), share)))
            times.append(time.perf_counter() - begin)
    return 16 * len(source) / min(times[1:]) / 1e9


def look(gb_s: float | None = None) -> RamLook | None:
    """What is free right now. The speed is only measured if nobody knows it yet. None: this system doesn't tell."""
    from karoptimus.adapters import here
    found = here.sensors().memory_gb()
    if not found:
        return None
    return RamLook(found[0], gb_s or (copy_gb_s() if found[0] > 2 else None))
