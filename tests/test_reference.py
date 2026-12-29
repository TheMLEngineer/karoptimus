"""What is usual for which hardware: known chips exactly, unknown ones honestly, and a verdict in calm words."""

import copy
import re
import socket

import pytest

from karoptimus.engine import bundle, reference
from karoptimus.engine.reference import banner, describe_metric, describe_peak, describe_sensor, highlights
from karoptimus.registry.load import CatalogError, installed

LAPTOP = {"cpu": "Intel(R) Core(TM) i9-14900HX", "gpus": [{"name": "NVIDIA GeForce RTX 4090 Laptop GPU"}]}
STRANGER = {"cpu": "Imaginary Chip 9000", "gpus": [{"name": "Imaginary Card XT"}]}
CALM = ("Nothing is broken. Your processor briefly hit its built-in laptop heat limit under peak load while still "
        "running at full speed.")


# ---- Chips on the list ----

def test_the_first_real_report_in_words():
    assert describe_peak(LAPTOP, "cpu", "temp_c", 97) == \
        "Normal peak load for Intel HX laptop: 80–97 °C · limit 100 °C"
    assert describe_peak(LAPTOP, "gpu0", "temp_c", 74) == \
        "Ideal under load for RTX 4090 Laptop: 65–82 °C · limit 87 °C"
    assert describe_metric(LAPTOP, "VRAM-04", "measured_gb_s", 517.2, known={"rated_gb_s": 576.0}) == \
        "Expected for RTX 4090 Laptop: 460–540 GB/s (89.8% of 576 GB/s rated)"
    assert describe_sensor(LAPTOP, "cpu", "temp_c", 94) == "normal peak ≤ 97 °C"
    assert describe_sensor(LAPTOP, "gpu0", "temp_c", 72) == "ideal ≤ 82 °C"
    assert describe_peak(LAPTOP, "ssd0", "temp_c", 48.9) == "Normal drive range: 30–65 °C"


@pytest.mark.parametrize("name, limit, kind", [
    ("Intel(R) Core(TM) i9-14900HX", 100, "laptop"), ("13th Gen Intel(R) Core(TM) i7-13700H", 100, "laptop"),
    ("12th Gen Intel(R) Core(TM) i7-1260P", 100, "laptop"), ("13th Gen Intel(R) Core(TM) i7-1355U", None, "laptop"),
    ("Intel(R) Core(TM) i9-14900K", 100, "desktop"), ("13th Gen Intel(R) Core(TM) i5-13400F", 100, "desktop"),
    ("Intel(R) Core(TM) Ultra 9 275HX", 105, "laptop"), ("Intel(R) Core(TM) Ultra 7 155H", 110, "laptop"),
    ("Intel(R) Core(TM) Ultra 7 258V", 100, "laptop"), ("Intel(R) Core(TM) Ultra 9 285K", 105, "desktop"),
    ("AMD Ryzen 9 7945HX with Radeon Graphics", 100, "laptop"), ("AMD Ryzen 9 7945HX3D", 89, "laptop"),
    ("AMD Ryzen 7 7840HS w/ Radeon 780M Graphics", 100, "laptop"),
    ("AMD Ryzen 7 5800H with Radeon Graphics", 105, "laptop"),
    ("AMD Ryzen 7 5825U with Radeon Graphics", 95, "laptop"), ("AMD Ryzen 7 7735HS with Radeon Graphics", 95, "laptop"),
    ("AMD Ryzen AI 9 HX 370 w/ Radeon 890M", 100, "laptop"), ("AMD Ryzen 7 7800X3D 8-Core Processor", 89, "desktop"),
    ("AMD Ryzen 7 9800X3D 8-Core Processor", 95, "desktop"), ("AMD Ryzen 9 9950X 16-Core Processor", 95, "desktop"),
    ("AMD Ryzen 9 5950X 16-Core Processor", 90, "desktop"), ("AMD Ryzen 5 5600X 6-Core Processor", 95, "desktop"),
    ("AMD Ryzen 7 8700G w/ Radeon 780M Graphics", 95, "desktop"), ("Apple M3 Max", None, None)])
def test_processors_have_the_limit_of_their_maker(name, limit, kind):
    found = reference.cpu({"cpu": name})
    assert (found.get("limit_c"), found["kind"]) == (limit, kind) and found["name"]


@pytest.mark.parametrize("name, rated, limit", [
    ("NVIDIA GeForce RTX 5090 Laptop GPU", 896, None), ("NVIDIA GeForce RTX 5090", 1792, 90),
    ("NVIDIA GeForce RTX 5070 Ti", 896, 88), ("NVIDIA GeForce RTX 5070 Ti Laptop GPU", 672, None),
    ("NVIDIA GeForce RTX 4090", 1008, 90), ("NVIDIA GeForce RTX 4070 SUPER", None, 90),
    ("NVIDIA GeForce RTX 3090", 936.2, 93), ("NVIDIA GeForce RTX 3080 Laptop GPU", None, None),
    ("NVIDIA GeForce RTX 3080", None, 93), ("AMD Radeon RX 9070 XT", 640, None), ("AMD Radeon RX 7900 XTX", 960, None),
    ("AMD Radeon RX 6800 XT", 512, None), ("Apple M4 Pro", 273, None), ("Apple M4 Max", None, None)])
def test_cards_have_the_numbers_of_their_maker(name, rated, limit):
    found = reference.gpu({"gpus": [{"name": name}]})
    assert (found.get("rated_gb_s"), found.get("limit_c")) == (rated, limit) and found["name"]


def test_the_list_agrees_with_the_one_that_judges():
    from karoptimus.adapters.shared.probes.graphics import RATED_GB_S
    for name, rated in RATED_GB_S.items():
        assert reference.gpu({"gpus": [{"name": name}]}).get("rated_gb_s") == rated, name


def test_no_number_without_a_source():
    text = _file()
    reference.read_profiles(text)
    for old, new in ((b", source: intel}", b"}"), (b"source: amd}", b"source: hearsay}"),
                     (b"kind: laptop, limit_c: 105", b"kind: null, limit_c: 105"), (b"rated_gb_s: 896", b"rated: 896")):
        assert old in text
        with pytest.raises(CatalogError):
            reference.read_profiles(text.replace(old, new, 1))


def _file() -> bytes:
    from importlib.resources import files
    return files("karoptimus.registry").joinpath("hardware_profiles.yaml").read_bytes()


# ---- Chips that nobody has listed ----

def test_an_unknown_chip_gets_no_invented_number():
    for device, value in (("cpu", 91), ("gpu0", 80)):
        assert describe_peak(STRANGER, device, "temp_c", value) == ""
        assert describe_sensor(STRANGER, device, "temp_c", value) == ""
    assert describe_sensor(STRANGER, "gpu0", "power_w", 200) == ""
    assert describe_metric(STRANGER, "VRAM-04", "measured_gb_s", 300.0) == ""
    assert describe_metric({}, "VRAM-04", "measured_gb_s", 300.0) == ""


def test_an_unknown_chip_is_compared_with_what_its_own_system_says():
    told = STRANGER | {"limits": {"cpu": 96, "gpu0": 83}}
    assert describe_peak(told, "cpu", "temp_c", 91) == "Device limit: 96 °C"
    assert describe_sensor(told, "gpu0", "temp_c", 80) == "device limit 83 °C"
    assert describe_metric(STRANGER, "VRAM-04", "measured_gb_s", 300.0, known={"baseline_ref_gb_s": 310.0}) == \
        "Compared with this device's own best run"
    assert describe_metric(STRANGER, "VRAM-04", "measured_gb_s", 300.0, known={"rated_gb_s": 400.0}) == \
        "75.0% of 400 GB/s rated"


def test_the_limit_of_the_system_counts_more_than_the_list():
    lowered = LAPTOP | {"limits": {"cpu": 95}}
    assert describe_peak(lowered, "cpu", "temp_c", 90) == "Normal peak load for Intel HX laptop: 75–92 °C · limit 95 °C"
    assert describe_peak(LAPTOP | {"limits": {"cpu": 0}}, "cpu", "temp_c", 90).endswith("limit 100 °C")


def test_a_value_outside_is_never_called_normal():
    assert describe_peak(LAPTOP, "cpu", "temp_c", 99) == (
        "1 °C below its limit of 100 °C, where it protects itself. Usual peak for Intel HX laptop: 80–97 °C")
    assert describe_peak(LAPTOP, "cpu", "temp_c", 100).startswith("At its limit of 100 °C, where")
    assert describe_peak(LAPTOP, "gpu0", "temp_c", 86).startswith("1 °C below its limit of 87 °C,")
    assert describe_peak(LAPTOP, "ssd0", "temp_c", 74) == "Above the usual 30–65 °C · more air helps"
    assert describe_metric(LAPTOP, "VRAM-04", "measured_gb_s", 300.0).startswith("Below the usual 460–540 GB/s")
    assert describe_sensor(LAPTOP, "gpu0", "power_w", 170) == ""


@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), "hot"])
def test_nothing_is_said_about_nothing(value):
    assert describe_metric(LAPTOP, "VRAM-04", "measured_gb_s", value) == ""
    assert describe_sensor(LAPTOP, "cpu", "temp_c", value) == ""


@pytest.mark.parametrize("tok_s, word", [(8, "Slower than people read"), (11, "Feels readable"), (40, "Feels fast"),
                                         (100, "Feels instant")])
def test_the_speed_of_an_answer_in_words(tok_s, word):
    assert describe_metric(LAPTOP, "AI-01", "tok_s", tok_s).startswith(word)


def test_the_marks_in_words_agree_with_the_marks():
    told = {test["id"]: {metric["name"]: describe_metric(STRANGER, test["id"], metric["name"], metric["value"],
                                                         metric["unit"]) for metric in test["plant"]["metrics"]}
            for test in installed()["tests"]}
    assert told["GPU-01"]["wrong_products"] == "Expected: 0"
    assert told["PWR-01"] == {"on_mains": "Expected: yes", "power_saver": "Expected: no"}
    assert told["AI-02"]["distinct_outputs"] == "Expected: 1"
    assert told["PWR-04"]["capacity_ratio"] == "A good battery keeps 80% or more"
    assert told["COOL-02"]["rise_c"] == "OK up to 5 °C" or told["COOL-02"]["rise_c"].startswith("OK ")


def test_nothing_is_asked_over_a_network(monkeypatch):
    def refuse(*_, **__):
        raise AssertionError("a reference must not need a network")
    monkeypatch.setattr(socket, "socket", refuse)
    reference.installed_profiles.cache_clear()
    assert describe_peak(LAPTOP, "cpu", "temp_c", 97)


# ---- The verdict in words ----

def made(*statuses, machine=LAPTOP, status="NOTE", code=0, hw_brake=False, coverage="processor slowed down 1735 times",
         line="No FAIL, but 1 of 3 tests has a note, first COOL-03. Time spent checking: 37 s."):
    tests = [{"id": test_id, "status": one, "metrics": [], "coverage": ""} for test_id, one in statuses]
    for test in tests:
        if test["id"] == "COOL-03":
            test |= {"coverage": coverage, "metrics": [{"name": "hw_brake", "value": hw_brake, "unit": "bool"}]}
    return {"machine": machine, "run": {"exit_code": code}, "verdict": {"status": status, "line": line}, "tests": tests}


USUAL = (("COOL-03", "NOTE"), ("CPU-04", "OK"), ("GPU-01", "OK"))


def test_the_usual_heat_note_is_told_calmly():
    assert banner(made(*USUAL)) == ("All 3 checks healthy — 1 normal note: Heat & emergency speed-limit check", CALM)
    headline, calm = banner(made(*USUAL, machine={"cpu": "Intel(R) Core(TM) i9-14900K", "gpus": []}))
    assert "laptop" not in calm and calm.startswith("Nothing is broken. Your processor briefly hit its built-in heat")
    assert "graphics card" in banner(made(*USUAL, coverage="9 looks, processor slowed down 0 times"))[1]


@pytest.mark.parametrize("change", [{"hw_brake": True}, {"hw_brake": None}])
def test_an_emergency_brake_is_never_told_calmly(change):
    assert banner(made(*USUAL, **change)) == ("1 of 3 checks with a note: Heat & emergency speed-limit check", "")


def test_without_full_speed_there_is_no_calm():
    for speed in ((("CPU-04", "NOTE"),), (("CPU-04", "NOT_CHECKED"),), ()):
        headline, calm = banner(made(("COOL-03", "NOTE"), ("GPU-01", "OK"), *speed))
        assert calm == "" and "healthy" not in headline and "normal" not in headline


def test_another_note_next_to_the_heat_is_not_hidden():
    headline, calm = banner(made(*USUAL, ("SSD-01", "NOTE")))
    assert headline == "2 of 4 checks with a note, first: Heat & emergency speed-limit check" and calm == CALM


def test_a_fault_is_named_and_never_made_smaller():
    report = made(("COOL-03", "NOTE"), ("CPU-04", "OK"), ("VRAM-02", "FAIL"), status="FAIL", code=1)
    assert banner(report) == ("1 of 3 checks failed: Graphics memory bit-error scan", "")


def test_the_other_verdicts():
    assert banner(made(("GPU-01", "OK"), ("CPU-04", "OK"), status="OK", line="x"))[0] == "All 2 checks OK"
    assert banner(made(("GPU-01", "OK"), status="OK", line="x"))[0] == "1 check OK"
    assert "can't tell" in banner(made(("GPU-01", "NOT_CHECKED"), status="NOT_CHECKED", line="x"))[0]
    for code in (2, 3):         # a run that proves nothing, or was stopped, keeps its own line
        assert banner(made(*USUAL, code=code, line="The safety watchdog stopped this run.")) == \
            ("The safety watchdog stopped this run.", "")
    assert banner(made(*USUAL, line="SYNTHETIC: No FAIL"))[0].startswith("SYNTHETIC: All 3 checks healthy")


def test_the_words_change_nothing_in_the_report(demo_bundle):
    opened = bundle.replay(demo_bundle)
    before = copy.deepcopy(opened.report)
    assert banner(opened.report)[0].startswith("SYNTHETIC: ") and highlights(opened.report, opened.telemetry)
    assert opened.report == before and not re.search(r"\b[A-Z]+-\d\d\b", banner(opened.report)[0])
    assert reference.with_names("first COOL-03. The rest") == "first Heat & emergency speed-limit check. The rest"
