"""What every adapter must offer, and what a test gets and gives back."""

from dataclasses import dataclass, field
from pathlib import Path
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


def metric(name: str, value: object, unit: str, **more) -> dict:
    return {"name": name, "value": value, "unit": unit, **more}


@dataclass
class Probe:
    """One test, done for real: first with its planted fault, then without."""
    plant: Measurement
    real: Measurement


class NotChecked(Exception):
    """This test can't reach a verdict here. The reason code goes into the report."""

    def __init__(self, reason_code: str, detail: str = "", metrics: list[dict] | None = None):
        super().__init__(detail or reason_code)
        self.reason_code, self.metrics = reason_code, metrics or []     # values that were measured all the same


class Stopped(Exception):
    """The watchdog stopped the run while a test was working."""


@dataclass
class Context:
    """What the runner lends to a test."""
    catalog: dict
    sidecar: object                                 # TelemetrySidecar: the sensor values since a moment
    watchdog: object
    history: object                                 # History: earlier clean runs of this machine
    model: Path | None = None                       # a GGUF file for the AI tests
    download: bool = False                          # may the small reference model be fetched?
    writes_allowed: bool = True                     # False after SSD-01 found a sick drive
    done: dict[str, Measurement] = field(default_factory=dict)      # real results so far
    remember: dict[str, object] = field(default_factory=dict)       # values for the best day, if this run is clean

    def go_on(self) -> None:
        """Call this between two pieces of work. It ends the test as soon as the watchdog has a reason."""
        if self.watchdog.look():
            raise Stopped(self.watchdog.reason)

    def params(self, test_id: str) -> dict:
        return next(test for test in self.catalog["tests"] if test["id"] == test_id).get("method_params", {})


class Adapter(Protocol):
    """A real system. It measures and never judges."""
    name: str

    def sources(self) -> list:
        """The sensors for the sidecar."""

    def machine(self, machine_id: str) -> dict:
        """The machine for the report, without serial numbers, names and paths."""

    def versions(self) -> dict[str, str]:
        """Drivers and firmware, for SYS-06."""

    def has_graphics(self) -> bool:
        """Without a graphics chip, L1 uses its stand-ins."""

    def speed_waits(self) -> bool:
        """True on battery or with a power saver on: then speed says nothing about the parts."""

    def order(self, test_ids: list[str]) -> list[str]:
        """The order of the work. The drive's health comes before anything writes, watching tests come last."""

    def devices(self, test_id: str) -> set[str]:
        """The devices that this test loads, for the watchdog."""

    def probe(self, test_id: str, context: Context) -> Probe:
        """Runs one test with its planted fault and then for real. Raises NotChecked if it can't."""

    def close(self) -> None:
        """Gives everything back."""
