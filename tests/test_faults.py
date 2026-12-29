"""The four checks catch their fault and stay quiet on clean data."""

import numpy as np
import pytest
from conftest import RUN_ID

from karoptimus.engine import faults
from karoptimus.engine.judge import judge
from karoptimus.engine.recorder import Recorder, read_run
from karoptimus.registry.load import installed, metric_names


def product(seed: int):
    rng = np.random.default_rng(seed)
    size, largest = faults.SIZE, faults.LARGEST
    a, b = (rng.integers(-largest, largest + 1, size=(size, size)).astype(np.float32) for _ in range(2))
    return a, b, a @ b, rng


def test_all_four_are_caught_and_judged():
    proof = judge(installed(), [fault.line() for fault in faults.plant_all()], [])["detector_proof"]
    assert proof == [{"class": name, "caught": True} for name in ("BITFLIP", "STALL", "CORRUPT", "READING")]


def test_the_matrix_check_is_quiet_on_50_correct_products():
    assert not any(faults.product_is_wrong(*product(seed)) for seed in range(50))


@pytest.mark.parametrize("bit", range(32))
def test_every_single_bit_flip_is_caught(bit):
    for seed in range(10):
        a, b, c, rng = product(seed)
        rows, columns = np.nonzero(c)
        place = rng.integers(len(rows))
        faults.flip_bit(c, rows[place], columns[place], bit)
        assert faults.product_is_wrong(a, b, c, rng), f"bit {bit}, seed {seed}"


def test_the_smallest_flip_of_a_zero_is_caught():
    a, b = np.zeros((2, 2), np.float32), np.zeros((2, 2), np.float32)
    c = a @ b
    faults.flip_bit(c, 0, 0, 0)
    assert faults.product_is_wrong(a, b, c, np.random.default_rng(1))


def test_the_planted_flip_can_only_be_seen_by_the_random_lists():
    """The flip leaves a small whole number. So this plant proves the real check, not a look at odd values."""
    rng = np.random.default_rng(3)
    for value in (1.0, -7.0, 300.0, 14_400.0):
        for _ in range(20):
            cell = np.array([[value]], np.float32)
            faults.flip_bit(cell, 0, 0, faults._quiet_bit(cell[0, 0], rng))
            assert cell[0, 0] != value and float(cell[0, 0]).is_integer() and abs(cell[0, 0]) <= 2 ** 24


def test_every_partial_sum_stays_exact():
    assert faults.SIZE ** 2 * faults.LARGEST ** 2 <= 2 ** 24
    assert faults.CHECKS == 20


def test_the_same_seed_plants_the_same_fault():
    assert faults.bitflip().metrics == faults.bitflip().metrics
    assert faults.reading().samples == faults.reading().samples


def test_the_false_reading_is_marked_as_planted_and_simulated(tmp_path):
    fault = faults.reading()
    assert fault.simulated and all(sample["planted"] for sample in fault.samples)
    with Recorder(tmp_path, RUN_ID, metric_names(installed())) as recorder:
        faults.record(recorder, [fault])
    telemetry, measurements = read_run(tmp_path)
    assert len(telemetry) == 40 and all(line["planted"] for line in telemetry)
    assert max(line["values"]["temp_c"] for line in telemetry) > 85
    assert measurements[0]["fault_class"] == "READING"
    assert not any(other.simulated for other in (faults.bitflip(), faults.stall(), faults.corrupt()))


def test_nothing_is_left_on_the_disk(tmp_path):
    faults.corrupt()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("arrives", range(20))
def test_a_load_that_arrives_halfway_is_no_stall(monkeypatch, arrives):
    calls = iter(range(100))
    monkeypatch.setattr(faults, "_step", lambda delay=0.0: (0.001 if next(calls) < arrives else 0.004) + delay)
    values = {m["name"]: m["value"] for m in faults.stall().metrics}
    assert values["clean_slowdown"] == 1 and values["slowdown"] >= 3
