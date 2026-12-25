"""report.html: the whole report as one file for a person.

Pure: the same report, telemetry, catalog and help texts always give the same bytes, so a replay can draw the page
again and compare. The page loads nothing: no script, no font, no picture, no address. Its own rules forbid it too, in
the first line of its head.
"""

import math
import re
import statistics
from html import escape

CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src 'none'; script-src 'none';")
CSP_LINE = f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
_HEAD = f'<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n{CSP_LINE}\n'
_NEVER = re.compile(rb"//|url\(|@import|javascript:|<(script|iframe|object|embed|link|base|form|img|image|use|a)\b"
                    rb"|\son[a-z]+\s*=|\s(src|href|srcset|action)\s*=", re.IGNORECASE)
READING_TOK_S = 11
POINTS = 240                # of each line. More than a screen can show helps nobody
WORDS = {"OK": ("✓", "good"), "NOTE": ("!", "warning"), "FAIL": ("✕", "critical"), "NOT_CHECKED": ("–", "muted")}
DEVICES = ("cpu", "gpu0", "gpu1", "machine")        # each one keeps its color on every chart
CHARTS = (("temp_c", "Temperature", "°C"), ("power_w", "Power", "W"), ("clock_mhz", "Clock", "MHz"))
STYLE = """
:root{color-scheme:light dark;--page:#f6f6f4;--card:#ffffff;--ink:#191919;--soft:#5f5f5f;--line:#e2e2df;
--s1:#257de0;--s2:#f47230;--s3:#00b894;--s4:#f2a600;--good:#0aac23;--warning:#fbb315;--critical:#dc3c3d;--muted:#8a8a8a}
@media (prefers-color-scheme:dark){:root{--page:#111111;--card:#191919;--ink:#efefef;--soft:#a6a6a6;--line:#323232;
--s1:#338ced;--s2:#e76624;--s3:#00a888;--s4:#d28e05}}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:16px/1.55 system-ui,sans-serif}
main{max-width:1040px;margin:0 auto;padding:32px 20px 64px}
h1{font-size:1.75rem;line-height:1.25;margin:0 0 8px;text-wrap:balance}
h2{font-size:1.2rem;margin:48px 0 12px}
h3{font-size:1rem;margin:20px 0 4px}
p{margin:0 0 12px;max-width:72ch}
.soft{color:var(--soft)}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px 24px}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px 24px;margin:20px 0 0}
.facts dt{color:var(--soft);font-size:.85rem}
.facts dd{margin:0;font-weight:600;overflow-wrap:anywhere}
.status{white-space:nowrap}
.status:not(.soft){font-weight:600}
.status i{display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;margin-right:8px;
font-style:normal;font-size:13px;line-height:1;color:#191919}
.good i{background:var(--good)}.warning i{background:var(--warning)}
.critical i{background:var(--critical);color:#ffffff}.muted i{background:var(--line);color:var(--ink)}
.scroll{overflow-x:auto}
.card+.scroll{margin-top:20px}
details td:first-child{min-width:150px}
details td:nth-child(3){min-width:200px}
table{border-collapse:collapse;width:100%;font-size:.93rem}
th,td{text-align:left;vertical-align:top;padding:10px 14px 10px 0;border-top:1px solid var(--line)}
th{color:var(--soft);font-weight:500;font-size:.85rem;border-top:0}
td.number{font-variant-numeric:tabular-nums;white-space:nowrap}
details{border-top:1px solid var(--line)}
details:last-of-type{border-bottom:1px solid var(--line)}
summary{cursor:pointer;padding:12px 0;font-weight:600}
summary:focus-visible{outline:2px solid var(--s1);outline-offset:2px}
summary span{font-weight:400;color:var(--soft);margin-left:10px}
ul{margin:6px 0 0;padding-left:20px}
code{font:.86em ui-monospace,monospace;overflow-wrap:anywhere}
.chart{overflow-x:auto}
svg{display:block;width:100%;min-width:680px;height:auto}
svg text{fill:var(--soft);font:12px system-ui,sans-serif}
svg text.name{fill:var(--ink)}
.grid{stroke:var(--line);stroke-width:1}
.mark{stroke:var(--soft);stroke-width:1.5;stroke-dasharray:6 4}
.curve{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.dot{stroke:var(--card);stroke-width:2}
.legend{display:flex;flex-wrap:wrap;gap:4px 20px;margin:0 0 4px;font-size:.88rem;color:var(--soft)}
.legend b{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:7px;vertical-align:middle}
@media print{body{background:#ffffff}details{break-inside:avoid}}
"""


def is_safe(data: bytes) -> bool:
    """A page out of a stranger's bundle: does it keep the promise that it loads and starts nothing?"""
    return data.startswith(_HEAD.encode("utf-8")) and not _NEVER.search(data)


def _text(value: object) -> str:
    """Escaped, and so that no text of a run looks like an address or an order to a browser, not even in the source."""
    return "".join(f"&#{ord(letter)};" if letter in "/:=(@" else letter for letter in escape(str(value), quote=True))


def _number(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:.3g}"


def _status(status: str, word: str = "") -> str:
    sign, kind = WORDS[status]
    return f'<span class="status {kind}"><i aria-hidden="true">{sign}</i>{word or status.replace("_", " ")}</span>'


def _table(heads: tuple[str, ...], rows: list[str]) -> str:
    return ('<div class="scroll"><table><thead><tr>' + "".join(f"<th>{head}</th>" for head in heads)
            + "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")


def _row(*cells: str) -> str:
    return "<tr>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>"


# ---- Top ----

def _banner(report: dict) -> str:
    top, run, machine = report["verdict"], report["run"], report["machine"]
    cards = ", ".join(f"{card['name']} ({card['vram_gb']:g} GB)" for card in machine["gpus"]) or "none"
    begun = run["started_utc"][:16].replace("T", " ") + " UTC"
    facts = [("AI setup", top["ai_setup"]), ("Level", run["level"]), ("Begun", begun),
             ("Exit code", run["exit_code"]), ("Processor", machine["cpu"]), ("Memory", f"{machine['ram_gb']:g} GB"),
             ("Graphics", cards), ("System", machine["os"])]
    listed = "".join(f"<div><dt>{name}</dt><dd>{_text(value)}</dd></div>" for name, value in facts)
    return (f'<header class="card"><p>{_status(top["status"])}</p><h1>{_text(top["line"])}</h1>'
            f'<dl class="facts">{listed}</dl></header>')


def _proof(report: dict) -> str:
    proof = report["detector_proof"]
    caught = sum(fault["caught"] for fault in proof["faults"])
    rows = [_row(_text(fault["class"]), _text(fault["injected_into"]), "simulated" if fault["simulated"] else "real",
                 _status("OK", "caught") if fault["caught"] else _status("FAIL", "missed"),
                 f'{fault["ms_to_detect"]:.3f} ms' if fault.get("ms_to_detect") is not None else "–")
            for fault in proof["faults"]]
    said = ("Before the first test, one fault of each kind was planted. A detector that sleeps can't call a machine "
            "good.")
    return (f"<section><h2>Detector proof: {caught} of {len(proof['faults'])} caught</h2><p class=\"soft\">{said}</p>"
            + _table(("Kind of fault", "Planted into", "How", "Result", "Time"), rows) + "</section>")


# ---- The 71 tests ----

def _value(metric: dict) -> str:
    unit = metric["unit"]
    unit = "" if unit in ("ratio", "count", "bool", "text") else " °C" if unit == "C" else f" {unit}"
    value = metric["value"]
    shown = ("yes" if value else "no") if isinstance(value, bool) else "–" if value is None else value
    return f"{_text(metric['name'])} <b>{_text(shown)}{_text(unit)}</b>"


def _test(test: dict, done: dict | None, help_codes: dict, reasons: dict) -> str:
    name = f"<b>{_text(test['id'])}</b><br>{_text(test['name'])}"
    entry = help_codes.get(test["help_code"], {"means": "", "next": []})
    if done is None:
        return _row(name, '<span class="soft status">not in this run</span>', "", "")
    told = [", ".join(_value(metric) for metric in done["metrics"])]
    if reason := done.get("reason_code"):
        told.append(f"{_text(reason)}: {_text(reasons.get(reason, {}).get('meaning', ''))}")
    if done.get("coverage"):
        told.append(f'<span class="soft">{_text(done["coverage"])}</span>')
    if done.get("limited"):
        told.append(f'<span class="soft">Limited: {_text(done["limited"])}</span>')
    advice = f"<code>{_text(test['help_code'])}</code>"
    if done["status"] in ("FAIL", "NOTE"):
        advice += (f"<br>{_text(entry['means'])}<ul>" + "".join(f"<li>{_text(step)}</li>" for step in entry["next"])
                   + "</ul>")
    else:
        advice += f'<br><span class="soft">If it fails: {_text(entry["means"])}</span>'
    return _row(name, _status(done["status"]), "<br>".join(part for part in told if part), advice)


def _tests(report: dict, catalog: dict, help_codes: dict) -> str:
    done, parts = {test["id"]: test for test in report["tests"]}, {}
    for test in catalog["tests"]:
        parts.setdefault(test["part"], []).append(test)
    blocks = []
    for part, tests in parts.items():
        results = [done[test["id"]]["status"] for test in tests if test["id"] in done]
        counts = [f"{results.count(status)} {status.replace('_', ' ')}" for status in WORDS if status in results]
        opened = " open" if {"FAIL", "NOTE"} & set(results) else ""
        rows = [_test(test, done.get(test["id"]), help_codes, catalog["reason_codes"]) for test in tests]
        blocks.append(f"<details{opened}><summary>{_text(part)}<span>{', '.join(counts) or 'not in this run'}</span>"
                      "</summary>" + _table(("Test", "Status", "Measured", "Help"), rows) + "</details>")
    return (f"<section><h2>All {len(catalog['tests'])} tests in {len(parts)} parts</h2>"
            f'<p class="soft">{len(done)} of them were part of this run. A part with a FAIL or a NOTE is open.</p>'
            + "".join(blocks) + "</section>")


# ---- Telemetry ----

def _series(telemetry: list[dict], sensor: str) -> dict[str, list[tuple[float, float]]]:
    start, found = telemetry[0]["t_mono_ns"], {}
    for line in telemetry:
        value = line.get("values", {}).get(sensor) if line["kind"] == "sample" and not line.get("planted") else None
        if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
            found.setdefault(line["device"], []).append(((line["t_mono_ns"] - start) / 1e9, float(value)))
    return {device: found[device] for device in (*DEVICES, *sorted(found.keys() - set(DEVICES))) if device in found}


def _thinner(points: list[tuple[float, float]], end: float) -> list[tuple[float, float]]:
    """The middle value of each small piece of time."""
    pieces: dict[int, list[tuple[float, float]]] = {}
    for at, value in points:
        pieces.setdefault(min(POINTS - 1, int(at / end * POINTS)), []).append((at, value))
    return [(statistics.fmean(at for at, _ in piece), statistics.median(value for _, value in piece))
            for _, piece in sorted(pieces.items())]


def _step(span: float, most: int = 5) -> float:
    """A round distance between two lines of the grid."""
    rough = max(span, 1e-9) / most
    power = 10 ** math.floor(math.log10(rough))
    return next(factor * power for factor in (1, 2, 5, 10) if factor * power >= rough)


def _color(device: str) -> str:
    return f"var(--s{DEVICES.index(device) + 1})" if device in DEVICES else "var(--muted)"


def _timeline(series: dict[str, list[tuple[float, float]]], title: str, unit: str, end: float) -> str:
    left, right, top, bottom, wide, high = 56, 12, 10, 26, 1000, 200
    highest = max(value for points in series.values() for _, value in points)
    step = _step(highest or 1)
    roof = step * max(1, math.ceil(highest / step))

    def x(at: float) -> float:
        return left + at / end * (wide - left - right)

    def y(value: float) -> float:
        return high - bottom - max(0.0, value) / roof * (high - top - bottom)
    drawn = []
    for number in range(round(roof / step) + 1):
        drawn.append(f'<line class="grid" x1="{left}" x2="{wide - right}" y1="{y(number * step):.1f}" '
                     f'y2="{y(number * step):.1f}"/><text x="{left - 8}" y="{y(number * step) + 4:.1f}" '
                     f'text-anchor="end">{number * step:,.0f}</text>')
    beat = _step(end, 8)
    for number in range(int(end / beat) + 1):
        drawn.append(f'<text x="{x(number * beat):.1f}" y="{high - 6}" text-anchor="middle">{number * beat:g} s</text>')
    for device, points in series.items():
        path = "L".join(f"{x(at):.1f} {y(value):.1f}" for at, value in _thinner(points, end))
        drawn.append(f'<path class="curve" stroke="{_color(device)}" d="M{path}"><title>{_text(device)}</title></path>')
    keys = "".join(f'<span><b style="background:{_color(device)}"></b>{_text(device)}, highest '
                   f"{_number(max(value for _, value in points))} {unit}</span>" for device, points in series.items())
    return (f"<h3>{title} in {unit}</h3><div class=\"legend\">{keys}</div>"
            f'<div class="chart"><svg viewBox="0 0 {wide} {high}" role="img" '
            f'aria-label="{title} of each part over the run, in {unit}">'
            + "".join(drawn) + "</svg></div>")


def _telemetry(telemetry: list[dict]) -> str:
    end = max((telemetry[-1]["t_mono_ns"] - telemetry[0]["t_mono_ns"]) / 1e9, 1e-3)
    charts, rows = [], []
    for sensor, title, unit in CHARTS:
        if series := _series(telemetry, sensor):
            charts.append(_timeline(series, title, unit, end))
            rows += [_row(title, _text(device), *(f"{_number(value)} {unit}" for value in (
                         min(values), statistics.median(values), max(values))), str(len(values)))
                     for device, points in series.items() for values in [[value for _, value in points]]]
    if not charts:
        return '<section><h2>Telemetry</h2><p class="soft">No sensor told a value.</p></section>'
    return (f'<section><h2>Telemetry</h2><p class="soft">{end:,.0f} s, from the start of the run to its end.</p>'
            '<div class="card">' + "".join(charts) + "</div><details><summary>As a table</summary>"
            + _table(("What", "Part", "Lowest", "Usual", "Highest", "Values"), rows) + "</details></section>")


# ---- Which AI fits ----

def _measured(report: dict) -> dict:
    return {metric["name"]: metric["value"] for test in report["tests"] if test["id"] == "AI-01"
            for metric in test["metrics"]}


def _roofline(report: dict) -> str:
    found = report.get("match")
    if not found or not found["candidates"]:
        return ""
    gb_s, candidates, seen = found["bandwidth_gb_s"], found["candidates"], _measured(report)
    dots = [(gb_s / one["limit_tok_s"], one["forecast_tok_s"], one) for one in candidates]
    own = ((seen["gb_per_token"], seen["tok_s"]) if all(
        isinstance(seen.get(name), int | float) and seen[name] > 0 for name in ("gb_per_token", "tok_s")) else None)
    across = [at for at, _, _ in dots] + ([own[0]] if own else [])
    low, high_x = min(across) / 1.6, max(across) * 1.9
    least, most = 5.0, gb_s / low * 1.1
    left, right, top, bottom, wide, high = 64, 16, 14, 44, 1000, 420

    def x(gb: float) -> float:
        return left + math.log(gb / low) / math.log(high_x / low) * (wide - left - right)

    def y(tok_s: float) -> float:
        return top + math.log(most / max(tok_s, least)) / math.log(most / least) * (high - top - bottom)
    drawn = []
    for power in range(-3, 5):
        for factor in (1, 2, 5):
            tick = factor * 10.0 ** power
            if least <= tick <= most:
                drawn.append(f'<line class="grid" x1="{left}" x2="{wide - right}" y1="{y(tick):.1f}" '
                             f'y2="{y(tick):.1f}"/><text x="{left - 8}" y="{y(tick) + 4:.1f}" '
                             f'text-anchor="end">{tick:,.0f}</text>')
            if low <= tick <= high_x:
                drawn.append(f'<text x="{x(tick):.1f}" y="{high - 24}" text-anchor="middle">{tick:g}</text>')
    drawn.append(f'<text x="{(left + wide) / 2:.0f}" y="{high - 6}" text-anchor="middle">GB read for each token</text>')
    end = min(high_x, gb_s / least)
    drawn.append(f'<line class="curve" stroke="var(--s1)" x1="{x(low):.1f}" y1="{y(gb_s / low):.1f}" '
                 f'x2="{x(end):.1f}" y2="{y(gb_s / end):.1f}"/>')
    drawn.append(f'<line class="mark" x1="{left}" x2="{wide - right}" y1="{y(READING_TOK_S):.1f}" '
                 f'y2="{y(READING_TOK_S):.1f}"/><text x="{left + 8}" y="{y(READING_TOK_S) - 6:.1f}">reading speed, '
                 f"{READING_TOK_S} tokens/s</text>")
    if own:
        drawn.append(f'<circle class="dot" cx="{x(own[0]):.1f}" cy="{y(own[1]):.1f}" r="7" fill="var(--s3)">'
                     f"<title>measured in this run: {own[1]:g} tokens/s</title></circle>")
    named: list[tuple[float, float]] = []
    for at, speed, one in sorted(dots, key=lambda dot: dot[0]):
        px, py = x(at), y(speed)
        look = 'fill="var(--s2)"' if one["fits"] else 'fill="var(--card)" style="stroke:var(--s2)"'
        drawn.append(f'<circle class="dot" cx="{px:.1f}" cy="{py:.1f}" r="6" {look}><title>{_text(one["model"])}: '
                     f'{one["forecast_tok_s"]:g} tokens/s</title></circle>')
        if one.get("list") in ("best", "own") and all(abs(py - other) > 16 or abs(px - before) > 220
                                                      for before, other in named):
            named.append((px, py))
            aside = -12 if px > wide * 0.3 else 12          # below and to the left no line crosses the name
            side = 'text-anchor="end"' if aside < 0 else 'text-anchor="start"'
            drawn.append(f'<text class="name" x="{px + aside:.1f}" y="{py + 18:.1f}" {side}>'
                         f"{_text(one['model'])}</text>")
    keys = [("--s1", f"limit: {_number(gb_s)} GB/s of memory speed"), ("--s2", "forecast for a model")]
    if own:
        keys.append(("--s3", "measured in this run"))
    rows = [_row(_text(one["model"]), "yes" if one["fits"] else "no", f'{one["weights_gb"] + one["kv_gb"]:.1f} GB',
                 f'{one["limit_tok_s"]:g}', f'{one["forecast_tok_s"]:g}', _text(one.get("list", "")))
            for one in candidates]
    legend = "".join(f'<span><b style="background:var({color})"></b>{_text(name)}</span>' for color, name in keys)
    return (f'<section><h2>Which AI fits</h2><p class="soft">{found["fast_memory_free_gb"]:g} GB of fast memory '
            "were free. A hollow dot is a model that doesn't fit. Both axes are logarithmic, tokens per second go up."
            f'</p><div class="card"><div class="legend">{legend}</div>'
            f'<div class="chart"><svg viewBox="0 0 {wide} {high}" '
            'role="img" aria-label="Forecast of each model below the limit that the memory speed sets">'
            + "".join(drawn)
            + "</svg></div></div>"
            + _table(("Model", "Fits", "With its chat", "Limit, tokens/s", "Forecast, tokens/s", "List"), rows)
            + "</section>")


# ---- Pulse, and the end ----

def _pulse(report: dict) -> str:
    rows = report.get("pulse_diff")
    if rows is None:
        return ""
    told = [_row(_text(row["what"]), _text("nothing on record" if row["best_day"] is None else row["best_day"]),
                 _text("–" if row["now"] is None else row["now"]), "–" if row.get("z") is None else f"{row['z']:g}")
            for row in rows]
    return ('<section><h2>Against the best day</h2><p class="soft">z counts from ten starts on. Below -3.5, or below '
            "85% of the best day, the speed has drifted.</p>" + _table(("What", "Best day", "Now", "z"), told)
            + "</section>")


def _footer(report: dict) -> str:
    log = report["telemetry"]
    rows = [_row(_text(one["path"]), f"<code>{_text(one['sha256'])}</code>")
            for one in [*report["files"], {"path": log["file"], "sha256": log["sha256"]}]]
    return ("<footer><h2>SHA-256 of what this page was made from</h2>" + _table(("File", "SHA-256"), rows)
            + f'<p class="soft">KarOptimus {_text(report["run"]["app_version"])}, run {_text(report["run"]["id"])}. '
            "The hash of this page itself is in report.json. To judge everything again: karoptimus replay, followed by "
            "the name of the bundle.</p></footer>")


def render(report: dict, telemetry: list[dict], catalog: dict, help_codes: dict) -> bytes:
    """`report` is the report without this page, because no page can hold its own hash."""
    body = "\n".join(part for part in (
        _banner(report), _proof(report), _pulse(report), _roofline(report), _tests(report, catalog, help_codes),
        _telemetry(telemetry), _footer(report)) if part)
    page = (f'{_HEAD}<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>KarOptimus report'
            f"</title>\n<style>{STYLE}</style>\n</head>\n<body>\n<main>\n{body}\n</main>\n</body>\n</html>\n")
    data = page.encode("utf-8")
    if not is_safe(data):
        raise RuntimeError("the page would load something, and that's our own error")
    return data
