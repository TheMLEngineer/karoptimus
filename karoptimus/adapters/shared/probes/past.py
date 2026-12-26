"""What happened before this run: crashes, starts, and whether the last run came to its end."""

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.here import logs
from karoptimus.adapters.shared.bench import Bench, probe

DAYS, STARTS = 30, 30


@probe("SYS-02")
def past_crashes(bench: Bench) -> Found:
    lines, (resets, starts) = logs.old_lines(DAYS), logs.hard_resets(DAYS)

    def measured(log: list) -> Measurement:
        return Measurement([metric("hardware_errors_30d", sum(logs.count_errors(log)), "count"),
                            metric("hard_resets_30d", resets, "count"), *logs.name_xids(log)], 1,
                           f"{len(log)} suspicious lines of the system log from {DAYS} days, "
                           f"and the ends of {starts} earlier starts")
    return Found(measured([*lines, logs.PLANTED_OLD]), measured(lines))


@probe("SYS-05")
def after_a_restart(bench: Bench) -> Found:
    """A start is clean if the card is there afterwards and the engine takes it. Each run adds the start it lives in."""
    history = bench.run.history
    on_card, layers, chip = bench.engine().placement()
    history.start(bench.boot, layers > 0 and on_card == layers and chip == bench.card().name)
    starts = list(history.starts.values())[-STARTS:]

    def measured(clean: list[bool]) -> Measurement:
        return Measurement([metric("unclean_starts", clean.count(False), "count"),
                            metric("clean_starts", clean.count(True), "count"),
                            metric("starts", len(clean), "count")], 1, f"the last {len(clean)} starts with a check")
    real = measured(starts)
    if len(starts) < STARTS and all(starts):
        raise NotChecked("NO_BASELINE", f"{len(starts)} of {STARTS} starts are on record", real.metrics)
    return Found(measured([*starts, False]), real)


@probe("MIX-04")
def still_alive(bench: Bench) -> Found:
    before = bench.run.history.before
    if before is None:
        raise NotChecked("NO_BASELINE", "there is no earlier run")

    def measured(ended: bool, running: str) -> Measurement:
        told = [metric("running_test", running, "text")] if running and not ended else []
        return Measurement([metric("ended", ended, "bool"), *told], coverage="the record of the run before this one")
    return Found(measured(False, "GPU-04"), measured(before["ended"], before["running_test"]))
