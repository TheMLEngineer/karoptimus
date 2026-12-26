"""What the window shows, without a window. No line in here knows Flet, so all of it can be tested alone."""

from dataclasses import dataclass, field
from pathlib import Path

from karoptimus.engine.bundle import Replay
from karoptimus.engine.matcher import Match

SCREENS = ("choose", "live", "report", "match", "karo")
ALL = "all"


@dataclass(frozen=True)
class Level:
    key: str
    name: str
    title: str
    time: str
    told: str
    warning: str | None = None


LEVELS = (
    Level("l1", "L1_SMOKE", "Quick check", "up to 3 min", "The 14 most important tests. Enough for an AI setup."),
    Level("l2", "L2_PART", "One part", "1 to 20 min", "Everything about one part, such as cooling or memory."),
    Level("l3", "L3_SOAK", "Long check", "up to 2 h", "67 tests, with long holds and a heat run.",
          "This takes up to 2 hours. The machine gets hot and loud and isn't usable for other work. Save your files, "
          "plug in the charger and keep the vents free."),
    Level("l4", "L4_BURN_IN", "Night shift", "8 h", "One long load, to find what shows only after hours.",
          "This takes 8 hours under full load. The machine gets hot and loud. Save your files, plug in the charger, "
          "keep the vents free, and don't put it on a bed or a sofa."),
)


@dataclass
class Working:
    """The job that runs now."""
    kind: str                       # run, pulse, setup or fetch
    title: str
    number: int = 0                 # of the job. Letters of an older one are ignored
    level: str | None = None
    place: int = 0                  # tests that are done
    of: int = 0
    test_id: str | None = None
    test: str = ""
    part: str = ""
    said: str = "Starting"
    asked: str = ""                 # what the running test tells the person, such as "Please pull the plug"
    detector: tuple[int, int] | None = None
    readings: dict = field(default_factory=dict)        # device: values
    download: tuple[int, int] | None = None
    cancelling: bool = False
    left: bool = False              # stopped, because the app of a phone left the screen
    downloads: bool = False         # it may fetch a file, so Android has to be told that it goes on in the background

    @property
    def share(self) -> float | None:
        if self.download:
            return self.download[0] / max(1, self.download[1])
        return self.place / self.of if self.of else None


@dataclass
class Line:
    """One line of the conversation with Karo."""
    who: str                        # you, karo or note
    text: str
    warning: str | None = None


@dataclass
class State:
    known: dict[str, dict] = field(default_factory=dict)        # test: its name and its part, from the catalog
    screen: str = "choose"
    working: Working | None = None
    then_match: bool = False                    # "Set up an AI" goes on by itself after the quick check
    message: str = ""                           # one line for the person, such as an error
    opened: Replay | None = None
    bundle: Path | None = None
    only_status: str = ALL
    only_part: str = ALL
    words: str = ""
    match: Match | None = None
    research: bool = False
    own: Path | None = None
    setup: dict | None = None
    pulse: dict | None = None
    chat: list[Line] = field(default_factory=list)
    asking: bool = False
    egress: dict | None = None
    karo_gb: float | None = 0.0                 # None: nobody can tell
    karo_loaded: bool = False
    voice: bool = False

    @property
    def report(self) -> dict | None:
        return self.opened.report if self.opened else None

    def tests(self) -> list[dict]:
        """The tests of the report that pass the three filters, the worst first."""
        if not self.report:
            return []
        order = {"FAIL": 0, "NOTE": 1, "OK": 2, "NOT_CHECKED": 3}
        wanted = self.words.strip().lower()
        named = [{"name": "", "part": ""} | self.known.get(test["id"], {}) | test for test in self.report["tests"]]
        found = [test for test in named
                 if self.only_status in (ALL, test["status"]) and self.only_part in (ALL, test["part"])
                 and (not wanted or wanted in f"{test['id']} {test['name']} {test['part']}".lower())]
        return sorted(found, key=lambda test: order[test["status"]])        # sorted keeps the order inside a status

    def counts(self) -> dict[str, int]:
        tests = self.report["tests"] if self.report else []
        return {status: sum(test["status"] == status for test in tests)
                for status in ("FAIL", "NOTE", "OK", "NOT_CHECKED")}

    def strip(self) -> list[tuple[str, str]]:
        """The live readings in words: what they are, and how much."""
        if not self.working:
            return []
        found = []
        for device, name in (("cpu", "Processor"), ("gpu", "Graphics card")):
            values = next((values for key, values in sorted(self.working.readings.items()) if key.startswith(device)),
                          {})
            for key, unit in (("temp_c", "°C"), ("power_w", "W"), ("clock_mhz", "MHz")):
                if isinstance(values.get(key), int | float):
                    found.append((name, f"{values[key]:.0f} {unit}"))
            if "throttle" in values:
                brakes = values["throttle"] or []
                found.append((name, "slowed down: " + ", ".join(brakes).lower().replace("_", " ") if brakes
                              else "not slowed down"))
        return found
