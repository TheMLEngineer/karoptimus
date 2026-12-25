"""The runner with a machine that doesn't exist. The real machine is in test_hardware.py."""

import json

import pytest
from conftest import unverified_faults
from stand_in import StandIn, refuse, unnoticed, work_until_stopped

from karoptimus.adapters.base import Probe
from karoptimus.engine import bundle, runner
from karoptimus.engine.history import History
from karoptimus.registry.load import ids_for_level, installed

L1 = ids_for_level(installed(), "L1_SMOKE")


@pytest.fixture
def history(tmp_path) -> History:
    return History(tmp_path / "state" / "history.json")


def statuses(finished) -> dict:
    return {test["id"]: (test["status"], test.get("reason_code")) for test in finished.result.report["tests"]}


def lines_of(finished, name: str) -> list[dict]:
    return [json.loads(line) for line in bundle._unpack(finished.data)[name].splitlines()]


def test_a_whole_level_from_the_faults_to_the_replay(history):
    adapter = StandIn()
    finished = runner.run(adapter, "L1_SMOKE", history=history)
    report = finished.result.report
    assert set(statuses(finished)) == set(L1) and adapter.asked[0] == "SSD-01"
    assert report["detector_proof"]["verified"] and report["run"]["exit_code"] == 0
    assert report["telemetry"]["loop_hz"] == 10 and report["run"]["ended_utc"]
    assert bundle.replay(finished.data).difference is None
    phases = [(line["phase"], line["test_id"]) for line in lines_of(finished, "measurements.jsonl")]
    assert phases[:4] == [("detector", None)] * 4
    for test_id in L1:
        assert phases.index(("plant", test_id)) < phases.index(("real", test_id))
    telemetry = lines_of(finished, "telemetry.jsonl")
    assert [line["seq"] for line in telemetry] == list(range(len(telemetry)))


def test_an_unverified_detector_runs_no_test_at_all(history):
    adapter = StandIn()
    finished = runner.run(adapter, "L1_SMOKE", history=history, plant_all=unverified_faults)
    report = finished.result.report
    assert adapter.asked == [] and set(statuses(finished).values()) == {("NOT_CHECKED", "PLANT_MISSED")}
    assert (report["run"]["exit_code"], report["verdict"]["status"], report["verdict"]["ai_setup"]) == (
        2, "NOT_CHECKED", "blocked")
    assert history.runs == []


def test_a_missed_plant_gives_no_verdict(history):
    finished = runner.run(StandIn(actions={"GPU-01": unnoticed("GPU-01")}), "L1_SMOKE", history=history)
    assert statuses(finished)["GPU-01"] == ("NOT_CHECKED", "PLANT_MISSED")
    assert statuses(finished)["VRAM-02"] == ("OK", None)


def test_a_reason_and_the_values_that_were_measured_all_the_same(history):
    value = [{"name": "clock_skew_abs_s", "value": 0.2, "unit": "s"}]
    finished = runner.run(StandIn(actions={"SYS-06": refuse("NO_BASELINE", "first day", value),
                                           "SYS-01": refuse("USER_SKIPPED")}), "L1_SMOKE", history=history)
    assert statuses(finished)["SYS-06"] == ("NOT_CHECKED", "NO_BASELINE")
    assert statuses(finished)["SYS-01"] == ("NOT_CHECKED", "USER_SKIPPED")
    entry = next(test for test in finished.result.report["tests"] if test["id"] == "SYS-06")
    assert entry["metrics"] == value
    assert any(line.get("detail") == "first day" for line in lines_of(finished, "telemetry.jsonl"))


def test_a_test_that_breaks_off_does_not_take_the_others_with_it(history):
    def broken(context):
        raise OSError("the card is gone")
    finished = runner.run(StandIn(actions={"VRAM-02": broken}), "L1_SMOKE", history=history)
    assert statuses(finished)["VRAM-02"] == ("NOT_CHECKED", "NO_SENSOR")
    assert len([status for status, _ in statuses(finished).values() if status != "NOT_CHECKED"]) == 13
    details = [line.get("detail", "") for line in lines_of(finished, "telemetry.jsonl")]
    assert "the test broke off: OSError: the card is gone" in details


def test_on_battery_every_speed_verdict_waits(history):
    adapter = StandIn(waits=True)
    finished = runner.run(adapter, "L1_SMOKE", history=history)
    waiting = {test_id for test_id, status in statuses(finished).items() if status[1] == "ON_BATTERY"}
    assert waiting == {"CPU-04", "VRAM-04", "AI-01"} and not waiting & set(adapter.asked)


def test_the_watchdog_ends_a_test_in_the_middle_of_its_work(history):
    def overheat(context):
        adapter.temp_c = 100.0
        work_until_stopped(context)
    adapter = StandIn(actions={"GPU-01": overheat})
    finished = runner.run(adapter, "L1_SMOKE", history=history)
    report = finished.result.report
    assert (report["run"]["exit_code"], report["verdict"]["ai_setup"]) == (3, "blocked")
    assert statuses(finished)["SSD-01"] == ("OK", None)         # finished before the stop
    assert statuses(finished)["GPU-01"] == ("NOT_CHECKED", "WATCHDOG_ABORT")
    assert set(statuses(finished)) == set(L1)                   # the rest is named, not forgotten
    assert "PCIE-01" not in adapter.asked and history.runs == []


def test_dead_sensors_stop_the_run(history):
    def go_blind(context):
        adapter.sources_dead = True
        work_until_stopped(context)

    class Blind(StandIn):
        sources_dead = False

        def sources(self):
            source = super().sources()[0]
            read = source.read
            source.read = lambda: None if self.sources_dead else read()
            return [source]
    adapter = Blind(actions={"CPU-04": go_blind})
    assert runner.run(adapter, "L1_SMOKE", history=history).result.report["run"]["exit_code"] == 3


def test_without_a_graphics_chip_the_stand_ins_run(history):
    adapter = StandIn(graphics=False)
    runner.run(adapter, "L1_SMOKE", history=history)
    assert {"CPU-02", "RAM-05", "RAM-01", "RAM-04"} <= set(adapter.asked) and "GPU-01" not in adapter.asked


def test_only_a_clean_run_becomes_a_best_day(history):
    runner.run(StandIn(), "L1_SMOKE", history=history)
    assert len(history.runs) == 1 and history.runs[0]["versions"] == {"gpu driver": "1.0"}
    failing = runner.run(StandIn(actions={"CPU-02": lambda context: _plant_twice("CPU-02")}), "L2_PART",
                         "Processor", history=history)
    assert failing.result.report["run"]["exit_code"] == 1 and len(history.runs) == 1


def _plant_twice(test_id: str) -> Probe:
    plant = StandIn().mock.plant(test_id)
    return Probe(plant, plant)


def test_the_history_survives_a_new_start_and_a_damaged_file(history):
    for value in (10.0, 30.0, 20.0, 40.0):
        history.add("2026-12-25T00:00:00Z", {"kernel": "7"}, {"speed": value})
    again = History(history.path)
    assert again.machine_id == history.machine_id and again.last_versions() == {"kernel": "7"}
    assert again.reference("speed") == 30.0 and again.reference("speed", higher_is_better=False) == 20.0
    assert again.reference("nothing") is None
    history.path.write_text("{", encoding="utf-8")
    fresh = History(history.path)
    assert fresh.runs == [] and history.path.with_suffix(".damaged").exists()
