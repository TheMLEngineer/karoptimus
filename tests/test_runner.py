"""The runner, driven by a made-up machine. No hardware needed."""

import importlib
import json
import sys

import pytest

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.engine import bundle, faults, runner
from karoptimus.engine.history import History
from karoptimus.engine.roofline import Load
from karoptimus.engine.telemetry import Look, Source
from karoptimus.engine.watchdog import Reading
from karoptimus.shells import live
from karoptimus.shells.cli import main


def count(name, value, unit="count"):
    return Measurement([metric(name, value, unit)], 1, "made up", simulated=True)


class Machine:
    """Answers from a table. A callable in the table is called with the run."""
    name, platform = "stand-in", "linux"

    def __init__(self, answers, heat=50.0, battery=False):
        self.answers, self.heat, self.battery, self.run, self.asked = answers, heat, battery, None, []

    def attach(self, run):
        self.run = run

    def sources(self):
        def ask():
            return Look({"temp_c": self.heat}, {}, (Reading("cpu", self.heat, 100.0),))
        return [Source("stand-in", "cpu", ask)]

    def describe(self):
        return {"os": "made up", "cpu": "made up", "ram_gb": 1, "gpus": [], "drivers": {}}

    def limits(self):
        return {"cpu": 100.0}

    def versions(self):
        return {"driver": "1"}

    def has_graphics(self):
        return True

    speed_waits = "the charger isn't connected"

    def speed_must_wait(self):
        return self.battery

    def order(self, test_ids):
        return test_ids

    def loads(self, test_id):
        return ()

    def probe(self, test_id):
        self.asked.append(test_id)
        answer = self.answers[test_id]
        if isinstance(answer, Exception):
            raise answer
        return answer(self.run) if callable(answer) else answer


GOOD = {"CPU-02": Found(count("mismatches", 1), count("mismatches", 0)),
        "CPU-03": Found(count("mismatches", 1), count("mismatches", 0))}


@pytest.fixture
def go(tmp_path):
    def start(machine, only=("CPU-02", "CPU-03"), **more):
        history = History(tmp_path / "pulse.db")
        return runner.run(machine, "L2_PART", "Processor", only=list(only), history=history, **more).replay, history
    return start


def statuses(replay):
    return {test["id"]: (test["status"], test.get("reason_code")) for test in replay.report["tests"]}


def test_a_good_run_replays_and_goes_into_the_history(go):
    replay, history = go(Machine(GOOD))
    assert replay.difference is None and replay.report["run"]["exit_code"] == 0
    assert statuses(replay) == {"CPU-02": ("OK", None), "CPU-03": ("OK", None)}
    assert [run["clean"] for run in history.runs] == [True]
    assert replay.report["machine"]["id"] == history.machine_id


def test_no_test_claims_more_time_than_it_took(go):
    long = Measurement(count("mismatches", 0).metrics, 900, "made up", simulated=True)
    replay, _ = go(Machine(GOOD | {"CPU-02": Found(count("mismatches", 1), long)}))
    assert replay.report["tests"][0]["seconds"] < 5 and "900" not in replay.report["verdict"]["line"]


def test_a_sleeping_detector_stops_everything_before_the_first_test(go):
    def blind():
        planted = faults.plant_all()
        planted[0].metrics[0]["value"] = 0
        return planted
    machine = Machine(GOOD)
    replay, history = go(machine, plant_all=blind)
    top = replay.report["verdict"]
    assert (replay.report["run"]["exit_code"], top["status"], top["ai_setup"]) == (2, "NOT_CHECKED", "blocked")
    assert machine.asked == [] and history.runs == []


def test_a_missed_plant_takes_the_verdict_away(go):
    replay, _ = go(Machine(GOOD | {"CPU-02": Found(count("mismatches", 0), count("mismatches", 0))}))
    assert statuses(replay)["CPU-02"] == ("NOT_CHECKED", "PLANT_MISSED")


def test_a_broken_test_is_never_an_ok_and_does_not_cost_the_others(go):
    replay, _ = go(Machine(GOOD | {"CPU-02": ZeroDivisionError("oh")}))
    assert statuses(replay) == {"CPU-02": ("NOT_CHECKED", "NO_SENSOR"), "CPU-03": ("OK", None)}


def test_a_reason_and_its_values_stay_on_record(go):
    told = NotChecked("NO_BASELINE", "first day", [metric("mismatches", 7, "count")])
    replay, _ = go(Machine(GOOD | {"CPU-02": told}))
    test = replay.report["tests"][0]
    assert test["reason_code"] == "NO_BASELINE" and test["metrics"][0]["value"] == 7
    assert test["coverage"] == "first day"          # in words too, so nobody has to look a code up


def test_too_much_heat_stops_the_run_and_every_open_test_says_so(go):
    def wait(run):
        import time
        while True:
            run.go_on()
            time.sleep(0.01)
    machine = Machine(GOOD | {"CPU-02": wait}, heat=101.0)
    runner_limits = dict(runner.registry.installed()["watchdog"], temp_hold_s=0.3)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runner, "Watchdog", lambda limits, **_: importlib.import_module(
            "karoptimus.engine.watchdog").Watchdog(runner_limits))
        replay, history = go(machine)
    assert replay.report["run"]["exit_code"] == 3
    assert set(statuses(replay).values()) == {("NOT_CHECKED", "WATCHDOG_ABORT")}
    assert replay.report["verdict"]["ai_setup"] == "blocked"
    assert machine.asked == ["CPU-02"] and not history.runs[0]["clean"]


def test_speed_waits_for_mains(go):
    machine = Machine({"CPU-05": ZeroDivisionError("must not be asked")}, battery=True)
    replay, _ = go(machine, only=["CPU-05"])
    assert statuses(replay) == {"CPU-05": ("NOT_CHECKED", "ON_BATTERY")} and machine.asked == []


def test_a_ratio_without_its_raw_values_is_our_own_error(go):
    bare = count("slowest_core_ratio", 1.0, "ratio")
    with pytest.raises(runner.RawValueMissing, match="median_core_s"):
        go(Machine({"CPU-05": Found(bare, bare)}), only=["CPU-05"])


@pytest.mark.parametrize("warning, allowed", [(0, True), (1, False)])
def test_a_damaged_drive_forbids_all_writes(go, warning, allowed):
    def record(warnings):
        return Measurement([metric("critical_warning", warnings, "count"), metric("media_errors", 0, "count"),
                            metric("spare_margin_pct", 90, "%"), metric("percentage_used", 1, "%")], 1, "made up")
    machine = Machine({"SSD-01": Found(record(1), record(warning))})
    go(machine, only=["SSD-01"])
    assert machine.run.writes_allowed is allowed


def test_the_history_keeps_only_clean_runs_as_reference(tmp_path):
    history = History(tmp_path / "deep/pulse.db")
    for clean, value in ((True, 10.0), (False, 99.0), (True, 12.0)):
        history.add("2026-12-25T00:00:00Z", clean, {"x": value}, {"driver": "1"})
    again = History(tmp_path / "deep/pulse.db")
    assert again.machine_id == history.machine_id
    assert again.reference("x") == 12.0 and again.reference("x", higher_is_better=False) == 10.0
    assert again.reference("y") is None
    (tmp_path / "deep/pulse.db").write_text("{broken", encoding="utf-8")
    assert History(tmp_path / "deep/pulse.db").runs == []
    assert (tmp_path / "deep/pulse.db.broken-1").read_text(encoding="utf-8") == "{broken"


def test_the_history_finds_the_speed_of_a_model_of_the_other_class(tmp_path):
    history = History(tmp_path / "pulse.db")
    assert history.other_speed(0.4) is None
    for clean, weights, tok_s in ((True, 0.4, 500.0), (True, 2.4, 140.0), (True, 2.4, 90.0), (True, 2.4, 142.0),
                                  (True, 2.4, 141.0), (True, 2.0, 170.0), (False, 9.0, 10.0)):
        history.add("2026-12-26T00:00:00Z", clean, {}, {}, "SETUP",
                    {"speed": Load(weights).point("a", tok_s, 500.0)})
    history.add("2026-12-26T00:00:00Z", True, {}, {}, "L1_SMOKE", {})
    again = History(tmp_path / "pulse.db")
    assert again.other_speed(0.4) == (Load(2.4), 141.0)     # the largest clean one, the middle of its last three
    assert again.other_speed(2.0) == (Load(0.4), 500.0)


@pytest.fixture
def small_machine(tmp_path, monkeypatch):
    """The command line on a made-up machine, on which few tests run."""
    cli = sys.modules["karoptimus.shells.cli"]
    machine = Machine(GOOD | {test_id: NotChecked("NO_SENSOR") for test_id in
                              ("CPU-01", "CPU-04", "CPU-05", "CPU-06")})
    machine.close = lambda: None
    monkeypatch.setattr(cli, "this_machine", lambda: machine)
    monkeypatch.setenv("KAROPTIMUS_STATE", str(tmp_path / "state"))
    if hasattr(cli.os, "geteuid"):
        monkeypatch.setattr(cli.os, "geteuid", lambda: 1000)


def test_the_report_says_whether_a_window_asked(small_machine, tmp_path):
    words, window = ["run", "--level", "l2", "--part", "cpu", "--bundle"], live.Inside(lambda news: None)
    assert main([*words, str(tmp_path / "typed.zip")]) == main([*words, str(tmp_path / "window.zip")], window) == 0
    told = [bundle.replay((tmp_path / name).read_bytes()).report["run"]["front_end"]
            for name in ("typed.zip", "window.zip")]
    assert told == ["cli", "gui"]


def test_the_command_writes_a_bundle_that_replays(small_machine, tmp_path, capsys):
    out = tmp_path / "new folder" / "run.zip"
    assert main(["run", "--level", "l2", "--part", "cpu", "--json", "--bundle", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["run"]["level"] == "L2_PART"
    assert main(["replay", str(out)]) == 0
    assert "IDENTICAL" in capsys.readouterr().out
    assert main(["run", "--level", "l2", "--part", "cpu", "--bundle", str(out)]) == 4     # never over an old result
    assert main(["run", "--level", "l1", "--part", "cpu"]) == 4
