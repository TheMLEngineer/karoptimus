"""What happens when somebody presses a button. No Flet in here either.

Every slow thing runs in a thread or in a process of its own. Their news go into the mailbox, and only `deliver`, which
the window calls on its own loop a few times a second, changes the state. So no two threads ever write to it.
"""

import asyncio
import contextlib
import dataclasses
import datetime
import re
import threading
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path

from app_flet import jobs
from app_flet.jobs import CANCELLED, InnerJob, Job, Mailbox
from app_flet.library import (  # noqa: F401 (the window takes NoRoom here)
    REFERENCE,
    Library,
    NoRoom,
    Speeds,
    title_of,
    told_size,
)
from app_flet.state import DISCOVER, LEVELS, SPACES, Line, State, Working
from app_flet.talk import Talk
from app_flet.workspace import Desk, Tab
from karoptimus.adapters import here
from karoptimus.engine import atomic, bundle, diagnostics, glance, matcher, scheduler, setup, spill
from karoptimus.engine.diagnostics import engine_is_here, install_line  # noqa: F401 (the window takes them here)
from karoptimus.engine.gpu_lease import CardNotFree
from karoptimus.engine.history import default_path
from karoptimus.karo import persona, session, teacher, tts
from karoptimus.karo.egress import ZeroEgressViolationError
from karoptimus.karo.worker import WorkerDied, WorkerError
from karoptimus.registry import load as registry
from karoptimus.registry.help import installed_help, installed_reasons
from karoptimus.registry.models import installed_companions, installed_models
from karoptimus.report import html
from karoptimus.runtimes import dictation

WHOLE = ("L1_SMOKE", "L3_SOAK", "L4_BURN_IN")       # a report of one part doesn't say which AI fits
OFFLINE = "Offline mode is on, so nothing is fetched. Its switch is in the settings."
WHY_NOT = {"no_room": "{title} isn't fetched: {detail}.",
           "metered": "{title} waits, because you aren't on Wi-Fi any more. Tap Get there, and it goes on.",
           "interrupted": "The connection broke off. Tap Get again, and {title} goes on where it was.",
           "corrupt": "{title} arrived damaged, so it was thrown away. Tap Get to fetch it again.",
           "refused": "{title} can't be fetched right now: {detail}"}


def _plain(told: str) -> str:
    """The sentence of an error without the name of its kind, which only a programmer knows."""
    return re.sub(r"^(?:karoptimus: )?[A-Za-z]+(?:Error|Exception): ", "", told)[:300]


def _look_at_ram(gb_s: float | None) -> spill.RamLook | None:
    from karoptimus.adapters.shared import ram
    return ram.look(gb_s)


class Busy(RuntimeError):
    """One thing at a time. Two loads at once would falsify both. Its text says what else is going on."""


class Control:
    def __init__(self, folder: Path | None = None, command: tuple[str, ...] | None = None,
                 models_folder: Path | None = None, new_session: Callable = session.Session,
                 free_card_gb: Callable[[], float | None] | None = None,
                 free_phone_gb: Callable[[], float | None] | None = None,
                 metered: Callable[[], bool | None] = here.metered,
                 heavy_write_gb: Callable[[], float | None] = here.heavy_write_gb, timers: Callable | None = None,
                 this_machine: Callable[[], str] = here.system.processor, library: Callable[..., Library] = Library,
                 desk: Callable[..., Desk] = Desk, talk: Callable[..., Talk] = Talk,
                 look_at_ram: Callable[[float | None], spill.RamLook | None] = _look_at_ram):
        self._catalog = registry.installed()
        self._part_of = {test["id"]: test["part"] for test in self._catalog["tests"]}
        self._help_of = {test["id"]: test["help_code"] for test in self._catalog["tests"]}
        self.parts = list(dict.fromkeys(self._part_of.values()))
        self.state, self.mail = State({test["id"]: {"name": registry.human_name(test), "part": test["part"],
                                                    "technical": test["name"]}
                                       for test in self._catalog["tests"]}), Mailbox()
        self._folder = folder or default_path().parent / "runs"
        self._offline = self._folder.with_name("offline")       # it's there as long as the switch is on
        self._light = self._folder.with_name("light")           # the same for the light colours
        self._unfiltered = self._folder.with_name("unfiltered")
        self._asked, self._answered = self._folder.with_name("asked"), self._folder.with_name("answered")
        self.state.asks = not self._asked.exists()
        self.state.offline, self.state.light = self._offline.exists(), self._light.exists()
        self.state.unfiltered = self._unfiltered.exists()
        self.state.tone = persona.saved(self._folder.parent)    # the same file as on the command line
        self.state.first_time = not any(self._folder.glob("*.zip"))
        self._timers = timers or scheduler.backend
        self._read_schedule()
        self._command, self._new_session = command, new_session
        self._models_folder, self._free_card_gb = models_folder, free_card_gb or _free_card_gb
        self._free_phone_gb, self._metered = free_phone_gb or _free_phone_gb, metered
        self._heavy_write_gb, self._look_at_ram = heavy_write_gb, look_at_ram
        self._ram: spill.RamLook | None = None
        self._fast: matcher.Memory | None = None
        self._job: Job | InnerJob | None = None
        self._out: Path | None = None
        self._talk: session.Session | None = None
        self._karo_model: tuple[str, Path | None] | None = None
        self._this_machine = this_machine
        place, speeds = self._folder.parent, Speeds(self._folder.with_name("speeds.json"))
        self.library = library(self._models, speeds, self.mail.put, place / "own_models.json", metered=self._metered)
        self.desk = desk(self._models, place / "made", speeds, self._taken)
        self.talk = talk(self.library, self._models, lambda: self.state.working is not None)

    def part_named(self, letters: str) -> str | None:
        """"COOL" is how Pulse says "Cooling"."""
        return next((part for test_id, part in self._part_of.items() if test_id.split("-")[0] == letters), None)

    # ---- Jobs ----

    @staticmethod
    def _keep(file: Path, wanted: bool, told: str) -> None:
        """A switch stays as it is until somebody changes it, also over a new start of the window."""
        if wanted:
            atomic.write(file, f"{told} The switch is in the settings.\n")
        else:
            file.unlink(missing_ok=True)

    def set_offline(self, wanted: bool) -> None:
        self._keep(self._offline, wanted, "Runs send nothing.")
        self.state.offline = wanted
        if wanted:                          # the bytes that are here stay
            for one in list(self.library.queue):
                self.library.cancel(one.name)

    def set_light(self, wanted: bool) -> None:
        self._keep(self._light, wanted, "The window has light colours.")
        self.state.light = wanted

    def set_unfiltered(self, wanted: bool) -> None:
        self._keep(self._unfiltered, wanted, "Models without refusals are shown.")
        self.state.unfiltered = wanted
        self.find_ai()

    def stop_asking(self, now: bool = False) -> None:
        """Once is enough. `now` also takes the card away that somebody looks at."""
        atomic.write(self._asked, "The card about sharing a report has been here.\n")
        if now:
            self.state.asks = False

    @property
    def may_ask(self) -> bool:
        """Only where something went well: the last run of this very machine, really measured, and without a FAIL."""
        tests = self.state.mine.report["tests"] if self.state.asks and self.state.mine else []
        return any(test["status"] == "OK" for test in tests) and not any(
            test["status"] == "FAIL" or "SYNTHETIC" in (test.get("adapter") or "") for test in tests)

    def answered(self, tab: Tab) -> None:
        """The first answer that came faster than people read. Only the very first one, on any day."""
        last = next((turn.tok_s for turn in reversed(tab.room.turns) if turn.tok_s), None)
        if last and last >= matcher.READING_TOK_S and not self._answered.exists():
            atomic.write(self._answered, "A model has answered here.\n")
            self.state.first_answer = tab.name

    def _read_schedule(self) -> None:
        place = self._folder.parent
        self.state.schedule, self.state.schedule_log = scheduler.saved(place), scheduler.log(place)

    async def set_schedule(self, **changes) -> None:
        """Tells the system at once. If it refuses, everything is off again, and the screen says so."""
        if self.state.scheduling:
            raise Busy("the last choice isn't done yet")
        self.state.scheduling = True
        try:
            await asyncio.to_thread(scheduler.apply, dataclasses.replace(self.state.schedule, **changes),
                                    self._timers(), self._folder.parent)
        finally:
            self.state.scheduling = False
            self._read_schedule()

    def what_is_due(self) -> str:
        """For a phone, where nothing may start by itself."""
        names = scheduler.waiting(self.state.schedule, self.state.schedule_log)
        return f"Due now, as you asked: {', '.join(names)}. You can start it here." if names else ""

    def _taken(self) -> str:
        """Who else needs the machine right now, for a tab of AI Studio."""
        return ("A health check is running. AI Studio goes on right after it." if self.state.working else
                "Karo is answering right now. Try again in a moment." if self.state.asking else "")

    def _is_free(self) -> None:
        if told := self._taken():
            raise Busy(told)
        if tab := self.desk.busy:
            raise Busy(f"{tab.title} is still working in AI Studio. Wait for it, or stop it there.")

    async def _start(self, working: Working, arguments: list[str]) -> None:
        self._is_free()
        if self.state.offline:
            arguments = [*arguments, "--offline"]
        self.state.working, self.state.message, self.state.space = working, "", "health"
        self.library.pause()                # a download would falsify the numbers. It goes on afterwards
        try:
            await self.talk.leave()
            await self.unload()             # the run would end them anyway. This way they go politely
            await self.desk.free_all()
            self._job = jobs.start(arguments, self.mail.put, self._command)
        except BaseException:
            self.state.working = None
            self.library.go_on()
            raise
        working.number = self._job.number

    def _new_file(self, name: str) -> Path:
        self._folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        self._out = self._folder / f"{name}_{stamp}.zip"
        return self._out

    def heavy_write_gb(self, part: str | None) -> float | None:
        """How many gigabytes SSD-06 would write in a run of this part. The person has to say yes to them first."""
        return self._heavy_write_gb() if part == "SSD" else None

    async def run(self, level: str, part: str | None = None, then_studio: bool = False,
                  heavy_writes: bool = False) -> None:
        chosen = next(one for one in LEVELS if one.key == level)
        title = f"{chosen.title}: {part}" if part else chosen.title
        arguments = ["run", "--level", level, "--html", "--bundle", str(self._new_file(level))]
        if part:
            arguments += ["--part", part]
        if heavy_writes:
            arguments += ["--allow-heavy-write"]
        if self._reference_is_here():
            arguments += ["--download-ref-model"]       # it's here already, so nothing is downloaded
        await self._start(Working("run", title, level=level, until=time.monotonic() + chosen.longest_h * 3600),
                          arguments)
        self.state.then_studio = then_studio

    async def pulse(self) -> None:
        await self._start(Working("pulse", "Startup Pulse", level="pulse", until=time.monotonic() + 900),
                          ["pulse", "--html", "--bundle", str(self._new_file("pulse"))])

    # ---- AI Studio ----

    def before_get(self, name: str) -> str | None:
        """What the person has to agree to first, in a sentence: this line costs money. None: nothing."""
        if self.state.offline:
            raise ValueError(OFFLINE)
        return self.library.before(name)

    def get(self, name: str, metered_ok: bool = False) -> None:
        if self.state.offline:
            raise ValueError(OFFLINE)
        self.library.get(name, metered_ok)

    def open_model(self, name: str) -> Tab:
        tab = self.desk.open(self.library.entries[name])
        self.state.space, self.state.studio = "studio", name
        return tab

    async def close_tab(self, name: str) -> None:
        if tab := self.desk.tab(name):
            if self.state.studio == name:
                self.state.studio = DISCOVER
            await self.desk.close(tab)

    async def uninstall(self, name: str) -> None:
        """First off the card, then off the drive."""
        entry = self.library.entries[name]
        if name in dictation.ENTRIES:
            await self.talk.leave()
        if name in self.karo_names() and self._talk:
            await self.unload()
        await self.close_tab(name)
        self.library.cancel(name)
        freed = await asyncio.to_thread(self.library.delete, name)
        self._karo_model = None
        self.state.message = (f"{title_of(entry)} is no longer on the list. Your file is where it was."
                              if "path" in entry else
                              f"{title_of(entry)} is uninstalled. {told_size(freed)} are free again.")

    def cancel(self) -> None:
        if self._job and self.state.working and not self.state.working.cancelling:
            self.state.working.cancelling = True
            self.state.working.said = "Stopping"
            self._job.cancel()

    def left_the_screen(self) -> None:
        """Only phones call this. Android slows down an app that nobody sees, so the speeds of a run would be wrong.
        Then no verdict is better than a wrong one. A download goes on. The microphone never does."""
        self.talk.cancel()
        working = self.state.working
        if working and not working.cancelling:
            working.left = True
            self.cancel()

    def deliver(self) -> bool:
        """Takes the letters and changes the state. True if there was something new."""
        working = self.state.working
        if working and not working.cancelling and time.monotonic() > working.until:
            working.late = True
            self.cancel()
        letters = self.mail.take()
        for letter in letters:
            getattr(self, f"_on_{letter['kind']}", lambda letter: None)(letter)
        return bool(letters)

    def _mine(self, letter: dict) -> Working | None:
        working = self.state.working
        return working if working and letter.get("job") == working.number else None

    def _on_say(self, letter: dict) -> None:
        if (working := self._mine(letter)) and not working.cancelling:
            working.said = letter["text"]
            if working.kind == "run" and working.test_id and letter["text"].split(" ")[0] not in self._part_of:
                working.asked = letter["text"]      # every other line only names the next test

    def _on_machine(self, letter: dict) -> None:
        if working := self._mine(letter):
            working.machine = letter["facts"]

    def _on_test(self, letter: dict) -> None:
        if working := self._mine(letter):
            working.place, working.of, working.test_id = letter["place"], letter["of"], letter["test_id"]
            working.test, working.asked = letter["name"], ""

    def _on_detector(self, letter: dict) -> None:
        if working := self._mine(letter):
            working.detector = (letter["caught"], letter["of"])

    def _on_telemetry(self, letter: dict) -> None:
        if working := self._mine(letter):
            working.readings = letter["devices"]

    def _on_measured(self, letter: dict) -> None:
        """A speed that a test just found, on its safe zone."""
        if working := self._mine(letter):
            working.measured |= glance.measured(working.machine, letter["test_id"], letter["values"])

    def _on_getting(self, letter: dict) -> None:
        if one := self.library.getting(letter["name"]):
            one.at, one.size = letter["at"], letter["size"]

    def _on_got(self, letter: dict) -> None:
        self.library.look_again()
        self._karo_model = None
        name, status = letter["name"], letter["status"]
        title = self.library.entries[name].get("name", name)
        if status in WHY_NOT:
            self.state.message = WHY_NOT[status].format(title=title, detail=_plain(letter["detail"]).rstrip("."))
        elif status == "ok" and name in dictation.ENTRIES:
            if self.state.space == "health":        # the other two show it where the person asked for it
                self.state.message = "The microphone is ready. It stands beside the message field."
        elif status == "ok" and self.state.space != "studio":
            self.state.message = f"{title} is ready." if name in self.karo_names() else \
                f"{title} is ready. Open it in AI Studio."

    def _on_piece(self, letter: dict) -> None:
        if self.state.asking and self.state.chat:
            self.state.chat[-1].text += letter["text"]

    def _on_done(self, letter: dict) -> None:
        if not (working := self._mine(letter)):
            return
        state, self.state.working, self._job = self.state, None, None
        self.library.go_on()
        then_studio, state.then_studio = state.then_studio, False
        if letter["code"] == CANCELLED:
            why = (" because KarOptimus left the screen" if working.left else
                   " because it took far longer than it should" if working.late else "")
            state.message, state.showing = f"{working.title} was stopped{why}. Nothing was judged.", False
        elif letter["result"] is None or "error" in letter["result"]:
            told = (letter["result"] or {}).get("error") or letter["error"] or "It ended without a result."
            state.trouble = diagnostics.details(told)       # only for somebody who asks for it
            state.message, state.showing = _plain(told), False
        elif working.kind == "pulse":
            state.pulse, state.showing = letter["result"], False
            if not state.opened:            # a report of a real check says more than a Pulse, so it stays open
                self.open(self._out)
        else:
            self.open(self._out)
            state.showing = True
            if then_studio and state.match:
                state.space, state.studio = "studio", DISCOVER

    # ---- The report ----

    def open(self, path: Path) -> None:
        """Only a bundle that replays is shown. BundleError says why not."""
        if path.stat().st_size > bundle.MAX_BYTES:
            raise bundle.BundleError("larger than 200 MB")
        opened = bundle.replay(path.read_bytes())
        if opened.difference is not None:
            raise bundle.BundleError(f"this bundle doesn't replay: {opened.difference}")
        state = self.state
        state.first_time = False
        state.opened, state.bundle, state.chat = opened, path, []
        state.only_status, state.words, state.egress = "all", "", None
        self._end_talk()
        if opened.report["run"]["level"] in WHOLE and self._from_here(opened.report) and (
                state.mine is None or opened.report["run"]["started_utc"] >= state.mine.report["run"]["started_utc"]):
            state.mine, self._mine_at = opened, path
            self.find_ai()

    def _from_here(self, report: dict) -> bool:
        """A report of a friend says nothing about what fits this machine."""
        return report["machine"]["cpu"] == self._this_machine()

    def show_mine(self) -> None:
        """Back to the report of this machine, after another one was looked at."""
        if self.state.mine and self.state.opened is not self.state.mine:
            self.open(self._mine_at)
        self.state.space, self.state.showing = "health", self.state.opened is not None

    def export(self, target: Path) -> Path:
        target = target if target.suffix == ".zip" else target.with_name(target.name + ".zip")
        atomic.write(target, self.to_share())
        return target

    def to_share(self) -> bytes:
        """The bundle as it may leave this machine: without the names of programs, unless somebody wants them in."""
        data = self.state.bundle.read_bytes()
        return bundle.without_program_names(data) if self.state.hide_programs else data

    def by_hand(self) -> bytes:
        """The last report of this machine for strangers. The names of programs are never in it, whatever the switch
        for exports says."""
        return bundle.without_program_names(self._mine_at.read_bytes())

    def page_to_share(self) -> bytes:
        opened = bundle.replay(self.to_share())
        return opened.page or self._draw(opened)

    def page(self) -> Path:
        """The page for people, next to the bundle."""
        opened = self.state.opened
        page = opened.page or self._draw(opened)
        path = self.state.bundle.with_suffix(".html")
        atomic.write(path, page)
        return path

    @staticmethod
    def _draw(opened: bundle.Replay) -> bytes:
        return html.render(opened.report, opened.telemetry, registry.read_catalog(opened.catalog),
                           installed_help() | installed_reasons())

    def hand_over(self, name: str, folder: Path | None) -> Path:
        """Into the downloads, where people look first, or into our own folder if there are none."""
        folder = folder if folder and folder.is_dir() else self._folder.with_name("to_share")
        folder.mkdir(parents=True, exist_ok=True)
        atomic.write(folder / name, self.by_hand())
        return folder / name

    async def show_page(self) -> None:
        path = await asyncio.to_thread(self.page)
        await asyncio.to_thread(webbrowser.open, path.resolve().as_uri())

    def to_do(self) -> list[tuple[dict, dict]]:
        """Each FAIL and each NOTE with its meaning and what to do about it, the worst first."""
        tests = self.state.report["tests"] if self.state.report else []
        codes, helps = self._help_of, installed_help()
        return [({"name": test["id"], "part": ""} | self.state.known.get(test["id"], {}) | test,
                 helps[codes[test["id"]]])
                for status in ("FAIL", "NOTE") for test in tests
                if test["status"] == status and codes.get(test["id"]) in helps]

    def next_steps(self) -> tuple[str, dict] | None:
        """The suspect of the verdict, or else the first FAIL or NOTE, with what to do."""
        report = self.state.report
        if not report:
            return None
        codes = self._help_of
        suspect = report["verdict"].get("suspect")
        first = next((test["id"] for status in ("FAIL", "NOTE") for test in report["tests"]
                      if test["status"] == status), None)
        code = suspect if suspect in installed_help() else codes.get(first)
        return (code, installed_help()[code]) if code else None

    @property
    def place(self) -> str:
        """What stands on the screen, as the microphone names its fields."""
        return f"studio/{self.state.studio}" if self.state.space == "studio" else self.state.space

    def show(self, space: str) -> None:
        """Somebody chose one of the three spaces. Health, tapped again, leads back to its first screen."""
        if space not in SPACES:
            raise ValueError(f"there is no space {space!r}")
        if space == "health" and self.state.space == "health":
            self.state.showing = False
        self.state.space = space

    def back(self) -> bool:
        """The back key of a phone. True: it may leave the app. Anywhere but on the first screen it leads there, and
        never out of something that is running."""
        state = self.state
        if state.working:
            state.message = f"{state.working.title} is running. Cancel it first, if you want to leave."
            return False
        if state.space == "studio" and state.studio != DISCOVER:
            state.studio = DISCOVER
            return False
        if state.space != "health" or state.showing:
            state.space, state.showing = "health", False
            return False
        return True

    async def open_latest(self) -> None:
        """The last reports of this machine, for the first screen. The one of a whole check stays in front: only it
        says which AI fits."""
        files = sorted(self._folder.glob("*.zip"), key=lambda path: path.stat().st_mtime, reverse=True)
        for path in files:
            with contextlib.suppress(OSError, ValueError):      # one that was cut off. The one before may be whole
                opened = await asyncio.to_thread(lambda path=path: bundle.replay(path.read_bytes()))
                if opened.report["run"]["level"] not in WHOLE and self.state.opened:
                    continue
                if self.state.mine is None and not self.state.showing and not self.state.working:
                    self.open(path)
            if self.state.mine or self.state.showing:
                return

    # ---- Which AI ----

    def find_ai(self) -> None:
        """What fits this machine, from the last whole check of it."""
        state = self.state
        if not state.mine:
            state.match = None
            return
        try:
            state.match = matcher.match(state.mine.report, installed_models(), include_unfiltered=state.unfiltered,
                                        companions=installed_companions())
            self._fast = matcher.memory(state.mine.report)
        except (matcher.CannotMatch, ValueError):       # such a report has no numbers for it
            state.match = self._fast = None
            return
        self.look_at_ram()

    def look_at_ram(self) -> None:
        """What the main memory could help with. It takes a third of a second, and never during a check."""
        if self.state.working or self.state.match is None:
            return

        def look() -> None:
            with contextlib.suppress(Exception):        # then the cards say that the speed comes with the first use
                self.mail.put({"kind": "ram", "look": self._look_at_ram(self._ram.gb_s if self._ram else None)})
        threading.Thread(target=look, daemon=True).start()

    def _on_ram(self, letter: dict) -> None:
        self._ram = letter["look"] or self._ram

    @property
    def where(self) -> spill.Here | None:
        """Both memories of this machine, for the models that are too large for the fast one."""
        return spill.Here(self._fast, self._ram.free_gb, self._ram.gb_s) if self._fast and self._ram else None

    @property
    def found(self) -> dict | None:
        """The numbers of every model on this machine. None: no check yet, or it says that no answer can be trusted."""
        return self.state.match.match if self.state.match else None

    def is_here(self, name: str) -> Path | None:
        model = next((model for model in installed_models() if model["id"] == name), None)
        return setup.is_there(self._models(), model) if model else None

    def _models(self) -> Path:
        if self._models_folder is None:
            from karoptimus.adapters.shared import models
            self._models_folder = models.folder()
        return self._models_folder

    def _reference_is_here(self) -> bool:
        return self.is_here(REFERENCE) is not None

    # ---- Karo ----

    def karo_model(self) -> tuple[str, Path | None]:
        free = self._free_card_gb()
        if free is not None:                # what AI Studio holds comes back before Karo starts
            free += sum(tab.held_gb or 0.0 for tab in self.desk.tabs)
        return session.choose(free, self.is_here, self._free_phone_gb())

    @staticmethod
    def karo_names() -> frozenset[str]:
        return frozenset((session.LARGE, session.SMALL))

    def known_karo_model(self) -> tuple[str, Path | None]:
        """For drawing. The card is asked once and not three times a second, and again after each download."""
        if self._karo_model is None:
            self._karo_model = self.karo_model()
        return self._karo_model

    def set_tone(self, name: str) -> None:
        """From the next answer on, and also after a new start of the window."""
        persona.save(self._folder.parent, name)
        self.state.tone = name

    async def ask(self, question: str) -> None:
        state = self.state
        if not state.opened:
            raise ValueError("Karo talks about a health report. Run a Quick Check first.")
        if not question.strip():
            return
        if key := teacher.which(question):
            return self.teach(key)
        self._is_free()
        state.asking, state.message = True, ""
        state.chat += [Line("you", question.strip()), Line("karo", "")]
        try:
            await self.desk.free_all()
            reply = await asyncio.to_thread(self._ask, question.strip())
            self.deliver()          # the last pieces
            state.chat[-1].text, state.chat[-1].warning = reply.text, reply.warning()
            state.egress, state.karo_gb = self._talk.proof().document(), self._talk.arbiter.held_gb()
            if state.voice:
                spoken = await asyncio.to_thread(tts.speak, reply.text, "auto")
                if spoken.engine is None:
                    state.message, state.voice = "No speech program is installed, so Karo stays silent.", False
        except (WorkerDied, WorkerError, FileNotFoundError, CardNotFree) as error:
            state.chat[-1] = Line("note", str(error))
            state.karo_gb = 0.0
        except ZeroEgressViolationError as error:        # something tried to leave. The proof says FAIL and is shown
            state.chat[-1] = Line("note", str(error))
            state.egress = self._talk.proof().document()
        finally:
            state.asking = False

    def teach(self, key: str) -> None:
        """A lesson from the open report. It's there at once, because no model takes part."""
        state = self.state
        if not state.opened:
            raise ValueError("Karo talks about a health report. Run a Quick Check first.")
        found = self.found if state.is_mine else None
        lesson = teacher.teach(key, state.report, state.opened.telemetry, installed_help(), state.tone, found)
        state.chat += [Line("you", lesson.title), Line("karo", lesson.text, lesson=lesson)]

    def _ask(self, question: str):
        if self._talk is None:
            name, path = self.karo_model()
            if path is None:
                raise FileNotFoundError(f"{name} isn't here yet. Tap Get first.")
            self._talk = self._new_session(self.state.opened, path, watch_me=False)
        self._talk.tone = self.state.tone
        return self._talk.ask(question, lambda piece: self.mail.put({"kind": "piece", "text": piece}))

    async def unload(self) -> None:
        if self._talk:
            self.state.karo_gb = await asyncio.to_thread(self._talk.arbiter.unload)

    def look_at_karo(self) -> None:
        """The arbiter ends an idle worker by itself. The window should notice."""
        state = self.state
        state.karo_loaded = bool(self._talk and self._talk.arbiter.pid is not None)
        if self._talk and not state.asking and not state.karo_loaded:
            state.karo_gb = 0.0

    def facts(self) -> list[str]:
        """The verdict and each FAIL or NOTE, straight from the report. They always stand below Karo's answers."""
        from karoptimus.karo.chat import plain_facts
        opened = self.state.opened
        return plain_facts(opened.report, installed_help(), opened.telemetry) if opened else []

    def _end_talk(self) -> None:
        if self._talk:
            self._talk.close()
            self._talk = None
            self.state.karo_gb = 0.0

    def close(self) -> None:
        """The window closes. Nothing of us may stay behind on the card."""
        self.talk.close()
        self.library.close()
        self.library.go_on()
        if self._job:
            self._job.cancel()
            self._job.wait(10)
            if self._job and self._job.running:
                self._job.kill()
        self._end_talk()
        self.desk.close_all()


def _free_phone_gb() -> float | None:
    if here.NAME != "android":
        return None
    found = here.sensors().memory_gb()
    return found[0] if found else 0.0


def _free_card_gb() -> float | None:
    card = here.card()
    if card is None:
        return None
    try:
        found = card.memory_gb()
        return found[0] if found else None
    finally:
        card.close()
