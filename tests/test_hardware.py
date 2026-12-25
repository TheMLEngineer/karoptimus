"""Real hardware: pytest -m hardware. Nothing in here runs on GitHub."""

import shutil

import numpy as np
import pytest

pytestmark = pytest.mark.hardware


@pytest.fixture(scope="module")
def card():
    from karoptimus.adapters.linux.card import Card
    made = Card()
    yield made
    made.close()


def test_the_card_multiplies_exactly_and_one_flipped_bit_is_seen(card):
    from karoptimus.adapters.linux.card import LONGEST_S, Product, exact_matrices, freivalds
    rng = np.random.default_rng(3)
    a, b = exact_matrices(1024, 16_777_216, rng)
    job = Product(card, a, b)
    job.run()
    assert np.array_equal(job.result().astype(np.int64), a @ b)
    card.flip_bit(job.c, 1024 * 7 + 3, 22)
    assert freivalds(a, b, job.result(), 20, rng) > 0
    job.close()
    assert card.longest_s < LONGEST_S


def test_every_nvidia_value_is_there_or_has_a_reason():
    from karoptimus.adapters.linux.nvidia import Nvidia
    nvidia = Nvidia()
    values, missing = nvidia.look()
    nvidia.close()
    assert not set(values) & set(missing)
    assert set(missing.values()) <= {"NO_SENSOR", "PRIVILEGE"}
    assert 0 < values["temp_c"] < 110


def test_the_real_sensors_feed_the_sidecar_without_a_false_alarm(tmp_path):
    import time

    from karoptimus.adapters.linux.nvidia import Nvidia
    from karoptimus.adapters.linux.sensors import Sensors, card_source
    from karoptimus.engine.recorder import Recorder, read_run
    from karoptimus.engine.telemetry import Sidecar
    from karoptimus.engine.watchdog import Watchdog
    from karoptimus.registry.load import installed
    recorder = Recorder(tmp_path / "run", "7f0c1c1e-0000-4000-8000-000000000001", [])
    watchdog, sources = Watchdog(installed()["watchdog"]), [*Sensors().sources(), card_source(Nvidia())]
    watchdog.set_active(["gpu0"])
    with Sidecar(recorder, watchdog, sources, 0.1) as sidecar:
        time.sleep(5)
        sidecar.check()
    recorder.close()
    assert watchdog.reason is None
    lines, _ = read_run(tmp_path / "run")
    for device in ("cpu", "machine", "gpu0"):
        looks = [line for line in lines if line["device"] == device]
        assert len(looks) >= 45
        assert not all(line["fresh"] for line in looks)     # no sensor here brings something new ten times a second
    print({line["source"]: line["period_ms"] for line in lines})


def live(tmp_path, *test_ids, shorter=1.0):
    from karoptimus.adapters.linux.bench import Linux
    from karoptimus.engine import runner
    from karoptimus.engine.history import History
    machine = Linux()
    machine.shorter = shorter
    try:
        replay = runner.run(machine, "L2_PART", "Processor", only=list(test_ids),
                            history=History(tmp_path / "history.json")).replay
    finally:
        machine.close()
    assert replay.difference is None
    return {test["id"]: test for test in replay.report["tests"]}


def test_the_first_four_tests_run_live_and_catch_their_plants(tmp_path):
    tests = live(tmp_path, "PWR-01", "COOL-03", "CPU-02", "SSD-01")
    assert all(test["plant"]["caught"] for test in tests.values())
    assert tests["CPU-02"]["status"] == "OK"


def test_all_smoke_tests_run_live_and_none_misses_its_plant(tmp_path):
    from karoptimus.registry.load import ids_for_level, installed
    tests = live(tmp_path, *ids_for_level(installed(), "L1_SMOKE"))
    assert len(tests) == 14
    for test_id, test in tests.items():
        if test["status"] == "NOT_CHECKED":
            assert test["reason_code"] in ("NO_BASELINE", "USER_SKIPPED"), test_id
        else:
            assert test["plant"]["caught"], test_id
    assert tests["VRAM-02"]["status"] == "OK"


def test_the_other_tests_run_live_too_in_a_short_form(tmp_path):
    """All that need no person: without the plug, and without the big writes and the night."""
    from karoptimus.registry.load import ids_for_level, installed
    catalog = installed()
    others = {test["id"] for test in catalog["tests"]} - set(ids_for_level(catalog, "L1_SMOKE"))
    tests = live(tmp_path, *sorted(others - {"PWR-05", "SSD-06", "MIX-05"}), shorter=0.05)
    assert len(tests) == 54
    for test_id, test in tests.items():
        assert test.get("reason_code") not in ("PLANT_MISSED", "WATCHDOG_ABORT"), test_id
        if test["status"] != "NOT_CHECKED":
            assert test["plant"]["caught"], test_id
    unchecked = {test_id for test_id, test in tests.items() if test["status"] == "NOT_CHECKED"}
    if shutil.which("llama-server") is None:        # only this server gives a true test with four people at once
        assert tests["AI-07"]["reason_code"] == "NO_ADAPTER"
        unchecked.remove("AI-07")
    assert unchecked <= {"AI-03", "COOL-04", "GPU-05", "MIX-04", "RAM-04", "SYS-05"} | {
        test_id for test_id in unchecked if tests[test_id]["reason_code"] in ("NO_LINK", "USER_SKIPPED", "LOW_MEMORY")}
