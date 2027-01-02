"""What happens when somebody presses a button. No Flet in here either.

Every slow thing runs in a thread or in a process of its own. Their news go into the mailbox, and only `deliver`, which
the window calls on its own loop a few times a second, changes the state. So no two threads ever write to it.
"""

import asyncio
import contextlib
import dataclasses
import datetime
import json
import re
import threading
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path

from karoptimus import __version__
from karoptimus.adapters import here
from karoptimus.contracts.types import Mode
from karoptimus.engine import bundle, diagnostics, glance, matcher, measured, scheduler, setup, spill
from karoptimus.engine.diagnostics import engine_is_here, install_line  # noqa: F401 (the window takes them here)
from karoptimus.engine.gpu_lease import IDLE_S, ROUTER, CardNotFree
from karoptimus.engine.history import DATABASE, History, default_path
from karoptimus.engine.recorder import Filter
from karoptimus.karo import persona, session, teacher, voice
from karoptimus.karo.egress import ZeroEgressViolationError
from karoptimus.karo.worker import WorkerDied, WorkerError
from karoptimus.registry import load as registry
from karoptimus.registry.help import for_device, form_factor, installed_help, installed_reasons
from karoptimus.registry.models import installed_companions, installed_models
from karoptimus.report import html
from karoptimus.runtime import atomic
from karoptimus.runtime.cancel import CancellationToken
from karoptimus.runtime.karo import LEAST_RAM_GB
from karoptimus.runtime.log import Log
from karoptimus.runtime.room import enough_for
from karoptimus.runtime.router import wish
from karoptimus.runtime.session import Busy, Session
from karoptimus.runtime.store import FLEET, LOCAL, Row, Store
from karoptimus.runtimes import dictation
from karoptimus.runtimes.session import Turn
from karoptimus.shells.app import jobs
from karoptimus.shells.app.jobs import CANCELLED, InnerJob, Job, Mailbox
from karoptimus.shells.app.library import (  # noqa: F401 (the window takes NoRoom here)
    PARTS,
    REFERENCE,
    Library,
    NoRoom,
    Speeds,
    title_of,
    told_size,
)
from karoptimus.shells.app.state import LEVELS, MODELS, SPACES, THREAD, Line, State, Working
from karoptimus.shells.app.talk import Talk
from karoptimus.shells.app.thread import MAKES, Device, Offer, Thread
from karoptimus.shells.app.workspace import Desk, Tab

WHOLE = ("L1_SMOKE", "L3_SOAK", "L4_BURN_IN")       # a report of one part doesn't say which AI fits
NO_VOICE = "Karo's voice isn't here yet. Get it in Settings, under Karo Voice & Storage."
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


class Control:
    def __init__(self, folder: Path | None = None, command: tuple[str, ...] | None = None,
                 models_folder: Path | None = None, new_session: Callable = session.Session,
                 free_card_gb: Callable[[], float | None] | None = None,
                 free_phone_gb: Callable[[], float | None] | None = None,
                 total_ram_gb: Callable[[], float | None] = session.total_ram_gb,
                 metered: Callable[[], bool | None] = here.metered,
                 heavy_write_gb: Callable[[], float | None] = here.heavy_write_gb, timers: Callable | None = None,
                 machine_id: str | None = None, library: Callable[..., Library] = Library,
                 desk: Callable[..., Desk] = Desk, talk: Callable[..., Talk] = Talk,
                 speak: Callable[..., voice.Voice] = voice.Voice,
                 look_at_ram: Callable[[float | None], spill.RamLook | None] = _look_at_ram):
        self._catalog = registry.installed()
        self._part_of = {test["id"]: test["part"] for test in self._catalog["tests"]}
        self._help_of = {test["id"]: test["help_code"] for test in self._catalog["tests"]}
        self.parts = list(dict.fromkeys(self._part_of.values()))
        self._rules: tuple | None = None        # the open report, and the catalog that it was judged with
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
        self._total_ram_gb, self._ram_gb = total_ram_gb, None
        self._fast: matcher.Memory | None = None
        self._job: Job | InnerJob | None = None
        self._check: CancellationToken | None = None
        self._out: Path | None = None
        self._talk: session.Session | None = None
        self._karo_model: tuple[str, Path | None] | None = None
        place, speeds = self._folder.parent, Speeds(self._folder.with_name("speeds.json"))
        self.library = library(self._models, speeds, self.mail.put, place / "own_models.json", metered=self._metered)
        self.session = Session(self.library)
        self.store = Store(place / DATABASE, machine_id or History(place / DATABASE).machine_id)
        self.log = Log(place / "session.jsonl", Filter([]).text)
        self.log.write("start", version=__version__, system=here.NAME)
        self.desk = desk(self._models, place / "made", speeds, self._taken, resting=self.session.ai)
        self.thread = Thread()
        self.talk = talk(self.library, self._models, lambda: self.state.working is not None, resting=self.session.ai)
        self._speak, self._mouth = speak, None
        self._kit: dict[str, int] = {}          # what the first setup fetches, with its bytes
        self._broken: set[str] = set()
        self._device: Device | None = None
        self._declined_file = self._folder.with_name("declined.json")
        self.state.language, self.state.replies = voice.saved(place)
        self.talk.hindi = self.state.language == voice.g2p.HINDI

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
        try:
            await self.talk.leave()
            await self.fall_silent()
            await self.unload()             # the run would end them anyway. This way they go politely
            await self.desk.free_all()
            # From here on the machine belongs to the check. A download would falsify it, and goes on afterwards.
            self._check = await asyncio.to_thread(self.session.enter, Mode.CHECKING, working.title,
                                                  CancellationToken(self._stop_job))
            self._job = jobs.start(arguments, self.mail.put, self._command)
            if self._check.is_cancelled():      # the app left the screen in this very moment
                self._job.cancel()
        except BaseException:
            self.state.working = None
            self._end_check()
            raise
        self.log.write("check begins", what=working.title, arguments=" ".join(arguments[:3]))
        working.number = self._job.number

    def _stop_job(self) -> None:
        if self._job:
            self._job.cancel()

    def _end_check(self) -> None:
        check, self._check = self._check, None
        if check:
            self.session.leave(check)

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
        self._decline(name, False)
        self._broken.discard(name)
        self._kit.pop(name, None)               # wanted by a person now, so it also tells them what goes wrong
        self.library.get(name, metered_ok)

    def cancel_get(self, name: str) -> None:
        self._decline(name, True)
        self._kit.pop(name, None)
        self.library.cancel(name)
        for turn in self.thread.turns:
            if turn.offer and turn.offer.name == name:
                turn.offer.wanted = False

    # ---- The first setup: Karo's parts come with the first tap on Karo, and never before ----

    def _declined(self) -> set[str]:
        """What the person has cancelled or uninstalled. It never comes back by itself."""
        try:
            return set(json.loads(self._declined_file.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return set()

    def _decline(self, name: str, wanted: bool) -> None:
        if name in self.karo_names() or name in PARTS:
            now = self._declined()
            if (name in now) != wanted:
                atomic.write(self._declined_file, json.dumps(sorted(now | {name} if wanted else now - {name})) + "\n")

    def missing(self) -> list[str]:
        """Of Karo's mind, his voice and his ear, the ones that this device can run and doesn't have."""
        mind = [] if self.facts_only else [self.known_karo_model()[0]]
        wanted = [*mind, voice.NAME, *([self.talk.model] if self.talk.possible else [])]
        declined = self._declined() | self._broken
        return [name for name in wanted if name in self.library.entries and name not in declined
                and self.library.can_open(name) and not self.library.is_ready(name)]

    def debug_trace(self) -> str:
        """The last lines of the log, for a person who wants to show somebody what went wrong. Already scrubbed."""
        return self.log.last() or "Nothing has been written down yet."

    def set_up(self, metered_ok: bool = False) -> None:
        """After a tap on Karo. Fetches what's missing on a line that costs nothing and with room to spare. Otherwise
        nothing happens, and the buttons are where they always were. It asks the system, so it belongs in a thread."""
        state, missing = self.state, self.missing()
        fetches = {name: self.library.to_fetch(name) for name in missing if not self.library.getting(name)}
        state.setup_waits = False
        if state.offline or not fetches:
            return
        if self._metered() and not metered_ok:
            state.setup_waits = True
            return
        folder = self._models()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if enough_for(folder, sum(fetches.values())):
                return
        except OSError:                 # a drive that can't be written. The first Get says it in words
            return
        self._kit |= fetches
        for name in fetches:
            self.library.get(name, metered_ok)

    def fetching(self) -> tuple[bool, float] | None:
        """Is it the first setup, and how far is all of it? None: nothing is on its way."""
        queue = [one for one in self.library.queue if not one.cancelled]
        if not queue:
            self._kit = {}
            return None
        if kit := [one for one in queue if one.name in self._kit]:
            size = sum(self._kit.values())
            left = sum(max(0.0, self._kit[one.name] * (1 - one.share)) for one in kit)
            return True, 1 - left / size if size else 0.0
        size = sum(one.size for one in queue)
        return False, sum(one.at for one in queue) / size if size else 0.0

    def open_model(self, name: str) -> Tab:
        """Somebody chose this one by hand. The tools for recordings and for files have a page of their own."""
        tab = self._tab(name)
        self.state.space = "studio"
        if tab.chats or tab.modality in MAKES:
            self.state.studio, self.thread.pinned = THREAD, name
        else:
            self.state.studio = name
        return tab

    def _tab(self, name: str) -> Tab:
        tab = self.desk.open(self.library.entries[name])
        if tab.chats:                   # one conversation, whichever model answers
            tab.room.turns = self.thread.turns
        return tab

    def choose(self, name: str) -> None:
        """Empty: Auto."""
        if name and name not in self.library.entries:
            raise ValueError(f"there is no {name!r}")
        self.thread.pinned, self.thread.error = name, ""

    @property
    def device(self) -> Device:
        """All the memory of this machine. The last check has told it, or else the graphics card is asked once."""
        if self._device is None:
            _ = self.facts_only         # looks up the main memory
            cards = self.state.mine.report["machine"].get("gpus") or [] if self.state.mine else []
            told = next((card.get("vram_gb") for card in cards if card.get("vram_gb")), None)
            self._device = Device(self._ram_gb or None, told or self._free_card_gb() or None)
        return self._device

    async def send(self, text: str) -> bool:
        """One message on the page of AI Studio. False: the words belong back into the field."""
        thread, text = self.thread, text.strip()
        if not text or self.desk.busy:
            return False
        if told := self._taken():
            thread.error = told
            return False
        thread.error = ""
        device = await asyncio.to_thread(lambda: self.device)
        way = await asyncio.to_thread(thread.plan, text, self.library, self.found, device)
        if isinstance(way, Offer):
            thread.show(text, way)
            return True
        photos, thread.photos = thread.photos, []
        done = await self._do(way, text, photos)
        if not done and thread.error:
            thread.photos = photos
        return done or not thread.error

    async def _do(self, name: str, text: str, photos: list[str]) -> bool:
        thread = self.thread
        tab = thread.tab = self._tab(name)
        if tab.modality in MAKES:
            said, lasts_s = wish(text)
            asked, answer = thread.begin(text)
            tab.shape = thread.shape
            done = await self.desk.draw(tab, said, lasts_s)
            if done:
                answer.made = tab.room.pictures[-1]
            else:
                thread.drop(asked, answer)
        else:
            tab.photos, tab.think = list(photos), thread.think
            done = await self.desk.ask(tab, text)
            tab.photos = []
            if done:
                self.answered(tab)
        thread.error = tab.error
        return done

    async def go_on_with(self, turn: Turn) -> None:
        """The model of an offer has arrived. The words that asked for it stand on the page already."""
        turn.offer.wanted = False
        thread = self.thread
        asked = thread.question_of(turn)
        thread.drop(asked, turn)
        if not await self._do(turn.offer.name, asked.text, list(asked.photos)) and thread.error:
            thread.turns += [asked, turn]           # the button is there again

    def next_offer(self) -> Turn | None:
        """Is there one to go on with right now? Nobody else may be at work."""
        return None if self.desk.busy or self._taken() else self.thread.waiting(self.library)

    def new_chat(self) -> None:
        if not self.desk.busy:
            self.thread.new()

    async def close_tab(self, name: str) -> None:
        if tab := self.desk.tab(name):
            if self.state.studio == name:
                self.state.studio = THREAD
            if self.thread.tab is tab:
                self.thread.tab = None
            await self.desk.close(tab)

    async def uninstall(self, name: str) -> None:
        """First off the card, then off the drive."""
        entry = self.library.entries[name]
        if name in dictation.ENTRIES:
            await self.talk.leave()
        if name in voice.ENTRIES:
            await self.fall_silent()
        if name in self.karo_names() and self._talk:
            await self.unload()
        await self.close_tab(name)
        if self.thread.pinned == name:
            self.thread.pinned = ""
        self.library.cancel(name)
        freed = await asyncio.to_thread(self.library.delete, name)
        self._karo_model = None
        self._decline(name, True)
        self.state.toasts.append(f"{title_of(entry)} is off the list." if "path" in entry else
                                 f"Uninstalled. {told_size(freed)} are free again.")

    def cancel(self) -> None:
        if self._job and self.state.working and not self.state.working.cancelling:
            self.state.working.cancelling = True
            self.state.working.said = "Stopping"
            (self._check.cancel if self._check else self._stop_job)()

    def left_the_screen(self) -> None:
        """Only phones call this. Android slows down an app that nobody sees, so the speeds of a run would be wrong.
        Then no verdict is better than a wrong one. A download goes on. The microphone never does. `put_away` gives
        the memory back right after it."""
        self.log.write("left the screen", mode=self.session.mode)
        self.talk.cancel()
        self.hush()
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
        if status == "ok" and title in self.state.message:
            self.state.message = ""             # what went wrong with it before is over
        if status == "corrupt":
            self._broken.add(name)              # not fetched again and again by itself. A tap on Get still does
        if status != "ok" and name in self._kit:
            del self._kit[name]                 # nobody asked for it by hand, so nobody is bothered. It's tried again
            self.state.setup_waits = status == "metered"
        elif status in WHY_NOT:
            self.state.message = WHY_NOT[status].format(title=title, detail=_plain(letter["detail"]).rstrip("."))
        elif status == "ok" and name in dictation.ENTRIES:
            self.state.toasts.append("The microphone is ready.")
        elif status == "ok" and name in voice.ENTRIES:
            self.state.toasts.append("Karo's voice is ready.")
        elif status == "ok" and self.state.space != "studio":
            self.state.toasts.append(f"{title} is ready.")

    def _on_piece(self, letter: dict) -> None:
        if self.state.asking and self.state.chat:
            self.state.chat[-1].text += letter["text"]

    def _on_done(self, letter: dict) -> None:
        if not (working := self._mine(letter)):
            return
        state, self.state.working, self._job = self.state, None, None
        self._end_check()
        self.log.write("check ends", what=working.title, code=letter["code"], error=letter["error"])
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
                state.space, state.studio = "studio", MODELS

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
        if opened.report["run"]["level"] in WHOLE and self._from_here(opened.report):
            if (state.mine is None
                    or opened.report["run"]["started_utc"] >= state.mine.report["run"]["started_utc"]):
                state.mine, self._mine_at = opened, path
            self.find_ai()
        if self._from_here(opened.report):
            self._index(opened, path)

    def _index(self, opened: bundle.Replay, path: Path) -> None:
        """Into the list of this machine's runs. The bundle stays the truth."""
        run, machine_id = opened.report["run"], self.store.local_machine_id
        self.store.add(Row(run["id"], LOCAL, None, None, machine_id, "this machine", run["started_utc"],
                           opened.report["verdict"]["status"], str(path),
                           measured.summary(opened.report).decode()),
                       measured.of_report(opened.report))

    def rules(self) -> dict[str, dict]:
        """The catalog that the open report was judged with, by the code of a test."""
        opened = self.state.opened
        if self._rules is None or self._rules[0] is not opened:
            self._rules = opened, {test["id"]: test for test in registry.read_catalog(opened.catalog)["tests"]}
        return self._rules[1]

    def _from_here(self, report: dict) -> bool:
        """A report of a friend says nothing about what fits this machine, even if both have the same processor."""
        return self.store.is_local(report)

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

    def _helps(self) -> dict[str, dict]:
        """The help texts in the words for the device that the open report is about."""
        return for_device(installed_help(), form_factor(self.state.report["machine"]))

    def to_do(self) -> list[tuple[dict, dict]]:
        """Each FAIL and each NOTE with its meaning and what to do about it, the worst first."""
        if not self.state.report:
            return []
        tests = self.state.report["tests"]
        codes, helps = self._help_of, self._helps()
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
        helps = self._helps()
        code = suspect if suspect in helps else codes.get(first)
        return (code, helps[code]) if code else None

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
        self.look_for_fleets()

    # ---- One machine or many ----

    def look_for_fleets(self) -> None:
        """Another window or the command line may have checked one meanwhile."""
        found = []
        for fleet in self.store.fleets():
            racks = sorted({row.rack_id for row in self.store.runs(FLEET, fleet) if row.rack_id})
            found += [(fleet, f"Fleet {fleet}"), *((f"{fleet}/{rack}", f"{fleet} · {rack}") for rack in racks)]
        self.state.scopes = [(LOCAL, "This Machine"), *found] if found else []
        if self.state.scope not in dict(self.state.scopes):
            self.state.scope = LOCAL
        self._show_nodes()

    def set_scope(self, scope: str) -> None:
        if scope != LOCAL and scope not in dict(self.state.scopes):
            raise ValueError(f"there is no {scope!r}")
        self.state.scope = scope
        self._show_nodes()

    def _show_nodes(self) -> None:
        """The newest run of each node, the ones with a problem first."""
        fleet, _, rack = self.state.scope.partition("/")
        newest: dict[str, Row] = {}
        for row in self.store.runs(FLEET, fleet, rack or None) if self.state.scope != LOCAL else ():
            newest.setdefault(row.node_id, row)
        order = ("FAIL", "UNAVAILABLE", "NOTE")
        told = [(row, [one for one in self.store.numbers(row.run_id) if one["verdict"] in ("FAIL", "NOTE")
                       or one["test_id"].startswith("NODE-")] if row.verdict != "PASS" else [])
                for row in newest.values()]
        self.state.nodes = sorted(told, key=lambda one: (order.index(one[0].verdict) if one[0].verdict in order else 3,
                                                         one[0].rack_id or "", one[0].node_id))

    def back(self) -> bool:
        """The back key of a phone. True: it may leave the app. Anywhere but on the first screen it leads there, and
        never out of something that is running."""
        state = self.state
        if state.working:
            state.message = f"{state.working.title} is running. Cancel it first, if you want to leave."
            return False
        if state.space == "studio" and state.studio != THREAD:
            state.studio = THREAD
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
        state, self._device = self.state, None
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

    @property
    def facts_only(self) -> bool:
        """This device has no room for a model beside the system. Karo answers with the facts themselves then."""
        if self._ram_gb is None:
            self._ram_gb = self._total_ram_gb() or 0.0
        return 0 < self._ram_gb < LEAST_RAM_GB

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

    async def ask(self, question: str, by_mic: bool = False) -> None:
        """`by_mic`: the question was spoken, so the answer is too, unless the settings say something else."""
        state = self.state
        if not state.opened:
            raise ValueError("Karo talks about a health report. Run a Quick Check first.")
        if not question.strip():
            return
        if key := teacher.which(question):
            return self.teach(key, by_mic)
        self._is_free()
        state.asking, state.stopped, state.message = True, False, ""
        state.chat += [Line("you", question.strip()), Line("karo", "", pill=self._fact(question))]
        mouth = self._open_mouth(by_mic)
        try:
            await self.desk.free_all()
            # A sentence is said as soon as its numbers are checked. A phone has no power for both at once.
            live = mouth if here.system.PROCESSES else None
            reply = await asyncio.to_thread(self._ask, question.strip(), live.say if live else lambda piece: None)
            if mouth and not live:
                mouth.say(reply.text)
            self.deliver()          # the last pieces
            state.chat[-1].text, state.chat[-1].warning = reply.text, reply.warning()
            state.egress, state.karo_gb = self._talk.proof().document(), self._talk.arbiter.held_gb()
        except (WorkerDied, WorkerError, FileNotFoundError, CardNotFree) as error:
            said = state.chat[-1].text.strip() if state.stopped else ""
            state.chat[-1] = Line("karo", f"{said} …", pill=state.chat[-1].pill) if said else Line(
                "note", "Stopped." if state.stopped else str(error))
            state.karo_gb = self._talk.arbiter.held_gb() if self._talk else 0.0
        except ZeroEgressViolationError as error:        # something tried to leave. The proof says FAIL and is shown
            state.chat[-1] = Line("note", str(error))
            state.egress = self._talk.proof().document()
        finally:
            state.asking = False
            if mouth:
                mouth.done()

    def stop_karo(self) -> None:
        """The Stop button beside the question. What he has said so far stays."""
        if self.state.asking and self._talk:
            self.state.stopped = True
            self.hush()
            self._talk.stop()

    # ---- Karo's voice ----

    def _open_mouth(self, by_mic: bool) -> voice.Voice | None:
        """For one answer. Whatever was still being said ends, because nobody listens to two answers."""
        self.hush()
        if not voice.wanted(self.state.replies, by_mic, self.state.voice):
            return None
        self._mouth = self._speak(self.state.language, self._models(), self.library.is_ready(voice.NAME),
                                  resting=self.session.ai)
        self.state.speaking = True
        return self._mouth

    def hush(self) -> None:
        """At once, in the middle of a word. Its threads and its worker end by themselves."""
        if self._mouth:
            self._mouth.stop()
        self.state.speaking = False

    async def fall_silent(self) -> None:
        """The same, and back only when nothing of it runs any more."""
        self.hush()
        if self._mouth:
            await asyncio.to_thread(self._mouth.wait, 5)

    def look_at_voice(self) -> bool:
        """Has it come to its end? True if the window should draw that."""
        mouth, state = self._mouth, self.state
        if mouth is None or mouth.speaking:
            return False
        self._mouth, state.speaking = None, False
        proof = mouth.proof()
        if proof.status == "FAIL":
            state.egress = proof.document()
        if mouth.error and not mouth.stopped:
            state.message = f"Karo's voice stopped: {_plain(str(mouth.error)).rstrip('.')}. The answer stands here."
        elif state.voice and not mouth.heard and not mouth.stopped:
            state.message, state.voice = NO_VOICE, None
        return True

    def tap_speaker(self) -> None:
        """On: the last answer is read aloud, and those that follow. While it speaks, a tap ends it."""
        state = self.state
        if state.speaking or voice.wanted(state.replies, False, state.voice):
            state.voice = False if state.replies == voice.ALWAYS else None
            return self.hush()
        state.voice = True
        if not state.asking and (last := next((line.text for line in reversed(state.chat) if line.who == "karo"), "")):
            self._say(last)

    def _say(self, text: str, by_mic: bool = False) -> None:
        if mouth := self._open_mouth(by_mic):
            mouth.say(text)
            mouth.done()

    def set_voice(self, language: str | None = None, replies: str | None = None) -> None:
        state = self.state
        language, replies = language or state.language, replies or state.replies
        voice.save(self._folder.parent, language, replies)
        state.language, state.replies, state.voice = language, replies, None
        self.talk.hindi = language == voice.g2p.HINDI
        if replies == voice.MUTED:
            self.hush()

    def teach(self, key: str, by_mic: bool = False) -> None:
        """A lesson from the open report. It's there at once, because no model takes part."""
        state = self.state
        if not state.opened:
            raise ValueError("Karo talks about a health report. Run a Quick Check first.")
        found = self.found if state.is_mine else None
        lesson = teacher.teach(key, state.report, state.opened.telemetry, installed_help(), state.tone, found)
        state.chat += [Line("you", lesson.title), Line("karo", lesson.text, lesson=lesson)]
        self._say(lesson.text, by_mic)

    def _fact(self, question: str) -> str:
        """The bound fact for the line above the answer. No model is needed for it, and a fault here stops nothing."""
        try:
            return self._talking().bind(question).fact_pill
        except (FileNotFoundError, LookupError):        # the question itself says it in a moment
            return ""

    def _talking(self) -> session.Session:
        if self._talk is None:
            name, path = ("", None) if self.facts_only else self.karo_model()
            if path is None and not self.facts_only:
                raise FileNotFoundError(f"{name} isn't here yet. Tap Get first.")
            self._talk = self._new_session(self.state.opened, path, watch_me=False)
        talk = self._talk
        talk.tone, talk.store, talk.scope = self.state.tone, self.store, self.state.scope
        talk.ram_gb = self._ram_gb or None
        return talk

    def _ask(self, question: str, aloud: Callable[[str], None]):
        talk = self._talking()

        def said(piece: str) -> None:
            self.mail.put({"kind": "piece", "text": piece})
            aloud(piece)
        with self.session.ai("Karo", talk.stop):
            return talk.ask(question, said)

    def idle_told(self) -> str:
        """What the arbiter of the card counts for our AIs in this moment, for the engineering proof."""
        held = [self.state.karo_gb, *(tab.held_gb for tab in self.desk.tabs)]
        his = self._talk is not None and self._talk.arbiter.pid is not None
        busy = his or any(tab.loaded or tab.busy for tab in self.desk.tabs)
        now = "0 MB" if not busy else "loaded, size unknown" if None in held else f"{sum(held):.1f} GB"
        return (f"Memory held by an AI right now: {now}. GPULeaseArbiter ends every worker after "
                f"{IDLE_S:.0f} quiet seconds and before each check, so idle means 0 MB.")

    async def put_away(self) -> None:
        """A phone shows another app now. Everybody gets two seconds to stop, and then every byte goes back."""
        stopped = await asyncio.to_thread(self.session.put_away, self.release_all)
        self.log.write("memory given back", stopped_in_time=stopped)

    def release_all(self) -> None:
        """All that an AI holds, whoever still works with it. Afterwards nothing of us is in the memory."""
        self.hush()
        if self._talk:
            self.state.karo_gb = self._talk.arbiter.terminate()
        self.desk.release_all()
        ROUTER.release_all()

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
        self.hush()
        if self._mouth:
            self._mouth.wait(5)
        self.library.close()
        self.library.go_on()
        self.store.close()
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
