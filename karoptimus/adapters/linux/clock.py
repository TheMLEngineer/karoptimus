"""The true clock of each core, measured with a chain of sums in which every step waits for the one before.

The chain is np.add.accumulate over ones in floating point. Every step needs the sum before it, so neither the
compiler nor the processor may do two steps at once. A reduce may be split into several sums, and then it's no chain.
Input and output together stay in the first cache. A short and a long chain are timed and subtracted, so the cost of
calling NumPy drops out. If the long one, with four times the steps, doesn't take clearly longer, no chain was timed.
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
LEAST_GROWTH = 1.5      # so many times longer must the long chain take. Else something else was timed


class NoChain(RuntimeError):
    """The time doesn't grow with the length, so it says nothing about the clock."""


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
    ones, sums = np.ones(lengths[1]), np.empty(lengths[1])      # the short chain is the beginning of the long one
    chain, repeat = np.add.accumulate, round(REPEAT * stretch)

    def timed(length: int) -> int:
        some, out = ones[:length], sums[:length]
        start = time.perf_counter_ns()
        for _ in range(repeat):
            chain(some, out=out)
        return time.perf_counter_ns() - start

    timed(lengths[1])
    gate.wait()
    paces, growth, clocks, end = [], [], [], time.perf_counter() + seconds
    while time.perf_counter() < end:
        long, short = timed(lengths[1]), timed(lengths[0])
        paces.append((long - short) / REPEAT / (lengths[1] - lengths[0]))
        growth.append(long / short)
        if len(paces) % 100 == 0:
            clocks.append(number(CPUS / f"cpu{cpu}/cpufreq/scaling_cur_freq", 1e6))
    known = [clock for clock in clocks if clock]
    answers.put((cpu, statistics.median(paces), statistics.median(known) if known else None,
                 statistics.median(growth)))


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
    found = [answers.get() for _ in cpus]
    check_growth([growth for *_, growth in found])
    return {cpu: Pace(ns, clock) for cpu, ns, clock, _ in found}


def check_growth(growths: list[float]) -> None:
    if not all(growth > LEAST_GROWTH for growth in growths):        # written this way, NaN counts as wrong
        raise NoChain(f"the long chain took only {min(growths):.2f} times as long as the short one")
