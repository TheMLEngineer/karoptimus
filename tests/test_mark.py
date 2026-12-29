"""One letter K everywhere, drawn from one place."""

import re
import tomllib
from xml.etree import ElementTree

import audit_live_site
import draw_cards
from conftest import ROOT

from karoptimus.report import html, mark


def test_the_icons_are_the_letter_of_today(capsys):
    assert draw_cards.main(["--check"]) == 0 and capsys.readouterr().out == "same\n"
    for name, size in (("assets/icon.png", 512), ("assets/icon_android.png", 1024), ("web/apple-touch-icon.png", 180)):
        assert audit_live_site.png_size((ROOT / name).read_bytes()) == (size, size), name


def test_the_sign_is_only_a_letter():
    drawing = ElementTree.fromstring(mark.file())
    assert drawing.get("viewBox") == "0 0 64 64" and not list(drawing.iter("{http://www.w3.org/2000/svg}text"))
    for color in ("#0a0a0c", "#f5f5f7", "#30d158", "#2997ff"):
        assert color in mark.file()


def test_the_sign_may_stand_in_a_page_that_loads_nothing():
    assert not html._NEVER.search(mark.tile().encode()) and not re.search(r"\bid=|gradient|filter", mark.tile())


def test_no_phone_cuts_the_letter():
    """Android keeps a circle of 66 of 108 parts. The far corner of the letter is the one to look at."""
    far = max(((x - 32) ** 2 + (y - 32) ** 2) ** .5 for x in (15, 49.3) for y in (13, 51)) * draw_cards.SAFE
    assert far <= 32 * 66 / 108
    android = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["flet"]["android"]
    assert android["adaptive_icon_background"] == mark.GROUND
