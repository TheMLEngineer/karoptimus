"""How Karo's lessons look in the window: the map, the three steps of a finding, and the quiz."""

from typing import TYPE_CHECKING

import flet as ft

from karoptimus.karo import diagrams, teacher
from karoptimus.shells.app import theme

if TYPE_CHECKING:
    from karoptimus.shells.app.main import App
    from karoptimus.shells.app.state import Line

ROOM = 900          # from this width of the window on, the map goes in rows of three


def map_width(app: "App") -> int:
    """What the window has room for, beside the borders of the cards around it. So nothing is ever cut off."""
    return int(min(max(240, (app.page.width or 390) - 72), 680))


def system_map(app: "App", stations: tuple[diagrams.Station, ...]) -> ft.Control:
    tall = (app.page.width or ROOM) < ROOM
    return ft.Container(theme.drawing(diagrams.svg(stations, theme.ink(app.control.state.light), tall),
                                     diagrams.label(stations), fit=ft.BoxFit.CONTAIN),
                        width=min(map_width(app), 420) if tall else map_width(app), alignment=ft.Alignment.CENTER)


def inner(*parts: ft.Control, spacing: int = 10) -> ft.Control:
    """A card inside a message, so a step lighter than the message itself."""
    return theme.card(*parts, spacing=spacing, padding=16, bgcolor=theme.RAISED_2)


def _step(name: str, told: str, icon: ft.IconData, color: str) -> ft.Control:
    return ft.Row([ft.Container(ft.Icon(icon, size=18, color="#000000"), width=32, height=32, border_radius=16,
                                bgcolor=color, alignment=ft.Alignment.CENTER),
                   ft.Column([ft.Text(name, weight=ft.FontWeight.W_600), ft.Text(told, selectable=True)], spacing=2,
                             expand=True)], spacing=12, vertical_alignment=ft.CrossAxisAlignment.START)


def _card(card: teacher.Card) -> ft.Control:
    color = theme.STATUS[card.status][0]
    down = ft.Container(ft.Icon(ft.Icons.ARROW_DOWNWARD, size=18, color=theme.SOFT), padding=ft.Padding.only(left=7))
    return inner(ft.Row([theme.sign(card.status), ft.Text(card.title, weight=ft.FontWeight.W_600, expand=True)],
                            spacing=10),
                     _step("Cause", card.cause, ft.Icons.SEARCH, color), down,
                     _step("Effect", card.effect, ft.Icons.BOLT, color), down,
                     _step("Fix", card.fix, ft.Icons.BUILD_OUTLINED, theme.GOOD), spacing=6)


def _question(app: "App", line: "Line", number: int, question: teacher.Question) -> ft.Control:
    chosen = line.chosen.get(number)

    async def answer(place: int) -> None:
        line.chosen.setdefault(number, place)       # the first answer counts

    def button(place: int, told: str) -> ft.Control:
        shown = chosen is not None and place in (chosen, question.right)
        icon = (ft.Icons.CHECK_CIRCLE if place == question.right else ft.Icons.CANCEL) if shown else None
        color = (theme.GOOD if place == question.right else theme.BAD) if shown else None
        return ft.OutlinedButton(told, icon=icon, icon_color=color, height=theme.TOUCH,
                                 on_click=app.does(answer, place))
    parts: list[ft.Control] = [
        ft.Text(f"{number + 1}. {question.text}", weight=ft.FontWeight.W_600),
        ft.Row([button(place, told) for place, told in enumerate(question.answers)], wrap=True, spacing=8,
               run_spacing=8)]
    if chosen is not None:
        parts.append(ft.Text(("Right. " if chosen == question.right else "Not quite. ") + question.because))
    return inner(*parts)


def drawn(app: "App", line: "Line") -> list[ft.Control]:
    """What stands below the words of a lesson."""
    lesson = line.lesson
    if lesson is None:
        return []
    parts: list[ft.Control] = [system_map(app, lesson.stations)] if lesson.stations else []
    parts += [_card(card) for card in lesson.cards]
    parts += [_question(app, line, number, question) for number, question in enumerate(lesson.questions)]
    if lesson.questions and len(line.chosen) == len(lesson.questions):
        right = sum(line.chosen[number] == question.right for number, question in enumerate(lesson.questions))
        parts.append(ft.Text(f"{right} of {len(lesson.questions)} right. "
                             + ("You know your machine." if right == len(lesson.questions) else
                                "Now you know a bit more about your machine."), weight=ft.FontWeight.W_600))
    return parts
