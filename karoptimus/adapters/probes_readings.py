"""Tests that read what the system says: mains, brakes, the drive's health record.

Each one works in two steps. A snapshot is read from the real machine, then a function turns a snapshot into a
measurement. The planted fault is a changed copy of the real snapshot, sent through the same function.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

from karoptimus.adapters.base import Context, Measurement, NotChecked, Probe, metric
from karoptimus.adapters.linux_sensors import LinuxSensors, text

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
