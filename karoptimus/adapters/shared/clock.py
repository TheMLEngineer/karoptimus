"""The true clock of each core, measured with a chain of sums in which every step waits for the one before.

Where a system can start processes, the chain is np.add.accumulate over ones in floating point. Every step needs the
sum before it, so neither the compiler nor the processor may do two steps at once. A reduce may be split into several
sums, and then it's no chain. Input and output together stay in the first cache. A short and a long chain are timed and
subtracted, so the cost of calling NumPy drops out. If the long one, with four times the steps, doesn't take clearly
longer, no chain was timed.

An app on a phone has only threads. There the chain is one long np.subtract.reduce: a difference may not be split, so
it stays a chain, and one call runs without Python's lock.
"""

import multiprocessing
import queue
import statistics
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from karoptimus.adapters.here import system

REPEAT = 50
IN_ONE_CALL = 40        # threads share Python's lock, so their calls have to be this many times longer
LEAST_GROWTH = 1.5      # so many times longer must the long chain take. Else something else was timed


class NoChain(RuntimeError):
    """The time doesn't grow with the length, so it says nothing about the clock."""


@dataclass(frozen=True)
class Pace:
    ns_per_step: float
    told_ghz: float | None      # what the system claims at the same time


def _count(cpu: int, lengths: tuple[int, int], seconds: float, stretch: float, gate, answers) -> None:
    system.pin(cpu)
    ones, sums = np.ones(lengths[1]), np.empty(lengths[1])      # the short chain is the beginning of the long one
    chain, repeat = np.add.accumulate, round(REPEAT * stretch)

    def timed(length: int) -> int:
        some, out = ones[:length], sums[:length]
        start = time.perf_counter_ns()
        for _ in range(repeat):
            chain(some, out=out)
        return time.perf_counter_ns() - start

    timed(lengths[1])
    gate.wait(60)
    paces, growth, clocks, end = [], [], [], time.perf_counter() + seconds
    while time.perf_counter() < end:
        long, short = timed(lengths[1]), timed(lengths[0])
        paces.append((long - short) / REPEAT / (lengths[1] - lengths[0]))
        growth.append(long / short)
        if len(paces) % 100 == 0:
            clocks.append(system.told_ghz(cpu))
    known = [clock for clock in clocks if clock]
    answers.put((cpu, statistics.median(paces), statistics.median(known) if known else None,
                 statistics.median(growth)))


def _count_in_thread(cpu: int, lengths: tuple[int, int], seconds: float, stretch: float, gate, answers) -> None:
    system.pin(cpu)
    one, chain = np.ones(1), np.subtract.reduce

    def timed(length: int) -> int:
        steps = np.broadcast_to(one, round(length * REPEAT * IN_ONE_CALL * stretch))
        start = time.perf_counter_ns()
        chain(steps)
        return time.perf_counter_ns() - start

    timed(lengths[1])
    gate.wait(30)
    paces, growth, clocks, end = [], [], [], time.perf_counter() + seconds
    while not paces or time.perf_counter() < end:
        long, short = timed(lengths[1]), timed(lengths[0])
        paces.append((long - short) / REPEAT / IN_ONE_CALL / (lengths[1] - lengths[0]))
        growth.append(long / short)
        if len(paces) % 100 == 1:
            clocks.append(system.told_ghz(cpu))
    known = [clock for clock in clocks if clock]
    answers.put((cpu, statistics.median(paces), statistics.median(known) if known else None,
                 statistics.median(growth)))


def _in_threads(cpus: list[int], lengths: tuple[int, int], seconds: float, factors: Mapping[int, float]) -> list:
    gate, answers = threading.Barrier(len(cpus)), queue.SimpleQueue()
    workers = [threading.Thread(target=_count_in_thread, daemon=True,
                                args=(cpu, lengths, seconds, factors.get(cpu, 1), gate, answers)) for cpu in cpus]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(seconds + 30)
    if answers.qsize() != len(cpus):
        raise RuntimeError("a worker of the clock test broke off")
    return [answers.get() for _ in cpus]


def pace(cpus: list[int], lengths: tuple[int, int], seconds: float,
         stretch: Mapping[int, float] | float = 1) -> dict[int, Pace]:
    """All given cores at the same time, each with a process of its own, or with a thread where there are no processes.

    `stretch` is the planted fault: the timed loop really does that many times the work.
    """
    factors = stretch if isinstance(stretch, Mapping) else dict.fromkeys(cpus, stretch)
    found = (_in_processes if system.PROCESSES else _in_threads)(cpus, lengths, seconds, factors)
    check_growth([growth for *_, growth in found])
    return {cpu: Pace(ns, clock) for cpu, ns, clock, _ in found}


def _in_processes(cpus: list[int], lengths: tuple[int, int], seconds: float, factors: Mapping[int, float]) -> list:
    spawn = multiprocessing.get_context("spawn")
    gate, answers = spawn.Barrier(len(cpus)), spawn.SimpleQueue()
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
    return [answers.get() for _ in cpus]


def check_growth(growths: list[float]) -> None:
    if not all(growth > LEAST_GROWTH for growth in growths):        # written this way, NaN counts as wrong
        raise NoChain(f"the long chain took only {min(growths):.2f} times as long as the short one")
