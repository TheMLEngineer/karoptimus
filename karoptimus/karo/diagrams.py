"""Karo's map of one machine: the way from the plug to an answer, with what was measured at each station.

`stations` takes everything from one report and judges nothing: the colour of a station is the worst verdict among its
own tests. The page, the window and the terminal draw the same stations. Pure, so equal reports give equal bytes.
"""

from dataclasses import dataclass

from karoptimus.engine import kinds, overview, reference
from karoptimus.registry.load import human_name
from karoptimus.report import visuals

WORST = ("FAIL", "NOTE", "OK")
COLORS = visuals.KINDS
SIGNS = {"OK": "✓", "NOTE": "!", "FAIL": "✗", "NOT_CHECKED": "–"}
SAID = {"OK": "OK", "NOTE": "worth knowing", "FAIL": "needs attention", "NOT_CHECKED": "not in this run"}


@dataclass(frozen=True)
class Station:
    key: str
    name: str
    lines: tuple[str, ...]          # what was measured there, one or two short lines
    status: str                     # the worst verdict of its tests
    why: str = ""                   # the test behind a NOTE or a FAIL, by its name
    warm: bool = False              # its only note is the usual one about heat

    @property
    def said(self) -> str:
        return "warm, normal" if self.warm else SAID[self.status]


def _values(report: dict) -> dict[tuple[str, str], object]:
    return {(test["id"], metric["name"]): metric["value"] for test in report["tests"] for metric in test["metrics"]}


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _hot_part(report: dict, telemetry: list[dict]) -> str:
    """Which chip a finding about heat belongs to: the one that came nearer to its limit. Without readings it's the
    processor, because laptops slow that one down first."""
    machine, peaks = reference.of_report(report), reference.peaks_c(telemetry)
    left = {device: limit - peaks[device] for device in ("cpu", "gpu0")
            if device in peaks and (limit := reference.limit_c(machine, device)) is not None}
    return min(left, key=lambda device: left[device]) if left else "cpu"


def stations(report: dict, telemetry: list[dict]) -> tuple[Station, ...]:
    machine, known = report["machine"], _values(report)
    peaks, limits = reference.peaks_c(telemetry), reference.of_report(report)
    hot = _hot_part(report, telemetry)
    calm = overview.only_the_usual_heat(report)

    def heat(device: str) -> str:
        if device not in peaks:
            return ""
        limit = reference.limit_c(limits, device)
        return f"{peaks[device]:.0f} °C" + (f", limit {limit:.0f}" if limit is not None else "")

    def station(key: str, name: str, parts: tuple[str, ...], lines: list[str]) -> Station:
        own = [test for test in report["tests"] if test["status"] != "NOT_CHECKED" and (
            test["id"].split("-")[0] in parts or (test["id"].startswith("COOL-") and key == hot))]
        worst = next((status for status in WORST if any(test["status"] == status for test in own)), "NOT_CHECKED")
        why = next((test["id"] for test in own if test["status"] == worst), "") if worst in ("FAIL", "NOTE") else ""
        return Station(key, name, tuple(line for line in lines if line)[:2], worst,
                       human_name(why) if why else "", bool(calm and why == "COOL-03"))

    mains, watts = known.get(("PWR-01", "on_mains")), _peak(telemetry, "gpu0", "power_w")
    power = station("power", "Power", ("PWR",), [
        "" if mains is None else "plugged in" if mains else "on battery",
        f"graphics up to {watts:.0f} W" if watts else ""])
    # A phone tells no degrees. Then its cores and its own word about the heat stand there, so the box is never empty.
    warm = heat("cpu") or _comfort(known, telemetry)
    cores = machine.get("cores")
    processor = station("cpu", "Processor", ("CPU",), [
        f"{cores} cores · {warm}" if cores and warm and "cpu" not in peaks else warm or (
            f"{cores} cores" if cores else machine.get("cpu", ""))])
    speed = known.get(("RAM-04", "measured_gb_s"))
    ram = station("ram", "System memory", ("RAM",), [
        f"{machine['ram_gb']:g} GB", f"{speed:g} GB/s" if _number(speed) else ""])
    found = [power, processor, ram]
    if machine["gpus"]:
        lanes, gen = known.get(("PCIE-01", "lanes_now")), known.get(("PCIE-01", "gen_now"))
        way = known.get(("PCIE-03", "to_card_gb_s"))
        found.append(station("pcie", "PCIe link", ("PCIE",), [
            f"{lanes} lanes, generation {gen}" if lanes and gen else "", f"{way:g} GB/s" if _number(way) else ""]))
        reads = known.get(("VRAM-04", "measured_gb_s"))
        size = machine["gpus"][0].get("vram_gb")
        found.append(station("gpu0", "Graphics card", ("GPU", "VRAM"), [
            f"{size:g} GB" + (f" at {reads:.0f} GB/s" if _number(reads) else "") if size else "", heat("gpu0")]))
    found.append(station("ai", "Local AI", ("AI",), _ai(report, known)))
    return tuple(found)


def _comfort(known: dict, telemetry: list[dict]) -> str:
    """The heat in a word, from what the system says about slowing down."""
    slowed = known.get(("COOL-03", "any_brake"))
    if slowed is None:
        return ""
    return "Warm" if slowed or (_peak(telemetry, "cpu", "thermal_headroom") or 0) >= 0.85 else "Cool"


def _peak(telemetry: list[dict], device: str, sensor: str) -> float | None:
    seen = [line["values"][sensor] for line in telemetry if line["kind"] == "sample" and not line.get("planted")
            and line["device"] == device and _number(line.get("values", {}).get(sensor))]
    return max(seen, default=None)


def _ai(report: dict, known: dict) -> list[str]:
    """The best one that fits, with its forecast. Without a forecast the speed that the small test model reached."""
    best = next((one for one in (report.get("match") or {}).get("candidates", []) if one.get("list") == "best"), None)
    if best and report["verdict"]["ai_setup"] == "allowed":
        return [kinds.name(best) if "name" in best else best["model"].removesuffix("-q4_k_m"), kinds.pace(best)
                if best["forecast_tok_s"] is not None else "speed on first run"]
    measured = known.get(("AI-01", "tok_s"))
    return [f"test model {measured:.0f} tok/s"] if _number(measured) else []


def label(found: tuple[Station, ...]) -> str:
    """The whole map in one sentence, for people who can't see it."""
    return "System map: " + ", then ".join(
        f"{one.name}{': ' if one.lines else ''}{', '.join(one.lines)} ({one.said})" for one in found) + "."


# ---- As a drawing ----

_SIGNS = {
    "power": '<path d="M13 2L5 14H11L9 22L18 9H12Z" {fill}/>',
    "cpu": '<rect x="6" y="6" width="12" height="12" rx="2" {line}/><path d="M9 2V6M15 2V6M9 18V22M15 18V22M2 9H6'
           'M2 15H6M18 9H22M18 15H22" {line}/>',
    "ram": '<rect x="2" y="7" width="20" height="10" rx="2" {line}/><path d="M7 10V14M12 10V14M17 10V14" {line}/>',
    "pcie": '<path d="M3 9H18L14 5M21 15H6L10 19" {line}/>',
    "gpu0": '<rect x="2" y="6" width="20" height="12" rx="2" {line}/><circle cx="8" cy="12" r="2.6" {line}/>'
            '<circle cx="16" cy="12" r="2.6" {line}/>',
    "ai": '<path d="M12 2L14.5 9.5L22 12L14.5 14.5L12 22L9.5 14.5L2 12L9.5 9.5Z" {fill}/>',
}


def _box(one: Station, x: float, y: float, wide: float, high: float, ink: dict[str, str]) -> list[str]:
    color = ink[COLORS[one.status]]
    line = f'fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"'
    sign = _SIGNS[one.key].replace("{line}", line).replace("{fill}", f'fill="{color}"')
    parts = [f'<rect x="{x:g}" y="{y:g}" width="{wide:g}" height="{high:g}" rx="14" fill="{ink["card"]}" '
             f'stroke="{color}" stroke-width="2"/>', f'<g transform="translate({x + 14:g} {y + 13:g})">{sign}</g>',
             visuals.text(x + 46, y + 30, one.name, ink["ink"], 14.5, "start", 600)]
    most = int((wide - 28) / 6.4)       # letters. A name that's too long ends in dots and never at the border
    parts += [visuals.text(x + 14, y + 57 + 18 * row, line_told if len(line_told) <= most else
                           f"{line_told[:most - 1].rstrip()}…", ink["soft"], 12.5, "start")
              for row, line_told in enumerate(one.lines)]
    parts.append(visuals.text(x + 14, y + high - 12, f"{SIGNS[one.status]} {one.said}", color, 12, "start", 600))
    return parts


def _arrow(status: str, begin: tuple[float, float], end: tuple[float, float], ink: dict[str, str]) -> str:
    """From one station to the next, in the colour of the one it leads to."""
    (x, y), (to_x, to_y), color = begin, end, ink[COLORS[status]]
    tip = (f"M{to_x - 6:g} {to_y - 5:g}L{to_x:g} {to_y:g}L{to_x - 6:g} {to_y + 5:g}" if y == to_y else
           f"M{to_x - 5:g} {to_y - 6:g}L{to_x:g} {to_y:g}L{to_x + 5:g} {to_y - 6:g}")
    return (f'<path d="M{x:g} {y:g}L{to_x:g} {to_y:g}{tip}" fill="none" stroke="{color}" stroke-width="2.5" '
            'stroke-linecap="round" stroke-linejoin="round"/>')


def svg(found: tuple[Station, ...], ink: dict[str, str], tall: bool = False) -> str:
    """In rows of three for wide places, or one below the other for a phone."""
    wide, high, gap = (300, 112, 30) if tall else (200, 112, 40)
    in_a_row = 1 if tall else 3
    rows = -(-len(found) // in_a_row)
    places = []
    for number in range(len(found)):
        row, column = divmod(number, in_a_row)
        column = in_a_row - 1 - column if row % 2 else column         # the way turns, so no arrow has to run back
        places.append((2 + column * (wide + gap), 2 + row * (high + gap)))
    parts = []
    for one, here, there in zip(found[1:], places, places[1:], strict=False):
        if here[1] == there[1]:
            right = there[0] > here[0]
            y = here[1] + high / 2
            begin, end = ((here[0] + wide + 5, y), (there[0] - 5, y)) if right else ((here[0] - 5, y),
                                                                                    (there[0] + wide + 5, y))
            arrow = _arrow(one.status, begin, end, ink) if right else _back(one.status, begin, end, ink)
        else:
            x = here[0] + wide / 2
            arrow = _arrow(one.status, (x, here[1] + high + 5), (x, there[1] - 5), ink)
        parts.append(arrow)
    for one, (x, y) in zip(found, places, strict=True):
        parts += _box(one, x, y, wide, high, ink)
    return visuals.drawing(4 + in_a_row * wide + (in_a_row - 1) * gap, 4 + rows * high + (rows - 1) * gap, parts,
                           label(found), "map tall" if tall else "map")


def _back(status: str, begin: tuple[float, float], end: tuple[float, float], ink: dict[str, str]) -> str:
    (x, y), (to_x, _), color = begin, end, ink[COLORS[status]]
    return (f'<path d="M{x:g} {y:g}L{to_x:g} {y:g}M{to_x + 6:g} {y - 5:g}L{to_x:g} {y:g}L{to_x + 6:g} {y + 5:g}" '
            f'fill="none" stroke="{color}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>')


# ---- As text ----

def text(found: tuple[Station, ...]) -> str:
    """For a terminal: one box below the other."""
    rows = [(f"{SIGNS[one.status]} {one.name}", [*one.lines, one.said]) for one in found]
    wide = max(len(line) for name, lines in rows for line in (name, *[f"  {line}" for line in lines])) + 2
    drawn = []
    for number, (name, lines) in enumerate(rows):
        middle = wide // 2
        first, last = number == 0, number == len(rows) - 1
        drawn += ["┌" + ("─" * wide if first else "─" * middle + "┴" + "─" * (wide - middle - 1)) + "┐",
                  f"│ {name:{wide - 1}}│", *(f"│   {line:{wide - 3}}│" for line in lines),
                  "└" + ("─" * wide if last else "─" * middle + "┬" + "─" * (wide - middle - 1)) + "┘"]
        if not last:
            drawn.append(" " * (middle + 1) + "▼")
    return "\n".join(drawn)
