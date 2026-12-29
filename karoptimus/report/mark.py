"""The sign of KarOptimus: one letter K. A stem, two blades, and a spark where they meet.

Every place draws it from here: the report page, the window, and through tools/draw_cards.py the icons of the apps and
of the website. It's made of flat pieces without a gradient, a filter or an address, so it stays sharp at 16 pixels and
may stand in a page that is allowed to load nothing.
"""

BOX = 64
GROUND = "#0a0a0c"
EDGE = "#2c2c2e"
STEM, UPPER, LOWER = "#f5f5f7", "#f5f5f7", "#c9c9cf"
# One stone with four cuts, from emerald to blue. Each piece lies on top of the one before, so no line shows between.
SPARK = (("25,32 29.5,26.2 34,32 29.5,37.8", "#30d158"), ("29.5,26.2 34,32 29.5,37.8", "#2ebe8f"),
         ("25,32 34,32 29.5,37.8", "#2997ff"), ("29.5,32 34,32 29.5,37.8", "#2baac8"))
# Rounder than a quarter of a circle, like the icons of a phone.
SQUIRCLE = "M20 0H44C58 0 64 6 64 20V44C64 58 58 64 44 64H20C6 64 0 58 0 44V20C0 6 6 0 20 0Z"
LETTER = (f'<path fill="{STEM}" d="M15 13h8v38h-8Z"/>'
          f'<path fill="{UPPER}" d="M39.8 13H49.3L35 31.4 30.5 25.6Z"/>'
          f'<path fill="{LOWER}" d="M39.8 51H49.3L35 32.6 30.5 38.4Z"/>'
          + "".join(f'<polygon fill="{color}" points="{points}"/>' for points, color in SPARK))


def letter(scale: float = 1.0) -> str:
    """Only the letter, smaller around its middle if a system cuts the edges of its icons."""
    if scale == 1.0:
        return LETTER
    move = BOX / 2 * (1 - scale)
    return f'<g transform="translate({move:g} {move:g}) scale({scale:g})">{LETTER}</g>'


def tile(size: int | None = None) -> str:
    """The letter on its dark tile, as an <svg> for the inside of a page. In a page of HTML it needs no address."""
    room = f' width="{size}" height="{size}"' if size else ""
    return (f'<svg class="k" viewBox="0 0 {BOX} {BOX}"{room} role="img" aria-label="KarOptimus">'
            f'<path fill="{EDGE}" d="{SQUIRCLE}"/>'
            f'<path fill="{GROUND}" transform="translate(.5 .5) scale(.984375)" d="{SQUIRCLE}"/>{LETTER}</svg>')


def file() -> str:
    """The same as a file of its own. There the name of the language has to stand in the first line."""
    return tile().replace('<svg class="k"', '<svg xmlns="http://www.w3.org/2000/svg"', 1) + "\n"
