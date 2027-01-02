"""What the window shows, without a window. No line in here knows Flet, so all of it can be tested alone."""

from dataclasses import dataclass, field
from pathlib import Path

from karoptimus.adapters import here
from karoptimus.contracts.types import Measurement
from karoptimus.engine import glance, measured, overview, reference
from karoptimus.engine.bundle import Replay
from karoptimus.engine.glance import Glance
from karoptimus.engine.matcher import Match
from karoptimus.engine.scheduler import Settings
from karoptimus.karo.teacher import Lesson
from karoptimus.registry import help
from karoptimus.runtime.store import LOCAL, Row

SPACES = ("health", "studio", "karo")
THREAD, MODELS = "chat", "models"           # AI Studio: its one page and the models. Two tools have pages of their own
ALL = "all"


@dataclass(frozen=True)
class Level:
    key: str
    name: str
    title: str
    time: str
    told: str
    warning: str | None = None
    longest_h: float = 1.0      # after this something hangs, and the window ends it


KIND, DEVICE = here.form_factor(), here.device_noun()      # "desktop" and "desktop PC"
MOBILE = KIND in help.MOBILE
STORAGE = "storage" if MOBILE else "drive"
# Measured: 35 to 55 seconds on computers with and without a graphics card, and 100 to 250 on a phone with an AI.
QUICK_SHORT, QUICK_TAKES = ("~3 min", "about 3 minutes") if MOBILE else ("~1 min", "about a minute")


def on_this(kind: str) -> str:
    """Where files lie, in the words of the device."""
    return f"on this {help.device_noun(kind)}" if kind in help.MOBILE else "on this drive"


def levels(kind: str) -> tuple[Level, ...]:
    noun = help.device_noun(kind)
    parts, hot, before = {
        "laptop": ("The fan, the memory or the drive alone", "gets hot and loud", "plug in the charger and keep the "
                   "vents free"),
        "desktop": ("The fans, the memory or the drive alone", "gets hot and loud", "and give its case room to "
                    "breathe"),
    }.get(kind, ("The battery, the memory or the storage alone", "gets warm", "plug in the charger and take off a "
                 "thick case"))
    where = {"laptop": ", and don't put it on a bed or a sofa", "desktop": ""}.get(kind, ", and keep it out of the sun")
    return (
        Level("l1", "L1_SMOKE", "Quick Check", QUICK_SHORT, f"Is this {noun} all right, and which AI fits?"),
        Level("l2", "L2_PART", "Check One Part", "1–20 min", parts, longest_h=3),
        Level("l3", "L3_SOAK", "Deep Heat Check", "2 hrs", "Finds what only shows when it's hot",
              f"This takes up to 2 hours. Your {noun} {hot} and isn't usable for other work. Save your files, "
              f"{before}.", 5),
        Level("l4", "L4_BURN_IN", "Overnight Check", "8 hrs", f"For a {noun} that crashes now and then",
              f"This takes 8 hours under full load. Your {noun} {hot}. Save your files, {before}{where}.", 12))


LEVELS = levels(KIND)
# What the ring says while a test runs. Nobody has to know the name of a test for it.
DOING = {"PWR": "Checking power…", "COOL": "Checking the cooling…", "CPU": "Checking the processor…",
         "GPU": "Checking the graphics chip…", "RAM": "Checking the memory…", "VRAM": "Checking graphics memory…",
         "SSD": f"Checking the {STORAGE}…",
         "PCIE": "Checking the graphics link…", "NIC": "Checking the network…",
         "SYS": "Checking the system…", "AI": "Checking AI answers…", "TRAIN": "Checking AI training…",
         "MIX": "Checking everything at once…"}
DOING_ONE = {"VRAM-04": "Checking graphics speed…", "RAM-04": "Checking memory speed…",
             "SSD-05": f"Checking {STORAGE} speed…",
             "AI-01": "Checking AI speed…", "CPU-04": "Checking processor speed…"}


@dataclass
class Working:
    """The check that runs now."""
    kind: str                       # run or pulse
    title: str
    number: int = 0                 # of the job. Letters of an older one are ignored
    level: str | None = None
    place: int = 0                  # tests that are done
    of: int = 0
    test_id: str | None = None
    test: str = ""                  # its name for people
    said: str = "Starting"
    asked: str = ""                 # what the running test tells the person, such as "Please pull the plug"
    detector: tuple[int, int] | None = None
    machine: dict = field(default_factory=dict)         # its names and limits, for the safe zones
    readings: dict = field(default_factory=dict)        # device: values
    measured: dict[str, Glance] = field(default_factory=dict)       # what a finished test found
    cancelling: bool = False
    left: bool = False              # stopped, because the app of a phone left the screen
    until: float = float("inf")     # on the monotonic clock. After it something hangs
    late: bool = False

    @property
    def share(self) -> float | None:
        return self.place / self.of if self.of else None

    @property
    def step(self) -> str:
        """One plain sentence about right now."""
        if self.cancelling:
            return "Stopping…"
        if not self.test_id:
            return "Getting ready…"
        return DOING_ONE.get(self.test_id) or DOING.get(self.test_id.split("-")[0], "Checking…")

    def zones(self) -> list[Glance]:
        """The heat right now on its safe zone, and each speed that was just measured."""
        found = [card for device in ("cpu", "gpu0", "ssd0")
                 if (card := glance.live(self.machine, device, "temp_c",
                                         self.readings.get(device, {}).get("temp_c")))]
        return found + list(self.measured.values())


@dataclass
class Line:
    """One line of the conversation with Karo."""
    who: str                        # you, karo or note
    text: str
    warning: str | None = None
    pill: str = ""                  # the fact that the answer rests on. It's there before the first word
    lesson: Lesson | None = None    # what Karo teaches without a model: a map, cards or questions
    chosen: dict[int, int] = field(default_factory=dict)        # question of the quiz: the answer that was tapped


@dataclass
class State:
    known: dict[str, dict] = field(default_factory=dict)        # test: its name and its part, from the catalog
    space: str = "health"
    scope: str = LOCAL                          # this machine, a fleet, or one of its racks as "fleet/rack"
    nodes: list[tuple[Row, list[dict]]] = field(default_factory=list)   # what it shows, each with its odd numbers
    scopes: list[tuple[str, str]] = field(default_factory=list)     # to choose from, only if there's a fleet
    showing: bool = False                       # the Health space shows the open report and not its first screen
    studio: str = THREAD                        # the page of AI Studio, or the name of the model of a tool
    working: Working | None = None
    offline: bool = False                       # not one packet may leave this machine
    light: bool = False                         # dark is the normal look
    then_studio: bool = False                   # "see what fits" goes on by itself after the quick check
    message: str = ""                           # one line for the person, such as an error
    opened: Replay | None = None
    bundle: Path | None = None
    mine: Replay | None = None                  # the last report of this very machine. AI Studio rests on it
    only_status: str = ALL
    words: str = ""
    match: Match | None = None
    unfiltered: bool = False                    # models without refusals. Off until somebody asks, then it stays
    kind: str = ALL                             # which kind of AI Discover shows
    more: bool = False                          # Discover shows all cards and not only the first ones
    pulse: dict | None = None
    chat: list[Line] = field(default_factory=list)
    asking: bool = False
    stopped: bool = False       # the answer was ended by hand
    egress: dict | None = None
    karo_gb: float | None = 0.0                 # None: nobody can tell
    karo_loaded: bool = False
    voice: bool | None = None                    # the loudspeaker was tapped on or off. None: as the settings say
    language: str = "auto"                       # of Karo's voice, and when it speaks. See karo/voice.py
    replies: str = "mic"
    toasts: list[str] = field(default_factory=list)     # good news, each shown for a moment
    setup_waits: bool = False                    # Karo's parts aren't here, and this line costs money by the megabyte
    speaking: bool = False                      # the last answer is being read aloud
    tone: str = "alfred"                         # how Karo talks, one of karo/persona.py
    trouble: str = ""                           # the diagnostic details of an error that nobody expected
    first_time: bool = False                    # no run has ever ended here
    asks: bool = True                           # may the card about sharing and stars still come?
    shared: str = ""                            # where the report for sharing lies, in words
    first_answer: str = ""                      # the model that gave the first quick answer on this machine
    schedule: Settings = Settings()             # the checks that run by themselves
    schedule_log: list[dict] = field(default_factory=list)
    scheduling: bool = False                    # the system is being told about a new choice
    hide_programs: bool = True                  # an exported report says "a program" and no name

    @property
    def report(self) -> dict | None:
        return self.opened.report if self.opened else None

    @property
    def view(self) -> str:
        """Which of its faces the Health space shows."""
        if self.scope != LOCAL and not self.working:
            return "fleet"
        return "live" if self.working else "result" if self.showing and self.opened else "idle"

    @property
    def is_mine(self) -> bool:
        """The open report is about this machine, and not about the one of a friend."""
        return self.opened is not None and self.opened is self.mine

    def headline(self) -> tuple[str, str]:
        """The verdict in the words of everyday, and one line below it. The strict line stands in the proof."""
        return overview.headline(self.report, DEVICE if self.is_mine else "")

    def calm(self) -> str:
        """One sentence for the usual case that a chip met its heat limit, and nothing for every other case."""
        return reference.banner(self.report)[1]

    def rings(self) -> list[overview.Ring]:
        return overview.rings(self.report) if self.report else []

    def blocked(self) -> list[Measurement]:
        """What the system or a silent sensor kept from this check, each with the reason for an engineer."""
        found = measured.of_report(self.report) if self.report else []
        return [one for one in found if one.engineering_note]

    def cards(self) -> list[Glance]:
        return glance.of_report(self.report, self.opened.telemetry) if self.report else []

    def tests(self) -> list[dict]:
        """The tests of the report that pass the filters, the worst first."""
        if not self.report:
            return []
        order = {"FAIL": 0, "NOTE": 1, "OK": 2, "NOT_CHECKED": 3}
        wanted = self.words.strip().lower()
        named = [{"name": test["id"], "part": ""} | self.known.get(test["id"], {}) | test
                 for test in self.report["tests"]]
        found = [test for test in named if self.only_status in (ALL, test["status"]) and (not wanted or wanted in
                 f"{test['id']} {test['name']} {test['part']} {test.get('technical', '')}".lower())]
        return sorted(found, key=lambda test: order[test["status"]])        # sorted keeps the order inside a status

    def counts(self) -> dict[str, int]:
        tests = self.report["tests"] if self.report else []
        return {status: sum(test["status"] == status for test in tests)
                for status in ("FAIL", "NOTE", "OK", "NOT_CHECKED")}
