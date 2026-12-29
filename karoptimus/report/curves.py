"""The curves of heat, power and clock over a run, as one small <svg> each. The page and the window show the same ones.

Pure, like the page itself: the same readings always give the same bytes.
"""

import math
import statistics

from karoptimus.report import visuals

POINTS = 240                # of each line. More than a screen can show helps nobody
DEVICES = ("cpu", "gpu0", "gpu1", "machine")        # each one keeps its color on every chart
CHARTS = (("temp_c", "Temperature", "°C"), ("power_w", "Power", "W"), ("clock_mhz", "Clock", "MHz"))
WIDE, HIGH = 1000, 200
_LEFT, _RIGHT, _TOP, _BOTTOM = 56, 12, 10, 26

Points = list[tuple[float, float]]


def length(telemetry: list[dict]) -> float:
    """Seconds from the first reading to the last one."""
    return max((telemetry[-1]["t_mono_ns"] - telemetry[0]["t_mono_ns"]) / 1e9, 1e-3) if telemetry else 1e-3


def series(telemetry: list[dict], sensor: str) -> dict[str, Points]:
    """What each part told, without the readings that were planted to test the detector."""
    if not telemetry:
        return {}
    start, found = telemetry[0]["t_mono_ns"], {}
    for line in telemetry:
        value = line.get("values", {}).get(sensor) if line["kind"] == "sample" and not line.get("planted") else None
        if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
            found.setdefault(line["device"], []).append(((line["t_mono_ns"] - start) / 1e9, float(value)))
    return {device: found[device] for device in (*DEVICES, *sorted(found.keys() - set(DEVICES))) if device in found}


def thinner(points: Points, end: float) -> Points:
    """The middle value of each small piece of time."""
    pieces: dict[int, Points] = {}
    for at, value in points:
        pieces.setdefault(min(POINTS - 1, int(at / end * POINTS)), []).append((at, value))
    return [(statistics.fmean(at for at, _ in piece), statistics.median(value for _, value in piece))
            for _, piece in sorted(pieces.items())]


def step(span: float, most: int = 5) -> float:
    """A round distance between two lines of the grid."""
    rough = max(span, 1e-9) / most
    power = 10 ** math.floor(math.log10(rough))
    return next(factor * power for factor in (1, 2, 5, 10) if factor * power >= rough)


def chart(found: dict[str, Points], title: str, unit: str, end: float, ink: dict[str, str],
          colors: dict[str, str]) -> str:
    """`colors`: device to color. A device without one is drawn in the soft ink."""
    highest = max(value for points in found.values() for _, value in points)
    grid = step(highest or 1)
    roof = grid * max(1, math.ceil(highest / grid))

    def x(at: float) -> float:
        return _LEFT + at / end * (WIDE - _LEFT - _RIGHT)

    def y(value: float) -> float:
        return HIGH - _BOTTOM - max(0.0, value) / roof * (HIGH - _TOP - _BOTTOM)
    drawn = []
    for number in range(round(roof / grid) + 1):
        at = y(number * grid)
        drawn += [f'<path d="M{_LEFT} {at:.1f}H{WIDE - _RIGHT}" stroke="{ink["line"]}"/>',
                  visuals.text(_LEFT - 8, at + 4, f"{number * grid:,.0f}", ink["soft"], anchor="end")]
    beat = step(end, 8)
    drawn += [visuals.text(x(number * beat), HIGH - 6, f"{number * beat:g} s", ink["soft"])
              for number in range(int(end / beat) + 1)]
    for device, points in found.items():
        path = "L".join(f"{x(at):.1f} {y(value):.1f}" for at, value in thinner(points, end))
        drawn.append(f'<path d="M{path}" fill="none" stroke="{colors.get(device, ink["soft"])}" stroke-width="2" '
                     f'stroke-linejoin="round" stroke-linecap="round"/>')
    return visuals.drawing(WIDE, HIGH, drawn, f"{title} of each part over the run, in {unit}", "curves")
