"""Checks that start by themselves: off until chosen, only on an idle machine, and quiet. No test touches a real timer:
each one gets a folder of its own and a stand-in for the programs of the system."""

import datetime
import json
import os
import plistlib
import re
import subprocess
import sys
import xml.etree.ElementTree
from dataclasses import replace
from types import SimpleNamespace

import pytest

from karoptimus.engine import gpu_lease, notify, scheduler
from karoptimus.engine.scheduler import Look, Settings

IDLE = Look(on_mains=True, has_battery=True, charge_pct=80.0, gpu_pct=(0.0, 3.0, 1.0), cpu_pct=4.0)
START = datetime.datetime(2026, 12, 1, 10, tzinfo=datetime.UTC)
DAY = datetime.timedelta(days=1)
TIMERS = (scheduler.Systemd, scheduler.LaunchAgents, scheduler.TaskScheduler)
ALL_ON = Settings("2x-daily", "weekly", "monthly")


class System:
    """Stands in for systemctl, launchctl and schtasks."""

    def __init__(self, code=0):
        self.asked, self.code = [], code

    def __call__(self, words, **more):
        assert more["shell"] is False and "sudo" not in words
        self.asked.append(words)
        return SimpleNamespace(returncode=self.code, stdout="", stderr="no")


class FirstStart:
    def __init__(self, used=False):
        self.used = used

    def done(self):
        return self.used

    def claim(self):
        self.used, before = True, self.used
        return not before


@pytest.fixture(autouse=True)
def nothing_real(monkeypatch, tmp_path):
    """The state of the person who runs these tests, and their timers, stay out of reach."""
    monkeypatch.setenv("KAROPTIMUS_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv(scheduler.FROM_HERE, raising=False)

    real = scheduler.subprocess.run

    def refused(command, *more, **named):
        if command[0] == "/bin/ps":         # a Mac has no other way to tell when a process began, and it only reads
            return real(command, *more, **named)
        raise AssertionError(f"a test started a real program: {command}")
    monkeypatch.setattr(scheduler.subprocess, "run", refused)


def report(status="OK", suspect=None):
    test = {"id": "GPU-01", "status": status, "metrics": [], "coverage": ""}
    return {"verdict": {"status": status, "suspect": suspect, "line": "x", "ai_setup": "allowed"}, "tests": [test],
            "machine": {}, "run": {"level": "PULSE", "exit_code": int(status == "FAIL")},
            "detector_proof": {"verified": True}}


def go(state, job="pulse", now=START, look=IDLE, answers=((0, None),), said=None, **more):
    heard = said if said is not None else []
    asked = []

    def child(words, seconds):
        asked.append(words)
        code, told = answers[min(len(asked), len(answers)) - 1]
        return code, told or {"report": report(), "drift": []}
    row = scheduler.run(job, state, lambda: look, child, lambda *words: heard.append(words) or True, lambda: now,
                        more.pop("start", FirstStart()), **more)
    return row, asked


# ---- Off until somebody chooses ----

def test_everything_is_off_until_it_is_chosen(tmp_path):
    assert scheduler.saved(tmp_path) == Settings() and Settings().on == {}
    row, asked = go(tmp_path)
    assert row["outcome"] == "OFF" and not asked and not list(tmp_path.iterdir())


@pytest.mark.parametrize("text", ["", "{", "[]", '{"pulse": "always"}', '{"more": 1}', '{"battery_ok": "yes"}',
                                  '{"pulse": ["2x-daily"]}'])
def test_a_broken_file_counts_as_off(tmp_path, text):
    (tmp_path / "schedule.json").write_text(text)
    assert scheduler.saved(tmp_path) == Settings()


def test_a_choice_stays(tmp_path):
    chosen = Settings("4x-daily", "weekly", "monthly", "every", True)
    scheduler.save(chosen, tmp_path)
    assert scheduler.saved(tmp_path) == chosen


# ---- The timers of the systems ----

@pytest.fixture
def linux_python(monkeypatch):
    """A path as Linux and macOS have it. The one of a Windows machine can't stand in a unit of systemd."""
    monkeypatch.setattr(scheduler, "python", lambda module: ("/opt/app/python", "-m", module))


@pytest.mark.parametrize("kind", TIMERS)
def test_timers_come_and_go_without_a_trace(tmp_path, kind, linux_python):
    system, home = System(), tmp_path / "home"
    timers = kind(home, system)
    other = timers.folder / "somebody-else.timer"
    other.parent.mkdir(parents=True)
    other.write_text("mine")
    for _ in range(2):          # a second time changes nothing
        scheduler.apply(ALL_ON, timers, tmp_path / "s")
    assert scheduler.saved(tmp_path / "s") == ALL_ON and system.asked
    scheduler.apply(replace(ALL_ON, pulse="off"), timers, tmp_path / "s")
    assert not any("pulse" in path.name for path in home.rglob("*"))
    scheduler.apply(Settings(), timers, tmp_path / "s")
    assert [path for path in home.rglob("*") if path.is_file()] == [other] and other.read_text() == "mine"


@pytest.mark.parametrize("kind", TIMERS)
def test_a_system_that_refuses_leaves_everything_off(tmp_path, kind, linux_python):
    timers = kind(tmp_path / "home", System(code=1))
    with pytest.raises(scheduler.Unsupported):
        scheduler.apply(ALL_ON, timers, tmp_path / "s")
    assert scheduler.saved(tmp_path / "s").on == {}
    assert not [path for path in (tmp_path / "home").rglob("*") if path.is_file()]


def test_a_foreign_file_with_our_name_is_left_alone(tmp_path, linux_python):
    timers = scheduler.Systemd(tmp_path, System())
    path = next(iter(timers.files("pulse", "2x-daily")))
    path.parent.mkdir(parents=True)
    path.write_text("mine")
    with pytest.raises(FileExistsError):
        scheduler.apply(Settings("2x-daily"), timers, tmp_path / "s")
    assert path.read_text() == "mine"


def test_the_units_of_systemd(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "python", lambda module: ("/opt/a 100% folder/$x/python", "-m", module))
    system = System()
    timers = scheduler.Systemd(tmp_path, system)
    service, timer = (content.decode() for content in timers.files("pulse", "4x-daily").values())
    assert 'ExecStart="/opt/a 100%% folder/$$x/python" "-m" "karoptimus.shells.cli" "schedule" "run" "pulse"\n' \
        in service
    assert "User=" not in service and "OnCalendar=*-*-* 09,13,17,21:00:00\nPersistent=true\n" in timer
    assert "OnStartupSec=90\n" in timers.files("pulse", "startup")[timers.folder / "karoptimus-schedule-pulse.timer"
                                                                   ].decode()
    timers.add("pulse", "4x-daily")
    assert system.asked == [["systemctl", "--user", "daemon-reload"],
                            ["systemctl", "--user", "enable", "--now", "karoptimus-schedule-pulse.timer"]]
    monkeypatch.setattr(scheduler, "python", lambda module: ('/opt/"/python', "-m", module))
    with pytest.raises(ValueError, match="can't stand"):
        timers.files("pulse", "startup")


def test_the_lists_of_macos(tmp_path):
    timers = scheduler.LaunchAgents(tmp_path)
    (content,) = timers.files("quick", "weekly").values()
    told = plistlib.loads(content)
    assert told["ProgramArguments"][-3:] == ["schedule", "run", "quick"] and not told["RunAtLoad"]
    assert told["StartCalendarInterval"][0] == {"Hour": 10, "Minute": 20}
    (content,) = timers.files("pulse", "startup").values()
    assert plistlib.loads(content)["RunAtLoad"] is True


SPACE = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"


def test_the_tasks_of_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "python", lambda module: (r"C:\Program Files\A & B\python.exe", "-m", module))
    timers = scheduler.TaskScheduler(tmp_path)
    for job, when in (("pulse", "startup"), ("pulse", "4x-daily"), ("deep", "monthly")):
        (content,) = timers.files(job, when).values()
        task = xml.etree.ElementTree.fromstring(content)
        assert task.findtext(f".//{SPACE}RunLevel") == "LeastPrivilege"
        assert task.findtext(f".//{SPACE}StartWhenAvailable") == "true"
        assert task.findtext(f".//{SPACE}Command") == "conhost.exe"         # no black window
        assert r'"C:\Program Files\A & B\python.exe" -m' in task.findtext(f".//{SPACE}Arguments")
        assert len(task.findall(f".//{SPACE}CalendarTrigger")) == len(scheduler.HOURS[when])
        assert bool(task.findall(f".//{SPACE}LogonTrigger")) == (when == "startup")


def test_a_windows_that_refuses_the_logon_gets_the_clock(tmp_path):
    seen = []

    def run(words, **_):
        if "/Create" not in words:
            return SimpleNamespace(returncode=0, stderr="")
        with open(words[words.index("/XML") + 1], encoding="utf-16") as file:
            seen.append("LogonTrigger" in file.read())
        return SimpleNamespace(returncode=int(seen[-1]), stderr="Access is denied.")
    scheduler.TaskScheduler(tmp_path, run).add("pulse", "startup")
    assert seen == [True, False] and not list(tmp_path.iterdir())


def test_a_finished_app_hands_down_what_its_python_needs(tmp_path, monkeypatch, linux_python):
    inside = {"FLET_DART_BRIDGE_PORT": "1", "PYTHONHOME": "/opt/50% app", "HOME": "/home/you", "SECRET": "y"}
    told = scheduler.handed_down(inside)
    assert told == {"FLET_DART_BRIDGE_PORT": "1", "PYTHONHOME": "/opt/50% app"} and scheduler.handed_down({}) == {}
    monkeypatch.setattr(scheduler, "handed_down", lambda: told)
    service = next(iter(scheduler.Systemd(tmp_path).files("pulse", "startup").values())).decode()
    assert 'Environment="PYTHONHOME=/opt/50%% app"\n' in service
    (content,) = scheduler.LaunchAgents(tmp_path).files("pulse", "startup").values()
    assert plistlib.loads(content)["EnvironmentVariables"] == told
    task, words = scheduler.TaskScheduler(tmp_path).files("pulse", "startup").values()
    assert '@set "PYTHONHOME=/opt/50%% app"\r\n' in words.decode() and "cmd.exe" in task.decode("utf-16")


def test_a_phone_keeps_the_choice_and_starts_nothing(tmp_path):
    scheduler.apply(ALL_ON, scheduler.OnlyAsked(), tmp_path)
    assert scheduler.saved(tmp_path) == ALL_ON and [path.name for path in tmp_path.iterdir()] == ["schedule.json"]
    assert scheduler.waiting(ALL_ON, [], START) == ["Pulse", "Quick Health Check", "Deep Check"]


def test_at_startup_means_the_next_one(tmp_path, monkeypatch):
    start = FirstStart()
    monkeypatch.setattr(scheduler, "Start", lambda: start)
    scheduler.apply(Settings("startup"), scheduler.OnlyAsked(), tmp_path)
    assert start.used
    assert go(tmp_path, start=start)[0]["outcome"] == "NOT_DUE"
    row, asked = go(tmp_path, start=FirstStart())
    assert row["outcome"] == "OK" and len(asked) == 1


# ---- The gate ----

@pytest.mark.parametrize("change, why", [
    ({}, None),
    ({"on_mains": False}, "battery"),
    ({"on_mains": None}, "battery"),                                    # it has one, and nobody says what feeds it
    ({"on_mains": None, "has_battery": False}, None),                   # a desktop
    ({"gpu_pct": (14.0, 14.9, 14.0)}, None),
    ({"gpu_pct": (15.0, 15.0, 16.0)}, "graphics card"),
    ({"gpu_pct": (0.0, 1.0, 95.0)}, "graphics card"),                   # work that comes in bursts
    ({"gpu_pct": ()}, None),
    ({"cpu_pct": 50.0}, "processor"),
    ({"cpu_pct": None}, None),
    ({"karo_loaded": True}, "Karo")])
def test_the_gate(change, why):
    told = scheduler.busy(replace(IDLE, **change))
    assert (told is None) if why is None else why in told


@pytest.mark.parametrize("charge, opens", [(69.9, False), (70.0, True), (None, False)])
def test_battery_only_if_allowed_and_well_charged(charge, opens):
    look = replace(IDLE, on_mains=False, charge_pct=charge)
    assert scheduler.busy(look) and (scheduler.busy(look, battery_ok=True) is None) == opens


def test_a_busy_machine_is_left_alone_and_nobody_is_told(tmp_path):
    for mode in scheduler.CHOICES["notify"]:
        scheduler.save(Settings("2x-daily", notify=mode), tmp_path)
        for hour in range(3):
            said = []
            row, asked = go(tmp_path, look=replace(IDLE, gpu_pct=(90.0,) * 3), said=said,
                            now=START + datetime.timedelta(hours=hour))
            assert row["outcome"] == "SKIPPED_BUSY" and not asked and not said
    assert len(scheduler.log(tmp_path)) == 1        # one line for a whole busy day


def test_a_check_that_was_left_out_comes_later(tmp_path):
    scheduler.save(Settings(quick="weekly"), tmp_path)
    assert go(tmp_path, "quick", look=replace(IDLE, cpu_pct=99.0))[0]["outcome"] == "SKIPPED_BUSY"
    assert go(tmp_path, "quick", START + datetime.timedelta(hours=4))[0]["outcome"] == "OK"
    assert go(tmp_path, "quick", START + 5 * DAY)[0]["outcome"] == "NOT_DUE"
    assert go(tmp_path, "quick", START + 7 * DAY)[0]["outcome"] == "OK"


def test_a_clock_that_was_set_back_blocks_nothing(tmp_path):
    scheduler.save(Settings(quick="weekly"), tmp_path)
    go(tmp_path, "quick", START + 400 * DAY)
    assert go(tmp_path, "quick", START)[0]["outcome"] == "OK"


# ---- One at a time ----

def test_only_one_at_a_time(tmp_path, monkeypatch):
    scheduler.save(ALL_ON, tmp_path)
    with scheduler.alone(tmp_path) as free:
        assert free and scheduler.running(tmp_path)
        row, asked = go(tmp_path)
        assert row["outcome"] == "SKIPPED_BUSY" and "another check" in row["line"] and not asked
        monkeypatch.setenv("KAROPTIMUS_STATE", str(tmp_path))
        with pytest.raises(RuntimeError, match="background check"):
            scheduler.refuse_beside_another()
        monkeypatch.setenv(scheduler.FROM_HERE, "1")        # the child of that check
        scheduler.refuse_beside_another()
    assert not scheduler.running(tmp_path) and go(tmp_path)[0]["outcome"] == "OK"
    assert not list(tmp_path.glob("*.lock*"))


@pytest.mark.parametrize("text", ['{"pid": %d, "born": "long ago"}', '{"pid": 0, "born": null}', "{", ""])
def test_the_lock_of_a_dead_process_holds_nobody_up(tmp_path, text):
    scheduler.save(ALL_ON, tmp_path)
    (tmp_path / "schedule.lock").write_text(text.replace("%d", str(os.getpid())))
    assert go(tmp_path)[0]["outcome"] == "OK"


def test_karo_counts_as_loaded_only_while_its_process_lives(tmp_path):
    assert not gpu_lease.loaded()
    path = gpu_lease.lease_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": os.getpid(), "born": gpu_lease.born(os.getpid())}))
    assert gpu_lease.loaded()
    path.write_text(json.dumps({"pid": os.getpid(), "born": "long ago"}))
    assert not gpu_lease.loaded()


# ---- What runs ----

def test_the_commands_are_those_of_a_person_and_never_heavy(tmp_path):
    scheduler.save(ALL_ON, tmp_path)
    for job, times in (("pulse", 1), ("quick", 1), ("deep", 2)):
        _, asked = go(tmp_path, job, offline=True)
        assert len(asked) == times
        for words in asked:
            assert "--allow-heavy-write" not in words and "SSD" not in words and words[-1] == "--offline"
    assert [words[words.index("--part") + 1] for words in asked] == ["Cooling", "Memory"]
    assert len({words[words.index("--bundle") + 1] for words in asked}) == 2
    from karoptimus.shells import cli
    for job in scheduler.JOBS:
        for words in scheduler.arguments(job, tmp_path / "x.zip"):
            assert cli._parser().parse_args(words).function in (cli.run, cli.run_pulse)


def test_offline_mode_counts_here_too(tmp_path):
    scheduler.save(Settings("2x-daily"), tmp_path)
    (tmp_path / "offline").write_text("")
    assert go(tmp_path)[1][0][-1] == "--offline"


@pytest.mark.parametrize("answers, outcome", [
    ([(0, {"report": report(), "drift": []})], "OK"),
    ([(0, report("NOTE"))], "NOTE"),
    ([(1, report("FAIL", "Cooling"))], "FAIL"),
    ([(0, {"report": report(), "drift": ["tok_s"]})], "DRIFT"),
    ([(2, report("NO_VERDICT"))], "UNVERIFIED"),
    ([(4, {"error": "NoCard: gone"})], "ERROR"),
    ([(-11, None)], "ERROR"),
    ([(1, report("FAIL")), (0, report())], "FAIL"),
    ([(0, report()), (3, None)], "ERROR")])
def test_the_worst_answer_counts(answers, outcome):
    row = scheduler.judged(answers)
    assert row["outcome"] == outcome and row["line"].endswith(".") or outcome == "ERROR" and row["line"]


def test_a_check_that_hangs_leaves_a_line(tmp_path):
    scheduler.save(Settings("2x-daily"), tmp_path)

    def child(words, seconds):
        raise subprocess.TimeoutExpired(words, seconds)
    row = scheduler.run("pulse", tmp_path, lambda: IDLE, child, lambda *_: True, lambda: START, FirstStart())
    assert row["outcome"] == "ERROR" and not scheduler.running(tmp_path)
    assert go(tmp_path)[0]["outcome"] == "OK"       # it doesn't count as done


def test_only_our_own_bundles_are_tidied_up(tmp_path):
    scheduler.save(Settings("2x-daily"), tmp_path)
    place = tmp_path / "runs"
    place.mkdir()
    (place / "l1_mine.zip").write_text("")
    for number in range(40):
        path = place / f"auto_pulse_{number:03}.zip"
        path.write_text("")
        os.utime(path, (number, number))
    go(tmp_path)
    left = sorted(path.name for path in place.iterdir())
    assert "l1_mine.zip" in left and "auto_pulse_039.zip" in left and "auto_pulse_000.zip" not in left
    assert len(left) == scheduler.KEPT_BUNDLES + 1


def test_a_torn_log_is_read_as_far_as_it_goes(tmp_path):
    scheduler.save(Settings("2x-daily"), tmp_path)
    go(tmp_path)
    with open(tmp_path / "schedule-log.jsonl", "a", encoding="utf-8") as file:
        file.write('{"at": "2026-12-')
    assert len(scheduler.log(tmp_path)) == 1


# ---- Who hears about it ----

FAILED, DRIFTED = (1, report("FAIL", "Cooling")), (0, {"report": report(), "drift": ["tok_s"]})


def heard(tmp_path, mode, story, job="pulse", step=DAY):
    scheduler.save(replace(ALL_ON, notify=mode), tmp_path)
    said, counts = [], []
    for number, answer in enumerate(story):
        go(tmp_path, job, START + number * step, answers=(answer,), said=said)
        counts.append(len(said))
    return said, counts


def test_smart_tells_an_alarm_once_and_a_digest_each_week(tmp_path):
    good = (0, {"report": report(), "drift": []})
    said, counts = heard(tmp_path, "smart", [good, good, DRIFTED, DRIFTED, good, FAILED, *[good] * 8])
    assert counts == [0, 0, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 3, 3]
    assert "found something" in said[0][0] and "tok_s" in said[0][1]
    assert "weekly digest" in said[2][0] and "8 checks this week, 1 found something" in said[2][1]


@pytest.mark.parametrize("job, word, step", [("quick", "weekly", 7 * DAY), ("deep", "monthly", 31 * DAY)])
def test_the_long_checks_are_the_digest(tmp_path, job, word, step):
    said, counts = heard(tmp_path, "smart", [(0, report())] * 2, job, step)
    assert counts == [1, 2] and word in said[0][0]


def test_every_and_silent(tmp_path):
    good = (0, {"report": report(), "drift": []})
    assert heard(tmp_path / "a", "every", [good, FAILED, FAILED])[1] == [1, 2, 3]
    assert heard(tmp_path / "b", "silent", [good, FAILED, (4, None)])[1] == [0, 0, 0]


def test_an_error_is_told_once(tmp_path):
    assert heard(tmp_path, "smart", [(4, {"error": "x"})] * 3)[1] == [1, 1, 1]


# ---- The message itself ----

@pytest.mark.parametrize("system", ["linux", "windows", "macos"])
def test_a_message_never_becomes_a_command(system):
    asked = []

    def run(words, **more):
        asked.append((words, more))
        return SimpleNamespace(returncode=0)
    evil = '"; $(touch x) `id` <b>&'
    assert notify.send("Title", evil, system, run)
    words, more = asked[0]
    assert more["shell"] is False and isinstance(words, list)
    if system == "windows":
        assert evil not in " ".join(words) and more["env"]["KAROPTIMUS_TEXT"] == evil
    else:
        assert words[-1] == (evil if system == "macos" else evil.replace("&", "&amp;").replace("<", "&lt;"))
        assert not any("touch" in word for word in words[:-1])
    assert not re.search("https?://", " ".join(words))


def test_no_desktop_is_no_error():
    def gone(*_, **__):
        raise FileNotFoundError
    assert notify.send("a", "b", "linux", gone) is False and notify.send("a", "b", "android") is False


# ---- The command line ----

def test_the_command_line(tmp_path, monkeypatch, capsys):
    from karoptimus.shells import cli
    monkeypatch.setattr(scheduler, "backend", scheduler.OnlyAsked)
    assert cli.main(["schedule"]) == 0 and "are off" in capsys.readouterr().out
    assert cli.main(["schedule", "--pulse", "2x-daily", "--battery", "ok"]) == 0
    told = capsys.readouterr().out
    assert "Pulse: 2× daily" in told and "Smart" in told and "70%" in told
    assert scheduler.saved() == Settings("2x-daily", battery_ok=True)
    assert cli.main(["schedule", "run"]) == 4 and cli.main(["schedule", "off", "--pulse", "2x-daily"]) == 4
    assert cli.main(["schedule", "run", "quick"]) == 0 and "OFF" in capsys.readouterr().out
    assert cli.main(["schedule", "off"]) == 0 and scheduler.saved().on == {}


def test_the_ticks_of_the_processor():
    from karoptimus.adapters import here
    if sys.platform.startswith("linux"):
        assert here.system.read_cpu_times("cpu  10 1 4 80 5 0 0 0 0 0") == (15.0, 100.0)
        assert here.system.read_cpu_times("intr 5") is None and here.system.read_cpu_times("") is None
    told = here.system.cpu_times()
    assert told is None or 0 <= told[0] <= told[1]
