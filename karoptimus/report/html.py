"""report.html: the whole report as one file for a person.

Pure: the same report, telemetry, catalog and help texts always give the same bytes, so a replay can draw the page
again and compare. The page loads nothing: no script, no font, no picture, no address. Its own rules forbid it too, in
the first line of its head.
"""

import math
import re
import statistics

from karoptimus.engine import glance, kinds, matcher, overview, reference
from karoptimus.karo import diagrams
from karoptimus.registry.help import for_device, form_factor
from karoptimus.registry.load import human_name, plain_what
from karoptimus.report import curves, mark, visuals
from karoptimus.runtimes import manager

CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src 'none'; script-src 'none';")
CSP_LINE = f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
_HEAD = f'<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n{CSP_LINE}\n'
_NEVER = re.compile(rb"//|url\(|@import|javascript:|<(script|iframe|object|embed|link|base|form|img|image|use|a)\b"
                    rb"|\son[a-z]+\s*=|\s(src|href|srcset|action)\s*=", re.IGNORECASE)
# Two texts in different boxes need a space between them in the source too. Otherwise a program that reads the page
# aloud, a search engine and the clipboard make one word of "Processor" and "6 OK".
_APART = re.compile(r"</(?:b|code|dd|div|dt|h[1-3]|i|li|p|span|summary|text|th|td|title|ul)>(?=[^\s,.:;)])|<br>(?=\S)"
                    r"|(?<=[^\s>])(?=<(?:span|ul)\b)")
READING_TOK_S = 11
WORDS = {"OK": ("✓", "good"), "NOTE": ("!", "warning"), "FAIL": ("✕", "critical"), "NOT_CHECKED": ("–", "muted")}
COLORS = {device: f"var(--s{place})" for place, device in enumerate(curves.DEVICES, 1)}
TONES = {"good": ("✓", "good"), "calm": ("✓", "good"), "warn": ("!", "warning"), "bad": ("✕", "critical")}
STYLE = """
:root{color-scheme:light dark;--page:#f5f5f7;--card:#ffffff;--raised:#f0f0f3;--ink:#1d1d1f;--soft:#63636a;
--line:#dcdce1;--s1:#0071e3;--s2:#f47230;--s3:#00a585;--s4:#c98a00;--good:#1fa84a;--warning:#e08600;
--critical:#d9342b;--muted:#9a9aa0;--good-ink:#17702f;--warning-ink:#875000;--critical-ink:#b3261e;
--good-wash:#e3f6e8;--warning-wash:#fdf0d8;--critical-wash:#fde7e5}
@media (prefers-color-scheme:dark){:root{--page:#000000;--card:#141416;--raised:#1c1c1e;--ink:#f5f5f7;--soft:#98989f;
--line:#2c2c2e;--s1:#2997ff;--s2:#ff8a4c;--s3:#00c49f;--s4:#e0a526;--good:#30d158;--warning:#ffd60a;
--critical:#ff453a;--muted:#6e6e73;--good-ink:#30d158;--warning-ink:#ffd60a;--critical-ink:#ff6961;
--good-wash:#0f2a17;--warning-wash:#2e2805;--critical-wash:#331411}}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:1040px;margin:0 auto;padding:40px 20px 72px}
h1{font-size:clamp(1.6rem,4.4vw,2.4rem);line-height:1.12;letter-spacing:-.02em;margin:18px 0 10px;text-wrap:balance}
h2{font-size:1.4rem;line-height:1.25;letter-spacing:-.01em;margin:52px 0 14px}
h3{font-size:1rem;margin:20px 0 4px}
p{margin:0 0 12px;max-width:80ch;text-wrap:pretty}
ul{margin:6px 0 0;padding-left:20px}
svg{display:block;width:100%;height:auto}
code{font:.86em ui-monospace,monospace;overflow-wrap:anywhere}
.soft{color:var(--soft)}
.small{font-size:.85rem}
p.small{margin:0 0 4px}
.id{display:inline-block;padding:0 7px;border:1px solid var(--line);border-radius:9px;color:var(--soft);
font:500 .75rem/1.5 ui-monospace,monospace;white-space:nowrap}
.card{background:var(--card);border-radius:20px;padding:24px}
.top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px 20px}
.brand{display:flex;align-items:center;gap:12px;margin:0;font-size:1.1rem;font-weight:600}
.brand svg{width:44px;height:44px}
.pill{display:inline-flex;align-items:center;gap:6px;margin:0;padding:4px 11px;border-radius:99px;font-size:.84rem;
font-weight:600;white-space:nowrap;background:var(--raised);color:var(--soft)}
.pill i{font-style:normal;font-size:.8em}
.pill.good{background:var(--good-wash);color:var(--good-ink)}
.pill.warning{background:var(--warning-wash);color:var(--warning-ink)}
.pill.critical{background:var(--critical-wash);color:var(--critical-ink)}
.word{font-size:.95rem;padding:7px 16px}
.rings{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:20px;margin:28px 0 0;padding:28px 12px;
list-style:none;text-align:center}
.rings svg{max-width:112px;margin:0 auto 10px}
.rings b,.rings span{display:block}
p.also{margin:16px 0 0}
.also .status{margin-right:14px}
.glances{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:16px}
.glance p{margin:0}
.glance .number{font-size:1.9rem;font-weight:700;line-height:1.2;letter-spacing:-.02em;margin:4px 0 10px}
.glance .said{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;margin:12px 0 0}
.fits{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:16px;margin:0 0 14px}
.fit{display:flex;flex-direction:column}
.fit p{margin:0}
.fit-head{display:flex;gap:14px;align-items:center;margin:0 0 16px}
.fit-head .glyph{width:52px;height:52px;flex:none}
.fit-head b,.fit-head span{display:block}
.fit-head b{font-size:1.1rem;line-height:1.3}
.fit .pace{font-size:1.5rem;font-weight:700;letter-spacing:-.01em;line-height:1.3}
.fit .pace.later{font-size:1.05rem;font-weight:500;line-height:1.9}
.fit .room{margin:12px 0 6px}
.fit .get{align-self:flex-start;margin:16px 0 0;background:var(--raised);color:var(--ink)}
.map{display:block;width:100%;max-width:820px;margin:0 auto}
.map.tall{display:none;max-width:340px}
details{background:var(--card);border-radius:16px;margin:0 0 10px}
summary{display:flex;flex-wrap:wrap;align-items:center;gap:4px 12px;cursor:pointer;padding:15px 20px;min-height:52px;
font-weight:600;list-style:none;border-radius:16px}
summary::-webkit-details-marker{display:none}
summary::after{content:"";width:8px;height:8px;margin-left:auto;border-right:2px solid var(--soft);
border-bottom:2px solid var(--soft);transform:rotate(45deg)}
details[open]>summary::after{transform:rotate(-135deg)}
summary:focus-visible{outline:2px solid var(--s1);outline-offset:2px}
summary .more{font-weight:400;color:var(--soft)}
.inside{padding:2px 20px 20px}
details details{background:var(--raised)}
.noted{margin:16px 0 0}
.noted details{margin:0 0 8px}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px 24px;margin:16px 0 0}
.facts dt{color:var(--soft);font-size:.85rem}
.facts dd{margin:0;font-weight:600;overflow-wrap:anywhere}
.metric{margin:0 0 6px}
.status{white-space:nowrap}
.status:not(.soft){font-weight:600}
.status i{display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;margin-right:4px;
font-style:normal;font-size:13px;line-height:1;color:#000000}
.good i{background:var(--good)}.warning i{background:var(--warning)}
.critical i{background:var(--critical)}.muted i{background:var(--line);color:var(--ink)}
.pill i{background:none}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:.93rem}
th,td{text-align:left;vertical-align:top;padding:10px 14px 10px 0;border-top:1px solid var(--line)}
th{color:var(--soft);font-weight:500;font-size:.85rem;border-top:0}
.tests td:first-child{min-width:190px}
.tests td:nth-child(3){min-width:200px}
.chart{overflow-x:auto}
.chart svg{min-width:680px}
.roof text{fill:var(--soft);font:12px system-ui,sans-serif}
.roof text.name{fill:var(--ink)}
.grid{stroke:var(--line);stroke-width:1}
.mark{stroke:var(--soft);stroke-width:1.5;stroke-dasharray:6 4}
.curve{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.dot{stroke:var(--card);stroke-width:2}
.legend{display:flex;flex-wrap:wrap;gap:4px 20px;margin:0 0 4px;font-size:.88rem;color:var(--soft)}
.legend b{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:7px;vertical-align:middle}
@media (max-width:560px){main{padding:24px 14px 56px}.map{display:none}.map.tall{display:block}
  .rings{gap:8px;padding:20px 6px}.rings svg{max-width:64px}.rings b{font-size:.85rem}.rings span{display:none}
  .card{padding:20px 18px}.rings.card{padding:20px 6px}.glances{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
  .glance.card{padding:16px 14px}.glance .number{font-size:1.5rem}
  .glance .pill{gap:5px;padding:4px 8px;font-size:.74rem;white-space:normal}
  .glance{overflow-wrap:break-word}}
@media print{body{background:#ffffff}details,.card{break-inside:avoid}}
"""


def is_safe(data: bytes) -> bool:
    """A page out of a stranger's bundle: does it keep the promise that it loads and starts nothing?"""
    return data.startswith(_HEAD.encode("utf-8")) and not _NEVER.search(data)


_text = visuals.words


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


def _drawer(name: str, told: str, inside: str, opened: bool = False) -> str:
    """One line that opens with a tap. `told` stands next to its name, so that nobody has to open it to know."""
    return (f"<details{' open' if opened else ''}><summary><b>{name}</b>"
            + (f'<span class="more">{told}</span>' if told else "") + f'</summary><div class="inside">{inside}</div>'
            "</details>")


# ---- Top ----

def _rings(report: dict) -> str:
    listed = "".join(f"<li>{visuals.ring(one, visuals.PAGE)}<b>{one.name}</b>"
                     f'<span class="soft small">{_text(one.told)}</span></li>'
                     for one in overview.shown(overview.rings(report)))
    also = "".join(_status(one.status, f"{one.name}: {_text(one.told)}") for one in overview.others(report))
    return (f'<ul class="rings card">{listed}</ul>'
            + (f'<p class="soft small also">Also checked: {also}</p>' if also else ""))


def _noted(report: dict, catalog: dict, help_codes: dict) -> str:
    """Each FAIL and each NOTE is one line. A tap on it tells what was measured, what it means and what to do."""
    listed, machine = {test["id"]: test for test in catalog["tests"]}, reference.of_report(report)
    usual, rows = overview.only_the_usual_heat(report), []
    for done in sorted((test for test in report["tests"] if test["status"] in ("FAIL", "NOTE")),
                       key=lambda test: test["status"]):
        test = listed.get(done["id"])
        if test is None:
            continue
        entry = help_codes.get(test["help_code"], {"means": "", "next": []})
        word = "Needs attention" if done["status"] == "FAIL" else "Normal at full load" if usual else "Worth knowing"
        inside = (f"<p>{_text(entry['means'])}</p><h3>What to do</h3><ul>"
                  + "".join(f"<li>{_text(step)}</li>" for step in entry["next"]) + "</ul>"
                  + f'<h3>Measured</h3>{_metrics(test, done, machine)}')
        rows.append(_drawer(_text(human_name(test)), f'<span class="pill {WORDS[done["status"]][1]}">{word}</span>',
                            inside))
    return f'<div class="noted">{"".join(rows)}</div>' if rows else ""


def _banner(report: dict, catalog: dict, help_codes: dict) -> str:
    """What a person sees first: a word, a sentence, four rings, and one line for each finding. The strict verdict
    with how much and how long stands below the sentence, in its own words."""
    headline, _ = reference.banner(report)
    large, looks = overview.word(report)
    sign, kind = WORDS[looks]
    top = report["verdict"]
    return (f'<header><div class="top"><p class="brand">{mark.tile()}<span>KarOptimus</span></p>'
            f'<p class="pill word {kind}"><i aria-hidden="true">{sign}</i><b>{large}</b></p></div>'
            f'<h1>{_text(headline)}</h1><p class="soft">{_status(top["status"])} {_text(top["line"])}</p>'
            + _rings(report) + _noted(report, catalog, help_codes) + "</header>")


def _glances(report: dict, telemetry: list[dict]) -> str:
    """How much, where on its bar, one word, and what is usual. Nothing to read."""
    cards = []
    for one in glance.of_report(report, telemetry):
        sign, kind = TONES[one.tone] if one.verdict_pill != glance.MEASURED else ("", "")
        sign = f'<i aria-hidden="true">{sign}</i>' if sign else ""
        cards.append(f'<article class="card glance"><p class="soft small">{_text(one.label)}</p>'
                     f'<p class="number">{_text(one.actual_text)}</p>{visuals.bar(one, visuals.PAGE)}'
                     f'<div class="said"><span class="pill {kind}">{sign}{_text(one.verdict_pill)}</span>'
                     f'<span class="soft small">{_text(one.expected_text)}</span></div></article>')
    return f'<section><h2>At a glance</h2><div class="glances">{"".join(cards)}</div></section>' if cards else ""


# ---- The proof ----

def _machine(report: dict) -> str:
    top, run, machine = report["verdict"], report["run"], report["machine"]
    cards = ", ".join(f"{card['name']} ({card['vram_gb']:g} GB)" for card in machine["gpus"]) or "none"
    begun = run["started_utc"][:16].replace("T", " ") + " UTC"
    facts = [("AI setup", top["ai_setup"]), ("Level", run["level"]), ("Begun", begun),
             ("Exit code", run["exit_code"]), ("Processor", machine["cpu"]), ("Memory", f"{machine['ram_gb']:g} GB"),
             ("Graphics", cards), ("System", machine["os"])]
    listed = "".join(f"<div><dt>{name}</dt><dd>{_text(value)}</dd></div>" for name, value in facts)
    return _drawer("This machine and this run", "", f'<dl class="facts">{listed}</dl>')


def _proof(report: dict) -> str:
    proof = report["detector_proof"]
    caught = sum(fault["caught"] for fault in proof["faults"])
    rows = [_row(_text(fault["class"]), _text(fault["injected_into"]), "simulated" if fault["simulated"] else "real",
                 _status("OK", "caught") if fault["caught"] else _status("FAIL", "missed"),
                 f'{fault["ms_to_detect"]:.3f} ms' if fault.get("ms_to_detect") is not None else "–")
            for fault in proof["faults"]]
    said = ("Before the first test, one fault of each kind was planted. A detector that sleeps can't call a machine "
            "good.")
    return _drawer("Detector proof", f"{caught} of {len(proof['faults'])} caught", f'<p class="soft">{said}</p>'
                   + _table(("Kind of fault", "Planted into", "How", "Result", "Time"), rows))


# ---- The 71 tests ----

def _value(metric: dict) -> str:
    unit = metric["unit"]
    unit = "" if unit in ("ratio", "count", "bool", "text") else " °C" if unit == "C" else f" {unit}"
    value = metric["value"]
    shown = ("yes" if value else "no") if isinstance(value, bool) else "–" if value is None else value
    return f"{_text(reference.words(metric['name']))} <b>{_text(shown)}{_text(unit)}</b>"


def _metrics(test: dict, done: dict, machine: dict) -> str:
    """Values with an expected range get a line of their own, with the range below. The others follow in one line."""
    usual = reference.of_test(machine, done, test)
    told = [f'<div class="metric">{_value(metric)}<br><span class="soft small">{_text(usual[metric["name"]])}</span>'
            "</div>" for metric in done["metrics"] if metric["name"] in usual]
    rest = ", ".join(_value(metric) for metric in done["metrics"] if metric["name"] not in usual)
    return "".join(told) + rest


def _test(test: dict, done: dict | None, help_codes: dict, reasons: dict, machine: dict) -> str:
    name = (f'<b>{_text(human_name(test))}</b> <span class="id">{_text(test["id"])}</span><br>'
            f'<span class="soft small">{_text(plain_what(test))}</span>')
    entry = help_codes.get(test["help_code"], {"means": "", "next": []})
    if done is None:
        return _row(name, '<span class="soft status">not in this run</span>', "", "")
    told = [_metrics(test, done, machine)]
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
    elif reason in help_codes:      # no verdict, but a person can change that
        entry = help_codes[reason]
        advice += (f"<br>{_text(entry['means'])}<ul>" + "".join(f"<li>{_text(step)}</li>" for step in entry["next"])
                   + "</ul>")
    else:
        advice += f'<br><span class="soft">If it fails: {_text(entry["means"])}</span>'
    return _row(name, _status(done["status"]), "<br>".join(part for part in told if part), advice)


def _tests(report: dict, catalog: dict, help_codes: dict) -> str:
    done, parts, machine = {test["id"]: test for test in report["tests"]}, {}, reference.of_report(report)
    for test in catalog["tests"]:
        parts.setdefault(test["part"], []).append(test)
    blocks = []
    for part, tests in parts.items():
        results = [done[test["id"]]["status"] for test in tests if test["id"] in done]
        counts = [f"{results.count(status)} {status.replace('_', ' ')}" for status in WORDS if status in results]
        rows = [_test(test, done.get(test["id"]), help_codes, catalog["reason_codes"], machine) for test in tests]
        blocks.append(_drawer(_text(part), ", ".join(counts) or "not in this run",
                              f'<div class="tests">{_table(("Test", "Status", "Measured", "Help"), rows)}</div>',
                              bool({"FAIL", "NOTE"} & set(results))))
    return _drawer(f"All {len(catalog['tests'])} tests in {len(parts)} parts", f"{len(done)} were part of this run",
                   "".join(blocks))


# ---- Telemetry ----

def _telemetry(telemetry: list[dict], machine: dict) -> str:
    end, drawn, rows = curves.length(telemetry), [], []
    for sensor, title, unit in curves.CHARTS:
        found = curves.series(telemetry, sensor)
        if not found:
            continue
        keys, usual = [], []
        for device, points in found.items():
            values, name = [value for _, value in points], _text(reference.DEVICES.get(device, device))
            keys.append(f'<span><b style="background:{COLORS.get(device, "var(--soft)")}"></b>{name}, highest '
                        f"{_number(max(values))} {unit}</span>")
            usual.append(reference.describe_peak(machine, device, sensor, max(values)))
            rows.append(_row(title, name, *(f"{_number(value)} {unit}" for value in (
                min(values), statistics.median(values), max(values))), str(len(values))))
        ranges = "".join(f'<p class="soft small">{_text(line)}</p>' for line in usual if line)
        drawn.append(f'<h3>{title} in {unit}</h3><div class="legend">{"".join(keys)}</div>{ranges}<div class="chart">'
                     f"{curves.chart(found, title, unit, end, visuals.PAGE, COLORS)}</div>")
    if not drawn:
        return _drawer("Telemetry", "no sensor told a value", '<p class="soft">There is nothing to draw.</p>')
    return _drawer("Telemetry", f"heat, power and clock over {end:,.0f} s", "".join(drawn) + _drawer(
        "The same as a table", "", _table(("What", "Part", "Lowest", "Usual", "Highest", "Values"), rows)))


# ---- Which AI fits ----

def _measured(report: dict) -> dict:
    return {metric["name"]: metric["value"] for test in report["tests"] if test["id"] == "AI-01"
            for metric in test["metrics"]}


def _without_speed(found: dict) -> str:
    """No model ran on this machine yet, so there is nothing to draw. The limit is arithmetic and may be told."""
    rows = [_row(_text(one["model"]), "yes" if one["fits"] else "no", f'{one["weights_gb"] + one["kv_gb"]:.1f} GB',
                 f'{one["limit_tok_s"]:g}', _text(matcher.speed(one)), _text(one.get("list", "")))
            for one in found["candidates"]]
    return (f'<p class="soft">{found["fast_memory_free_gb"]:g} GB of fast memory '
            f'were free, read at {_number(found["bandwidth_gb_s"])} GB/s. The limit is what this memory allows. No '
            "processor gets that far, and how far this one gets is known after the first run.</p>"
            + _table(("Model", "Fits", "With its chat", "Limit, tokens/s", "Speed", "List"), rows))


def _place(machine: dict) -> tuple[str, str]:
    """The system and the kind of processor of a report, in the words of runtimes/manager.py."""
    told, chip = machine["os"].lower(), machine["cpu"].lower()
    name = next((name for name in ("android", "windows", "macos") if name in told), "linux")
    return name, "x86_64" if re.search(r"intel|amd|ryzen|xeon|epyc|core\(|x86", chip) else "arm64"


def _fit(kind: kinds.Kind, one: dict, free_gb: float) -> str:
    """The same card as in the window. The page starts nothing, so its pill says where the button is."""
    known = one.get("forecast_tok_s") is not None
    pace = f"~{one['forecast_tok_s']:.0f} tok/s" if known else "Speed after first use"
    needs = kinds.needs_gb(one)
    return (f'<article class="card fit"><div class="fit-head">{visuals.glyph(kind.key, kind.accents)}<div>'
            f'<b>{_text(kinds.name(one))}</b><span class="soft small">{_text(kinds.BEST_FOR[kind.key])}</span></div>'
            f'</div><p class="pace{"" if known else " later"}">{_text(pace)}</p><div class="room">'
            f"{visuals.room(needs / free_gb if free_gb else 1, visuals.PAGE)}</div>"
            f'<p class="soft small">{needs:.1f} of {free_gb:.1f} GB free memory · {_text(one["license"])}</p>'
            '<p class="pill get">Get in KarOptimus app</p></article>')


def _ai(report: dict) -> str:
    """A card for each kind of AI that fits and that the app runs by itself."""
    found, offers = report.get("match"), kinds.offers(report.get("match"))
    if not offers:
        return ""
    where, cards, others = _place(report["machine"]), [], []
    for offer in offers:
        best = next((one for one in offer.models if manager.openable(one, *where)), None)
        if best:
            cards.append(_fit(offer.kind, best, found["fast_memory_free_gb"]))
        elif not offer.models:
            others.append(f"{offer.kind.title}: {kinds.nothing(offer, found)}")
    lead = f'<p class="soft">{_text(kinds.FREEDOM)}</p>' if kinds.passed(report) else ""
    return (f'<section><h2>Ready for this machine</h2>{lead}<div class="fits">{"".join(cards)}</div>'
            + "".join(f'<p class="soft small">{_text(line)}</p>' for line in others) + "</section>")


def _models(report: dict) -> str:
    """The limit of the memory, the whole list, and the models that other programs run."""
    found = report.get("match")
    if not found or not found["candidates"]:
        return ""
    others = [_row(_text(kinds.name(one)), _text(kinds.BY_KEY[one["kind"]].title), "yes" if one["fits"] else "no",
                   f"{one['needs_gb']:.1f} GB", _text(one["engine"]), _text(one["license"]),
                   _text(kinds.makers_pace(one) or "–")) for one in found.get("companions", ())]
    more = "" if not others else ("<h3>Images, sound, clips and search</h3>" + _table(
        ("Model", "For", "Fits", "Needs", "Engine", "License", "What its makers measured"), others))
    fitting = sum(one["fits"] for one in found["candidates"])
    return _drawer("Which AI fits, and what sets its speed", f"{fitting} of {len(found['candidates'])} language models "
                   "fit", _roofline(report) + more)


def _map(report: dict, telemetry: list[dict]) -> str:
    """Karo's drawing of this machine, once for wide places and once for phones. The style shows one of them."""
    found = diagrams.stations(report, telemetry)
    if not any(one.lines for one in found):
        return ""
    return ('<section><h2>System Map</h2><div class="card">'
            f"{diagrams.svg(found, visuals.PAGE)}{diagrams.svg(found, visuals.PAGE, tall=True)}</div></section>")


def _roofline(report: dict) -> str:
    found = report["match"]
    if any(one["forecast_tok_s"] is None for one in found["candidates"]):
        return _without_speed(found)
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
    return (f'<p class="soft">{found["fast_memory_free_gb"]:g} GB of fast memory '
            "were free. A hollow dot is a model that doesn't fit. Both axes are logarithmic, tokens per second go up."
            f'</p><div class="legend">{legend}</div>'
            f'<div class="chart"><svg class="roof" viewBox="0 0 {wide} {high}" '
            'role="img" aria-label="Forecast of each model below the limit that the memory speed sets">'
            + "".join(drawn)
            + "</svg></div>"
            + _table(("Model", "Fits", "With its chat", "Limit, tokens/s", "Forecast, tokens/s", "List"), rows))


# ---- Pulse, and the end ----

def _pulse(report: dict) -> str:
    rows = report.get("pulse_diff")
    if rows is None:
        return ""
    told = [_row(_text(row["what"]), _text("nothing on record" if row["best_day"] is None else row["best_day"]),
                 _text("–" if row["now"] is None else row["now"]), "–" if row.get("z") is None else f"{row['z']:g}")
            for row in rows]
    said = "z counts from ten starts on. Below -3.5, or below 85% of the best day, the speed has drifted."
    return _drawer("Against the best day", "", f'<p class="soft">{said}</p>'
                   + _table(("What", "Best day", "Now", "z"), told))


def _footer(report: dict) -> str:
    log = report["telemetry"]
    rows = [_row(_text(one["path"]), f"<code>{_text(one['sha256'])}</code>")
            for one in [*report["files"], {"path": log["file"], "sha256": log["sha256"]}]]
    return ("<footer>" + _drawer("SHA-256 of what this page was made from", "", _table(("File", "SHA-256"), rows))
            + f'<p class="soft small">KarOptimus {_text(report["run"]["app_version"])}, run '
            f'{_text(report["run"]["id"])}. '
            "The hash of this page itself is in report.json. To judge everything again: karoptimus replay, followed by "
            "the name of the bundle.</p></footer>")


def render(report: dict, telemetry: list[dict], catalog: dict, help_codes: dict) -> bytes:
    """`report` is the report without this page, because no page can hold its own hash."""
    help_codes = for_device(help_codes, form_factor(report["machine"]))
    proof = [_machine(report), _proof(report), _pulse(report), _telemetry(telemetry, reference.of_report(report)),
             _tests(report, catalog, help_codes), _models(report)]
    body = "\n".join(part for part in (
        _banner(report, catalog, help_codes), _glances(report, telemetry), _ai(report), _map(report, telemetry),
        f"<section><h2>Engineering proof</h2>{''.join(proof)}</section>", _footer(report)) if part)
    body = _APART.sub(lambda found: f"{found[0]} ", body)
    page = (f'{_HEAD}<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>KarOptimus report'
            f"</title>\n<style>{STYLE}</style>\n</head>\n<body>\n<main>\n{body}\n</main>\n</body>\n</html>\n")
    data = page.encode("utf-8")
    if not is_safe(data):
        raise RuntimeError("the page would load something, and that's our own error")
    return data
