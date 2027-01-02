"""The packet: everything Karo may know about this machine, taken from one checked report, in at most 2,500 tokens.

It's a plain text made by plain rules. What matters most stands first, and if there's no more room, the end is cut off
and never the beginning.
"""

import re
import statistics
from collections.abc import Callable

from karoptimus.engine import overview, reference
from karoptimus.karo import diagrams
from karoptimus.registry.help import device_noun, for_device, form_factor
from karoptimus.registry.load import human_name
from karoptimus.runtime import karo as ground
from karoptimus.runtime.karo import verify_numbers

MOST_TOKENS = 2500
KEY_TESTS = ("AI-01", "VRAM-01", "VRAM-04", "SYS-01", "GPU-01", "CPU-04", "COOL-01", "PCIE-03", "SSD-01", "SSD-04",
             "RAM-04", "RAM-05", "AI-02", "AI-05", "PWR-01")
UNITS = {"ratio": "", "count": "", "bool": "", "text": "", "C": " °C", "pct": "%"}
MAY_AN_AI = {"allowed": "By this report an AI may be set up on this {device}.",
             "blocked": "By this report no AI should be set up on this {device} yet."}
SENSORS = (("temp_c", "°C"), ("power_w", "W"), ("clock_mhz", "MHz"))
_REFERENCE = re.compile(r"limit|rated|baseline|_ref$|forecast|needed|target")       # names of what nobody measured


def rough_tokens(text: str) -> int:
    """Without a tokenizer: rather too many than too few. Numbers and names split into many tokens."""
    return len(text.encode("utf-8")) // 2


def shown(metric: dict) -> str:
    value = metric["value"]
    if isinstance(value, bool):
        value = "yes" if value else "no"
    return f"{reference.words(metric['name'])} {value}{UNITS.get(metric['unit'], ' ' + metric['unit'])}"


def digest(telemetry: list[dict]) -> list[str]:
    """Heat, power and clock of each part: usual and highest."""
    seen: dict[tuple[str, str], list[float]] = {}
    for line in telemetry:
        if line["kind"] == "sample" and not line.get("planted"):
            for sensor, _ in SENSORS:
                value = line.get("values", {}).get(sensor)
                if isinstance(value, int | float) and not isinstance(value, bool):
                    seen.setdefault((line["device"], sensor), []).append(value)
    return [f"{device} {sensor}: usual {statistics.median(values):.0f} {unit}, highest {max(values):.0f} {unit}"
            for sensor, unit in SENSORS for (device, name), values in sorted(seen.items()) if name == sensor]


def _finding(test: dict, names: dict[str, str], help_codes: dict, steps: int) -> list[str]:
    told = "; ".join(shown(metric) for metric in test["metrics"][:6])
    entry = help_codes.get(test["code"], {"means": "", "next": []})
    return [f"{test['status']} {test['id']} ({names[test['id']]}): {told}",
            f"  Means: {entry['means']}", *[f"  Do: {step}" for step in entry["next"][:steps]]]


def packet(report: dict, telemetry: list[dict], catalog: dict, help_codes: dict,
           count: Callable[[str], int] = rough_tokens, most: int = MOST_TOKENS) -> str:
    kind = form_factor(report["machine"])
    names, help_codes = {test["id"]: human_name(test) for test in catalog["tests"]}, for_device(help_codes, kind)
    tests, machine, run = {test["id"]: test for test in report["tests"]}, report["machine"], report["run"]
    by_status = {status: [test for test in report["tests"] if test["status"] == status]
                 for status in ("FAIL", "NOTE", "OK", "NOT_CHECKED")}
    lines = [
        "HARDWARE REPORT",
        f"Verdict: {report['verdict']['line']}",
        f"For people: {overview.headline(report)[0]}",
        f"This device is a {device_noun(kind)}. Always call it that.",
        *([f"In plain words: {calm}"] if (calm := reference.banner(report)[1]) else []),
        f"AI setup: {report['verdict']['ai_setup']}. "
        f"{MAY_AN_AI[report['verdict']['ai_setup']].format(device=device_noun(kind))}",
        f"Exit code {run['exit_code']}. Level {run['level']}, "
        f"begun {run['started_utc']}.",
        "Tests: " + ", ".join(f"{len(found)} {status}" for status, found in by_status.items()) + ".",
        f"The detector caught its planted faults: {'yes, all four' if report['detector_proof']['verified'] else 'no'}.",
        f"Machine: {machine['cpu']}, {machine['ram_gb']} GB memory, "
        + (", ".join(f"{card['name']} with {card['vram_gb']} GB" for card in machine["gpus"]) or "no graphics card")
        + f", {machine['os']}."]
    findings = [*by_status["FAIL"], *by_status["NOTE"]]
    for test in findings:
        lines += _finding(test, names, help_codes, 3 if len(findings) <= 5 else 1)
    if not findings:
        lines.append("No test has a FAIL or a NOTE.")
    lines += [f"OK {name} ({names[name]}): " + "; ".join(shown(metric) for metric in tests[name]["metrics"][:6])
              for name in KEY_TESTS if name in tests and tests[name]["status"] == "OK"]
    # What is usual for exactly this hardware. Without these lines a model would guess, or call 97 °C alarming.
    lines += [f"Usual here. {name}: {value}. {usual}" for name, value, usual in reference.highlights(report, telemetry)
              if usual]
    lines += digest(telemetry)
    lines.append(diagrams.label(diagrams.stations(report, telemetry)))
    first = {test["id"]: speed for test in by_status["NOT_CHECKED"] if (speed := reference.first_speed(test))}
    lines += [f"Measured {name} ({names[name]}): {speed}. No earlier run to compare it with yet."
              for name, speed in first.items()]
    if missing := [test for test in by_status["NOT_CHECKED"] if test["id"] not in first]:
        meaning = catalog["reason_codes"]
        lines.append("Not checked: " + "; ".join(
            f"{test['id']} ({meaning.get(test['reason_code'], {}).get('meaning', test['reason_code'])})"
            for test in missing))
    rest = [test["id"] for test in by_status["OK"] if test["id"] not in KEY_TESTS]
    if rest:
        lines.append("Also OK: " + ", ".join(rest))
    while len(lines) > 1 and count("\n".join(lines)) > most:
        lines.pop()
    return "\n".join(lines)


def numbers(text: str) -> set[float]:
    return {ground.value_of(found[0]) for found in ground._NUMBER.finditer(text)}


def _allowed(report: dict, telemetry: list[dict], packet: str) -> dict[str, set[float]]:
    """Each number with its unit, and apart from them the limits and the usual ranges, which nobody measured here."""
    seen, usual = [], []
    for test in report["tests"]:
        for metric in test["metrics"]:
            (usual if _REFERENCE.search(metric["name"]) else seen).append(shown(metric))
            if metric["unit"] == "ratio" and isinstance(metric["value"], int | float):
                seen.append(f"{100 * metric['value']}%")
    for _, value, told in reference.highlights(report, telemetry):
        seen.append(value)
        usual.append(told)
        seen += re.findall(r"[\d.]+% of|[\d.]+ °C below", told)
    machine = report["machine"]
    seen += [*digest(telemetry), f"{machine['ram_gb']} GB", *(f"{card['vram_gb']} GB" for card in machine["gpus"])]
    known, told = ground.numbers_in("\n".join(seen)), ground.numbers_in("\n".join(usual), usual=True)
    known[""] |= numbers(packet) - told[""]
    return known | {name: values for name, values in told.items() if name}


def for_store(report: dict, telemetry: list[dict], catalog: dict, help_codes: dict, facts: list[str],
              count: Callable[[str], int] = rough_tokens, most: int = MOST_TOKENS) -> dict:
    """What the database keeps for Karo beside the measured values. `facts` as `chat.plain_facts` gives them."""
    told = packet(report, telemetry, catalog, help_codes, count, most)
    whole = packet(report, telemetry, catalog, help_codes, most=10 ** 6)
    return {"device": device_noun(form_factor(report["machine"])), "headline": overview.headline(report)[0],
            "setup": report["verdict"]["ai_setup"], "ram_gb": report["machine"]["ram_gb"], "facts": facts[1:],
            "usual": [f"{name}: {value}. Usual: {usual}" if usual else f"{name}: {value}"
                      for name, value, usual in reference.highlights(report, telemetry)],
            "packet": told, "numbers": {name: sorted(values) for name, values in
                                        _allowed(report, telemetry, "\n".join([whole, *facts])).items()}}


def of_text(text: str) -> ground.BoundContext:
    """For a text that is true as a whole, such as a lesson."""
    return ground.BoundContext(ground.LOCAL, (), "", "", (
        ground.Part("LOCAL_MACHINE", re.compile(r"(?!)"), text, ground.numbers_in(text)),))


def check_numbers(answer: str, known: "str | ground.BoundContext") -> tuple[list[float], list[float]]:
    """Which numbers of an answer stand in the report, also if they were rounded, and which don't. What a person typed
    into the question is no source."""
    bound = of_text(known) if isinstance(known, str) else known
    strange = verify_numbers(answer, bound)
    source = [number for values in bound.allowed_numbers.values() for number in values]
    def stands(number: float) -> bool:
        near = 0.5 * 10 ** -len(f"{number:g}".partition(".")[2]) + 1e-9
        return any(abs(other - number) <= near for other in source)
    told = numbers(re.sub(r"(?m)^\s*\d+[.)]\s", "", answer)) - set(strange)
    return sorted(filter(stands, told)), sorted(set(strange))
