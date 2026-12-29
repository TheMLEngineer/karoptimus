"""The sidecar: it asks the sensors on a steady beat, writes down every look, and feeds the watchdog.

It's honest about time. `fresh` says whether a value changed since the last look, and `period_ms` says how often
the source has really brought something new, measured on this machine and not taken from a data sheet.
"""

import statistics
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from karoptimus.engine.watchdog import Reading, Watchdog

PERIOD_S = {"L1_SMOKE": 0.1, "L2_PART": 0.1, "PULSE": 0.1, "L3_SOAK": 1.0, "L4_BURN_IN": 1.0}


@dataclass(frozen=True)
class Look:
    """What a source said once. `readings` is the part that the watchdog needs."""
    values: dict = field(default_factory=dict)
    missing: dict = field(default_factory=dict)
    readings: tuple[Reading, ...] = ()


@dataclass(frozen=True)
class Source:
    name: str
    device: str
    ask: Callable[[], Look]
    every_s: float = 0.0        # slow sources are asked less often than the beat


class Freshness:
    """Learns from the changes how often a source refreshes."""

    def __init__(self) -> None:
        self._last: object = None
        self._changed: float | None = None
        self._gaps: deque[float] = deque(maxlen=20)

    def note(self, values: object, now: float) -> tuple[bool, float | None]:
        """Is it new, and the usual time between two new values in ms. None as long as nobody can know."""
        fresh = values != self._last
        if fresh:
            if self._changed is not None:
                self._gaps.append(now - self._changed)
            self._last, self._changed = values, now
        return fresh, round(statistics.median(self._gaps) * 1000, 1) if self._gaps else None


class Sidecar:
    """One thread, one beat. An error inside ends the run and never goes unnoticed."""

    def __init__(self, recorder, watchdog: Watchdog, sources: Iterable[Source], period_s: float,
                 clock: Callable[[], float] = time.monotonic,
                 show: Callable[[str, dict], None] = lambda device, values: None):
        self._show = show       # somebody who only looks on, such as a window
        self._recorder, self._watchdog, self._sources = recorder, watchdog, list(sources)
        self.period_s, self._clock = period_s, clock
        self._fresh = {source.name: Freshness() for source in self._sources}
        self._due = dict.fromkeys(self._fresh, float("-inf"))
        self._kept: dict[str, deque[tuple[float, dict]]] = {source.device: deque(maxlen=200_000)
                                                            for source in self._sources}
        self._stop, self._lock = threading.Event(), threading.Lock()
        self._thread = threading.Thread(target=self._beat, name="sidecar", daemon=True)
        self.test_id: str | None = None         # the test that is running, written into every line
        self.error: BaseException | None = None

    def look_once(self) -> None:
        for source in self._sources:
            now = self._clock()
            if now < self._due[source.name]:
                continue
            self._due[source.name] = now + source.every_s * 0.99    # a hair early, or the beat would skip one
            look = source.ask()
            for reading in look.readings:
                self._watchdog.see(reading)
            if not look.values and not look.missing:
                continue
            fresh, period_ms = self._fresh[source.name].note(look.values, now)
            line = {"source": source.name, "device": source.device, "period_ms": period_ms, "fresh": fresh,
                    "values": look.values}
            self._recorder.sample(self.test_id, **line, **({"missing": look.missing} if look.missing else {}))
            with self._lock:
                self._kept[source.device].append((now, look.values))
            self._show(source.device, look.values)
        self._watchdog.look()

    def _beat(self) -> None:
        start, beats = self._clock(), 0
        try:
            while True:
                self.look_once()
                beats = max(beats + 1, int((self._clock() - start) / self.period_s))    # a late beat isn't repeated
                if self._stop.wait(max(0.0, start + beats * self.period_s - self._clock())):
                    return
        except BaseException as error:
            self.error = error

    def check(self) -> None:
        """Raises what went wrong in the thread. A blind run must not go on."""
        if self.error:
            raise RuntimeError(f"the telemetry broke off: {type(self.error).__name__}: {self.error}") from self.error

    def now(self) -> float:
        return self._clock()

    def since(self, moment: float, device: str) -> list[dict]:
        """All values of a device from this moment on."""
        with self._lock:
            return [values for at, values in self._kept.get(device, ()) if at >= moment]

    def __enter__(self) -> "Sidecar":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join(10)
