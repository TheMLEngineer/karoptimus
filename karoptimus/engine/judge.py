"""The judge: catalog, measurement lines and events go in, the verdict comes out.

A pure function. No clock, no files, no randomness, no question about the platform. The same input gives
the same verdict on every machine, and that is what makes a replay possible.
"""

import math
import operator

OPERATORS = {"==": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le,
             ">": operator.gt, ">=": operator.ge}
RANK = {"NOT_CHECKED": 0, "OK": 1, "NOTE": 2, "FAIL": 3}
NOT_FINITE = ("NaN", "Infinity", "-Infinity")
LIMITED_SETS = {None: "limited_marks", "baseline": "baseline_marks", "first_day": "first_day_marks"}


def kind(value: object) -> str | None:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int | float) or value in NOT_FINITE:
        return "number"
    return "text" if isinstance(value, str) else None


def usable(value: object, wanted: object) -> bool:
    """Present, of the kind the mark expects, and finite. Anything else can't support an OK."""
    if value in NOT_FINITE or (isinstance(value, float) and not math.isfinite(value)):
        return False
    return kind(value) is not None and kind(value) == kind(wanted)


def holds(condition: dict, metrics: dict) -> bool:
    value, wanted = metrics.get(condition["metric"]), condition["value"]
    if kind(value) != kind(wanted):
        return False
    if wanted == "NaN":
        return value == "NaN"
    if value in NOT_FINITE:
        value = float(value)
    return value == value and OPERATORS[condition["op"]](value, wanted)


def set_for(test: dict, line: dict) -> str:
    """The full marks, unless the line declares RUN:LIMITED, says in words what was missing, and has marks for that.
    `limited_without` names a value. A line that has it after all is judged in full."""
    name = LIMITED_SETS[line.get("reference")]
    if line.get("mode") != "RUN:LIMITED" or not line.get("limited", "").strip() or name not in test:
        return "marks"
    known = {metric["name"] for metric in line["metrics"] if usable(metric["value"], 0)}
    return "marks" if name == "limited_marks" and test.get("limited_without") in known else name


def expected(test: dict, chosen: str) -> str:
    """What the plant has to reach. Less evidence may allow less."""
    return test["plant"].get("limited_expect" if chosen == "limited_marks" else "expect", test["plant"]["expect"])


# ---- The core. Everything that decides is between here and the next line of dashes. ----

def judge_line(marks: list, line: dict) -> tuple[str, str | None]:
    """One line against its marks: FAIL first, then NOTE. OK only if nothing it needs is missing."""
    metrics = {metric["name"]: metric["value"] for metric in line["metrics"]}
    for status in ("FAIL", "NOTE"):
        for mark in marks:
            if mark["status"] == status and all(holds(condition, metrics) for condition in mark["all"]):
                return status, None
    needed = [condition for mark in marks for condition in mark["all"]]
    if all(usable(metrics.get(condition["metric"]), condition["value"]) for condition in needed):
        return "OK", None
    return "NOT_CHECKED", "NO_SENSOR"


def is_caught(marks: list, expect: str, line: dict | None) -> bool:
    """A plant is caught when its line reaches at least the expected status. No line, no catch."""
    return line is not None and RANK[judge_line(marks, line)[0]] >= RANK[expect]


def judge_test(test: dict, confirmed: int, plant: dict | None, real: dict | None, stopped: bool):
    if real is None:
        return "NOT_CHECKED", "WATCHDOG_ABORT" if stopped else "NO_SENSOR"
    if "reason_code" in real:
        return "NOT_CHECKED", real["reason_code"]
    marks = test[chosen := set_for(test, real)]     # the plant must be caught in the mode that judges the real value
    if not is_caught(test["plant"].get("marks", marks), expected(test, chosen), plant):
        return "NOT_CHECKED", "PLANT_MISSED"
    status, reason = judge_line(marks, real)
    if judge_line([mark for mark in test["marks"] if mark["status"] == "FAIL"], real)[0] == "FAIL":
        status, reason = "FAIL", None    # less evidence never hides a hard fault that was seen
    if confirmed < test["needs_machines"]:
        if "unconfirmed" in test:
            return "NOT_CHECKED", reason or test["unconfirmed"]
        status = "NOTE" if status == "FAIL" else status
    return status, reason


def judge(catalog: dict, lines: list[dict], events: list[dict]) -> dict:
    detector, plants, reals = sort_lines(catalog, lines)
    stopped = was_stopped(lines, events)
    proof = [{"class": fault["class"],
              "caught": is_caught(fault["marks"], fault["expect"], detector.get(fault["class"]))}
             for fault in catalog["detector"]]
    results = []
    for test in catalog["tests"]:
        test_id = test["id"]
        if test_id in plants or test_id in reals:
            status, reason = judge_test(test, catalog["confirmed_machines"].get(test_id, 0),
                                        plants.get(test_id), reals.get(test_id), stopped)
            results.append({"id": test_id, "status": status, "reason_code": reason,
                            "blocks_ai": test["blocks_ai"], "code": test["help_code"]})
    verified = all(fault["caught"] for fault in proof)
    return {"detector_proof": proof, "tests": results,
            "verdict": summarize(catalog, results, reals, verified, stopped)}


def summarize(catalog: dict, results: list, reals: dict, verified: bool, stopped: bool) -> dict:
    judged = [result for result in results if result["status"] != "NOT_CHECKED"]
    worst = max((result["status"] for result in judged), key=RANK.get, default="NOT_CHECKED")
    status = worst if verified else "NOT_CHECKED"
    suspects = {test["id"]: test["suspect"] for test in catalog["tests"]}
    evidence = [result["id"] for result in judged if result["status"] == status and status != "OK"]
    suspect = suspects[evidence[0]] if evidence else None
    fatal = any(result["status"] == "FAIL" and result["blocks_ai"] for result in judged)
    allowed = verified and not stopped and bool(judged) and not fatal
    return {"line": top_line(catalog["lines"], status, verified, stopped, judged, evidence, reals),
            "status": status, "ai_setup": "allowed" if allowed else "blocked", "suspect": suspect,
            "evidence": [test_id for test_id in evidence if suspects[test_id] == suspect]}


# ---- End of the core. Below: sorting the input and choosing the sentence. ----

def sort_lines(catalog: dict, lines: list[dict]) -> tuple[dict, dict, dict]:
    """Splits the lines by phase. Two answers to one question are an error, not a choice."""
    classes = {test["id"]: test["plant"]["fault_class"] for test in catalog["tests"]}
    phases = {"detector": {}, "plant": {}, "real": {}}
    for line in lines:
        phase, test_id = phases[line["phase"]], line["test_id"]
        key = line["fault_class"] if line["phase"] == "detector" else test_id
        names = [metric["name"] for metric in line["metrics"]]
        if line["phase"] != "detector" and test_id not in classes:
            raise ValueError(f"{test_id} is not in the catalog")
        if line["phase"] == "plant" and line["fault_class"] != classes[test_id]:
            raise ValueError(f"{test_id}: the plant has the wrong fault class")
        if key in phase:
            raise ValueError(f"{key}: two {line['phase']} lines in one run")
        if len(set(names)) != len(names):
            raise ValueError(f"{key}: the same metric twice in one line")
        phase[key] = line
    return phases["detector"], phases["plant"], phases["real"]


def was_stopped(lines: list[dict], events: list[dict]) -> bool:
    """A stop by the watchdog counts, a planted one doesn't."""
    return (any(event.get("event") == "WATCHDOG_ABORT" and not event.get("planted") for event in events)
            or any(line.get("reason_code") == "WATCHDOG_ABORT" for line in lines))


def top_line(sentences: dict, status: str, verified: bool, stopped: bool,
             judged: list, evidence: list, reals: dict) -> str:
    if not verified:
        name = "detector_missed"
    elif status == "FAIL":
        name = "FAIL"
    elif stopped:
        name = "stopped"
    else:
        name = "nothing" if status == "NOT_CHECKED" else status
    seconds = math.fsum(reals[result["id"]].get("seconds", 0) for result in judged)
    line = sentences[name]
    # Plain replacement on purpose: str.format would let a stranger's catalog run lookups or fill the memory.
    for word, value in {"{count}": len(evidence), "{have}": "has" if len(evidence) == 1 else "have",
                        "{judged}": len(judged), "{tests}": "test" if len(judged) == 1 else "tests",
                        "{were}": "was" if len(judged) == 1 else "were", "{seconds}": f"{seconds:.0f}",
                        "{id}": evidence[0] if evidence else ""}.items():
        line = line.replace(word, str(value))
    if any(real.get("simulated") or "SYNTHETIC" in real.get("adapter", "") for real in reals.values()):
        line = sentences["synthetic_prefix"] + line
    if len(line) > 120:
        raise ValueError("the line on top is longer than 120 characters")
    return line


def exit_code(verdict: dict, lines: list[dict], events: list[dict], strict: bool = False) -> int:
    """0 no FAIL, 1 a FAIL, 2 detector not verified, 3 stopped by the watchdog. Own errors (4) are the caller's."""
    if was_stopped(lines, events):
        return 3
    if not all(fault["caught"] for fault in verdict["detector_proof"]):
        return 2
    statuses = {result["status"] for result in verdict["tests"]}
    return 1 if "FAIL" in statuses or (strict and "NOTE" in statuses) else 0
