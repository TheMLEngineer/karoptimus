"""A device against itself: its best ten seconds, and what is left of them at the end of two minutes of full load.

It needs no sensor. A phone that hides its degrees still can't hide that it got slower.
"""

import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass

PEAK_S, SUSTAINED_S = 10.0, 120.0
MOST_DROP = 0.15            # more than that, and the device has slowed itself down


@dataclass(frozen=True)
class Soak:
    peak: float             # rounds per second, the best ten seconds
    sustained: float        # the same at the end, the middle of the last third
    seconds: float

    @property
    def kept(self) -> float:
        return self.sustained / self.peak if self.peak else 0.0

    @property
    def slowed(self) -> bool:
        return self.kept < 1 - MOST_DROP


def judge_steps(rates: list[float], step_s: float) -> Soak:
    """`rates` holds the speed of each step, one after the other."""
    if len(rates) < 3 or not all(rate >= 0 for rate in rates):
        raise ValueError("a soak needs at least three steps")
    return Soak(max(rates), statistics.median(rates[-max(1, len(rates) // 3):]), len(rates) * step_s)


def run(done: Callable[[], float], wait: Callable[[float], None], seconds: float = SUSTAINED_S, step_s: float = PEAK_S,
        clock: Callable[[], float] = time.perf_counter) -> Soak:
    """Somebody else works. `done` counts all finished rounds, and `wait` raises if somebody pressed Stop."""
    rates = []
    for _ in range(max(3, round(seconds / step_s))):
        before, start = done(), clock()
        wait(step_s)
        rates.append((done() - before) / (clock() - start))
    return judge_steps(rates, step_s)
