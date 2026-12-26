"""How this app ended so far. Android writes that down for every app, and shows each app its own list."""

from karoptimus.adapters.android import logs
from karoptimus.adapters.base import Found, Measurement, metric
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.probes.past import DAYS


@probe("SYS-02", "android")
def past_crashes(bench: Bench) -> Found:
    """If our last run never came to its end, and Android knows no end of the app since, the whole phone went off."""
    lines, ends, last_end = logs.crashes(DAYS)
    history = bench.run.history
    broken_off = history.before is not None and not history.before["ended"]
    resets = int(broken_off and last_end < history.before_at)

    def measured(log: list[str]) -> Measurement:
        return Measurement([metric("hardware_errors_30d", sum(logs.count_errors(log)), "count"),
                            metric("hard_resets_30d", resets, "count")], 1,
                           f"{len(log)} crashes among the {ends} ends of this app that Android remembers from {DAYS} "
                           "days, and the end of the run before this one")
    return Found(measured([*lines, logs.PLANTED_OLD]), measured(lines))
