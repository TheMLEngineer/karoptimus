"""What happened before this run: crashes, starts, and whether the last run came to its end."""

import subprocess
import time

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.linux.bench import Linux, probe
from karoptimus.adapters.linux.probes.readings import count_errors

DAYS, STARTS = 30, 30


def journal(*what: str) -> list[str]:
    answer = subprocess.run(["journalctl", "-q", "--no-pager", *what], capture_output=True, text=True, timeout=120,
                            errors="replace")
    if answer.returncode:
        raise NotChecked("PRIVILEGE", "the system log can't be read")
    return answer.stdout.splitlines()


def hard_resets() -> tuple[int, int]:
    """Starts whose log stops in the middle. A system that goes down in order says so in its last lines."""
    broken = seen = 0
    for line in journal("--list-boots"):
        number, boot, *when = line.split()
        if not number.lstrip("-").isdigit() or number == "0":
            continue    # the heading, and the start that is still running
        if "T".join(when[-3:-1]) < time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - DAYS * 86400)):
            continue
        seen += 1
        broken += not any("Journal stopped" in last for last in journal("-b", boot, "-n", "20", "-o", "cat"))
    return broken, seen


@probe("SYS-02")
def past_crashes(bench: Linux) -> Found:
    # journalctl itself sorts out most lines. A month of them would keep Python busy, and the telemetry would wait
    lines = journal("_TRANSPORT=kernel", "--since", f"{DAYS} days ago", "-o", "cat", "--case-sensitive=no",
                    "-g", r"xid|error|correct|machine check|timeout|reset|fallen off")
    resets, starts = hard_resets()

    def measured(log: list[str]) -> Measurement:
        return Measurement([metric("hardware_errors_30d", sum(count_errors(log)), "count"),
                            metric("hard_resets_30d", resets, "count")], 1,
                           f"{len(log)} suspicious kernel lines of {DAYS} days and the ends of {starts} earlier starts")
    planted = "mce: [Hardware Error]: Machine check events logged"
    return Found(measured([*lines, planted]), measured(lines))


@probe("SYS-05")
def after_a_restart(bench: Linux) -> Found:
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
def still_alive(bench: Linux) -> Found:
    before = bench.run.history.before
    if before is None:
        raise NotChecked("NO_BASELINE", "there is no earlier run")

    def measured(ended: bool, running: str) -> Measurement:
        told = [metric("running_test", running, "text")] if running and not ended else []
        return Measurement([metric("ended", ended, "bool"), *told], coverage="the record of the run before this one")
    return Found(measured(False, "GPU-04"), measured(before["ended"], before["running_test"]))
