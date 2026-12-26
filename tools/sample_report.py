"""The page of a real run for the public, without the names of private programs.

    python tools/sample_report.py REPORT.zip docs/sample_rtx4090_report.html

A bundle never holds a user name, a computer name or a serial number. But the lines about memory name the programs
that hold it, and which programs somebody runs is nobody's business. Only these names are replaced. Every measured
value stays as it was.
"""

import re
import sys
from pathlib import Path

from karoptimus.engine.bundle import replay
from karoptimus.registry import load as registry
from karoptimus.registry.help import installed_help
from karoptimus.report import html

LONGEST = 100_000


def scrub(told: str) -> str:
    head, mark, programs = re.split(r"(also on the card: |most memory: )", told, maxsplit=1) if re.search(
        r"also on the card: |most memory: ", told) else (told, "", "")
    return head + mark + re.sub(r"(^|, )[^,;]+? (?=[\d.]+ GB)", r"\1a program ", programs)


def main() -> int:
    opened = replay(Path(sys.argv[1]).read_bytes())
    for test in opened.report["tests"]:
        test["coverage"] = scrub(test.get("coverage") or "") or test.get("coverage")
    page = html.render(opened.report, opened.telemetry, registry.read_catalog(opened.catalog), installed_help())
    if len(page) >= LONGEST or re.search(rb"https?:|//", page):
        raise SystemExit("too large, or it holds an address")
    Path(sys.argv[2]).write_bytes(page)
    print(f"{sys.argv[2]}: {len(page)} bytes, no address")
    return 0


if __name__ == "__main__":
    sys.exit(main())
