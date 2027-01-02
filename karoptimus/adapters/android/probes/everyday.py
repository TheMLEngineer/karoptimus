"""Power and memory by the rules of a phone. It lives on its battery, and Android keeps closed apps in the memory on
purpose. Neither is a finding, so both checks have marks of their own here."""

from karoptimus.adapters.android import api
from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.crew import Crew, pause
from karoptimus.adapters.shared.probes import host, readings
from karoptimus.probe import soak
from karoptimus.probe.drivers.android_adpf import Heat

NO_DEGREES = "Android tells an app that it slows down, but not which brake it was and at how many degrees"
ON_ITS_BATTERY = ("phones normally run on battery; speed is judged unless Battery Saver is on or charge is below 20%")
KEEPS_APPS = "Android uses zRAM and keeps cached apps in memory; judged by free memory and OS lowMemory state"


@probe("PWR-01", "android")
def source_and_mode(bench: Bench) -> Found:
    told = api.battery() or {}

    def read(on_mains: bool | None, saver: bool | None, charge: float | None) -> Measurement:
        """A device without a battery, such as a box for a television, is judged like a computer."""
        no_battery = told.get("present") is False
        return Measurement([metric("on_mains", on_mains, "bool"), metric("power_saver", saver, "bool"),
                            metric("charge_pct", charge, "%", 1)],
                           coverage="one look at the battery, the charger and Battery Saver",
                           **({} if no_battery else {"mode": "RUN:LIMITED", "limited": ON_ITS_BATTERY}))
    return Found(read(False, True, 10.0), read(told.get("on_mains"), bench.power_saver(), told.get("charge_pct")))


@probe("RAM-05", "android")
def room_in_memory(bench: Bench) -> Found:
    """The same filling as on a computer, so the memory is really used. What the system says is asked before it."""
    known, before = api.memory(), bench.sensors.memory_gb()
    low = known[2] if known else None
    try:
        found = host.room_in_memory(bench)
    except NotChecked as told:
        if told.reason_code != "LOW_MEMORY" or before is None:
            raise
        nothing = Measurement([metric("free_gb", before[0], "GB", 2), metric("filled_gb", 0.0, "GB", 2)],
                              coverage="too little is free to fill any of it, so only what the system says")
        found = Found(nothing, nothing)

    def with_the_system(result: Measurement, free_gb: float | None, low_memory: bool | None) -> Measurement:
        kept = [one if one["name"] != "free_gb" else metric("free_gb", free_gb, "GB", 2) for one in result.metrics]
        return Measurement([*kept, metric("low_memory", low_memory, "bool")], result.seconds, result.coverage,
                           mode="RUN:LIMITED", limited=KEEPS_APPS)
    free = next(one["value"] for one in found.real.metrics if one["name"] == "free_gb")
    return Found(with_the_system(found.plant, 0.4, True), with_the_system(found.real, free, low))


@probe("COOL-03", "android")
def brakes_without_degrees(bench: Bench) -> Found:
    """The forecast and the state of the whole run, and then two minutes of full load on all cores. A phone that hides
    its degrees still can't hide that it got slower."""
    try:
        plant = readings.brakes_of_this_run(bench).plant
    except NotChecked:              # neither a forecast nor a state. The speed still tells
        plant = readings.brakes([({"throttle": ["THERMAL"]}, None)], "one made-up brake")
    sums, seconds = host.KnownSums(), bench.lasting(soak.SUSTAINED_S)
    with Crew(bench.system.cores(), lambda _: sums.answer()) as crew:
        held = soak.run(lambda: crew.total, lambda wait: pause(wait, bench.run.go_on), seconds,
                        min(soak.PEAK_S, seconds / 3))
    known = bench.sensors.hottest
    heat = Heat(known.get("headroom"), known.get("status"), held.kept)
    values = [metric("any_brake", heat.held_back, "bool"), metric("speed_kept", held.kept, "ratio", 3),
              metric("soak_s", held.seconds, "s", 1), metric("thermal_headroom_peak", heat.headroom, "ratio", 3),
              metric("thermal_status", heat.status, "count"), metric("status_untrusted", heat.lied, "bool")]
    told = f"{held.seconds:.0f} s of full load on all cores against its own best {min(soak.PEAK_S, seconds / 3):g} s"
    return Found(plant, Measurement(values, held.seconds, told, mode="RUN:LIMITED", limited=NO_DEGREES))
