import time

import pytest

from karoptimus.engine.recorder import Recorder, read_run
from karoptimus.engine.telemetry import PERIOD_S, Freshness, Look, Sidecar, Source
from karoptimus.engine.watchdog import Reading, Watchdog
from karoptimus.registry.load import installed

LIMITS = installed()["watchdog"]
RUN = "7f0c1c1e-0000-4000-8000-000000000001"


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def sidecar(tmp_path, ask, clock=None, **more):
    clock = clock or Clock()
    recorder = Recorder(tmp_path / "run", RUN, [])
    watchdog = Watchdog(LIMITS, clock)
    return Sidecar(recorder, watchdog, [Source("made up", "cpu", ask, **more)], 0.1, clock), recorder, watchdog, clock


def test_long_levels_are_asked_once_a_second_and_all_others_ten_times():
    assert set(PERIOD_S) == set(installed()["levels"])
    assert {level for level, period in PERIOD_S.items() if period == 1.0} == {"L3_SOAK", "L4_BURN_IN"}
    assert set(PERIOD_S.values()) == {0.1, 1.0}


def test_a_value_that_does_not_change_is_not_fresh_and_the_period_is_measured():
    freshness, seen = Freshness(), []
    for beat in range(12):      # asked every 0.1 s, but the source brings something new every 0.3 s
        seen.append(freshness.note({"temp_c": beat // 3}, beat * 0.1))
    assert [fresh for fresh, _ in seen] == [True, False, False] * 4
    assert seen[0][1] is None
    assert seen[-1][1] == pytest.approx(300)


def test_every_look_is_written_with_its_test_and_feeds_the_watchdog(tmp_path):
    side, recorder, watchdog, clock = sidecar(
        tmp_path, lambda: Look({"temp_c": 100.0}, {"power_w": "PRIVILEGE"}, (Reading("cpu", 100.0, 100.0),)))
    side.test_id = "CPU-02"
    for _ in range(70):
        side.look_once()
        clock.now += 0.1
    recorder.close()
    lines, _ = read_run(tmp_path / "run")
    assert len(lines) == 70 and {line["test_id"] for line in lines} == {"CPU-02"}
    assert lines[0]["fresh"] and not lines[1]["fresh"]
    assert lines[0]["missing"] == {"power_w": "PRIVILEGE"}
    assert "heat limit" in watchdog.reason
    assert len(side.since(clock.now - 1.05, "cpu")) == 10


def test_a_slow_source_is_asked_less_often(tmp_path):
    asked = []
    side, recorder, _, clock = sidecar(tmp_path, lambda: asked.append(1) or Look(), every_s=1.0)
    for _ in range(30):
        side.look_once()
        clock.now += 0.1
    recorder.close()
    assert len(asked) == 3


def test_the_beat_keeps_its_time_and_an_error_never_goes_unnoticed(tmp_path):
    def ask():
        if len(asked) >= 5:
            raise OSError("the sensor is gone")
        asked.append(time.monotonic())
        return Look({"temp_c": 50.0})
    asked = []
    recorder = Recorder(tmp_path / "run", RUN, [])
    side = Sidecar(recorder, Watchdog(LIMITS), [Source("made up", "cpu", ask)], 0.05)
    with side:
        time.sleep(0.6)
    recorder.close()
    assert len(asked) == 5
    assert asked[-1] - asked[0] >= 0.15
    with pytest.raises(RuntimeError, match="the sensor is gone"):
        side.check()
