"""Karo: a conversation about this computer. The map stands at its top, the lessons are one tap away, and whatever Karo
writes, the facts of the report stand below it."""

import flet as ft

from app_flet import lessons, look
from app_flet.microphone import Microphone
from app_flet.space import ON_PHONE, missing_engine
from app_flet.state import DEVICE, Line
from app_flet.studio import Action
from karoptimus.engine.diagnostics import engine_is_here
from karoptimus.karo import teacher
from karoptimus.karo.diagrams import stations
from karoptimus.karo.persona import TONES


class Karo:
    name = "karo"

    def __init__(self, app):
        self.app = app
        does = app.does
        self.tone = look.Segments([(tone.name, tone.label) for tone in TONES.values()], app.control.state.tone,
                                  lambda key: app.run(self.set_tone, key))
        self.shield = look.badge("0 bytes sent online", look.GOOD, ft.Icons.SHIELD_OUTLINED)
        self.free = look.quiet(f"Free {'' if ON_PHONE else 'GPU '}Memory", does(self.unload), ft.Icons.EJECT,
                               height=look.TOUCH)
        self.voice = look.small(ft.Icons.VOLUME_OFF_OUTLINED, "Read answers aloud", does(self.speak),
                                visible=not ON_PHONE)       # speech comes from another program
        self.head = ft.Row([look.head("Karo", 20), self.tone,
                            self.shield, self.free, self.voice], wrap=True, spacing=12, run_spacing=8,
                           vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self.none = look.card(
            look.head("Karo explains your health report", 20),
            look.body(f"Run a Quick Check first. It takes about 3 minutes. Then ask anything about this {DEVICE}."),
            ft.Row([look.primary("Run Quick Check", does(self.check), height=look.TOUCH)]), spacing=14)
        self.map = ft.Container()
        self.lines = ft.Column([], spacing=12, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.facts = ft.Column([], spacing=6, tight=True)
        inner = ft.Column([self.none, self.map, self.lines, self.facts], spacing=16, tight=True,
                          horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.scroll = ft.Column([ft.Container(inner, max_width=look.READ, padding=ft.Padding.only(bottom=8))],
                                scroll=ft.ScrollMode.AUTO, expand=True,
                                horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        self.chips = ft.Row([look.quiet(told, does(self.teach, key), height=look.TOUCH)
                             for key, told in teacher.LESSONS.items()], spacing=8, scroll=ft.ScrollMode.HIDDEN)
        self.engine = missing_engine(app)
        self.get_told = look.body("", expand=True)
        self.action: Action | None = None
        self.get = look.card(ft.Row([self.get_told, ft.Container()], spacing=16), padding=16)
        self.words = ft.TextField(hint_text="Ask Karo", expand=True, filled=True, multiline=True,
                                  min_lines=1, max_lines=5, shift_enter=True, fill_color=look.RAISED_2,
                                  border=look.no_line(24),
                                  content_padding=ft.Padding.symmetric(vertical=14, horizontal=18),
                                  on_submit=does(self.ask), max_length=2000, counter="")
        self.send = ft.IconButton(ft.Icons.ARROW_UPWARD, tooltip="Send", on_click=does(self.ask), width=look.TOUCH,
                                  height=look.TOUCH, bgcolor=look.ACCENT, icon_color=ft.Colors.ON_PRIMARY)
        self.mic = Microphone(app, self.words, lambda: "karo")
        self.foot = ft.Container(ft.Column([self.chips, self.engine, self.get, self.mic.card,
                                            ft.Row([self.words, self.mic.line, self.mic.button, self.send], spacing=8,
                                                   vertical_alignment=ft.CrossAxisAlignment.END)], spacing=12,
                                           tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                                 max_width=look.READ)
        self.root = ft.Column([self.head, self.scroll, ft.Row([ft.Container(self.foot, expand=True)],
                                                              alignment=ft.MainAxisAlignment.CENTER)], spacing=16,
                              expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self._drawn: tuple = ()
        self._bubbles: dict[int, tuple[tuple, ft.Control]] = {}

    @property
    def state(self):
        return self.app.control.state

    # ---- Buttons ----

    async def check(self) -> None:
        await self.app.control.run("l1")

    async def set_tone(self, key: str) -> None:
        self.app.control.set_tone(key)

    async def unload(self) -> None:
        await self.app.control.unload()

    async def speak(self) -> None:
        self.state.voice = not self.state.voice

    async def teach(self, key: str) -> None:
        self.app.control.teach(key)
        self.app.run(self.to_the_end)

    async def ask(self) -> None:
        question = (self.words.value or "").strip()
        if not question or self.state.asking:
            return
        self.words.value = ""
        self.app.run(self.to_the_end)
        await self.app.control.ask(question)
        await self.to_the_end()

    async def to_the_end(self) -> None:
        """The newest line is the one that counts."""
        await self.scroll.scroll_to(offset=-1, duration=250)

    # ---- Drawing ----

    def sync(self) -> None:
        state, control = self.state, self.app.control
        ready, here = state.report is not None, engine_is_here()
        self.tone.show([(tone.name, tone.label) for tone in TONES.values()], state.tone)
        self.none.visible, self.chips.visible, self.map.visible = not ready, ready, ready
        self.none.content.controls[-1].controls[0].disabled = state.working is not None
        proof = state.egress
        good = proof is None or proof["status"] == "OK"
        self.shield.visible = ready
        self.shield.content.controls[-1].value = ("0 bytes sent online" if good else
                                                  f"NIC-05: {look.WORDS[proof['status']]}")
        for piece in self.shield.content.controls:
            piece.color = look.GOOD if good else look.BAD
        self.shield.tooltip = f"NIC-05: {proof.get('told')}" if proof else \
            "NIC-05 looks for every connection of Karo while it answers."
        self.free.visible = state.karo_loaded or state.asking
        self.free.disabled = state.asking
        self.voice.icon = ft.Icons.VOLUME_UP_OUTLINED if state.voice else ft.Icons.VOLUME_OFF_OUTLINED
        self.voice.icon_color = look.ACCENT if state.voice else look.SOFT
        self.voice.visible = ready and not ON_PHONE
        name, path = control.known_karo_model() if ready and here else ("", None)
        self.engine.visible = ready and not here
        self.get.visible = ready and here and path is None
        if self.get.visible:
            self._offer(name)
        may_ask, free = ready and path is not None, not state.asking and state.working is None
        self.mic.sync(may_ask, free)
        self.words.visible = self.send.visible = may_ask and not self.mic.open
        self.send.disabled = not free
        self._map()
        self._chat()

    def _offer(self, name: str) -> None:
        if self.action is None or self.action.name != name:
            self.action = Action(self.app, name, both=False)
            size = self.app.control.library.entries[name]["size_bytes"] / 1e9
            self.get_told.value = f"Get Karo's voice to ask your own questions. {size:.1f} GB, and it works offline."
            self.get.content.controls[0].controls[1] = self.action
        self.action.sync()

    def _map(self) -> None:
        narrow = (self.app.page.width or lessons.ROOM) < lessons.ROOM
        drawn = (id(self.state.opened), self.state.light, narrow)
        if self.state.report and drawn != self._drawn:
            self._drawn = drawn
            found = stations(self.state.report, self.state.opened.telemetry)
            self.map.content = look.card(look.head("System Map"), ft.Row(
                [lessons.system_map(self.app, found)], alignment=ft.MainAxisAlignment.CENTER), padding=20)

    def _chat(self) -> None:
        chat = self.state.chat
        bubbles = {}
        for line in chat:
            key = (line.text, line.warning, tuple(line.chosen.items()), self.state.light,
                   self.state.asking and line is chat[-1])
            old = self._bubbles.get(id(line))
            bubbles[id(line)] = old if old and old[0] == key else (key, self._line(line))
        self._bubbles = bubbles
        self.lines.controls = [bubbles[id(line)][1] for line in chat]
        answered = any(line.who == "karo" and line.lesson is None and line.text for line in chat)
        self.facts.controls = [self._fact(fact) for fact in self.app.control.facts()] if answered else []

    @staticmethod
    def _fact(fact: str) -> ft.Control:
        """The verdict, or one test with a FAIL or a NOTE. The same words below every answer, in every tone."""
        status = fact.split(" ", 1)[0]
        told = look.soft(f"From the report: {fact}", 13, expand=True)
        return ft.Row([look.sign(status, 18), told] if status in ("FAIL", "NOTE") else [told],
                      vertical_alignment=ft.CrossAxisAlignment.START)

    def _line(self, line: Line) -> ft.Control:
        mine = line.who == "you"
        parts: list[ft.Control] = [ft.Text(line.text, size=15, selectable=True,
                                           color=ft.Colors.ON_PRIMARY if mine else None)] if line.text else [
            ft.Row([ft.ProgressRing(width=16, height=16, stroke_width=2, color=look.SOFT), look.soft("Thinking", 14)],
                   spacing=10, tight=True)]
        if line.warning:
            parts.append(ft.Row([look.sign("NOTE", 18), look.soft(line.warning, 12, expand=True)]))
        drawn = lessons.drawn(self.app, line)
        parts = [*drawn, *parts] if line.lesson and line.lesson.stations else [*parts, *drawn]
        return ft.Row([ft.Container(
            ft.Column(parts, tight=True, spacing=12), padding=ft.Padding.symmetric(vertical=12, horizontal=16),
            border_radius=20, max_width=520 if mine else 700, expand=True, expand_loose=True,
            bgcolor=look.ACCENT if mine else look.RAISED)],
            alignment=ft.MainAxisAlignment.END if mine else ft.MainAxisAlignment.START)
