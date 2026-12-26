"""Tests that only read what the machine already knows."""

import json
import re
import subprocess
import time
from email.utils import parsedate_to_datetime

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.linux.bench import Linux, probe

HARD_BRAKES = {"HW_BRAKE"}


@probe("PWR-01")
def source_and_mode(bench: Linux) -> Found:
    def read(on_mains: bool | None, saver: bool | None) -> Measurement:
        return Measurement([metric("on_mains", on_mains, "bool"), metric("power_saver", saver, "bool")],
                           coverage="one look at the power supply and the power profile")
    return Found(read(False, True), read(bench.sensors.on_mains(), bench.power_saver()))


def brakes(looks: list[tuple[dict, float | None]], coverage: str) -> Measurement:
    """Did anything slow the chips down, and how far were they from their limit in that moment?"""
    known = [(values, limit) for values, limit in looks if "throttle" in values]
    margins = [limit - values["temp_c"] for values, limit in known if limit and "temp_c" in values]
    hard = [limit - values["temp_c"] for values, limit in known
            if HARD_BRAKES & set(values["throttle"]) and limit and "temp_c" in values]
    margin = max(hard) if hard else min(margins, default=None)
    return Measurement([metric("hw_brake", any(HARD_BRAKES & set(values["throttle"]) for values, _ in known)
                               if known else None, "bool"),
                        metric("margin_c", margin, "C", 1),
                        metric("any_brake", any(values["throttle"] for values, _ in known) if known else None, "bool")],
                       coverage=coverage)


@probe("COOL-03")
def brakes_of_this_run(bench: Linux) -> Found:
    """Looks back at the whole run. The processor counts its brakes itself, the card tells them in every look."""
    sidecar = bench.run.sidecar
    seconds = sidecar.now() - bench.started
    limit = bench.nvidia.heat_limits().stop_c if bench.nvidia else None
    looks = [(values, limit) for values in sidecar.since(bench.started, "gpu0")]
    slowed = bench.sensors.processor_brakes() - bench.brakes_before
    hottest = max((values["temp_c"] for values in sidecar.since(bench.started, "cpu") if "temp_c" in values),
                  default=None)
    if hottest is not None:
        looks.append(({"temp_c": hottest, "throttle": ["THERMAL"] if slowed > 0 else []},
                      bench.sensors.heat_limit_c()))
    if not looks:
        raise NotChecked("NO_SENSOR", "neither the processor nor a card tells about its brakes")
    told = f"{len(looks)} looks in {seconds:.0f} s, processor slowed down {slowed} times"
    planted = ({"temp_c": 77.0, "throttle": ["HW_BRAKE"]}, 100.0)
    return Found(brakes([*looks, planted], "the same looks and one made-up hardware brake at 77 °C"),
                 brakes(looks, told))


def health(record: dict) -> Measurement:
    return Measurement([metric("critical_warning", record["critical_warning"], "count"),
                        metric("media_errors", record["media_errors"], "count"),
                        metric("spare_margin_pct", record["avail_spare"] - record["spare_thresh"], "%"),
                        metric("percentage_used", record["percent_used"], "%")],
                       coverage="the drive's own record, read through UDisks2")


def drive_record() -> dict:
    """The health record of the first NVMe drive. UDisks2 reads it as root and tells everybody."""
    def ask(*question: str) -> object:
        answer = subprocess.run(["busctl", "--system", "--json=short", "call", "org.freedesktop.UDisks2", *question],
                                capture_output=True, text=True, timeout=20)
        if answer.returncode:
            raise NotChecked("NO_SENSOR", "UDisks2 gives no answer")
        return json.loads(answer.stdout)["data"][0]
    controller = "org.freedesktop.UDisks2.NVMe.Controller"
    try:
        things = ask("/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        path, parts = next((path, parts) for path, parts in things.items() if controller in parts)
        details = ask(path, controller, "SmartGetAttributes", "a{sv}", "0")
    except (StopIteration, FileNotFoundError) as error:
        raise NotChecked("NO_SENSOR", "no NVMe drive that UDisks2 knows") from error
    warnings = parts[controller]["SmartCriticalWarning"]["data"]
    return {name: entry["data"] for name, entry in details.items()} | {"critical_warning": len(warnings)}


@probe("SSD-01")
def drive_health(bench: Linux) -> Found:
    record = drive_record()
    return Found(health(record | {"critical_warning": 1}), health(record))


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
        return subprocess.run(["journalctl", "-q", "--no-pager", *words], capture_output=True, text=True, timeout=120,
                              errors="replace")
    answer = ask(*what)
    if not answer.stdout.strip() and not ask("-k", "-n", "1", "-o", "cat").stdout.strip():
        raise NotChecked("PRIVILEGE", "this user can't read the kernel log")
    if answer.returncode and (answer.stderr.strip() or answer.stdout.strip()):      # 1 without a word: nothing found
        raise NotChecked("PRIVILEGE", "the system log can't be read")
    return answer.stdout.splitlines()


def kernel_log(*since: str) -> list[str]:
    return journal("-k", "-o", "cat", *since)


@probe("SYS-03")
def new_errors(bench: Linux) -> Found:
    lines = kernel_log("--since", f"@{int(bench.started_epoch)}")
    links = {name: count - bench.link_errors_before[name] for name, count in bench.link_errors().items()}
    seconds = time.time() - bench.started_epoch

    def measured(log: list[str], coverage: str) -> Measurement:
        soft, hard = count_errors(log)
        return Measurement([metric("corrected_errors", soft + links["aer_correctable"], "count"),
                            metric("uncorrected_errors", hard + links["aer_uncorrectable"], "count"), *name_xids(log)],
                           coverage=coverage)
    planted = "NVRM: Xid (PCI:0000:01:00): 79, GPU has fallen off the bus."
    return Found(measured([*lines, planted], "the same log and one made-up error of the card"),
                 measured(lines, f"{len(lines)} new kernel lines and all PCIe counters in {seconds:.0f} s"))


def clock_skew_s(timeout_s: float = 5) -> float:
    """Against the Date header of two large sites. The one that agrees better counts, a stored page may be old."""
    import httpx
    skews = []
    for url in ("https://www.cloudflare.com/cdn-cgi/trace", "https://www.google.com/generate_204"):
        try:
            before = time.time()
            answer = httpx.get(url, timeout=timeout_s)
            middle = (before + time.time()) / 2
            skews.append(abs(middle - parsedate_to_datetime(answer.headers["date"]).timestamp() - 0.5))
        except (httpx.HTTPError, KeyError, ValueError):
            continue
    if not skews:
        raise NotChecked("NO_LINK", "no network, so nobody can tell the right time")
    return min(skews)


@probe("SYS-06")
def what_changed(bench: Linux) -> Found:
    now, before = bench.versions(), bench.run.history.last_versions()
    skew = clock_skew_s(1 if bench.run.level == "PULSE" else 5)
    clock = metric("clock_skew_abs_s", skew, "s", 1)
    if before is None:
        raise NotChecked("NO_BASELINE", "no earlier run to compare with", [clock])

    def measured(old: dict[str, str], coverage: str) -> Measurement:
        changed = sorted(name for name in now.keys() | old.keys() if now.get(name) != old.get(name))
        named = [metric("changed_item", ", ".join(changed), "text")] if changed else []
        return Measurement([metric("changed_items", len(changed), "count"), clock, *named], 1, coverage)
    planted = measured(now | {"gpu": "1.0"}, "as if the best day had another graphics driver")
    if planted.metrics[-1]["value"] != "gpu":       # the change must be named, not only counted
        planted = Measurement([metric("changed_items", 0, "count"), clock], 1, "the change wasn't named")
    return Found(planted, measured(before, f"{len(now)} versions against the last clean run"))
