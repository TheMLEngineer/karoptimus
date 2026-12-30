"""The button that listens, for every field where somebody writes to an AI.

A tap on it turns the field into a recording: a line that moves with the voice, the time, a cross and a tick. The first
tap ever shows one calm card instead, because the model for it has to come first. It's a one-time download, and it's
chosen for the machine, so nobody has to know what a model is.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import flet as ft

from app_flet import look, talk
from app_flet.library import told_size
from app_flet.space import ON_PHONE
from app_flet.state import DEVICE

if TYPE_CHECKING:
    from app_flet.main import App

ORB = 56                            # points, for a thumb
LOWEST, HIGHEST = 4, 28             # of a bar
MANY, FEW = 56, 16                  # bars
BESIDE, EACH = 200, 6               # points: what stands beside them in a narrow window, and what one of them takes
SAID = {talk.OPENING: "Opening the microphone", talk.LISTENING: "Listening", talk.WRITING: "Writing it down"}


class Microphone:
    """`face`, which holds `button`, stands beside the field, `line` in place of it, and `card` above it."""

    def __init__(self, app: App, field: ft.TextField, place: Callable[[], str], orb: bool = False):
        """`orb`: the large round one with a ring of light, where talking comes before writing."""
        self.app, self.field, self._place, self._offered = app, field, place, False
        self.spoke = False                  # what stands in the field came from the microphone, at least in part
        self.button = ft.IconButton(ft.Icons.MIC_NONE_ROUNDED, tooltip=talk.TITLE, on_click=app.does(self.tap),
                                    width=look.TOUCH, height=look.TOUCH, bgcolor=look.RAISED_2, icon_color=look.INK,
                                    visible=False)
        self.face: ft.Control = self.button
        if orb:
            self.button.icon_size, self.button.width, self.button.height = 26, ORB - 5, ORB - 5
            self.face = ft.Container(self.button, width=ORB, height=ORB, border_radius=ORB / 2, visible=False,
                                     alignment=ft.Alignment.CENTER, gradient=ft.SweepGradient(
                                         colors=[look.SAPPHIRE, look.SKY, look.EMERALD, look.SAPPHIRE]),
                                     shadow=ft.BoxShadow(blur_radius=18, color=look.tint(look.SKY, 0.35)))
        self.bars = [ft.Container(width=3, height=LOWEST, border_radius=2, bgcolor=look.ACCENT,
                                  animate=ft.Animation(90, ft.AnimationCurve.LINEAR)) for _ in range(MANY)]
        self.wave = ft.Row(self.bars, spacing=3, alignment=ft.MainAxisAlignment.END, expand=3,
                           vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self.ring = ft.ProgressRing(width=16, height=16, stroke_width=2, color=look.SOFT)
        self.said = look.soft("", 14, expand=1, no_wrap=True)
        self.time = ft.Text("0:00", size=14, font_family="monospace", color=look.INK)
        self.tick = ft.IconButton(ft.Icons.CHECK_ROUNDED, tooltip="Done", on_click=app.does(self.done),
                                  width=look.TOUCH, height=look.TOUCH, bgcolor=look.ACCENT,
                                  icon_color=ft.Colors.ON_PRIMARY)
        self.line = ft.Container(ft.Row([
            look.small(ft.Icons.CLOSE_ROUNDED, "Cancel", app.does(self.cancel), icon_color=look.INK), self.ring,
            self.said, self.wave, self.time, self.tick], spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER), bgcolor=look.RAISED_2, border_radius=look.TOUCH / 2,
            expand=True, visible=False)
        self.get = look.primary("Get", app.does(self.fetch), height=look.TOUCH)
        self.later = look.link("Not now", app.does(self.close), color=look.SOFT, height=look.TOUCH)
        self.stop = look.link("Cancel", app.does(self.halt), height=look.TOUCH)
        self.share = ft.ProgressBar(value=None, bar_height=6, border_radius=3, bgcolor=look.RAISED_2,
                                    semantics_label="Download")
        self.how, self.size = look.body(talk.WHY), look.soft("", 13)
        self.honest = look.soft(talk.HONEST, 13)
        self.sign = ft.Container(ft.Icon(ft.Icons.MIC_NONE_ROUNDED, size=24, color=look.ACCENT), width=44, height=44,
                                 border_radius=22, bgcolor=look.tint(look.ACCENT), alignment=ft.Alignment.CENTER)
        self.card = ft.Container(ft.Row([
            self.sign, ft.Column([look.head(talk.TITLE), self.how, self.honest, self.share,
                       ft.Row([self.size, self.stop, self.later, self.get], spacing=6, wrap=True, run_spacing=4,
                              vertical_alignment=ft.CrossAxisAlignment.CENTER)],
                      spacing=8, tight=True, expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)],
            spacing=16, vertical_alignment=ft.CrossAxisAlignment.START), padding=20, border_radius=look.RADIUS,
            bgcolor=look.RAISED, visible=False)

    @property
    def talk(self) -> talk.Talk:
        return self.app.control.talk

    @property
    def open(self) -> bool:
        """This very field is being spoken into."""
        return bool(self.talk.phase) and self.talk.place == self._place()

    # ---- Taps ----

    async def tap(self) -> None:
        if not self.talk.ready:
            self._offered = True
            if ON_PHONE:                    # takes the cursor, so the keyboard goes away: the card needs its room
                await self.button.focus()
            return
        self._offered = False
        await self.app.control.fall_silent()        # or it would write down what Karo is saying
        if said := await self.talk.listen(self._place()):
            self.field.value = talk.joined(self.field.value or "", said, self.field.max_length)
            self.spoke = True
            if self.app.control.place == self._place() and not ON_PHONE:    # there a keyboard would cover it all
                self.app.sync()             # first the field has to be back. Then it can take the cursor
                await self.field.focus()

    async def done(self) -> None:
        self.talk.enough()

    async def cancel(self) -> None:
        self.talk.cancel()

    async def fetch(self) -> None:
        await self.app.get(self.talk.model)

    async def halt(self) -> None:
        self.app.control.cancel_get(self.talk.model)

    async def close(self) -> None:
        self._offered = False

    # ---- Drawing ----

    def sync(self, wanted: bool, free: bool = True) -> None:
        """`wanted`: the field is there. `free`: nothing else of this place is at work."""
        phase = self.talk.phase if self.open else talk.OFF
        self.button.visible = self.face.visible = wanted and self.talk.possible and not phase
        self.button.disabled = not free or bool(self.talk.phase)
        self.line.visible = bool(phase)
        self._offer(wanted and self._offered and self.talk.possible and not phase)
        if not phase:
            return
        listening = phase == talk.LISTENING
        self.wave.visible = self.time.visible = self.tick.visible = listening
        narrow = (self.app.page.width or look.WIDE) < look.WIDE
        self.ring.visible, self.said.visible = not listening, not (listening and narrow)
        self.said.value = SAID[phase]
        if listening:
            seconds = int(self.talk.seconds)
            self.time.value = f"{seconds // 60}:{seconds % 60:02d}"
            self.time.color = look.WARM if self.talk.nearly_over else look.INK
            count = min(MANY, max(FEW, int((self.app.page.width - BESIDE) / EACH))) if narrow else MANY
            heights = talk.bars(self.talk.levels, count)
            for place, bar in enumerate(self.bars):
                bar.visible = place >= MANY - count
                if bar.visible:
                    bar.height = LOWEST + (HIGHEST - LOWEST) * heights[place - MANY + count]

    def _offer(self, wanted: bool) -> None:
        self.card.visible = wanted
        if not wanted:
            return
        library, name = self.app.control.library, self.talk.model
        order, ready = library.getting(name), self.talk.ready
        self.how.value = talk.READY if ready else talk.WHY
        self.honest.visible = not order and not ready
        self.sign.visible = (self.app.page.width or look.WIDE) >= look.WIDE
        self.share.visible = self.stop.visible = bool(order)
        self.get.visible, self.later.visible = not order and not ready, not order
        self.later.content = "Close" if ready else "Not now"
        self.size.visible = not ready
        if order:
            self.share.value = order.share if order.now else None
            self.size.value = ("Paused during the check" if library.paused else "Waiting" if not order.now else
                               f"{order.share:.0%} of {told_size(order.size)}")
        elif not ready:
            self.size.value = (f"One download of {told_size(library.to_fetch(name))}, chosen for this {DEVICE}. "
                               "Then it works offline.")
