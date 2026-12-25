"""Tests that only read what the machine already knows."""

import json
import subprocess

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
