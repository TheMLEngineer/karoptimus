"""What the three spaces have in common. A face is built once and stays. `sync` puts the state into it and changes
nothing else, so a text field keeps its cursor while numbers next to it move.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import flet as ft

from app_flet import look
from app_flet.control import install_line
from karoptimus.adapters import here
from karoptimus.engine import diagnostics

if TYPE_CHECKING:
    from app_flet.main import App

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
        return (self.app.page.width or look.WIDE) < look.WIDE

    @property
    def tiny(self) -> bool:
        return (self.app.page.width or look.WIDE) < look.TINY

    @property
    def hero_size(self) -> int:
        return look.HERO_NARROW if (self.app.page.width or look.WIDE) < look.BREAKS[0] else look.HERO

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
        plain = look.badge("0 bytes sent online", look.GOOD, ft.Icons.SHIELD_OUTLINED)
        super().__init__(plain.content, padding=plain.padding, border_radius=plain.border_radius, bgcolor=plain.bgcolor,
                         animate=ft.Animation(300, ft.AnimationCurve.EASE_OUT))
        self.icon, self.words = self.content.controls
        self.busy = False

    def show(self, fetching: tuple[bool, float] | None, proof: dict | None, whom: str) -> None:
        self.busy, bad = fetching is not None, bool(proof) and proof["status"] != "OK"
        if bad:
            words, color = f"NIC-05: {look.WORDS[proof['status']]}", look.BAD
        elif fetching:
            first, share = fetching
            words, color = f"{'Setting up your experience' if first else 'Downloading'}… {share:.0%}", look.ACCENT
        else:
            words, color = "0 bytes sent online", look.GOOD
        self.words.value, self.words.color, self.icon.color, self.bgcolor = words, color, color, look.tint(color)
        self.icon.icon = ft.Icons.DOWNLOADING if fetching and not bad else ft.Icons.SHIELD_OUTLINED
        self.tooltip = f"NIC-05: {proof.get('told')}" if proof else f"NIC-05 looks for every connection of {whom}."


def to_copy(app: App, name: str, told: str, line: str, after: str) -> ft.Container:
    """The one line that brings what an installation from the source lacks. A finished app never needs it."""
    async def copy() -> None:
        await app.clipboard.set(line)
        app.toast("Copied. Paste it into a terminal.")
    return look.card(look.head(name), look.body(told), look.copied_line(line, app.does(copy)), look.soft(after))


def missing_card(app: App) -> ft.Control | None:
    """A run without a graphics card is no failure. It says what's probably missing."""
    found = diagnostics.missing_graphics(app.control.state.report)
    return to_copy(app, "No graphics card was found", *found, "All other tests ran as always.") if found else None


def missing_engine(app: App) -> ft.Control:
    """Friendly words in place of an ImportError."""
    return to_copy(app, "This installation holds no AI engine",
                   "It checks hardware only. This line adds the engine. It's free and needs no account.",
                   install_line(), "The apps from karoptimus.com bring it along.")
