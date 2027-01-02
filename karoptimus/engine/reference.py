"""What is usual for exactly this hardware, in one quiet line below a value.

    describe_metric(machine, "VRAM-04", "measured_gb_s", 517.2)
    "Expected for RTX 4090 Laptop: 460–540 GB/s (89.8% of 576 GB/s rated)"

Pure and offline: the names in the report and specs/hardware_profiles.json go in, words come out. Nothing in here
judges, and nothing is made up. A chip that isn't on the list is measured by the limit that its own system reports, by
the mark of the test or by its own best run. If there is none of that, the answer is an empty text.

`machine` is the `machine` of a report. It may also hold `limits`: the degrees at which each device begins to protect
itself, as the system reports them, such as {"cpu": 100, "gpu0": 87}.
"""

import math
import re
from functools import cache

from karoptimus import specs
from karoptimus.contracts.types import NOT_COMPARED
from karoptimus.registry.load import LIMITED_SETS, CatalogError, _is_number, _need, human_name, installed

LISTS = ("processors", "graphics")
KEYS = {"match", "name", "kind", "limit_c", "rated_gb_s", "power_w", "runs_to_its_limit", "source"}
FACTS = {"limit_c", "rated_gb_s", "power_w"}
UNKNOWN = {"name": "", "kind": None}
OWN_BEST = "Compared with this device's own best run"
WORDS = {"hw_brake": "emergency brake", "margin_c": "room to the limit", "any_brake": "any slowdown",
         "ratio_self": "speed under full load", "bandwidth_ratio": "share of the rated speed", "measured_gb_s": "speed",
         "rated_gb_s": "rated speed", "headroom_gb": "room to spare", "percentage_used": "wear",
         "spare_margin_pct": "spare room above the limit", "capacity_ratio": "share of the first capacity",
         "forecast_ratio": "share of the forecast", "share_of_limit": "share of the physical limit",
         "tok_s": "speed", "forecast_tok_s": "forecast", "limit_tok_s": "physical limit",
         "ttft_ms": "time to the first word", "distinct_outputs": "different answers",
         "lanes_ratio": "share of the lanes", "gen_ratio": "share of the link speed", "lanes_now": "lanes",
         "gen_now": "generation", "lanes_max": "most lanes", "gen_max": "highest generation",
         "layers_on_card_ratio": "share of the AI on the card", "clock_skew_abs_s": "clock is off by",
         "on_mains": "plugged in", "cpu_limit_c": "limit of the processor", "gpu_limit_c": "limit of the graphics card"}
# In a terminal only these get their line. The report page has all of them.
WORTH_A_LINE = ("margin_c", "measured_gb_s", "tok_s", "read_gb_s", "percentage_used", "capacity_ratio")
DEVICES = {"cpu": "Processor", "gpu0": "Graphics card", "ssd0": "Drive"}


def read_profiles(data: bytes) -> dict:
    """A number without a source is refused, so that no guess can ever look like a fact."""
    try:
        document = specs.read(data)
    except (ValueError, RecursionError) as error:
        raise CatalogError(f"unreadable hardware profiles: {str(error)[:200]}") from None
    _need(isinstance(document, dict) and document.get("schema_version") == "1.0", "unknown hardware profiles")
    for name in LISTS:
        for entry in document[name]:
            where = f"{name}, {entry.get('name')}"
            _need({"match", "name", "kind"} <= set(entry) <= KEYS, f"{where}: missing or unknown keys")
            _need(entry["kind"] in ("laptop", "desktop", None), f"{where}: kind")
            _need(not FACTS & set(entry) or {word.strip() for word in entry.get("source", "").split(",")}
                  <= set(document["sources"]), f"{where}: a number without a known source")
            _need("limit_c" not in entry or entry["kind"] is not None, f"{where}: a limit needs a kind")
    lanes = document["pcie_gb_s_per_lane"]
    return document | {"pcie_gb_s_per_lane": {int(generation): speed for generation, speed in lanes.items()}}


@cache
def installed_profiles() -> dict:
    return read_profiles(specs.text("hardware_profiles"))


def profile(kind: str, name: str) -> dict:
    """The entry for a chip by its name. "(R)" and "(TM)" don't count. Unknown chips get an empty one."""
    plain = re.sub(r"\((?:R|TM|C)\)|[®™]", "", name or "")
    plain = re.sub(r"\s+", " ", plain).strip()
    return next((entry for entry in installed_profiles()[kind] if re.search(entry["match"], plain)), UNKNOWN)


def cpu(machine: dict) -> dict:
    return profile("processors", machine.get("cpu", ""))


def gpu(machine: dict) -> dict:
    cards = machine.get("gpus") or [{}]
    return profile("graphics", cards[0].get("name", ""))


def limit_c(machine: dict, device: str) -> float | None:
    """The limit that the system reports, or else the maker's."""
    told = (machine.get("limits") or {}).get(device)
    if _is_number(told) and told > 0:
        return told
    return {"cpu": cpu, "gpu0": gpu}[device](machine).get("limit_c") if device in ("cpu", "gpu0") else None


def band_c(machine: dict, device: str) -> tuple[float, float] | None:
    """What is usual under full load. Only for a chip we know, because nobody can tell the others' kind."""
    guide, limit = installed_profiles()["guide"], limit_c(machine, device)
    if device == "ssd0":
        return tuple(guide["drive_c"])
    if limit is None:
        return None
    entry = cpu(machine) if device == "cpu" else gpu(machine)
    if entry["kind"] is None:
        return None
    kind = "runs_to_its_limit" if entry.get("runs_to_its_limit") else entry["kind"]
    far, near = guide["cpu_below_limit_c" if device == "cpu" else "gpu_below_limit_c"][kind]
    return limit - far, limit - near


def words(metric_name: str) -> str:
    """`hw_brake` in words. The files keep the exact names. A unit stands behind the value, so it's not said twice."""
    return WORDS.get(metric_name) or re.sub(r"^gb_|_(gb|gb_s|ms|ns|pct|w|c|tok_s)$", "", metric_name).replace("_", " ")


def value(metric: dict) -> str:
    """`wrong_products 0` in words that fit into a table."""
    told, unit = metric["value"], metric.get("unit") or ""
    if told is None or isinstance(told, bool):
        return f"{words(metric['name'])} {'–' if told is None else 'yes' if told else 'no'}"
    after = "" if unit in ("", "count", "ratio", "bool", "text") else " °C" if unit == "C" else f" {unit}"
    return f"{words(metric['name'])} {told}{after}"


def first_speed(test: dict) -> str:
    """"24.7 GB/s", if a speed was measured and only an earlier day to compare it with is missing."""
    return next((f"{metric['value']:g} {metric['unit']}" for metric in test["metrics"]
                 if metric["name"] == "measured_gb_s"), "") if test.get("reason_code") == NOT_COMPARED else ""


def _temperature(machine: dict, device: str, value: float) -> str:
    band, limit = band_c(machine, device), limit_c(machine, device)
    if device == "ssd0":
        low, high = band
        warm = installed_profiles()["guide"]["drive_warm_c"]
        return (f"Normal drive range: {low:g}–{high:g} °C" if value <= high else
                f"Above the usual {low:g}–{high:g} °C" + (" · more air helps" if value > warm else ""))
    if band is None:
        return f"Device limit: {limit:g} °C" if limit else ""
    entry = cpu(machine) if device == "cpu" else gpu(machine)
    usual = f"{band[0]:g}–{band[1]:g} °C"
    if value > band[1]:
        if value > limit:
            return f"Above its limit of {limit:g} °C. Usual for {entry['name']}: {usual}"
        where = "At" if value == limit else f"{limit - value:g} °C below"
        return f"{where} its limit of {limit:g} °C, where it protects itself. Usual peak for {entry['name']}: {usual}"
    begin = "Normal peak load" if device == "cpu" else "Ideal under load"
    return f"{begin} for {entry['name']}: {usual} · limit {limit:g} °C"


def describe_sensor(machine: dict, device: str, sensor: str, value: float) -> str:
    """The same in a few words, for a reading that changes every moment."""
    if not _is_number(value):
        return ""
    if sensor == "temp_c" and device in DEVICES:
        band, limit = band_c(machine, device), limit_c(machine, device)
        if band:
            word = {"cpu": "normal peak", "gpu0": "ideal", "ssd0": "normal"}[device]
            return f"{word} ≤ {band[1]:g} °C"
        return f"device limit {limit:g} °C" if limit else ""
    range_w = gpu(machine).get("power_w") if sensor == "power_w" and device == "gpu0" else None
    # Above the range a laptop maker allowed more than the list knows, and then the list has nothing to say.
    return f"maker's range {range_w[0]}–{range_w[1]} W" if range_w and value <= range_w[1] else ""


def describe_peak(machine: dict, device: str, sensor: str, value: float) -> str:
    """Below the legend of a chart: the highest value of a run, and what is usual."""
    if sensor == "temp_c" and device in DEVICES and _is_number(value):
        return _temperature(machine, device, value)
    return describe_sensor(machine, device, sensor, value)


def _bandwidth(machine: dict, value: float, known: dict) -> str:
    rated = known.get("rated_gb_s") or gpu(machine).get("rated_gb_s")
    if not rated:
        return OWN_BEST if known.get("baseline_ref_gb_s") else ""
    share = f"{100 * value / rated:.1f}% of {rated:g} GB/s rated"
    if not (name := gpu(machine)["name"]):
        return share
    low, high = (round(rated * part, -1) for part in installed_profiles()["guide"]["share_of_rated"])
    if value < low:
        return f"Below the usual {low:g}–{high:g} GB/s for {name} ({share})"
    return f"Expected for {name}: {low:g}–{high:g} GB/s ({share})"


def _tokens(value: float) -> str:
    guide = installed_profiles()["guide"]["tok_s"]
    word = next((word for word in ("instant", "fast", "readable") if value >= guide[word]), None)
    if word is None:
        return f"Slower than people read, which is about {guide['readable']} tok/s"
    return (f"Feels {word} · {guide['readable']} is reading speed, from {guide['fast']} it's fast, "
            f"from {guide['instant']} instant")


def _link(known: dict, way: str) -> str:
    lanes, gen = known.get(f"lanes_{way}"), known.get(f"gen_{way}")
    each = installed_profiles()["pcie_gb_s_per_lane"].get(gen)
    return f"Gen{gen:g} x{lanes:g} carries up to {lanes * each:.1f} GB/s each way" if each and lanes else ""


def _special(machine: dict, test_id: str, name: str, value: object, known: dict) -> str | None:
    """Metrics that need more than the mark of their test. None: this isn't one of them."""
    guide = installed_profiles()["guide"]
    if name in ("cpu_peak_c", "gpu_peak_c", "ssd_temp_c"):
        return _temperature(machine, {"c": "cpu", "g": "gpu0", "s": "ssd0"}[name[0]], value)
    if test_id == "COOL-03" and name == "margin_c":
        band, limit = band_c(machine, "cpu"), limit_c(machine, "cpu")
        usual = f". {limit - band[1]:g}–{limit - band[0]:g} °C are usual for {cpu(machine)['name']} at peak load" \
            if band else ""
        return f"Room left before a chip protects itself{usual}"
    if test_id == "COOL-03" and name == "any_brake" and cpu(machine)["kind"] == "laptop":
        return "Common at peak load in laptops: many short slowdowns are how a chip holds its limit"
    if test_id == "COOL-03" and name == "hw_brake":
        return "Expected: no"
    if test_id == "CPU-04" and name == "ratio_self":
        return "OK from 0.8 · 1 is this device's own speed with one core at work"
    if test_id == "VRAM-04" and name == "measured_gb_s":
        return _bandwidth(machine, value, known)
    if test_id == "RAM-04" and name == "measured_gb_s":
        rated = known.get("rated_gb_s")
        return f"{100 * value / rated:.1f}% of {rated:g} GB/s rated" if rated else \
            OWN_BEST if known.get("baseline_ref_gb_s") else ""
    if name == "tok_s" and test_id in ("AI-01", "AI-05", "AI-07"):
        return _tokens(value)
    if name == "percentage_used":
        return f"Wear is normal below {guide['drive_wear_pct']}%"
    if name == "capacity_ratio":
        return f"A good battery keeps {guide['battery_share']:.0%} or more"
    if test_id == "SSD-04" and name == "read_gb_s":
        return {"nvme": "OK from 1.5 GB/s for an NVMe drive. The link allows about 3.9 (Gen3), 7.9 (Gen4), 15.8 (Gen5)",
                "sata": "OK from 0.4 GB/s for a SATA drive. The link allows about 0.6"}.get(
                    str(known.get("bus", "")).lower(), OWN_BEST if known.get("baseline_ref_gb_s") else "")
    if test_id == "PCIE-01" and name in ("lanes_now", "gen_now"):
        most = known.get(name.replace("now", "max"))
        return f"This device's maximum: {most:g}" if _is_number(most) else ""
    if test_id == "PCIE-01" and name in ("lanes_max", "gen_max"):
        return _link(known, "max") if name == "gen_max" else ""
    if test_id == "SYS-01" and name == "layers_on_card_ratio":
        return "Expected: 1, the whole AI on the card"
    return None


def _shown(value: object, unit: str) -> str:
    after = {"C": " °C", "%": "%"}.get(unit, "" if unit in ("ratio", "count", "bool", "text", "") else f" {unit}")
    return f"{value:g}{after}"


def from_marks(test: dict, name: str, unit: str = "") -> str:
    """The border that the judge uses, in words. Empty if several values decide together, or if the test has more than
    one set of marks for this value and nobody can tell here which one counted."""
    told = set()
    for key in ("marks", *LIMITED_SETS):
        alone = {mark["status"]: mark["all"][0] for mark in reversed(test.get(key, []))
                 if len(mark["all"]) == 1 and mark["all"][0]["metric"] == name}
        if {(one["op"], one["value"]) for one in alone.values()} == {("<", 1), (">", 1)}:
            told.add(("!=", 1))         # neither less nor more than one
        elif condition := alone.get("NOTE") or alone.get("FAIL"):
            told.add((condition["op"], condition["value"]))
    if len(told) != 1:
        return ""
    ((op, value),) = told
    if isinstance(value, bool):
        return f"Expected: {'no' if value == (op == '==') else 'yes'}"
    if isinstance(value, str) or op == "==":
        return ""
    if op == ">=" and value == 1 and unit == "count" or op == ">" and value == 0 or op == "!=" and value == 0:
        return "Expected: 0"
    if op == "!=":
        return f"Expected: {_shown(value, unit)}"
    return f"OK {({'>=': 'below', '>': 'up to', '<': 'from', '<=': 'above'})[op]} {_shown(value, unit)}"


def describe_metric(machine: dict, test_id: str, metric_name: str, value: object, unit: str = "",
                    known: dict | None = None, test: dict | None = None) -> str:
    """One line about what is expected here, or an empty text. `known` holds the other values of the same test, and
    `test` its entry in the catalog of an older bundle."""
    if value is None or (isinstance(value, float) and not math.isfinite(value)) or isinstance(value, str):
        return ""
    found = _special(machine, test_id, metric_name, value, known or {})
    if found is not None:
        return found
    test = test or next((one for one in installed()["tests"] if one["id"] == test_id), {})
    return from_marks(test, metric_name, unit)


# ---- A whole report ----

SYNTHETIC = "SYNTHETIC: "
CALM = "Nothing is broken. "


def _is_calm(tests: dict[str, dict]) -> bool:
    """The usual case of a machine at peak load: a brake for heat or power that let go again, no emergency brake, and
    the processor measured at its own full speed."""
    brakes = {metric["name"]: metric["value"] for metric in tests["COOL-03"]["metrics"]} if "COOL-03" in tests else {}
    return (tests.get("COOL-03", {}).get("status") == "NOTE" and brakes.get("hw_brake") is False
            and tests.get("CPU-04", {}).get("status") == "OK")


def with_names(line: str) -> str:
    """The exact line of a verdict, with the name of a test in place of its code."""
    return re.sub(r"\b[A-Z]+-\d\d\b", lambda found: human_name(found[0]), line)


def banner(report: dict) -> tuple[str, str]:
    """The verdict for people: a headline with the names of the tests, and one calm sentence if it's true here.

    The line of the verdict itself says how many tests and how many seconds stand behind it. It never changes, and
    whoever shows this headline shows that line below it."""
    verdict, tests = report["verdict"], {test["id"]: test for test in report["tests"]}
    line, status = verdict["line"], verdict["status"]
    if report["run"]["exit_code"] in (2, 3):
        return line, ""             # these lines hold no code, and there's nothing to add
    if status == "NOT_CHECKED":
        return "This run can't tell. No verdict is better than a wrong one.", ""
    judged = [test for test in report["tests"] if test["status"] != "NOT_CHECKED"]
    found = [test["id"] for test in judged if test["status"] == status]
    many, first = len(judged), human_name(found[0]) if found else ""
    checks = "check" if many == 1 else "checks"
    calm = status == "NOTE" and _is_calm(tests)
    if status == "OK":
        told = f"All {many} checks OK" if many > 1 else "1 check OK"
    elif calm and found == ["COOL-03"]:
        told = f"All {many} checks healthy — 1 normal note: {first}"
    else:
        what = "failed" if status == "FAIL" else "with a note"
        told = (f"{len(found)} of {many} {checks} {what}: {first}" if len(found) == 1 else
                f"{len(found)} of {many} {checks} {what}, first: {first}")
    return (SYNTHETIC if line.startswith(SYNTHETIC) else "") + told, _calm_sentence(report, tests) if calm else ""


def _calm_sentence(report: dict, tests: dict[str, dict]) -> str:
    if "slowed down 0 times" in (tests["COOL-03"].get("coverage") or ""):       # then it was the card
        return CALM + "Your graphics card briefly reached a built-in limit under peak load, which is what it's for."
    kind = "laptop " if cpu(report["machine"])["kind"] == "laptop" else ""
    return (f"{CALM}Your processor briefly hit its built-in {kind}heat limit under peak load while still running at "
            "full speed.")

def of_report(report: dict) -> dict:
    """The machine of a report, with the limits that its system told during the run."""
    seen = {metric["name"]: metric["value"] for test in report["tests"] if test["id"] == "COOL-03"
            for metric in test["metrics"]}
    limits = {"cpu": seen.get("cpu_limit_c"), "gpu0": seen.get("gpu_limit_c")}
    return {**report["machine"], "limits": {device: limit for device, limit in limits.items() if _is_number(limit)}}


def of_test(machine: dict, done: dict, test: dict | None = None) -> dict[str, str]:
    """Each metric of a finished test with its line, without the empty ones."""
    known = {metric["name"]: metric["value"] for metric in done["metrics"]}
    lines = {metric["name"]: describe_metric(machine, done["id"], metric["name"], metric["value"],
                                             metric.get("unit") or "", known, test) for metric in done["metrics"]}
    return {name: line for name, line in lines.items() if line}


def peaks_c(telemetry: list[dict]) -> dict[str, float]:
    """The highest temperature of each device, without the planted ones."""
    found: dict[str, float] = {}
    for line in telemetry:
        value = line.get("values", {}).get("temp_c") if line["kind"] == "sample" and not line.get("planted") else None
        if _is_number(value):
            found[line["device"]] = max(value, found.get(line["device"], value))
    return found


def highlights(report: dict, telemetry: list[dict]) -> list[tuple[str, str, str]]:
    """The few numbers that people ask about: what it is, how much, and what is usual for this hardware."""
    machine, tests = of_report(report), {test["id"]: test for test in report["tests"]}
    peaks = peaks_c(telemetry)
    found = [(f"{name}, hottest moment", f"{peaks[device]:.0f} °C", _temperature(machine, device, peaks[device]))
             for device, name in DEVICES.items() if device in peaks]
    for test_id, name, label, unit in (("VRAM-04", "measured_gb_s", "Graphics memory speed", " GB/s"),
                                       ("RAM-04", "measured_gb_s", "System memory speed", " GB/s"),
                                       ("AI-01", "tok_s", "AI answer speed", " tok/s"),
                                       ("SSD-01", "percentage_used", "Drive wear", "%"),
                                       ("PWR-04", "capacity_ratio", "Battery, share of new", "")):
        done = tests.get(test_id, {"metrics": []})
        value = next((metric["value"] for metric in done["metrics"] if metric["name"] == name), None)
        if _is_number(value):
            found.append((label, f"{value:.0%}" if name == "capacity_ratio" else f"{value:g}{unit}",
                          of_test(machine, done).get(name, "")))
    return found
