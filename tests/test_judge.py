"""The rules of section 5: overall status, suspect, AI setup, exit codes and the line on top."""

import copy
import inspect
import random

import pytest
from conftest import detector_lines, example, plant_line, real_line

from karoptimus.adapters.mock_replay import CLEAN
from karoptimus.engine import judge as judge_module
from karoptimus.engine.judge import exit_code, judge
from karoptimus.registry.load import installed

TESTS = {test["id"]: test for test in installed()["tests"]}
STOP = {"kind": "event", "event": "WATCHDOG_ABORT", "test_id": None}


def run_of(*changes, detector=None, **by_id) -> list[dict]:
    """Lines of a run: four caught faults, then each test with its plant. A dict changes clean values."""
    lines = detector_lines() if detector is None else detector
    for test_id, change in [*((test_id, {}) for test_id in changes),
                            *((name.replace("_", "-"), change) for name, change in by_id.items())]:
        lines += [plant_line(TESTS[test_id]), real_line(test_id, CLEAN[test_id] | change)]
    return lines


def verdict_of(lines, events=(), catalog=None) -> dict:
    return judge(catalog or installed(), lines, list(events))


def test_all_71_clean_tests_give_ok():
    result = verdict_of(run_of(*TESTS))
    assert {test["id"]: test["status"] for test in result["tests"] if test["status"] != "OK"} == {
        "AI-03": "NOT_CHECKED"}             # no machine has confirmed its mark yet
    assert result["verdict"] == {
        "line": "No fault found by 70 tests in 2100 s of checking. Rarer faults can still hide.",
        "status": "OK", "ai_setup": "allowed", "suspect": None, "evidence": []}
    assert exit_code(result, [], []) == 0


@pytest.mark.parametrize("notes, line", [
    (["COOL_01"], "No FAIL, but 1 of 3 tests has a note, first COOL-01. Time spent checking: 90 s."),
    (["COOL_01", "VRAM_01"], "No FAIL, but 2 of 3 tests have a note, first COOL-01. Time spent checking: 90 s.")])
def test_one_has_and_two_have(notes, line):
    bad = {"COOL_01": {"hot_speed_ratio": 0.5}, "VRAM_01": {"headroom_gb": -1}}
    changes = {name: bad[name] if name in notes else {} for name in bad}
    assert verdict_of(run_of("GPU-01", **changes))["verdict"]["line"] == line
    assert verdict_of(run_of("GPU-01"))["verdict"]["line"].startswith("No fault found by 1 test in 30 s")


def test_the_worst_status_wins_and_names_the_first_suspect():
    result = verdict_of(run_of("GPU-01", VRAM_01={"headroom_gb": -1}, COOL_01={"hot_speed_ratio": 0.5}))
    assert result["verdict"]["status"] == "NOTE"
    assert result["verdict"]["suspect"] == "thermal"        # COOL-01 comes first in the registry
    assert result["verdict"]["evidence"] == ["COOL-01"]
    assert result["verdict"]["ai_setup"] == "allowed"
    result = verdict_of(run_of(VRAM_01={"headroom_gb": -1}, RAM_01={"mismatched_bits": 1},
                               GPU_01={"wrong_products": 1}))
    assert (result["verdict"]["status"], result["verdict"]["suspect"]) == ("FAIL", "hardware")
    assert result["verdict"]["evidence"] == ["GPU-01", "RAM-01"]
    assert result["verdict"]["ai_setup"] == "blocked"
    assert exit_code(result, [], []) == 1


@pytest.mark.parametrize("test_id", ["SSD-02", "NIC-01", "NIC-02", "NIC-05", "SYS-01"])
def test_a_repairable_fail_does_not_block_the_ai_setup(test_id):
    planted = {metric["name"]: metric["value"] for metric in TESTS[test_id]["plant"]["metrics"]}
    result = verdict_of(run_of(**{test_id.replace("-", "_"): planted}))
    assert (result["verdict"]["status"], result["verdict"]["ai_setup"]) == ("FAIL", "allowed")


@pytest.mark.parametrize("fault", ["BITFLIP", "STALL", "CORRUPT", "READING"])
def test_one_missed_fault_makes_the_whole_run_not_checked(fault):
    detector = [line for line in detector_lines() if line["fault_class"] != fault]
    result = verdict_of(run_of("GPU-01", "RAM-01", detector=detector))
    assert [test["status"] for test in result["tests"]] == ["OK", "OK"]     # single results stay visible
    assert (result["verdict"]["status"], result["verdict"]["ai_setup"]) == ("NOT_CHECKED", "blocked")
    assert exit_code(result, [], []) == 2


@pytest.mark.parametrize("fault, values", [
    ("BITFLIP", {"wrong_products": 0, "clean_wrong_products": 0}),
    ("BITFLIP", {"wrong_products": 1, "clean_wrong_products": 1}),      # shouts at clean data too
    ("BITFLIP", {"wrong_products": 1}),                                 # never tried on clean data
    ("STALL", {"slowdown": 2.9, "clean_slowdown": 1.0}),
    ("STALL", {"slowdown": 9.0, "clean_slowdown": 3.0}),
    ("CORRUPT", {"sha256_equal": False, "clean_sha256_equal": False}),
    ("READING", {"largest_jump_c": 19.9, "clean_largest_jump_c": 1.0}),
    ("READING", {"largest_jump_c": 35.0, "clean_largest_jump_c": 20}),
])
def test_a_detector_that_sleeps_or_shouts_is_not_verified(fault, values):
    proof = verdict_of(detector_lines(**{fault: values}))["detector_proof"]
    assert [entry["class"] for entry in proof if not entry["caught"]] == [fault]


def test_a_reason_code_comes_before_everything_else():
    lines = [*detector_lines(), real_line("PWR-04", {}, reason_code="NO_BATTERY")]
    result = verdict_of(lines)
    assert result["tests"] == [{"id": "PWR-04", "status": "NOT_CHECKED", "reason_code": "NO_BATTERY",
                                "blocks_ai": False, "code": "KO-PWR-04"}]
    assert result["verdict"]["status"] == "NOT_CHECKED"     # no test reached a verdict
    assert result["verdict"]["ai_setup"] == "blocked"       # nothing was checked, so nothing is allowed
    assert exit_code(result, lines, []) == 0


def test_a_test_without_its_plant_or_without_its_real_line():
    real_only = [*detector_lines(), real_line("RAM-01", {"mismatched_bits": 1})]
    assert verdict_of(real_only)["tests"][0]["reason_code"] == "PLANT_MISSED"
    plant_only = [*detector_lines(), plant_line(TESTS["RAM-01"])]
    assert verdict_of(plant_only)["tests"][0]["reason_code"] == "NO_SENSOR"
    assert verdict_of(plant_only, [STOP])["tests"][0]["reason_code"] == "WATCHDOG_ABORT"


def test_a_stop_by_the_watchdog():
    lines = [*run_of("GPU-01"), real_line("RAM-01", {}, reason_code="WATCHDOG_ABORT")]
    result = verdict_of(lines, [STOP])
    assert [test["status"] for test in result["tests"]] == ["OK", "NOT_CHECKED"]        # one OK doesn't unblock it
    assert result["verdict"]["line"] == "The safety watchdog stopped this run. Only 1 test was finished before that."
    assert result["verdict"]["ai_setup"] == "blocked"
    assert exit_code(result, lines, [STOP]) == 3
    assert exit_code(result, run_of("GPU-01"), [{**STOP, "planted": True}]) == 0
    unverified = verdict_of(run_of(detector=[]), [STOP])
    assert exit_code(unverified, [], [STOP]) == 3


@pytest.mark.parametrize("change", [{"ulp_error_over_limit": "NaN"}, {"ulp_error_over_limit": "Infinity"}])
def test_a_nan_from_the_curves_blocks_the_ai_setup(change):
    result = verdict_of(run_of("CPU-02", GPU_03=change))
    assert (result["verdict"]["status"], result["verdict"]["ai_setup"]) == ("FAIL", "blocked")


@pytest.mark.parametrize("lines, events", [
    ([], []),                                                               # nothing ran
    ([], [STOP]),                                                           # stopped at once
    ([real_line("PWR-04", {}, reason_code="NO_BATTERY")], []),              # only reasons
    ([plant_line(TESTS["RAM-01"])], []),                                    # broken off
    ([plant_line(TESTS["AI-03"]), real_line("AI-03", CLEAN["AI-03"])], []),   # a value, but no verdict
])
def test_without_a_verdict_the_ai_setup_is_blocked(lines, events):
    verdict = verdict_of([*detector_lines(), *lines], events)["verdict"]
    assert (verdict["status"], verdict["ai_setup"]) == ("NOT_CHECKED", "blocked")


def test_a_sick_drive_blocks_the_ai_setup_with_less_evidence_too():
    declared = {"mode": "RUN:LIMITED", "limited": "Windows gives only 'healthy or not' without admin"}
    plant = plant_line(TESTS["SSD-01"], {"health_ok": False})
    for healthy, wanted in ((True, ("OK", "allowed")), (False, ("FAIL", "blocked"))):
        result = verdict_of([*detector_lines(), plant, real_line("SSD-01", {"health_ok": healthy}, **declared)])
        assert (result["verdict"]["status"], result["verdict"]["ai_setup"]) == wanted


def test_a_simulated_line_is_named_on_top():
    lines = [*detector_lines(), plant_line(TESTS["RAM-01"]), real_line("RAM-01", CLEAN["RAM-01"], simulated=True)]
    assert verdict_of(lines)["verdict"]["line"].startswith("SYNTHETIC: ")


def test_strict_counts_a_note_as_1():
    result = verdict_of(run_of(COOL_01={"hot_speed_ratio": 0.5}))
    assert exit_code(result, [], []) == 0
    assert exit_code(result, [], [], strict=True) == 1


def test_the_example_lines_of_the_spec():
    result = verdict_of(example("measurements.example.jsonl"))
    assert {test["id"]: (test["status"], test["reason_code"]) for test in result["tests"]} == {
        "GPU-01": ("OK", None), "PWR-04": ("NOT_CHECKED", "NO_BATTERY")}
    assert result["verdict"]["status"] == "NOT_CHECKED"     # the example holds one detector fault of four


@pytest.mark.parametrize("extra, message", [
    (real_line("GPU-01", {"wrong_products": 0}), "two real lines"),
    (real_line("GPU-07", {"wrong_products": 0}), "not in the catalog"),
    (plant_line(TESTS["GPU-01"]) | {"fault_class": "STALL"}, "wrong fault class"),
    (detector_lines()[0], "two detector lines"),
    (real_line("RAM-01", {}) | {"metrics": [{"name": "a", "value": 1, "unit": ""}] * 2}, "the same metric twice"),
])
def test_two_answers_to_one_question_are_an_error(extra, message):
    with pytest.raises(ValueError, match=message):
        verdict_of([*run_of("GPU-01"), extra])


def test_the_judge_is_pure():
    """Same input, same verdict, whatever the order of the lines. And the input stays as it was."""
    lines = run_of(*TESTS, detector=None)
    wanted, before = verdict_of(lines), copy.deepcopy(lines)
    shuffled = lines[:]
    random.Random(7).shuffle(shuffled)
    assert verdict_of(shuffled) == wanted
    assert lines == before
    used = set(judge_module.__dict__) & {"os", "time", "sys", "platform", "random", "pathlib", "datetime", "open"}
    assert not used


def test_the_core_stays_short_enough_to_explain():
    source = inspect.getsource(judge_module)
    core = source[source.index("def judge_line"):source.index("# ---- End of the core")]
    assert sum(1 for line in core.splitlines() if line.strip()) < 60


@pytest.mark.parametrize("test_id", TESTS)
def test_the_line_on_top_is_short_and_makes_no_promise(test_id):
    planted = {metric["name"]: metric["value"] for metric in TESTS[test_id]["plant"]["metrics"]}
    if test_id == "AI-03":
        planted = CLEAN["AI-03"]        # it can't be named before its mark exists
    lines = [line | {"adapter": "SYNTHETIC"} for line in run_of(**{test_id.replace("-", "_"): planted})]
    line = verdict_of(lines)["verdict"]["line"]
    assert len(line) <= 120 and (test_id in line or test_id == "AI-03") and line.startswith("SYNTHETIC: ")
    for word in ("certified", "healthy", "data center ready"):
        assert word not in " ".join(installed()["lines"].values()).lower()


def test_a_sentence_from_a_stranger_can_not_run_a_lookup(catalog):
    catalog["lines"]["OK"] = "{judged.__class__} {count:>999999999}"
    assert verdict_of(run_of("GPU-01"), catalog=catalog)["verdict"]["line"] == "{judged.__class__} {count:>999999999}"
    catalog["lines"]["OK"] = "x" * 121
    with pytest.raises(ValueError, match="longer than 120"):
        verdict_of(run_of("GPU-01"), catalog=catalog)
