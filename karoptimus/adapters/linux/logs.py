"""The kernel's log: what hardware writes when it fails, and starts that ended in the middle."""

import re
import subprocess
import time

from karoptimus.adapters.base import NotChecked, metric

# One made-up line for each test that reads the log. It goes through the same counting as the real ones.
PLANTED_NEW = "NVRM: Xid (PCI:0000:01:00): 79, GPU has fallen off the bus."
PLANTED_OLD = "mce: [Hardware Error]: Machine check events logged"

# What the kernel writes when hardware fails. Order matters: "uncorrected" also contains "corrected".
UNCORRECTED = re.compile(r"uncorrect(?:ed|able)|Machine Check Exception|I/O error|"
                         r"nvme\S*: .*(?:timeout|reset controller)|GPU has fallen off the bus", re.IGNORECASE)
CORRECTED = re.compile(r"corrected error|correctable error|severity=Correct|Hardware Error", re.IGNORECASE)


# At every start the kernel says that it will watch for errors. That isn't one.
READY = re.compile(r"collector initialized|error (?:reporting|handling|logging) .*enabled|"
                   r"(?:AER|DPC|EDAC|APEI|HEST|GHES)\b.*(?:enabled|initialized)", re.IGNORECASE)


# NVIDIA numbers the error lines of its driver. These mean lost data, or a card that needs a reset.
XID = re.compile(r"NVRM: Xid[^:]*(?:\([^)]*\))?: (\d+)", re.IGNORECASE)
HARD_XIDS = frozenset({48, 58, 62, 64, 74, 79, 80, 94, 95, 109, 119, 120, 140, 154})
# 63 and 92 mean that memory was repaired or often corrected. All others, such as 13 and 31, mostly come from a
# program that asked for something wrong. Both kinds are a NOTE: seen, and no proof of broken hardware.


def xids(lines: list[str]) -> list[int]:
    return [int(found[1]) for line in lines if (found := XID.search(line))]


def is_hard(line: str) -> bool:
    numbers = xids([line])
    return numbers[0] in HARD_XIDS if numbers else bool(UNCORRECTED.search(line))


def count_errors(lines: list[str]) -> tuple[int, int]:
    """Corrected and uncorrected ones."""
    lines = [line for line in lines if not READY.search(line)]
    hard = sum(map(is_hard, lines))
    return sum((bool(CORRECTED.search(line)) or bool(xids([line]))) and not is_hard(line) for line in lines), hard


def name_xids(lines: list[str]) -> list[dict]:
    """The numbers themselves, so that a reader can look them up."""
    numbers = sorted(set(xids(lines)))
    return [metric("xid_numbers", ", ".join(map(str, numbers)), "text")] if numbers else []


def journal(*what: str) -> list[str]:
    """Lines of the system log. No line is an answer only if this user may read the kernel's lines at all: journalctl
    gives everybody else an empty page, and that must never look like a clean month."""
    def ask(*words: str) -> subprocess.CompletedProcess:
        return subprocess.run(["journalctl", "-q", "--no-pager", *words], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=120, errors="replace")
    answer = ask(*what)
    if not answer.stdout.strip() and not ask("-k", "-n", "1", "-o", "cat").stdout.strip():
        raise NotChecked("PRIVILEGE", "this user can't read the kernel log")
    if answer.returncode and (answer.stderr.strip() or answer.stdout.strip()):      # 1 without a word: nothing found
        raise NotChecked("PRIVILEGE", "the system log can't be read")
    return answer.stdout.splitlines()


def kernel_log(*since: str) -> list[str]:
    return journal("-k", "-o", "cat", *since)


def new_lines(since_epoch: float) -> list[str]:
    """Everything the kernel has written since then."""
    return kernel_log("--since", f"@{int(since_epoch)}")


def old_lines(days: int) -> list[str]:
    """journalctl itself sorts out most lines. A month of them would keep Python busy, and the telemetry would wait."""
    return journal("_TRANSPORT=kernel", "--since", f"{days} days ago", "-o", "cat", "--case-sensitive=no",
                   "-g", r"xid|error|correct|machine check|timeout|reset|fallen off")


def card_lines() -> str:
    """Where `lost_cards` looks, for the report."""
    return "the driver's own error lines"


def lost_cards(since_epoch: float) -> int:
    """How often the driver has reported a hard error of the card since then."""
    return sum(number in HARD_XIDS for number in xids(new_lines(since_epoch)))


def hard_resets(days: int) -> tuple[int, int]:
    """Starts whose log stops in the middle. A system that goes down in order says so in its last lines."""
    broken = seen = 0
    for line in journal("--list-boots"):
        number, boot, *when = line.split()
        if not number.lstrip("-").isdigit() or number == "0":
            continue    # the heading, and the start that is still running
        if "T".join(when[-3:-1]) < time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - days * 86400)):
            continue
        seen += 1
        broken += not any("Journal stopped" in last for last in journal("-b", boot, "-n", "20", "-o", "cat"))
    return broken, seen
