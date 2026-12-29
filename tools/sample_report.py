"""The page of a real run for the public, without the names of private programs.

    python tools/sample_report.py REPORT.zip docs/sample_rtx4090_report.html web/sample-report.html

A bundle never holds a user name, a computer name or a serial number. But the lines about memory name the programs
that hold it, and which programs somebody runs is nobody's business. Only these names are replaced, the same way as
`run --no-program-names` does it. Every measured value stays as it was.

The page in web/ is the same report as a part of the website: with the bar at the top, the way back, and always dark.
Its rules stay as strict, so the letter K is drawn into it and the style stands in it. It also carries an empty icon,
because a server's pages are asked for /favicon.ico, those rules forbid that, and Firefox then writes an error. A
report on somebody's disk has none of it: no link at all, and light or dark as the system is.
"""

import re
import sys
from pathlib import Path

from karoptimus.engine.bundle import replay, without_program_names
from karoptimus.registry import load as registry
from karoptimus.registry.help import installed_help
from karoptimus.report import html

sys.path.insert(0, str(Path(__file__).parent))

import site_frame  # noqa: E402

LONGEST = 150_000
ICON = '<link rel="icon" href="data:,">\n'


ALWAYS_DARK = (("color-scheme:light dark", "color-scheme:dark"),
               ("@media (prefers-color-scheme:dark)", "@media screen"))
PLACE = "main{max-width:1080px;padding:0 22px}\n@media (max-width:560px){main{padding:0 14px}}\n"


def for_a_server(page: bytes) -> bytes:
    """The same report as a page of the website. Every change has to find its place, or nothing is written."""
    text = page.decode("utf-8")
    page_name, sign = site_frame.SAMPLE, site_frame.sign()
    changes = [(f"{html.CSP_LINE}\n", f"{html.CSP_LINE}\n{ICON}"), *ALWAYS_DARK,
               ("</style>", f"{PLACE}{site_frame.style()}</style>"),
               ("<main>", f"{site_frame.bar(page_name, sign=sign)}\n<main>\n{site_frame.back()}\n"),
               ("</main>", f"</main>\n{site_frame.foot(page_name)}")]
    for old, new in changes:
        if text.count(old) != 1:
            raise SystemExit(f"the report has no single place for {old!r}")
        text = text.replace(old, new)
    return text.encode("utf-8")


def main() -> int:
    opened = replay(without_program_names(Path(sys.argv[1]).read_bytes()))
    if opened.difference:
        raise SystemExit("the bundle doesn't replay to the same verdict")
    page = html.render(opened.report, opened.telemetry, registry.read_catalog(opened.catalog), installed_help())
    if len(page) >= LONGEST or re.search(rb"https?:|//", page):
        raise SystemExit("too large, or it holds an address")
    for place in map(Path, sys.argv[2:]):
        place.write_bytes(for_a_server(page) if place.parent.name == "web" else page)
        print(f"{place}: {place.stat().st_size} bytes, no address")
    return 0


if __name__ == "__main__":
    sys.exit(main())
