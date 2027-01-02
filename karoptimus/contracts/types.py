"""One shape for every measurement, with the place where its value comes from. A blocked sensor has no value and says
why. It can never look like 0 or like OK."""

import math
from dataclasses import asdict, dataclass
from enum import StrEnum


class Mode(StrEnum):
    IDLE = "IDLE"
    CHECKING = "CHECKING"
    AI = "AI"
    DOWNLOADING = "DOWNLOADING"


class Provenance(StrEnum):
    SILICON_REGISTER = "SILICON_REGISTER"   # the chip or its driver says so: NVML, a BMC, sysfs
    OS_ABSTRACTED = "OS_ABSTRACTED"         # the system says so, in its own words
    EMPIRICAL_SOAK = "EMPIRICAL_SOAK"       # measured under load
    UNAVAILABLE = "UNAVAILABLE"             # blocked by the system, or not there
    OEM_UNTRUSTED = "OEM_UNTRUSTED"         # the sensor kept one fixed answer while the load changed


class Verdict(StrEnum):
    PASS = "PASS"
    NOTE = "NOTE"
    FAIL = "FAIL"
    UNAVAILABLE = "UNAVAILABLE"


SUBSYSTEMS = ("cpu", "gpu", "memory", "storage", "cooling", "network", "power", "ai", "system")
NOT_COMPARED = "NO_BASELINE"            # nothing is blocked: there is only nothing to compare with yet
MOST = 2.0**63                          # more fits into no database, and nothing here is measured in such numbers
_NO_WORDS = ("value", "baseline", "benign_laptop_turbo", "engineering_note")
WITHOUT_VALUE = (Provenance.UNAVAILABLE, Provenance.OEM_UNTRUSTED)


@dataclass(frozen=True)
class EngineeringNote:
    user_summary: str           # one calm sentence for everybody
    technical_reason: str       # the exact cause, for an engineer
    fallback_used: str          # what was looked at instead
    remediation: str = ""       # what somebody could do. Never "run it as root"

    def __post_init__(self) -> None:
        if not self.user_summary.strip() or not self.technical_reason.strip():
            raise ValueError("a note needs a sentence for people and a reason for engineers")


@dataclass(frozen=True)
class Measurement:
    test_id: str
    subsystem: str
    name: str
    value: float | None
    unit: str
    verdict: Verdict
    provenance: Provenance
    source_driver: str
    baseline: float | None = None
    baseline_source: str = ""           # silicon_register, specs_json, self_soak_10s, own_best_run or fleet_peer_median
    benign_laptop_turbo: bool = False   # only the short, expected peak of a thin laptop
    engineering_note: EngineeringNote | None = None

    def __post_init__(self) -> None:
        if self.subsystem not in SUBSYSTEMS:
            raise ValueError(f"{self.test_id}: unknown subsystem {self.subsystem!r}")
        if self.provenance in WITHOUT_VALUE:
            if self.value is not None or self.verdict is not Verdict.UNAVAILABLE or self.engineering_note is None:
                raise ValueError(f"{self.test_id}: a sensor without an answer has no value, no verdict, and a note")
        elif self.verdict is Verdict.UNAVAILABLE or type(self.value) not in (int, float) \
                or not math.isfinite(self.value):
            raise ValueError(f"{self.test_id}: a measurement needs a real number and a verdict")
        if self.benign_laptop_turbo and self.verdict is not Verdict.NOTE:
            raise ValueError(f"{self.test_id}: only a NOTE can be harmless")

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Measurement":
        """The door for values from another machine or a file. Everything is checked that the annotations promise."""
        note = data.get("engineering_note")
        words = [value for name, value in data.items() if name not in _NO_WORDS]
        for word in [*words, *(note.values() if note else ())]:
            if not isinstance(word, str):
                raise ValueError(f"a word was expected and not {type(word).__name__}")
            word.encode()           # half a sign can't be written down. This is a ValueError too
        for name in ("value", "baseline"):
            number = data.get(name)
            if number is not None and (type(number) not in (int, float) or not abs(number) < MOST):     # also NaN
                raise ValueError(f"{name} is no number that anything could be measured as")
        if type(data.get("benign_laptop_turbo", False)) is not bool:
            raise ValueError("benign_laptop_turbo is yes or no")
        return cls(**data | {"verdict": Verdict(data["verdict"]), "provenance": Provenance(data["provenance"]),
                             "engineering_note": EngineeringNote(**note) if note else None})


def is_healthy(measurements: list[Measurement]) -> bool:
    """Something was measured, nothing failed, and every note is the harmless one."""
    judged = [one for one in measurements if one.verdict is not Verdict.UNAVAILABLE]
    return bool(judged) and all(one.verdict is Verdict.PASS or one.benign_laptop_turbo for one in judged)
