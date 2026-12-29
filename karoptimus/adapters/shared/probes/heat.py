"""The cooling tests. One heat run serves five of them: rest, a quarter of an hour of full load, then a planted
minute in which everybody really works 30% slower."""

import statistics
import time
from dataclasses import dataclass, field

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.here import system
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.card import Product, exact_matrices
from karoptimus.adapters.shared.crew import Crew, pause
from karoptimus.adapters.shared.probes.host import KnownSums

STEP_S = 5.0            # speeds are counted in steps of this length
PLANT_REST = 3 / 7      # so much rest per work makes 30% less


@dataclass
class HeatRun:
    load_s: float
    fans_calm: dict[str, float] = field(default_factory=dict)
    fans_hot: dict[str, float] = field(default_factory=dict)
    calm: dict[str, list[dict]] = field(default_factory=dict)       # device: looks at rest
    hot: dict[str, list[dict]] = field(default_factory=dict)        # all looks under load
    late: dict[str, list[dict]] = field(default_factory=dict)       # the last third of them
    speeds: dict[str, list[float]] = field(default_factory=dict)    # part: rounds per second, step by step
    slowed: dict[str, list[float]] = field(default_factory=dict)    # the same in the planted minute
    told: bool = False

    def once(self, plant: Measurement, real: Measurement) -> Found:
        """Several tests read this one run. Only the first may count its time, or the report would claim it again."""
        real.seconds, self.told = 0 if self.told else round(self.load_s, 1), True
        return Found(plant, real)


def settle(bench: Bench, least_s: float, most_s: float) -> dict[str, float]:
    """Fans go on turning fast for minutes after hard work. Waits until neither fans nor heat fall any more."""
    step, began = min(20.0, least_s), time.perf_counter()

    def state() -> tuple[dict[str, float], float]:
        side = bench.run.sidecar
        heat = [look["temp_c"] for device in ("cpu", "gpu0") for look in side.since(side.now() - 5, device)
                if "temp_c" in look]
        return bench.sensors.fans(), statistics.mean(heat) if heat else 0.0
    fans, heat = state()
    while True:
        pause(step, bench.run.go_on)
        fans_now, heat_now = state()
        calm = heat_now > heat - 1.5 and all(rpm >= 0.95 * fans.get(name, 0) for name, rpm in fans_now.items())
        passed = time.perf_counter() - began
        if passed >= least_s and (calm or passed >= most_s):
            return fans_now
        fans, heat = fans_now, heat_now


def heat_run(bench: Bench) -> HeatRun:
    """Once per run, whichever of the five tests asks first."""
    if bench.heat is not None:
        return bench.heat
    side, sums = bench.run.sidecar, KnownSums()
    seen, slow_s = HeatRun(bench.lasting(900)), bench.lasting(60)
    seen.fans_calm = settle(bench, bench.lasting(60), bench.lasting(300))
    devices = ("cpu", "machine", "gpu0") if bench.has_graphics() else ("cpu", "machine")
    seen.calm = {device: side.since(side.now() - 5, device) for device in devices}
    job = None
    if bench.has_graphics():
        a, b = exact_matrices(2048, 16_777_216, np.random.default_rng(8))
        job = Product(bench.card(), a, b)
        job.run()

    def speeds(crew: Crew, seconds: float) -> dict[str, list[float]]:
        found: dict[str, list[float]] = {"processor": [], **({"card": []} if job else {})}
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            start, rounds, products = time.perf_counter(), crew.total, 0
            while time.perf_counter() - start < min(STEP_S, seconds / 3):
                bench.run.go_on()
                if job:
                    took = job.run()
                    products += 1
                    time.sleep(crew.rest * took)
                else:
                    time.sleep(0.1)
            took = time.perf_counter() - start
            found["processor"].append((crew.total - rounds) / took)
            if job:
                found["card"].append(products / took)
        return found
    try:
        begin = side.now()
        # One core stays free. It feeds the card, and a card that waits for orders would look slow.
        cores = list(system.cores())
        with Crew(cores[:-1] or cores, lambda _: sums.answer()) as crew:
            seen.speeds = speeds(crew, seen.load_s)
            seen.fans_hot = bench.sensors.fans()
            seen.hot = {device: side.since(begin, device) for device in devices}
            seen.late = {device: side.since(begin + seen.load_s * 2 / 3, device) for device in devices}
            crew.rest = PLANT_REST
            seen.slowed = speeds(crew, slow_s)
    finally:
        if job:
            job.close()
    bench.heat = seen
    return seen


def last_against_early(speeds: dict[str, list[float]], load_s: float) -> Measurement:
    """The last minute against minute 3. The part that lost more counts."""
    results = {}
    for part, steps in speeds.items():
        minute = max(1, min(round(len(steps) * 60 / load_s), len(steps) // 4))
        early, late = statistics.median(steps[2 * minute:3 * minute]), statistics.median(steps[-minute:])
        results[part] = (late / early, late, early, steps[0] / late)
    part = min(results, key=lambda name: results[name][0])
    ratio, late, early, first = results[part]
    return Measurement([metric("hot_speed_ratio", ratio, "ratio", 3), metric("hot_speed", late, "rounds/s", 2),
                        metric("cold_speed", early, "rounds/s", 2), metric("first_10_s_ratio", first, "ratio", 3),
                        metric("part", part, "text")], load_s,
                       f"{load_s / 60:.1f} min of full load on {' and '.join(speeds)}")


@probe("COOL-01")
def speed_when_hot(bench: Bench) -> Found:
    seen = heat_run(bench)
    planted = {part: [*steps[:-len(seen.slowed[part])], *seen.slowed[part]] for part, steps in seen.speeds.items()}
    return seen.once(last_against_early(planted, seen.load_s), last_against_early(seen.speeds, seen.load_s))


def levelling(late: dict[str, list[dict]], seconds: float) -> Measurement:
    """A power cap isn't heat. But a part that tells no degrees can't show that, so there every brake counts."""
    rises, flags, told = {}, set(), False
    for device, looks in late.items():
        heat = [look["temp_c"] for look in looks if "temp_c" in look]
        edge = max(1, len(heat) // 8)
        if heat:
            rises[device] = statistics.mean(heat[-edge:]) - statistics.mean(heat[:edge])
        seen = {flag for look in looks for flag in look.get("throttle", [])}
        flags |= seen & {"THERMAL", "HW_BRAKE"} if heat else seen
        told = told or bool(heat) or any("throttle" in look for look in looks)
    return Measurement([metric("rise_c", max(rises.values()) if rises else None, "C", 1),
                        metric("throttled", bool(flags) if told else None, "bool")], round(seconds, 1),
                       f"the last {seconds / 60:.1f} min of the heat run"
                       + (f" on {' and '.join(rises)}" if rises else ", without degrees"))


@probe("COOL-02")
def levels_off(bench: Bench) -> Found:
    seen = heat_run(bench)
    climbing = {device: [{**look, "temp_c": look["temp_c"] + 6 * place / len(looks), "throttle": []}
                         for place, look in enumerate(looks) if "temp_c" in look]
                for device, looks in seen.late.items() if device != "machine"}
    if not any(climbing.values()):      # no degrees anywhere, so the planted fault is a brake
        climbing["cpu"] = [*seen.late.get("cpu", []), {"throttle": ["THERMAL"]}]
    return seen.once(levelling(climbing, seen.load_s / 3), levelling(
        {device: looks for device, looks in seen.late.items() if device != "machine"}, seen.load_s / 3))


@probe("COOL-04")
def degrees_per_watt(bench: Bench) -> Found:
    seen = heat_run(bench)
    calm = [look["temp_c"] for look in seen.calm.get("gpu0", []) if "temp_c" in look]
    late = [(look["temp_c"], look["power_w"]) for look in seen.late.get("gpu0", [])
            if {"temp_c", "power_w"} <= set(look)]
    if not calm or not late:
        raise NotChecked("NO_SENSOR", "the card doesn't tell its heat and its power")
    cool, hot = statistics.median(calm), statistics.median(heat for heat, _ in late)
    watts = statistics.median(power for _, power in late)
    now, best = (hot - cool) / watts, bench.run.history.reference("c_per_w", higher_is_better=False)
    bench.run.values["c_per_w"] = now
    facts = [metric("temp_idle_c", cool, "C"), metric("temp_hot_c", hot, "C"), metric("power_w", watts, "W", 1)]
    if best is None:
        raise NotChecked("NO_BASELINE", "no earlier heat run to compare with",
                         [metric("c_per_w", now, "C/W", 3), *facts])

    def measured(value: float) -> Measurement:
        return Measurement([metric("heat_resistance_vs_best", value / best, "ratio", 3),
                            metric("c_per_w", value, "C/W", 3), metric("best_c_per_w", best, "C/W", 3), *facts],
                           seen.load_s, f"after {seen.load_s / 60:.1f} min of load, against the best earlier run")
    return seen.once(measured(max(now, best) * 1.3), measured(now))


def hot_spot(looks: list[dict], limit_c: float, seconds: float) -> Measurement:
    """Does the card brake because of heat while its own sensor is still far below the limit?"""
    known = [look for look in looks if {"temp_c", "throttle"} <= set(look)]
    braked = [look for look in known if {"THERMAL", "HW_BRAKE"} & set(look["throttle"])]
    if not known:
        return Measurement([metric("thermal_brake", None, "bool"), metric("margin_c", None, "C")], seconds)
    heat = min(look["temp_c"] for look in braked) if braked else max(look["temp_c"] for look in known)
    return Measurement([metric("thermal_brake", bool(braked), "bool"), metric("margin_c", limit_c - heat, "C", 1),
                        metric("temp_limit_c", limit_c, "C")], seconds,
                       f"{len(braked)} of {len(known)} looks under load with a thermal brake")


@probe("COOL-05")
def hidden_hot_spot(bench: Bench) -> Found:
    """The gentle brake starts at the driver's target, not at the emergency limit. So the margin counts from there."""
    seen, limit = heat_run(bench), bench.gpu.heat_limits().target_c if bench.gpu else None
    if limit is None or not seen.hot.get("gpu0"):
        raise NotChecked("NO_SENSOR", "no card that tells about its brakes")
    planted = {**seen.hot["gpu0"][-1], "temp_c": limit - 22, "throttle": ["THERMAL"]}
    return seen.once(hot_spot([*seen.hot["gpu0"], planted], limit, seen.load_s),
                     hot_spot(seen.hot["gpu0"], limit, seen.load_s))


def fan_is_fine(idle: float, load: float, zone_c: float | None, rules: dict) -> bool:
    """A fan does its work in one of five ways. An unknown temperature never helps it."""
    def cooler_than(limit_c: float) -> bool:
        return zone_c is not None and zone_c < limit_c
    if load <= 0:
        return cooler_than(rules["still_max_c"])                                    # nobody needs it yet
    if idle <= 0:
        return True                                                                 # it stood still and turns now
    return (load / idle >= rules["ramp_ratio"] or load - idle >= rules["ramp_rpm"]  # it speeds up
            or (load >= rules["high_rpm"] and load >= rules["high_ratio"] * idle)   # it was near its top already
            or (load >= rules["cool_rpm"] and cooler_than(rules["cool_max_c"])))    # that much is enough


def judge_fans(calm: dict[str, float], hot: dict[str, float], zones: dict[str, float | None],
               rules: dict) -> Measurement:
    """All fans, and the raw values of the one that gained least. A stuck one goes first."""
    both = [name for name in calm if name in hot]
    fine = {name: fan_is_fine(calm[name], hot[name], zones.get(name), rules) for name in both}
    shown = min(both, key=lambda name: (fine[name], hot[name] / max(calm[name], 1.0)))
    told = ", ".join(f"{name} {calm[name]:.0f} to {hot[name]:.0f} rpm"
                     + (f" at {zones[name]:.0f} °C" if zones.get(name) is not None else "") for name in both)
    zone = [metric("zone_temp_load_c", zones[shown], "C", 1)] if zones.get(shown) is not None else []
    return Measurement([metric("stuck_fans", sum(not good for good in fine.values()), "count"),
                        metric("rpm_load", hot[shown], "rpm"), metric("rpm_idle", calm[shown], "rpm"), *zone,
                        metric("fan", shown, "text")], coverage=f"at rest and hot: {told}")


def zone_heat(late: dict[str, list[dict]], fans: list[str]) -> dict[str, float | None]:
    """What each fan has to cool, by its name: the processor, the card, or whatever is hotter."""
    def middle(device: str) -> float | None:
        heat = [look["temp_c"] for look in late.get(device, []) if "temp_c" in look]
        return statistics.median(heat) if heat else None
    cpu, card = middle("cpu"), middle("gpu0")
    hotter = max((heat for heat in (cpu, card) if heat is not None), default=None)
    return {name: cpu if "cpu" in name.lower() else card if "gpu" in name.lower() else hotter for name in fans}


@probe("COOL-06")
def every_fan(bench: Bench) -> Found:
    """At rest means the lowest speed that this fan has shown before the load, now or in an earlier run.

    The beginning of the run counts too: after an hour of tests a fan needs longer to calm down than anybody waits."""
    seen, history, rules = heat_run(bench), bench.run.history, bench.run.params("COOL-06")
    if not set(seen.fans_calm) & set(seen.fans_hot):
        raise NotChecked("NO_SENSOR", "no fan tells its speed")
    calm = {name: min(rpm, bench.fans_before.get(name, rpm), history.lowest(f"rest_rpm_{name}") or rpm)
            for name, rpm in seen.fans_calm.items()}
    bench.run.values |= {f"rest_rpm_{name}": rpm for name, rpm in calm.items()}
    zones, stuck = zone_heat(seen.late, list(calm)), next(name for name in calm if name in seen.fans_hot)
    return Found(judge_fans(calm | {stuck: 2400.0}, seen.fans_hot | {stuck: 2400.0}, zones | {stuck: 85.0}, rules),
                 judge_fans(calm, seen.fans_hot, zones, rules))
