"""Step 22: is this machine as good as on its best day? The table, the history, the 30 seconds and the autostart."""

import json
import sqlite3
import statistics
import sys
import time
from types import SimpleNamespace

import pytest

from karoptimus.adapters.base import Found, NotChecked, metric
from karoptimus.adapters.shared.probes import past
from karoptimus.engine import autostart, bundle, pulse, runner
from karoptimus.engine.history import History
from tests.test_runner import Machine, count

VERSIONS = {"gpu": "595.1", "kernel": "7.0"}
STEADY = [500.0, 510.0, 490.0, 505.0, 495.0, 500.0, 512.0, 488.0, 503.0, 497.0]


def day(speed=500.0, drift=(), versions=VERSIONS, clean=True, model="tiny", **facts):
    known = {"model": model, "chip": "RTX", "layers_on_card": 25, "temp0_answer": "aa", "drift": list(drift)}
    return {"level": "PULSE", "clean": clean, "versions": versions, "values": {"pulse_tok_s": speed},
            "facts": known | facts}


def table(days, speed=500.0, chip="RTX", layers=25, canary="aa", versions=VERSIONS):
    tests = [{"id": "AI-01", "metrics": [metric("tok_s", speed, "tok/s")]},
             {"id": "SYS-01", "metrics": [metric("chip_in_use", chip, "text"),
                                          metric("layers_on_card", layers, "count")]}]
    return pulse.compare(pulse.check(pulse.known(days, "tiny", versions, canary)), tests)


def row(rows, what):
    return next(row for row in rows if row["what"] == what)


# ---- The table ----

def test_the_first_day_has_nothing_to_compare_with():
    rows = table([])
    assert all(entry["z"] is None for entry in rows) and pulse.drift(rows) == []
    assert row(rows, "tok_s") == {"what": "tok_s", "best_day": None, "now": 500.0, "z": None}


@pytest.mark.parametrize("speeds, best", [([500.0], 500.0), ([500.0, 520.0], 520.0), ([500.0, 520.0, 900.0], 520.0),
                                          ([400.0, 500.0, 510.0, 520.0], 510.0)])
def test_the_best_day_is_the_best_one_and_from_three_on_the_middle_of_the_best_three(speeds, best):
    assert row(table([day(speed) for speed in speeds]), "tok_s")["best_day"] == best


@pytest.mark.parametrize("starts", [1, 3, 9])
def test_below_ten_starts_only_the_best_day_counts(starts):
    days = [day() for _ in range(starts)]
    for speed, drifted in ((426.0, []), (424.0, ["tok_s"])):       # 0.85 of 500 is 425
        rows = table(days, speed)
        assert row(rows, "tok_s")["z"] is None and pulse.drift(rows) == drifted


@pytest.mark.parametrize("starts", [10, 30])
def test_from_ten_starts_on_there_is_a_z(starts):
    speeds = (STEADY * 3)[:starts]
    middle = statistics.median(speeds)
    spread = statistics.median(abs(speed - middle) for speed in speeds) / 0.67448975
    entry = row(table([day(speed) for speed in speeds], 470.0), "tok_s")
    assert entry["z"] == round((470.0 - middle) / max(spread, 0.015 * middle), 3)


def test_z_finds_what_the_best_day_would_let_pass():
    days = [day(speed) for speed in STEADY]
    assert pulse.drift(table(days, 480.0)) == []
    rows = table(days, 445.0)
    assert row(rows, "tok_s")["z"] < -3.5 and 445.0 > 0.85 * row(rows, "tok_s")["best_day"]
    assert pulse.drift(rows) == ["tok_s"]


def test_ten_equal_starts_do_not_turn_a_hair_into_an_alarm():
    days = [day(500.0) for _ in range(10)]
    entry = row(table(days, 490.0), "tok_s")
    assert entry["z"] == round(-10 / 7.5, 3) and pulse.drift(table(days, 490.0)) == []
    assert pulse.drift(table(days, 473.0)) == ["tok_s"]       # 3.6 times 1.5%


def test_faster_is_no_drift():
    assert pulse.drift(table([day(speed) for speed in STEADY], 900.0)) == []


@pytest.mark.parametrize("change, name", [({"chip": "UHD"}, "chip"), ({"layers": 12}, "layers_on_card"),
                                          ({"canary": "bb"}, "temp0_answer"),
                                          ({"versions": VERSIONS | {"gpu": "600.0"}}, "gpu")])
def test_each_change_is_named(change, name):
    rows = table([day()], **change)
    assert pulse.drift(rows) == [name] and row(rows, name)["now"] != row(rows, name)["best_day"]


def test_a_new_kernel_is_listed_and_is_no_drift():
    rows = table([day()], versions=VERSIONS | {"kernel": "7.1"})
    assert row(rows, "kernel") == {"what": "kernel", "best_day": "7.0", "now": "7.1", "z": None}
    assert pulse.drift(rows) == []


def test_a_drift_is_never_the_new_normal():
    slow = [day()] + [day(200.0, drift=["tok_s"]) for _ in range(20)]
    assert pulse.drift(table(slow, 200.0)) == ["tok_s"]
    other = [day()] + [day(drift=["temp0_answer"], temp0_answer="bb") for _ in range(5)]
    assert pulse.drift(table(other, canary="bb")) == ["temp0_answer"]


def test_after_a_new_driver_another_answer_is_named_once():
    new = VERSIONS | {"gpu": "600.0"}
    days = [day(), day(drift=["temp0_answer", "gpu"], temp0_answer="bb", updated=True, versions=new)]
    assert pulse.drift(table(days, canary="bb", versions=new)) == []


def test_accept_starts_anew():
    days = [*[day(900.0) for _ in range(5)], {"level": "PULSE", "clean": False, "versions": {}, "values": {},
                                              "facts": {"accept": True}}]
    assert row(table(days), "tok_s")["best_day"] is None
    assert row(table([*days, day(500.0)]), "tok_s")["best_day"] == 500.0


def test_other_models_long_runs_and_unclean_ones_do_not_count():
    days = [day(900.0, model="other"), day(900.0, clean=False), day(900.0) | {"level": "L1_SMOKE"}, day(500.0)]
    assert row(table(days), "tok_s")["best_day"] == 500.0


@pytest.mark.parametrize("damage", [{"speeds": [float("nan")]}, {"speeds": [-1.0]}, {"speeds": [True]}, {"extra": 1},
                                    {"chip": 5}, {"changed": {"gpu": ["1"]}}, {"now": {}}, {"schema_version": "9"},
                                    {"speeds": [1.0] * 61}])
def test_a_strange_file_about_the_past_is_refused(damage):
    with pytest.raises(ValueError):
        pulse.check(pulse.known([day()], "tiny", VERSIONS, "aa") | damage)


# ---- Which part to test again ----

@pytest.mark.parametrize("drifted, hot, parts", [
    (["gpu"], False, ["SYS"]), (["chip"], False, ["SYS"]), (["layers_on_card"], False, ["VRAM"]),
    (["temp0_answer"], False, ["GPU", "AI"]), (["tok_s"], True, ["COOL"]), (["tok_s"], False, ["PCIE", "VRAM"]),
    (["tok_s", "layers_on_card", "chip", "gpu"], False, ["PCIE", "VRAM", "SYS"]), ([], True, [])])
def test_only_the_parts_that_could_explain_it(drifted, hot, parts):
    assert pulse.retest(drifted, hot) == parts


def test_every_route_leads_to_a_part_of_the_catalog():
    cli = sys.modules["karoptimus.shells.cli"]
    for part in pulse.retest(list(pulse.WATCHED), True) + pulse.retest(["tok_s"], False):
        assert cli._part(part)


@pytest.mark.parametrize("values, hot", [({"temp_c": 70, "throttle": ["POWER_CAP"]}, False), ({"temp_c": 84}, True),
                                         ({"temp_c": 70, "throttle": ["THERMAL"]}, True), ({}, False)])
def test_heat_is_read_from_the_telemetry(values, hot):
    assert pulse.was_hot([{"kind": "sample", "device": "gpu0", "values": values},
                          {"kind": "sample", "device": "cpu", "values": {"temp_c": 99}}]) is hot


# ---- A whole Pulse ----

def beating(run_at=500.0, canary="aa", chip="RTX", layers=25, wait_s=0.0):
    def placed(run):
        run.facts |= {"model": "tiny", "chip": chip, "layers_on_card": layers}
        raise NotChecked("NO_SENSOR", "", [metric("chip_in_use", chip, "text"),
                                           metric("layers_on_card", layers, "count")])

    def said(run):
        run.facts["temp0_answer"] = canary
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            run.go_on()
        return Found(count("distinct_outputs", 2), count("distinct_outputs", 1))

    def wrote(run):
        run.go_on()
        raise NotChecked("NO_BASELINE", "", [metric("tok_s", run_at, "tok/s")])
    return Machine({"SYS-01": placed, "SYS-06": NotChecked("NO_BASELINE"), "AI-02": said, "AI-01": wrote})


@pytest.fixture
def beat(tmp_path):
    def once(**more):
        history = History(tmp_path / "pulse.db")
        return runner.run(beating(**more), "PULSE", history=history), history
    return once


def test_a_pulse_replays_with_its_table(beat):
    done, history = beat()
    assert done.replay.difference is None and done.replay.report["run"]["level"] == "PULSE"
    assert {entry["what"] for entry in done.replay.report["pulse_diff"]} >= {"tok_s", "chip", "temp0_answer"}
    assert history.runs[-1]["level"] == "PULSE" and history.runs[-1]["facts"]["drift"] == []


def test_a_changed_table_is_noticed(beat):
    done, _ = beat()
    files = bundle._unpack(done.data)
    report = json.loads(files[bundle.REPORT])
    report["pulse_diff"][0]["best_day"] = 1.0
    files[bundle.REPORT] = (json.dumps(report, indent=1, ensure_ascii=False) + "\n").encode()
    files[bundle.MANIFEST] = bundle._manifest(files, report["run"]["app_version"])
    assert "pulse_diff" in bundle.replay(bundle._pack(files)).difference


def test_another_answer_on_the_next_day_is_a_drift(beat):
    beat()
    done, history = beat(canary="bb")
    assert pulse.drift(done.replay.report["pulse_diff"]) == ["temp0_answer"]
    assert history.runs[-1]["facts"]["drift"] == ["temp0_answer"]


def test_the_time_is_a_hard_limit(beat, monkeypatch):
    monkeypatch.setattr(runner, "PULSE_WORK_S", 0.3)
    begun = time.monotonic()
    done, _ = beat(wait_s=60)
    reasons = {test["id"]: test.get("reason_code") for test in done.replay.report["tests"]}
    assert time.monotonic() - begun < 20 and reasons["AI-02"] == reasons["AI-01"] == "USER_SKIPPED"
    assert done.replay.report["run"]["exit_code"] == 0


# ---- The history ----

def test_rows_can_only_be_added(tmp_path):
    history = History(tmp_path / "pulse.db")
    history.add("2026-12-26T00:00:00Z", True, {"x": 1.0}, {}, "L1_SMOKE")
    file = sqlite3.connect(tmp_path / "pulse.db")
    for order in ("DELETE FROM history", "UPDATE history SET clean = 0", "DELETE FROM machine"):
        with pytest.raises(sqlite3.IntegrityError, match="only added"):
            file.execute(order)
    assert file.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    file.close()


def test_the_old_file_is_taken_over_once_and_stays(tmp_path):
    old = {"machine_id": "3b241101-e2bb-4255-8caf-4136c566a962", "starts": {"a": True, "b": False},
           "runs": [{"started_utc": "2026-12-25T00:00:00Z", "clean": True, "values": {"x": 7.0}, "versions": VERSIONS}]}
    (tmp_path / "history.json").write_text(json.dumps(old), encoding="utf-8")
    for _ in range(2):
        history = History(tmp_path / "pulse.db")
        assert (history.machine_id, history.reference("x"), history.starts) == (old["machine_id"], 7.0, old["starts"])
        assert history.last_versions() == VERSIONS and len(history.runs) == 1
    assert json.loads((tmp_path / "history.json").read_text(encoding="utf-8")) == old


def test_the_short_speed_is_no_reference_for_the_long_tests(tmp_path):
    history = History(tmp_path / "pulse.db")
    history.add("2026-12-26T00:00:00Z", True, {"x": 9.0}, VERSIONS, "PULSE")
    history.add("2026-12-26T00:00:00Z", True, {"x": 5.0}, VERSIONS, "L1_SMOKE")
    assert history.reference("x") == 5.0 and history.lowest("x") == 5.0


def test_a_start_is_claimed_once(tmp_path):
    first, second = History(tmp_path / "pulse.db"), History(tmp_path / "pulse.db")
    assert [first.claim("a"), second.claim("a"), second.claim("b")] == [True, False, True]


def test_thirty_starts_with_a_pulse_give_sys_05_its_answer(tmp_path):
    for number in range(29):
        History(tmp_path / "pulse.db").start(f"start {number}", True)
    history = History(tmp_path / "pulse.db")
    bench = SimpleNamespace(boot="start 29", run=SimpleNamespace(history=history), card=lambda: SimpleNamespace(
        name="RTX"), engine=lambda: SimpleNamespace(placement=lambda: (25, 25, "RTX")))
    found = past.after_a_restart(bench)
    assert {entry["name"]: entry["value"] for entry in found.real.metrics} == {
        "unclean_starts": 0, "clean_starts": 30, "starts": 30}
    history.start("start 7", False)     # one bad check spoils a start, and a good one after it changes nothing
    history.start("start 7", True)
    assert History(tmp_path / "pulse.db").starts["start 7"] is False


# ---- The command ----

@pytest.fixture
def command(tmp_path, monkeypatch, capsys):
    cli = sys.modules["karoptimus.shells.cli"]
    monkeypatch.setenv("KAROPTIMUS_STATE", str(tmp_path / "state"))
    asked = []

    def machine(**more):
        def new():
            made = beating(**more)
            made.close, made.boot_id = lambda: None, lambda: "this start"
            return made
        monkeypatch.setattr(cli, "this_machine", new)

    def go(*words):
        code = cli.main(["pulse", "--json", *words])
        return code, json.loads(capsys.readouterr().out)
    monkeypatch.setattr(cli, "_retest", lambda part, *_: asked.append(part) or {
        "part": part, "line": "", "exit_code": 0, "bundle": None})
    return SimpleNamespace(machine=machine, go=go, asked=asked, folder=tmp_path)


def test_the_command_counts_starts_and_routes_a_drift(command):
    command.machine()
    code, told = command.go("--bundle", str(command.folder / "a.zip"))
    assert (code, told["drift"], told["starts_on_record"], told["seconds"] < 30) == (0, [], 1, True)
    assert bundle.replay((command.folder / "a.zip").read_bytes()).difference is None
    command.machine(canary="bb")
    code, told = command.go()
    assert (code, told["drift"], told["retest"], command.asked) == (0, ["temp0_answer"], ["GPU", "AI"], [])
    code, told = command.go("--strict", "--auto-retest")
    assert code == 1 and command.asked == ["GPU", "AI"] and len(told["retested"]) == 2
    code, told = command.go("--accept", "--strict")
    assert (code, told["drift"]) == (0, [])


def test_one_pulse_for_one_start(command):
    command.machine()
    assert "report" in command.go("--once-per-start")[1]
    assert "skipped" in command.go("--once-per-start")[1]


# ---- Autostart ----

def test_the_autostart_writes_three_things_and_takes_them_away(tmp_path, monkeypatch, capsys):
    cli = sys.modules["karoptimus.shells.cli"]
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(autostart.sys, "executable", "/opt/a folder/python")
    if not sys.platform.startswith("linux"):
        assert cli.main(["pulse", "install-autostart"]) == 4
        return
    (tmp_path / "autostart").mkdir()
    (tmp_path / "autostart/other.desktop").write_text("mine")
    for _ in range(2):          # a second time changes nothing
        assert cli.main(["pulse", "install-autostart"]) == 0
    service = (tmp_path / "systemd/user/karoptimus-pulse.service").read_text()
    assert 'ExecStart="/opt/a folder/python" -m karoptimus.shells.cli pulse --once-per-start\n' in service
    assert "User=" not in service and "sudo" not in service
    link = tmp_path / "systemd/user/default.target.wants/karoptimus-pulse.service"
    assert link.is_symlink() and link.read_text() == service
    assert "Exec=" in (tmp_path / "autostart/karoptimus-pulse.desktop").read_text()
    assert cli.main(["pulse", "uninstall-autostart"]) == 0
    assert [path.name for path in tmp_path.rglob("*") if path.is_file()] == ["other.desktop"]
    assert cli.main(["pulse", "uninstall-autostart"]) == 0
    capsys.readouterr()


def test_the_autostart_can_stay_offline(tmp_path, monkeypatch, capsys):
    cli = sys.modules["karoptimus.shells.cli"]
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    if sys.platform.startswith("linux"):
        assert cli.main(["pulse", "install-autostart", "--offline"]) == 0
        for path in autostart.files(tmp_path):
            assert "pulse --once-per-start --offline\n" in path.read_text()
        assert cli.main(["pulse", "uninstall-autostart"]) == 0 and not list(tmp_path.rglob("karoptimus*"))
        capsys.readouterr()


def test_a_file_of_somebody_else_is_never_touched(tmp_path, monkeypatch):
    monkeypatch.setattr(autostart.sys, "executable", "/opt/a folder/python")
    foreign = tmp_path / "autostart/karoptimus-pulse.desktop"
    foreign.parent.mkdir()
    foreign.write_text("mine")
    if sys.platform.startswith("linux"):
        with pytest.raises(FileExistsError):
            autostart.install(tmp_path)
    assert autostart.uninstall(tmp_path) == [] and foreign.read_text() == "mine"


@pytest.mark.parametrize("word", ['/a"b', "/a$b", "/a`b", "/a%b", "/a\nb"])
def test_a_path_that_could_become_a_command_is_refused(word):
    with pytest.raises(ValueError):
        autostart._quoted(word)
