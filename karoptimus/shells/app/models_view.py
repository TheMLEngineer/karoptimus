"""The models of AI Studio on one page: what is on this drive, what is ready for this device, and the rest of the list
with the memory that it needs. One button brings a model, and one opens it."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import flet as ft

from karoptimus.engine import kinds, spill
from karoptimus.engine.diagnostics import engine_is_here
from karoptimus.shells.app import theme
from karoptimus.shells.app.library import FILTERS, MOST, UNFILTERED, Offered, told_size
from karoptimus.shells.app.space import Face, missing_engine
from karoptimus.shells.app.state import ALL, DEVICE, KIND, MODELS, QUICK_TAKES, THREAD, on_this

if TYPE_CHECKING:
    from karoptimus.shells.app.main import App

FEW = 6             # cards of the full library before somebody asks for the rest
READY, FULL = "Ready for This Device", "Full Library (Needs More Memory)"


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
        self.ring = ft.ProgressRing(width=26, height=26, stroke_width=3.5, color=theme.ACCENT, bgcolor=theme.RAISED_2,
                                    stroke_cap=ft.StrokeCap.ROUND, semantics_label="Download")
        self.told = theme.soft("", 13)

        def away(told: str) -> ft.Control:
            return theme.link(told, app.does(app.uninstall, name), color=theme.SOFT, height=theme.TOUCH)
        get = app.does(self.get)
        self._shown: dict[str, tuple[ft.Control, ...]] = {
            "getting": (self.ring, self.told, theme.link("Cancel", app.does(self.cancel), height=theme.TOUCH)),
            "open": (away("Uninstall"), theme.primary("Open", app.does(self.open), height=theme.TOUCH)),
            "go on": (away("Remove"), theme.quiet("Resume", get, height=theme.TOUCH)),
            "get": (theme.quiet("Download anyway", get, height=theme.TOUCH) if slow else
                    theme.primary("Get", get, height=theme.TOUCH),)}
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
        top = ft.Row([theme.glyph(one.kind, accents(one.kind)),
                      ft.Column([theme.head(one.title), theme.soft(one.best_for)], spacing=2, expand=True,
                                tight=True)], spacing=12, vertical_alignment=ft.CrossAxisAlignment.START)
        pills = [theme.badge(spill.BADGE, theme.WARM, ft.Icons.HOURGLASS_EMPTY) if one.slow else
                 theme.badge(one.pace, theme.INK, ft.Icons.BOLT)]
        if one.unfiltered:
            pills.append(theme.badge("Unfiltered", theme.WARM, ft.Icons.LOCAL_FIRE_DEPARTMENT, kinds.UNFILTERED_TOLD))
        honest = [theme.head(" · ".join(part for part in (one.pace, one.why_slow) if part), 13)] if one.slow else []
        if one.wants and one.slow:
            pills.append(theme.badge(one.wants, theme.SOFT, ft.Icons.MEMORY))
        super().__init__(ft.Column([ft.Column([
            top, ft.Row(pills, wrap=True, spacing=8, run_spacing=6), *honest,
            theme.meter(taken, f"Uses {one.needs_gb:.1f} of {free}" if fits else
                       f"Needs {one.wants_gb:.1f} GB · {free}",
                       theme.WARM if one.slow else theme.ACCENT)], spacing=14, tight=True),
            ft.Column([theme.licensed(f"{one.size_gb:.1f} GB · ", one.licence, one.licence_page),
                       ft.Row([action], alignment=ft.MainAxisAlignment.END)], spacing=6, tight=True)],
            spacing=14, alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            bgcolor=theme.RAISED, border_radius=theme.RADIUS, padding=20, opacity=0.72 if one.slow else 1, **more)
        self.action = action
        self.sync()

    def sync(self) -> None:
        self.action.sync()


class Models(Face):
    name = MODELS

    def build(self) -> list[ft.Control]:
        self.engine = missing_engine(self.app)
        self.first = theme.card(
            theme.head("A Quick Check makes this list exact"),
            theme.body(f"It measures this {DEVICE} once, in {QUICK_TAKES}. Until then the list goes by its memory "
                       "alone, and says nothing about speed."),
            ft.Row([theme.quiet("Run Quick Check", self.does(self.check), height=theme.TOUCH)]), spacing=14)
        self.blocked = theme.card(theme.head("The last check found something first"), theme.body(""))
        self.pills = theme.Segments([*FILTERS.items(), (UNFILTERED, "Unfiltered")], ALL,
                                   lambda key: self.app.run(self.choose, key), scroll=True, side=11)
        self.care = theme.soft(kinds.UNFILTERED_CARE)
        self.rows = ft.Column([], spacing=10, tight=True)
        self.total = theme.soft("", 14, expand=True)
        self.more = ft.PopupMenuButton(icon=ft.Icons.MORE_HORIZ, icon_color=theme.SOFT, tooltip="More", items=[
            ft.PopupMenuItem("Add my own file (.gguf)", icon=ft.Icons.ADD, on_click=self.does(self.add))])
        self.mine_head = theme.head(f"On This {DEVICE.title() if DEVICE != 'desktop PC' else 'PC'}", theme.SECTION)
        self.mine = ft.Column([self.mine_head, self.rows], spacing=14, tight=True)
        self.fit_head, self.grid = theme.head(READY, theme.SECTION), theme.Grid()
        self.none = theme.soft("", 15)
        self.full_head = ft.Column([theme.head(FULL, theme.SECTION), theme.soft(spill.NOTE, 14)], spacing=4, tight=True)
        self.full = theme.Grid()
        self.every = theme.quiet("", self.does(self.show_all), height=theme.TOUCH)
        self.cards: list[ModelCard] = []
        self.actions: list[Action] = []
        self._drawn: tuple | None = None
        self._rows: tuple | None = None
        self._match: object = None
        return [self.engine, ft.Row([self.total, self.more], vertical_alignment=ft.CrossAxisAlignment.CENTER),
                self.mine, self.blocked, self.pills, self.care, self.fit_head, self.none, self.grid, self.first,
                self.full_head, self.full, ft.Row([self.every], alignment=ft.MainAxisAlignment.CENTER)]

    def reflow(self) -> None:
        self._drawn = self._rows = None

    async def check(self) -> None:
        await self.control.run("l1", then_studio=True)

    async def choose(self, key: str) -> None:
        """Asking for the models without refusals is the same as their switch in the settings."""
        self.state.kind, self.state.more = key, False
        if key == UNFILTERED and not self.state.unfiltered:
            self.control.set_unfiltered(True)

    async def show_all(self) -> None:
        self.state.more = True

    async def add(self) -> None:
        files = await self.app.files.pick_files(dialog_title="Choose a model file", allowed_extensions=["gguf"],
                                                file_type=ft.FilePickerFileType.CUSTOM)
        if files and files[0].path:
            self.control.open_model(self.control.library.add_own(Path(files[0].path)))
            self.state.studio = THREAD

    def sync(self) -> None:
        state, found, library = self.state, self.control.found, self.control.library
        self.engine.visible = not engine_is_here()
        if state.match is not self._match:          # a new answer is always drawn anew
            self._match, self._drawn = state.match, None
        self.first.visible = state.match is None
        self.blocked.visible = state.match is not None and found is None
        if self.blocked.visible:
            self.blocked.content.controls[1].value = " ".join(state.match.lines)
        device = self.control.device
        fit, full = library.shelf(found, state.kind, self.control.where, device.ram_gb, device.vram_gb,
                                  state.unfiltered)
        whole = state.more or state.kind != ALL
        ready, rest = (fit, full) if whole else (fit[:MOST], full[:FEW])
        self.pills.show([*FILTERS.items(), (UNFILTERED, "Unfiltered")], state.kind)
        self.care.visible = state.kind == UNFILTERED
        self.every.visible = len(ready) + len(rest) < len(fit) + len(full)
        self.every.content = f"Show all {len(fit) + len(full)}"
        drawn = (tuple(ready), tuple(rest))
        if drawn != self._drawn:
            self._drawn = drawn
            old = {(card.action.name, card.data): card for card in self.cards}
            self.cards = [old.get((one.name, one)) or ModelCard(self.app, one, data=one) for one in [*ready, *rest]]
        width = self.app.page.width
        self.grid.show(self.cards[:len(ready)], width)
        self.full.show(self.cards[len(ready):], width)
        self.full_head.visible = self.full.visible = bool(full)
        self.none.visible = not fit
        self.none.value = self._nothing(state.kind) if self.none.visible else ""
        self._mine()
        for one in (*self.cards, *self.actions):
            one.sync()

    def _nothing(self, kind: str) -> str:
        library = self.control.library
        if kind in ("image", "video", "audio", "vision", "embed") and not library.runs(kind):
            return f"No {FILTERS[kind].lower()} engine runs on this system yet."
        return "Nothing of this kind fits into the fast memory right now. You can still try the ones below."

    def _mine(self) -> None:
        found = self.control.library.installed(self.control.karo_names())
        drawn = (self.narrow, tuple(found))
        if drawn != self._rows:
            self._rows, self.actions = drawn, []
            self.rows.controls = [self._row(one) for one in found]
        self.mine.visible = bool(found)
        free, count = self.control.library.free_gb, sum(not one.begun for one in found)
        room = f"{free:.0f} GB free" if free is not None else ""
        self.total.value = room if not found else (
            f"{count} model{'s' if count != 1 else ''}, {sum(one.size_gb for one in found if not one.own):.1f} GB "
            f"{on_this(KIND)}" + (f" · {room}" if room else ""))

    def _row(self, one) -> ft.Control:
        about = " · ".join(part for part in (told_size(one.size_gb * 1e9), "Your own file" if one.own else "", one.note)
                           if part)
        right: list[ft.Control] = []
        if one.can_open:
            self.actions.append(Action(self.app, one.name))
            right.append(self.actions[-1])
        else:                               # its engine doesn't run on this system
            right.append(theme.link("Uninstall", self.does(self.app.uninstall, one.name), color=theme.SOFT,
                                   height=theme.TOUCH))
        name = [theme.glyph(one.kind, accents(one.kind), 40),
                ft.Column([theme.head(one.title), theme.soft(about, 12)], spacing=2, expand=True, tight=True)]
        return ft.Container(ft.Column([ft.Row(name, spacing=12), ft.Row(right, alignment=ft.MainAxisAlignment.END)],
                                      spacing=6, tight=True) if self.narrow else ft.Row([*name, *right], spacing=12),
                            bgcolor=theme.RAISED, border_radius=theme.RADIUS, padding=14)
