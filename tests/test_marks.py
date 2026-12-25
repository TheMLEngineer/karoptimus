"""The 71 texts of the spec against the 71 sets of marks.

EDGES is written by hand from the texts, not derived from the catalog. For every limit it holds the value exactly
on the edge and the value one step beyond. `below` and `above` give the next number a computer can write down.
"""

import copy
import math

import pytest
from conftest import plant_line, real_line

from karoptimus.adapters.mock_replay import CLEAN
from karoptimus.engine.judge import judge_test
from karoptimus.registry.load import installed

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
    "COOL-06": [({"weakest_fan_ratio": above(1.0)}, OK), ({"weakest_fan_ratio": 1.0}, NOTE)],
    "CPU-01": WRONG,
    "CPU-02": WRONG,
    "CPU-03": WRONG,
    "CPU-04": [({"clock_ratio": 1.0}, OK), ({"clock_ratio": below(1.0)}, NOTE),
               ({"clock_ratio": 0.5}, NOTE), ({"clock_ratio": below(0.5)}, FAIL),
               # Without a calibrated factor: NOTE at most, unless even 12 cycles per add gives less than 0.5.
               ({"calibrated": False, "clock_ratio": below(0.5)}, NOTE),
               ({"calibrated": False, "clock_ratio": 0.1, "clock_ratio_at_12_cycles": 0.5}, NOTE),
               ({"calibrated": False, "clock_ratio": 0.1, "clock_ratio_at_12_cycles": below(0.5)}, FAIL)],
    "CPU-05": [({"slowest_core_ratio": 1.15}, OK), ({"slowest_core_ratio": above(1.15)}, NOTE)],
    "CPU-06": WRONG,
    "GPU-01": [({"wrong_products": 0}, OK), ({"wrong_products": 1}, FAIL)],
    "GPU-02": WRONG,
    "GPU-03": [({"ulp_error_over_limit": 1.0}, OK), ({"ulp_error_over_limit": above(1.0)}, FAIL),
               ({"ulp_error_over_limit": "NaN"}, FAIL)],
    "GPU-04": WRONG + [({"device_lost": 0}, OK), ({"device_lost": 1}, FAIL)],
    "GPU-05": [({"error_over_limit": 1.0}, OK), ({"error_over_limit": above(1.0)}, FAIL),
               ({"error_over_limit": "NaN"}, FAIL)],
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
    "AI-03": [({"kl_over_mark": below(1.0)}, OK), ({"kl_over_mark": 1.0}, FAIL), ({"kl_over_mark": "NaN"}, FAIL),
              ({"mark_exists": False, "kl_over_mark": None}, NOTE)],
    "AI-04": [({"speed_spread": 0.20}, OK), ({"speed_spread": above(0.20)}, NOTE),
              ({"ttft_spread": 0.20}, OK), ({"ttft_spread": above(0.20)}, NOTE), ({"memory_back": False}, NOTE)],
    "AI-05": [({"forecast_ratio": 0.80}, OK), ({"forecast_ratio": below(0.80)}, NOTE), ({"on_card": False}, NOTE)],
    "AI-06": [({"longest_gap_s": 1}, OK), ({"longest_gap_s": above(1)}, NOTE)],
    "AI-07": [({"complete_answers": 4}, OK), ({"complete_answers": 3}, NOTE)],
    "TRAIN-01": FILE,
    "TRAIN-02": [({"overflow": True}, NOTE)],
    "TRAIN-03": [({"non_finite_values": 0}, OK), ({"non_finite_values": 1}, NOTE),
                 ({"step_time_drift": 0.10}, OK), ({"step_time_drift": above(0.10)}, NOTE),
                 ({"memory_flat": False}, NOTE)],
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


@pytest.mark.parametrize("test_id", ["GPU-05", "AI-02", "AI-03"])
def test_below_ten_machines_a_fail_is_a_note(test_id):
    planted = {metric["name"]: metric["value"] for metric in TESTS[test_id]["plant"]["metrics"]}
    assert status_of(test_id, planted, confirmed=9) == (NOTE, None)
    assert status_of(test_id, planted, confirmed=10) == (FAIL, None)


def test_the_marks_were_not_changed_by_the_tests():
    before = copy.deepcopy(installed())
    status_of("COOL-03", CLEAN["COOL-03"])
    assert installed() == before
