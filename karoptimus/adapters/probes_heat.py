"""The cooling tests. One heat run serves all of them: a minute of rest, then full load on processor and card."""

import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from karoptimus.adapters import cpu, graphics, probes_compute
from karoptimus.adapters.base import Context, Measurement, NotChecked, Probe, metric
from karoptimus.adapters.load import Crew, for_seconds
from karoptimus.adapters.probes_host import Sums


@dataclass
class HeatRun:
    """What was seen. Speeds are counted every 6 seconds, in rounds per second."""
    load_s: float
    idle: dict[str, list[dict]] = field(default_factory=dict)       # device: sensor values at rest
    late: dict[str, list[dict]] = field(default_factory=dict)       # the last third of the load
    loaded: dict[str, list[dict]] = field(default_factory=dict)     # all of the load
    fans_idle: dict[str, float] = field(default_factory=dict)
    fans_hot: dict[str, float] = field(default_factory=dict)
    speeds: dict[str, list[float]] = field(default_factory=dict)    # part: speed over time
    slowed: dict[str, list[float]] = field(default_factory=dict)    # the same with real pauses, the planted fault


def heat_run(context: Context, card: graphics.Card | None, fans: Callable[[], dict[str, float]],
             rest_s: float = 60, load_s: float = 900, slow_s: float = 60,
             step_s: float = 6) -> HeatRun:
    seen, sidecar = HeatRun(load_s), context.sidecar
    seen.fans_idle = rest(context, fans, rest_s)
    seen.idle = {device: sidecar.since(sidecar.now() - 5, device) for device in ("cpu", "gpu0")}
    sums = Sums()
    job = None
    if card:
        a, b = probes_compute.whole_numbers(2048, np.random.default_rng(3))
        job = card.job(a.astype(np.float32), b.astype(np.float32))
    started, pause = sidecar.now(), 0.0      # pause: seconds of waiting for each second of work

    def work(_: int) -> None:
        start = time.perf_counter()
        sums.work()
        if pause:
            time.sleep(pause * (time.perf_counter() - start))

    def speeds_for(seconds: float, crew: Crew) -> dict[str, list[float]]:
        found: dict[str, list[float]] = {}
        begin = time.perf_counter()
        while time.perf_counter() - begin < seconds and not crew.broken:
            rounds, products, start = sum(crew.rounds.values()), 0, time.perf_counter()
            while time.perf_counter() - start < step_s:
                context.go_on()
                if job:
                    time.sleep(pause * job.run())
                    products += 1
                else:
                    time.sleep(0.1)
            took = time.perf_counter() - start
            found.setdefault("processor", []).append((sum(crew.rounds.values()) - rounds) / took)
            if job:
                found.setdefault("card", []).append(products / took)
        return found
    try:
        # One core stays free, or the thread that feeds the card would starve and the card would look slow.
        with Crew(list(cpu.one_per_core())[:-1], work) as crew:
            seen.speeds = speeds_for(load_s, crew)
            seen.fans_hot = fans()
            seen.loaded = {device: sidecar.since(started, device) for device in ("cpu", "gpu0")}
            seen.late = {device: sidecar.since(started + load_s * 2 / 3, device) for device in ("cpu", "gpu0")}
            pause = 3 / 7       # 30% slower
            seen.slowed = speeds_for(slow_s, crew)
    finally:
        if job:
            job.free()
    return seen


def rest(context: Context, fans: Callable[[], dict[str, float]], least_s: float, most_s: float = 300) -> dict:
    """Waits until fans and heat have settled: no fan got slower and nothing got cooler within half a minute."""
    began, step = time.perf_counter(), min(30.0, least_s)

    def state() -> tuple[dict, float]:
        heat = [values["temp_c"] for device in ("cpu", "gpu0")
                for values in context.sidecar.since(context.sidecar.now() - 5, device) if "temp_c" in values]
        return fans(), statistics.median(heat) if heat else 0.0
    rpm, heat = state()
    while True:
        for_seconds(context.go_on, step)
        rpm_now, heat_now = state()
        settled = heat_now > heat - 2 and all(rpm_now[name] > 0.95 * rpm.get(name, 0) for name in rpm_now)
        passed = time.perf_counter() - began
        if passed >= most_s or (settled and passed >= least_s):
            return rpm_now
        rpm, heat = rpm_now, heat_now


def _middle(values: list[float]) -> float:
    return statistics.median(values)


# ---- COOL-01 ----

def slowing(speeds: dict[str, list[float]], load_s: float) -> Measurement:
    """The last minute against minute 3, for each part. The slower part counts."""
    ratios = {}
    minute = min(max(1, round(len(next(iter(speeds.values()))) * 60 / load_s)),
                 max(1, len(next(iter(speeds.values()))) // 5))
    for part, found in speeds.items():
        early = found[2 * minute:3 * minute] or found[:minute]
        ratios[part] = _middle(found[-minute:]) / _middle(early)
    worst = min(ratios, key=ratios.get)
    first = speeds[worst][0] / _middle(speeds[worst][-minute:])
    return Measurement([metric("hot_speed_ratio", round(ratios[worst], 3), "ratio"),
                        metric("part", worst, "text"), metric("first_10_s_ratio", round(first, 3), "ratio")],
                       round(load_s, 1), f"{load_s / 60:.0f} min of full load on {' and '.join(speeds)}")


def cool_01(seen: HeatRun) -> Probe:
    """The plant is one more minute in which processor and card really wait 30% of the time."""
    slowed = {part: [*found[:-len(seen.slowed[part])], *seen.slowed[part]] for part, found in seen.speeds.items()}
    return Probe(slowing(slowed, seen.load_s), slowing(seen.speeds, seen.load_s))


# ---- COOL-02 ----

def levelling(late: dict[str, list[dict]], seconds: float) -> Measurement:
    rises, hot = {}, False
    for device, samples in late.items():
        heat = [values["temp_c"] for values in samples if "temp_c" in values]
        edge = max(1, len(heat) // 10)
        if heat:
            rises[device] = statistics.mean(heat[-edge:]) - statistics.mean(heat[:edge])
        hot |= any({"THERMAL", "HW_BRAKE"} & set(values.get("throttle", [])) for values in samples)
    return Measurement([metric("rise_c", round(max(rises.values()), 1) if rises else None, "C"),
                        metric("throttled", hot, "bool")], round(seconds, 1),
                       f"the last {seconds / 60:.0f} min of the heat run, {' and '.join(rises)}")


def cool_02(seen: HeatRun) -> Probe:
    def rising(samples: list[dict]) -> list[dict]:
        return [{**values, "temp_c": values["temp_c"] + 6 * place / len(samples), "throttle": []}
                for place, values in enumerate(samples) if "temp_c" in values]
    late = {device: samples for device, samples in seen.late.items() if samples}
    return Probe(levelling({device: rising(samples) for device, samples in late.items()}, seen.load_s / 3),
                 levelling(late, seen.load_s / 3))


# ---- COOL-04 ----

def cool_04(context: Context, seen: HeatRun) -> Probe:
    rest = [values["temp_c"] for values in seen.idle.get("gpu0", []) if "temp_c" in values]
    late = [values for values in seen.late.get("gpu0", []) if "temp_c" in values and "power_w" in values]
    if not rest or not late:
        raise NotChecked("NO_SENSOR", "the card doesn't tell its temperature and power")
    cool, hot = _middle(rest), _middle([values["temp_c"] for values in late])
    watts = _middle([values["power_w"] for values in late])
    resistance = (hot - cool) / watts
    context.remember["heat_resistance"] = resistance
    best = context.history.reference("heat_resistance", higher_is_better=False)
    facts = [metric("temp_idle_c", cool, "C"), metric("temp_at_c", hot, "C"), metric("power_w", round(watts, 1), "W")]
    if best is None:
        raise NotChecked("NO_BASELINE", "no earlier heat run to compare with",
                         [metric("heat_resistance_c_per_w", round(resistance, 3), "C/W"), *facts])

    def measured(value: float) -> Measurement:
        return Measurement([metric("heat_resistance_vs_best", round(value / best, 3), "ratio"),
                            metric("heat_resistance_c_per_w", round(value, 3), "C/W"),
                            metric("baseline_ref_c_per_w", round(best, 3), "C/W"), *facts], round(seen.load_s, 1),
                           f"after {seen.load_s / 60:.0f} min of load, against the best earlier run")
    # 30% on top of this machine's own best value, so that a plant is visible on a day better than any before.
    return Probe(measured(max(resistance, best) * 1.3), measured(resistance))


# ---- COOL-05 ----

def hot_spot(samples: list[dict], limit_c: float | None, seconds: float) -> Measurement:
    """The brake and the distance to the limit, taken from the same reading."""
    known = [values for values in samples if "temp_c" in values and "throttle" in values]
    braked = [values for values in known if {"THERMAL", "HW_BRAKE"} & set(values["throttle"])]
    if limit_c is None or not known:
        return Measurement([metric("thermal_brake", None, "bool"), metric("margin_c", None, "C")], seconds)
    at = min(braked, key=lambda values: values["temp_c"]) if braked else max(known, key=lambda values: values["temp_c"])
    return Measurement([metric("thermal_brake", bool(braked), "bool"),
                        metric("margin_c", round(limit_c - at["temp_c"], 1), "C")], round(seconds, 1),
                       f"{len(known)} readings of the card under load")


def cool_05(samples: list[dict], limit_c: float | None, seconds: float) -> Probe:
    if not samples or limit_c is None:
        raise NotChecked("NO_SENSOR", "no card tells about its brakes")
    planted = {**samples[-1], "temp_c": limit_c - 22, "throttle": ["THERMAL"]}
    return Probe(hot_spot([*samples, planted], limit_c, seconds), hot_spot(samples, limit_c, seconds))


# ---- COOL-06 ----

def speeding_up(idle: dict[str, float], hot: dict[str, float]) -> Measurement:
    """Fans that stand still at rest count as speeding up as soon as they turn."""
    ratios = {name: (hot[name] / rpm if rpm else (2.0 if hot[name] else 0.0)) for name, rpm in idle.items()
              if name in hot}
    weakest = min(ratios, key=ratios.get)
    return Measurement([metric("weakest_fan_ratio", round(ratios[weakest], 3), "ratio"),
                        metric("fan", weakest, "text"), metric("rpm_idle", idle[weakest], "rpm"),
                        metric("rpm_hot", hot[weakest], "rpm")], 0, f"{len(ratios)} fans, at rest and hot")


def cool_06(context: Context, seen: HeatRun) -> Probe:
    """At rest means the slowest speed that a fan ever showed at rest. After hard work, fans keep turning fast for
    minutes, and a good fan would look stuck."""
    for name, rpm in seen.fans_idle.items():
        known = context.history.reference_lowest(f"rpm_rest_{name}")
        seen.fans_idle[name] = context.remember[f"rpm_rest_{name}"] = min(rpm, rpm if known is None else known)
    if not set(seen.fans_idle) & set(seen.fans_hot):
        raise NotChecked("NO_SENSOR", "no fan tells its speed")
    stuck = next(iter(set(seen.fans_idle) & set(seen.fans_hot)))
    held = {**seen.fans_hot, stuck: seen.fans_idle[stuck]}
    return Probe(speeding_up(seen.fans_idle, held), speeding_up(seen.fans_idle, seen.fans_hot))
