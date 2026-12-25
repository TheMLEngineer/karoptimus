"""Work for all cores at once: one thread per core, tied to it, until the time is up or the watchdog stops the run.

Threads are enough here, because hashing, unpacking, copying and whole-number products release Python's lock.
"""

import os
import threading
import time
from collections.abc import Callable, Iterable


class Crew:
    """`work(cpu)` is called again and again on every core. It counts what it finds in its own way."""

    def __init__(self, cpus: Iterable[int], work: Callable[[int], None]):
        self._work, self._stop, self.error = work, threading.Event(), None
        self.rounds = dict.fromkeys(cpus, 0)
        self._threads = [threading.Thread(target=self._one, args=(cpu,), daemon=True) for cpu in self.rounds]

    def _one(self, cpu: int) -> None:
        try:
            os.sched_setaffinity(0, {cpu})      # 0 means this thread, not the whole program
            while not self._stop.is_set():
                self._work(cpu)
                self.rounds[cpu] += 1
        except BaseException as error:
            self.error = error
            self._stop.set()

    def __enter__(self) -> "Crew":
        for thread in self._threads:
            thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(60)
        if self.error:
            raise RuntimeError(f"a worker broke off: {type(self.error).__name__}") from self.error

    @property
    def broken(self) -> bool:
        return self._stop.is_set()


def for_seconds(go_on: Callable[[], None], seconds: float, crew: Crew | None = None) -> float:
    """Waits while others work, and asks the watchdog ten times a second. Returns the seconds that passed."""
    start = time.perf_counter()
    while time.perf_counter() - start < seconds and not (crew and crew.broken):
        go_on()
        time.sleep(0.1)
    return time.perf_counter() - start
