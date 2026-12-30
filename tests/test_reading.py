"""One finding as one reading. Each value that a mark looks at has words, and no code ever reaches them."""

import re

import pytest

from karoptimus.engine import overview, reading
from karoptimus.engine.judge import LIMITED_SETS
from karoptimus.registry.help import installed_help
from karoptimus.registry.load import installed

TESTS = {test["id"]: test for test in installed()["tests"]}
LAPTOP = {"os": "Linux 7", "cpu": "Example", "gpus": [], "ram_gb": 64.0, "form_factor": "laptop"}
PHONE = {"os": "Android 16", "cpu": "Example", "gpus": [], "ram_gb": 16.0, "form_factor": "phone"}


def done(test_id: str, status: str = "OK", **values) -> dict:
    return {"id": test_id, "status": status, "coverage": "31 s", "seconds": 2.5, "plant": {
        "caught": True, "class": "READING"}, "metrics": [{"name": name, "value": value, "unit": {
            "read_gb_s": "GB/s", "free_gb": "GB", "charge_pct": "%"}.get(name, "")} for name, value in values.items()]}


def told(test_id: str, machine: dict = LAPTOP, **values) -> tuple[str, str]:
    found = reading.of_test(done(test_id, **values), TESTS[test_id], machine)
    return found.told, found.expected


def test_the_readings_that_people_meet_first():
    assert told("RAM-05", PHONE, free_gb=5.15, swap_in_mb_s=40, low_memory=False) == \
        ("5.2 GB free of 16 GB", "Expected: 1.5 GB or more")
    assert told("RAM-05", free_gb=30.0, swap_in_mb_s=12) == \
        ("30.0 GB free of 64 GB", "Moved over the drive meanwhile: 12 MB/s. Expected: none")
    assert told("PWR-01", PHONE, on_mains=False, power_saver=False, charge_pct=15) == \
        ("15% charged · Battery Saver off", "Expected: 20% or more, and Battery Saver off")
    assert told("PWR-01", on_mains=False, power_saver=False)[0] == "Running on battery"
    assert told("VRAM-01", headroom_gb=-0.4, free_gb=5.6, needed_gb=6.0) == \
        ("5.6 GB free on the card", "Expected: 6.0 GB or more for this AI")
    assert told("COOL-03", hw_brake=False, any_brake=True, margin_c=3)[0] == "Slowed itself down for a while"
    assert told("SSD-04", status="NOTE", read_gb_s=0.31, bus="sata") == ("310 MB/s read", "Expected: 400 MB/s or more")
    assert told("SSD-01", critical_warning=0, media_errors=3, status="FAIL") == \
        ("3 damaged spots", "Expected: none")
    assert told("CPU-04", clock_ratio=0.62, status="NOTE") == ("62% of full speed", "Expected: 100% or more")
    assert reading.of_test(done("GPU-01"), TESTS["GPU-01"], LAPTOP) is None, "without a value there's no card"


@pytest.mark.parametrize("test_id", TESTS)
def test_every_value_that_decides_has_words(test_id):
    """Each mark is hit once, with the value of its own border or just behind it."""
    test = TESTS[test_id]
    for name in ("marks", *LIMITED_SETS.values()):
        for mark in test.get(name, []):
            values = {}
            for one in mark["all"]:
                step = {"<": -0.01, ">": 0.01}.get(one["op"], 0)
                values[one["metric"]] = one["value"] if isinstance(one["value"], bool | str) else one["value"] + step
            if "NaN" in values.values():
                continue
            values = {key: "nvme" if key == "bus" else value for key, value in values.items()}
            found = reading.of_test(done(test_id, mark["status"], **values), test, LAPTOP)
            text = f"{found.told} {found.expected}"
            assert found.told and "_" not in text and not re.search(r"\b[A-Z]{3,5}-\d\d\b|ratio|True|False", text), text


def test_the_breakdown_names_the_mode_and_the_rule():
    faults = [{"caught": True}] * 4
    report = {"machine": PHONE, "detector_proof": {"faults": faults}, "verdict": {"line": "the strict line"}}
    lines = dict(reading.breakdown(report, done("RAM-05", free_gb=5.0, low_memory=False), TESTS["RAM-05"]))
    assert lines["Test"] == "RAM-05 · Memory" and lines["Mode"].startswith("RUN:LIMITED, because")
    assert lines["Rule"] == TESTS["RAM-05"]["threshold_text"] and lines["Verdict"] == "the strict line"
    assert lines["Planted fault"] == "READING, caught before this verdict" and lines["Detector"].startswith("4/4")
    full = dict(reading.breakdown(report | {"machine": LAPTOP}, done("RAM-05", swap_in_mb_s=0), TESTS["RAM-05"]))
    assert full["Mode"] == "RUN:FULL"


# ---- The headline ----

def report(*statuses: str, machine: dict = PHONE, **more) -> dict:
    worst = next((one for one in ("FAIL", "NOTE", "OK") if one in statuses), "NOT_CHECKED")
    return {"tests": [done("GPU-01", status) for status in statuses], "machine": machine,
            "verdict": {"status": worst, "line": "No FAIL", "ai_setup": more.pop("ai_setup", "allowed")},
            "run": {"exit_code": 0, "level": "L1_SMOKE"} | more, "detector_proof": {"faults": [{"caught": True}] * 4}}


def test_the_headline_in_the_words_of_people():
    assert overview.headline(report(*["OK"] * 14)) == (
        "Your phone is healthy and ready for offline AI.", "All 14 checks passed in 35s · 4/4 self-tests verified")
    assert overview.headline(report("OK", "NOTE", "NOTE", machine=LAPTOP)) == (
        "Your laptop is healthy, with 2 things worth knowing.",
        "3 checks, none failed, in 8s · 4/4 self-tests verified")
    assert overview.headline(report("OK", "NOTE"))[0] == "Your phone is healthy, with 1 thing worth knowing."
    assert overview.headline(report("OK", "FAIL")) == (
        "1 hardware issue needs attention before running AI.", "1 of 2 checks passed in 5s · 4/4 self-tests verified")
    assert overview.headline(report("FAIL", "FAIL"))[0] == "2 hardware issues need attention before running AI."


def test_no_advice_speaks_in_codes():
    """The words NOTE and FAIL belong to the report. A person reads what happened and what to do."""
    for entry in installed_help().values():
        for own in (entry, *(entry[kind] for kind in ("phone", "desktop") if kind in entry)):
            assert not re.search(r"\b(NOTE|FAIL|[A-Z]{3,5}-\d\d)\b", " ".join([own["means"], *own["next"]])), own


def test_a_report_that_is_too_old_to_name_its_device():
    old = report("OK", machine={"os": "Linux 6", "cpu": "Example", "gpus": []})
    assert overview.headline(old)[0].startswith("Your computer ")
    assert overview.headline(old, "laptop")[0].startswith("Your laptop ")


def test_the_headline_never_says_more_than_was_checked():
    assert overview.headline(report("OK", level="L2_PART"))[0] == "Everything in this check is healthy."
    assert "ready" not in overview.headline(report("OK", ai_setup="blocked"))[0]
    assert "can't tell" in overview.headline(report("NOT_CHECKED"))[0]
    assert overview.headline(report("OK", exit_code=3)) == ("No FAIL", "")
    unproven = report("OK")
    unproven["detector_proof"]["faults"][0] = {"caught": False}
    assert "self-tests" not in overview.headline(unproven)[1]
