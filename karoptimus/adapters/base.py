"""What every adapter must offer. An adapter measures and never judges."""

import math
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Measurement:
    """One measurement, before anybody judged it. With a reason_code there is no value, only the reason."""
    metrics: list[dict] = field(default_factory=list)
    seconds: float = 0
    coverage: str | None = None      # how much and how long
    limited: str | None = None       # what was missing in a RUN:LIMITED
    mode: str | None = None          # "RUN:LIMITED" asks for the marks for less evidence. It needs `limited`
    reference: str | None = None     # "baseline" or "first_day": this machine is compared with itself
    simulated: bool | None = None    # True: made up offline, nothing was measured
    reason_code: str | None = None

    def fields(self) -> dict:
        """The optional fields of a measurement line, without the empty ones."""
        named = {"coverage": self.coverage, "limited": self.limited, "mode": self.mode, "reference": self.reference,
                 "simulated": self.simulated, "reason_code": self.reason_code}
        return {"seconds": self.seconds} | {name: value for name, value in named.items() if value is not None}


class Adapter(Protocol):
    name: str

    def plant(self, test_id: str) -> Measurement:
        """Runs the test with its own planted fault."""

    def measure(self, test_id: str) -> Measurement:
        """Runs the test for real."""

    def sample(self, test_id: str) -> dict:
        """One telemetry sample: source, device, period_ms, fresh, values and, where needed, missing."""


# ---- Real machines ----

def metric(name: str, value: object, unit: str, digits: int | None = None) -> dict:
    """One value of a line. Not-a-number and infinity are findings and keep their name."""
    if isinstance(value, float) and not math.isfinite(value):
        value = "NaN" if math.isnan(value) else "Infinity" if value > 0 else "-Infinity"
    elif digits is not None and value is not None:
        value = round(value, digits)
    return {"name": name, "value": value, "unit": unit}


@dataclass(frozen=True)
class Found:
    """What a test brings back: the same measurement with its planted fault, and for real."""
    plant: Measurement
    real: Measurement


class NotChecked(Exception):
    """The test can't give a verdict here. The reason code is from the catalog, the values stay on record."""

    def __init__(self, reason_code: str, detail: str = "", metrics: list[dict] | None = None):
        super().__init__(detail or reason_code)
        self.reason_code, self.detail, self.metrics = reason_code, detail, metrics or []


class Stopped(Exception):
    """The watchdog ended the run."""


class RealMachine(Protocol):
    """What the runner needs from a machine that can really be measured."""
    name: str
    platform: str       # the column of the catalog

    speed_waits: str    # why no speed is judged right now, in words

    def attach(self, run) -> None:
        """Called once, before the first test. `run` offers sidecar, history, params, go_on and what else is shared."""

    def sources(self) -> list: ...
    def describe(self) -> dict: ...
    def limits(self) -> dict[str, float]: ...
    def versions(self) -> dict[str, str]: ...
    def has_graphics(self) -> bool: ...
    def speed_must_wait(self) -> bool: ...
    def order(self, test_ids: list[str]) -> list[str]: ...
    def loads(self, test_id: str) -> tuple[str, ...]: ...
    def probe(self, test_id: str) -> Found: ...
    def close(self) -> None: ...
