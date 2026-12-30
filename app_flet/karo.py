"""Karo: a conversation about this device. The map stands at its top, the lessons are one tap away until the talk
begins, and talking is as easy as writing. The facts behind every answer are one tap away too."""

import datetime

import flet as ft

from app_flet import lessons, look
from app_flet.microphone import Microphone
from app_flet.space import Shield, missing_engine
from app_flet.state import DEVICE, Line
from app_flet.studio import Action
from karoptimus.engine.diagnostics import engine_is_here
from karoptimus.karo import teacher, voice
from karoptimus.karo.diagrams import stations

STACKED = 600       # below this width of the window a card has its button below its words, and never beside them


class Karo:
    name = "karo"

    def __init__(self, app):
        self.app = app
        does = app.does
        self.shield = Shield()
        self.waits = ft.Row([look.soft("Connect to Wi-Fi to finish setup"),
                             look.link("Download on mobile data", does(app.set_up_now), height=look.TOUCH)], spacing=8,
                            run_spacing=0, wrap=True, visible=False, alignment=ft.MainAxisAlignment.CENTER)
        self.voice = look.small(ft.Icons.VOLUME_OFF_OUTLINED, "Read answers aloud", does(self.speak))
        self.name = look.head("Karo", 22, expand=True, no_wrap=True, overflow=ft.TextOverflow.CLIP)
        self.head = ft.Row([self.name, self.shield, self.voice], spacing=8,
                           vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self.none = look.card(
            look.head("Karo explains your health report"),
            look.body(f"Run a Quick Check first. It takes about 3 minutes. Then ask anything about this {DEVICE}."),
            ft.Row([look.primary("Run Quick Check", does(self.check), height=look.TOUCH)]), spacing=14)
        self.map = ft.Container()
        self.lines = ft.Column([], spacing=12, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.behind = look.quiet("", does(self.show_facts), height=look.TOUCH)
        self.based_on = self.behind.content = ft.Text("", size=14, weight=ft.FontWeight.W_500, no_wrap=True,
                                                             overflow=ft.TextOverflow.ELLIPSIS)
        self.behind.expand = self.behind.expand_loose = True        # as wide as its words, and never wider than the row
        self.behind_row = ft.Row([self.behind], visible=False)
        inner = ft.Column([self.none, self.map, self.lines, self.behind_row], spacing=16, tight=True,
                          horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.scroll = ft.Column([ft.Container(inner, max_width=look.READ, padding=ft.Padding.only(bottom=24))],
                                scroll=ft.ScrollMode.AUTO, expand=True, on_scroll=self.scrolled,
                                horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        self.chips = ft.Row([look.quiet(told, does(self.teach, key), height=look.TOUCH)
                             for key, told in teacher.LESSONS.items()], spacing=8, run_spacing=8)
        self.engine = missing_engine(app)
        self.get_told = look.body("")
        self.action: Action | None = None
        self.get = look.card(padding=16)
        self._stacked: bool | None = None
        self.words = ft.TextField(hint_text="Ask Karo", expand=True, filled=True, multiline=True,
                                  min_lines=1, max_lines=5, shift_enter=True, fill_color=look.RAISED_2,
                                  border=look.no_line(24),
                                  content_padding=ft.Padding.symmetric(vertical=14, horizontal=18),
                                  on_submit=does(self.ask), on_change=does(self.typed), max_length=2000,
                                  counter="")
        self.send = ft.IconButton(ft.Icons.ARROW_UPWARD, tooltip="Send", on_click=does(self.ask), width=look.TOUCH,
                                  height=look.TOUCH, bgcolor=look.ACCENT, icon_color=ft.Colors.ON_PRIMARY)
        self.mic = Microphone(app, self.words, lambda: "karo", orb=True)
        self.foot = ft.Container(ft.Column([self.chips, self.engine, self.waits, self.get, self.mic.card,
                                            ft.Row([self.words, self.mic.line, self.send, self.mic.face], spacing=8,
                                                   vertical_alignment=ft.CrossAxisAlignment.CENTER)], spacing=12,
                                           tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                                 max_width=look.READ, on_size_change=self.foot_grew)
        self._at_end = True
        self.glows = [look.glow(look.SAPPHIRE, look.SKY, left=-230, top=-230),
                      look.glow(look.EMERALD, look.SKY, right=-230, bottom=-230)]
        self.root = ft.Stack([*self.glows, ft.Container(ft.Column(
            [self.head, self.scroll, ft.Column([self.foot], tight=True,        # below the talk, and as wide as it
                                               horizontal_alignment=ft.CrossAxisAlignment.CENTER)],
            spacing=16, expand=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH), left=0, right=0, top=0, bottom=0)], expand=True,
            clip_behavior=ft.ClipBehavior.NONE)
        self._drawn: tuple = ()
        self._bubbles: dict[int, tuple[tuple, ft.Control]] = {}

    @property
    def state(self):
        return self.app.control.state

    # ---- Buttons ----

    async def check(self) -> None:
        await self.app.control.run("l1")

    async def show_facts(self) -> None:
        self.app.proof()

    async def typed(self) -> None:
        """The arrow is there as soon as there's something to send."""
        self.mic.spoke = self.mic.spoke and bool((self.words.value or "").strip())

    async def speak(self) -> None:
        self.app.control.tap_speaker()

    async def teach(self, key: str) -> None:
        self.app.control.teach(key)
        self.app.run(self.to_the_end)

    async def ask(self) -> None:
        question = (self.words.value or "").strip()
        if not question or self.state.asking:
            return
        self.words.value, by_mic, self.mic.spoke = "", self.mic.spoke, False
        self.app.run(self.to_the_end)
        await self.app.control.ask(question, by_mic)
        await self.to_the_end()

    def scrolled(self, event: ft.OnScrollEvent) -> None:
        self._at_end = event.pixels >= event.max_scroll_extent - 60

    async def foot_grew(self, _: ft.LayoutSizeChangeEvent) -> None:
        """A card opened above the field and took room. Whoever read the last line still sees all of it."""
        if self.state.chat and self._at_end:
            await self.to_the_end()

    def reflow(self) -> None:
        self._drawn, self._stacked = (), None
        self._bubbles.clear()

    async def to_the_end(self) -> None:
        """The newest line is the one that counts."""
        await self.scroll.scroll_to(offset=-1, duration=250)

    # ---- Drawing ----

    def sync(self) -> None:
        state, control = self.state, self.app.control
        ready, here = state.report is not None, engine_is_here()
        self.none.visible, self.map.visible = not ready, ready
        self.chips.visible = ready and not state.chat       # once the talk has begun, it has the room to itself
        narrow = self._narrow()             # sideways on a phone: on top of each other they took half the screen
        # The tab below says "Karo" already. Beside the shield the name would have room for two letters there.
        self.name.value = "" if (self.app.page.width or lessons.ROOM) < look.TINY else "Karo"
        self.chips.wrap, self.chips.scroll = not narrow, ft.ScrollMode.HIDDEN if narrow else None
        self.chips.alignment = ft.MainAxisAlignment.START if narrow else ft.MainAxisAlignment.CENTER
        self.none.content.controls[-1].controls[0].disabled = state.working is not None
        self.shield.show(control.fetching(), state.egress, "Karo while it answers")
        self.shield.visible = ready or self.shield.busy
        self.waits.visible = state.setup_waits
        aloud = state.speaking or voice.wanted(state.replies, False, state.voice)
        self.voice.icon = ft.Icons.VOLUME_UP_OUTLINED if aloud else ft.Icons.VOLUME_OFF_OUTLINED
        self.voice.icon_color = look.ACCENT if aloud else look.SOFT
        self.voice.tooltip = "Stop speaking" if state.speaking else "Answers are read aloud" if aloud else \
            "Read answers aloud"
        self.voice.visible = ready
        name, path = control.known_karo_model() if ready and here else ("", None)
        self.engine.visible = ready and not here
        self.get.visible = ready and here and path is None and not state.setup_waits
        if self.get.visible:
            self._offer(name)
        may_ask, free = ready and path is not None, not state.asking and state.working is None
        self.mic.sync(may_ask, free)
        self.words.visible = may_ask and not self.mic.open
        self.send.visible = self.words.visible and bool((self.words.value or "").strip() or not self.mic.face.visible)
        self.send.disabled = not free
        self._map()
        self._chat()
        awake, light = self.mic.open or state.asking or state.speaking, state.light
        for one in self.glows:
            one.opacity = (0.12 if awake else 0.06) if light else 0.22 if awake else 0.11

    def _narrow(self) -> bool:
        return (self.app.page.width or lessons.ROOM) < STACKED

    def _offer(self, name: str) -> None:
        if self.action is None or self.action.name != name:
            self.action = Action(self.app, name, both=False)
            size = self.app.control.library.entries[name]["size_bytes"] / 1e9
            self.get_told.value = f"Get Karo ready for your own questions. {size:.1f} GB, and it works offline."
            self._stacked = None
        stacked = self._narrow()
        if stacked != self._stacked:        # beside a wide row of buttons the words had room for one letter a line
            self._stacked = stacked
            told = self.get_told if stacked else ft.Container(self.get_told, expand=True)
            row = ft.Row([self.action], alignment=ft.MainAxisAlignment.END) if stacked else self.action
            self.get.content = ft.Column([told, row], spacing=10, tight=True,
                                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH) if stacked else \
                ft.Row([told, row], spacing=16)
        self.action.sync()

    def _map(self) -> None:
        drawn = (id(self.state.opened), self.state.light, lessons.map_width(self.app))
        if self.state.report and drawn != self._drawn:
            self._drawn = drawn
            found = stations(self.state.report, self.state.opened.telemetry)
            self.map.content = look.card(look.head("System Map"), ft.Row(
                [lessons.system_map(self.app, found)], alignment=ft.MainAxisAlignment.CENTER), padding=16)

    def _chat(self) -> None:
        chat = self.state.chat
        bubbles = {}
        for line in chat:
            key = (line.text, line.warning, tuple(line.chosen.items()), self.state.light,
                   self.state.asking and line is chat[-1], lessons.map_width(self.app) if line.lesson else 0)
            old = self._bubbles.get(id(line))
            bubbles[id(line)] = old if old and old[0] == key else (key, self._line(line))
        self._bubbles = bubbles
        self.lines.controls = [bubbles[id(line)][1] for line in chat]
        answered = any(line.who == "karo" and line.text for line in chat)
        self.behind_row.visible = answered
        if answered:
            self.based_on.value = f"Based on {self._which_check()} ›"

    def _which_check(self) -> str:
        """"Today" only if it was today."""
        begun = datetime.datetime.fromisoformat(self.state.report["run"]["started_utc"].replace("Z", "+00:00"))
        day = begun.astimezone().date()
        return "today's check" if day == datetime.date.today() else f"the check of {day.day} {day:%b}"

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
