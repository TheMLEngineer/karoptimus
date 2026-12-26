"""macOS says in words how hot it is, and never in degrees. So two cooling tests can only see that it slows down."""

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.probes.heat import heat_run
from karoptimus.adapters.shared.probes.readings import brakes


def _slowed(looks: list[dict]) -> list[bool]:
    return [bool(look["throttle"]) for look in looks if "throttle" in look]


@probe("COOL-02", "macos")
def levels_off(bench: Bench) -> Found:
    seen = heat_run(bench)
    looks = _slowed(seen.late.get("cpu", []))
    if not looks:
        raise NotChecked("NO_SENSOR", "macOS doesn't tell its state of heat")

    def measured(states: list[bool]) -> Measurement:
        return Measurement([metric("rise_c", None, "C"), metric("throttled", any(states), "bool")],
                           round(seen.load_s / 3, 1), f"{len(states)} looks at the state of heat, "
                                                      f"the last {seen.load_s / 180:.1f} min of the heat run")
    return seen.once(measured([*looks, True]), measured(looks))


@probe("COOL-03", "macos")
def brakes_of_this_run(bench: Bench) -> Found:
    looks = _slowed(bench.run.sidecar.since(bench.started, "cpu"))
    if not looks:
        raise NotChecked("NO_SENSOR", "macOS doesn't tell its state of heat")

    planted = ({"temp_c": 77.0, "throttle": ["HW_BRAKE"]}, 100.0)      # goes through the counting of all other systems
    real = Measurement([metric("hw_brake", None, "bool"), metric("margin_c", None, "C"),
                        metric("any_brake", any(looks), "bool")], coverage=f"{len(looks)} looks at the state of heat")
    return Found(brakes([planted], "one made-up hardware brake at 77 °C"), real)
