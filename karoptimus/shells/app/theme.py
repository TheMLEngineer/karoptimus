"""The colours, the type and the small pieces of the window. Every space takes them from here, so they look like one.

Black canvas, calm cards, one blue button. A status is never told by colour alone: a sign or a word stands next to it.
All colours are roles of the theme, so a switch to the light look needs no new drawing. Only the small SVG drawings
have to be told which look is on.
"""

from collections.abc import Callable, Sequence

import flet as ft

from karoptimus.engine import glance as glances
from karoptimus.engine import reference
from karoptimus.engine.glance import Glance
from karoptimus.engine.overview import Ring, shown
from karoptimus.report import mark, visuals

# ---- Tokens ----

RAIL = 210                  # points. The bar at the side of tablets and computers
SIDEBAR, CANVAS, CARD, CARD_2 = "#0d0d0f", "#000000", "#141416", "#1c1c1e"
BLUE, GREEN, YELLOW, RED = "#2997ff", "#30d158", "#ffd60a", "#ff453a"
INK_1, INK_2, HAIRLINE = "#f5f5f7", "#8e8e93", "#14ffffff"      # the last one is white at 8%
HINT = "#1c212b"            # behind the words of a tooltip, in both looks
RADIUS, PADDING, GAP = 18, 24, 16
WIDE, TALL = 720, 480       # from this size on the spaces stand at the side. A phone has them at the bottom
BREAKS = (600, 992, 1440)   # where a layout may change: phone, tablet, laptop, large screen
TINY = 360                  # the smallest phones
TOUCH = 48                  # a finger needs this much, in dp. Material Design and Android's own checks ask for it
READ = 760                  # no column of text is wider

INK, SOFT = ft.Colors.ON_SURFACE, ft.Colors.ON_SURFACE_VARIANT
ACCENT, GOOD, WARM, BAD = ft.Colors.PRIMARY, ft.Colors.TERTIARY, ft.Colors.SECONDARY, ft.Colors.ERROR
FLOOR, RAISED, RAISED_2 = ft.Colors.SURFACE, ft.Colors.SURFACE_CONTAINER_LOW, ft.Colors.SURFACE_CONTAINER_HIGH
SIDE, LINE = ft.Colors.SURFACE_CONTAINER_LOWEST, ft.Colors.OUTLINE_VARIANT
STATUS = {"OK": (GOOD, ft.Icons.CHECK), "NOTE": (WARM, ft.Icons.PRIORITY_HIGH), "FAIL": (BAD, ft.Icons.CLOSE),
          "NOT_CHECKED": (SOFT, ft.Icons.REMOVE)}
WORDS = {"OK": "OK", "NOTE": "Note", "FAIL": "Failed", "NOT_CHECKED": "Not checked"}
SIGNS = {glances.FASTER: (GOOD, ft.Icons.ARROW_UPWARD), glances.BETTER: (GOOD, ft.Icons.ARROW_UPWARD),
         glances.ON_TARGET: (GOOD, ft.Icons.CHECK), glances.MEASURED: (SOFT, ft.Icons.CIRCLE_OUTLINED),
         glances.PEAK: (WARM, ft.Icons.LOCAL_FIRE_DEPARTMENT_OUTLINED),
         glances.BELOW: (WARM, ft.Icons.ARROW_DOWNWARD), glances.ATTENTION: (BAD, ft.Icons.PRIORITY_HIGH)}
QUICK = ft.Animation(220, ft.AnimationCurve.EASE_OUT)


def themes() -> tuple[ft.Theme, ft.Theme]:
    """Light and dark. The window begins dark, and the settings have a switch for bright places."""
    light = ft.ColorScheme(
        primary="#0059b3", on_primary="#ffffff", secondary="#7a4f00", on_secondary="#ffffff", tertiary="#14702f",
        on_tertiary="#ffffff", error="#b51b16", on_error="#ffffff", surface="#ffffff", on_surface="#1d1d1f",
        on_surface_variant="#636368", surface_container_lowest="#f5f5f7", surface_container_low="#f5f5f7",
        surface_container="#ffffff", surface_container_high="#e8e8ed", surface_container_highest="#e8e8ed",
        outline="#86868b", outline_variant="#1f000000", secondary_container="#e8e8ed",
        on_secondary_container="#1d1d1f")
    dark = ft.ColorScheme(
        primary=BLUE, on_primary="#000000", secondary=YELLOW, on_secondary="#000000", tertiary=GREEN,
        on_tertiary="#000000", error=RED, on_error="#000000", surface=CANVAS, on_surface=INK_1,
        on_surface_variant=INK_2, surface_container_lowest=SIDEBAR, surface_container_low=CARD,
        surface_container=CARD, surface_container_high=CARD_2, surface_container_highest="#2c2c2e",
        outline="#636366", outline_variant=HAIRLINE, secondary_container="#2c2c2e", on_secondary_container=INK_1)
    # On a desktop Flutter makes everything smaller by itself. But there are laptops that people touch.
    hint = ft.TooltipTheme(
        text_style=ft.TextStyle(size=13, color="#ffffff"), wait_duration=400,
        padding=ft.Padding.symmetric(horizontal=12, vertical=8),
        decoration=ft.BoxDecoration(bgcolor=HINT, border_radius=8, border=ft.Border.all(1, HAIRLINE)))
    size = {"use_material3": True, "tooltip_theme": hint, "visual_density": ft.VisualDensity.STANDARD,
            "material_tap_target_size": ft.MaterialTapTargetSize.PADDED}
    return ft.Theme(color_scheme=light, **size), ft.Theme(color_scheme=dark, **size)


def tint(color: str, share: float = 0.14) -> str:
    return ft.Colors.with_opacity(share, color)


# ---- Type ----

MONO = "monospace"
SAPPHIRE, SKY, EMERALD = "#2997ff", "#5ac8fa", "#30d158"      # the glow of Karo, out of our own sign


HERO, HERO_NARROW, SECTION, CARD_HEAD, TAB = 32, 26, 22, 17, 11       # body is 15, and what stands behind it 13


def large(size: int) -> ft.TextStyle:
    """Large type sits tighter than small type."""
    return ft.TextStyle(size=size, weight=ft.FontWeight.W_700, letter_spacing=-0.6, height=1.15)


def hero(text: str, size: int = HERO, **more) -> ft.Text:
    return ft.Text(text, style=large(size), **more)


def title(text: str, **more) -> ft.Text:
    return hero(text, SECTION, **more)


def head(text: str, size: int = CARD_HEAD, **more) -> ft.Text:
    return ft.Text(text, size=size, weight=ft.FontWeight.W_600, **more)


def body(text: str, **more) -> ft.Text:
    return ft.Text(text, size=15, **more)


def soft(text: str, size: int = 13, **more) -> ft.Text:
    return ft.Text(text, size=size, color=SOFT, **more)


def licensed(before: str, name: str, page: str, size: int = 12) -> ft.Text:
    """Under which license a model comes, with the way to its text. It stands beside every button that fetches one."""
    told = ft.TextStyle(decoration=ft.TextDecoration.UNDERLINE if page else None)
    return soft(before, size, spans=[ft.TextSpan(name, style=told, url=page or None,
                                                 semantics_label=f"License: {name}")])


# ---- Drawings out of karoptimus/report. The page of a report shows the same ones ----

def glow(color: str, soft_color: str, corner: ft.Alignment) -> ft.Container:
    """A soft light out of a corner of the page. It fills no more than the page, so nothing of it lies anywhere else.
    It takes no tap, and its strength moves slowly when Karo listens or speaks."""
    return ft.Container(width=460, height=460, ignore_interactions=True, opacity=0.06,
                        animate_opacity=ft.Animation(600, ft.AnimationCurve.EASE_IN_OUT),
                        gradient=ft.RadialGradient(colors=[color, tint(soft_color, 0.35), tint(soft_color, 0.0)],
                                                   stops=[0.0, 0.45, 1.0], center=corner, radius=0.95))


def ambient() -> tuple[ft.Stack, list[ft.Container]]:
    """The layer behind every page, and its two lights."""
    corners = ((SAPPHIRE, ft.Alignment.TOP_RIGHT), (EMERALD, ft.Alignment.BOTTOM_RIGHT))
    lights = [glow(color, SKY, corner) for color, corner in corners]
    return ft.Stack([ft.Container(light, alignment=corner, left=0, right=0, top=0, bottom=0, ignore_interactions=True)
                     for light, (_, corner) in zip(lights, corners, strict=True)], expand=True), lights


def drawing(svg: str, told: str = "", **more) -> ft.Image:
    named = svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
    return ft.Image(src=named.encode("utf-8"), semantics_label=told or None, exclude_from_semantics=not told, **more)


def monogram(size: int) -> ft.Image:
    return drawing(mark.tile(), "KarOptimus", width=size, height=size)


def ink(light: bool) -> dict[str, str]:
    """The colours of a drawing. It can't ask the theme, so it's told which one is on."""
    return visuals.LIGHT if light else visuals.DARK


def rings(found: Sequence[Ring], light: bool, narrow: bool, size: int = 104, tiny: bool = False,
          tight: bool = False) -> list[ft.Control]:
    """The verdicts of the groups of tests, side by side. On a phone the words below them are in the tooltip. A group
    that this check didn't touch has no ring, because an empty one looks like a fault. `tiny`: two in a row, or their
    names would be cut. `tight`: three, for a phone or a tablet with the sidebar."""
    found = shown(list(found))
    row = 2 if tiny else 3 if (narrow or tight) and len(found) > 4 else max(1, len(found))
    middle = {"text_align": ft.TextAlign.CENTER}
    return [ft.Container(ft.Column([
        drawing(visuals.ring(one, ink(light)), f"{one.name}: {one.told}", width=60 if narrow else size,
                height=60 if narrow else size),
        head(one.name, 12 if narrow else 15, no_wrap=narrow, **middle),
        *([] if narrow else [soft(one.told, 12, **middle)])],
        spacing=4, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER), alignment=ft.Alignment.CENTER,
        tooltip=one.told if narrow else None, col=12 // row) for one in found]


def glyph(kind: str, accents: tuple[str, ...], size: int = 44) -> ft.Image:
    return drawing(visuals.glyph(kind, accents), width=size, height=size)


# ---- Buttons. All of them are pills, and one place has one blue pill ----

def _style(color: str | None, ground: str | None, large: bool) -> ft.ButtonStyle:
    return ft.ButtonStyle(
        color=color, bgcolor=ground, shape=ft.StadiumBorder(), elevation=0,
        text_style=ft.TextStyle(size=17 if large else 15, weight=ft.FontWeight.W_600),
        padding=ft.Padding.symmetric(vertical=2, horizontal=30 if large else 18))      # more, and a label gets cut


def primary(text: str, on_click: Callable | None = None, icon: ft.IconData | None = None, large: bool = False,
            **more) -> ft.FilledButton:
    return ft.FilledButton(text, icon=icon, on_click=on_click, style=_style(None, None, large), **more)


def quiet(text: str, on_click: Callable | None = None, icon: ft.IconData | None = None, danger: bool = False,
          **more) -> ft.FilledButton:
    """A grey pill: for everything beside the one thing."""
    return ft.FilledButton(text, icon=icon, on_click=on_click, style=_style(BAD if danger else INK, RAISED_2, False),
                           **more)


def link(text: str, on_click: Callable | None = None, icon: ft.IconData | None = None, color: str = ACCENT,
         flush: bool = False, **more) -> ft.TextButton:
    """`flush`: it begins exactly where the text above it begins."""
    return ft.TextButton(text, icon=icon, on_click=on_click, style=ft.ButtonStyle(
        color=color, text_style=ft.TextStyle(size=15, weight=ft.FontWeight.W_500),
        shape=ft.RoundedRectangleBorder(radius=8) if flush else ft.StadiumBorder(),
        padding=ft.Padding.all(0) if flush else None), **more)


def small(icon: ft.IconData, told: str, on_click: Callable | None = None, **more) -> ft.IconButton:
    return ft.IconButton(icon, tooltip=told, on_click=on_click, icon_size=20, icon_color=more.pop("icon_color", SOFT),
                         width=TOUCH, height=TOUCH, **more)


def no_line(radius: int) -> ft.OutlineInputBorder:
    """A field that is only a rounded surface."""
    return ft.OutlineInputBorder(border_radius=radius, side=ft.BorderSide(0, ft.Colors.TRANSPARENT))


class Segments(ft.Container):
    """One choice out of a few, all of them in sight, like the switch at the top of a Mac window."""

    def __init__(self, names: Sequence[tuple[str, str]], chosen: str, on_pick: Callable[[str], None],
                 scroll: bool = False, side: int = 16, size: int = 14, equal: int | None = None):
        """`equal`: each choice is this wide, whatever its word is."""
        self.equal = equal
        self._on_pick, self.buttons, self._side, self._size = on_pick, {}, side, size
        self.row = ft.Row([], spacing=2, tight=True, scroll=ft.ScrollMode.HIDDEN if scroll else None)
        super().__init__(self.row, bgcolor=RAISED, border_radius=26, padding=2)
        self.show(names, chosen)

    def show(self, names: Sequence[tuple[str, str]], chosen: str) -> None:
        if [key for key, _ in names] != list(self.buttons):
            self.buttons = {key: ft.TextButton(name, height=TOUCH, on_click=lambda _, key=key: self._on_pick(key))
                            for key, name in names}
            self.row.controls = list(self.buttons.values())
        for key, button in self.buttons.items():
            on = key == chosen
            button.style = ft.ButtonStyle(color=INK if on else SOFT, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST if on
                                          else ft.Colors.TRANSPARENT, shape=ft.StadiumBorder(),
                                          text_style=ft.TextStyle(size=self._size, weight=ft.FontWeight.W_600),
                                          padding=ft.Padding.symmetric(horizontal=self._side))
            button.tooltip = "Shown now" if on else None
            button.width = self.equal


# ---- Cards ----

class Grid(ft.Column):
    """Cards in one, two or three columns. The cards of one line are equally high, so their buttons stand in a line."""

    def __init__(self, gap: int = GAP):
        super().__init__([], spacing=gap, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self._gap, self._shown = gap, None

    def show(self, cards: Sequence[ft.Control], width: float | None) -> None:
        page = width or 0
        room = page - RAIL if page >= WIDE else page
        columns = 3 if room >= BREAKS[1] - RAIL and page >= BREAKS[1] else 2 if page >= BREAKS[0] and room >= 550 else 1
        shown = (columns, [id(card) for card in cards])
        if shown == self._shown:
            return
        self._shown = shown
        for card in cards:
            card.expand = 1
        self.controls = [ft.Row([*cards[at:at + columns],
                                 *(ft.Container(expand=1) for _ in range(at + columns - len(cards)))],
                                spacing=self._gap, intrinsic_height=True,
                                vertical_alignment=ft.CrossAxisAlignment.STRETCH)
                         for at in range(0, len(cards), columns)]


def card(*controls: ft.Control, spacing: int = 10, padding: ft.PaddingValue = PADDING, **more) -> ft.Container:
    return ft.Container(content=ft.Column(list(controls), spacing=spacing, tight=True), padding=padding,
                        border_radius=RADIUS, bgcolor=more.pop("bgcolor", RAISED), **more)


def sign(status: str, size: int = 22) -> ft.Container:
    color, icon = STATUS[status]
    return ft.Container(content=ft.Icon(icon, size=size * 0.68, color=ft.Colors.SURFACE), width=size, height=size,
                        border_radius=size / 2, bgcolor=color, alignment=ft.Alignment.CENTER)


def badge(text: str, color: str = SOFT, icon: ft.IconData | None = None, tooltip: str | None = None) -> ft.Container:
    """A word on a breath of its own colour."""
    return ft.Container(ft.Row([*([ft.Icon(icon, size=14, color=color)] if icon else []),
                                ft.Text(text, size=12, weight=ft.FontWeight.W_600, color=color)], spacing=5,
                               tight=True),
                        padding=ft.Padding.symmetric(vertical=5, horizontal=10), border_radius=20, tooltip=tooltip,
                        bgcolor=tint(color))


def verdict(pill: str) -> ft.Container:
    color, icon = SIGNS[pill]
    return badge(pill, color, icon)


class Bar(ft.Container):
    """The scale of a number: the usual range in green, and a dot for this machine. The same places as on the page."""

    def __init__(self, one: Glance):
        self.dot = ft.Container(width=14, height=14, border_radius=7, border=ft.Border.all(2, RAISED),
                                animate_align=QUICK, align=ft.Alignment(0, 0))
        self.range = ft.Row(spacing=0, height=6)
        super().__init__(ft.Stack([
            ft.Container(self.range, height=6, border_radius=3, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
                         align=ft.Alignment(0, 0), clip_behavior=ft.ClipBehavior.ANTI_ALIAS), self.dot], height=18),
            height=18)
        self._drawn: tuple | None = None
        self.show(one)

    def show(self, one: Glance) -> None:
        if one.ideal_pos != self._drawn or not self.range.controls:
            self._drawn = one.ideal_pos
            low, high = one.ideal_pos or (0.0, 0.0)
            parts = [(round(1000 * low), None), (round(1000 * (high - low)), tint(GOOD, 0.45)),
                     (round(1000 * (1 - high)), None)]
            self.range.controls = [ft.Container(expand=share, bgcolor=color) for share, color in parts if share > 0]
        self.dot.bgcolor = SIGNS[one.verdict_pill][0]
        self.dot.align = ft.Alignment(2 * one.actual_pos - 1, 0)


class GlanceCard(ft.Container):
    """A big number, its place on the bar, one word, and what is usual. Never a paragraph."""

    def __init__(self, one: Glance, **more):
        self.name, self.number = soft(""), ft.Text("", style=ft.TextStyle(
            size=28, weight=ft.FontWeight.W_700, letter_spacing=-0.5))
        self.bar, self.word, self.expected = Bar(one), ft.Container(), soft("", 12)
        super().__init__(ft.Column([self.name, self.number, self.bar,
                                    ft.Row([self.word, self.expected], spacing=10, run_spacing=6, wrap=True,
                                           vertical_alignment=ft.CrossAxisAlignment.CENTER)], spacing=8, tight=True),
                         bgcolor=RAISED, border_radius=RADIUS, padding=20, **more)
        self._word = ""
        self.show(one)

    def show(self, one: Glance) -> None:
        self.name.value, self.number.value, self.expected.value = one.label, one.actual_text, one.expected_text
        if one.verdict_pill != self._word:
            self._word, self.word.content = one.verdict_pill, verdict(one.verdict_pill)
        self.bar.show(one)


def meter(share: float, told: str, color: str = ACCENT) -> ft.Column:
    """How much of something is taken."""
    return ft.Column([ft.ProgressBar(value=min(1.0, max(0.0, share)), bar_height=6, border_radius=3, color=color,
                                     bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST, semantics_label=told),
                      soft(told, 12)], spacing=6, tight=True)


def switch_line(label: str, switch: ft.Switch, told: str = "") -> ft.ListTile:
    """A switch whose words may take more than one line. A tap on the words counts too."""
    return ft.ListTile(trailing=switch, title=body(label), subtitle=soft(told) if told else None, toggle_inputs=True,
                       content_padding=ft.Padding.all(0), horizontal_spacing=12)


def line_to(icon: ft.IconData, name: str, told: str, on_click: Callable | None, after: str = "") -> ft.ListTile:
    """A line of a sheet that leads somewhere."""
    return ft.ListTile(leading=ft.Icon(icon, color=ACCENT), title=body(name), subtitle=soft(told) if told else None,
                       trailing=ft.Row([*([soft(after)] if after else []),
                                        ft.Icon(ft.Icons.CHEVRON_RIGHT, color=SOFT)], tight=True, spacing=4),
                       on_click=on_click, content_padding=ft.Padding.symmetric(horizontal=8), min_height=56,
                       shape=ft.RoundedRectangleBorder(radius=12))


def copied_line(line: str, copy: Callable) -> ft.Container:
    """Something to copy, with its button. It breaks onto more lines instead of running out of a phone."""
    return ft.Container(ft.Column([ft.Text(line, size=13, font_family=MONO, selectable=True),
                                   quiet("Copy", copy, ft.Icons.CONTENT_COPY)], spacing=8, tight=True),
                        padding=14, border_radius=12, bgcolor=RAISED_2)


def sheet(name: str, content: list[ft.Control], close: Callable, wide: int = 560) -> ft.AlertDialog:
    """A sheet in front of the window. Esc, `Done` and a tap beside it close it. A long one scrolls below its name."""
    return ft.AlertDialog(
        title=head(name, SECTION), content=ft.Container(ft.Column(content, spacing=14, tight=True), width=wide),
        scrollable=True, actions=[link("Done", close, height=TOUCH)], bgcolor=RAISED, elevation=0,
        shape=ft.RoundedRectangleBorder(radius=20), title_padding=ft.Padding.only(left=24, right=24, top=22, bottom=10),
        content_padding=ft.Padding.symmetric(horizontal=24), actions_padding=ft.Padding.symmetric(horizontal=16,
                                                                                                  vertical=10),
        inset_padding=ft.Padding.symmetric(horizontal=16, vertical=24), barrier_color="#99000000")


def folded(name: str, told: str, inside: ft.Control, **more) -> ft.ExpansionTile:
    """One line that opens with a tap, for what most people never need."""
    return ft.ExpansionTile(title=body(name), subtitle=soft(told), controls=[inside], tile_padding=ft.Padding.all(0),
                            shape=ft.RoundedRectangleBorder(), collapsed_shape=ft.RoundedRectangleBorder(),
                            icon_color=SOFT, controls_padding=ft.Padding.only(top=8, bottom=16), **more)


value = reference.value
