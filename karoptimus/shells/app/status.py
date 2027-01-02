"""What runs right now, in one line at the top of every page, with Pause and Stop. Nothing runs: no line.

    news(control)  ->  News("Downloading Gemma 4 E2B", 0.43, may_pause=True, held=False)

Beside it stands the switch between this machine and a fleet. It only exists for somebody who has a fleet.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import flet as ft

from karoptimus.shells.app import theme

if TYPE_CHECKING:
    from karoptimus.shells.app.control import Control
    from karoptimus.shells.app.main import App


@dataclass(frozen=True)
class News:
    text: str
    share: float | None = None
    may_pause: bool = False
    held: bool = False
    stop: Callable[[], object] | None = None


def news(control: Control) -> News | None:
    """The one thing that matters most: a check, then an AI, then a download, because the first two make it wait."""
    state, library = control.state, control.library
    if state.working:
        return News(state.working.step, state.working.share, stop=None if state.working.cancelling else control.cancel)
    if state.asking:
        return News("Karo is answering", stop=control.stop_karo)
    if tab := control.desk.busy:
        if tab.modality in ("image", "video"):
            engine = "Image Engine" if tab.modality == "image" else "Video Engine"
            told = f"Creating your {tab.modality}" if tab.share else f"Switching to {engine}…"
            return News(told, tab.share, stop=lambda: control.desk.stop(tab))
        return News(f"{tab.title}: {tab.said or 'at work'}", tab.share, stop=lambda: control.desk.stop(tab))
    waiting = [one for one in library.queue if not one.cancelled]
    if not waiting:
        return None
    first = waiting[0]
    setup, share = control.fetching() or (False, 0.0)
    if setup:
        return News("Setting up your experience", share, True, library.held, lambda: control.cancel_get(first.name))
    more = f" and {len(waiting) - 1} more" if len(waiting) > 1 else ""
    return News(f"{'Paused' if library.held else 'Downloading'}: {first.title}{more}", first.share, True, library.held,
                lambda: control.cancel_get(first.name))


class StatusPill(ft.Container):
    def __init__(self, app: App):
        self.app, self._news = app, None
        self.ring = ft.ProgressRing(width=16, height=16, stroke_width=2, color=theme.ACCENT)
        self.words = ft.Text("", size=13, weight=ft.FontWeight.W_500, no_wrap=True, expand=True, expand_loose=True,
                             overflow=ft.TextOverflow.ELLIPSIS)
        self.share = theme.soft("", 13)         # of its own, so a long name never pushes it out
        self.pause = theme.small(ft.Icons.PAUSE_ROUNDED, "Pause", app.does(self._pause))
        self.stop = theme.small(ft.Icons.STOP_ROUNDED, "Stop", app.does(self._stop))
        buttons = ft.Row([self.pause, self.stop], spacing=0, tight=True)
        super().__init__(ft.Row([self.ring, self.words, self.share, buttons], spacing=10, tight=True),
                         visible=False, bgcolor=theme.RAISED_2, border_radius=theme.TOUCH / 2,
                         padding=ft.Padding.only(left=16, right=2), max_width=460)

    async def _pause(self) -> None:
        library = self.app.control.library
        library.hold(not library.held)

    async def _stop(self) -> None:
        if self._news and self._news.stop:
            self._news.stop()

    def sync(self) -> None:
        self._news = told = news(self.app.control)
        self.visible = told is not None
        if told is None:
            return
        self.words.value, self.share.value = told.text, f"{told.share:.0%}" if told.share else ""
        self.share.visible = bool(told.share)
        self.ring.value = told.share if told.held or told.share else None
        self.pause.visible, self.stop.visible = told.may_pause, told.stop is not None
        self.pause.icon = ft.Icons.PLAY_ARROW_ROUNDED if told.held else ft.Icons.PAUSE_ROUNDED
        self.pause.tooltip = "Go on" if told.held else "Pause"


class ScopeSwitcher(ft.PopupMenuButton):
    """`This Machine ▾`. A person with one machine never sees it."""

    def __init__(self, app: App):
        self.app, self._shown = app, None
        self.word = ft.Text("", size=14, weight=ft.FontWeight.W_600, no_wrap=True)
        super().__init__(visible=False, tooltip="Which machines", bgcolor=theme.RAISED_2, content=ft.Container(
            ft.Row([self.word, ft.Icon(ft.Icons.ARROW_DROP_DOWN, size=20)], spacing=2, tight=True),
            height=theme.TOUCH, padding=ft.Padding.only(left=16, right=8), bgcolor=theme.RAISED,
            border_radius=theme.TOUCH / 2))

    async def _pick(self, scope: str) -> None:
        self.app.control.set_scope(scope)

    def sync(self) -> None:
        scopes = self.app.control.state.scopes
        self.visible = len(scopes) > 1
        names = dict(scopes)
        self.word.value = names.get(self.app.control.state.scope, "This Machine")
        shown = (tuple(scopes), self.app.control.state.scope)
        if self.visible and shown != self._shown:
            self._shown = shown
            self.items = [ft.PopupMenuItem(name, checked=key == shown[1], on_click=self.app.does(self._pick, key))
                          for key, name in scopes]
