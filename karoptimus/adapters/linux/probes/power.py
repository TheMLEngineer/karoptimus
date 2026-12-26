"""The battery and its charger. The tests with load jumps are in circuits.py."""

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.linux.bench import Linux, probe
from karoptimus.adapters.linux.files import number
from karoptimus.adapters.linux.probes.heat import heat_run


@probe("PWR-02")
def charger_keeps_up(bench: Linux) -> Found:
    """Uses the heat run, because nothing here needs more power."""
    if bench.sensors.battery is None:
        raise NotChecked("NO_BATTERY")
    if not bench.sensors.on_mains():
        raise NotChecked("ON_BATTERY", "the charger isn't connected")
    seen = heat_run(bench)
    charge = [look["charge_pct"] for look in seen.hot["machine"] if "charge_pct" in look]
    if not charge:
        raise NotChecked("NO_SENSOR", "the battery doesn't tell its charge")

    def measured(curve: list[float]) -> Measurement:
        return Measurement([metric("charge_change_pct", curve[-1] - curve[0], "%", 1),
                            metric("charge_start_pct", curve[0], "%", 1)], seen.load_s,
                           f"{seen.load_s / 60:.1f} min of full load, plugged in")
    return Found(measured([*charge, charge[0] - 5]), measured(charge))


@probe("PWR-04")
def battery_wear(bench: Linux) -> Found:
    battery = bench.sensors.battery
    if battery is None:
        raise NotChecked("NO_BATTERY")
    full, design = number(battery / "energy_full", 1e6), number(battery / "energy_full_design", 1e6)
    if full is None or not design:      # some batteries count charge instead of energy
        volts = number(battery / "voltage_min_design", 1e6)
        full, design = number(battery / "charge_full", 1e6), number(battery / "charge_full_design", 1e6)
        if full is None or not design or not volts:
            raise NotChecked("NO_SENSOR", "the battery doesn't tell its capacity")
        full, design = full * volts, design * volts

    def measured(now: float) -> Measurement:
        return Measurement([metric("capacity_ratio", now / design, "ratio", 3), metric("full_charge_wh", now, "Wh", 1),
                            metric("design_wh", design, "Wh", 1)], coverage="the battery's own numbers")
    return Found(measured(0.6 * design), measured(full))
