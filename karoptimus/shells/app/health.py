"""The Health space: one button, then a ring that fills, then the answer at a glance."""

import datetime
import time

import flet as ft

from karoptimus.contracts.types import NOT_COMPARED, Measurement
from karoptimus.engine import overview, reading, reference
from karoptimus.shells.app import theme
from karoptimus.shells.app.calibration import Calibration
from karoptimus.shells.app.models_view import ModelCard
from karoptimus.shells.app.space import ON_PHONE, Face, missing_card
from karoptimus.shells.app.state import DEVICE, QUICK_SHORT


def greeting(hour: int, first_time: bool) -> str:
    if first_time:
        return f"Hi. Let's see how this {DEVICE} is doing."
    day = "morning" if 5 <= hour < 12 else "afternoon" if 12 <= hour < 18 else "evening"
    return f"Good {day}. Ready when you are."


def when(started_utc: str) -> str:
    """The time of a run in the clock of the person."""
    told = datetime.datetime.fromisoformat(started_utc.replace("Z", "+00:00")).astimezone()
    days = (datetime.datetime.now().astimezone().date() - told.date()).days
    day = {0: "today", 1: "yesterday"}.get(days, f"{told.day} {told:%B}" + ("" if days < 300 else f" {told.year}"))
    return f"{day}, {told:%H:%M}"


def engineering_note(one: Measurement) -> ft.Control:
    """A calm sentence for everybody. Whoever wants to know more opens the line below it."""
    note = one.engineering_note
    missing = "Not compared yet" if note.technical_reason.startswith(NOT_COMPARED) else "Unavailable"
    rows = [("Why", note.technical_reason), ("Source", one.source_driver), ("Used instead", note.fallback_used),
            *([("What you can do", note.remediation)] if note.remediation else [])]
    inside = ft.Column([ft.Column([theme.soft(name, 12), ft.Text(told, size=13, selectable=True)],
                                  spacing=2, tight=True)
                        for name, told in rows if told], spacing=10, tight=True,
                       horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
    return ft.Container(ft.Column([
        ft.Row([theme.sign("NOT_CHECKED", 22), theme.head(one.name, 14, expand=True), theme.soft(missing)],
               spacing=10),
        theme.soft(note.user_summary, 14), theme.folded("Engineering Note", "", inside)], spacing=8, tight=True,
        horizontal_alignment=ft.CrossAxisAlignment.STRETCH), padding=ft.Padding.symmetric(horizontal=16, vertical=10))


class Idle(Face):
    name = "idle"

    def build(self) -> list[ft.Control]:
        middle = ft.MainAxisAlignment.CENTER
        self.above = ft.Container(height=20)
        self.hello = theme.hero("", text_align=ft.TextAlign.CENTER)
        self.last = theme.soft("", 14, text_align=ft.TextAlign.CENTER)
        self.rings = ft.ResponsiveRow([], spacing=4, run_spacing=16)
        self.before = ft.Container(ft.Column([self.rings, self.last], spacing=16, tight=True,
                                             horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                                   padding=ft.Padding.symmetric(vertical=20, horizontal=8),
                                   border_radius=theme.RADIUS, bgcolor=theme.RAISED, ink=True,
                                   on_click=self.does(self.show_last), tooltip="Show the last report")
        self.start = theme.primary("Run Quick Check", self.does(self.quick), large=True, height=60)
        self.more = theme.link("More checks ›", lambda _: self.app.more_checks())
        self.pulse = ft.Container(visible=False)
        self._drawn: tuple = ()
        return [
            self.above, ft.Row([theme.monogram(76)], alignment=middle),
            self.hello, self.before,
            ft.Column([ft.Row([self.start], alignment=middle),
                       theme.soft(QUICK_SHORT, 14, text_align=ft.TextAlign.CENTER),
                       ft.Row([self.more], alignment=middle)], spacing=8, tight=True,
                      horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
            self.pulse]

    async def quick(self) -> None:
        await self.control.run("l1")

    async def show_last(self) -> None:
        self.control.show_mine()

    def sync(self) -> None:
        state = self.state
        self.hello.value = greeting(time.localtime().tm_hour, state.first_time)
        self.hello.style, self.above.visible = theme.large(self.hero_size), not self.narrow
        self.start.disabled = self.busy
        self.before.visible = state.mine is not None
        drawn = (id(state.mine), state.light, id(state.pulse), self.busy, self.narrow, self.tiny, self.tight)
        if drawn == self._drawn:
            return
        self._drawn = drawn
        if state.mine:
            report = state.mine.report
            self.rings.controls = theme.rings(overview.rings(report), state.light, self.narrow, 84, self.tiny,
                                              self.tight)
            self.last.value = f"Last check: {when(report['run']['started_utc'])}"
        self.pulse.visible = state.pulse is not None
        self.pulse.content = self._pulse(state.pulse) if state.pulse else None

    def _pulse(self, done: dict) -> ft.Control:
        """What the 30 seconds found, in one line, and a button for each part that has drifted."""
        drifted = [name.replace("_", " ") for name in done.get("drift", [])]
        parts = [name for part in done.get("retest", []) if (name := self.control.part_named(part))]
        first = done.get("starts_on_record", 0) <= 1
        told = (f"Worse than on its best day: {', '.join(drifted)}." if drifted else
                "This was the first start on record. The next one is compared with it." if first else
                "As good as on its best day.")
        return theme.card(ft.Row([theme.sign("NOTE" if drifted else "OK"), theme.head("Startup Pulse", expand=True),
                                 theme.soft(f"{done['seconds']:.0f} s")], spacing=12), theme.body(told),
                         *([ft.Row([theme.quiet(f"Check {part}", self.does(self.app.run_part, part),
                                               disabled=self.busy) for part in parts], wrap=True)] if parts else []))


class Live(Face):
    name = "live"

    def build(self) -> list[ft.Control]:
        middle = ft.MainAxisAlignment.CENTER
        self.ring = ft.ProgressRing(value=None, width=208, height=208, stroke_width=12, color=theme.ACCENT,
                                    bgcolor=theme.RAISED_2, stroke_cap=ft.StrokeCap.ROUND,
                                    semantics_label="Progress of the check")
        self.share = theme.hero("", 44)
        self.title = theme.soft("", 14, text_align=ft.TextAlign.CENTER)
        self.step = theme.hero("", theme.SECTION, text_align=ft.TextAlign.CENTER)
        self.asked = theme.badge("", theme.WARM, ft.Icons.PAN_TOOL_OUTLINED)
        self.asked_row = ft.Row([self.asked], alignment=middle, visible=False)
        self.zones = theme.Grid()
        self.cards: dict[str, theme.GlanceCard] = {}
        self.stop = theme.quiet("Cancel", self.does(self.cancel), height=theme.TOUCH, width=140)
        self.stay = theme.soft("Keep KarOptimus on the screen, or the check stops.", 13,
                              text_align=ft.TextAlign.CENTER, visible=ON_PHONE)
        return [
            ft.Container(height=12), self.title,
            ft.Row([ft.Stack([self.ring, ft.Container(self.share, alignment=ft.Alignment.CENTER, width=208,
                                                      height=208)], width=208, height=208)], alignment=middle),
            self.step, self.asked_row, self.zones, ft.Row([self.stop], alignment=middle), self.stay]

    async def cancel(self) -> None:
        self.control.cancel()

    def sync(self) -> None:
        working = self.state.working
        if not working:
            return
        self.title.value = working.title
        self.ring.value = working.share or None
        self.share.value = f"{working.share:.0%}" if working.share else ""
        self.step.value = working.step
        self.asked_row.visible = bool(working.asked)
        self.asked.content.controls[-1].value = working.asked
        self.stop.disabled = working.cancelling
        found = working.zones()
        keys = [one.key for one in found]
        if keys != list(self.cards):
            self.cards = {one.key: self.cards.get(one.key) or theme.GlanceCard(one) for one in found}
        self.zones.show(list(self.cards.values()), self.app.page.width)
        for one in found:
            self.cards[one.key].show(one)


class Result(Face):
    name = "result"

    def build(self) -> list[ft.Control]:
        self.when = theme.soft("", 14, expand=True)
        self.top = ft.Row([theme.small(ft.Icons.ARROW_BACK, "Back to the start", self.does(self.leave)), self.when])
        self.word, self.headline = ft.Container(), theme.hero("")
        self.behind = theme.soft("", 14)
        self.rings = ft.ResponsiveRow([], spacing=4, run_spacing=16)
        self.notes = ft.Column([], spacing=0, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.rings_card = theme.card(self.rings, self.notes, padding=ft.Padding.symmetric(vertical=24, horizontal=8))
        self.no_card = ft.Container()
        self.look_at = ft.Container()
        self.grid, self.fits = theme.Grid(), theme.Grid()
        self.glances: list[theme.GlanceCard] = []
        self.cards: list[ModelCard] = []
        self.fits_told = theme.soft("")
        self.all_ai = theme.link("Explore all in AI Studio ›", self.does(self.explore), flush=True)
        self.ai = ft.Column([ft.Row([theme.title("Ready for Your Machine"), self.all_ai], wrap=True,
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN), self.fits_told, self.fits],
                            spacing=12, tight=True)
        self.calibration = Calibration(self.app)
        self._drawn: tuple = ()
        self._offered: list | None = None
        return [
            self.top,
            ft.Column([self.word, self.headline, self.behind], spacing=12, tight=True),
            self.rings_card,
            self.no_card, self.look_at, self.grid, self.calibration, self.ai,
            ft.Row([theme.quiet("Ask Karo", self.does(self.karo), ft.Icons.FORUM_OUTLINED, height=theme.TOUCH),
                    theme.link("Inspect Engineering Proof ›", lambda _: self.app.proof())], wrap=True, spacing=16,
                   run_spacing=8, alignment=ft.MainAxisAlignment.CENTER)]

    async def leave(self) -> None:
        self.state.showing = False

    async def karo(self) -> None:
        self.control.show("karo")

    async def explore(self) -> None:
        self.control.show("studio")

    def sync(self) -> None:
        state = self.state
        if not state.report:
            return
        self._sync_ai()
        self.calibration.show(state.is_mine and self.control.may_ask)
        self.grid.show(self.glances, self.app.page.width)
        drawn = (id(state.opened), state.light, self.narrow, self.tiny, self.tight)
        if drawn == self._drawn:
            return
        self._drawn, report = drawn, state.report
        made_up = any("SYNTHETIC" in (test.get("adapter") or "") for test in report["tests"])
        self.when.value = ("Example with made-up values" if made_up else when(report["run"]["started_utc"])
                           if self._is_from_here() else f"Another computer: {report['machine']['cpu']}")
        word, tone = overview.word(report)
        self.word.content = ft.Row([theme.badge(word, *theme.STATUS[tone])])
        self.headline.value, self.behind.value = state.headline()
        self.behind.visible = bool(self.behind.value)
        self.rings.controls = theme.rings(state.rings(), state.light, self.narrow, tiny=self.tiny, tight=self.tight)
        self.notes.controls = [engineering_note(one) for one in state.blocked()]
        self.notes.visible = bool(self.notes.controls)
        self.headline.style = theme.large(self.hero_size)
        self.no_card.content = missing_card(self.app)
        self.no_card.visible = self.no_card.content is not None
        cards = state.cards()
        self.glances = [theme.GlanceCard(one) for one in cards]
        self.grid.show(self.glances, self.app.page.width)
        self.grid.visible = bool(cards)
        self._to_look_at()

    def _is_from_here(self) -> bool:
        return self.control._from_here(self.state.report)

    def _to_look_at(self) -> None:
        """One line for each finding that isn't the usual heat, with what was measured. A tap tells what it means and
        what to do."""
        machine, rules = reference.of_report(self.state.report), self.control.rules()
        calm = self.state.calm()
        found = [(test, told) for test, told in self.control.to_do() if not (calm and test["id"] == "COOL-03")]
        told_of = {test["id"]: reading.of_test(test, rules.get(test["id"], {}), machine) for test, _ in found}
        lines = [ft.ListTile(leading=theme.sign(test["status"], 26), title=theme.body(test["name"]),
                             subtitle=theme.soft(told_of[test["id"]].told if told_of[test["id"]] else
                                                "Needs attention" if test["status"] == "FAIL" else "Worth knowing"),
                             trailing=ft.Icon(ft.Icons.CHEVRON_RIGHT, color=theme.SOFT), min_height=56,
                             content_padding=ft.Padding.symmetric(horizontal=8),
                             shape=ft.RoundedRectangleBorder(radius=12),
                             on_click=lambda _, test=test, told=told: self.app.advice(test, told))
                 for test, told in found]
        self.look_at.visible = bool(lines)
        self.look_at.content = theme.card(*lines, spacing=2, padding=12) if lines else None

    def _sync_ai(self) -> None:
        state = self.state
        offered = self.control.library.three(self.control.found) if state.mine and self._is_from_here() else []
        if offered != self._offered:
            self._offered = offered
            self.cards = [ModelCard(self.app, one, True) for one in offered]
        self.fits.show(self.cards, self.app.page.width)
        blocked = state.match is not None and state.match.match is None and self._is_from_here()
        self.fits_told.value = state.match.lines[0] if blocked and state.match.lines else ""
        self.fits_told.visible = bool(self.fits_told.value)
        self.all_ai.visible = not blocked
        self.ai.visible = bool(offered) or blocked
        for card in self.cards:
            card.sync()
