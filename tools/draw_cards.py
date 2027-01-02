"""Draws every picture that shows the sign of KarOptimus: the letter K out of karoptimus/report/mark.py.

    python tools/draw_cards.py            writes all of them
    python tools/draw_cards.py --check    exit code 1 if one of the two vector files isn't the letter of today
    python tools/draw_cards.py --windows FOLDER    also docs/assets/readme_app_preview.png, the three spaces of the app
                                                   side by side, out of the pictures of tools/gui_smoke.py --sharp

    assets/k_mark.svg          the sign itself, for everybody who needs it in another size
    web/favicon.svg            the same for the tab of a browser
    assets/icon.png            the apps for Linux, Windows and macOS (512 x 512, with round corners)
    assets/icon_android.png    the letter alone, inside the part that no phone cuts off (1024 x 1024)
    web/apple-touch-icon.png   the home screen of a phone (180 x 180, the phone rounds the corners itself)
    web/og-card.png            next to a shared link (1200 x 630)
    docs/assets/readme_hero.png    the head of README.md (1280 x 640), with rings and ranges out of the sample report

A browser of the Chrome family on this computer draws the pictures and is closed again. It loads nothing.
"""

import argparse
import contextlib
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import sample_report  # noqa: E402
import try_web  # noqa: E402

from karoptimus.registry.load import installed  # noqa: E402
from karoptimus.report import mark  # noqa: E402

HEADLINE = ("Test your machine.", "Before you trust its AI.")
STRIP = "71 tests · 4/4 fault-verified · Private offline AI · Linux · Windows · macOS"
HERO = ("Processor Temperature", "Graphics Temperature", "Graphics Memory Speed")
# Its name here, the picture that tools/gui_smoke.py calls so, and the words below it
SPACES = (("health", "result", "Health.", "One button, one verdict, and what is usual for your chip."),
          ("studio", "studio", "AI Studio.", "One page for words, pictures and clips. Offline."),
          ("karo", "lesson_map", "Karo.", "Draws your machine and explains it."))
CAUGHT = 47             # the field that lights up
VECTORS = ("assets/k_mark.svg", "web/favicon.svg")
SAFE = 0.76             # of the whole picture. A phone may cut its icons to a circle of 66 of 108 parts


def card() -> str:
    """The black stage of the website: the name, the headline, one field for each test, and what is proven."""
    count = len(installed()["tests"])
    if not STRIP.startswith(f"{count} tests"):
        raise SystemExit(f"the catalog has {count} tests now")
    fields = "".join(f'<i{" class=caught" if place == CAUGHT else ""}></i>' for place in range(count))
    return f"""<!DOCTYPE html><meta charset="utf-8"><style>
*{{margin:0;box-sizing:border-box}}
body{{width:1200px;height:630px;padding:60px 64px 58px;background:#000;color:#f5f5f7;display:flex;flex-direction:column;
font-family:"Inter","SF Pro Display","Noto Sans","Segoe UI",sans-serif;-webkit-font-smoothing:antialiased}}
.name{{display:flex;align-items:center;gap:18px;font-size:40px;font-weight:600;letter-spacing:-.02em}}
.name svg{{width:60px;height:60px}}
h1{{margin-top:52px;font-size:98px;line-height:1.06;font-weight:700;letter-spacing:-.04em;white-space:nowrap}}
.fields{{display:flex;justify-content:space-between;margin-top:auto}}
i{{width:11px;height:62px;border-radius:3px;background:linear-gradient(105deg,#77777e,#3a3a3f 55%,#232326)}}
.caught{{background:#30d158;box-shadow:0 0 26px 3px rgba(48,209,88,.55)}}
p{{margin-top:34px;font-size:27.5px;font-weight:500;letter-spacing:-.012em;color:#b4b4ba;white-space:nowrap}}
</style><div class="name">{mark.tile()}<span>KarOptimus</span></div><h1>{HEADLINE[0]}<br>{HEADLINE[1]}</h1>
<div class="fields">{fields}</div><p>{STRIP}</p>"""


def hero() -> str:
    """The head of README.md: the sign, the headline, and beside them the six rings and three ranges of a real report.
    They're cut out of the sample report, so no number here is made up."""
    page = (ROOT / "docs/sample_rtx4090_report.html").read_text(encoding="utf-8")
    style = re.search(r"<style>(.*?)</style>", page, re.DOTALL)[1]
    for old, new in sample_report.ALWAYS_DARK:
        style = style.replace(old, new)
    rings = re.search(r'<ul class="rings card">.*?</ul>', page, re.DOTALL)[0]
    ranges = re.findall(r'<article class="card glance">.*?</article>', page, re.DOTALL)
    chosen = [next(one for one in ranges if name in one) for name in HERO]
    machine = re.search(r"RTX \d+", page)[0]
    return f"""<!DOCTYPE html><meta charset="utf-8"><style>{style}
html,body{{margin:0;width:1280px;height:640px;overflow:hidden}}
body{{background:#000;color:#f5f5f7;font-family:"Inter","SF Pro Display","Noto Sans","Segoe UI",sans-serif;
-webkit-font-smoothing:antialiased;display:grid;grid-template-columns:584px 1fr;gap:48px;align-items:center;
padding:0 60px 0 64px}}
.k{{width:84px;height:84px;display:block}}
.name{{margin:26px 0 0;font-size:30px;font-weight:600;letter-spacing:-.02em}}
h1{{margin:12px 0 0;font-size:56px;line-height:1.06;font-weight:700;letter-spacing:-.04em;white-space:nowrap}}
.told{{margin:26px 0 0;font-size:21px;line-height:1.45;color:#a1a1a6;max-width:26em}}
.rings.card{{margin:0;padding:24px 10px 20px;gap:6px}} .rings svg{{max-width:92px}} .rings b{{font-size:15px}}
.rings span{{display:none}}
.glances{{display:grid;grid-template-columns:minmax(0,1fr);gap:12px;margin-top:12px}}
.glance.card{{display:grid;grid-template-columns:176px 1fr;align-items:center;gap:0 22px;padding:15px 22px}}
.glance .small{{font-size:14.5px}} .glance .said{{display:none}}
.glance .number{{margin:0;font-size:27px;grid-column:1}}
.glance svg{{grid-column:2;grid-row:1 / 3;width:100%}}
.from{{margin:14px 4px 0;font-size:14.5px;color:#86868b}}
</style><div>{mark.tile()}<p class="name">KarOptimus</p><h1>{HEADLINE[0]}<br>{HEADLINE[1]}</h1>
<p class="told">71 hardware tests that first have to catch a fault of their own.
Then a private AI that stays offline.</p></div>
<div>{rings}<div class="glances">{"".join(chosen)}</div>
<p class="from">Measured on a laptop with an {machine}</p></div>"""


def preview() -> str:
    """Health in front, AI Studio and Karo beside it, each as the window really looked."""
    shown = "".join(f'<figure class={name}><img src="{name}.png"><figcaption><b>{title}</b> {told}</figcaption>'
                    f'</figure>' for name, _, title, told in SPACES)
    return f"""<!DOCTYPE html><meta charset="utf-8"><style>*{{margin:0;box-sizing:border-box}}
body{{width:1920px;height:1000px;padding:44px;background:#000;color:#f5f5f7;font-family:"Inter","SF Pro Display",
"Noto Sans","Segoe UI",sans-serif;-webkit-font-smoothing:antialiased;display:grid;gap:28px 32px;
grid-template-columns:1214px 1fr;grid-template-rows:1fr 1fr}}
figure{{display:flex;flex-direction:column}} .health{{grid-row:1 / 3}}
img{{display:block;width:100%;border-radius:20px;border:1px solid #2c2c2e}} .studio img,.karo img{{border-radius:14px}}
figcaption{{margin-top:16px;font-size:25px;letter-spacing:-.01em;color:#a1a1a6}} b{{color:#f5f5f7;font-weight:600}}
.studio figcaption,.karo figcaption{{margin-top:12px;font-size:21px}}
</style>{shown}"""


def alone(inside: str, size: int, ground: str = "transparent") -> str:
    return (f"<!DOCTYPE html><meta charset=utf-8><style>*{{margin:0}}html,body{{background:{ground}}}"
            f"svg{{display:block;width:{size}px;height:{size}px}}</style>{inside}")


def bare(scale: float) -> str:
    return f'<svg viewBox="0 0 {mark.BOX} {mark.BOX}">{mark.letter(scale)}</svg>'


def main(words: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--windows", type=Path)
    asked = parser.parse_args(words)
    if asked.check:
        other = [name for name in VECTORS if (ROOT / name).read_text(encoding="utf-8") != mark.file()]
        print("\n".join(f"{name}: another sign" for name in other) or "same")
        return 1 if other else 0
    program = try_web.find_browser()
    if not program:
        raise SystemExit("this needs a browser of the Chrome family. KAROPTIMUS_BROWSER can name one")
    for name in VECTORS:
        (ROOT / name).write_text(mark.file(), encoding="utf-8", newline="\n")
    pictures = [("web/og-card.png", card(), (1200, 630)),
                ("docs/assets/readme_hero.png", hero(), (1280, 640)),
                ("web/apple-touch-icon.png", alone(bare(1), 180, mark.GROUND), (180, 180)),
                ("assets/icon.png", alone(mark.tile(), 512), (512, 512)),
                ("assets/icon_android.png", alone(bare(SAFE), 1024), (1024, 1024))]
    if asked.windows:
        pictures.append(("docs/assets/readme_app_preview.png", preview(), (1920, 1000)))
    (ROOT / "docs/assets").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, contextlib.closing(try_web.Browser(program)) as browser:
        for name, picture, *_ in SPACES if asked.windows else ():
            shutil.copy(asked.windows / f"{picture}.png", Path(folder) / f"{name}.png")
        browser.ask("Emulation.setDefaultBackgroundColorOverride", color={"r": 0, "g": 0, "b": 0, "a": 0})
        for name, page, size in pictures:
            (Path(folder) / "index.html").write_text(page, encoding="utf-8")
            with try_web.served(Path(folder)) as home:
                browser.view(*size, False)
                browser.open(f"{home}/index.html")
                if browser.run("document.documentElement.scrollWidth") > size[0]:
                    raise SystemExit(f"{name}: the text is wider than the picture")
                browser.picture(ROOT / name, whole=True)
            print(f"{name}: {size[0]} x {size[1]}, {(ROOT / name).stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
