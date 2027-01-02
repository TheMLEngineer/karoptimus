"""AI Studio: one page for words, photos, code, pictures and clips, whichever model answers. Beside it the page of the
models, and a page of its own for each of the two tools that hear recordings and search files."""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING

import flet as ft

from karoptimus.engine.diagnostics import engine_is_here
from karoptimus.registry.models import license_page
from karoptimus.runtime import router
from karoptimus.runtimes import recipes, session, texts
from karoptimus.runtimes.worker import hears
from karoptimus.shells.app import theme, workspace
from karoptimus.shells.app.asking import ANSWERED
from karoptimus.shells.app.calibration import Calibration
from karoptimus.shells.app.library import title_of, told_size
from karoptimus.shells.app.microphone import Microphone
from karoptimus.shells.app.models_view import Models, accents
from karoptimus.shells.app.space import ON_PHONE, Shield, missing_engine
from karoptimus.shells.app.state import DEVICE, MODELS, THREAD
from karoptimus.shells.app.thread import MAKES

if TYPE_CHECKING:
    from karoptimus.shells.app.main import App

MOST_MEDIA = 8      # pictures and clips that stay in the main memory. Older ones come back with a tap
PICTURE_HIGH = 420  # from the first look to the end, so nothing jumps and the whole picture stands on the page
TRY = ((router.CHAT, "Explain how a heat pump works, in simple words"),
       (router.IMAGE, "Create an image of a lighthouse on a cliff at sunset"),
       (router.VIDEO, "Create a 4-second video of a paper boat on a calm lake"),
       (router.CHAT, "Write a Python script that renames photos by date"))


# ---- The one page ----

class Bubble(ft.Row):
    """One message: words, a picture or a clip, or a card that offers a model. It only draws what is new."""

    def __init__(self, app: App, turn: session.Turn, page: StudioView):
        self._app, self._page, self.turn, self._shown, self._open = app, page, turn, None, False
        self.mine = turn.role == "user"
        self.column = ft.Column([], spacing=10, tight=True)
        super().__init__([ft.Container(self.column, padding=ft.Padding.symmetric(vertical=12, horizontal=16),
                                       border_radius=20, bgcolor=theme.ACCENT if self.mine else theme.RAISED,
                                       max_width=560 if self.mine else 720)],
                         alignment=ft.MainAxisAlignment.END if self.mine else ft.MainAxisAlignment.START)
        self.controls[0].expand_loose = self.controls[0].expand = True

    def show(self, said: str) -> None:
        turn = self.turn
        if turn.offer:
            order = self._app.control.library.getting(turn.offer.name)
            here = bool(turn.offer.name) and self._app.control.library.is_ready(turn.offer.name)
            key, draw = (order and (order.now, f"{order.share:.0%}"), here, turn.offer.wanted), self._offer
        elif turn.made:
            key, draw = (self._page.media(turn.made) is not None, turn.made.path in self._page.playing), self._made
        elif turn.aside and not self.mine:
            tab = self._app.control.thread.tab
            first = whole_png(tab.preview) if tab else None
            key, draw = (said, tab and tab.share, first and len(first)), lambda: self._growing(said, tab, first)
        elif self.mine:
            key, draw = (turn.text,), self._question
        else:
            key, draw = (turn.text, said, self._open), lambda: self._answer(said)
        if key != self._shown:
            self._shown = key
            self.column.controls = draw()

    # ---- Words ----

    def _question(self) -> list[ft.Control]:
        return [*(ft.Image(src=photo, width=200, border_radius=12, fit=ft.BoxFit.CONTAIN) for photo in
                  self.turn.photos), ft.Text(self.turn.text, size=15, selectable=True, color=ft.Colors.ON_PRIMARY)]

    def _answer(self, said: str) -> list[ft.Control]:
        thoughts, answer = self.turn.parts
        parts: list[ft.Control] = []
        if thoughts:
            parts.append(theme.link("Hide thinking" if self._open else "Show thinking" if answer else "Thinking…",
                                   self._app.does(self.fold), ft.Icons.EXPAND_LESS if self._open else
                                   ft.Icons.EXPAND_MORE, color=theme.SOFT))
            if self._open:
                parts.append(theme.soft(thoughts, selectable=True))
        for language, piece in workspace.pieces(answer):
            parts.append(self._code(language, piece) if language else
                         ft.Markdown(workspace.harmless(piece), selectable=True,
                                     extension_set=ft.MarkdownExtensionSet.GITHUB_WEB))
        return parts or [self._waits(said or "Thinking")]

    @staticmethod
    def _waits(said: str, share: float | None = None) -> ft.Control:
        return ft.Row([ft.ProgressRing(value=share, width=16, height=16, stroke_width=2, color=theme.SOFT),
                       theme.soft(said, 14)], spacing=10, tight=True)

    def _code(self, language: str, code: str) -> ft.Control:
        async def copy() -> None:
            await self._app.clipboard.set(code)
            self._app.toast("Copied")
        return ft.Container(ft.Column([
            ft.Row([theme.soft("" if language == "code" else language, 12, expand=True),
                    ft.TextButton("Copy", icon=ft.Icons.CONTENT_COPY, on_click=self._app.does(copy),
                                  height=theme.TOUCH)]),
            ft.Row([ft.Text(code, font_family="monospace", size=13, selectable=True)], scroll=ft.ScrollMode.AUTO)],
            spacing=0, tight=True), bgcolor=theme.FLOOR, border_radius=12,
            padding=ft.Padding.only(left=14, right=6, top=2, bottom=14))

    async def fold(self) -> None:
        self._open = not self._open

    # ---- Pictures and clips ----

    def _growing(self, said: str, tab: workspace.Tab | None, first: bytes | None) -> list[ft.Control]:
        """The picture while it grows."""
        parts: list[ft.Control] = [ft.Image(src=first, fit=ft.BoxFit.CONTAIN, gapless_playback=True, border_radius=12,
                                            max_height=PICTURE_HIGH, semantics_label="A first look")] if first else []
        return [*parts, self._waits(said or "Warming up", tab.share if tab else None)]

    def _made(self) -> list[ft.Control]:
        made, does = self.turn.made, self._app.does
        data = self._page.media(made)
        if data is None:
            return [theme.soft(made.prompt), ft.Row([theme.quiet(
                "Show the clip" if made.video else "Show the picture", does(self._page.bring_back, made),
                ft.Icons.IMAGE_OUTLINED, height=theme.TOUCH)])]
        plays = made.path in self._page.playing
        shown = (not plays and workspace.still(data) or data) if made.video else data
        buttons = [theme.quiet("Save", does(self._page.save, made), ft.Icons.DOWNLOAD, height=theme.TOUCH),
                   theme.quiet("Copy", does(self._page.copy, made), ft.Icons.CONTENT_COPY, height=theme.TOUCH)]
        if made.video:
            buttons.insert(0, theme.primary("Pause" if plays else "Play", does(self._page.play, made),
                                            ft.Icons.PAUSE_ROUNDED if plays else ft.Icons.PLAY_ARROW_ROUNDED,
                                            height=theme.TOUCH))
        about = f"{made.lasts_s:.0f} s clip · made in {made.seconds:.0f} s" if made.video else \
            f"Made in {made.seconds:.0f} s"
        return [ft.Image(src=shown, fit=ft.BoxFit.CONTAIN, border_radius=12, max_height=PICTURE_HIGH,
                         gapless_playback=True, semantics_label=made.prompt),
                ft.Row([*buttons, theme.soft(about, 12)], wrap=True, spacing=8, run_spacing=8,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER)]

    # ---- A model that isn't here ----

    def _offer(self) -> list[ft.Control]:
        offer, does, library = self.turn.offer, self._app.does, self._app.control.library
        kind = {router.CODING: "code"}.get(offer.modality, offer.modality)
        top = [theme.glyph(kind, accents(kind), 40), theme.head(offer.head, expand=True)]
        parts: list[ft.Control] = [ft.Row(top, spacing=12)]
        if not offer.name:
            return [*parts, theme.body(offer.why)]
        order = library.getting(offer.name)
        if order:
            bar = ft.ProgressBar(value=order.share if order.now else None, bar_height=6, border_radius=3,
                                 bgcolor=theme.RAISED_2, semantics_label="Download")
            return [*parts, theme.body(f"{offer.title} is on its way. It goes on by itself."), bar,
                    ft.Row([theme.soft(f"{order.share:.0%}" if order.now else "Waiting", 13, expand=True),
                            theme.link("Cancel", does(self._page.leave, self.turn), height=theme.TOUCH)])]
        if library.is_ready(offer.name) and offer.wanted:
            return [*parts, self._waits("Ready. It begins in a moment.")]
        ready = library.is_ready(offer.name)
        told = [ft.TextSpan("Ready to go on with " if ready else "Ready to download "), ft.TextSpan(
            offer.title if ready else f"{offer.title} ({told_size(offer.size)})",
            style=ft.TextStyle(weight=ft.FontWeight.W_600)), ft.TextSpan(f", tuned for your {DEVICE}.")]
        entry = library.entries[offer.name]
        under = [] if ready else [theme.licensed("License: ", entry["license"], license_page(entry), 13)]
        return [*parts, ft.Text(spans=told, size=15), *under, ft.Row([theme.primary(
            offer.button.removeprefix("Download & ") if ready else offer.button, does(self._page.take, self.turn),
            height=theme.TOUCH)])]


def whole_png(path: Path | None) -> bytes | None:
    """A preview while it's written has no end yet. Then the one before stays."""
    try:
        data = path.read_bytes() if path else b""
    except OSError:
        return None
    return data if data[-8:-4] == b"IEND" else None


class ModelPill(ft.PopupMenuButton):
    """`Auto ▾`: the best model that is here answers. Somebody may also choose one by hand."""

    def __init__(self, app: App):
        self.app, self._drawn = app, None
        self.word = ft.Text("Auto", size=14, weight=ft.FontWeight.W_600, no_wrap=True, max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS)
        super().__init__(tooltip="Which model answers", bgcolor=theme.RAISED_2, content=ft.Container(
            ft.Row([self.word, ft.Icon(ft.Icons.ARROW_DROP_DOWN, size=20, color=theme.SOFT)], spacing=2, tight=True),
            height=theme.TOUCH, padding=ft.Padding.only(left=16, right=8), border_radius=theme.TOUCH / 2,
            bgcolor=theme.RAISED))

    async def _pick(self, name: str) -> None:
        self.app.control.choose(name)

    async def _more(self) -> None:
        self.app.control.state.studio = MODELS

    def sync(self) -> None:
        control = self.app.control
        chosen = control.library.entries.get(control.thread.pinned)
        self.word.value = title_of(chosen) if chosen else "Auto"
        shown = (control.thread.pinned, tuple((one["id"], title_of(one)) for one in control.thread.ready(
            control.library)))
        if shown != self._drawn:
            self._drawn = shown
            does = self.app.does
            self.items = [ft.PopupMenuItem("Auto", checked=not shown[0], on_click=does(self._pick, "")),
                          *(ft.PopupMenuItem(title, checked=name == shown[0], on_click=does(self._pick, name))
                            for name, title in shown[1]),
                          ft.PopupMenuItem("More models…", icon=ft.Icons.ADD, on_click=does(self._more))]


class StudioView:
    """The conversation, and the field below it: attach, words, microphone, send."""

    def __init__(self, app: App):
        self.app = app
        does = app.does
        self._media_cache: OrderedDict[Path, bytes] = OrderedDict()
        self._seen: set[Path] = set()
        self.playing: set[Path] = set()
        app.control.desk.let_go.append(self.forget)
        self.model = ModelPill(app)
        self.pace, self.memory = theme.badge("", theme.INK, ft.Icons.BOLT), theme.soft("", 12)
        self.shield = Shield()
        self.models = theme.quiet("Models", does(self.open_models), ft.Icons.GRID_VIEW_ROUNDED, height=theme.TOUCH)
        self.new = theme.small(ft.Icons.EDIT_SQUARE, "New Chat", does(self.again))
        self.top = ft.Row([ft.Container(self.model, expand=True, alignment=ft.Alignment.CENTER_LEFT), self.models,
                           self.new], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self.bubbles: list[Bubble] = []
        runs = app.control.library.runs     # a phone has no engine for pictures yet, so the page doesn't invite to one
        self.draws, self.sees = runs(router.IMAGE), runs(router.VISION)
        middle = ft.CrossAxisAlignment.CENTER
        self.lines = ft.Column([], spacing=12, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.start = ft.Container(ft.Column([
            theme.glyph("chat", accents("chat"), 56),
            theme.title("What would you like to make?", text_align=ft.TextAlign.CENTER),
            theme.soft(("Write, ask about a photo, or describe a picture or a clip. " if self.draws else
                        "Ask a question, or let it write for you. ") +
                       f"All of it runs on this {DEVICE} only, and it can be wrong.", 14,
                       text_align=ft.TextAlign.CENTER),
            ft.Row([theme.quiet(told, does(self.use, told)) for kind, told in TRY if kind == router.CHAT or runs(kind)],
                   wrap=True, spacing=8, run_spacing=8, alignment=ft.MainAxisAlignment.CENTER)],
            spacing=16, horizontal_alignment=middle, tight=True),
            padding=ft.Padding.only(top=32), alignment=ft.Alignment.CENTER)
        self.engine = missing_engine(app)
        self.calibration = Calibration(app, lambda: ANSWERED)
        inner = ft.Column([self.engine, self.start, self.lines, self.calibration, ft.Container(height=1)], spacing=24,
                          tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.scroll = ft.Column([ft.Container(inner, max_width=theme.READ)], scroll=ft.ScrollMode.AUTO, expand=True,
                                horizontal_alignment=middle)
        self.photos = ft.Row([], wrap=True, spacing=8, visible=False)
        self.shapes = theme.Segments([(shape, shape) for shape in recipes.SHAPES], recipes.SHAPES[0],
                                     lambda key: app.run(self.shape, key), scroll=True, side=8, size=13)
        self.error = theme.body("", color=theme.WARM, expand=True)
        self.wrong = ft.Container(ft.Row([ft.Icon(ft.Icons.INFO_OUTLINE, color=theme.WARM), self.error], spacing=12),
                                  bgcolor=theme.RAISED, border_radius=14, padding=14, visible=False)
        self.words = ft.TextField(expand=True, multiline=True, min_lines=1, max_lines=6,
                                  shift_enter=True, border=theme.no_line(24), filled=True,
                                  fill_color=theme.RAISED_2, on_submit=does(self.ask), on_change=does(self.typed),
                                  content_padding=ft.Padding.symmetric(vertical=14, horizontal=18),
                                  autofocus=not ON_PHONE)       # there a keyboard would cover half of the page
        self.attach = theme.small(ft.Icons.ADD_ROUNDED, "Attach a photo", does(self.pick), icon_color=theme.INK)
        self.send = ft.IconButton(ft.Icons.ARROW_UPWARD, tooltip="Send", on_click=does(self.ask), width=theme.TOUCH,
                                  height=theme.TOUCH, bgcolor=theme.ACCENT, icon_color=ft.Colors.ON_PRIMARY,
                                  disabled_color=theme.SOFT)
        self.halt = ft.IconButton(ft.Icons.STOP_ROUNDED, tooltip="Stop", on_click=does(self.stop), width=theme.TOUCH,
                                  height=theme.TOUCH, bgcolor=theme.RAISED_2, icon_color=theme.INK, visible=False)
        self.think = ft.TextButton("Think first", icon=ft.Icons.PSYCHOLOGY_OUTLINED, on_click=does(self.turn),
                                   height=theme.TOUCH, visible=False)
        self.mic = Microphone(app, self.words, lambda: f"studio/{THREAD}")
        self.composer = ft.Row([self.attach, self.words, self.mic.line, self.mic.button, self.send, self.halt],
                               spacing=8, vertical_alignment=ft.CrossAxisAlignment.END)
        self.facts = ft.Row([self.shield, self.pace, self.memory, self.think], wrap=True, spacing=10, run_spacing=6,
                            vertical_alignment=middle)
        foot = ft.Container(ft.Column([self.photos, self.wrong, self.shapes, self.mic.card, self.composer, self.facts],
                                      spacing=10, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                            max_width=theme.READ)
        self.root: ft.Control = ft.Column([self.top, self.scroll, ft.Column([foot], tight=True,
                                                                            horizontal_alignment=middle)],
                                          expand=True, spacing=12,
                                          horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    @property
    def thread(self):
        return self.app.control.thread

    def reflow(self) -> None:
        pass

    # ---- Pictures in the main memory ----

    def media(self, made: session.Picture) -> bytes | None:
        """None: it was put away. A new one is there at once."""
        if made.path not in self._seen:
            self._seen.add(made.path)
            self._keep(made)
        return self._media_cache.get(made.path)

    def _keep(self, made: session.Picture) -> None:
        try:
            self._media_cache[made.path] = made.path.read_bytes()
        except OSError:                 # tidied away after a week, or deleted by the person
            self.thread.error = "This file isn't there any more."
        while len(self._media_cache) > MOST_MEDIA:
            self.playing.discard(self._media_cache.popitem(last=False)[0])

    def forget(self) -> None:
        self._media_cache.clear()
        self.playing.clear()

    async def bring_back(self, made: session.Picture) -> None:
        self._keep(made)

    async def play(self, made: session.Picture) -> None:
        self.playing ^= {made.path}

    async def save(self, made: session.Picture) -> None:
        saved = workspace.save_picture(made.path)
        self.app.toast(f"Saved in {saved.parent.parent.name}/{saved.parent.name}")

    async def copy(self, made: session.Picture) -> None:
        if ON_PHONE:
            await self.app.clipboard.set_image(made.path.read_bytes())
        else:
            await self.app.clipboard.set_files([str(made.path)])
        self.app.toast("Copied")

    # ---- Buttons ----

    async def open_models(self) -> None:
        self.app.control.state.studio = MODELS

    async def again(self) -> None:
        self.app.control.new_chat()

    async def use(self, told: str) -> None:
        self.words.value = told
        await self.ask()

    async def typed(self) -> None:
        """The arrow is there as soon as there's something to send."""

    async def shape(self, key: str) -> None:
        self.thread.shape = key

    async def turn(self) -> None:
        self.thread.think = not self.thread.think

    async def stop(self) -> None:
        if tab := self.app.control.desk.busy:
            self.app.control.desk.stop(tab)

    async def ask(self) -> None:
        said = (self.words.value or "").strip()
        if not said or self.app.control.desk.busy:
            return
        self.words.value = ""
        if not await self.app.control.send(said):
            self.words.value = said             # nobody has to type it twice

    async def pick(self) -> None:
        files = await self.app.files.pick_files(dialog_title="Choose a photo", allowed_extensions=list(session.PHOTOS),
                                                file_type=ft.FilePickerFileType.CUSTOM)
        if files and files[0].path:
            self.thread.photos = [files[0].path]

    async def drop(self, photo: str) -> None:
        self.thread.photos.remove(photo)

    async def take(self, turn: session.Turn) -> None:
        """`Download & Create`: the one tap that fetches something. What was asked for goes on by itself."""
        turn.offer.wanted = True
        if self.app.control.library.is_ready(turn.offer.name):
            return
        try:
            await self.app.get(turn.offer.name)
        except BaseException:
            turn.offer.wanted = False
            raise

    async def leave(self, turn: session.Turn) -> None:
        self.app.control.cancel_get(turn.offer.name)

    # ---- Drawing ----

    def _makes(self) -> bool:
        """These words will become a picture or a clip, so its shape can be chosen."""
        control = self.app.control
        return self.thread.modality(self.words.value or "", control.library, control.found, control.device) in MAKES

    def _may_think(self, tab: workspace.Tab | None) -> bool:
        """Also before the first question: a hard one is often the first."""
        control, thread = self.app.control, self.thread
        if tab is None or not tab.chats or thread.pinned not in ("", tab.name):
            tab, entry = None, thread.speaker(control.library, control.found, control.device) or {}
        else:
            entry = tab.room.entry
        thinks = {"reasoning", "chat"} <= set(entry.get("kinds", ()))
        return thinks if tab is None else tab.may_think or thinks and not tab.room.about

    def sync(self) -> None:
        control, thread = self.app.control, self.thread
        turns, busy, tab = thread.turns, control.desk.busy, thread.tab
        self.model.sync()
        self.engine.visible = not engine_is_here()
        if [id(bubble.turn) for bubble in self.bubbles] != [id(turn) for turn in turns]:
            known = {id(bubble.turn): bubble for bubble in self.bubbles}
            self.bubbles = [known.get(id(turn)) or Bubble(self.app, turn, self) for turn in list(turns)]
            self.lines.controls = list(self.bubbles)
        for bubble in self.bubbles:
            bubble.show(busy.said if busy else "")
        asks = tab is not None and control.state.first_answer == tab.name and len(turns) == 2 and not busy \
            and control.may_ask
        self.calibration.show(asks)         # below the answer, and it never pushes the answer off the screen
        self.start.visible, self.scroll.auto_scroll = not turns, bool(turns) and not asks
        self.new.disabled = bool(busy) or not turns
        self.wrong.visible, self.error.value = bool(thread.error), thread.error
        self.mic.sync(True, not busy)
        self.words.visible, self.attach.visible = not self.mic.open, self.sees and not self.mic.open
        self.send.visible, self.halt.visible = not busy and not self.mic.open, bool(busy)
        self.send.disabled = not (self.words.value or "").strip()
        self.send.bgcolor = theme.RAISED_2 if self.send.disabled else theme.ACCENT
        self.send.icon_color = theme.SOFT if self.send.disabled else ft.Colors.ON_PRIMARY
        self.words.hint_text = "Message" if (self.app.page.width or theme.WIDE) < theme.WIDE else \
            "Ask, or describe a picture" if self.draws else "Ask anything"
        self.shapes.visible = not busy and self._makes()
        self.shapes.show([(shape, shape) for shape in recipes.SHAPES], thread.shape)
        self._facts(tab)
        self.photos.visible = bool(thread.photos)
        if [row.data for row in self.photos.controls] != thread.photos:
            self.photos.controls = [ft.Container(ft.Row([
                ft.Image(src=photo, width=56, height=56, fit=ft.BoxFit.COVER, border_radius=10),
                theme.small(ft.Icons.CLOSE, "Remove the photo", self.app.does(self.drop, photo))], spacing=4,
                tight=True), data=photo) for photo in thread.photos]

    def _facts(self, tab: workspace.Tab | None) -> None:
        """What was measured about whoever worked last."""
        proof = tab.egress if tab else None
        self.shield.show(self.app.control.fetching(), proof, "the model while it works")
        self.shield.visible = not self.shield.busy
        last = next((turn.tok_s for turn in reversed(self.thread.turns) if turn.tok_s), None)
        told = "" if tab is None else f"{last:.0f} tok/s" if last and tab.chats else \
            self.app.control.library.speeds.told(tab.name, tab.modality) or ""
        self.pace.visible, self.pace.content.controls[-1].value = bool(told), told
        held = tab.held_gb if tab else 0.0
        self.memory.value = "" if tab is None else f"{tab.title} · " + (
            "0 MB in use" if not (tab.loaded or tab.busy) else "loaded" if held is None else
            f"{held:.1f} GB in use" if held >= 0.05 else "at work" if tab.busy else "0 MB in use")
        if tab and tab.loaded and tab.shared:
            self.memory.value += ", with help from the main memory, so it's slower"
        self.think.visible = self._may_think(tab)
        on = self.thread.think
        self.think.style = ft.ButtonStyle(color=theme.ACCENT if on else theme.SOFT,
                                          bgcolor=theme.tint(theme.ACCENT) if on else None)
        self.think.tooltip = "On: slower, better for hard questions" if on else "Off"


# ---- The tools with a page of their own ----


class Workspace:
    """The head of an open model: its speed, its proof and its memory, which it gives back by itself."""

    def __init__(self, app: App, tab: workspace.Tab):
        self.app, self.tab = app, tab
        self.pace = theme.badge("", theme.INK, ft.Icons.BOLT)
        self.shield = Shield()
        self.memory = theme.soft("", 13)
        self.helped = theme.soft("This model is larger than your free graphics memory, so your computer's main memory "
                                "helps. It answers the same, only slower.", visible=False)
        self.error = theme.body("", color=theme.WARM, expand=True)
        self.wrong = ft.Container(ft.Row([ft.Icon(ft.Icons.INFO_OUTLINE, color=theme.WARM), self.error], spacing=12),
                                  bgcolor=theme.RAISED, border_radius=14, padding=14, visible=False)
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


class ListenView(Workspace):
    """A recording becomes text."""

    def build(self) -> list[ft.Control]:
        self.file: Path | None = None
        self.reads = [ending for ending in workspace.RECORDINGS if hears(f"a.{ending}")]
        self.chosen = theme.head("", text_align=ft.TextAlign.CENTER)
        self.pick_it = theme.quiet("Choose a recording", self.does(self.pick), ft.Icons.AUDIO_FILE_OUTLINED,
                                  height=theme.TOUCH)
        self.go = theme.primary("Transcribe Offline", self.does(self.listen), large=True, height=56)
        self.bar = ft.ProgressBar(value=None, bar_height=6, border_radius=3, bgcolor=theme.RAISED_2,
                                  semantics_label="Progress")
        self.said = theme.soft("", 14, expand=True)
        self.going = ft.Column([self.bar, ft.Row([self.said, theme.link("Cancel", self.does(self.stop),
                                                                       height=theme.TOUCH)])], spacing=8, tight=True)
        middle = ft.CrossAxisAlignment.CENTER
        self.box = ft.Container(ft.Column([
            theme.glyph("audio", accents("audio"), 64), self.chosen, ft.Row([self.pick_it, self.go], wrap=True,
                                                                         spacing=12, run_spacing=12,
                                                                         alignment=ft.MainAxisAlignment.CENTER),
            theme.soft(f"{', '.join('.' + ending for ending in self.reads)}. The recording never leaves this {DEVICE}.",
                      13, text_align=ft.TextAlign.CENTER)], spacing=16, horizontal_alignment=middle),
            bgcolor=theme.RAISED, border_radius=theme.RADIUS, padding=32, alignment=ft.Alignment.CENTER)
        self.text = ft.Text("", size=16, selectable=True, style=ft.TextStyle(height=1.6))
        self.about = theme.soft("")
        self.done = theme.card(ft.Row([self.about, ft.Row([
            theme.quiet("Copy Text", self.does(self.copy), ft.Icons.CONTENT_COPY, height=theme.TOUCH),
            theme.quiet("Save .txt", self.does(self.save), ft.Icons.DOWNLOAD, height=theme.TOUCH)], wrap=True,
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
        self.chosen = theme.head("", text_align=ft.TextAlign.CENTER)
        self.told = theme.soft("", 13, text_align=ft.TextAlign.CENTER)
        self.folder = theme.primary("Choose a folder", self.does(self.pick_folder), ft.Icons.FOLDER_OUTLINED,
                                   height=theme.TOUCH)
        self.pick_it = theme.quiet("Choose files", self.does(self.pick), ft.Icons.DESCRIPTION_OUTLINED,
                                  height=theme.TOUCH)
        self.box = ft.Container(ft.Column([
            theme.glyph("embed", accents("embed"), 64), self.chosen,
            ft.Row([self.folder, self.pick_it], wrap=True, spacing=12, run_spacing=12,
                   alignment=ft.MainAxisAlignment.CENTER), self.told], spacing=16, horizontal_alignment=middle),
            bgcolor=theme.RAISED, border_radius=theme.RADIUS, padding=32, alignment=ft.Alignment.CENTER)
        self.words = ft.TextField(hint_text="What are you looking for?", filled=True, fill_color=theme.RAISED_2,
                                  border=theme.no_line(24), max_length=1000, counter="", expand=True,
                                  on_submit=self.does(self.find))
        self.go = theme.primary("Search", self.does(self.find), ft.Icons.SEARCH, height=theme.TOUCH)
        self.mic = self.microphone()
        self.line = ft.Row([self.words, self.mic.line, self.mic.button, self.go], spacing=8)
        self.bar = ft.ProgressBar(value=None, bar_height=6, border_radius=3, bgcolor=theme.RAISED_2,
                                  semantics_label="Progress")
        self.said = theme.soft("", 14, expand=True)
        self.going = ft.Column([self.bar, ft.Row([self.said, theme.link("Cancel", self.does(self.stop),
                                                                       height=theme.TOUCH)])], spacing=8, tight=True)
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
        return theme.card(ft.Row([theme.head(one.file.name, 15, expand=True),
                                  theme.soft(str(one.file.parent.name), 12)]),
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


VIEWS = {"audio": ListenView, "embed": SearchView}


class Studio:
    """The space: the one page, the models, or a tool."""
    name = "studio"

    def __init__(self, app: App):
        self.app = app
        self.faces: dict = {THREAD: StudioView(app), MODELS: Models(app)}
        self.title = theme.head("", theme.SECTION, expand=True, no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS)
        self.bar = ft.Row([theme.small(ft.Icons.ARROW_BACK, "Back to the chat", app.does(self.back)), self.title],
                          spacing=8, visible=False)
        self.body = ft.Container(expand=True)
        self.root = ft.Column([self.bar, self.body], spacing=12, expand=True,
                              horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    @property
    def view(self) -> StudioView | Models | Workspace | None:
        return self.faces.get(self.app.control.state.studio)

    async def back(self) -> None:
        self.app.control.state.studio = THREAD

    def reflow(self) -> None:
        for face in self.faces.values():
            face.reflow()

    def sync(self) -> None:
        state, desk = self.app.control.state, self.app.control.desk
        for name in [name for name in self.faces if name not in (THREAD, MODELS) and desk.tab(name) is None]:
            del self.faces[name]
        if state.studio not in (THREAD, MODELS) and desk.tab(state.studio) is None:
            state.studio = THREAD
        if state.studio not in self.faces:
            tab = desk.tab(state.studio)
            self.faces[state.studio] = VIEWS[tab.modality](self.app, tab)
        self.bar.visible = state.studio != THREAD
        self.title.value = "Models" if state.studio == MODELS else desk.tab(state.studio).title if self.bar.visible \
            else ""
        face = self.faces[state.studio]
        if self.body.content is not face.root:
            self.body.content = face.root
            self.app.page.update()
        face.sync()
