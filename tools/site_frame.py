"""The frame that every page of the website shares: one bar at the top, a way back, one foot. It's written here once.
tools/build_web.py and tools/sample_report.py put it into their pages, so no page can drift away from the others.
"""

from pathlib import Path

from karoptimus.report import mark

STYLE = Path(__file__).parents[1] / "web" / "css" / "site.css"
SOURCE = "https://github.com/TheMLEngineer/karoptimus"
LICENSE = f'<a href="{SOURCE}/blob/main/LICENSE">PolyForm-Noncommercial-1.0.0</a>'
FRONT, SAMPLE, PORTFOLIO, OTHER = "front", "sample", "portfolio", "other"


def bar(page: str, home: str = "./", sign: str = "") -> str:
    """The same places on every page, and a sign on the one that is open. `home` is the way to the first page, `sign`
    the letter K for a page that may load no file."""
    front = "" if page == FRONT else home
    top = "#top" if page == FRONT else home
    now = ' aria-current="page"'
    sign = sign or f'<img src="{home}favicon.svg" alt="" width="26" height="26">'
    return f'''<header class="bar">
  <nav aria-label="Main">
    <a class="name" href="{top}">{sign} <span>KarOptimus</span></a>
    <a class="place home" href="{top}"{now if page == FRONT else ""}>Home</a>
    <a class="place" href="{front}#how">How it works</a>
    <a class="place" href="{front}#proof"{' aria-current="true"' if page == SAMPLE else ""}>Proof</a>
    <a class="place" href="{home}portfolio/"{now if page == PORTFOLIO else ""}>Portfolio</a>
    <a class="take" href="{front}#get">Download</a>
  </nav>
</header>'''


def back(home: str = "./") -> str:
    return f'<p class="back"><a href="{home}">← Back to KarOptimus</a></p>'


def foot(page: str, home: str = "./") -> str:
    away = "" if page == FRONT else f'<a href="{home}">← Back to KarOptimus</a> '
    mails = " ".join(f'<a href="mailto:{one}@karoptimus.com">{one}@karoptimus.com</a>' for one in ("privacy", "hello"))
    return "\n".join((
        '<footer class="foot">',
        f"  <p><strong>Source-Available · Free for Personal Use ({LICENSE}).</strong> Every line of code is open to "
        "inspect, audit, and run free on personal devices. Commercial use is not granted.</p>",
        "  <p>This site sets no cookies, counts no visitors and loads nothing from other servers. The app makes one "
        "small request by default: it asks Cloudflare and Google for the time, to see whether your clock is right. "
        "<code>--offline</code> switches that off.</p>",
        f'  <p class="links">{away}<a href="{home}privacy.html">Privacy</a> '
        f'<a href="{home}terms.html">Terms of use</a> {mails} '
        f'<a href="{SOURCE}/issues/new?template=bug_report.md">Report a problem</a> '
        f'<a href="{home}portfolio/">Portfolio ›</a></p>',
        "  <p>Built by Karthikeyan Muthu</p>",
        "</footer>"))


def style() -> str:
    """The rules of the frame alone, for a page that carries its own style."""
    text = STYLE.read_text(encoding="utf-8")
    return text.partition("/* The frame of every page */\n")[2].partition("/* End of the frame */")[0]


def sign() -> str:
    return mark.tile(26).replace('role="img" aria-label="KarOptimus"', 'aria-hidden="true"')
