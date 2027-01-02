"""The 71 texts of the spec against the 71 sets of marks.

EDGES is written by hand from the texts, not derived from the catalog. For every limit it holds the value exactly
on the edge and the value one step beyond. `below` and `above` give the next number a computer can write down.
"""

import copy
import math

import pytest
from conftest import plant_line, real_line

from karoptimus.adapters.mock_replay import CLEAN
from karoptimus.engine import faults
from karoptimus.engine.baseline import baseline_ref
from karoptimus.engine.judge import is_caught, judge_test
from karoptimus.registry.load import LIMITED_SETS, installed

TESTS = {test["id"]: test for test in installed()["tests"]}
OK, NOTE, FAIL = "OK", "NOTE", "FAIL"


def above(value: float) -> float:
    return math.nextafter(value, math.inf)


def below(value: float) -> float:
    return math.nextafter(value, -math.inf)


WRONG = [({"mismatches": 0}, OK), ({"mismatches": 1}, FAIL)]
WRONG_BITS = [({"mismatched_bits": 0}, OK), ({"mismatched_bits": 1}, FAIL)]
FILE = [({"sha256_equal": True}, OK), ({"sha256_equal": False}, FAIL)]
RESETS = [({"resets": 0}, OK), ({"resets": 1}, FAIL)]

EDGES = {
    "PWR-01": [({"on_mains": False}, NOTE), ({"power_saver": True}, NOTE)],
    "PWR-02": [({"charge_change_pct": -1}, OK), ({"charge_change_pct": below(-1)}, NOTE)],
    "PWR-03": WRONG + RESETS,
    "PWR-04": [({"capacity_ratio": 0.80}, OK), ({"capacity_ratio": below(0.80)}, NOTE)],
    "PWR-05": WRONG + RESETS,
    "COOL-01": [({"hot_speed_ratio": 0.80}, OK), ({"hot_speed_ratio": below(0.80)}, NOTE)],
    "COOL-02": [({"rise_c": below(1)}, OK), ({"rise_c": 1}, NOTE), ({"throttled": True}, NOTE)],
    "COOL-03": [({"hw_brake": True, "margin_c": 15, "any_brake": True}, FAIL),
                ({"hw_brake": True, "margin_c": below(15), "any_brake": True}, NOTE),
                ({"any_brake": True}, NOTE)],
    "COOL-04": [({"heat_resistance_vs_best": 1.2}, OK), ({"heat_resistance_vs_best": above(1.2)}, NOTE)],
    "COOL-05": [({"thermal_brake": True, "margin_c": 15}, NOTE), ({"thermal_brake": True, "margin_c": below(15)}, OK),
                ({"margin_c": 15}, OK)],
    "COOL-06": [({"stuck_fans": 0}, OK), ({"stuck_fans": 1}, NOTE)],
    "CPU-01": WRONG,
    "CPU-02": WRONG,
    "CPU-03": WRONG,
    "CPU-04": [({"clock_ratio": 1.0}, OK), ({"clock_ratio": below(1.0)}, NOTE),
               ({"clock_ratio": 0.5}, NOTE), ({"clock_ratio": below(0.5)}, FAIL)],
    "CPU-05": [({"slowest_core_ratio": 1.15}, OK), ({"slowest_core_ratio": above(1.15)}, NOTE)],
    "CPU-06": WRONG,
    "GPU-01": [({"wrong_products": 0}, OK), ({"wrong_products": 1}, FAIL)],
    "GPU-02": WRONG,
    "GPU-03": [({"ulp_error_over_limit": 1.0}, OK), ({"ulp_error_over_limit": above(1.0)}, FAIL),
               ({"ulp_error_over_limit": "NaN"}, FAIL), ({"ulp_error_over_limit": "Infinity"}, FAIL)],
    "GPU-04": WRONG + [({"device_lost": 0}, OK), ({"device_lost": 1}, FAIL)],
    "GPU-05": [({"error_over_limit": 1.0}, OK), ({"error_over_limit": above(1.0)}, FAIL),
               ({"error_over_limit": "NaN"}, FAIL), ({"error_over_limit": "Infinity"}, FAIL)],
    "RAM-01": WRONG_BITS,
    "RAM-02": WRONG_BITS,
    "RAM-03": WRONG,
    "RAM-04": [({"bandwidth_ratio": 0.60}, OK), ({"bandwidth_ratio": below(0.60)}, NOTE)],
    "RAM-05": [({"swap_in_mb_s": 0}, OK), ({"swap_in_mb_s": above(0)}, NOTE)],
    "VRAM-01": [({"headroom_gb": 0}, OK), ({"headroom_gb": below(0)}, NOTE)],
    "VRAM-02": WRONG_BITS,
    "VRAM-03": WRONG_BITS,
    "VRAM-04": [({"bandwidth_ratio": 0.70}, OK), ({"bandwidth_ratio": below(0.70)}, NOTE)],
    "VRAM-05": [({"block_slowdown": 3, "slowdown_at_share_of_free": below(1.0)}, NOTE),
                ({"block_slowdown": 3, "slowdown_at_share_of_free": 1.0}, OK),
                ({"block_slowdown": below(3), "slowdown_at_share_of_free": 0.5}, OK)],
    "SSD-01": [({"critical_warning": 0}, OK), ({"critical_warning": 1}, FAIL),
               ({"media_errors": 0}, OK), ({"media_errors": 1}, FAIL),
               ({"spare_margin_pct": 1}, OK), ({"spare_margin_pct": 0}, NOTE),
               ({"percentage_used": 79}, OK), ({"percentage_used": 80}, NOTE)],
    "SSD-02": FILE,
    "SSD-03": WRONG,
    "SSD-04": [({"read_gb_s": 1.5}, OK), ({"read_gb_s": below(1.5)}, NOTE),
               ({"bus": "sata", "read_gb_s": 0.4}, OK), ({"bus": "sata", "read_gb_s": below(0.4)}, NOTE),
               ({"bus": "usb", "read_gb_s": 0.5}, NOTE),
               ({"old_over_fresh": 0.8}, OK), ({"old_over_fresh": below(0.8)}, NOTE)],
    "SSD-05": [({"p99_ms": 1}, OK), ({"p99_ms": above(1)}, NOTE)],
    "SSD-06": [({"round_spread": 0.20}, OK), ({"round_spread": above(0.20)}, NOTE),
               ({"round_trend": 0.10}, OK), ({"round_trend": above(0.10)}, NOTE)],
    "PCIE-01": [({"lanes_ratio": 1.0}, OK), ({"lanes_ratio": below(1.0)}, NOTE),
                ({"gen_ratio": 1.0}, OK), ({"gen_ratio": below(1.0)}, NOTE)],
    "PCIE-02": WRONG,
    "PCIE-03": [({"to_card_ratio": 0.60}, OK), ({"to_card_ratio": below(0.60)}, NOTE),
                ({"from_card_ratio": 0.60}, OK), ({"from_card_ratio": below(0.60)}, NOTE)],
    "PCIE-04": [({"new_replays": 0}, OK), ({"new_replays": 1}, NOTE),
                ({"new_aer_correctable": 0}, OK), ({"new_aer_correctable": 1}, NOTE),
                ({"new_aer_uncorrectable": 0}, OK), ({"new_aer_uncorrectable": 1}, FAIL)],
    "PCIE-05": FILE,
    "NIC-01": FILE,
    "NIC-02": FILE,
    "NIC-03": [({"lost_pings": 1}, OK), ({"lost_pings": 2}, NOTE)],
    "NIC-04": [({"open_listeners": 0}, OK), ({"open_listeners": 1}, NOTE)],
    "NIC-05": [({"outside_connections": 0}, OK), ({"outside_connections": 1}, FAIL)],
    "SYS-01": [({"layers_on_card_ratio": 1.0}, OK), ({"layers_on_card_ratio": below(1.0)}, FAIL),
               ({"layers_on_card_ratio": below(1.0), "vram_says_fits": False}, NOTE),
               ({"on_chosen_chip": False}, FAIL)],
    "SYS-02": [({"hardware_errors_30d": 0}, OK), ({"hardware_errors_30d": 1}, NOTE),
               ({"hard_resets_30d": 0}, OK), ({"hard_resets_30d": 1}, NOTE)],
    "SYS-03": [({"corrected_errors": 0}, OK), ({"corrected_errors": 1}, NOTE),
               ({"uncorrected_errors": 0}, OK), ({"uncorrected_errors": 1}, FAIL)],
    "SYS-04": [({"device_lost": 0}, OK), ({"device_lost": 1}, FAIL)],
    "SYS-05": [({"unclean_starts": 0}, OK), ({"unclean_starts": 1}, NOTE)],
    "SYS-06": [({"changed_items": 0}, OK), ({"changed_items": 1}, NOTE),
               ({"clock_skew_abs_s": 60}, OK), ({"clock_skew_abs_s": above(60)}, NOTE)],
    "AI-01": [({"forecast_ratio": 0.80}, OK), ({"forecast_ratio": below(0.80)}, NOTE),
              ({"share_of_limit": 1.0}, OK), ({"share_of_limit": above(1.0)}, NOTE)],
    "AI-02": [({"distinct_outputs": 1}, OK), ({"distinct_outputs": 2}, FAIL), ({"distinct_outputs": 0}, NOTE)],
    "AI-03": [({"kl_divergence": below(0.10)}, OK), ({"kl_divergence": 0.10}, FAIL),
              ({"kl_divergence": "NaN"}, FAIL)],
    "AI-04": [({"speed_spread": 0.20}, OK), ({"speed_spread": above(0.20)}, NOTE),
              ({"ttft_spread": 0.20}, OK), ({"ttft_spread": above(0.20)}, NOTE), ({"memory_back": False}, NOTE)],
    "AI-05": [({"forecast_ratio": 0.80}, OK), ({"forecast_ratio": below(0.80)}, NOTE), ({"on_card": False}, NOTE)],
    "AI-06": [({"longest_gap_s": 1}, OK), ({"longest_gap_s": above(1)}, NOTE)],
    "AI-07": [({"complete_answers": 4}, OK), ({"complete_answers": 3}, NOTE)],
    "TRAIN-01": FILE,
    "TRAIN-02": [({"overflow": True}, NOTE)],
    "TRAIN-03": [({"non_finite_values": 0}, OK), ({"non_finite_values": 1}, NOTE),
                 ({"step_time_drift": 0.10}, OK), ({"step_time_drift": above(0.10)}, NOTE),
                 # Net growth counts only above both 64 MiB and 5% of the working set.
                 ({"mem_net_growth_mib": 64.0, "mem_growth_ratio": 0.9}, OK),
                 ({"mem_net_growth_mib": above(64.0), "mem_growth_ratio": 0.9}, NOTE),
                 ({"mem_net_growth_mib": 900.0, "mem_growth_ratio": 0.05}, OK),
                 ({"mem_net_growth_mib": 900.0, "mem_growth_ratio": above(0.05)}, NOTE),
                 # A slope counts only if the line fits the points.
                 ({"mem_slope_mib_per_min": 10.0, "mem_slope_r2": 0.99}, OK),
                 ({"mem_slope_mib_per_min": above(10.0), "mem_slope_r2": 0.99}, NOTE),
                 ({"mem_slope_mib_per_min": 50.0, "mem_slope_r2": below(0.70)}, OK),
                 ({"mem_slope_mib_per_min": 50.0, "mem_slope_r2": 0.70}, NOTE)],
    "TRAIN-04": [({"rel_l2_grad_diff": 0.01}, OK), ({"rel_l2_grad_diff": above(0.01)}, NOTE),
                 ({"rel_l2_grad_diff": "NaN"}, NOTE), ({"rel_l2_grad_diff": "Infinity"}, NOTE),
                 ({"all_finite": False}, NOTE)],
    "TRAIN-05": [({"step_time_ratio": 1.10}, OK), ({"step_time_ratio": above(1.10)}, NOTE)],
    "MIX-01": WRONG,
    "MIX-02": [({"longest_pause_s": 2}, OK), ({"longest_pause_s": above(2)}, NOTE), ({"same_tokens": False}, NOTE)],
    "MIX-03": WRONG + [({"hot_speed_ratio": 0.80}, OK), ({"hot_speed_ratio": below(0.80)}, NOTE)],
    "MIX-04": [({"ended": False}, NOTE)],
    "MIX-05": [({"errors": 0}, OK), ({"errors": 1}, FAIL)],
}
CASES = [pytest.param(test_id, change, status, id=f"{test_id}-{number}")
         for test_id, cases in EDGES.items() for number, (change, status) in enumerate(cases)]


def status_of(test_id: str, values: dict, plant: dict | None = None, confirmed: int = 10) -> tuple:
    test = TESTS[test_id]
    return judge_test(test, confirmed, plant_line(test) if plant is None else plant, real_line(test_id, values), False)


def test_every_test_has_clean_values_and_edges():
    assert list(EDGES) == list(CLEAN) == list(TESTS)


@pytest.mark.parametrize("test_id", TESTS)
def test_clean_values_give_ok(test_id):
    assert status_of(test_id, CLEAN[test_id]) == (OK, None)


@pytest.mark.parametrize("test_id, change, status", CASES)
def test_every_limit_on_its_edge_and_one_step_beyond(test_id, change, status):
    assert status_of(test_id, CLEAN[test_id] | change) == (status, None)


@pytest.mark.parametrize("test_id", TESTS)
def test_no_limit_in_the_catalog_was_forgotten_above(test_id):
    """For each numeric limit, EDGES must hold the limit itself and its direct neighbour on the other side."""
    for mark in TESTS[test_id]["marks"]:
        for condition in mark["all"]:
            name, limit, op = condition["metric"], condition["value"], condition["op"]
            tried = [change[name] for change, _ in EDGES[test_id] if name in change] + [CLEAN[test_id][name]]
            if isinstance(limit, bool | str):
                if limit != "sata":
                    assert limit in tried, f"{name} == {limit}"
                continue
            neighbour = {">=": below, "<": below, ">": above, "<=": above, "!=": above}[op](limit)
            whole = {">=": limit - 1, "<": limit - 1, ">": limit + 1, "<=": limit + 1, "!=": limit + 1}[op]
            assert limit in tried, f"{name}: never tried on {limit}"
            assert neighbour in tried or whole in tried, f"{name}: never tried one step beyond {limit}"


@pytest.mark.parametrize("test_id", TESTS)
def test_the_plant_gives_the_expected_status(test_id):
    test = TESTS[test_id]
    values = {metric["name"]: metric["value"] for metric in test["plant"]["metrics"]}
    if "marks" in test["plant"]:        # a plant with marks of its own has no real value to compare with
        assert is_caught(test["plant"]["marks"], test["plant"]["expect"], plant_line(test))
        return
    today = installed()["confirmed_machines"].get(test_id, 0)
    assert status_of(test_id, values, confirmed=today) == (test["plant"]["expect"], None)


@pytest.mark.parametrize("test_id", TESTS)
def test_a_clean_plant_is_a_missed_plant(test_id):
    """Whatever the real line says: a check that slept through its own plant has no say."""
    test = TESTS[test_id]
    asleep = plant_line(test, CLEAN[test_id])
    planted = {metric["name"]: metric["value"] for metric in test["plant"]["metrics"]}
    for values in (CLEAN[test_id], planted):
        assert status_of(test_id, values, plant=asleep) == ("NOT_CHECKED", "PLANT_MISSED")


NEEDED = [(test["id"], name) for test in TESTS.values()
          for name in sorted({condition["metric"] for mark in test["marks"] for condition in mark["all"]})]


@pytest.mark.parametrize("test_id, name", NEEDED)
def test_a_value_that_is_missing_or_not_finite_is_never_an_ok(test_id, name):
    clean = CLEAN[test_id]
    without = {key: value for key, value in clean.items() if key != name}
    assert status_of(test_id, without) == ("NOT_CHECKED", "NO_SENSOR")
    assert status_of(test_id, clean | {name: None}) == ("NOT_CHECKED", "NO_SENSOR")
    for strange in ("NaN", "Infinity", "-Infinity", "about 3", math.nan, math.inf, -math.inf):
        if name != "bus":
            assert status_of(test_id, clean | {name: strange})[0] != OK, strange


@pytest.mark.parametrize("test_id", ["GPU-05", "AI-02"])
def test_below_ten_machines_a_fail_is_a_note(test_id):
    planted = {metric["name"]: metric["value"] for metric in TESTS[test_id]["plant"]["metrics"]}
    assert status_of(test_id, planted, confirmed=9) == (NOTE, None)
    assert status_of(test_id, planted, confirmed=10) == (FAIL, None)


def test_ai_03_gives_no_verdict_before_ten_machines():
    for values in (CLEAN["AI-03"], {"kl_divergence": 5.0}, {"kl_divergence": "NaN"}):
        assert status_of("AI-03", values, confirmed=9) == ("NOT_CHECKED", "NO_BASELINE")
    assert status_of("AI-03", {}, confirmed=9) == ("NOT_CHECKED", "NO_SENSOR")
    assert status_of("AI-03", {"kl_divergence": 5.0}, confirmed=10) == (FAIL, None)


@pytest.mark.parametrize("planted, clean, caught", [
    (3.2, 0.004, True),
    (above(0.50), 0.0, True), (0.50, 0.0, False),                       # far enough from zero
    (above(0.9), 0.09, True), (0.9, 0.09, False),                       # more than ten times the clean run
    (5.0, below(0.10), True), (5.0, 0.10, False),                       # the clean run must be clean
    (0.0, 0.0, False), (0.004, 0.004, False), (3.2, 3.2, False),        # a dead check sees no difference
    (math.nan, 0.004, False), (3.2, math.nan, False),
])
def test_the_plant_of_ai_03_must_stand_clearly_apart(planted, clean, caught):
    test = TESTS["AI-03"]
    plant = plant_line(test) | {"metrics": faults.separation(planted, clean)}
    wanted = (OK, None) if caught else ("NOT_CHECKED", "PLANT_MISSED")
    assert status_of("AI-03", CLEAN["AI-03"], plant=plant) == wanted


# ---- Less evidence: test, set of marks, clean values, and the limits on their edge and one step beyond ----

LIMITED = {
    ("PWR-01", "limited_marks"): ({"power_saver": False, "charge_pct": 85}, [
        ({"charge_pct": 20}, OK), ({"charge_pct": below(20)}, NOTE), ({"power_saver": True}, NOTE)]),
    ("RAM-05", "limited_marks"): ({"free_gb": 5.15, "low_memory": False}, [
        ({"free_gb": 1.5}, OK), ({"free_gb": below(1.5)}, NOTE), ({"low_memory": True}, NOTE)]),
    ("COOL-02", "limited_marks"): ({"throttled": False}, [({"throttled": True}, NOTE)]),
    ("COOL-03", "limited_marks"): ({"any_brake": False}, [({"any_brake": True}, NOTE)]),
    ("SSD-01", "limited_marks"): ({"health_ok": True}, [({"health_ok": False}, FAIL)]),
    ("PCIE-03", "limited_marks"): ({"to_card_ratio": 0.647, "from_card_ratio": 0.826}, [
        ({"to_card_ratio": 0.45}, OK), ({"to_card_ratio": below(0.45)}, NOTE),
        ({"from_card_ratio": 0.45}, OK), ({"from_card_ratio": below(0.45)}, NOTE)]),
    ("SYS-06", "limited_marks"): ({"changed_items": 0}, [({"changed_items": 1}, NOTE)]),
    ("CPU-04", "baseline_marks"): ({"ratio_self": 0.97}, [
        ({"ratio_self": 0.80}, OK), ({"ratio_self": below(0.80)}, NOTE),
        ({"ratio_self": 0.50}, NOTE), ({"ratio_self": below(0.50)}, FAIL)]),
    ("CPU-04", "first_day_marks"): ({"ratio_self": 0.85}, [
        ({"ratio_self": 0.40}, OK), ({"ratio_self": below(0.40)}, NOTE),
        ({"ratio_self": 0.20}, NOTE), ({"ratio_self": below(0.20)}, FAIL)]),
    ("RAM-04", "baseline_marks"): ({"bandwidth_vs_baseline": 0.98}, WIDTH := [
        ({"bandwidth_vs_baseline": 0.85}, OK), ({"bandwidth_vs_baseline": below(0.85)}, NOTE)]),
    ("VRAM-04", "baseline_marks"): ({"bandwidth_vs_baseline": 0.98}, WIDTH),
    ("VRAM-04", "first_day_marks"): ({"sustained_vs_peak": 0.97}, [
        ({"sustained_vs_peak": 0.85}, OK), ({"sustained_vs_peak": below(0.85)}, NOTE)]),
    ("SSD-04", "baseline_marks"): ({"read_vs_baseline": 0.95}, [
        ({"read_vs_baseline": 0.70}, OK), ({"read_vs_baseline": below(0.70)}, NOTE)]),
    ("SSD-04", "first_day_marks"): ({"read_gb_s": 0.9}, [
        ({"read_gb_s": 0.20}, OK), ({"read_gb_s": below(0.20)}, NOTE)]),
    ("SSD-05", "baseline_marks"): ({"p99_vs_baseline": 1.1}, [
        ({"p99_vs_baseline": 1.50}, OK), ({"p99_vs_baseline": above(1.50)}, NOTE)]),
    ("SSD-05", "first_day_marks"): ({"p99_ms": 3.0}, [
        ({"p99_ms": 10.0}, OK), ({"p99_ms": above(10.0)}, NOTE)]),
}
REFERENCE = {"limited_marks": {}, "baseline_marks": {"reference": "baseline"},
             "first_day_marks": {"reference": "first_day"}}


def limited_status(key: tuple, values: dict, plant: dict | None = None, **fields) -> tuple:
    test_id, name = key
    test = TESTS[test_id]
    declared = {"mode": "RUN:LIMITED", "limited": "no admin rights", **REFERENCE[name], **fields}
    planted = {metric["name"]: metric["value"] for metric in test["plant"][LIMITED_SETS[name]]}
    return judge_test(test, 10, plant_line(test, planted) if plant is None else plant,
                      real_line(test_id, values, **declared), False)


def test_every_set_of_marks_for_less_evidence_is_listed_above():
    assert set(LIMITED) == {(test["id"], name) for test in TESTS.values() for name in LIMITED_SETS if name in test}


@pytest.mark.parametrize("key", LIMITED, ids="-".join)
def test_less_evidence_has_edges_a_plant_and_no_mercy(key):
    test_id, name = key
    clean, edges = LIMITED[key]
    test = TESTS[test_id]
    assert limited_status(key, clean) == (OK, None)
    for change, status in edges:
        assert limited_status(key, clean | change) == (status, None), change
    limits = {condition["value"] for mark in test[name] for condition in mark["all"]}
    assert limits <= {value for change, _ in edges for value in change.values()}
    # The plant reaches its status, and a clean plant is a missed one.
    planted = {metric["name"]: metric["value"] for metric in test["plant"][LIMITED_SETS[name]]}
    wanted = test["plant"].get("limited_expect") if name == "limited_marks" else None
    assert limited_status(key, planted) == (wanted or test["plant"]["expect"], None)
    assert limited_status(key, clean, plant=plant_line(test, clean)) == ("NOT_CHECKED", "PLANT_MISSED")
    # A plant for the full marks proves nothing about the limited ones, unless both read the same value.
    if not set(clean) & {metric["name"] for metric in test["plant"]["metrics"]}:
        assert limited_status(key, clean, plant=plant_line(test)) == ("NOT_CHECKED", "PLANT_MISSED")
    # Missing values stay missing.
    metric = next(iter(clean))
    assert limited_status(key, {}) == ("NOT_CHECKED", "NO_SENSOR")
    for strange in (None, "NaN", "about 3", math.nan):
        assert limited_status(key, {metric: strange})[0] != OK


@pytest.mark.parametrize("key", LIMITED, ids="-".join)
@pytest.mark.parametrize("fields", [
    {"mode": "RUN"}, {"mode": None}, {"limited": ""}, {"limited": "   "},
], ids=["RUN", "no mode", "no reason", "blank reason"])
def test_without_the_declaration_the_full_marks_count(key, fields):
    """The way around the strict rule would be a line that has only the easy value and doesn't say so."""
    test = TESTS[key[0]]
    clean = {name: value for name, value in LIMITED[key][0].items() if name not in CLEAN[key[0]]}
    assert limited_status(key, clean, plant=plant_line(test), **fields) == ("NOT_CHECKED", "NO_SENSOR")
    assert limited_status(key, CLEAN[key[0]], plant=plant_line(test), **fields) == (OK, None)


def test_a_test_without_limited_marks_stays_strict():
    declared = {"mode": "RUN:LIMITED", "limited": "no admin rights"}
    for test_id in ("COOL-01", "RAM-04"):       # RAM-04 has marks for the best day, but this line names no reference
        test = TESTS[test_id]
        assert judge_test(test, 0, plant_line(test), real_line(test_id, {}, **declared), False)[1] == "NO_SENSOR"
        assert judge_test(test, 0, plant_line(test), real_line(test_id, CLEAN[test_id], **declared), False)[0] == OK


@pytest.mark.parametrize("test_id, full, status", [
    ("COOL-02", {"rise_c": 6.0, "throttled": False}, NOTE), ("COOL-02", {"rise_c": 0.2, "throttled": False}, OK),
    ("COOL-03", {"hw_brake": True, "margin_c": 23.0, "any_brake": True}, FAIL)])
def test_a_line_that_knows_the_degrees_is_judged_in_full(test_id, full, status):
    """Windows with an NVIDIA card: the declaration is about the processor, but the card's degrees are there."""
    test = TESTS[test_id]
    assert limited_status((test_id, "limited_marks"), full, plant=plant_line(test)) == (status, None)
    # The plant has to be caught by the full marks then. One without degrees isn't enough for a FAIL.
    weak = plant_line(test, {metric["name"]: metric["value"] for metric in test["plant"]["limited_metrics"]})
    assert limited_status(("COOL-03", "limited_marks"), full, plant=weak)[1] == "PLANT_MISSED" or test_id == "COOL-02"
    for value in (None, "NaN"):         # no way around: a value that isn't one doesn't count as known
        assert limited_status((test_id, "limited_marks"), {TESTS[test_id]["limited_without"]: value})[0] != OK


def test_a_hard_fault_counts_although_the_evidence_is_limited():
    key = ("SSD-01", "limited_marks")
    assert limited_status(key, {"health_ok": True, "critical_warning": 1}) == (FAIL, None)
    assert limited_status(key, {"health_ok": True, "media_errors": 2}) == (FAIL, None)
    assert limited_status(key, {"health_ok": True, "critical_warning": 0}) == (OK, None)
    assert limited_status(("CPU-04", "baseline_marks"), {"ratio_self": 0.9, "clock_ratio": 0.2}) == (FAIL, None)


def test_a_phone_is_not_measured_with_the_marks_of_a_computer():
    """The raw speed travels along, but 1.5 GB/s and 1 ms are marks for a computer's drive."""
    assert limited_status(("SSD-04", "baseline_marks"), {"read_vs_baseline": 0.9, "read_gb_s": 0.3}) == (OK, None)
    assert limited_status(("SSD-05", "baseline_marks"), {"p99_vs_baseline": 1.0, "p99_ms": 4.0}) == (OK, None)


def test_a_sound_laptop_with_a_high_turbo_does_not_fail_on_its_first_day():
    """5.8 GHz on one cold core, 2.6 GHz with all cores busy: that's how such a laptop is built (board, December 26)."""
    values = {"ratio_self": 2.6 / 5.8}
    assert limited_status(("CPU-04", "first_day_marks"), values) == (OK, None)
    assert limited_status(("CPU-04", "baseline_marks"), values) == (FAIL, None)     # against itself that is a fault


@pytest.mark.parametrize("speed_today", [0.5, 0.8, 1.0, 1.5, 2.4])
def test_a_loop_stretched_ten_times_fails_whatever_the_processor_does_today(speed_today):
    """The old rule guessed 12 cycles per add and could miss its plant on a fast chip. This one has room to spare:
    even a machine that runs more than twice as fast as its best days is still caught. On the first day all cores
    together are compared with one alone, and they can't be twice as fast as that."""
    test = TESTS["CPU-04"]
    ratio = speed_today / 10
    for name in ("baseline_marks", "first_day_marks") if speed_today < 2 else ("baseline_marks",):
        planted = plant_line(test, {"ratio_self": ratio})
        assert limited_status(("CPU-04", name), {"ratio_self": 1.0}, plant=planted) == (OK, None)


@pytest.mark.parametrize("runs, higher, wanted", [
    ([], True, None),
    ([math.nan, 0, -1, math.inf], True, None),
    ([40.0], True, 40.0),
    ([40.0, 44.0], True, 44.0),
    ([40.0, 44.0, 42.0], True, 42.0),
    ([40.0, 90.0, 44.0, 10.0, 42.0], True, 44.0),       # one lucky run doesn't set the mark
    ([3.0, 2.0], False, 2.0),
    ([3.0, 0.1, 2.0, 9.0, 2.5], False, 2.0),
])
def test_the_best_day_is_the_median_of_the_three_best_runs(runs, higher, wanted):
    assert baseline_ref(runs, higher) == wanted
    assert baseline_ref(reversed(runs), higher) == wanted


def test_the_marks_were_not_changed_by_the_tests():
    before = copy.deepcopy(installed())
    status_of("COOL-03", CLEAN["COOL-03"])
    assert installed() == before
