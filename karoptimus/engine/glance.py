"""One card for each number that people ask about: how much it is, what is usual here, and one word about it.

    of_report(report, telemetry)  ->  [Glance(key="vram_speed", label="Graphics Memory Speed", actual_text="518 GB/s",
                                             expected_text="Expected: 460–540 GB/s", verdict_pill="Right on target", …)]

Pure and offline, and it judges nothing: the marks of a test stand in tests_catalog.yaml, and the usual ranges in
registry/hardware_profiles.yaml. A card never says more good than the test behind it. A chip that nobody knows gets its
number and no range. The window and the page of a report draw the same bar from the same places between 0 and 1.
"""

import math
from dataclasses import dataclass, replace

from karoptimus.engine import reference
from karoptimus.registry.load import _is_number

FASTER, BETTER, ON_TARGET = "Faster than expected", "Better than expected", "Right on target"
PEAK, BELOW, ATTENTION, MEASURED = "Normal peak heat", "Below expected", "Needs attention", "Measured"
TONES = {FASTER: "good", BETTER: "good", ON_TARGET: "calm", MEASURED: "calm", PEAK: "warn", BELOW: "warn",
         ATTENTION: "bad"}
NO_RANGE = "No usual range is known for this chip"
CLEARLY_MORE = 1.10         # from here on something is faster than its own forecast, and not only by chance


@dataclass(frozen=True)
class Glance:
    key: str
    label: str
    actual_text: str
    expected_text: str
    verdict_pill: str
    bar_min: float
    bar_max: float
    ideal_low: float | None         # both None: nobody knows what is usual here
    ideal_high: float | None
    actual_pos: float               # from 0 to 1, like the two places of the usual range

    @property
    def tone(self) -> str:
        """good, calm, warn or bad."""
        return TONES[self.verdict_pill]

    def place(self, value: float) -> float:
        wide = self.bar_max - self.bar_min
        return min(1.0, max(0.0, (value - self.bar_min) / wide)) if wide > 0 else 0.0

    @property
    def ideal_pos(self) -> tuple[float, float] | None:
        return None if self.ideal_low is None else (self.place(self.ideal_low), self.place(self.ideal_high))


def _card(key: str, label: str, value: float, told: str, expected: str, pill: str, bar: tuple[float, float],
          ideal: tuple[float, float] | None) -> Glance:
    low, high = bar
    high = max(high, value, low + 1e-9)
    made = Glance(key, label, told, expected, pill, low, high, *(ideal or (None, None)), 0.0)
    return replace(made, actual_pos=made.place(value))


def _known(value: object) -> bool:
    return _is_number(value) and math.isfinite(value)


# ---- Heat ----

HEAT = {"cpu": ("cpu_temp", "Processor Temperature"), "gpu0": ("gpu_temp", "Graphics Temperature"),
        "ssd0": ("ssd_temp", "Drive Temperature")}


def temperature(machine: dict, device: str, value: float) -> Glance:
    """The hottest moment. Close to its limit is what a laptop does at full load. Above it, nobody calls it normal."""
    band, limit = reference.band_c(machine, device), reference.limit_c(machine, device)
    if device == "ssd0":
        limit = reference.installed_profiles()["guide"]["drive_warm_c"]
    key, label = HEAT[device]
    low = min(20.0, value)
    high = max(limit or 0, band[1] if band else 0, 90.0) + 4
    if band is None:
        over = limit is not None and value > limit
        return _card(key, label, value, f"{value:.0f} °C", f"Limit: {limit:g} °C" if limit else NO_RANGE,
                     ATTENTION if over else MEASURED, (low, high), None)
    pill = (BETTER if value < band[0] else ON_TARGET if value <= band[1] else
            PEAK if limit is None or value <= limit else ATTENTION)
    return _card(key, label, value, f"{value:.0f} °C", f"Expected: {band[0]:g}–{band[1]:g} °C", pill, (low, high), band)


def comfort(headroom: float | None, slowed: bool) -> Glance:
    """For a system that tells no degrees. Android forecasts the heat: at 1.0 it slows the device down for certain.
    Without a forecast, only the state is told, and the bar has just two places."""
    said = "Warm · Easing speed" if slowed else "Cool · Plenty of headroom" if (headroom or 0) < 0.85 else "Warm · Fine"
    if headroom is None:
        return _card("comfort", "Thermal Comfort", float(slowed), said, "Expected: no slowing down",
                     BELOW if slowed else ON_TARGET, (-0.5, 1.5), (-0.5, 0.5))
    return _card("comfort", "Thermal Comfort", headroom, said,
                 f"Heat at {headroom:.0%} of the point where it slows down", BELOW if slowed else ON_TARGET,
                 (0.0, 1.2), (0.0, 1.0))


def headroom_peak(telemetry: list[dict]) -> float | None:
    """The highest forecast of the heat in this run, without planted values."""
    told = [line["values"]["thermal_headroom"] for line in telemetry if line["kind"] == "sample"
            and not line.get("planted") and _known(line.get("values", {}).get("thermal_headroom"))]
    return max(told, default=None)


# ---- Speed ----

def _speed(key: str, label: str, value: float, unit: str, band: tuple[float, float] | None,
           fallback: str = NO_RANGE) -> Glance:
    told = f"{value:.0f} {unit}" if value >= 10 else f"{value:.1f} {unit}"
    if band is None:
        return _card(key, label, value, told, fallback, MEASURED, (0.0, value * 1.25), None)
    pill = FASTER if value > band[1] else ON_TARGET if value >= band[0] else BELOW
    return _card(key, label, value, told, f"Expected: {band[0]:.0f}–{band[1]:.0f} {unit}", pill,
                 (0.0, band[1] * 1.15), band)


def _share_of_rated(rated: object) -> tuple[float, float] | None:
    """The usual range as a share of the rated speed, rounded to tens like the maker's number itself."""
    if not (_known(rated) and rated > 0):
        return None
    low, high = (rated * part for part in reference.installed_profiles()["guide"]["share_of_rated"])
    return (round(low, -1), round(high, -1)) if rated >= 200 else (round(low), round(high))


def vram_speed(machine: dict, value: float, rated: float | None = None) -> Glance:
    return _speed("vram_speed", "Graphics Memory Speed", value, "GB/s",
                  _share_of_rated(rated or reference.gpu(machine).get("rated_gb_s")))


def ram_speed(value: float, rated: float | None = None) -> Glance:
    """Here only the rated speed is known. What a system reaches of it differs too much for a range of its own."""
    told = f"Rated: {rated:g} GB/s" if _known(rated) and rated > 0 else "Compared with its own best run"
    return replace(_speed("ram_speed", "System Memory Speed", value, "GB/s", None, told),
                   **({"bar_max": max(rated, value), "actual_pos": value / max(rated, value)} if _known(rated)
                      and rated > 0 else {}))


def ai_speed(value: float, forecast: float | None = None) -> Glance:
    """Against the forecast from the measured memory. Without one, against how fast people read."""
    if _known(forecast) and forecast > 0:
        return _speed("ai_speed", "AI Test Model Speed", value, "tok/s", (0.8 * forecast, CLEARLY_MORE * forecast))
    guide = reference.installed_profiles()["guide"]["tok_s"]
    pill = ON_TARGET if value >= guide["fast"] else MEASURED if value >= guide["readable"] else BELOW
    return _card("ai_speed", "AI Test Model Speed", value, f"{value:.0f} tok/s",
                 f"Feels fast from {guide['fast']} tok/s", pill, (0.0, 2.5 * guide["fast"]),
                 (guide["fast"], max(2.5 * guide["fast"], value)))


def cpu_speed(value: float, own: bool = True, first_day: bool = False) -> Glance:
    """`own`: against its own speed with one core at work. Otherwise against the speed that its maker promises."""
    low = (0.4 if first_day else 0.8) if own else 1.0
    high = CLEARLY_MORE if own else max(1.6, value)
    pill = FASTER if value > high else ON_TARGET if value >= low else BELOW
    return _card("cpu_speed", "Processor Speed Under Load", value, f"{value:.0%}",
                 f"Expected: {100 * low:.0f}–{high:.0%} of its own speed" if own else
                 "Expected: 100% of its rated speed or more", pill, (0.0, max(high, 1.0) * 1.15), (low, high))


# ---- Room and wear ----

def vram_free(free_gb: float, total_gb: float, needed_gb: float) -> Glance:
    enough = free_gb >= needed_gb
    return _card("vram_free", "Free Graphics Memory", free_gb, f"{free_gb:.1f} GB",
                 f"Expected: {needed_gb:.1f} GB or more" if total_gb <= free_gb else
                 f"Expected: {needed_gb:.1f} GB or more of {total_gb:.0f}", ON_TARGET if enough else BELOW,
                 (0.0, max(total_gb, needed_gb)), (needed_gb, max(total_gb, needed_gb)))


ROOM_GB = 1.5               # as in the marks of RAM-05 for a phone


def memory_ready(free_gb: float, total_gb: float | None) -> Glance:
    """The main memory of a device without a graphics card, where an AI will live."""
    most = max(total_gb or 0, free_gb, ROOM_GB)
    return _card("ram_free", "Memory Ready for AI", free_gb, f"{free_gb:.1f} GB free",
                 f"Expected: {ROOM_GB} GB or more" + (f" of {total_gb:.0f}" if total_gb else ""),
                 ON_TARGET if free_gb >= ROOM_GB else BELOW, (0.0, most), (ROOM_GB, most))


def storage_speed(gb_s: float, bus: str | None = None) -> Glance:
    """Where this drive should be depends on what it is, as in the marks of SSD-04."""
    least = {"nvme": 1.5, "sata": 0.4}.get(bus or "", 0.2)

    def told(value: float) -> str:
        return f"{value:.1f} GB/s" if value >= 1 else f"{1000 * value:.0f} MB/s"
    most = max(gb_s * 1.25, 2 * least)
    return _card("storage_speed", "Storage Speed", gb_s, told(gb_s), f"Expected: {told(least)} or more",
                 ON_TARGET if gb_s >= least else BELOW, (0.0, most), (least, most))


def ssd_wear(value: float) -> Glance:
    most = reference.installed_profiles()["guide"]["drive_wear_pct"]
    return _card("ssd_wear", "Drive Wear", value, f"{value:g}%", f"Expected: below {most}%",
                 ON_TARGET if value < most else ATTENTION, (0.0, 100.0), (0.0, float(most)))


def battery(share: float) -> Glance:
    least = reference.installed_profiles()["guide"]["battery_share"]
    return _card("battery", "Battery Health", share, f"{share:.0%}", f"Expected: {least:.0%} or more of new",
                 ON_TARGET if share >= least else BELOW, (0.0, 1.0), (least, 1.0))


def pcie_link(lanes: float, gen: float, lanes_max: float, gen_max: float) -> Glance:
    each = reference.installed_profiles()["pcie_gb_s_per_lane"]
    now, most = lanes * each.get(gen, 0), lanes_max * each.get(gen_max, 0)
    whole = lanes >= lanes_max and gen >= gen_max
    return _card("pcie_link", "Graphics Link", now, f"Gen{gen:g} x{lanes:g}",
                 f"Expected: Gen{gen_max:g} x{lanes_max:g}",
                 ON_TARGET if whole else BELOW, (0.0, max(most, now) * 1.08), (0.92 * most, most * 1.08))


# ---- A whole report ----

ORDER = ("cpu_temp", "gpu_temp", "vram_speed", "ram_free", "ai_speed", "cpu_speed", "vram_free", "ssd_temp", "ssd_wear",
         "pcie_link", "ram_speed", "storage_speed", "comfort", "battery")


PLAIN = {"ram_speed": "Memory Speed", "ai_speed": "AI Speed"}     # with one memory for everything, no word sorts it


def no_better_than(card: Glance, status: str | None) -> Glance:
    """The strict verdict comes first: a FAIL needs attention, and a NOTE is never right on target."""
    if status == "FAIL":
        return replace(card, verdict_pill=ATTENTION)
    if status == "NOTE" and card.tone in ("good", "calm"):
        return replace(card, verdict_pill=BELOW)
    return card


def _nearest_its_limit(machine: dict, peaks: dict[str, float]) -> str:
    left = {device: limit - peaks[device] for device in ("cpu", "gpu0")
            if device in peaks and (limit := reference.limit_c(machine, device)) is not None}
    return min(left, key=lambda device: left[device]) if left else "cpu"


def of_report(report: dict, telemetry: list[dict]) -> list[Glance]:
    machine, tests = reference.of_report(report), {test["id"]: test for test in report["tests"]}
    values = {(test["id"], metric["name"]): metric["value"] for test in report["tests"] for metric in test["metrics"]}

    def seen(test_id: str, name: str) -> float | None:
        value = values.get((test_id, name))
        return value if _known(value) else None

    def status(test_id: str) -> str | None:
        return tests[test_id]["status"] if test_id in tests else None

    peaks, found = reference.peaks_c(telemetry), []
    for device in HEAT:
        if device in peaks:
            card = temperature(machine, device, peaks[device])
            if status("COOL-03") == "FAIL" and device == _nearest_its_limit(machine, peaks):
                card = replace(card, verdict_pill=ATTENTION)
            found.append(card)
    if speed := seen("VRAM-04", "measured_gb_s"):
        found.append(no_better_than(vram_speed(machine, speed, seen("VRAM-04", "rated_gb_s")), status("VRAM-04")))
    elif speed := seen("RAM-04", "measured_gb_s"):
        found.append(no_better_than(ram_speed(speed, seen("RAM-04", "rated_gb_s")), status("RAM-04")))
    if speed := seen("AI-01", "tok_s"):
        found.append(no_better_than(ai_speed(speed, seen("AI-01", "forecast_tok_s")), status("AI-01")))
    if share := seen("CPU-04", "ratio_self"):
        first_day = share < 0.8 and status("CPU-04") == "OK"
        found.append(no_better_than(cpu_speed(share, first_day=first_day), status("CPU-04")))
    elif share := seen("CPU-04", "clock_ratio"):
        found.append(no_better_than(cpu_speed(share, own=False), status("CPU-04")))
    free, needed = seen("VRAM-01", "free_gb"), seen("VRAM-01", "needed_gb")
    if free is not None and needed is not None:
        total = next((card.get("vram_gb") for card in machine.get("gpus") or [] if _known(card.get("vram_gb"))), free)
        found.append(no_better_than(vram_free(free, max(total, free), needed), status("VRAM-01")))
    if "vram_free" not in [card.key for card in found]:     # no graphics card of its own
        found = [replace(card, label=PLAIN.get(card.key, card.label)) for card in found]
        if (ready := seen("RAM-05", "free_gb")) is not None:
            found.append(no_better_than(memory_ready(ready, machine.get("ram_gb")), status("RAM-05")))
        if speed := seen("SSD-04", "read_gb_s"):
            bus = values.get(("SSD-04", "bus"))
            found.append(no_better_than(storage_speed(speed, bus), status("SSD-04")))
        if not peaks and status("COOL-03") in ("OK", "NOTE", "FAIL"):
            slowed = status("COOL-03") != "OK"
            found.append(no_better_than(comfort(headroom_peak(telemetry), slowed), status("COOL-03")))
    if (wear := seen("SSD-01", "percentage_used")) is not None:
        found.append(no_better_than(ssd_wear(wear), status("SSD-01")))
    link = [seen("PCIE-01", name) for name in ("lanes_now", "gen_now", "lanes_max", "gen_max")]
    if None not in link and all(link):
        found.append(no_better_than(pcie_link(*link), status("PCIE-01")))
    if share := seen("PWR-04", "capacity_ratio"):
        found.append(no_better_than(battery(share), status("PWR-04")))
    return sorted(found, key=lambda card: ORDER.index(card.key))


def live(machine: dict, device: str, sensor: str, value: float) -> Glance | None:
    """The same card for a reading that changes every moment. Below its range nothing is better yet: it's warming up."""
    if sensor != "temp_c" or device not in HEAT or not _known(value):
        return None
    card = temperature(machine, device, value)
    card = replace(card, expected_text=card.expected_text.replace("Expected", "At full load"))
    return replace(card, verdict_pill=ON_TARGET) if card.verdict_pill == BETTER else card


def measured(machine: dict, test_id: str, values: dict) -> dict[str, Glance]:
    """The card of a speed that a test just found, for a run that still goes on. Empty for all other tests."""
    speed = values.get("tok_s" if test_id == "AI-01" else "measured_gb_s")
    if not _known(speed):
        return {}
    if test_id == "VRAM-04":
        card = vram_speed(machine, speed, values.get("rated_gb_s"))
    elif test_id == "RAM-04":
        card = ram_speed(speed, values.get("rated_gb_s"))
    elif test_id == "AI-01":
        card = ai_speed(speed, values.get("forecast_tok_s"))
    else:
        return {}
    return {card.key: card}
