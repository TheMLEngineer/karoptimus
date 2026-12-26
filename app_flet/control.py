"""What happens when somebody presses a button. No Flet in here either.

Every slow thing runs in a thread or in a process of its own. Their news go into the mailbox, and only `deliver`, which
the window calls on its own loop a few times a second, changes the state. So no two threads ever write to it.
"""

import asyncio
import datetime
import shutil
import webbrowser
from collections.abc import Callable
from pathlib import Path

from app_flet import jobs
from app_flet.jobs import CANCELLED, InnerJob, Job, Mailbox
from app_flet.state import LEVELS, Line, State, Working
from karoptimus.adapters import here
from karoptimus.engine import bundle, matcher, setup
from karoptimus.engine.gguf_meta import read_header
from karoptimus.engine.gpu_lease import CardNotFree
from karoptimus.engine.history import default_path
from karoptimus.engine.room import enough_for
from karoptimus.karo import session, tts
from karoptimus.karo.egress import ZeroEgressViolationError
from karoptimus.karo.worker import WorkerDied, WorkerError
from karoptimus.registry import load as registry
from karoptimus.registry.help import installed_help
from karoptimus.registry.models import installed_models
from karoptimus.report import html


class Busy(RuntimeError):
    """One thing at a time. Two loads at once would falsify both."""


class NoRoom(RuntimeError):
    """The file and half of it again don't fit."""


class Control:
    def __init__(self, folder: Path | None = None, command: tuple[str, ...] | None = None,
                 models_folder: Path | None = None, new_session: Callable = session.Session,
                 free_card_gb: Callable[[], float | None] | None = None,
                 free_phone_gb: Callable[[], float | None] | None = None,
                 metered: Callable[[], bool | None] = here.metered):
        self._catalog = registry.installed()
        self._part_of = {test["id"]: test["part"] for test in self._catalog["tests"]}
        self.parts = list(dict.fromkeys(self._part_of.values()))
        self.state, self.mail = State({test["id"]: {"name": test["name"], "part": test["part"]}
                                       for test in self._catalog["tests"]}), Mailbox()
        self._folder = folder or default_path().parent / "runs"
        self._command, self._new_session = command, new_session
        self._models_folder, self._free_card_gb = models_folder, free_card_gb or _free_card_gb
        self._free_phone_gb, self._metered = free_phone_gb or _free_phone_gb, metered
        self._job: Job | InnerJob | None = None
        self._out: Path | None = None
        self._talk: session.Session | None = None
        self._karo_model: tuple[str, Path | None] | None = None

    def part_named(self, letters: str) -> str | None:
        """"COOL" is how Pulse says "Cooling"."""
        return next((part for test_id, part in self._part_of.items() if test_id.split("-")[0] == letters), None)

    # ---- Jobs ----

    async def _start(self, working: Working, arguments: list[str], downloads: bool = False) -> None:
        if self.state.working or self.state.asking:
            raise Busy("something is running already")
        working.downloads = downloads
        self.state.working, self.state.message = working, ""
        try:
            await self.unload()         # the run would end Karo anyway. This way it goes politely
            self._job = jobs.start(arguments, self.mail.put, self._command)
        except BaseException:
            self.state.working = None
            raise
        working.number = self._job.number

    def _new_file(self, name: str) -> Path:
        self._folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        self._out = self._folder / f"{name}_{stamp}.zip"
        return self._out

    async def run(self, level: str, part: str | None = None, then_match: bool = False) -> None:
        chosen = next(one for one in LEVELS if one.key == level)
        title = f"{chosen.title}: {part}" if part else chosen.title
        arguments = ["run", "--level", level, "--html", "--bundle", str(self._new_file(level))]
        if part:
            arguments += ["--part", part]
        if self._reference_is_here():
            arguments += ["--download-ref-model"]       # it's here already, so nothing is downloaded
        await self._start(Working("run", title, level=level), arguments)
        self.state.then_match, self.state.screen = then_match, "live"

    async def pulse(self) -> None:
        await self._start(Working("pulse", "Pulse", level="pulse"),
                          ["pulse", "--html", "--bundle", str(self._new_file("pulse"))])

    # ---- Downloads ----

    def before_download(self, name: str) -> str | None:
        """What the person has to agree to first, in a sentence: this line costs money. None: nothing. It raises
        NoRoom if one and a half times the file doesn't fit."""
        size = next(model["size_bytes"] for model in installed_models() if model["id"] == name)
        folder = self._models()
        folder.mkdir(parents=True, exist_ok=True)
        if problem := enough_for(folder, size):
            raise NoRoom(f"{name} isn't fetched: {problem}.")
        if self._metered():
            return (f"You aren't on Wi-Fi. {name} is {size / 1e9:.1f} GB, and this line costs money by the megabyte. "
                    "On Wi-Fi it costs nothing, and a download that broke off goes on there.")
        return None

    async def set_up(self, model: str | None = None, download: bool = False, metered_ok: bool = False) -> None:
        """Four gates for one model: a name from the list, or the person's own file."""
        if not self.state.bundle:
            raise ValueError("a report is needed first")
        which = ["--own", str(self.state.own)] if model is None else ["--model", model]
        self.state.setup = None
        await self._start(Working("setup", f"Try {model or self.state.own.name}"),
                          ["setup", "--report", str(self.state.bundle), *which, *(["--download"] if download else []),
                           *(["--metered-ok"] if metered_ok else [])], downloads=download)

    async def fetch_karo(self, metered_ok: bool = False) -> None:
        name = self.karo_model()[0]
        await self._start(Working("fetch", f"Fetch {name}"),
                          ["fetch", name, *(["--metered-ok"] if metered_ok else [])], downloads=True)

    def cancel(self) -> None:
        if self._job and self.state.working and not self.state.working.cancelling:
            self.state.working.cancelling = True
            self.state.working.said = "Stopping"
            self._job.cancel()

    def left_the_screen(self) -> None:
        """Only phones call this. Android slows down an app that nobody sees, so the speeds of a run would be wrong.
        Then no verdict is better than a wrong one. A download goes on."""
        working = self.state.working
        if working and working.kind in ("run", "pulse") and not working.cancelling:
            working.left = True
            self.cancel()

    def deliver(self) -> bool:
        """Takes the letters and changes the state. True if there was something new."""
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

    def _on_test(self, letter: dict) -> None:
        if working := self._mine(letter):
            working.place, working.of, working.test_id = letter["place"], letter["of"], letter["test_id"]
            working.test, working.part = letter["name"], self._part_of.get(letter["test_id"], "")
            working.asked = ""

    def _on_detector(self, letter: dict) -> None:
        if working := self._mine(letter):
            working.detector = (letter["caught"], letter["of"])

    def _on_telemetry(self, letter: dict) -> None:
        if working := self._mine(letter):
            working.readings = letter["devices"]

    def _on_download(self, letter: dict) -> None:
        if working := self._mine(letter):
            working.download = (letter["at"], letter["size"])

    def _on_piece(self, letter: dict) -> None:
        if self.state.asking and self.state.chat:
            self.state.chat[-1].text += letter["text"]

    def _on_done(self, letter: dict) -> None:
        if not (working := self._mine(letter)):
            return
        state, self.state.working, self._job = self.state, None, None
        if letter["code"] == CANCELLED:
            why = " because KarOptimus left the screen" if working.left else ""
            state.message, state.then_match = f"{working.title} was stopped{why}. Nothing was judged.", False
            if state.screen == "live":
                state.screen = "choose"
        elif letter["result"] is None or "error" in letter["result"]:
            told = (letter["result"] or {}).get("error") or letter["error"] or "It ended without a result."
            state.message, state.then_match = told, False
            if state.screen == "live":
                state.screen = "choose"
        elif working.kind in ("run", "pulse"):
            if working.kind == "pulse":
                state.pulse = letter["result"]
                if not state.opened:        # a report of a real check says more than a Pulse, so it stays open
                    self.open(self._out)
            else:
                self.open(self._out)
                state.screen = "report"
                if state.then_match:
                    state.then_match = False
                    self.find_ai()
        elif working.kind == "setup":
            state.setup = letter["result"]

    # ---- The report ----

    def open(self, path: Path) -> None:
        """Only a bundle that replays is shown. BundleError says why not."""
        if path.stat().st_size > bundle.MAX_BYTES:
            raise bundle.BundleError("larger than 200 MB")
        opened = bundle.replay(path.read_bytes())
        if opened.difference is not None:
            raise bundle.BundleError(f"this bundle doesn't replay: {opened.difference}")
        state = self.state
        state.opened, state.bundle, state.match, state.setup, state.chat = opened, path, None, None, []
        state.only_status = state.only_part = "all"
        state.words, state.egress = "", None
        self._end_talk()

    def export(self, target: Path) -> Path:
        target = target if target.suffix == ".zip" else target.with_name(target.name + ".zip")
        return Path(shutil.copyfile(self.state.bundle, target))

    def page(self) -> Path:
        """The page for people, next to the bundle."""
        opened = self.state.opened
        page = opened.page or html.render(opened.report, opened.telemetry, registry.read_catalog(opened.catalog),
                                          installed_help())
        path = self.state.bundle.with_suffix(".html")
        path.write_bytes(page)
        return path

    async def show_page(self) -> None:
        path = await asyncio.to_thread(self.page)
        await asyncio.to_thread(webbrowser.open, path.resolve().as_uri())

    def next_steps(self) -> tuple[str, dict] | None:
        """The suspect of the verdict, or else the first FAIL or NOTE, with what to do."""
        report = self.state.report
        if not report:
            return None
        codes = {test["id"]: test["help_code"] for test in self._catalog["tests"]}
        suspect = report["verdict"].get("suspect")
        first = next((test["id"] for status in ("FAIL", "NOTE") for test in report["tests"]
                      if test["status"] == status), None)
        code = suspect if suspect in installed_help() else codes.get(first)
        return (code, installed_help()[code]) if code else None

    def show(self, screen: str) -> None:
        """Somebody chose a screen from the menu. The one with the AI needs no second button if a report is open."""
        state = self.state
        state.screen = screen
        if screen == "match" and state.report and not state.match:
            try:
                self.find_ai()
            except (OSError, ValueError) as error:      # such as an own model that is gone
                state.message = str(error)

    def back(self) -> bool:
        """The back key of a phone. True: it may leave the app. Anywhere but on the first screen it leads there, and
        never out of something that is running."""
        state = self.state
        if state.working:
            state.message = f"{state.working.title} is running. Cancel it first, if you want to leave."
            return False
        if state.screen != "choose":
            state.screen = "choose"
            return False
        return True

    def open_latest(self) -> None:
        """The last report of this phone, after Android has ended the app or somebody has left it. It lies in the
        app's own storage, where no file dialog finds it."""
        files = sorted(self._folder.glob("*.zip"), key=lambda path: path.stat().st_mtime, reverse=True)
        for path in files:
            try:
                return self.open(path)
            except (OSError, ValueError):       # one that was cut off. The one before may be whole
                continue

    # ---- Which AI ----

    def find_ai(self) -> None:
        state = self.state
        if not state.report:
            raise ValueError("a report is needed first")
        own = (state.own.name, read_header(state.own).shape) if state.own else None
        try:
            state.match = matcher.match(state.report, installed_models(), own, include_research=state.research)
        except matcher.CannotMatch as told:
            state.match, state.message = None, str(told)
        state.screen = "match"

    def is_here(self, name: str) -> Path | None:
        model = next((model for model in installed_models() if model["id"] == name), None)
        return setup.is_there(self._models(), model) if model else None

    def _models(self) -> Path:
        if self._models_folder is None:
            from karoptimus.adapters.shared import models
            self._models_folder = models.folder()
        return self._models_folder

    def _reference_is_here(self) -> bool:
        return self.is_here("qwen2.5-0.5b-instruct-q4_k_m") is not None

    # ---- Karo ----

    def karo_model(self) -> tuple[str, Path | None]:
        return session.choose(self._free_card_gb(), self.is_here, self._free_phone_gb())

    def known_karo_model(self) -> tuple[str, Path | None]:
        """For drawing. The card is asked once and not three times a second, and again after each job."""
        if self._karo_model is None or (self._karo_model[1] is None and not self.state.working):
            self._karo_model = self.karo_model()
        return self._karo_model

    async def ask(self, question: str) -> None:
        state = self.state
        if state.working or state.asking:
            raise Busy("something is running already")
        if not state.opened:
            raise ValueError("a report is needed first")
        if not question.strip():
            return
        state.asking, state.message = True, ""
        state.chat += [Line("you", question.strip()), Line("karo", "")]
        try:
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

    def _ask(self, question: str):
        if self._talk is None:
            name, path = self.karo_model()
            if path is None:
                raise FileNotFoundError(f"{name} isn't here yet. Fetch it first.")
            self._talk = self._new_session(self.state.opened, path, watch_me=False)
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
        return plain_facts(self.state.report, installed_help()) if self.state.report else []

    def _end_talk(self) -> None:
        if self._talk:
            self._talk.close()
            self._talk = None
            self.state.karo_gb = 0.0

    def close(self) -> None:
        """The window closes. Nothing of us may stay behind on the card."""
        if self._job:
            self._job.cancel()
            self._job.wait(10)
            if self._job and self._job.running:
                self._job.kill()
        self._end_talk()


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
