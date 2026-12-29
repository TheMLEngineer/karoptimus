"""Pulse: is this machine still as good as on its best day? Thirty seconds, at every start.

Pure. It gets what was known before and what was measured now, and gives back the table of the report. A bundle
carries both, so a replay works the table out again.
"""

import math
import statistics

from karoptimus.engine.baseline import baseline_ref
from karoptimus.engine.history import PULSE

BUDGET_S = 30.0
STARTS_FOR_Z = 10
SLOW = 0.85                 # of the best day
FAR = -3.5                  # Iglewicz and Hoaglin: a modified z-score beyond 3.5 is an outlier
MAD_TO_SIGMA = 0.67448975   # the median distance of a normal distribution, in standard deviations
SMALLEST_SPREAD = 0.015     # of the median. Ten equal starts must not turn a hair into an alarm
WINDOW = 60                 # starts. Older ones belong to an older machine
HOT_C = 83
DRIVER = "gpu"              # the name of the graphics driver among the versions
WATCHED = ("tok_s", "chip", "layers_on_card", "temp0_answer", DRIVER)
KNOWN = ("speeds", "chip", "layers_on_card", "temp0_answer", "now", "changed")
VERSION = "1.0"


def z_score(now: float, before: list[float]) -> float | None:
    if len(before) < STARTS_FOR_Z:
        return None
    median = statistics.median(before)
    spread = statistics.median(abs(value - median) for value in before)
    return round((now - median) / max(spread / MAD_TO_SIGMA, SMALLEST_SPREAD * abs(median)), 3)


def known(runs: list[dict], model: str | None, versions: dict[str, str], canary: str | None) -> dict:
    """What a bundle says about the days before. `runs` come from the history, the oldest first.

    A value that was called a drift is no reference for the next start, or a slow machine would soon count as normal.
    One exception: after a new driver or engine another answer is expected. It's named once and then it's the new one.
    """
    accepted = max((place for place, run in enumerate(runs) if run["facts"].get("accept")), default=-1)
    pulses = [run for run in runs[accepted + 1:] if run["level"] == PULSE and run["clean"]]
    same = [run for run in pulses if run["facts"].get("model") == model]

    def last(name: str, also_after_an_update: bool = False) -> object:
        return next((run["facts"][name] for run in reversed(same) if run["facts"].get(name) is not None and (
            name not in run["facts"].get("drift", []) or (also_after_an_update and run["facts"].get("updated")))), None)
    speeds = [run["values"]["pulse_tok_s"] for run in same
              if "pulse_tok_s" in run["values"] and "tok_s" not in run["facts"].get("drift", [])]
    before = pulses[-1]["versions"] if pulses else None
    changed = {name: [before.get(name), versions.get(name)] for name in sorted(before.keys() | versions.keys())
               if before.get(name) != versions.get(name)} if before else {}
    return {"schema_version": VERSION, "speeds": speeds[-WINDOW:], "chip": last("chip"),
            "layers_on_card": last("layers_on_card"), "temp0_answer": last("temp0_answer", also_after_an_update=True),
            "now": {"temp0_answer": canary, DRIVER: versions.get(DRIVER)}, "changed": changed}


def check(document: object) -> dict:
    """A bundle is a stranger's file, so its shape is looked at before anything is worked out."""
    def number(value: object) -> bool:
        return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)

    def word(value: object) -> bool:
        return value is None or isinstance(value, str) and len(value) <= 200
    good = (isinstance(document, dict)
            and set(document) == {"schema_version", *KNOWN}
            and document["schema_version"] == VERSION and isinstance(document["speeds"], list)
            and len(document["speeds"]) <= WINDOW and all(number(value) and value > 0 for value in document["speeds"])
            and word(document["chip"]) and word(document["temp0_answer"])
            and (document["layers_on_card"] is None or number(document["layers_on_card"]))
            and isinstance(document["now"], dict) and set(document["now"]) == {"temp0_answer", DRIVER}
            and all(word(value) for value in document["now"].values()) and isinstance(document["changed"], dict)
            and all(isinstance(pair, list) and len(pair) == 2 and all(word(value) for value in pair)
                    for pair in document["changed"].values()))
    if not good:
        raise ValueError("the file about the days before Pulse has another form")
    return document


def compare(before: dict, tests: list[dict]) -> list[dict]:
    """The table `pulse_diff` of the report. `tests` are the tests of the report, with what was measured now."""
    seen = {metric["name"]: metric["value"] for test in tests if test["id"] in ("SYS-01", "AI-01")
            for metric in test["metrics"]}
    rows = []
    if isinstance(speed := seen.get("tok_s"), int | float):
        rows.append({"what": "tok_s", "best_day": baseline_ref(before["speeds"]), "now": speed,
                     "z": z_score(speed, before["speeds"])})
    for what, now in (("chip", seen.get("chip_in_use")), ("layers_on_card", seen.get("layers_on_card")),
                      ("temp0_answer", before["now"]["temp0_answer"])):
        if now is not None:
            rows.append({"what": what, "best_day": before[what], "now": now, "z": None})
    changed = before["changed"]
    if DRIVER not in changed and (driver := before["now"][DRIVER]):
        rows.append({"what": DRIVER, "best_day": driver, "now": driver, "z": None})
    return rows + [{"what": name, "best_day": old, "now": new, "z": None} for name, (old, new) in changed.items()]


def drift(rows: list[dict]) -> list[str]:
    """Which rows are a drift. Without a day before, nothing is. A new kernel is listed and is none."""
    found = []
    for row in rows:
        if row["what"] not in WATCHED or row["best_day"] is None:
            continue
        if row["what"] == "tok_s":
            if row["now"] < SLOW * row["best_day"] or (row["z"] is not None and row["z"] < FAR):
                found.append("tok_s")
        elif row["now"] != row["best_day"]:
            found.append(row["what"])
    return found


def was_hot(telemetry: list[dict]) -> bool:
    """Did the graphics card slow down for heat, or come close to it?"""
    values = [line["values"] for line in telemetry
              if line["kind"] == "sample" and line["device"].startswith("gpu") and not line.get("planted")]
    return any((look.get("temp_c") or 0) >= HOT_C or any("therm" in word.lower() for word in look.get("throttle") or [])
               for look in values)


def retest(drifted: list[str], hot: bool) -> list[str]:
    """Which parts to test alone, by the letters of their test IDs. Only those that could explain the drift."""
    routes = {DRIVER: ["SYS"], "chip": ["SYS"], "layers_on_card": ["VRAM"], "temp0_answer": ["GPU", "AI"],
              "tok_s": ["COOL"] if hot else ["PCIE", "VRAM"]}
    return list(dict.fromkeys(part for what in drifted for part in routes[what]))


def lines(rows: list[dict], drifted: list[str], starts: int) -> list[str]:
    told = [f"{'DRIFT' if row['what'] in drifted else 'same ' if row['now'] == row['best_day'] else 'now  '} "
            f"{row['what']}: {row['now']}, before {'nothing on record' if row['best_day'] is None else row['best_day']}"
            + (f", z {row['z']}" if row["z"] is not None else "") for row in rows]
    if starts < STARTS_FOR_Z:
        told.append(f"{starts} of {STARTS_FOR_Z} starts are on record. Until then only the best day counts.")
    return told
