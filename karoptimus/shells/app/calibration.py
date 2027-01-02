"""The one time that KarOptimus asks for something: a report by hand, or a star.

It stands only where something has just gone well, below a run without a FAIL and below the first quick answer of a
model. Somebody who closes it, shares or gives a star is never asked again. Nothing is sent from here. The person gets
a file, sees the page where it could go, and decides.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import flet as ft

from karoptimus.shells.app import asking, theme
from karoptimus.shells.app.space import SHARE

if TYPE_CHECKING:
    from karoptimus.shells.app.main import App


class Calibration(ft.Container):
    def __init__(self, app: App, first: Callable[[], str] | None = None):
        self.app, self._first = app, first or self._passed
        self.words = theme.body("")
        self.shared = theme.body("", visible=False)
        super().__init__(ft.Column([
            ft.Row([theme.head(asking.ASK, expand=True),
                    theme.small(ft.Icons.CLOSE, "Close, and don't ask again", app.does(self.close))],
                   vertical_alignment=ft.CrossAxisAlignment.START),
            self.words, self.shared, theme.body(asking.GROW, weight=ft.FontWeight.W_600),
            ft.Row([theme.primary(asking.BY_HAND, app.does(app.share_by_hand), ft.Icons.IOS_SHARE, height=theme.TOUCH),
                    theme.quiet(asking.STAR, app.does(app.star), height=theme.TOUCH)],
                   wrap=True, spacing=12, run_spacing=8),
            ft.Column([theme.soft(asking.RECEIPT, 12), theme.soft(asking.STAR_WHY, 12),
                       ft.Row([theme.link("See what a report holds ›", app.does(app.browse, SHARE), flush=True,
                                         height=theme.TOUCH)])], spacing=2, tight=True)], spacing=14, tight=True),
            key=ft.ScrollKey("calibration"), padding=theme.PADDING, border_radius=theme.RADIUS, visible=False,
            border=ft.Border.all(1, theme.LINE),
            gradient=ft.LinearGradient([theme.tint(theme.ACCENT, 0.10), theme.tint(theme.ACCENT, 0.02)],
                                       begin=ft.Alignment.TOP_LEFT, end=ft.Alignment.BOTTOM_RIGHT))

    def _passed(self) -> str:
        """Without the offline mode one test asked two public servers for the time, so then the word stays away."""
        return asking.PASSED.format(" offline" if self.app.control.state.offline else "")

    async def close(self) -> None:
        self.app.control.stop_asking(now=True)

    def show(self, wanted: bool) -> None:
        self.visible = wanted
        self.words.value = f"{self._first()} {asking.WHY}"
        shared = self.app.control.state.shared
        self.shared.value, self.shared.visible, self.words.visible = shared, bool(shared), not shared
