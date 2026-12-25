"""Steady work on many cores at once. One thread is tied to each core and repeats its job until the crew goes home.

Threads are enough, because hashing, unpacking, copying and matrix products of NumPy let go of Python's lock.
"""

import os
import threading
import time
from collections.abc import Callable, Iterable


class Crew:
    def __init__(self, cpus: Iterable[int], job: Callable[[int], None], rest: float = 0.0):
        """`rest` makes everybody pause for that share of each round. It's how a slower machine is planted."""
        self.rounds, self.rest, self.error = dict.fromkeys(cpus, 0), rest, None
        self._job, self._home = job, threading.Event()
        self._threads = [threading.Thread(target=self._work, args=(cpu,), daemon=True) for cpu in self.rounds]

    def _work(self, cpu: int) -> None:
        try:
            os.sched_setaffinity(0, {cpu})      # 0 is this thread only
            while not self._home.is_set():
                start = time.perf_counter()
                self._job(cpu)
                self.rounds[cpu] += 1
                if self.rest:
                    time.sleep(self.rest * (time.perf_counter() - start))
        except BaseException as error:
            self.error = error
            self._home.set()

    def work_for(self, seconds: float, go_on: Callable[[], None]) -> None:
        start = time.perf_counter()
        while time.perf_counter() - start < seconds and not self._home.is_set():
            go_on()
            time.sleep(min(0.1, seconds))

    @property
    def total(self) -> int:
        return sum(self.rounds.values())

    def __enter__(self) -> "Crew":
        for thread in self._threads:
            thread.start()
        return self

    def __exit__(self, kind: object, *_: object) -> None:
        self._home.set()
        for thread in self._threads:
            thread.join(60)
        if kind is None and self.error:
            raise RuntimeError(f"a worker broke off: {self.error}") from self.error
        if kind is None and not all(self.rounds.values()):
            raise RuntimeError("one core never finished a round")


def pause(seconds: float, go_on: Callable[[], None]) -> None:
    end = time.perf_counter() + seconds
    while (left := end - time.perf_counter()) > 0:
        go_on()
        time.sleep(min(0.1, left))
