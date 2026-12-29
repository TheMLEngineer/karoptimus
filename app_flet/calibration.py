"""The one time that KarOptimus asks for something: a report by hand, or a star.

It stands only where something has just gone well, below a run without a FAIL and below the first quick answer of a
model. Somebody who closes it, shares or gives a star is never asked again. Nothing is sent from here. The person gets
a file, sees the page where it could go, and decides.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import flet as ft

from app_flet import asking, look
from app_flet.space import SHARE
from karoptimus.engine import diagnostics

if TYPE_CHECKING:
    from app_flet.main import App


class Calibration(ft.Container):
    def __init__(self, app: App, first: Callable[[], str] | None = None):
        self.app, self._first = app, first or self._passed
        tenths = ft.Row([ft.Container(height=6, border_radius=3, expand=1,
                                      bgcolor=look.ACCENT if number < diagnostics.MACHINES else look.tint(look.INK))
                         for number in range(diagnostics.MACHINES_WANTED)], spacing=4)
        self.words = look.body("")
        self.shared = look.body("", visible=False)
        super().__init__(ft.Column([
            ft.Row([look.head(asking.ASK, 20, expand=True),
                    look.small(ft.Icons.CLOSE, "Close, and don't ask again", app.does(self.close))],
                   vertical_alignment=ft.CrossAxisAlignment.START),
            ft.Column([tenths, look.soft(asking.BAR)], spacing=8, tight=True),
            self.words, self.shared,
            ft.Row([look.primary(ft.Text(asking.BY_HAND, text_align=ft.TextAlign.CENTER), app.does(app.share_by_hand),
                                 min_height=look.TOUCH),
                    look.quiet(asking.STAR, app.does(app.star), height=look.TOUCH)],
                   wrap=True, spacing=12, run_spacing=8),
            ft.Column([look.soft(asking.RECEIPT, 12), look.soft(asking.STAR_WHY, 12),
                       ft.Row([look.link("See what a report holds ›", app.does(app.browse, SHARE), flush=True,
                                         height=look.TOUCH)])], spacing=2, tight=True)], spacing=14, tight=True),
            key=ft.ScrollKey("calibration"), padding=look.PADDING, border_radius=look.RADIUS, visible=False,
            border=ft.Border.all(1, look.LINE),
            gradient=ft.LinearGradient([look.tint(look.ACCENT, 0.10), look.tint(look.ACCENT, 0.02)],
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
