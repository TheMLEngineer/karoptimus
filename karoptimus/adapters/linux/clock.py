"""The true clock of each core, measured with a chain of sums in which every step waits for the one before.

The chain is 0 - 1 - 1 - 1 … in floating point. A processor may not reorder it, and the running value never leaves
its register. (A chain that writes every step to memory, such as np.add.accumulate, isn't a clock: small cores
sometimes predict the trip through memory away, and one core then has two speeds.) A short and a long chain are
timed and subtracted, so the cost of calling NumPy drops out.
"""

import multiprocessing
import os
import statistics
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from karoptimus.adapters.linux.files import cpu_list, number, text

CPUS = Path("/sys/devices/system/cpu")
REPEAT = 50


@dataclass(frozen=True)
class Pace:
    ns_per_step: float
    told_ghz: float | None      # what the system claims at the same time


def cores() -> dict[int, str]:
    """One logical processor for each real core that we may use, with its kind: "fast" and "small", or "core"."""
    small = set(cpu_list(text(Path("/sys/devices/cpu_atom/cpus")) or ""))
    seen, found = set(), {}
    for cpu in sorted(os.sched_getaffinity(0)):
        siblings = text(CPUS / f"cpu{cpu}/topology/thread_siblings_list") or str(cpu)
        if siblings not in seen:
            seen.add(siblings)
            found[cpu] = ("small" if cpu in small else "fast") if small else "core"
    return found


def _count(cpu: int, lengths: tuple[int, int], seconds: float, stretch: float, gate, answers) -> None:
    os.sched_setaffinity(0, {cpu})
    short, long = (np.ones(length) for length in lengths)
    chain, repeat = np.subtract.reduce, round(REPEAT * stretch)

    def timed(ones: np.ndarray) -> int:
        start = time.perf_counter_ns()
        for _ in range(repeat):
            chain(ones)
        return time.perf_counter_ns() - start

    timed(long)
    gate.wait()
    paces, clocks, end = [], [], time.perf_counter() + seconds
    while time.perf_counter() < end:
        paces.append((timed(long) - timed(short)) / REPEAT / (lengths[1] - lengths[0]))
        if len(paces) % 100 == 0:
            clocks.append(number(CPUS / f"cpu{cpu}/cpufreq/scaling_cur_freq", 1e6))
    known = [clock for clock in clocks if clock]
    answers.put((cpu, statistics.median(paces), statistics.median(known) if known else None))


def pace(cpus: list[int], lengths: tuple[int, int], seconds: float,
         stretch: Mapping[int, float] | float = 1) -> dict[int, Pace]:
    """All given cores at the same time, each with a process of its own.

    `stretch` is the planted fault: the timed loop really does that many times the work.
    """
    spawn = multiprocessing.get_context("spawn")
    gate, answers = spawn.Barrier(len(cpus)), spawn.SimpleQueue()
    factors = stretch if isinstance(stretch, Mapping) else dict.fromkeys(cpus, stretch)
    workers = [spawn.Process(target=_count, args=(cpu, lengths, seconds, factors.get(cpu, 1), gate, answers),
                             daemon=True) for cpu in cpus]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(seconds + 30)
    if any(worker.exitcode != 0 for worker in workers):
        for worker in workers:
            worker.kill()
        raise RuntimeError("a worker of the clock test broke off")
    return {cpu: Pace(ns, clock) for cpu, ns, clock in (answers.get() for _ in cpus)}
