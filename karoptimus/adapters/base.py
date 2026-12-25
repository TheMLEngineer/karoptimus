"""What every adapter must offer. An adapter measures and never judges."""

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
