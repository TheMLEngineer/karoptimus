"""AI Studio: which models fit, one button that brings one, and a workspace of its own for each open one."""

from __future__ import annotations

import asyncio
import contextlib
import time
from pathlib import Path
from typing import TYPE_CHECKING

import flet as ft

from app_flet import look, workspace
from app_flet.asking import ANSWERED
from app_flet.calibration import Calibration
from app_flet.library import FILTERS, MOST, UNFILTERED, Offered, told_size
from app_flet.microphone import Microphone
from app_flet.space import ON_PHONE, Face, Shield, missing_engine
from app_flet.state import ALL, DEVICE, DISCOVER, KIND, MINE, on_this
from karoptimus.engine import kinds, spill
from karoptimus.engine.diagnostics import engine_is_here
from karoptimus.runtimes import recipes, session, texts
from karoptimus.runtimes.worker import hears

if TYPE_CHECKING:
    from app_flet.main import App

ASIDE = 860         # from this width on the pictures stand beside their settings
TRY = {
    "chat": ("Explain how a heat pump works, in simple words", "Write a warm birthday message for a colleague",
             "Plan a relaxed weekend in five steps"),
    "code": ("Write a Python script that renames photos by their date", "Explain what a hash table is, with an example",
             "Find the bug: for i in range(1, len(a)): print(a[i + 1])"),
    "reasoning": ("A bat and a ball cost 1.10. The bat costs 1 more than the ball. What does the ball cost?",
                  "Compare renting and buying a home, step by step"),
    "vision": ("What is in this photo?", "Read the text in this photo"),
    "image": ("A lighthouse on a cliff at sunset, warm light, film photo", "A cozy reading corner with plants, soft "
              "morning light"),
    "video": ("A paper boat drifting on a calm lake at sunrise",)}


def accents(kind: str) -> tuple[str, ...]:
    return kinds.BY_KEY[kind].accents


class Action(ft.Container):
    """What can be done with a model: Get, then a ring that fills, then Open, and Uninstall beside it. All buttons are
    there from the start and only the right ones are shown. Flutter loses track of a row whose buttons are exchanged.
    """

    def __init__(self, app: App, name: str, slow: bool = False, both: bool = True):
        """`slow`: the person has read that it may run slowly here. `both` False: only the one blue button."""
        super().__init__()
        self.app, self.name, self._both, self._mode = app, name, both, ""
        self.ring = ft.ProgressRing(width=26, height=26, stroke_width=3.5, color=look.ACCENT, bgcolor=look.RAISED_2,
                                    stroke_cap=ft.StrokeCap.ROUND, semantics_label="Download")
        self.told = look.soft("", 13)

        def away(told: str) -> ft.Control:
            return look.link(told, app.does(app.uninstall, name), color=look.SOFT, height=look.TOUCH)
        get = app.does(self.get)
        self._shown: dict[str, tuple[ft.Control, ...]] = {
            "getting": (self.ring, self.told, look.link("Cancel", app.does(self.cancel), height=look.TOUCH)),
            "open": (away("Uninstall"), look.primary("Open", app.does(self.open), height=look.TOUCH)),
            "go on": (away("Remove"), look.quiet("Resume", get, height=look.TOUCH)),
            "get": (look.quiet("Download anyway", get, height=look.TOUCH) if slow else
                    look.primary("Get", get, height=look.TOUCH),)}
        self.content = ft.Row([one for few in self._shown.values() for one in few], spacing=6, tight=True)
        self.sync()

    def sync(self) -> None:
        library = self.app.control.library
        order = library.getting(self.name)
        mode = ("getting" if order else "open" if library.is_ready(self.name) else
                "go on" if library.begun(self.name) else "get")
        if order:
            self.ring.value = order.share if order.now else None
            self.told.value = ("Paused during the check" if library.paused else f"{order.share:.0%}" if order.now else
                               "Waiting")
        if mode == self._mode:
            return
        self._mode = mode
        for key, few in self._shown.items():
            for one in few:
                one.visible = key == mode
        if not self._both and mode in ("open", "go on"):
            self._shown[mode][0].visible = False

    async def get(self) -> None:
        await self.app.get(self.name)

    async def cancel(self) -> None:
        self.app.control.cancel_get(self.name)

    async def open(self) -> None:
        self.app.control.open_model(self.name)


class ModelCard(ft.Container):
    """`strip`: one of the three below a report, with one button only."""

    def __init__(self, app: App, one: Offered, strip: bool = False, **more):
        action = Action(app, one.name, one.slow, not strip)
        fits = one.wants_gb <= one.free_gb
        free = f"{'about ' if one.about else ''}{one.free_gb:.1f} GB free"
        taken = one.needs_gb / one.free_gb if one.free_gb else 1.0
        top = ft.Row([look.glyph(one.kind, accents(one.kind)),
                      ft.Column([look.head(one.title), look.soft(one.best_for)], spacing=2, expand=True,
                                tight=True)], spacing=12, vertical_alignment=ft.CrossAxisAlignment.START)
        pills = [look.badge(spill.BADGE, look.WARM, ft.Icons.HOURGLASS_EMPTY) if one.slow else
                 look.badge(one.pace, look.INK, ft.Icons.BOLT)]
        if one.unfiltered:
            pills.append(look.badge("Unfiltered", look.WARM, ft.Icons.LOCAL_FIRE_DEPARTMENT, kinds.UNFILTERED_TOLD))
        honest = [look.head(" · ".join(part for part in (one.pace, one.why_slow) if part), 13)] if one.slow else []
        super().__init__(ft.Column([ft.Column([
            top, ft.Row(pills, wrap=True, spacing=8, run_spacing=6), *honest,
            look.meter(taken, f"Uses {one.needs_gb:.1f} of {free}" if fits else
                       f"Needs {one.wants_gb:.1f} GB · {free}",
                       look.WARM if one.slow else look.ACCENT)], spacing=14, tight=True),
            ft.Column([look.soft(f"{one.size_gb:.1f} GB · {one.licence}", 12),
                       ft.Row([action], alignment=ft.MainAxisAlignment.END)], spacing=6, tight=True)],
            spacing=14, alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            bgcolor=look.RAISED, border_radius=look.RADIUS, padding=20, **more)
        self.action = action
        self.sync()

    def sync(self) -> None:
        self.action.sync()


class Discover(Face):
    name = DISCOVER

    def build(self) -> list[ft.Control]:
        self.engine = missing_engine(self.app)
        self.first = look.card(
            look.head("First a Quick Check"),
            look.body(f"It measures this {DEVICE} once, in about 3 minutes. Then you see which models fit and how fast "
                      "they are."),
            ft.Row([look.primary("Run Quick Check", self.does(self.check), height=look.TOUCH)]), spacing=14)
        self.blocked = look.card(look.head("No model is offered right now"), look.body(""))
        self.pills = look.Segments([*FILTERS.items(), (UNFILTERED, "Unfiltered")], ALL,
                                   lambda key: self.app.run(self.choose, key), scroll=True, side=11)
        self.care = look.soft(kinds.UNFILTERED_CARE)
        self.grid = look.Grid()
        self.every = look.quiet("", self.does(self.show_all), height=look.TOUCH)
        self.none = look.soft("", 15)
        self.fit_head = look.head(f"Recommended for your {DEVICE}", look.SECTION)
        self.slow_head = ft.Column([look.head(spill.SECTION.format(DEVICE), look.SECTION), look.soft(spill.NOTE, 14)],
                                   spacing=4, tight=True)
        self.slow = look.Grid()
        self.cards: list[ModelCard] = []
        self._drawn: tuple | None = None
        self._match: object = None
        return [self.engine, self.first, self.blocked, self.pills, self.care, self.fit_head, self.none, self.grid,
                ft.Row([self.every], alignment=ft.MainAxisAlignment.CENTER), self.slow_head, self.slow]

    async def check(self) -> None:
        await self.control.run("l1", then_studio=True)

    async def choose(self, key: str) -> None:
        """Asking for the models without refusals is the same as their switch in the settings."""
        self.state.kind, self.state.more = key, False
        if key == UNFILTERED and not self.state.unfiltered:
            self.control.set_unfiltered(True)

    async def show_all(self) -> None:
        self.state.more = True

    def sync(self) -> None:
        state, found = self.state, self.control.found
        self.engine.visible = not engine_is_here()
        if state.match is not self._match:          # a new answer is always drawn anew
            self._match, self._drawn = state.match, None
        self.first.visible = state.match is None
        blocked = state.match is not None and found is None
        self.blocked.visible = blocked
        if blocked:
            self.blocked.content.controls[1].value = " ".join(state.match.lines)
        fit, slow = self.control.library.discover(found, state.kind, self.control.where)
        shown = fit if state.more or state.kind != ALL else fit[:MOST]
        self.pills.visible = found is not None
        self.pills.show([*FILTERS.items(), (UNFILTERED, "Unfiltered")], state.kind)
        self.care.visible = found is not None and state.kind == UNFILTERED
        self.every.visible, self.every.content = len(shown) < len(fit), f"Show all {len(fit)}"
        drawn = (tuple(shown), tuple(slow))
        if drawn != self._drawn:
            self._drawn = drawn
            old = {(card.action.name, card.data): card for card in self.cards}
            self.cards = [old.get((one.name, one)) or ModelCard(self.app, one, data=one)
                          for one in [*shown, *slow]]
        width = self.app.page.width
        self.grid.show(self.cards[:len(shown)], width)
        self.slow.show(self.cards[len(shown):], width)
        self.fit_head.visible, self.slow_head.visible, self.slow.visible = bool(fit), bool(slow), bool(slow)
        self.none.visible = found is not None and not fit
        self.none.value = self._nothing(state.kind) if self.none.visible else ""
        for card in self.cards:
            card.sync()

    def _nothing(self, kind: str) -> str:
        library = self.control.library
        if kind in ("image", "video", "audio", "vision", "embed") and not library.runs(kind):
            return f"No {FILTERS[kind].lower()} engine runs on this system yet."
        return "Nothing of this kind fits into the fast memory right now. You can still try the ones below."


class Mine(Face):
    name = MINE
    wide = 760

    def build(self) -> list[ft.Control]:
        self.rows = ft.Column([], spacing=10, tight=True)
        self.total = look.soft("", 14)
        self.none = look.card(look.head("Nothing here yet"), look.body("Get a model in Discover. It opens right "
                                                                          "here, and works without internet."),
                              ft.Row([look.primary("Go to Discover", self.does(self.discover), height=look.TOUCH)]))
        self.actions: list[Action] = []
        self._drawn: tuple | None = None
        self.more = ft.PopupMenuButton(icon=ft.Icons.MORE_HORIZ, icon_color=look.SOFT, tooltip="More", items=[
            ft.PopupMenuItem("Add my own file (.gguf)", icon=ft.Icons.ADD, on_click=self.does(self.add))])
        self.total.expand = True
        return [ft.Row([self.total, self.more], vertical_alignment=ft.CrossAxisAlignment.CENTER), self.none, self.rows]

    async def discover(self) -> None:
        self.state.studio = DISCOVER

    async def add(self) -> None:
        files = await self.app.files.pick_files(dialog_title="Choose a model file", allowed_extensions=["gguf"],
                                                file_type=ft.FilePickerFileType.CUSTOM)
        if files and files[0].path:
            self.control.library.add_own(Path(files[0].path))

    def sync(self) -> None:
        found = self.control.library.installed(self.control.karo_names())
        drawn = (self.narrow, tuple(found))
        if drawn != self._drawn:
            self._drawn, self.actions = drawn, []
            self.rows.controls = [self._row(one) for one in found]
        self.none.visible = not found
        free, count = self.control.library.free_gb, sum(not one.begun for one in found)
        self.total.value = "" if not found else (f"{count} model{'s' if count != 1 else ''}, "
                            f"{sum(one.size_gb for one in found if not one.own):.1f} GB {on_this(KIND)}"
                            + (f" · {free:.0f} GB free" if free is not None else ""))
        for action in self.actions:
            action.sync()

    def _row(self, one) -> ft.Control:
        about = " · ".join(part for part in (told_size(one.size_gb * 1e9), "Your own file" if one.own else "", one.note)
                           if part)
        right: list[ft.Control] = []
        if one.can_open:
            self.actions.append(Action(self.app, one.name))
            right.append(self.actions[-1])
        else:                               # its engine doesn't run on this system
            right.append(look.link("Uninstall", self.does(self.app.uninstall, one.name), color=look.SOFT,
                                   height=look.TOUCH))
        name = [look.glyph(one.kind, accents(one.kind), 40),
                ft.Column([look.head(one.title), look.soft(about, 12)], spacing=2, expand=True, tight=True)]
        return ft.Container(ft.Column([ft.Row(name, spacing=12), ft.Row(right, alignment=ft.MainAxisAlignment.END)],
                                      spacing=6, tight=True) if self.narrow else ft.Row([*name, *right], spacing=12),
                            bgcolor=look.RAISED, border_radius=look.RADIUS, padding=14)


# ---- The workspaces ----

class Workspace:
    """The head of an open model: its speed, its proof and its memory, which it gives back by itself."""

    def __init__(self, app: App, tab: workspace.Tab):
        self.app, self.tab = app, tab
        self.pace = look.badge("", look.INK, ft.Icons.BOLT)
        self.shield = Shield()
        self.memory = look.soft("", 13)
        self.helped = look.soft("This model is larger than your free graphics memory, so your computer's main memory "
                                "helps. It answers the same, only slower.", visible=False)
        self.error = look.body("", color=look.WARM, expand=True)
        self.wrong = ft.Container(ft.Row([ft.Icon(ft.Icons.INFO_OUTLINE, color=look.WARM), self.error], spacing=12),
                                  bgcolor=look.RAISED, border_radius=14, padding=14, visible=False)
        self.head = ft.Row([self.pace, self.shield, self.memory, *self.more()], wrap=True, spacing=10,
                           run_spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self.root: ft.Control = ft.Column([self.head, self.helped, self.wrong, *self.build()], expand=True, spacing=12,
                                          horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    def does(self, action, *arguments):
        return self.app.does(action, *arguments)

    def reflow(self) -> None:
        self._drawn = None

    @property
    def kind(self) -> str:
        return (self.tab.room.entry.get("kinds") or [self.tab.modality])[0]

    def more(self) -> list[ft.Control]:
        return []

    def microphone(self) -> Microphone:
        """For `self.words`"""
        return Microphone(self.app, self.words, lambda: f"studio/{self.tab.name}")

    def build(self) -> list[ft.Control]:
        raise NotImplementedError

    def pace_told(self) -> str:
        return self.app.control.library.speeds.told(self.tab.name, self.tab.modality) or ""

    async def stop(self) -> None:
        self.app.control.desk.stop(self.tab)

    def sync(self) -> None:
        tab = self.tab
        told = self.pace_told()
        self.pace.visible, self.pace.content.controls[-1].value = bool(told), told
        proof = tab.egress
        self.shield.show(self.app.control.fetching(), proof, "the model while it works")
        held = tab.held_gb
        self.memory.value = ("0 MB in use" if not (tab.loaded or tab.busy) else "Loaded" if held is None else
                             f"{held:.1f} GB in use" if held >= 0.05 else "" if tab.busy else "0 MB in use")
        self.helped.visible = tab.loaded and tab.shared
        self.wrong.visible, self.error.value = bool(tab.error), tab.error


class Bubble(ft.Row):
    """One message. An answer grows, so it only draws what is new."""

    def __init__(self, app: App, turn: session.Turn, chat: ChatView):
        self._app, self._chat, self.turn, self._text, self._open = app, chat, turn, None, False
        self.mine = turn.role == "user"
        self.column = ft.Column([], spacing=10, tight=True)
        super().__init__([ft.Container(self.column, padding=ft.Padding.symmetric(vertical=12, horizontal=16),
                                       border_radius=20, bgcolor=look.ACCENT if self.mine else look.RAISED,
                                       max_width=560 if self.mine else 720)],
                         alignment=ft.MainAxisAlignment.END if self.mine else ft.MainAxisAlignment.START)
        self.controls[0].expand_loose = self.controls[0].expand = True

    def show(self, said: str) -> None:
        key = (self.turn.text, said, self._open)
        if key == self._text:
            return
        self._text = key
        if self.mine:
            photos = [ft.Image(src=photo, width=200, border_radius=12, fit=ft.BoxFit.CONTAIN)
                      for photo in self.turn.photos]
            self.column.controls = [*photos, ft.Text(self.turn.text, size=15, selectable=True,
                                                     color=ft.Colors.ON_PRIMARY)]
            return
        thoughts, answer = self.turn.parts
        parts: list[ft.Control] = []
        if thoughts:
            parts.append(look.link("Hide thinking" if self._open else "Show thinking" if answer else "Thinking…",
                                   self._app.does(self.fold), ft.Icons.EXPAND_LESS if self._open else
                                   ft.Icons.EXPAND_MORE, color=look.SOFT))
            if self._open:
                parts.append(look.soft(thoughts, selectable=True))
        for language, piece in workspace.pieces(answer):
            parts.append(self._code(language, piece) if language else
                         ft.Markdown(workspace.harmless(piece), selectable=True,
                                     extension_set=ft.MarkdownExtensionSet.GITHUB_WEB))
        if not parts:
            parts.append(ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2, color=look.SOFT),
                                 look.soft(said or "Thinking", 14)], spacing=10, tight=True))
        self.column.controls = parts

    def _code(self, language: str, code: str) -> ft.Control:
        async def copy() -> None:
            await self._app.clipboard.set(code)
            self._app.toast("Copied")
        return ft.Container(ft.Column([
            ft.Row([look.soft("" if language == "code" else language, 12, expand=True),
                    ft.TextButton("Copy", icon=ft.Icons.CONTENT_COPY, on_click=self._app.does(copy),
                                  height=look.TOUCH)]),
            ft.Row([ft.Text(code, font_family="monospace", size=13, selectable=True)], scroll=ft.ScrollMode.AUTO)],
            spacing=0, tight=True), bgcolor=look.FLOOR, border_radius=12,
            padding=ft.Padding.only(left=14, right=6, top=2, bottom=14))

    async def fold(self) -> None:
        self._open = not self._open


class ChatView(Workspace):
    """Chat, code and photos."""

    def more(self) -> list[ft.Control]:
        self.new = look.quiet("New Chat", self.does(self.again), ft.Icons.EDIT_SQUARE, height=look.TOUCH)
        return [self.new]

    def build(self) -> list[ft.Control]:
        sees = self.tab.room.sees
        self.bubbles: list[Bubble] = []
        self.lines = ft.Column([], spacing=12, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.empty = ft.Column([
            look.glyph(self.kind, accents(self.kind), 64), look.title(self.tab.title),
            look.soft(kinds.BEST_FOR[self.kind] + f". It runs on this {DEVICE} only, and it can be wrong.", 14,
                      text_align=ft.TextAlign.CENTER),
            ft.Row([look.quiet(told, self.does(self.begin, told)) for told in TRY.get(self.kind, TRY["chat"])],
                   wrap=True, spacing=8, run_spacing=8, alignment=ft.MainAxisAlignment.CENTER)],
            spacing=16, horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True)
        self.start = ft.Container(self.empty, padding=ft.Padding.only(top=40), alignment=ft.Alignment.CENTER)
        self.calibration = Calibration(self.app, lambda: ANSWERED)
        self.scroll = ft.Column([self.start, self.lines, self.calibration, ft.Container(height=1)], spacing=24,
                                scroll=ft.ScrollMode.AUTO, expand=True,
                                horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.photos = ft.Row([], wrap=True, spacing=8, visible=False)
        self.words = ft.TextField(hint_text="Message", expand=True, multiline=True, min_lines=1, max_lines=6,
                                  shift_enter=True, border=look.no_line(24),
                                  filled=True, fill_color=look.RAISED_2, on_submit=self.does(self.ask),
                                  content_padding=ft.Padding.symmetric(vertical=14, horizontal=18),
                                  autofocus=not ON_PHONE)       # there a keyboard would cover half of the tab
        self.send = ft.IconButton(ft.Icons.ARROW_UPWARD, tooltip="Send", on_click=self.does(self.ask), width=look.TOUCH,
                                  height=look.TOUCH, bgcolor=look.ACCENT, icon_color=ft.Colors.ON_PRIMARY)
        self.halt = ft.IconButton(ft.Icons.STOP, tooltip="Stop", on_click=self.does(self.stop), width=look.TOUCH,
                                  height=look.TOUCH, bgcolor=look.RAISED_2, icon_color=look.INK, visible=False)
        self.photo = look.small(ft.Icons.ADD_PHOTO_ALTERNATE_OUTLINED, "Add a photo", self.does(self.pick),
                                visible=sees)
        self.think = ft.TextButton("Think first", icon=ft.Icons.PSYCHOLOGY_OUTLINED, on_click=self.does(self.turn),
                                   height=look.TOUCH, visible=False)
        self.mic = self.microphone()
        return [self.scroll, self.photos, self.mic.card,
                ft.Row([self.photo, self.words, self.mic.line, self.mic.button, self.send, self.halt], spacing=8,
                       vertical_alignment=ft.CrossAxisAlignment.END), ft.Row([self.think])]

    async def begin(self, told: str) -> None:
        if self.tab.room.sees and not self.tab.photos:
            self.words.value = told
            await self.pick()
            if not self.tab.photos:
                return
        self.words.value = told
        await self.ask()

    async def ask(self) -> None:
        question = (self.words.value or "").strip()
        if not question or self.tab.busy:
            return
        self.words.value = ""
        if await self.app.control.desk.ask(self.tab, question):
            self.app.control.answered(self.tab)
        elif self.tab.error:
            self.words.value = question         # nobody has to type it twice

    async def again(self) -> None:
        self.tab.room.new()
        self.tab.error = ""

    async def turn(self) -> None:
        self.tab.think = not self.tab.think

    async def pick(self) -> None:
        files = await self.app.files.pick_files(dialog_title="Choose a photo", allowed_extensions=list(session.PHOTOS),
                                                file_type=ft.FilePickerFileType.CUSTOM)
        if files and files[0].path:
            self.tab.photos = [files[0].path]

    async def drop(self, photo: str) -> None:
        self.tab.photos.remove(photo)

    def pace_told(self) -> str:
        last = next((turn.tok_s for turn in reversed(self.tab.room.turns) if turn.tok_s), None)
        return f"{last:.0f} tok/s" if last else super().pace_told()

    def sync(self) -> None:
        super().sync()
        tab, turns = self.tab, self.tab.room.turns
        if [id(bubble.turn) for bubble in self.bubbles] != [id(turn) for turn in turns]:
            known = {id(bubble.turn): bubble for bubble in self.bubbles}
            self.bubbles = [known.get(id(turn)) or Bubble(self.app, turn, self) for turn in list(turns)]
            self.lines.controls = list(self.bubbles)
        for bubble in self.bubbles:
            bubble.show(tab.said)
        control = self.app.control
        asks = control.state.first_answer == tab.name and len(turns) == 2 and not tab.busy and control.may_ask
        self.calibration.show(asks)         # below the answer, and it never pushes the answer off the screen
        self.start.visible, self.scroll.auto_scroll = not turns, bool(turns) and not asks
        self.new.visible = bool(turns)
        self.new.disabled = tab.busy
        self.mic.sync(True, not tab.busy)
        self.words.visible, self.photo.visible = not self.mic.open, tab.room.sees and not self.mic.open
        self.send.visible, self.halt.visible = not tab.busy and not self.mic.open, tab.busy
        thinks = "reasoning" in tab.room.entry.get("kinds", ()) and "chat" in tab.room.entry["kinds"]
        self.think.visible = tab.may_think or (thinks and not tab.room.about)
        self.think.style = ft.ButtonStyle(color=look.ACCENT if tab.think else look.SOFT,
                                          bgcolor=look.tint(look.ACCENT) if tab.think else None)
        self.think.tooltip = "On: slower, better for hard questions" if tab.think else "Off"
        self.photos.visible = bool(tab.photos)
        if [row.data for row in self.photos.controls] != tab.photos:
            self.photos.controls = [ft.Container(ft.Row([
                ft.Image(src=photo, width=56, height=56, fit=ft.BoxFit.COVER, border_radius=10),
                look.small(ft.Icons.CLOSE, "Remove the photo", self.does(self.drop, photo))], spacing=4, tight=True),
                data=photo) for photo in tab.photos]


def whole_png(path: Path | None) -> bytes | None:
    """A preview while it's written has no end yet. Then the one before stays."""
    try:
        data = path.read_bytes() if path else b""
    except OSError:
        return None
    return data if data[-8:-4] == b"IEND" else None


class DrawView(Workspace):
    """Pictures and clips."""

    def build(self) -> list[ft.Control]:
        video = self.tab.room.video
        self.words = ft.TextField(hint_text="Describe the clip" if video else "Describe the picture", multiline=True,
                                  min_lines=3, max_lines=6, filled=True, fill_color=look.RAISED_2, max_length=1000,
                                  border=look.no_line(16),
                                  counter="", autofocus=not ON_PHONE)
        self.ideas = ft.Column([look.link(told, self.does(self.use, told)) for told in TRY[self.tab.modality]],
                               spacing=0, tight=True)
        self.shapes = look.Segments([(shape, shape) for shape in recipes.SHAPES], self.tab.shape,
                                    lambda key: self.app.run(self.shape, key), scroll=True, side=6, size=13)
        self.make = look.primary("Generate", self.does(self.draw), ft.Icons.AUTO_AWESOME, large=True, height=56)
        self.bar = ft.ProgressBar(value=None, bar_height=6, border_radius=3, bgcolor=look.RAISED_2,
                                  semantics_label="Progress")
        self.said = look.soft("", 14, expand=True)
        self.going = ft.Column([self.bar, ft.Row([self.said, look.link("Cancel", self.does(self.stop),
                                                                       height=look.TOUCH)])], spacing=8, tight=True,
                               visible=False)
        self.mic = self.microphone()
        self.words.expand = True
        settings = ft.Column([ft.Row([self.words, self.mic.line, self.mic.button], spacing=8,
                                     vertical_alignment=ft.CrossAxisAlignment.END), self.mic.card, self.shapes,
                              self.make, self.going, self.ideas], spacing=16, tight=True,
                             horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.shown = ft.Container(alignment=ft.Alignment.CENTER, border_radius=look.RADIUS, bgcolor=look.RAISED,
                                  clip_behavior=ft.ClipBehavior.ANTI_ALIAS, height=460, animate=look.QUICK)
        self.under = ft.Row([], wrap=True, spacing=10, alignment=ft.MainAxisAlignment.CENTER)
        self.older = ft.Row([], spacing=8, scroll=ft.ScrollMode.AUTO)
        result = ft.Column([self.shown, self.under, self.older], spacing=12, tight=True,
                           horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.chosen, self._drawn, self._seen = None, None, 0.0
        self._images: dict[Path, bytes] = {}
        return [ft.Column([ft.ResponsiveRow([ft.Container(settings, col={"xs": 12, "lg": 6}),
                                             ft.Container(result, col={"xs": 12, "lg": 6})], spacing=24,
                                            run_spacing=24)], scroll=ft.ScrollMode.AUTO, expand=True)]

    async def use(self, told: str) -> None:
        self.words.value = told

    async def shape(self, key: str) -> None:
        self.tab.shape = key

    async def draw(self) -> None:
        if not (self.words.value or "").strip():
            self.tab.error = "Describe first what you'd like to see."
            return
        if await self.app.control.desk.draw(self.tab, self.words.value):
            self.chosen = None

    async def save(self, picture: session.Picture) -> None:
        saved = workspace.save_picture(picture.path)
        self.app.toast(f"Saved in {saved.parent.parent.name}/{saved.parent.name}")

    async def show(self, picture: session.Picture) -> None:
        self.chosen = picture

    def _image(self, picture: session.Picture) -> bytes:
        if picture.path not in self._images:
            self._images[picture.path] = picture.path.read_bytes()
        return self._images[picture.path]

    def sync(self) -> None:
        super().sync()
        tab = self.tab
        self.mic.sync(True, not tab.busy)
        self.words.visible = not self.mic.open
        self.make.visible, self.going.visible = not tab.busy, tab.busy
        self.make.disabled = self.mic.open
        self.shapes.show([(shape, shape) for shape in recipes.SHAPES], tab.shape)
        self.bar.value, self.said.value = tab.share, tab.said
        pictures = tab.room.pictures
        self.ideas.visible = not pictures and not tab.busy
        if tab.busy:
            self._preview()
            return
        picture = self.chosen or (pictures[-1] if pictures else None)
        drawn = (picture.path if picture else None, len(pictures))
        if drawn == self._drawn:
            return
        self._drawn = drawn
        if picture is None:
            self.shown.content = ft.Column([look.glyph(tab.modality, accents(tab.modality), 64),
                                            look.soft("Your clip appears here" if tab.room.video else
                                                      "Your picture appears here", 14)], tight=True, spacing=14,
                                           horizontal_alignment=ft.CrossAxisAlignment.CENTER)
            self.under.controls, self.older.controls = [], []
            return
        self.shown.content = ft.Image(src=self._image(picture), fit=ft.BoxFit.CONTAIN, semantics_label=picture.prompt)
        self.under.controls = [look.quiet("Save to Pictures", self.does(self.save, picture), ft.Icons.DOWNLOAD,
                                          height=look.TOUCH), look.soft(f"{picture.seconds:.0f} s")]
        self.older.controls = [ft.Container(ft.Image(src=self._image(one), width=72, height=72, fit=ft.BoxFit.COVER,
                                                     border_radius=10), tooltip=one.prompt, border_radius=12,
                                            border=ft.Border.all(2, look.ACCENT if one is picture else
                                                                 ft.Colors.TRANSPARENT),
                                            on_click=self.does(self.show, one)) for one in reversed(pictures)] \
            if len(pictures) > 1 else []

    def _preview(self) -> None:
        """The picture while it grows, looked at once a second."""
        self._drawn = None
        self.under.controls, self.older.controls = [], []
        if time.monotonic() - self._seen < 1:
            return
        self._seen = time.monotonic()
        if data := whole_png(self.tab.preview):
            self.shown.content = ft.Image(src=data, fit=ft.BoxFit.CONTAIN, gapless_playback=True,
                                          semantics_label="A first look")
        else:
            self.shown.content = ft.ProgressRing(width=36, height=36, stroke_width=3, color=look.SOFT)


class ListenView(Workspace):
    """A recording becomes text."""

    def build(self) -> list[ft.Control]:
        self.file: Path | None = None
        self.reads = [ending for ending in workspace.RECORDINGS if hears(f"a.{ending}")]
        self.chosen = look.head("", text_align=ft.TextAlign.CENTER)
        self.pick_it = look.quiet("Choose a recording", self.does(self.pick), ft.Icons.AUDIO_FILE_OUTLINED,
                                  height=look.TOUCH)
        self.go = look.primary("Transcribe Offline", self.does(self.listen), large=True, height=56)
        self.bar = ft.ProgressBar(value=None, bar_height=6, border_radius=3, bgcolor=look.RAISED_2,
                                  semantics_label="Progress")
        self.said = look.soft("", 14, expand=True)
        self.going = ft.Column([self.bar, ft.Row([self.said, look.link("Cancel", self.does(self.stop),
                                                                       height=look.TOUCH)])], spacing=8, tight=True)
        middle = ft.CrossAxisAlignment.CENTER
        self.box = ft.Container(ft.Column([
            look.glyph("audio", accents("audio"), 64), self.chosen, ft.Row([self.pick_it, self.go], wrap=True,
                                                                         spacing=12, run_spacing=12,
                                                                         alignment=ft.MainAxisAlignment.CENTER),
            look.soft(f"{', '.join('.' + ending for ending in self.reads)}. The recording never leaves this {DEVICE}.",
                      13, text_align=ft.TextAlign.CENTER)], spacing=16, horizontal_alignment=middle),
            bgcolor=look.RAISED, border_radius=look.RADIUS, padding=32, alignment=ft.Alignment.CENTER)
        self.text = ft.Text("", size=16, selectable=True, style=ft.TextStyle(height=1.6))
        self.about = look.soft("")
        self.done = look.card(ft.Row([self.about, ft.Row([
            look.quiet("Copy Text", self.does(self.copy), ft.Icons.CONTENT_COPY, height=look.TOUCH),
            look.quiet("Save .txt", self.does(self.save), ft.Icons.DOWNLOAD, height=look.TOUCH)], wrap=True,
            spacing=8)], wrap=True, alignment=ft.MainAxisAlignment.SPACE_BETWEEN), self.text, spacing=16)
        return [ft.Column([self.box, self.going, self.done], spacing=16, scroll=ft.ScrollMode.AUTO, expand=True,
                          horizontal_alignment=ft.CrossAxisAlignment.STRETCH)]

    async def pick(self) -> None:
        files = await self.app.files.pick_files(dialog_title="Choose a recording", allowed_extensions=self.reads,
                                                file_type=ft.FilePickerFileType.CUSTOM)
        if files and files[0].path:
            self.file, self.tab.error = Path(files[0].path), ""

    async def listen(self) -> None:
        if self.file:
            await self.app.control.desk.listen(self.tab, self.file)

    @property
    def last(self) -> session.Transcript | None:
        return self.tab.room.transcripts[-1] if self.tab.room.transcripts else None

    async def copy(self) -> None:
        await self.app.clipboard.set(self.last.text)
        self.app.toast("Copied")

    async def save(self) -> None:
        name = f"{Path(self.last.recording).stem}.txt"
        if await self.app.save(name, (self.last.text + "\n").encode("utf-8")):
            self.app.toast(f"Saved {name}")

    def sync(self) -> None:
        super().sync()
        tab, last = self.tab, self.last
        self.chosen.value = self.file.name if self.file else "Turn a recording into text"
        self.pick_it.visible, self.go.visible = not tab.busy, self.file is not None and not tab.busy
        self.pick_it.content = "Choose another one" if self.file else "Choose a recording"
        self.going.visible, self.bar.value, self.said.value = tab.busy, tab.share or None, tab.said
        self.done.visible = last is not None and not tab.busy
        if last:
            self.text.value = last.text or "No words were heard."
            self.about.value = f"{last.recording} · done in {last.seconds:.0f} s"


class SearchView(Workspace):
    """Finds passages in files of the person by their meaning, not by their letters."""

    def build(self) -> list[ft.Control]:
        middle = ft.CrossAxisAlignment.CENTER
        self.chosen = look.head("", text_align=ft.TextAlign.CENTER)
        self.told = look.soft("", 13, text_align=ft.TextAlign.CENTER)
        self.folder = look.primary("Choose a folder", self.does(self.pick_folder), ft.Icons.FOLDER_OUTLINED,
                                   height=look.TOUCH)
        self.pick_it = look.quiet("Choose files", self.does(self.pick), ft.Icons.DESCRIPTION_OUTLINED,
                                  height=look.TOUCH)
        self.box = ft.Container(ft.Column([
            look.glyph("embed", accents("embed"), 64), self.chosen,
            ft.Row([self.folder, self.pick_it], wrap=True, spacing=12, run_spacing=12,
                   alignment=ft.MainAxisAlignment.CENTER), self.told], spacing=16, horizontal_alignment=middle),
            bgcolor=look.RAISED, border_radius=look.RADIUS, padding=32, alignment=ft.Alignment.CENTER)
        self.words = ft.TextField(hint_text="What are you looking for?", filled=True, fill_color=look.RAISED_2,
                                  border=look.no_line(24), max_length=1000, counter="", expand=True,
                                  on_submit=self.does(self.find))
        self.go = look.primary("Search", self.does(self.find), ft.Icons.SEARCH, height=look.TOUCH)
        self.mic = self.microphone()
        self.line = ft.Row([self.words, self.mic.line, self.mic.button, self.go], spacing=8)
        self.bar = ft.ProgressBar(value=None, bar_height=6, border_radius=3, bgcolor=look.RAISED_2,
                                  semantics_label="Progress")
        self.said = look.soft("", 14, expand=True)
        self.going = ft.Column([self.bar, ft.Row([self.said, look.link("Cancel", self.does(self.stop),
                                                                       height=look.TOUCH)])], spacing=8, tight=True)
        self.found = ft.Column([], spacing=12, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self._drawn: tuple | None = None
        return [ft.Column([self.mic.card, self.line, self.going, self.found, self.box], spacing=16,
                          scroll=ft.ScrollMode.AUTO, expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)]

    async def pick_folder(self) -> None:
        if chosen := await self.app.files.get_directory_path(dialog_title="Choose a folder with texts"):
            await self.app.control.desk.read(self.tab, [Path(chosen)])

    async def pick(self) -> None:
        files = await self.app.files.pick_files(
            dialog_title="Choose text files", allow_multiple=True, file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=[ending.lstrip(".") for ending in texts.ENDINGS])
        if chosen := [Path(file.path) for file in files or [] if file.path]:
            await self.app.control.desk.read(self.tab, chosen)

    async def find(self) -> None:
        await self.app.control.desk.find(self.tab, self.words.value or "")

    def _hit(self, one: texts.Hit) -> ft.Control:
        return look.card(ft.Row([look.head(one.file.name, 15, expand=True), look.soft(str(one.file.parent.name), 12)]),
                         ft.Text(one.text, size=14, selectable=True, style=ft.TextStyle(height=1.5)), spacing=8,
                         padding=18)

    def sync(self) -> None:
        super().sync()
        tab, room = self.tab, self.tab.room
        files = len(room.read_files)
        self.chosen.value = (f"{files} file{'s' if files != 1 else ''} read, {len(room.passages)} passages" if files
                             else "Search your own files by meaning")
        self.folder.content = "Add a folder" if files else "Choose a folder"
        self.told.value = (f"Text files such as .txt, .md, .csv and .html. They never leave this {DEVICE}, and nothing "
                           "of them is saved." if not files else f"{room.skipped} files hold no text that can be read."
                           if room.skipped else "Close this tab, and all of it is forgotten.")
        self.line.visible, self.box.visible = files > 0, not tab.busy
        self.mic.sync(files > 0, not tab.busy)
        self.words.visible = self.go.visible = not self.mic.open
        self.go.disabled = tab.busy
        self.going.visible, self.bar.value, self.said.value = tab.busy, tab.share or None, tab.said
        drawn = (room.question, tuple(room.hits))
        if drawn != self._drawn:
            self._drawn = drawn
            self.found.controls = [self._hit(one) for one in room.hits]
        self.found.visible = bool(room.hits) and not tab.busy


VIEWS = {"chat": ChatView, "vision": ChatView, "image": DrawView, "video": DrawView, "audio": ListenView,
         "embed": SearchView}


PILL = 160          # each half of the switch at the top


class Studio:
    """The space: a bar with Discover, My Models and one tab for each open model, and below it what was chosen."""
    name = "studio"

    def __init__(self, app: App):
        self.app = app
        self.faces: dict = {DISCOVER: Discover(app), MINE: Mine(app)}
        self.two = look.Segments([(DISCOVER, "Discover"), (MINE, "My Models")], DISCOVER,
                                 lambda key: app.run(self.choose, key), equal=PILL)
        self.tabs = ft.Row([], spacing=6, tight=True)
        self.bar = ft.Row([self.tabs], scroll=ft.ScrollMode.HIDDEN, visible=False)      # the open models
        self.body = ft.Container(expand=True)
        middle = ft.Row([self.two], alignment=ft.MainAxisAlignment.CENTER)
        self.root = ft.Column([middle, self.bar, self.body], spacing=16, expand=True,
                              horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self._drawn: tuple = ()

    @property
    def view(self) -> Face | Workspace | None:
        return self.faces.get(self.app.control.state.studio)

    async def choose(self, key: str) -> None:
        self.app.control.state.studio = key

    def reflow(self) -> None:
        self._drawn = ()
        for face in self.faces.values():
            face.reflow()

    def _tab(self, tab: workspace.Tab, on: bool) -> ft.Control:
        dot = ft.Container(width=8, height=8, border_radius=4, bgcolor=look.GOOD if tab.loaded else look.SOFT,
                           tooltip="In memory" if tab.loaded else "Not in memory")
        return ft.Container(ft.Row([
            ft.TextButton(ft.Row([dot, ft.Text(tab.title, size=14, weight=ft.FontWeight.W_600,
                                               color=look.INK if on else look.SOFT)], spacing=8, tight=True),
                          on_click=self.app.does(self.choose, tab.name), height=look.TOUCH),
            look.small(ft.Icons.CLOSE, f"Close {tab.title}", self.app.does(self.app.control.close_tab, tab.name))],
            spacing=0, tight=True), bgcolor=look.RAISED_2 if on else look.RAISED, border_radius=26)

    async def _show_tab(self, place: int) -> None:
        """The tab in use slides into sight on a narrow window."""
        with contextlib.suppress(Exception):        # the window may just be closing
            await asyncio.sleep(0.15)               # until it stands there
            last = place == len(self.tabs.controls) - 1
            await self.bar.scroll_to(offset=-1 if last else 190 * place, duration=200)

    def sync(self) -> None:
        state, desk = self.app.control.state, self.app.control.desk
        for name in [name for name in self.faces if name not in (DISCOVER, MINE) and desk.tab(name) is None]:
            del self.faces[name]
        if state.studio not in (DISCOVER, MINE) and desk.tab(state.studio) is None:
            state.studio = DISCOVER
        if state.studio not in self.faces:
            tab = desk.tab(state.studio)
            self.faces[state.studio] = VIEWS[tab.modality](self.app, tab)
        self.two.equal = min(PILL, int((self.app.page.width or look.WIDE) - 34) // 2)
        self.two.show([(DISCOVER, "Discover"), (MINE, "My Models")], state.studio)
        drawn = tuple((tab.name, tab.loaded, tab.name == state.studio) for tab in desk.tabs)
        if drawn != self._drawn:
            self._drawn = drawn
            self.tabs.controls = [self._tab(tab, tab.name == state.studio) for tab in desk.tabs]
            self.bar.visible = bool(desk.tabs)
            if state.studio not in (DISCOVER, MINE):
                self.app.page.run_task(self._show_tab, [tab.name for tab in desk.tabs].index(state.studio))
        face = self.faces[state.studio]
        if self.body.content is not face.root:
            self.body.content = face.root
            self.app.page.update()
        face.sync()
