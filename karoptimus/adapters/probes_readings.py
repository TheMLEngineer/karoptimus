"""Tests that read what the system says: mains, brakes, the drive's health record.

Each one works in two steps. A snapshot is read from the real machine, then a function turns a snapshot into a
measurement. The planted fault is a changed copy of the real snapshot, sent through the same function.
"""

import json
import os
import re
import shutil
import subprocess
import time
from email.utils import parsedate_to_datetime
from pathlib import Path

from karoptimus.adapters.base import Context, Measurement, NotChecked, Probe, metric
from karoptimus.adapters.linux_sensors import LinuxSensors, number, text

SAVERS = ("low-power", "quiet", "power-saver", "power")
UDISKS = "org.freedesktop.UDisks2"


def ask(*command: str, seconds: float = 20) -> str:
    """Runs a program of the system that only reads. No shell, and English answers."""
    if shutil.which(command[0]) is None:
        raise NotChecked("NO_SENSOR", f"{command[0]} isn't installed")
    answer = subprocess.run(command, capture_output=True, text=True, timeout=seconds, check=False,
                            env={**os.environ, "LC_ALL": "C"})
    if answer.returncode:
        locked = any(word in answer.stderr.lower() for word in ("access denied", "not authorized", "permission"))
        raise NotChecked("PRIVILEGE" if locked else "NO_SENSOR", f"{command[0]} gave an error")
    return answer.stdout


# ---- PWR-01 ----

def power_snapshot(sensors: LinuxSensors) -> dict:
    """The profile comes from the firmware if it has one, else from the processor's own preference."""
    profile = text(sensors.sys / "firmware/acpi/platform_profile")
    preference = text(sensors.sys / "devices/system/cpu/cpu0/cpufreq/energy_performance_preference")
    return {"on_mains": sensors.on_mains(), "profiles": [word for word in (profile, preference) if word]}


def saver_on(snapshot: dict) -> bool | None:
    return any(profile in SAVERS for profile in snapshot["profiles"]) if snapshot["profiles"] else None


def power_mode(snapshot: dict) -> Measurement:
    return Measurement([
        metric("on_mains", snapshot["on_mains"], "bool"), metric("power_saver", saver_on(snapshot), "bool"),
        metric("power_profile", " and ".join(snapshot["profiles"]), "text")], 0, "1 reading")


def pwr_01(sensors: LinuxSensors) -> Probe:
    snapshot = power_snapshot(sensors)
    return Probe(power_mode({"on_mains": False, "profiles": ["low-power"]}), power_mode(snapshot))


# ---- COOL-03 ----

def brakes(card: list[dict], processor: list[dict], card_limit_c: float | None, seconds: float) -> Measurement:
    """All samples of a stretch of time in one statement.

    Only the card tells a hardware brake from a warm one. The processor's brake counter moves for moments, and its
    temperature arrives later than the brake, so it counts as a warm brake and never as a stuck one.
    """
    seen = sorted({f"card {name}" for values in card for name in values.get("throttle", [])}
                  | {f"processor {name}" for values in processor for name in values.get("throttle", [])})
    heat = [values["temp_c"] for values in card if "temp_c" in values]
    # With a hardware brake, the coolest braked moment counts: that's where a stuck brake shows.
    braked = [values["temp_c"] for values in card if "HW_BRAKE" in values.get("throttle", []) and "temp_c" in values]
    at_c = min(braked) if braked else max(heat, default=None)
    known = card_limit_c is not None and at_c is not None and any("throttle" in values for values in card)
    return Measurement([
        metric("hw_brake", "card HW_BRAKE" in seen if known else None, "bool"),
        metric("margin_c", round(card_limit_c - at_c, 1) if known else None, "C"),
        metric("any_brake", bool(seen) if known else None, "bool"),
        metric("temp_limit_c", card_limit_c, "C"), metric("temp_at_c", at_c, "C"),
        metric("brakes_seen", ", ".join(seen) or "none", "text"),
        metric("brake_share_pct", round(100 * sum(bool(values.get("throttle")) for values in [*card, *processor])
                                        / max(1, len(card) + len(processor)), 1), "%"),
    ], 0, f"watched for {seconds:.0f} s: {len(card)} readings of the card, at most {busiest(card):.0f}% busy, and "
          f"{len(processor)} of the processor, at most {busiest(processor):.0f}% busy")


def busiest(samples: list[dict]) -> float:
    return max((values.get("util_pct", 0) for values in samples), default=0)


def cool_03(context: Context, card_limit_c: float | None, started: float) -> Probe:
    sidecar = context.sidecar
    seconds = sidecar.now() - started
    card, processor = sidecar.since(started, "gpu0"), sidecar.since(started, "cpu")
    if not card or card_limit_c is None:
        raise NotChecked("NO_SENSOR", "no card tells about its brakes")
    stuck = {**card[-1], "throttle": ["HW_BRAKE"], "temp_c": min(77, card_limit_c - 20)}
    return Probe(brakes([*card, stuck], processor, card_limit_c, seconds),
                 brakes(card, processor, card_limit_c, seconds))


# ---- SSD-01 ----

def drive_under(path: Path) -> str:
    """The name of the whole drive under a folder, for example nvme0n1. Goes through encryption and volumes."""
    number = os.stat(path).st_dev
    block = Path(f"/sys/dev/block/{os.major(number)}:{os.minor(number)}")
    if not block.exists():
        raise NotChecked("NO_SENSOR", "this folder isn't on a plain drive")
    block = block.resolve()
    while True:
        below = sorted((block / "slaves").glob("*")) if (block / "slaves").exists() else []
        if below:
            block = below[0].resolve()
        elif (block / "partition").exists():
            block = block.parent
        else:
            return block.name


def health_record(drive: str) -> dict:
    """The drive's own health record, through UDisks2 on the system bus. No root needed."""
    def bus(*command: str) -> object:
        return json.loads(ask("busctl", "--system", "--json=short", *command))["data"]
    where = bus("get-property", UDISKS, f"/org/freedesktop/UDisks2/block_devices/{drive}", f"{UDISKS}.Block", "Drive")
    if not drive.startswith("nvme"):
        return {"healthy": not bus("get-property", UDISKS, where, f"{UDISKS}.Drive.Ata", "SmartFailing")}
    nvme = f"{UDISKS}.NVMe.Controller"
    fresh = True
    try:        # asks the drive now. Without permission, the last record of the system is used, and we say so
        ask("busctl", "--system", "call", UDISKS, where, nvme, "SmartUpdate", "a{sv}", "1",
            "auth.no_user_interaction", "b", "true")
    except NotChecked:
        fresh = False
    record = bus("call", UDISKS, where, nvme, "SmartGetAttributes", "a{sv}", "0")[0]
    return {"fresh": fresh, "warnings": bus("get-property", UDISKS, where, nvme, "SmartCriticalWarning"),
            **{name: entry["data"] for name, entry in record.items()}}


def drive_health(record: dict) -> Measurement:
    if "healthy" in record:
        return Measurement([metric("health_ok", record["healthy"], "bool")], 0, "1 record", mode="RUN:LIMITED",
                           limited="this drive only says healthy or not")
    spare, least = record.get("avail_spare"), record.get("spare_thresh")
    age = "read now" if record["fresh"] else "the system's last record"
    return Measurement([
        metric("critical_warning", len(record["warnings"]), "count"),
        metric("media_errors", record.get("media_errors"), "count"),
        metric("spare_margin_pct", None if spare is None or least is None else spare - least, "%"),
        metric("percentage_used", record.get("percent_used"), "%"),
        metric("available_spare_pct", spare, "%"), metric("spare_threshold_pct", least, "%"),
    ], 0, f"1 record, {age}")


def is_sick(record: dict) -> bool:
    return not record.get("healthy", True) or bool(record.get("warnings")) or record.get("media_errors", 0) > 0


def ssd_01(context: Context, folder: Path) -> Probe:
    record = health_record(drive_under(folder))
    bad = {**record, "healthy": False} if "healthy" in record else {**record, "warnings": ["spare"]}
    if not is_sick(bad):
        raise RuntimeError("a sick record would not block the writes")
    context.writes_allowed = not is_sick(record)
    return Probe(drive_health(bad), drive_health(record))


# ---- PCIE-01 ----

GENERATIONS = {2.5: 1, 5.0: 2, 8.0: 3, 16.0: 4, 32.0: 5, 64.0: 6}


def link_limits(card: Path) -> tuple[int, int]:
    """The best generation and width that both ends can do: the card, and the slot it sits in."""
    ends = []
    for end in (card.resolve(), card.resolve().parent):
        speed, width = text(end / "max_link_speed"), number(end / "max_link_width")
        generation = GENERATIONS.get(float(speed.split()[0])) if speed else None
        if generation and width:
            ends.append((generation, int(width)))
    if len(ends) < 2:
        raise NotChecked("NO_LINK", "the link doesn't tell its limits")
    return min(end[0] for end in ends), min(end[1] for end in ends)


def link_state(samples: list[dict], limits: tuple[int, int], gb_s: float, seconds: float) -> Measurement:
    """The most common state while copying. At rest a link sleeps in generation 1, which says nothing."""
    states = [(values["pcie_gen"], values["pcie_lanes"]) for values in samples
              if "pcie_gen" in values and "pcie_lanes" in values]
    if not states:
        raise NotChecked("NO_SENSOR", "nobody could say how fast the link runs")
    generation, lanes = max(set(states), key=states.count)
    return Measurement([
        metric("lanes_ratio", lanes / limits[1], "ratio"), metric("gen_ratio", generation / limits[0], "ratio"),
        metric("lanes_now", lanes, "count"), metric("lanes_max", limits[1], "count"),
        metric("gen_now", generation, "count"), metric("gen_max", limits[0], "count"),
        metric("copy_gb_s", round(gb_s, 1), "GB/s"),
    ], round(seconds, 1), f"{len(states)} readings during {seconds:.0f} s of copying to the card")


# ---- SYS-03 ----

# Xids that mean the hardware. Others, such as 13, 31 or 43, usually come from a program, so they only make a note.
HARD_XIDS = {48, 62, 64, 74, 79, 94, 95}
XID = re.compile(r"NVRM: Xid \([^)]*\): (\d+)")
UNCORRECTED = re.compile(r"uncorrect(ed|able)|hardware error.*fatal|machine check: processor context corrupt"
                         r"|critical medium error|I/O error, dev (nvme|sd)", re.IGNORECASE)
CORRECTED = re.compile(r"(?<!un)correct(ed|able) error|PCIe Bus Error: severity=Corrected", re.IGNORECASE)


def count_log(lines: list[str]) -> tuple[int, int]:
    """Corrected and uncorrected errors in kernel lines. Only the counts leave this function."""
    corrected = uncorrected = 0
    for line in lines:
        xid = XID.search(line)
        if xid:
            hard = int(xid[1]) in HARD_XIDS
            corrected, uncorrected = corrected + (not hard), uncorrected + hard
        elif UNCORRECTED.search(line):
            uncorrected += 1
        elif CORRECTED.search(line):
            corrected += 1
    return corrected, uncorrected


def kernel_lines(since: float) -> list[str]:
    if shutil.which("journalctl") is None:
        raise NotChecked("NO_SENSOR", "journalctl isn't installed")
    answer = subprocess.run(["journalctl", "-k", "-b", "-q", "-o", "cat", "--no-pager", f"--since=@{since:.0f}"],
                            capture_output=True, text=True, errors="replace", timeout=60, check=False,
                            env={**os.environ, "LC_ALL": "C"})
    if answer.returncode:
        raise NotChecked("PRIVILEGE", "the kernel log isn't readable")
    return answer.stdout.splitlines()


def can_read_kernel_log() -> bool:
    """A user without the right gets an empty answer, not an error. Every boot writes lines, so empty means locked."""
    return bool(ask("journalctl", "-k", "-b", "-q", "-o", "cat", "--no-pager", "-n", "1").strip())


def counters(sys: Path, card: Path | None) -> dict[str, int]:
    """Error counters that the kernel keeps: PCI Express for the card, and memory with error correction."""
    found = {}
    for name, kind in (("aer_dev_correctable", "corrected"), ("aer_dev_nonfatal", "uncorrected"),
                       ("aer_dev_fatal", "uncorrected")):
        for line in (text(card / name) or "").splitlines() if card else []:
            if line.startswith("TOTAL"):
                found[f"{kind} {name}"] = int(line.split()[1])
    for place, kind in (("ce_count", "corrected"), ("ue_count", "uncorrected")):
        for file in sorted((sys / "devices/system/edac/mc").glob(f"mc*/{place}")):
            found[f"{kind} {file.parent.name}"] = int(number(file) or 0)
    return found


def new_errors(before: dict[str, int], after: dict[str, int], lines: list[str], seconds: float) -> Measurement:
    grown = {name: max(0, after[name] - before.get(name, 0)) for name in after}
    corrected, uncorrected = count_log(lines)
    corrected += sum(count for name, count in grown.items() if name.startswith("corrected"))
    uncorrected += sum(count for name, count in grown.items() if name.startswith("uncorrected"))
    return Measurement([metric("corrected_errors", corrected, "count"),
                        metric("uncorrected_errors", uncorrected, "count")], 0,
                       f"{len(lines)} new kernel lines and {len(after)} counters over {seconds:.0f} s")


def sys_03(sys: Path, card: Path | None, before: dict[str, int], since: float) -> Probe:
    if not can_read_kernel_log():
        raise NotChecked("PRIVILEGE", "the kernel log isn't readable for this user")
    lines, after, seconds = kernel_lines(since), counters(sys, card), time.time() - since
    planted = [*lines, "{1}[Hardware Error]: event severity: uncorrected"]
    return Probe(new_errors(before, after, planted, seconds), new_errors(before, after, lines, seconds))


# ---- SYS-06 ----

# Two servers, because a front page may come from a cache with an old time: github.com once lagged by 10 s.
CLOCK_SOURCES = ("https://www.cloudflare.com/cdn-cgi/trace", "https://www.google.com/generate_204")


def clock_skew(client=None) -> float:
    """How far this clock is from the servers'. The closer one counts: a cached answer lags, a wrong clock here is
    wrong for both. The answers have whole seconds, so up to 1 s means nothing."""
    try:
        import httpx
    except ImportError:
        raise NotChecked("NO_SENSOR", "httpx isn't installed") from None
    found = []
    with client or httpx.Client(headers={"User-Agent": "karoptimus"}, timeout=10) as asking:
        for address in CLOCK_SOURCES:
            try:
                before = time.time()
                answer = asking.head(address)
                middle = (before + time.time()) / 2
                there = parsedate_to_datetime(answer.headers["date"]).timestamp() + 0.5
                found.append(round(abs(middle - there), 1))
            except (httpx.HTTPError, KeyError, ValueError):
                continue
    if not found:
        raise NotChecked("NO_SENSOR", "no server told the time")
    return min(found)


def differences(now: dict[str, str], then: dict[str, str]) -> list[str]:
    return sorted(name for name in now.keys() | then.keys() if now.get(name) != then.get(name))


def what_changed(now: dict[str, str], then: dict[str, str], skew: float) -> Measurement:
    changed = differences(now, then)
    return Measurement([metric("changed_items", len(changed), "count"), metric("clock_skew_abs_s", skew, "s"),
                        metric("changed_item", ", ".join(changed) or "none", "text")], 0,
                       f"{len(now)} versions against the last clean run, and the time of two servers")


def sys_06(context: Context, now: dict[str, str]) -> Probe:
    skew, then = clock_skew(), context.history.last_versions()
    if then is None:
        raise NotChecked("NO_BASELINE", "first run on this machine: nothing to compare the versions with yet",
                         [metric("clock_skew_abs_s", skew, "s")])
    name = "gpu driver" if "gpu driver" in then else sorted(then)[0]
    return Probe(what_changed(now, {**then, name: "older"}, skew), what_changed(now, then, skew))
