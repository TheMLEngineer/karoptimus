"""What the three spaces have in common. A face is built once and stays. `sync` puts the state into it and changes
nothing else, so a text field keeps its cursor while numbers next to it move.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import flet as ft

from karoptimus.adapters import here
from karoptimus.engine import diagnostics
from karoptimus.shells.app import theme
from karoptimus.shells.app.control import install_line

if TYPE_CHECKING:
    from karoptimus.shells.app.main import App

ON_PHONE = here.NAME == "android"
LICENSE = "Source-Available · Free for Personal Use (PolyForm-Noncommercial-1.0.0)"
SHARE = "https://github.com/TheMLEngineer/karoptimus/blob/main/docs/CONTRIBUTE_REPORT.md"


class Face:
    """One page of a space. It scrolls, and its lines never get wider than people like to read."""
    name = ""
    wide = 980

    def __init__(self, app: App):
        self.app = app
        inner = ft.Column(self.build(), spacing=24, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, tight=True)
        self.root: ft.Control = ft.Column(
            [ft.Container(inner, max_width=self.wide, padding=ft.Padding.only(top=8, bottom=40))],
            scroll=ft.ScrollMode.AUTO, expand=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER)

    @property
    def state(self):
        return self.app.control.state

    @property
    def control(self):
        return self.app.control

    @property
    def busy(self) -> bool:
        return self.state.working is not None or self.state.asking

    @property
    def narrow(self) -> bool:
        return (self.app.page.width or theme.WIDE) < theme.WIDE

    @property
    def tiny(self) -> bool:
        return (self.app.page.width or theme.WIDE) < theme.TINY

    @property
    def tight(self) -> bool:
        """The sidebar leaves too little room for six things in a row."""
        return (self.app.page.width or theme.WIDE) < 960

    @property
    def hero_size(self) -> int:
        return theme.HERO_NARROW if (self.app.page.width or theme.WIDE) < theme.BREAKS[0] else theme.HERO

    def reflow(self) -> None:
        """The window has another shape now. What was drawn for the old one is drawn again with the next `sync`."""
        self._drawn = None

    def build(self) -> list[ft.Control]:
        raise NotImplementedError

    def sync(self) -> None:
        raise NotImplementedError

    def does(self, action: Callable, *arguments) -> Callable:
        return self.app.does(action, *arguments)


class Shield(ft.Container):
    """What goes online, in one line. Green only when nothing does. While something is fetched it says so instead."""

    def __init__(self):
        plain = theme.badge("0 bytes sent online", theme.GOOD, ft.Icons.SHIELD_OUTLINED)
        super().__init__(plain.content, padding=plain.padding, border_radius=plain.border_radius, bgcolor=plain.bgcolor,
                         animate=ft.Animation(300, ft.AnimationCurve.EASE_OUT))
        self.icon, self.words = self.content.controls
        self.busy = False

    def show(self, fetching: tuple[bool, float] | None, proof: dict | None, whom: str) -> None:
        self.busy, bad = fetching is not None, bool(proof) and proof["status"] != "OK"
        if bad:
            words, color = f"NIC-05: {theme.WORDS[proof['status']]}", theme.BAD
        elif fetching:
            first, share = fetching
            words, color = f"{'Setting up your experience' if first else 'Downloading'}… {share:.0%}", theme.ACCENT
        else:
            words, color = "0 bytes sent online", theme.GOOD
        self.words.value, self.words.color, self.icon.color, self.bgcolor = words, color, color, theme.tint(color)
        self.icon.icon = ft.Icons.DOWNLOADING if fetching and not bad else ft.Icons.SHIELD_OUTLINED
        self.tooltip = f"NIC-05: {proof.get('told')}" if proof else f"NIC-05 looks for every connection of {whom}."


def to_copy(app: App, name: str, told: str, line: str, after: str) -> ft.Container:
    """The one line that brings what an installation from the source lacks. A finished app never needs it."""
    async def copy() -> None:
        await app.clipboard.set(line)
        app.toast("Copied. Paste it into a terminal.")
    return theme.card(theme.head(name), theme.body(told), theme.copied_line(line, app.does(copy)), theme.soft(after))


def missing_card(app: App) -> ft.Control | None:
    """A run without a graphics card is no failure. It says what's probably missing."""
    found = diagnostics.missing_graphics(app.control.state.report)
    return to_copy(app, "No graphics card was found", *found, "All other tests ran as always.") if found else None


def missing_engine(app: App) -> ft.Control:
    """Friendly words in place of an ImportError."""
    return to_copy(app, "This installation holds no AI engine",
                   "It checks hardware only. This line adds the engine. It's free and needs no account.",
                   install_line(), "The apps from karoptimus.com bring it along.")
