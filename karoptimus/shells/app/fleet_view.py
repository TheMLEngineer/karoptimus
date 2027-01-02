"""A fleet in the Health space, behind the switch at the top: how many nodes are fine, and which ones to look at."""

import json

import flet as ft

from karoptimus.runtime.fleet import count_of, plain
from karoptimus.shells.app import theme
from karoptimus.shells.app.health import when
from karoptimus.shells.app.space import Face
from karoptimus.shells.app.state import on_this

SIGNS = {"PASS": "OK", "NOTE": "NOTE", "FAIL": "FAIL", "UNAVAILABLE": "NOT_CHECKED"}
WORDS = {"PASS": "No problem found", "NOTE": "Worth knowing", "FAIL": "Needs attention",
         "UNAVAILABLE": "Not checked"}
MOST = 60           # cards at once. The others stand behind a button


def told(one: dict) -> str:
    why = json.loads(one["note_json"] or "{}").get("user_summary") or ""
    if one["value"] is None:
        return plain(why or one["name"])
    if one["unit"] == "bool":
        return plain(f"{one['name']}: {'OK' if one['value'] else 'not OK'}")
    return plain(f"{one['name']}: {one['value']:g}{'' if one['unit'] == 'count' else ' ' + one['unit']}. {why}".strip())


class Fleet(Face):
    name = "fleet"

    def build(self) -> list[ft.Control]:
        self.title, self.last = theme.hero(""), theme.soft("", 14)
        self.counts = ft.Row([], wrap=True, spacing=8, run_spacing=8)
        self.grid = theme.Grid()
        self.cards: list[ft.Control] = []
        self.every = theme.quiet("", self.does(self.show_all), height=theme.TOUCH)
        self._drawn: tuple | None = None
        self._all = False
        return [ft.Column([self.title, self.last, self.counts], spacing=12, tight=True), self.grid,
                ft.Row([self.every], alignment=ft.MainAxisAlignment.CENTER),
                ft.Row([theme.quiet("Ask Karo", self.does(self.karo), ft.Icons.FORUM_OUTLINED, height=theme.TOUCH)],
                       alignment=ft.MainAxisAlignment.CENTER),
                theme.soft(f"Each server was asked over SSH, and its answers stay {on_this('device')}. Nothing runs on "
                           "the servers after that.", 13, text_align=ft.TextAlign.CENTER)]

    async def karo(self) -> None:
        self.control.show("karo")

    async def show_all(self) -> None:
        self._all = True

    def sync(self) -> None:
        nodes = self.state.nodes
        drawn = (self.state.scope, tuple(row.run_id for row, _ in nodes), self._all, self.narrow)
        if drawn != self._drawn:
            if self._drawn and self._drawn[0] != self.state.scope:
                self._all = False
            self._drawn = drawn
            self.title.value = dict(self.state.scopes).get(self.state.scope, self.state.scope)
            self.title.style = theme.large(self.hero_size)
            self.last.value = f"{count_of(len(nodes))} · last check {when(max(row.ts_utc for row, _ in nodes))}" \
                if nodes else "No node was checked yet"
            counted = {verdict: sum(row.verdict == verdict for row, _ in nodes) for verdict in WORDS}
            self.counts.controls = [theme.badge(f"{count} · {WORDS[verdict]}", *theme.STATUS[SIGNS[verdict]])
                                    for verdict, count in counted.items() if count]
            self.cards = [self._card(row, odd) for row, odd in (nodes if self._all else nodes[:MOST])]
            self.every.visible, self.every.content = len(self.cards) < len(nodes), f"Show all {len(nodes)}"
        self.grid.show(self.cards, self.app.page.width)

    def _card(self, row, odd: list[dict]) -> ft.Control:
        lines = [theme.soft(told(one), 13) for one in odd[:4]] or [theme.soft(WORDS[row.verdict], 13)]
        return theme.card(ft.Row([theme.sign(SIGNS[row.verdict], 24), theme.head(plain(row.hostname), expand=True),
                                  theme.soft(row.rack_id or "", 13)], spacing=10), *lines, spacing=8, padding=16)
