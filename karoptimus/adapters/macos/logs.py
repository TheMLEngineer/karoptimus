"""What macOS writes when hardware fails: its log, and its reports about crashes of the kernel and of the graphics."""

import json
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.macos import api

REPORTS = (Path("/Library/Logs/DiagnosticReports"), Path.home() / "Library/Logs/DiagnosticReports")
HARD = re.compile(r"uncorrect(?:ed|able)|machine check|I/O error|GPU (?:hang|restart|reset)|"
                  r"NVMe.*(?:timeout|fatal)", re.IGNORECASE)
SOFT = re.compile(r"corrected error|correctable error|ECC.*corrected", re.IGNORECASE)
CARD = re.compile(r"GPU (?:hang|restart|reset)", re.IGNORECASE)
KERNEL_PANIC = "210"            # Apple's number for this kind of report
MOST_CHARACTERS = 16_000_000    # a full report holds the stacks of all programs, usually below 2 MB
NOT_READABLE = "this user can't read the crash reports of macOS"
# One made-up line for each test that reads the log. It goes through the same counting as the real ones.
PLANTED_NEW, PLANTED_OLD = "IOGPU: GPU restart after a hang", "disk0: I/O error"


def is_hard(line: str) -> bool:
    return bool(HARD.search(line))


def count_errors(lines: list[str]) -> tuple[int, int]:
    """Corrected and uncorrected ones."""
    hard = sum(map(is_hard, lines))
    return sum(bool(SOFT.search(line)) and not is_hard(line) for line in lines), hard


def name_xids(_: list[str]) -> list[dict]:
    """NVIDIA's numbers stand in the log of Linux only."""
    return []


def read_lines(told: str) -> list[str]:
    """`log show --style ndjson`: one object for each line, and one at the end that only counts."""
    found = []
    for line in told.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("eventMessage"):
            found.append(entry["eventMessage"])
    return found


def new_lines(since_epoch: float) -> list[str]:
    """Lines of the kernel. "Not allowed to read" must never look like a clean log."""
    wanted = " OR ".join(f'eventMessage CONTAINS[c] "{word}"' for word in (
        "uncorrect", "correctable", "corrected error", "machine check", "I/O error", "GPU hang", "GPU restart",
        "GPU reset", "NVMe"))
    start = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(since_epoch))
    try:
        answer = api.tool("/usr/bin/log", "show", "--style", "ndjson", "--start", start, "--predicate",
                          f"processID == 0 AND ({wanted})", timeout=180)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise NotChecked("NO_SENSOR", "the log of macOS gives no answer") from error
    if answer.returncode:
        raise NotChecked("PRIVILEGE", "this user can't read the log of macOS")
    return read_lines(answer.stdout.decode("utf-8", "replace"))


def _new_reports(since_epoch: float) -> tuple[list[Path], int]:
    """All reports since then, and how many folders this user can't look into."""
    found, closed = [], 0
    for folder in REPORTS:
        try:
            names = list(folder.iterdir())
        except FileNotFoundError:
            continue
        except OSError:
            closed += 1
            continue
        for file in names:
            try:
                if file.stat().st_mtime >= since_epoch:
                    found.append(file)
            except OSError:     # moved away in this moment
                continue
    return found, closed


def _reports(since_epoch: float, *patterns: str) -> int:
    """How many reports of this kind are new since then."""
    files, closed = _new_reports(since_epoch)
    if closed:
        raise NotChecked("PRIVILEGE", NOT_READABLE)
    return sum(any(file.match(pattern) for pattern in patterns) for file in files)


def read_panic(told: str) -> str | None:
    """The number of the incident if an .ips report is about a crash of the kernel, else None.

    Such a report has two parts: one line of JSON with the kind of report, then JSON with the details. Only a crash
    of the kernel has a `panicString` of its own there. The crash of a program may quote that word in its texts."""
    first, _, rest = told.partition("\n")
    parts = []
    for text in (first, rest, told):
        try:
            part = json.loads(text)
        except (ValueError, RecursionError):
            continue
        if isinstance(part, dict):
            parts.append(part)
    said = any(isinstance(part.get("panicString"), str) and part["panicString"].strip() for part in parts)
    kernel = parts and str(parts[0].get("bug_type")) == KERNEL_PANIC      # also if the crash cut the second part off
    if not said and not kernel:
        return None
    return next((str(part[name]) for part in parts for name in ("incident_id", "incident") if part.get(name)), "")


def kernel_panics(since_epoch: float) -> int:
    """Crashes of the kernel since then. Older systems write .panic files, newer ones .ips files, and one crash may
    leave a short and a full report with the same number."""
    files, closed = _new_reports(since_epoch)
    seen = set()
    for file in files:
        named = file.match("*.panic") or file.match("panic-*")
        incident = None
        if file.suffix == ".ips":
            try:
                with open(file, encoding="utf-8", errors="replace") as report:
                    incident = read_panic(report.read(MOST_CHARACTERS))
            except OSError:
                closed += not named
        if named or incident is not None:
            seen.add(incident or file.name)
    if closed and not seen:
        raise NotChecked("PRIVILEGE", NOT_READABLE)
    return len(seen)


def old_lines(days: int) -> list[str]:
    """A month of the log would take minutes to read. The system keeps a report about each hang of the graphics."""
    return ["GPU restart, from a report of macOS"] * _reports(time.time() - days * 86400, "gpuEvent*", "*.gpuRestart*")


def card_lines() -> str:
    """Where `lost_cards` looks, for the report."""
    return "the log and the crash reports of macOS"


def lost_cards(since_epoch: float) -> int:
    """How often the graphics hung since then. Log and reports tell the same story, so the longer one counts."""
    return max(sum(bool(CARD.search(line)) for line in new_lines(since_epoch)),
               _reports(since_epoch, "gpuEvent*", "*.gpuRestart*"))


def count_starts(told: str, days: int, now: datetime) -> int:
    """`last reboot` names no year. A day that lies ahead of us was last year."""
    count = 0
    for month, day in re.findall(r"^reboot.*?\w{3} (\w{3}) +(\d+) \d\d:\d\d", told, re.MULTILINE):
        for year in (now.year, now.year - 1):
            try:
                when = datetime.strptime(f"{year} {month} {day}", "%Y %b %d")
            except ValueError:      # February 29
                continue
            if when <= now:
                count += (now - when).days <= days
                break
    return count


def hard_resets(days: int) -> tuple[int, int]:
    """Crashes of the kernel, each of which ends in a restart, and all starts."""
    return (kernel_panics(time.time() - days * 86400),
            count_starts(api.text("/usr/bin/last", "reboot"), days, datetime.now()))
