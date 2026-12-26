"""The System log of Windows: what it writes when hardware fails, and starts that ended in the middle."""

import re
import subprocess
import time
import xml.etree.ElementTree as xml
from dataclasses import dataclass, field
from pathlib import Path

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.windows import api

WHEA, POWER, STARTS = (f"Microsoft-Windows-{name}" for name in ("WHEA-Logger", "Kernel-Power", "Kernel-General"))
CARDS = ("Display", "nvlddmkm", "amdkmdag", "amdwddmg", "igfx")
DRIVES, FILES = ("disk", "stornvme", "storahci", "iaStorAC", "iaStorVD"), ("Ntfs", "Microsoft-Windows-Ntfs")
LOST_CARD = 4101        # "the display driver stopped responding and has recovered"
CRASHED, STARTED = 41, 12
# Bad block, error of the controller, error while paging, failed for good. Everything else was tried again and worked.
HARD_DRIVE, SOFT_DRIVE, BROKEN_FILES = {7, 11, 51, 154}, {129, 153}, 55
SOFT_CARD = {13, 14, 153}       # mostly a program that asked for something wrong, as with the numbers on Linux
LINK = "4"              # the source of a WHEA event: the PCIe bus
REPORTS = Path(r"C:\Windows\LiveKernelReports\WATCHDOG")        # one file for each time that the card hung


@dataclass(frozen=True)
class Event:
    provider: str
    number: int
    level: int = 3                              # 1 critical, 2 error, 3 warning, 4 information
    data: dict = field(default_factory=dict)


# One made-up event for each test that reads the log. It goes through the same counting as the real ones.
PLANTED_NEW, PLANTED_OLD = Event(WHEA, 18, 2), Event(WHEA, 17, 3)


def read_events(text: str) -> list[Event]:
    """What wevtutil prints. Characters that XML doesn't allow come from drivers, and nobody needs them."""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]|\ufeff", "", text)
    text = re.sub(r" xmlns=(['\"]).*?\1", "", text)
    found = []
    for event in xml.fromstring(text or "<Events/>").iter("Event"):
        system = event.find("System")
        data = {one.get("Name", ""): one.text or "" for one in event.iter("Data")}
        found.append(Event(system.find("Provider").get("Name", ""), int(system.findtext("EventID") or 0),
                           int(system.findtext("Level") or 0), data))
    return found


def kind(event: Event) -> str | None:
    """hard: something was lost. soft: it was repaired or tried again. None: no error at all."""
    if event.provider == WHEA:
        if event.number in (17, 19, 47):
            return "soft"
        return "hard" if event.number in (18, 20, 46) or event.level in (1, 2) else "soft" if event.level == 3 else None
    if event.provider == "Display":
        return "hard" if event.number == LOST_CARD else None
    if event.provider in CARDS:
        return "soft" if event.number in SOFT_CARD else None
    if event.provider in DRIVES:
        return "hard" if event.number in HARD_DRIVE else "soft" if event.number in SOFT_DRIVE else None
    return "hard" if event.provider in FILES and event.number == BROKEN_FILES else None


def count_errors(events: list[Event]) -> tuple[int, int]:
    """Corrected and uncorrected ones."""
    kinds = [kind(event) for event in events]
    return kinds.count("soft"), kinds.count("hard")


def name_xids(_: list[Event]) -> list[dict]:
    """NVIDIA's numbers stand in the log of Linux only."""
    return []


def _since(epoch: float) -> str:
    return "TimeCreated[@SystemTime>='" + time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(epoch)) + "']"


def ask(epoch: float, *which: str) -> list[Event]:
    """Events of the System log since then. "Not allowed to read" must never look like a clean log."""
    query = f"*[System[({' or '.join(which)}) and {_since(epoch)}]]"
    try:
        answer = api.tool("wevtutil.exe", "qe", "System", f"/q:{query}", "/f:xml", "/e:Events", "/uni:true",
                          timeout=120)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise NotChecked("NO_SENSOR", "wevtutil gives no answer") from error
    if answer.returncode:
        raise NotChecked("PRIVILEGE", "this user can't read the System log" if answer.returncode == api.ACCESS_DENIED
                         else f"the System log can't be read, wevtutil ended with {answer.returncode}")
    wide = b"\0" in answer.stdout[:64]
    try:
        return read_events(answer.stdout.decode("utf-16-le" if wide else "utf-8", "replace"))
    except (xml.ParseError, ValueError, AttributeError) as error:
        raise NotChecked("NO_SENSOR", "the System log has a form that nobody here knows") from error


def _errors(epoch: float) -> list[Event]:
    return ask(epoch, *(f"Provider[@Name='{name}']" for name in (WHEA, *CARDS, *DRIVES, *FILES)))


def of_a_link(event: Event) -> bool:
    return event.provider == WHEA and (event.data.get("ErrorSource") == LINK or event.number == 17)


def new_lines(since_epoch: float) -> list[Event]:
    """Without those of the PCIe bus. `link_errors` counts them, and nothing may count twice."""
    return [event for event in _errors(since_epoch) if not of_a_link(event)]


def link_errors(since_epoch: float) -> dict[str, int]:
    soft, hard = count_errors([event for event in _errors(since_epoch) if of_a_link(event)])
    return {"aer_correctable": soft, "aer_uncorrectable": hard}


def old_lines(days: int) -> list[Event]:
    return [event for event in _errors(time.time() - days * 86400) if kind(event)]


def _hangs(since_epoch: float) -> int | None:
    """Reports about a hanging card. None: this user can't look into that folder."""
    try:
        return sum(file.stat().st_mtime >= since_epoch for file in REPORTS.iterdir())
    except FileNotFoundError:
        return 0
    except OSError:
        return None


def card_lines() -> str:
    """Where `lost_cards` looks, for the report."""
    told = "the System log"
    return told + (", this user can't read LiveKernelReports" if _hangs(0) is None else " and LiveKernelReports")


def lost_cards(since_epoch: float) -> int:
    """How often the card hung since then. The log and the folder tell the same story, so the longer one counts."""
    told = sum(event.provider == "Display" and event.number == LOST_CARD for event in _errors(since_epoch))
    return max(told, _hangs(since_epoch) or 0)


def hard_resets(days: int) -> tuple[int, int]:
    """Starts after which Windows says that it had not been shut down before."""
    events = ask(time.time() - days * 86400, f"(Provider[@Name='{POWER}'] and EventID={CRASHED})",
                 f"(Provider[@Name='{STARTS}'] and EventID={STARTED})")
    return sum(event.provider == POWER for event in events), sum(event.provider == STARTS for event in events)
