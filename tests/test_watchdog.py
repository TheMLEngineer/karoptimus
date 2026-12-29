"""Every limit just below and just above, with a clock that the test turns by hand."""

import math

import pytest
from conftest import RUN_ID, as_metrics, detector_lines

from karoptimus.adapters.mock_replay import CLEAN, MACHINE, MockReplay
from karoptimus.engine import bundle
from karoptimus.engine.judge import exit_code, judge
from karoptimus.engine.recorder import Recorder, read_run
from karoptimus.engine.watchdog import PlantedInRealPhase, Reading, Watchdog, drive_floor_gb, drive_tier
from karoptimus.registry.load import installed, installed_bytes, metric_names


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def dog(clock) -> Watchdog:
    return Watchdog(installed()["watchdog"], clock)


CALM = Reading(temp_c=60, temp_limit_c=100, charge_pct=90, on_mains=True, memory_free_gb=16, memory_total_gb=32,
               drive_free_gb=500, drive_total_gb=1000, lid_closed=False)


def test_a_calm_machine_runs_on(dog, clock):
    for _ in range(100):
        clock.now += 1
        assert dog.see(CALM) is None


@pytest.mark.parametrize("reading, stops", [
    (Reading(charge_pct=50, on_mains=False), False),
    (Reading(charge_pct=49.9, on_mains=False), True),
    (Reading(charge_pct=49.9, on_mains=True), False),
    (Reading(charge_pct=49.9, on_mains=None), True),                    # nobody said it is on mains
    (Reading(memory_free_gb=1.0, memory_total_gb=16), False),
    (Reading(memory_free_gb=0.99, memory_total_gb=16), True),
    (Reading(memory_free_gb=3.2, memory_total_gb=64), False),           # exactly 5%
    (Reading(memory_free_gb=3.19, memory_total_gb=64), True),
    (Reading(memory_free_gb=0.99), True),
    (Reading(drive_free_gb=2, drive_total_gb=30), False),               # 5% are less than the least
    (Reading(drive_free_gb=1.9, drive_total_gb=30), True),
    (Reading(drive_free_gb=5, drive_total_gb=100), False),              # exactly 5%
    (Reading(drive_free_gb=4.9, drive_total_gb=100), True),
    (Reading(drive_free_gb=10, drive_total_gb=2000), False),            # 5% are more than the most
    (Reading(drive_free_gb=9.9, drive_total_gb=2000), True),
    (Reading(drive_free_gb=1.9), True),
    (Reading(drive_free_gb=500, drive_total_gb=1000, drive_read_only=True), True),
    (Reading(drive_free_gb=500, drive_total_gb=1000, drive_files_free=1000), False),
    (Reading(drive_free_gb=500, drive_total_gb=1000, drive_files_free=999), True),
    (Reading(drive_free_gb=500, drive_total_gb=1000, drive_files_free=None), False),
    (Reading(lid_closed=False), False),
    (Reading(lid_closed=True), True),
])
def test_each_limit_just_below_and_just_above(dog, reading, stops):
    assert (dog.see(reading) is not None) == stops
    assert (dog.look() is not None) == stops


@pytest.mark.parametrize("free, total, stops", [(8, 50, False), (7.9, 50, True), (15, 150, False), (14.9, 150, True),
                                                (20, 2000, False), (19.9, 2000, True)])
def test_long_runs_need_more_room_on_the_drive(clock, free, total, stops):
    dog = Watchdog(installed()["watchdog"], clock, drive_tier="heavy")
    assert (dog.see(Reading(drive_free_gb=free, drive_total_gb=total)) is not None) == stops


@pytest.mark.parametrize("total", [8, 64, 256, 1000, None])
def test_a_phone_keeps_two_gigabytes_at_every_level(clock, total):
    limits = installed()["watchdog"]
    for wanted in ("light", "heavy"):
        tier = drive_tier("android", wanted)
        assert drive_floor_gb(limits, total, tier) == 2 and drive_tier("linux", wanted) == wanted
        for free, stops in ((2, False), (1.9, True)):
            dog = Watchdog(limits, clock, tier)
            assert (dog.see(Reading(drive_free_gb=free, drive_total_gb=total)) is not None) == stops


def test_this_laptops_full_drive_no_longer_stops_a_run(clock):
    """171 of 1,500 GB usable: under the old rule of 15% every run ended here."""
    reading = Reading(drive_free_gb=171, drive_total_gb=1500)
    for tier in ("light", "heavy"):
        assert Watchdog(installed()["watchdog"], clock, tier).see(reading) is None


def feed_heat(dog, clock, temp: float, seconds: float, device: str = "gpu0") -> str | None:
    end = clock.now + seconds
    while True:
        reason = dog.see(Reading(device=device, temp_c=temp, temp_limit_c=87))
        if clock.now >= end or reason:
            return reason
        clock.now = min(end, clock.now + 1)


def test_heat_stops_after_5_seconds_at_the_limit(dog, clock):
    assert feed_heat(dog, clock, 87, 4.99) is None
    clock.now += 0.01
    assert "heat limit for 5 s" in dog.see(Reading(device="gpu0", temp_c=87, temp_limit_c=87))


def test_short_peaks_at_the_limit_of_an_intel_chip_never_stop(dog, clock):
    """Turbo runs into 97 to 100 °C again and again, but never 5 seconds without a break."""
    for _ in range(50):
        for temp in (100, 100, 100, 100, 97):
            assert dog.see(Reading(device="cpu", temp_c=temp, temp_limit_c=100)) is None
            clock.now += 1


@pytest.mark.parametrize("temp, stops", [(97.9, False), (98, True), (103, True)])
def test_close_to_the_shutdown_it_stops_at_once(dog, temp, stops):
    reason = dog.see(Reading(device="gpu0", temp_c=temp, temp_limit_c=97, shutdown_c=100))
    assert (reason is not None and "below its shutdown" in reason) == stops


def test_heat_just_below_the_limit_never_stops(dog, clock):
    assert feed_heat(dog, clock, 86.9, 60) is None


def test_a_short_cool_moment_starts_the_count_again(dog, clock):
    assert feed_heat(dog, clock, 90, 4) is None
    assert feed_heat(dog, clock, 80, 1) is None
    assert feed_heat(dog, clock, 90, 4) is None


def test_a_cool_chip_does_not_hide_a_hot_one(dog, clock):
    for _ in range(5):
        dog.see(Reading(device="gpu0", temp_c=90, temp_limit_c=87))
        dog.see(Reading(device="cpu", temp_c=50, temp_limit_c=100))
        clock.now += 1
    assert "gpu0" in dog.see(Reading(device="gpu0", temp_c=90, temp_limit_c=87))


def test_silence_stops_the_run(dog, clock):
    clock.now += 2.99
    assert dog.look() is None
    clock.now += 0.01
    assert dog.look() == "no sensor reading for 3 s"


def test_a_reading_that_comes_too_late_does_not_undo_the_stop(dog, clock):
    clock.now += 3
    assert dog.see(CALM) == "no sensor reading for 3 s"
    assert dog.see(CALM) == "no sensor reading for 3 s"


def test_empty_readings_are_silence(dog, clock):
    for _ in range(3):
        clock.now += 1
        reason = dog.see(Reading(temp_c=math.nan, charge_pct=None))
    assert reason == "no sensor reading for 3 s"


def test_a_lost_temperature_stops_although_other_readings_go_on(dog, clock):
    dog.see(CALM)
    without_heat = Reading(memory_free_gb=16, memory_total_gb=32)
    for _ in range(2):
        clock.now += 1
        assert dog.see(without_heat) is None
    clock.now += 1
    assert "temperature" in dog.see(without_heat)


GPU = Reading(device="gpu0", temp_c=45, temp_limit_c=87)
HOST_ONLY = Reading(device="cpu", temp_c=60, temp_limit_c=100, memory_free_gb=16, memory_total_gb=32)


def wait(dog, clock, seconds: int, reading: Reading = HOST_ONLY) -> str | None:
    """Lets the time pass while only this reading comes in, once a second."""
    reason = None
    for _ in range(seconds):
        clock.now += 1
        reason = dog.see(reading)
    return reason


def test_an_active_graphics_chip_that_goes_silent_stops_the_run(dog, clock):
    dog.set_active(["gpu0"])
    dog.see(GPU)
    assert wait(dog, clock, 2) is None
    assert wait(dog, clock, 1) == "temperature of gpu0 missing for 3 s"


def test_an_idle_graphics_chip_may_sleep_during_a_processor_test(dog, clock):
    dog.see(GPU)
    dog.set_active([])
    assert wait(dog, clock, 600) is None
    dog.set_active(["ssd0"])
    assert wait(dog, clock, 600) is None


def test_the_host_must_not_go_silent_whatever_is_active(dog, clock):
    dog.set_active(["gpu0"])
    dog.see(HOST_ONLY)
    assert wait(dog, clock, 3, GPU) == "temperature of cpu missing for 3 s"


def test_a_chip_that_wakes_up_for_its_test_gets_time_to_answer(dog, clock):
    dog.see(GPU)
    wait(dog, clock, 600)
    dog.set_active(["gpu0"])
    assert wait(dog, clock, 2) is None
    dog.set_active(["gpu0"])                # naming it again doesn't start the count again
    assert wait(dog, clock, 1) == "temperature of gpu0 missing for 3 s"


def test_after_its_test_a_chip_may_sleep_again(dog, clock):
    dog.set_active(["gpu0"])
    dog.see(GPU)
    dog.set_active([])
    assert wait(dog, clock, 60) is None


def test_heat_stops_the_run_on_an_idle_chip_too(dog, clock):
    dog.set_active([])
    assert "gpu0" in feed_heat(dog, clock, 90, 5)


def test_a_gap_in_the_readings_does_not_count_as_heat(dog, clock):
    hot = Reading(device="gpu0", temp_c=90, temp_limit_c=87)
    dog.see(hot)
    wait(dog, clock, 60)
    assert dog.see(hot) is None
    for _ in range(4):
        assert wait(dog, clock, 1) is None and dog.see(hot) is None
    wait(dog, clock, 1)
    assert "gpu0 at its own heat limit" in dog.see(hot)


def test_planted_readings_count_neither_as_danger_nor_as_a_sign_of_life(dog, clock):
    spike = Reading(temp_c=200, temp_limit_c=87, lid_closed=True, planted=True)
    for phase in ("detector", "plant"):
        assert dog.see(spike, phase) is None
    clock.now += 3
    assert dog.see(spike, "plant") == "no sensor reading for 3 s"


def test_a_planted_reading_in_a_real_phase_is_an_error(dog):
    with pytest.raises(PlantedInRealPhase):
        dog.see(Reading(temp_c=50, planted=True), "real")


def test_the_limits_are_data(clock):
    limits = {**installed()["watchdog"], "battery_min_pct": 20}
    assert Watchdog(limits, clock).see(Reading(charge_pct=30, on_mains=False)) is None


def test_after_a_stop_one_event_and_no_verdict_for_the_rest(dog, tmp_path):
    catalog = installed()
    adapter = MockReplay(catalog, story={})
    with Recorder(tmp_path, RUN_ID, metric_names(catalog)) as recorder:
        recorder.begin()
        for line in detector_lines():
            recorder.measure("detector", None, line["metrics"], line["fault_class"])
        recorder.measure("plant", "CPU-02", adapter.plant("CPU-02").metrics, "BITFLIP")
        recorder.measure("real", "CPU-02", as_metrics(CLEAN["CPU-02"]), coverage="1 s")
        recorder.measure("plant", "RAM-01", adapter.plant("RAM-01").metrics, "BITFLIP")
        with pytest.raises(ValueError, match="nothing stopped"):
            dog.record_stop(recorder, ["RAM-01"])
        dog.see(Reading(lid_closed=True))
        dog.record_stop(recorder, ["RAM-01", "MIX-01"], running="RAM-01")
        dog.record_stop(recorder, ["RAM-01", "MIX-01"], running="RAM-01")
        recorder.end()
    telemetry, lines = read_run(tmp_path)
    events = [line for line in telemetry if line["kind"] == "event"]
    assert [(event["event"], event["detail"]) for event in events] == [("WATCHDOG_ABORT", "the lid is closed")]
    result = judge(catalog, lines, events)
    assert [(test["id"], test["status"], test["reason_code"]) for test in result["tests"]] == [
        ("CPU-02", "OK", None), ("RAM-01", "NOT_CHECKED", "WATCHDOG_ABORT"),
        ("MIX-01", "NOT_CHECKED", "WATCHDOG_ABORT")]
    assert exit_code(result, lines, events) == 3
    replay = bundle.replay(bundle.build(tmp_path, installed_bytes(), MACHINE, "L2_PART"))
    assert replay.difference is None and replay.report["run"]["exit_code"] == 3
