"""One finding as one reading: what was measured, in words, and what is usual. Below it, for those who ask, the
whole trace: the raw values, the rule, and the planted fault. It judges nothing.

The value comes out of the report, always the one that a mark of the catalog looks at. Nothing here is a guess: a test
without a value has no reading, and then nobody shows an empty card.
"""

import math
from dataclasses import dataclass

from karoptimus.engine import reference
from karoptimus.engine.judge import holds

SETS = ("limited_marks", "marks", "baseline_marks", "first_day_marks")
COUNTS = {      # one, many, for a value that should be 0
    "mismatches": ("wrong answer", "wrong answers"), "mismatched_bits": ("wrong bit", "wrong bits"),
    "wrong_products": ("wrong answer", "wrong answers"), "errors": ("error", "errors"),
    "resets": ("restart", "restarts"), "device_lost": ("driver restart", "driver restarts"),
    "stuck_fans": ("fan stands still", "fans stand still"), "media_errors": ("damaged spot", "damaged spots"),
    "critical_warning": ("warning of the drive", "warnings of the drive"),
    "new_replays": ("repeated transfer", "repeated transfers"),
    "new_aer_correctable": ("repaired transfer", "repaired transfers"),
    "new_aer_uncorrectable": ("lost transfer", "lost transfers"), "lost_pings": ("lost answer", "lost answers"),
    "open_listeners": ("open door", "open doors"),
    "outside_connections": ("connection to the outside", "connections to the outside"),
    "hardware_errors_30d": ("hardware error in 30 days", "hardware errors in 30 days"),
    "hard_resets_30d": ("sudden restart in 30 days", "sudden restarts in 30 days"),
    "uncorrected_errors": ("lasting error", "lasting errors"),
    "corrected_errors": ("repaired error", "repaired errors"),
    "unclean_starts": ("start after a sudden end", "starts after a sudden end"),
    "changed_items": ("part has changed", "parts have changed"),
    "non_finite_values": ("broken number", "broken numbers")}
SHARES = {      # behind a percentage
    "capacity_ratio": "of its first capacity", "hot_speed_ratio": "of its cool speed", "clock_ratio": "of full speed",
    "ratio_self": "of its own full speed", "bandwidth_ratio": "of the rated speed",
    "sustained_vs_peak": "of its best speed",
    "bandwidth_vs_baseline": "of its usual speed", "read_vs_baseline": "of its usual speed",
    "lanes_ratio": "of its lanes in use", "gen_ratio": "of its link speed", "to_card_ratio": "of the link speed",
    "from_card_ratio": "of the link speed", "forecast_ratio": "of the expected speed",
    "share_of_limit": "of the physical limit", "layers_on_card_ratio": "of the AI on the card",
    "old_over_fresh": "of its fresh speed", "heat_resistance_vs_best": "of its best cooling day",
    "slowest_core_ratio": "of the time of a usual core", "speed_spread": "apart in speed",
    "ttft_spread": "apart in the first word", "round_spread": "apart in speed", "round_trend": "slower at the end",
    "mem_growth_ratio": "more memory at the end",
    "step_time_drift": "slower at the end", "step_time_ratio": "of the time without loading"}
SAID = {        # yes, no
    "power_saver": ("Power saver is on", "Power saver is off"), "on_mains": ("Plugged in", "Running on battery"),
    "any_brake": ("Slowed itself down for a while", "Never slowed down"),
    "hw_brake": ("Emergency brake was used", "No emergency brake"),
    "throttled": ("Slowed itself down for a while", "Never slowed down"),
    "thermal_brake": ("Slowed down for heat", "Never slowed down for heat"),
    "low_memory": ("The system is short of memory", "Enough memory for the system"),
    "sha256_equal": ("Every byte is right", "The file has changed"),
    "health_ok": ("The drive calls itself fine", "The drive reports a problem"),
    "on_chosen_chip": ("Ran on the right chip", "Ran on another chip"),
    "memory_back": ("All memory came back", "Some memory didn't come back"),
    "on_card": ("All of it on the card", "A part ran outside the card"),
    "overflow": ("Ran out of memory", "Stayed within the memory"), "ended": ("Finished", "Didn't finish"),
    "all_finite": ("All numbers are fine", "Some numbers broke"),
    "same_tokens": ("The same answer", "Another answer")}


@dataclass(frozen=True)
class Reading:
    told: str           # "5.2 GB free of 16 GB"
    expected: str       # "Expected: 1.5 GB or more"


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _amount(value: float, unit: str = "") -> str:
    if unit == "GB/s" and value < 1:
        return f"{1000 * value:.0f} MB/s"
    text = f"{value:,.0f}" if abs(value) >= 100 else f"{value:.1f}" if abs(value) >= 1 else f"{value:.2g}"
    text = text.removesuffix(".0") if "." in text else text
    return text + {"": "", "C": " °C", "%": "%", "count": "", "ratio": "", "bool": "", "text": ""}.get(unit, f" {unit}")


def _border(name: str, unit: str, mark: dict) -> str:
    """The other side of the border at which the mark begins."""
    op, value = mark["op"], mark["value"]
    if isinstance(value, bool):
        wanted = value if op == "!=" else not value
        return f"Expected: {SAID[name][not wanted].lower()}" if name in SAID else ""
    if not _number(value):
        return ""
    if name in COUNTS:
        return "Expected: none" if op != ">" or value == 0 else f"Expected: {value:g} at most"
    if name in SHARES:
        return f"Expected: {value:.0%} or {'more' if op in ('<', '<=') else 'less'}"
    return "" if op in ("==", "!=") else \
        f"Expected: {_amount(value, unit)} or {'more' if op in ('<', '<=') else 'less'}"


def _said(name: str, unit: str, value: object) -> str:
    if isinstance(value, bool):
        yes, no = SAID.get(name, ("Yes", "No"))
        return yes if value else no
    if not _number(value):
        return ""
    if name in COUNTS:
        one, many = COUNTS[name]
        return f"{'No' if value == 0 else f'{value:g}'} {one if value == 1 else many}"
    if name in SHARES:
        return f"{value:.0%} {SHARES[name]}"
    return f"{_amount(value, unit)} {reference.words(name)}"


def _special(done: dict, known: dict, machine: dict) -> Reading | None:
    """The readings that people know best, in the words that they'd use."""
    test_id, free = done["id"], known.get("free_gb")
    if test_id == "PWR-01" and _number(charge := known.get("charge_pct")):
        saver = "Battery Saver on" if known.get("power_saver") else "Battery Saver off"
        return Reading(f"{charge:.0f}% charged · {saver}", "Expected: 20% or more, and Battery Saver off")
    if test_id == "PWR-01" and known.get("on_mains") and known.get("power_saver"):
        return Reading("Plugged in, with the power saver on", "Expected: plugged in, power saver off")
    if test_id == "PWR-01" and "on_mains" in known:
        return Reading(SAID["on_mains"][not known["on_mains"]], "Expected: plugged in, power saver off")
    if test_id == "RAM-05" and _number(free):
        total = machine.get("ram_gb")
        swaps = known.get("swap_in_mb_s") if "low_memory" not in known else 0
        return Reading(f"{free:.1f} GB free" + (f" of {total:.0f} GB" if _number(total) else ""),
                       f"Moved over the drive meanwhile: {_amount(swaps, 'MB/s')}. Expected: none" if swaps else
                       "Expected: 1.5 GB or more" if "low_memory" in known else "Expected: nothing moved to the drive")
    if test_id == "VRAM-01" and _number(free) and _number(needed := known.get("needed_gb")):
        return Reading(f"{free:.1f} GB free on the card", f"Expected: {needed:.1f} GB or more for this AI")
    if test_id == "COOL-03" and known.get("any_brake"):
        margin = known.get("margin_c")
        return Reading(SAID["any_brake"][0], f"{margin:.0f} °C were left to the limit of the chip"
                       if _number(margin) and margin >= 0 else "Expected: no slowing down")
    return None


def of_test(done: dict, test: dict, machine: dict) -> Reading | None:
    """`done` is a test of the report, `test` its entry in the catalog. The value that caught the eye of the judge
    comes first, else the first one that any mark looks at."""
    known = {metric["name"]: metric["value"] for metric in done["metrics"] if metric["value"] is not None}
    units = {metric["name"]: metric.get("unit") or "" for metric in done["metrics"]}
    if special := _special(done, known, machine):
        return special
    marks = [mark for name in SETS for mark in test.get(name, [])]
    hit = [mark["all"] for mark in marks if mark["status"] == done["status"]
           and all(holds(one, known) for one in mark["all"])]
    seen = [[one] for mark in marks for one in mark["all"] if one["metric"] in known]
    for conditions in (*hit, *seen):
        for one in reversed(conditions):
            name = one["metric"]
            if told := _said(name, units[name], known[name]):
                return Reading(told, _border(name, units[name], one))
    return None


# ---- The engineering breakdown ----

SYSTEMS = (("Android", "android"), ("Windows", "windows"), ("macOS", "macos"), ("Darwin", "macos"))
FULL, LIMITED = "RUN:FULL", "RUN:LIMITED"


def mode(done: dict, test: dict, machine: dict) -> str:
    """With every reading that the full rule wants, or with less."""
    system = next((name for word, name in SYSTEMS if machine.get("os", "").startswith(word)), "linux")
    known = {metric["name"] for metric in done["metrics"] if metric["value"] is not None}
    wanted = {one["metric"] for mark in test.get("marks", []) for one in mark["all"]}
    return LIMITED if test.get("platforms", {}).get(system) == LIMITED or not wanted <= known else FULL


def breakdown(report: dict, done: dict, test: dict) -> list[tuple[str, str]]:
    """Each line with its name. The exact codes belong here, and nowhere above it."""
    faults = report["detector_proof"]["faults"]
    caught, how = sum(fault["caught"] for fault in faults), mode(done, test, report["machine"])
    lines = [("Test", f"{done['id']} · {test.get('part', '')}"),
             ("Mode", FULL if how == FULL else f"{LIMITED}, because this system doesn't tell every "
                                                              "value of the full rule"),
             ("Rule", test.get("threshold_text", ""))]
    if done.get("plant"):
        lines.append(("Planted fault", f"{done['plant']['class']}, "
                                       + ("caught before this verdict" if done["plant"]["caught"] else "missed")))
    if faults:
        lines.append(("Detector", f"{caught}/{len(faults)} planted faults caught before the first verdict"))
    lines += [("Coverage", done.get("coverage") or ""), ("Verdict", report["verdict"]["line"]),
              ("Replay", "The same values and the same rule give this verdict again on any computer: "
                         "karoptimus replay BUNDLE.zip")]
    return [(name, told) for name, told in lines if told]
