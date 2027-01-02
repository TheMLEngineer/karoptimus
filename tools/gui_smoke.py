"""Opens the real window, walks through all three spaces like somebody who sees it for the first time, and closes it.

    KAROPTIMUS_STATE=<empty folder> python tools/gui_smoke.py REPORT.zip FOLDER_FOR_PICTURES [--size 390x844] [--real]

It also measures everything that can be pressed, in the way Flutter has laid it out. Less than 48 dp in height or in
width is too little for a finger and counts as an error, and so is anything that sticks out at the side, or a text
that has no room for its words.

With `--real` it also does the work: a quick check that is cancelled and one that ends, a real chat with a model that is
here already, the card empty again afterwards, a picture and a dictation if their models are here, Karo in all three
tones, and a Pulse in offline mode. That takes a few minutes on the card.

With `--get MODEL` it does what a new user does with one card: `Get`, `Cancel` in the middle, `Get` again, `Open`, and
a first real question, picture or recording. The model and its engine are fetched for that, if they aren't here yet. A
model that may run slowly has the button `Download anyway`. With `--remove` it is uninstalled again, with the buttons
that a person sees, and its room on the drive has to come back.

With `--voice FILE` it talks: `Get` on the card of the microphone, a recording that takes this WAV file (16,000 samples
a second, one channel) for the voice of a person, and the words in the message field. No real microphone is opened.

With `--cold` it opens no report and shows what somebody sees after the first start. Give it an empty HOME. It says how
long the first screen took, breaks something on purpose, and looks whether the calm card comes up.

It needs a desktop, so it isn't part of the tests. Exit code 0 means that every face was drawn, that no handler failed,
and that the window's program has ended.
"""

import argparse
import asyncio
import math
import os
import shutil
import sys
import threading
import time
import traceback
import wave
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path

import flet as ft

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from karoptimus.contracts import ocptv_codec  # noqa: E402
from karoptimus.contracts.types import Measurement, Provenance, Verdict  # noqa: E402
from karoptimus.engine import bundle, diagnostics, glance  # noqa: E402
from karoptimus.karo.teacher import LESSONS  # noqa: E402
from karoptimus.runtime import fleet  # noqa: E402
from karoptimus.runtime.store import LOCAL  # noqa: E402
from karoptimus.runtimes import dictation  # noqa: E402
from karoptimus.shells.app import asking, karo_view, settings, studio, talk  # noqa: E402
from karoptimus.shells.app.control import Control  # noqa: E402
from karoptimus.shells.app.main import App, configure_page  # noqa: E402
from karoptimus.shells.app.state import MODELS, THREAD, Working  # noqa: E402
from karoptimus.shells.app.theme import TOUCH  # noqa: E402
from karoptimus.shells.app.thread import Device  # noqa: E402

PRESSED = (ft.FilledButton, ft.OutlinedButton, ft.TextButton, ft.IconButton, ft.Switch, ft.Dropdown, ft.TextField,
           ft.ListTile)
BEGUN = time.time()
FIRST_SCREEN_S = 2.0
SMALL = "qwen2.5-0.5b-instruct-q4_k_m"
PAINTER, WRITER = "z-image-turbo-q4_0", "whisper-large-v3-turbo-q5_0"
failed: list[str] = []
ended: list[bool] = []
parser = argparse.ArgumentParser()
parser.add_argument("report", type=Path)
parser.add_argument("folder", type=Path)
parser.add_argument("--size", default="1200x800")
parser.add_argument("--real", action="store_true")
parser.add_argument("--cold", action="store_true")
parser.add_argument("--resize", action="store_true", help="only drag the open window through all sizes and back")
parser.add_argument("--sharp", action="store_true", help="pictures with twice as many points, for the website")
parser.add_argument("--recording", type=Path, help="for the dictation")
parser.add_argument("--get", action="append", default=[], help="a model to fetch, open and use")
parser.add_argument("--remove", action="store_true", help="uninstall it again after that")
parser.add_argument("--voice", type=Path, help="a WAV file that is spoken into the message field")
parser.add_argument("--read", type=Path, help="a folder for a model that finds texts")
parser.add_argument("--photo", type=Path, help="for a model that sees")
parser.add_argument("--chat", default="qwen3-14b-q4_k_m", help="the model to talk with, if it's here")
asked = parser.parse_args()


def inside(control: object) -> Iterator[ft.Control]:
    """This control and everything visible in it."""
    if isinstance(control, list | tuple):
        for one in control:
            yield from inside(one)
    elif isinstance(control, ft.Control) and control.visible:
        yield control
        for field in ("content", "controls", "leading", "trailing", "title", "actions"):
            yield from inside(getattr(control, field, None))


def is_pressed(control: ft.Control) -> bool:
    return isinstance(control, PRESSED) or (isinstance(control, ft.Container) and control.on_click is not None)


class Voice:
    """Somebody who speaks, for the pictures. It has everything of a recording that the window looks at."""
    error, ended, hears, seconds = None, False, True, 7.4
    levels = tuple(0.003 + 0.16 * abs(math.sin(place * 0.71) * math.sin(place * 0.19)) ** 1.4 for place in range(64))

    def __init__(self, *_: object):
        self.may_end = threading.Event()

    def begin(self) -> None:
        pass

    def finish(self) -> str:
        self.may_end.wait(20)
        return "What should I cook tonight with rice, two eggs and some spinach?"

    def cancel(self) -> None:
        self.may_end.set()


def spoken(hear: Callable[[bytes], None], go_on: Callable[[], bool]) -> None:
    """The file as a microphone would deliver it, and as fast."""
    with wave.open(str(asked.voice)) as file:
        while go_on() and (piece := file.readframes(800)):
            hear(piece)
            time.sleep(0.05)
    while go_on():
        hear(bytes(1600))
        time.sleep(0.05)


DRAGGED = [(390, 844), (768, 1024), (1200, 800), (1920, 1080), (1200, 800), (390, 844)]


class Walk:
    def __init__(self, page: ft.Page):
        self.page, self.folder = page, asked.folder
        # The given report counts as one of this machine, whoever measured it.
        whose = None if asked.cold else bundle.replay(asked.report.read_bytes()).report["machine"]["id"]
        self.app = App(page, Control(machine_id=whose))
        self.app.sets_up = False            # nothing is fetched here
        self.state, self.control = self.app.control.state, self.app.control
        self.opened: list[str] = []         # nothing here opens a real browser or writes into real downloads
        self.app.reveal = lambda file, system: self.opened.append(file.name)
        self.app.browse = self.note
        self.app.downloads = self.no_downloads

    async def note(self, address: str) -> None:
        self.opened.append(address)

    async def no_downloads(self) -> None:
        return None

    # ---- Looking ----

    async def measure(self, name: str, root: ft.Control | None = None) -> None:
        sizes: dict[int, tuple[ft.Control, float, float]] = {}
        texts: dict[int, tuple[str, float]] = {}
        for control in inside(root or [self.app.body, self.app.side, self.app.bottom]):
            if isinstance(control, ft.Text) and len(control.value or "") > 8 and control.on_size_change is None:
                control.on_size_change = lambda event, control=control: texts.update(
                    {id(control): (control.value, event.width)})
            if is_pressed(control) and control.on_size_change is None:
                control.on_size_change = lambda event, control=control: sizes.update(
                    {id(control): (control, event.width, event.height)})
        self.page.update()
        await asyncio.sleep(0.8)
        for told, width in texts.values():      # a name that has to break after every third letter
            if width < 64:
                failed.append(f"{name}: {told!r} has only {width:.0f} dp for its words")
        for control, width, height in sizes.values():
            if min(width, height) < TOUCH - 0.5 or width > self.page.width:
                told = getattr(control, "content", None) or getattr(control, "tooltip", None)
                failed.append(f"{name}: a {type(control).__name__} is {width:.0f} x {height:.0f} dp ({told})"[:200])
        print(f"{name}: {len(sizes)} new things to press, the lowest is "
              f"{min((height for _, _, height in sizes.values()), default=0):.0f} dp high", flush=True)

    async def picture(self, name: str, wait: float = 0.9) -> None:
        await asyncio.sleep(wait)
        data = await self.page.take_screenshot(pixel_ratio=2 if asked.sharp else 1)
        (self.folder / f"{name}.png").write_bytes(data)
        if self.app.trouble_told.visible:
            failed.append(f"{name}: {self.state.trouble}")
            self.app.go_on()

    async def look(self, name: str, root: ft.Control | None = None) -> None:
        self.app.sync()
        await self.measure(name, root)
        await self.picture(name)

    async def further(self, name: str, scroll: ft.Column, step: int = 640, most: int = 4) -> None:
        """The part of a face below the edge of the window."""
        for number in range(1, most + 1):
            await scroll.scroll_to(offset=step * number, duration=0)
            await self.picture(f"{name}_{number + 1}", 0.5)
        await scroll.scroll_to(offset=0, duration=0)

    async def sheet(self, name: str, open_it) -> None:
        open_it()
        await asyncio.sleep(0.3)
        await self.look(name, self.app.sheet)
        self.app.close_sheet()
        await asyncio.sleep(0.4)

    async def until(self, done, seconds: float, what: str) -> None:
        end = time.monotonic() + seconds
        while not done():
            if time.monotonic() > end:
                raise TimeoutError(f"{what} took longer than {seconds:g} s")
            await asyncio.sleep(0.1)

    # ---- A machine that has never seen KarOptimus ----

    async def cold(self) -> None:
        state, app = self.state, self.app
        if not state.first_time or state.message or state.trouble:
            failed.append(f"the first screen doesn't welcome anybody: {state.message} {state.trouble}")
        await self.look("cold_health")
        await self.sheet("cold_more", app.more_checks)
        app.go("studio")
        await self.look("cold_studio")
        state.studio = MODELS
        await self.look("cold_models")
        app.go("karo")
        await self.look("cold_karo")
        await self.sheet("cold_settings", app.settings)

        async def broken() -> None:
            raise KeyError("/home/you/secret.txt")
        app.go("health")
        await app.do(broken)
        await asyncio.sleep(0.5)
        (self.folder / "cold_error.png").write_bytes(await self.page.take_screenshot(pixel_ratio=1))
        if not app.trouble_told.visible or "secret" in state.trouble or "KeyError" not in state.trouble:
            failed.append(f"the card for errors: {state.trouble}")
        app.go_on()
        if app.trouble_told.visible or state.space != "health":
            failed.append("no way back from the card for errors")

    # ---- With a report ----

    async def warm(self) -> None:
        app, state, control = self.app, self.state, self.control
        await self.until(lambda: state.mine, 20, "the last report")
        await self.look("health")
        await self.sheet("more", app.more_checks)
        await self.sheet("parts", lambda: app.show_sheet(settings.part_list(app)))
        control._heavy_write_gb = lambda: 41.5
        await app.run_part("SSD")
        await self.look("heavy_write", app.sheet)
        app.close_sheet()
        await asyncio.sleep(0.4)
        state.working = Working("run", "Quick Check", level="l1", place=5, of=14, test_id="VRAM-04",
                                machine=state.report["machine"],
                                readings={"cpu": {"temp_c": 74.0}, "gpu0": {"temp_c": 63.0}, "ssd0": {"temp_c": 47.0}},
                                measured=glance.measured(state.report["machine"], "RAM-04", {"measured_gb_s": 62.0}))
        await self.look("live")
        state.working = None
        control.show_mine()
        await self.look("result")
        await self.further("result", app.faces["result"].root)
        await self.by_hand()
        if found := control.to_do():
            await self.sheet("advice", lambda: app.advice(*found[0]))
        await self.sheet("proof", app.proof)
        app.go("studio")
        await self.look("studio")
        await self.offers()
        state.studio = MODELS
        await self.look("models")
        await self.further("models", app.faces["studio"].faces[MODELS].root, most=3)
        for card in app.faces["studio"].faces[MODELS].cards:
            told = [getattr(one, "content", None) for one in inside(card.action)]
            wanted = ("Open", "Uninstall") if control.library.is_ready(card.action.name) else \
                ("Resume",) if control.library.begun(card.action.name) else ("Download anyway",) if card.data.slow \
                else ("Get",)
            if not set(wanted) <= set(told):
                failed.append(f"{card.action.name}: {told} instead of {wanted}")
        for kind in ("image", "unfiltered"):
            await app.faces["studio"].faces[MODELS].choose(kind)
            await self.look(f"studio_{kind}")
        control.set_unfiltered(False)
        state.kind = "all"
        if found := control.library.installed():
            await app.uninstall(found[0].name)
            await self.look("uninstall", app.sheet)
            app.close_sheet()
            await asyncio.sleep(0.4)
        for name in (asked.chat, PAINTER, WRITER):
            if control.library.is_ready(name):
                control.open_model(name)
                await self.look(f"open_{control.library.entries[name].get('kind', 'chat')}")
            if name == asked.chat and control.library.is_ready(name):
                await self.microphone(app.faces["studio"].view)
        control.choose("")
        state.studio = THREAD
        await self.servers()
        app.go("karo")
        await self.look("karo")
        for key in LESSONS:
            state.chat.clear()
            control.teach(key)
            if key == "quiz":
                state.chat[-1].chosen.update({0: 0, 1: 1, 2: 2})
            app.sync()
            await app.faces["karo"].to_the_end()
            await self.look(f"lesson_{key}")
        state.chat.clear()
        await self.sheet("settings", app.settings)
        app.control.state.language = "hi"           # with everything that this row can ever show
        app.control.talk.hindi = True

        def voice_open() -> None:
            app.settings()
            app.settings_open.voice.fold.expanded = True
        await self.sheet("voice", voice_open)
        app.control.state.language, app.control.talk.hindi = "auto", False
        for module in (studio, karo_view):           # as on a machine without the AI engine
            module.engine_is_here = lambda: False
        app.go("karo")
        await self.look("karo_no_engine")
        for module in (studio, karo_view):
            module.engine_is_here = lambda: True
        control.is_here = lambda _: None        # as in the finished app before Karo's first download
        control._karo_model = None
        await self.look("karo_no_model")
        del control.is_here
        control._karo_model = None
        control.set_light(True)
        app.go("health")
        control.show_mine()
        await self.look("light_result")
        control.set_light(False)

    async def servers(self) -> None:
        """A made-up fleet behind the switch at the top. Seven servers, four of them with something to say."""
        def said(number: float, verdict: Verdict = Verdict.PASS) -> Measurement:
            return Measurement("VRAM-04", "memory", "Memory speed", number, "GB/s", verdict, Provenance.EMPIRICAL_SOAK,
                               "wgpu")

        async def played(command: list[str], _: float) -> tuple[int, bytes, str]:
            host = command[command.index("--") + 1]
            if host == "gpu-06":
                return 255, b"", "No route to host"
            found = {"gpu-02": said(2310.0), "gpu-05": said(0.0, Verdict.FAIL)}.get(host, said(3010.0))
            return 0, ocptv_codec.write([found], machine_id=host, version="2.0.0", command="played", platform=(
                fleet.KIND + "played",), timestamp="2026-12-31T00:00:00Z"), ""
        control, app = self.control, self.app
        text = 'fleet_id = "example"\n' + "".join(f'[[racks]]\nid = "r{rack}"\n' + "".join(
            f'[[racks.nodes]]\nssh_host = "gpu-0{node}"\n' for node in nodes) for rack, nodes in (
                (1, (1, 2, 3, 4)), (2, (5, 6, 7))))
        await fleet.check(fleet.read_inventory(text), control.store, control.store.path.parent, "", runner=played)
        app.go("health")
        control.set_scope("example")
        await self.look("fleet")
        await self.further("fleet", app.faces["fleet"].root, most=2)
        control.set_scope(LOCAL)

    async def offers(self) -> None:
        """What the page answers when the model for a wish isn't here, on this machine and on a small phone."""
        control, thread, ready = self.control, self.control.thread, self.control.library.is_ready
        control.library.is_ready = lambda name: False
        try:
            await control.send("Create an image of a lighthouse on a cliff at sunset")
            control._device = Device(4, 0)
            found, control.state.match = control.state.match, None
            await control.send("Create a 4-second video of a paper boat")
            control.state.match, control._device = found, None
            await self.look("studio_offers")
        finally:
            control.library.is_ready = ready
        told = [bool(turn.offer.name) for turn in thread.turns if turn.offer]
        if told != [True, False] or control.library.queue:
            failed.append(f"the offers are wrong: {told} {control.library.queue}")
        control.new_chat()

    async def microphone(self, view: studio.StudioView) -> None:
        """Every state of the button: the card before the first use, somebody who speaks, and the words."""
        speech = self.control.talk
        await asyncio.to_thread(speech.look)
        if not speech.possible:
            failed.append("no button for the microphone")
            return
        if not speech.ready:
            await self.press(view.mic.button, talk.TITLE)
            await self.look("mic_first")
            await self.press(view.mic.card, "Not now")
        make, ready, self.control.library.is_ready = speech._make, self.control.library.is_ready, lambda name: True
        speech._make = Voice
        try:
            view.words.value = "I am hungry."
            speaking = asyncio.ensure_future(self.app.do(view.mic.tap))
            await self.until(lambda: speech.phase == talk.LISTENING, 5, "the microphone")
            await self.look("mic_listening")
            await view.mic.done()
            await self.until(lambda: speech.phase == talk.WRITING, 5, "writing down")
            await self.look("mic_writing")
            speech._recording.may_end.set()
            await speaking
            await self.look("mic_words")
        finally:
            speech._make, self.control.library.is_ready = make, ready
        if view.words.value != "I am hungry. What should I cook tonight with rice, two eggs and some spinach?":
            failed.append(f"the words are wrong: {view.words.value!r}")
        view.words.value = ""

    async def speak(self) -> None:
        """The same with the real engine and the real model, from `Get` on. Only the voice comes out of a file."""
        app, control, speech = self.app, self.control, self.control.talk
        speech._make = partial(dictation.Recording, record=spoken)
        control.open_model(asked.chat if control.library.is_ready(asked.chat) else SMALL)
        app.sync()
        view = app.faces["studio"].view
        if not speech.ready:
            await self.press(view.mic.button, talk.TITLE)
            await self.press(view.mic.card, "Get")
            await self.until(lambda: (one := control.library.getting(speech.model)) and one.at > 0, 60, "first bytes")
            await self.look("voice_getting")
            await self.until(lambda: speech.ready, 600, "the voice model")
            await self.look("voice_ready")
        speaking = asyncio.ensure_future(app.do(view.mic.tap))
        await self.until(lambda: speech.phase == talk.LISTENING, 20, "the microphone")
        with wave.open(str(asked.voice)) as file:
            await asyncio.sleep(file.getnframes() / file.getframerate() / 2)
            await self.picture("voice_speaking", 0)
            await asyncio.sleep(file.getnframes() / file.getframerate() / 2)
        begun = time.monotonic()
        await view.mic.done()
        await speaking
        print(f"{speech.model} wrote after {time.monotonic() - begun:.1f} s: {view.words.value!r} {self.state.message}",
              flush=True)
        await self.picture("voice_words")
        if len((view.words.value or "").split()) < 5 or speech.phase:
            failed.append(f"no words from the voice: {view.words.value!r} {self.state.message}")
        speaking = asyncio.ensure_future(app.do(view.mic.tap))
        await self.until(lambda: speech.phase == talk.LISTENING, 20, "the second time")
        app.go("health")                        # nobody sees the field any more, so nobody listens
        await speaking
        if speech.phase or self.state.message:
            failed.append(f"the microphone stayed open: {speech.phase} {self.state.message}")
        view.words.value = ""

    async def by_hand(self) -> None:
        """The card below a result: one tap makes a file and shows a page, and a tap on the cross ends it for good."""
        app, control, face = self.app, self.control, self.app.faces["result"]
        if not control.may_ask or not face.calibration.visible:
            failed.append("no card about sharing below a result without a FAIL")
            return
        await face.root.scroll_to(scroll_key="calibration", duration=0)
        await self.picture("calibration")
        await app.do(app.share_by_hand)
        await self.picture("calibration_shared")
        await app.do(app.star)
        if self.opened != [asking.FILE, diagnostics.SHARE_HARDWARE, diagnostics.REPOSITORY]:
            failed.append(f"sharing by hand opened {self.opened}")
        await face.calibration.close()
        app.sync()
        if face.calibration.visible or control.may_ask:
            failed.append("the card about sharing came back")
        await face.root.scroll_to(offset=0, duration=0)

    # ---- Real work ----

    async def real(self) -> None:
        app, state, control = self.app, self.state, self.control
        await app.do(control.run, "l1")
        await self.until(lambda: state.working and state.working.place >= 4 and state.working.readings, 90, "a check")
        await self.picture("real_live")
        begun = time.monotonic()
        control.cancel()
        await self.until(lambda: not state.working, 60, "cancelling")
        print(f"cancelled after {time.monotonic() - begun:.1f} s: {state.message}", flush=True)
        state.message = ""
        await app.do(control.run, "l1")
        await self.until(lambda: not state.working, 300, "a whole check")
        print(f"a whole check: {state.report['verdict']['line']} Face: {state.view}", flush=True)
        await self.picture("real_result")
        name = asked.chat if control.library.is_ready(asked.chat) else SMALL
        if control.library.is_ready(name):
            await self.talk(name)
        control.choose("")
        if control.library.is_ready(PAINTER):
            app.go("studio")
            view = app.faces["studio"].view
            view.words.value = "Create an image of a lighthouse on a cliff at sunset, in warm light"
            asking = asyncio.ensure_future(app.do(view.ask))
            await self.until(lambda: control.desk.busy and control.desk.busy.share, 120, "the first step")
            await self.picture("real_picture_growing", 0.2)
            await asking
            await self.worked("real_picture", control.thread.tab)
        if asked.recording and control.library.is_ready(WRITER):
            tab = control.open_model(WRITER)
            await control.desk.listen(tab, asked.recording)
            await self.worked("real_dictation", tab)
        app.go("karo")
        questions = {"english": "Can I trust this machine with an AI?", "hinglish": "Mera laptop kaisa hai?"}
        for name, question in questions.items() if control.karo_model()[1] else ():
            await app.do(control.ask, question)
            await app.faces["karo"].to_the_end()
            print(f"Karo, {name}: {state.chat[-1].text}\n{state.egress} {state.karo_gb:.1f} GB", flush=True)
            await self.picture(f"real_karo_{name}")
            if not state.karo_gb or state.egress["status"] != "OK":
                failed.append(f"Karo's proof isn't right after the question in {name}")
        await app.do(control.unload)
        if state.karo_gb:
            failed.append("Karo still holds memory of the card")
        control.set_offline(True)
        await app.do(control.pulse)
        await self.until(lambda: not state.working, 90, "a Pulse")
        await self.picture("real_pulse")
        control.set_offline(False)

    async def press(self, action: ft.Control, label: str) -> None:
        """The button of a card or a sheet as it stands there, found by its word."""
        self.app.sync()
        button = next((one for one in inside(action) if getattr(one, "on_click", None) and label in (
            getattr(one, "content", None), getattr(one, "tooltip", None))), None)
        if button is None:
            raise LookupError(f"no button {label!r} on {getattr(action, 'name', 'the sheet')}")
        await button.on_click(None)
        self.app.sync()

    def card(self, name: str) -> ft.Control:
        """The card of a model as it is drawn now. A new one takes its place when the free memory has changed."""
        self.app.sync()
        return next(one for one in self.app.faces["studio"].faces[MODELS].cards if one.action.name == name)

    async def get_and_open(self, name: str) -> None:
        """One card from `Get` to the first answer, only with the buttons that a person sees."""
        app, state, library = self.app, self.state, self.control.library
        app.go("studio")
        state.kind = library.entries[name].get("kind") or library.entries[name]["kinds"][0]
        app.sync()
        short = name.split("-")[0].split(".")[0]
        card = self.card(name)
        begun, get = time.monotonic(), "Download anyway" if card.data.slow else "Get"
        if not library.is_ready(name):
            print(f"{name}: {get}, {card.data.pace}, {card.data.why_slow or 'fits'}", flush=True)
            await self.press(self.card(name).action, "Resume" if library.begun(name) else get)
            await self.until(lambda: (one := library.getting(name)) and one.at > 0, 60, "the first bytes")
            await self.look(f"get_{short}")
            if library.getting(name):               # a small one may be here already
                await self.press(self.card(name).action, "Cancel")
                await self.until(lambda: not library.queue, 30, "cancelling the download")
                await self.picture(f"get_{short}_cancelled")
                await self.press(self.card(name).action, "Resume" if library.begun(name) else get)
            await self.until(lambda: not library.queue, 3600, "the download")
            print(f"{name}: here after {time.monotonic() - begun:.0f} s. {state.message}", flush=True)
            state.message = ""
        await self.look(f"get_{short}_ready")
        await self.press(self.card(name).action, "Open")
        tab = next((one for one in self.control.desk.tabs if one.name == name), None)
        if tab is None or name not in (state.studio, self.control.thread.pinned):
            raise LookupError(f"{name} didn't open")
        await self.look(f"get_{short}_open")
        if tab.modality in ("image", "video"):
            await self.control.desk.draw(tab, "A red fox in fresh snow, morning light, photo")
        elif tab.modality == "audio":
            await self.control.desk.listen(tab, asked.recording)
        elif tab.modality == "embed":
            await self.control.desk.read(tab, [asked.read])
            await self.control.desk.find(tab, "How does it find a flipped bit in the graphics memory?")
            print("\n".join(f"{hit.file.name}: {hit.text[:90]!r}" for hit in tab.room.hits))
        else:
            tab.photos = [str(asked.photo)] if tab.modality == "vision" else []
            app.sync()
            await self.picture(f"get_{short}_asking")
            await self.control.desk.ask(tab, "What is in this photo? Answer in two sentences." if tab.photos else
                                        "Say hello in one sentence.")
            print(f"{tab.title}: {tab.room.turns[-1].tok_s} tok/s, {tab.held_gb} GB\n{tab.room.turns[-1].text}")
        await self.worked(f"get_{short}_worked", tab)
        if asked.remove:
            await self.remove(name, get)

    async def remove(self, name: str, get: str) -> None:
        state, library = self.state, self.control.library
        state.studio = MODELS
        self.app.sync()
        before = shutil.disk_usage(Path.home()).free
        await self.press(self.card(name).action, "Uninstall")
        await self.until(lambda: self.app.sheet, 10, "the question before")
        await self.picture("removing")
        await self.press(self.app.sheet, "Uninstall")
        await self.until(lambda: not library.is_ready(name) and not state.message == "", 60, "the uninstall")
        gave_gb = (shutil.disk_usage(Path.home()).free - before) / 1e9
        print(f"{name}: {state.message} The drive has {gave_gb:.1f} GB more.", flush=True)
        state.message = ""
        self.app.sync()
        await self.picture("removed")
        if get not in [getattr(one, "content", None) for one in inside(self.card(name).action)] or any(
                tab.name == name for tab in self.control.desk.tabs):
            failed.append(f"{name} is still there after its uninstall")

    async def talk(self, name: str) -> None:
        tab = self.control.open_model(name)
        self.app.sync()
        view = self.app.faces["studio"].view
        view.words.value = ("Write a short Python function that says whether a year is a leap year. Explain it in one "
                            "sentence.")
        asking = asyncio.ensure_future(self.app.do(view.ask))
        await self.until(lambda: tab.room.turns and len(tab.room.turns[-1].text) > 40, 120, "the first words")
        await self.picture("real_chat_writing", 0.2)
        await asking
        print(f"{tab.title}: {tab.room.turns[-1].tok_s} tok/s, {tab.held_gb} GB\n{tab.room.turns[-1].text}",
              flush=True)
        await self.worked("real_chat", tab)

    async def worked(self, name: str, tab) -> None:
        self.app.sync()
        await self.picture(name)
        if tab.error or not tab.egress or tab.egress["status"] != "OK" or tab.egress["external_connections"]:
            failed.append(f"{name}: {tab.error} {tab.egress}")
        await self.control.desk.free(tab)
        print(f"{name}: {tab.egress}, {tab.held_gb} GB after it was freed", flush=True)
        if tab.held_gb:
            failed.append(f"{name}: the card still counts {tab.held_gb} GB")
        self.app.sync()

    async def resized(self) -> None:
        """Every space stays open while the window grows from a phone to a large screen and shrinks again."""
        self.control.open(asked.report)
        for space in ("health", "studio", "karo"):
            self.app.go(space)
            if space == "karo" and not self.state.chat:
                await self.app.do(self.app.faces["karo"].teach, "map")
            for number, (width, height) in enumerate(DRAGGED):
                for _ in range(20):
                    self.page.window.width, self.page.window.height = width, height
                    self.page.update()
                    await asyncio.sleep(0.4)
                    if abs((self.page.width or 0) - width) < 4:
                        break
                else:
                    failed.append(f"the window stayed at {self.page.width} instead of {width}")
                root = self.app.faces["result" if space == "health" else space].root
                await self.look(f"resize_{space}_{number}_{width}", root)

    async def walk(self, page_came: float) -> None:
        try:
            if asked.cold:
                await self.page.take_screenshot(pixel_ratio=1)
                took = time.time() - page_came
                print(f"the first screen stood {took:.2f} s after the window opened, {time.time() - BEGUN:.2f} s "
                      "after the start of the program", flush=True)
                if took > FIRST_SCREEN_S:
                    failed.append(f"the first screen took {took:.1f} s")
            for _ in range(20):         # the window may still be growing or shrinking to the size that was asked for
                if abs((self.page.width or 0) - int(asked.size.split("x")[0])) < 40:
                    break
                self.page.window.width, self.page.window.height = map(int, asked.size.split("x"))
                self.page.update()
                await asyncio.sleep(0.5)
            print(f"begins at {self.page.width} x {self.page.height}, the spaces: {self.app.form}", flush=True)
            for name in asked.get:
                await self.until(lambda: self.state.mine, 20, "the last report")
                await self.get_and_open(name)
            if not asked.get:
                await (self.cold() if asked.cold else self.resized() if asked.resize else self.warm())
            if asked.voice:
                await self.speak()
            if asked.real:
                await self.real()
            if self.state.message:
                failed.append(self.state.message)
            ended.append(True)
        except Exception:
            failed.append(traceback.format_exc())
        finally:
            self.app.close()
            await self.page.window.destroy()


def wrong(event: ft.ControlEvent) -> None:
    """Said at once, so that the log tells between which two pictures it happened, and counted once."""
    if (told := str(event.data)) not in failed:
        print(f"WRONG: {told}", flush=True)
        failed.append(told)


def main(page: ft.Page) -> None:
    page.enable_screenshots = True
    page.on_error = wrong
    page_came = time.time()
    walk = Walk(page)
    walk.app.show()
    page.run_task(walk.walk, page_came)


def before(page: ft.Page) -> None:
    configure_page(page)
    page.window.min_width = page.window.min_height = None
    page.window.width, page.window.height = map(int, asked.size.split("x"))


if __name__ == "__main__":
    asked.folder.mkdir(parents=True, exist_ok=True)
    if not asked.cold:
        place = os.environ.get("KAROPTIMUS_STATE")
        if not place:
            sys.exit("Set KAROPTIMUS_STATE to an empty folder, or this walk would count as yours")
        (Path(place) / "runs").mkdir(parents=True, exist_ok=True)
        shutil.copy(asked.report, Path(place) / "runs" / "l1_smoke.zip")
    ft.run(main, before_main=before, no_cdn=True)
    if not ended:
        failed.append("The walk didn't get to its end")
    print("\n".join(failed) or "ALL FACES DRAWN")
    sys.exit(bool(failed))
