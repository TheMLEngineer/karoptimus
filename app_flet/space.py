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

    def build(self) -> list[ft.Control]:
        raise NotImplementedError

    def sync(self) -> None:
        raise NotImplementedError

    def does(self, action: Callable, *arguments) -> Callable:
        return self.app.does(action, *arguments)


def to_copy(app: App, name: str, told: str, line: str, after: str) -> ft.Container:
    """The one line that brings what an installation from the source lacks. A finished app never needs it."""
    async def copy() -> None:
        await app.clipboard.set(line)
        app.control.state.message = "Copied. Paste it into a terminal, then open KarOptimus again."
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
