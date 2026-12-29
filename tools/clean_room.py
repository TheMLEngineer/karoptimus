"""Nothing here is for sale, and nobody's workplace is named. A search over every text that people can read.

    python tools/clean_room.py                    this project
    python tools/clean_room.py --site FOLDER      the repository of the website: only the words of selling

KarOptimus is a personal, non-commercial project. So its code, its papers and its website hold no price, no shop and no
offer, and no name of an employer or a client. The names on that list stand here as SHA-256 values of single words. So
this file doesn't name anybody either, and a match still shows where it is.
"""

import argparse
import hashlib
import re
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLACES = ("karoptimus", "app_flet", "docs", "web", "packaging", "tools", "tests", ".github", "spec", "main.py",
          "README.md", "CONTRIBUTING.md", "NOTICE", "pyproject.toml")
TEXTS = {".py", ".md", ".html", ".js", ".css", ".yaml", ".yml", ".json", ".toml", ".txt", ".wgsl", ".wat", ".svg",
         ".spec", ".xml", ".kt", ".gradle", ".kts", ".desktop", ""}
OWN = {"clean_room.py", "test_licenses.py", "test_security.py"}         # they hold the words that they look for
SELLING = re.compile(
    r"[₹€£]\s?\d|\$\d+\.\d\d\b|\$\s?\d+\s?(?:/|per\b|a month|a year|USD)|"
    r"\b(?:pricing|price list|price plans?|checkout page|shopping cart|add to cart|buy (?:now|a|the|your)|"
    r"commercial licen[cs]es?|enterprise (?:plan|edition|licen[cs]e|version)|premium|pro (?:plan|version|edition)|"
    r"paid (?:plan|version|tier|support)|upgrade to pro|free trial|subscribe (?:now|today|for)|subscription plans?|"
    r"contact sales|sales team|request a (?:quote|demo)|book a (?:call|demo)|monetiz\w*|monetis\w*|refunds?|invoices?|"
    r"stripe|paypal|gumroad|lemon ?squeezy|paddle\.com|razorpay|patreon|affiliates?|sponsored)\b", re.IGNORECASE)
# These say the opposite of an offer.
ALLOWED = re.compile(r"polyform[- ]noncommercial|non-?commercial|no account and no subscription", re.IGNORECASE)
NAMES = {
    "7916f83097430266", "bb62e9eaaa3d411c", "bb722106d825cd7e", "dbd904d039dfdf93",
    "e21c2961f8bf09c0", "e85905a5426c3f5a", "e9ee5cd02fddbc64",
}
WORD = re.compile(r"[A-Za-z][A-Za-z0-9]+")


def texts(folder: Path, places: tuple[str, ...] = (".",)) -> Iterator[Path]:
    for place in places:
        start = folder / place
        for path in sorted(start.rglob("*")) if start.is_dir() else [start]:
            if (path.is_file() and path.suffix.lower() in TEXTS and path.name not in OWN
                    and not {".git", "__pycache__", "node_modules"} & set(path.parts)):
                yield path


def selling(text: str) -> list[str]:
    return [found[0] for found in SELLING.finditer(ALLOWED.sub("", text))]


def named(text: str) -> list[str]:
    """Words whose value is on the list. Upper and lower case count only where the list says so."""
    return [word for word in dict.fromkeys(WORD.findall(text)) if {_value(word), _value(word.lower())} & NAMES]


def _value(word: str) -> str:
    return hashlib.sha256(f"clean room: {word}".encode()).hexdigest()[:16]


def search(folder: Path, places: tuple[str, ...] = (".",), names: bool = True) -> tuple[int, list[str]]:
    """How many files were read, and each match as "file:line: word"."""
    read, found = 0, []
    for path in texts(folder, places):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        read += 1
        for number, line in enumerate(lines, 1):
            found += [f"{path.relative_to(folder).as_posix()}:{number}: {word}"
                      for word in [*selling(line), *(named(line) if names else [])]]
    return read, found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site", type=Path)
    site = parser.parse_args().site
    read, found = search(site, names=False) if site else search(ROOT, PLACES)
    print("\n".join([*found, f"{read} files read, {len(found)} matches"]))
    return 1 if found or not read else 0


if __name__ == "__main__":
    sys.exit(main())
