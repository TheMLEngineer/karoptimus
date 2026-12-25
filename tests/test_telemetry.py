"""The sidecar with made-up sources and a clock turned by hand. The real sensors are in test_hardware.py."""

import threading
import time

import pytest
from conftest import RUN_ID

from karoptimus.engine.recorder import Recorder, read_run
from karoptimus.engine.telemetry import Cadence, Look, Source, TelemetrySidecar
from karoptimus.engine.watchdog import Reading, Watchdog
from karoptimus.registry.load import installed, metric_names


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def recorder(tmp_path):
    with Recorder(tmp_path / "run", RUN_ID, metric_names(installed())) as made:
        yield made


def samples(recorder) -> list[dict]:
    return [line for line in read_run(recorder.folder)[0] if line["kind"] == "sample"]


def warm(temp_c: float = 50, device: str = "cpu") -> Look:
    return Look({"temp_c": temp_c}, {"power_w": "PRIVILEGE"}, Reading(device, temp_c=temp_c, temp_limit_c=100))


def test_only_a_changed_value_counts_as_fresh():
    cadence = Cadence()
    assert cadence.look({"temp_c": 50}, 0.0) == (True, None)        # nobody knows the period yet
    assert cadence.look({"temp_c": 50}, 0.1) == (False, None)
    assert cadence.look({"temp_c": 51}, 0.5) == (True, 500.0)
    assert cadence.look({"temp_c": 51}, 0.6) == (False, 500.0)
    assert cadence.look({"temp_c": 50}, 1.0) == (True, 500.0)       # back to an old value is a change, too


def test_the_period_is_that_of_the_source_and_not_ours(recorder, clock):
    """Asked 10 times a second, a source that refreshes once a second says so."""
    start = clock.now
    slow = Source("fake", "cpu", lambda: warm(50 + int(clock.now - start + 1e-6)))
    sidecar = TelemetrySidecar(recorder, Watchdog(installed()["watchdog"], clock), [slow], 10, clock)
    for _ in range(50):
        sidecar.ask_all()
        clock.now += 0.1
    lines = samples(recorder)
    assert len(lines) == 50 and sum(line["fresh"] for line in lines) == 5
    assert lines[-1]["period_ms"] == pytest.approx(1000, abs=1)
    assert lines[0]["missing"] == {"power_w": "PRIVILEGE"}


def test_a_slow_source_is_asked_less_often(recorder, clock):
    asked = []
    source = Source("fake", "ssd0", lambda: asked.append(clock.now) or warm(device="ssd0"), every_s=1)
    sidecar = TelemetrySidecar(recorder, Watchdog(installed()["watchdog"], clock), [source], 10, clock)
    for _ in range(31):
        sidecar.ask_all()
        clock.now += 0.1
    assert 3 <= len(asked) <= 4


def test_a_sleeping_device_leaves_no_line_and_no_stop(recorder, clock):
    dog = Watchdog(installed()["watchdog"], clock)
    sidecar = TelemetrySidecar(recorder, dog, [Source("fake", "cpu", warm), Source("fake", "gpu0", lambda: None)], 10,
                               clock)
    for _ in range(100):
        sidecar.ask_all()
        clock.now += 0.1
    assert dog.reason is None
    assert {line["device"] for line in samples(recorder)} == {"cpu"}


@pytest.mark.parametrize("active, stops", [({"gpu0"}, True), (set(), False)])
def test_a_card_that_dies_stops_the_run_only_under_load(recorder, clock, active, stops):
    alive = [True]

    def card() -> Look:
        if not alive[0]:
            raise OSError("the card fell off the bus")
        return warm(device="gpu0")
    dog = Watchdog(installed()["watchdog"], clock)
    sidecar = TelemetrySidecar(recorder, dog, [Source("fake", "cpu", warm), Source("fake", "gpu0", card)], 10, clock)
    dog.set_active(active)
    sidecar.ask_all()
    alive[0] = False
    for _ in range(40):
        clock.now += 0.1
        sidecar.ask_all()
    assert (dog.reason is not None) is stops
    events = [line for line in read_run(recorder.folder)[0] if line["kind"] == "event"]
    assert [event["detail"] for event in events] == ["fake for gpu0 gave OSError"]      # once, not 40 times


def test_heat_from_a_source_reaches_the_watchdog(recorder, clock):
    dog = Watchdog(installed()["watchdog"], clock)
    sidecar = TelemetrySidecar(recorder, dog, [Source("fake", "cpu", lambda: warm(100))], 10, clock)
    for _ in range(49):
        sidecar.ask_all()
        clock.now += 0.1
    assert dog.reason is None
    for _ in range(3):
        sidecar.ask_all()
        clock.now += 0.1
    assert dog.reason == "cpu at its own heat limit for 5 s"


def test_a_test_can_look_back_at_its_own_time(recorder, clock):
    sidecar = TelemetrySidecar(recorder, Watchdog(installed()["watchdog"], clock),
                               [Source("fake", "cpu", lambda: warm(clock.now))], 10, clock)
    sidecar.ask_all()
    clock.now = 200.0
    start = sidecar.now()
    sidecar.ask_all()
    assert sidecar.since(start, "cpu") == [{"temp_c": 200.0}] and sidecar.since(start, "gpu0") == []


def test_the_thread_asks_at_its_rate_and_names_the_test(recorder):
    dog = Watchdog(installed()["watchdog"])
    count = iter(range(10_000))
    with TelemetrySidecar(recorder, dog, [Source("fake", "cpu", lambda: warm(next(count)))], 20) as sidecar:
        sidecar.test_id = "CPU-04"
        time.sleep(1)
    lines = samples(recorder)
    assert 10 <= len(lines) <= 23       # 20 per second, with room for a busy machine
    assert lines[0]["test_id"] is None and lines[-1]["test_id"] == "CPU-04"
    assert not any(thread.name == "telemetry" for thread in threading.enumerate())


def test_a_broken_recorder_ends_the_thread_and_leaves_the_reason(recorder):
    with TelemetrySidecar(recorder, Watchdog(installed()["watchdog"]), [Source("fake", "cpu", warm)], 50) as sidecar:
        sidecar._sources[0].name = 7        # no text, so the schema refuses the line
        sidecar._cadence["7cpu"], sidecar._due["7cpu"] = Cadence(), 0.0
        for _ in range(100):
            if sidecar.error:
                break
            time.sleep(0.02)
    assert sidecar.error is not None
