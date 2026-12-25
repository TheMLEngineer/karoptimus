"""How fast does the processor really count? A chain of additions in which each one needs the result before it.

Such a chain can't be done in parallel, so its speed follows the clock. The numbers stay in the smallest cache
(16 KiB for input and output). Two lengths are timed and subtracted, which removes the cost of calling NumPy.
Every worker is a process of its own, tied to one core.
"""

import multiprocessing
import os
import statistics
import time
from pathlib import Path

import numpy as np

CPUS = Path("/sys/devices/system/cpu")
CALLS = 50      # calls per timing, so that the clock's own cost disappears


def _cores(text: str) -> set[int]:
    """Reads lists such as "0-3,8"."""
    found: set[int] = set()
    for part in text.strip().split(","):
        first, _, last = part.partition("-")
        found |= set(range(int(first), int(last or first) + 1)) if part else set()
    return found


def one_per_core() -> dict[int, str]:
    """One logical processor for each real core, with its kind: "fast", "small" or "core" if all are the same."""
    chosen: dict[str, int] = {}
    for cpu in sorted(os.sched_getaffinity(0)):
        siblings = (CPUS / f"cpu{cpu}/topology/thread_siblings_list").read_text()
        chosen.setdefault(siblings, cpu)
    small = Path("/sys/devices/cpu_atom/cpus")
    small_ones = _cores(small.read_text()) if small.exists() else set()
    return {cpu: ("small" if cpu in small_ones else "fast") if small_ones else "core" for cpu in chosen.values()}


def _worker(cpu: int, n_short: int, n_long: int, seconds: float, stretch: int, gate, answers) -> None:
    os.sched_setaffinity(0, {cpu})
    numbers = {n: np.arange(n, dtype=np.int64) for n in (n_short, n_long)}
    sums = {n: np.zeros(n, dtype=np.int64) for n in (n_short, n_long)}

    def timed(n: int) -> int:
        source, target, add_up = numbers[n], sums[n], np.add.accumulate
        start = time.perf_counter_ns()
        for _ in range(CALLS * stretch):
            add_up(source, out=target)
        return time.perf_counter_ns() - start

    timed(n_long)
    gate.wait()
    found, clocks, end = [], [], time.perf_counter() + seconds
    clock_file = CPUS / f"cpu{cpu}/cpufreq/scaling_cur_freq"
    while time.perf_counter() < end:
        found.append((timed(n_long) - timed(n_short)) / CALLS / (n_long - n_short))
        if len(found) % 200 == 0 and clock_file.exists():
            clocks.append(int(clock_file.read_text()) / 1e6)
    answers.put((cpu, statistics.median(found), statistics.median(clocks) if clocks else None))


def ns_per_add(cpus: list[int], n_short: int, n_long: int, seconds: float, stretch: int = 1) -> dict[int, tuple]:
    """For each processor: the time of one addition, and the clock in GHz that the system claims meanwhile.

    `stretch` is the planted fault: the timed loop does that many times the work.
    """
    context = multiprocessing.get_context("spawn")
    gate, answers = context.Barrier(len(cpus)), context.SimpleQueue()
    workers = [context.Process(target=_worker, args=(cpu, n_short, n_long, seconds, stretch, gate, answers),
                               daemon=True) for cpu in cpus]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(seconds + 30)
    if any(worker.exitcode != 0 for worker in workers):
        for worker in workers:
            worker.kill()
        raise RuntimeError("a worker of the clock test broke off")
    found = [answers.get() for _ in cpus]
    return {cpu: (ns, clock) for cpu, ns, clock in found}
