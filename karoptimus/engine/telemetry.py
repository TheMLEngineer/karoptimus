"""The sidecar: a thread that asks the sensors while the tests run, writes each answer, and feeds the watchdog.

It knows no system. An adapter hands it a list of sources. For each one it works out by itself whether an answer is
new and how often it really changes, because most sensors refresh more slowly than we ask.
"""

import statistics
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from karoptimus.engine.watchdog import Reading, Watchdog

KEPT = 50_000       # samples in memory for the tests that look back


@dataclass
class Look:
    """One answer of one source."""
    values: dict
    missing: dict = field(default_factory=dict)     # name of the value: reason code
    reading: Reading | None = None                  # the same moment, in the form the watchdog reads


@dataclass
class Source:
    name: str
    device: str
    read: Callable[[], Look | None]     # None: the device sleeps, and asking would wake it
    every_s: float = 0                  # ask no more often than this, for sensors that cost something


class Cadence:
    """Tells a new answer from a repeated one.

    A sensor doesn't say when it refreshed, so only a changed value proves it. A constant value counts as not fresh.
    That errs on the side of "old", and the period can come out too long, never too short.
    """

    def __init__(self) -> None:
        self._last: dict | None = None
        self._changed_at: float | None = None
        self._gaps: deque[float] = deque(maxlen=50)

    def look(self, values: dict, now: float) -> tuple[bool, float | None]:
        """Whether this answer is new, and the usual time between two changes in ms (None: not known yet)."""
        fresh = values != self._last
        if fresh:
            if self._changed_at is not None:
                self._gaps.append(now - self._changed_at)
            self._last, self._changed_at = dict(values), now
        return fresh, round(statistics.median(self._gaps) * 1000, 1) if self._gaps else None


@dataclass(frozen=True)
class Sample:
    at: float
    device: str
    values: dict


class TelemetrySidecar:
    """Use it with `with`. It starts asking at once and stops at the end."""

    def __init__(self, recorder, watchdog: Watchdog, sources: Iterable[Source], loop_hz: float,
                 clock: Callable[[], float] = time.monotonic):
        self._recorder, self._watchdog, self._clock = recorder, watchdog, clock
        self._sources = list(sources)
        self._pause = 1 / loop_hz
        self._cadence = {source.name + source.device: Cadence() for source in self._sources}
        self._due = {source.name + source.device: 0.0 for source in self._sources}
        self._broken: set[str] = set()
        self._samples: deque[Sample] = deque(maxlen=KEPT)
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="telemetry", daemon=True)
        self.test_id: str | None = None         # written into each sample
        self.error: Exception | None = None     # why the thread itself broke off, if it did

    def ask_all(self) -> None:
        """One round: every source that is due."""
        for source in self._sources:
            key, now = source.name + source.device, self._clock()
            if now < self._due[key]:
                continue
            self._due[key] = now + source.every_s
            try:
                look = source.read()
            except Exception as error:      # a dead sensor must not kill the watchdog's eyes for the other ones
                if key not in self._broken:
                    self._broken.add(key)
                    self._recorder.event("OTHER", self.test_id,
                                         detail=f"{source.name} for {source.device} gave {type(error).__name__}")
                continue
            if look is None:
                continue
            self._broken.discard(key)
            fresh, period_ms = self._cadence[key].look(look.values, now)
            fields = {"missing": look.missing} if look.missing else {}
            self._recorder.sample(self.test_id, source=source.name, device=source.device, period_ms=period_ms,
                                  fresh=fresh, values=look.values, **fields)
            self._samples.append(Sample(now, source.device, look.values))
            if look.reading is not None:
                self._watchdog.see(look.reading)
        self._watchdog.look()

    def _loop(self) -> None:
        due = self._clock()
        try:
            while not self._done.is_set():
                self.ask_all()
                due = max(due + self._pause, self._clock())     # a slow round is not made up for by a burst
                self._done.wait(max(0.0, due - self._clock()))
        except Exception as error:
            self.error = error      # no more readings from here on, so the watchdog stops the run for silence

    def since(self, at: float, device: str) -> list[dict]:
        """The values that a device sent from that moment on."""
        return [sample.values for sample in list(self._samples) if sample.device == device and sample.at >= at]

    def now(self) -> float:
        return self._clock()

    def __enter__(self) -> "TelemetrySidecar":
        self.ask_all()      # the first look happens before any load, and its errors reach the caller
        self._thread.start()
        return self

    def __exit__(self, *_) -> None:
        self._done.set()
        self._thread.join(10)
