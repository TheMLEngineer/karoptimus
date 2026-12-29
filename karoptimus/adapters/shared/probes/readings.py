"""Tests that only read what the machine already knows."""

import time
from email.utils import parsedate_to_datetime

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.here import logs, storage
from karoptimus.adapters.shared.bench import OFFLINE, Bench, probe

HARD_BRAKES = {"HW_BRAKE"}
OURSELVES = ("karoptimus", "numpy")     # this program and its own arithmetic. They come with an update of KarOptimus


@probe("PWR-01")
def source_and_mode(bench: Bench) -> Found:
    def read(on_mains: bool | None, saver: bool | None) -> Measurement:
        return Measurement([metric("on_mains", on_mains, "bool"), metric("power_saver", saver, "bool")],
                           coverage="one look at the power supply and the power profile")
    return Found(read(False, True), read(bench.sensors.on_mains(), bench.power_saver()))


def brakes(looks: list[tuple[dict, float | None]], coverage: str) -> Measurement:
    """Did anything slow the chips down, and how far were they from their limit in that moment?"""
    known = [(values, limit) for values, limit in looks if "throttle" in values]
    in_degrees = any("temp_c" in values for values, _ in known)       # else nobody can tell which brake it was
    margins = [limit - values["temp_c"] for values, limit in known if limit and "temp_c" in values]
    hard = [limit - values["temp_c"] for values, limit in known
            if HARD_BRAKES & set(values["throttle"]) and limit and "temp_c" in values]
    margin = max(hard) if hard else min(margins, default=None)
    return Measurement([metric("hw_brake", any(HARD_BRAKES & set(values["throttle"]) for values, _ in known)
                               if in_degrees else None, "bool"),
                        metric("margin_c", margin, "C", 1),
                        metric("any_brake", any(values["throttle"] for values, _ in known) if known else None, "bool")],
                       coverage=coverage)


@probe("COOL-03")
def brakes_of_this_run(bench: Bench) -> Found:
    """Looks back at the whole run. The processor counts its brakes itself, the card tells them in every look."""
    sidecar = bench.run.sidecar
    seconds = sidecar.now() - bench.started
    limit = bench.gpu.heat_limits().stop_c if bench.gpu else None
    looks = [(values, limit) for values in sidecar.since(bench.started, "gpu0")]
    slowed = bench.sensors.processor_brakes() - bench.brakes_before
    hottest = max((values["temp_c"] for values in sidecar.since(bench.started, "cpu") if "temp_c" in values),
                  default=None)
    if hottest is not None:
        looks.append(({"temp_c": hottest, "throttle": ["THERMAL"] if slowed > 0 else []},
                      bench.sensors.heat_limit_c()))
    # Windows tells that the processor is held back, but not its degrees.
    looks += [(values, None) for values in sidecar.since(bench.started, "cpu")
              if "throttle" in values and "temp_c" not in values]
    if not any("throttle" in values for values, _ in looks):
        raise NotChecked("NO_SENSOR", "neither the processor nor a card tells about its brakes")
    told = f"{len(looks)} looks in {seconds:.0f} s, processor slowed down {slowed} times"
    planted = ({"temp_c": 77.0, "throttle": ["HW_BRAKE"]}, 100.0)
    real = brakes(looks, told)
    real.metrics += [metric(f"{device}_limit_c", degrees, "C", 1)       # for the reader. No mark uses them
                     for device, degrees in (("cpu", bench.limits().get("cpu")), ("gpu", bench.limits().get("gpu0")))
                     if degrees]
    return Found(brakes([*looks, planted], "the same looks and one made-up hardware brake at 77 °C"), real)


def health(record: dict) -> Measurement:
    """The drive's own numbers, or only yes or no where the system tells no more."""
    if "health_ok" in record:
        return Measurement([metric("health_ok", record["health_ok"], "bool")], coverage=record["source"],
                           mode="RUN:LIMITED", limited="the system tells only whether the drive calls itself fine")
    return Measurement([metric("critical_warning", record["critical_warning"], "count"),
                        metric("media_errors", record["media_errors"], "count"),
                        metric("spare_margin_pct", record["avail_spare"] - record["spare_thresh"], "%"),
                        metric("percentage_used", record["percent_used"], "%")], coverage=record["source"])


def damaged(record: dict) -> bool:
    return bool(record.get("critical_warning") or record.get("media_errors") or record.get("health_ok") is False)


@probe("SSD-01")
def drive_health(bench: Bench) -> Found:
    record = storage.drive_record()
    worse = {"health_ok": False} if "health_ok" in record else {"critical_warning": 1}
    return Found(health(record | worse), health(record))


@probe("SYS-03")
def new_errors(bench: Bench) -> Found:
    lines = logs.new_lines(bench.started_epoch)
    links = {name: count - bench.link_errors_before[name] for name, count in bench.link_errors().items()}
    seconds = time.time() - bench.started_epoch

    def measured(log: list, coverage: str) -> Measurement:
        soft, hard = logs.count_errors(log)
        return Measurement([metric("corrected_errors", soft + links["aer_correctable"], "count"),
                            metric("uncorrected_errors", hard + links["aer_uncorrectable"], "count"),
                            *logs.name_xids(log)], coverage=coverage)
    return Found(measured([*lines, logs.PLANTED_NEW], "the same log and one made-up error of the card"),
                 measured(lines, f"{len(lines)} new lines about hardware in {seconds:.0f} s, from {bench.errors_from}"))


def clock_skew_s(timeout_s: float = 5) -> float:
    """Against the Date header of two large sites. The one that agrees better counts, a stored page may be old. HEAD
    asks for the header alone, and nothing about this machine is told."""
    import httpx
    skews = []
    for url in ("https://www.cloudflare.com/", "https://www.google.com/generate_204"):
        try:
            before = time.time()
            answer = httpx.head(url, timeout=timeout_s)
            middle = (before + time.time()) / 2
            skews.append(abs(middle - parsedate_to_datetime(answer.headers["date"]).timestamp() - 0.5))
        except (httpx.HTTPError, KeyError, ValueError):
            continue
    if not skews:
        raise NotChecked("NO_LINK", "no network, so nobody can tell the right time")
    return min(skews)


def without_us(versions: dict[str, str]) -> dict[str, str]:
    """An update of KarOptimus is told, but it's never a finding: only system, driver, firmware and engine count."""
    return {name: version for name, version in versions.items() if name not in OURSELVES}


@probe("SYS-06")
def what_changed(bench: Bench) -> Found:
    now, before = bench.versions(), bench.run.history.last_versions()
    if bench.run.offline:       # the versions are compared all the same
        clock, less = [], {"mode": "RUN:LIMITED",
                           "limited": f"{OFFLINE}: the clock wasn't compared with the internet"}
    else:
        skew = clock_skew_s(1 if bench.run.level == "PULSE" else 5)
        clock, less = [metric("clock_skew_abs_s", skew, "s", 1)], {}
    if before is None:
        raise NotChecked("NO_BASELINE", "no earlier run to compare with", clock)

    def measured(old: dict[str, str], coverage: str) -> Measurement:
        new, old = without_us(now), without_us(old)
        changed = sorted(name for name in new.keys() | old.keys() if new.get(name) != old.get(name))
        named = [metric("changed_item", ", ".join(changed), "text")] if changed else []
        return Measurement([metric("changed_items", len(changed), "count"), *clock, *named], 1, coverage, **less)
    planted = measured(now | {"gpu": "1.0"}, "as if the best day had another graphics driver")
    if planted.metrics[-1]["value"] != "gpu":       # the change must be named, not only counted
        planted = Measurement([metric("changed_items", 0, "count"), *clock], 1, "the change wasn't named", **less)
    told = f"{len(without_us(now))} versions against the last clean run"
    updated = [f"{name} from {before[name]} to {now[name]}" for name in OURSELVES
               if name in before and name in now and before[name] != now[name]]
    if updated:
        told += f". app_version_changed: {', '.join(updated)}. That's an update of KarOptimus itself and doesn't count"
    return Found(planted, measured(before, told))
