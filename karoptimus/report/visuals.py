"""The drawings of a report, each one a small <svg>. The page and the window show the same ones.

Pure, like the page itself: the same numbers always give the same bytes. Nothing in here names an address, a font from
elsewhere, a gradient or a script. The colors come as a dictionary, because the page takes them from its own style,
which follows light and dark, and the window has to name them.
"""

import math
from html import escape

from karoptimus.engine.glance import Glance
from karoptimus.engine.overview import ORDER, Ring

INKS = ("ink", "soft", "line", "card", "good", "warning", "critical", "muted")
PAGE = {name: f"var(--{name})" for name in INKS}
DARK = {"ink": "#f5f5f7", "soft": "#8e8e93", "line": "#2c2c2e", "card": "#141416", "good": "#30d158",
        "warning": "#ffd60a", "critical": "#ff453a", "muted": "#6e6e73"}
LIGHT = {"ink": "#1d1d1f", "soft": "#6e6e73", "line": "#dcdce1", "card": "#ffffff", "good": "#1fa84a",
         "warning": "#e08600", "critical": "#d9342b", "muted": "#9a9aa0"}
TONES = {"good": "good", "calm": "good", "warn": "warning", "bad": "critical"}
KINDS = {"OK": "good", "NOTE": "warning", "FAIL": "critical", "NOT_CHECKED": "muted"}
FONT = "system-ui,Roboto,Ubuntu,Segoe UI,sans-serif"


def words(value: object) -> str:
    """Escaped like every text of the page: nothing of a run can look like an address or an order to a browser."""
    return "".join(f"&#{ord(letter)};" if letter in "/:=(@" else letter for letter in escape(str(value), quote=True))


def text(x: float, y: float, told: object, color: str, size: float = 12, anchor: str = "middle",
         weight: int = 400) -> str:
    return (f'<text x="{x:.4g}" y="{y:.4g}" fill="{color}" font-family="{FONT}" font-size="{size:g}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{words(told)}</text>')


def drawing(wide: float, high: float, parts: list[str], label: str, name: str) -> str:
    return (f'<svg class="{name}" viewBox="0 0 {wide:g} {high:g}" role="img" aria-label="{words(label)}">'
            + "".join(parts) + "</svg>")


# ---- Rings ----

def _arc(middle: float, radius: float, begin: float, end: float) -> str:
    """From one turn to another, clockwise from the top. A whole circle needs another form."""
    def at(turn: float) -> str:
        return (f"{middle + radius * math.sin(2 * math.pi * turn):.2f} "
                f"{middle - radius * math.cos(2 * math.pi * turn):.2f}")
    return f"M{at(begin)}A{radius:g} {radius:g} 0 {int(end - begin > .5)} 1 {at(end)}"


def ring(one: Ring, ink: dict[str, str]) -> str:
    """A full circle if all agree. Otherwise each verdict gets its share, the good ones first."""
    middle, radius, thick = 60, 48, 12
    look = f'fill="none" stroke-width="{thick}"'
    parts = [f'<circle cx="{middle}" cy="{middle}" r="{radius}" {look} stroke="{ink["line"]}"/>']
    shares = [(status, count / one.judged) for status, count in zip(ORDER, one.counts, strict=True) if count]
    if len(shares) == 1:
        parts.append(f'<circle cx="{middle}" cy="{middle}" r="{radius}" {look} '
                     f'stroke="{ink[KINDS[shares[0][0]]]}"/>')
    begin, cap = 0.0, (thick / 2 + 1.5) / (2 * math.pi * radius)
    for status, share in shares if len(shares) > 1 else []:
        first, last = begin + cap, max(begin + cap + .004, begin + share - cap)
        parts.append(f'<path d="{_arc(middle, radius, first, last)}" {look} stroke-linecap="round" '
                     f'stroke="{ink[KINDS[status]]}"/>')
        begin += share
    if one.blocked and not one.judged:      # slate all around, so nobody takes it for good or for bad
        parts.append(f'<circle cx="{middle}" cy="{middle}" r="{radius}" {look} stroke="{ink["soft"]}" '
                     'stroke-opacity=".55" stroke-dasharray="3 7"/>')
    told = f"{one.counts[0]}/{one.judged}" if one.judged else "–"
    parts.append(text(middle, 69, told, ink["ink"] if one.judged else ink["soft"], 27, weight=600))
    return drawing(120, 120, parts, f"{one.name}: {one.told}", "ring")


# ---- Bars ----

def bar(one: Glance, ink: dict[str, str]) -> str:
    """A quiet line, the usual range on it in green, and a dot for this machine. The same places as in the window."""
    wide, side, y = 300, 9, 10

    def x(place: float) -> float:
        return side + place * (wide - 2 * side)
    parts = [f'<rect y="{y - 3}" width="{wide}" height="6" rx="3" fill="{ink["line"]}"/>']
    if one.ideal_pos:
        low, high = one.ideal_pos       # up to the very end of the line, if the usual range has no end there
        left, right = x(low) if low > 0 else 0, x(high) if high < 1 else wide
        parts.append(f'<rect x="{left:.1f}" y="{y - 3}" width="{max(right - left, 2):.1f}" height="6" rx="3" '
                     f'fill="{ink["good"]}" fill-opacity=".5"/>')
    color = ink["soft"] if one.ideal_pos is None and one.tone == "calm" else ink[TONES[one.tone]]
    parts.append(f'<circle cx="{x(one.actual_pos):.1f}" cy="{y}" r="7.5" fill="{color}" stroke="{ink["card"]}" '
                 'stroke-width="2.5"/>')
    return drawing(wide, 20, parts, f"{one.label}: {one.actual_text}. {one.expected_text}", "bar")


def room(share: float, ink: dict[str, str]) -> str:
    """How much of the free memory a model takes."""
    wide = 300
    parts = [f'<rect width="{wide}" height="6" rx="3" fill="{ink["line"]}"/>',
             f'<rect width="{max(6.0, min(1.0, share) * wide):.1f}" height="6" rx="3" fill="{ink["good"]}"/>']
    return drawing(wide, 6, parts, f"{min(1.0, share):.0%} of the free memory", "bar")


# ---- Kinds of AI ----

_FLAME = "M24 9C26 15 34 19 34 28A10 10.5 0 0 1 14 28C14 24 16 21 18.5 18.5C19 21 20.5 22.5 22 22.5C24.5 22 25 15 24 9Z"
_NODES = ((14, 16), (33, 13), (35, 31), (17, 34), (25, 23))


def glyph(kind: str, accents: tuple[str, ...]) -> str:
    """A small dark tile with the sign of a kind. The tile stays dark on white, so that its color can be read there."""
    first, last = accents[0], accents[-1]
    line = f'fill="none" stroke="{first}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"'
    other = line.replace(first, last)
    drawn = {
        "chat": [f'<path d="M15 12H33A4 4 0 0 1 37 16V26A4 4 0 0 1 33 30H23L16 36V30H15A4 4 0 0 1 11 26V16'
                 f'A4 4 0 0 1 15 12Z" {line}/>', f'<path d="M18 19H30M18 24H26" {line}/>'],
        "code": [f'<path d="M17 16L9 24L17 32M31 16L39 24L31 32M27 13L21 35" {line}/>'],
        "reasoning": [f'<path d="M24 12L36 33H12Z" {line}/>',
                      f'<path d="M7 25L18 22.5M30 22.5L41 20M31 25L41 26M32.5 27.5L41 32" {line}/>'],
        "vision": [f'<circle cx="24" cy="24" r="14" {line}/>',
                   f'<path d="M24 10L31 22M36 17L29.5 29M36 31L22 30.5M24 38L17 26M12 31L18.5 19M12 17L26 17.5" '
                   f'{line}/>'],
        "image": [f'<rect x="10" y="12" width="28" height="24" rx="4" {line}/>', f'<circle cx="18" cy="20" r="2.6" '
                  f'fill="{first}"/>', f'<path d="M12 33L21 25L26 29L31 23L37 29" {other}/>'],
        "audio": [f'<path d="M10 21V27M16 16V32M22 11V37M28 18V30M34 14V34M39 21V27" {line}/>'],
        "video": [f'<rect x="10" y="12" width="28" height="24" rx="4" {line}/>',
                  f'<path d="M16 12V36M32 12V36M10 20H16M10 28H16M32 20H38M32 28H38" {line}/>',
                  f'<path d="M21.5 19.5L28 24L21.5 28.5Z" fill="{first}"/>'],
        "embed": [f'<path d="{"".join(f"M25 23L{x} {y}" for x, y in _NODES[:4])}" {line}/>',
                  *(f'<circle cx="{x}" cy="{y}" r="3.6" fill="{first}"/>' for x, y in _NODES)],
        "unfiltered": [f'<path d="{_FLAME}" fill="{first}"/>',
                       '<path d="M24 25C27 28 28 30 28 32A4 4 0 0 1 20 32C20 30 22 28.5 24 25Z" fill="#0a0a0c"/>'],
    }[kind]
    tile = '<rect x="1" y="1" width="46" height="46" rx="12" fill="#0a0a0c" stroke="#2c2c30"/>'
    return f'<svg class="glyph" viewBox="0 0 48 48" aria-hidden="true">{tile}{"".join(drawn)}</svg>'
