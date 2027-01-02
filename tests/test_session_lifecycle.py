"""Who has the machine: a check alone, AIs side by side, downloads only while nobody else works."""

import json
import subprocess
import threading
import time

import pytest

from karoptimus.contracts.types import Mode
from karoptimus.engine.recorder import REMOVED, Filter
from karoptimus.runtime import metered, session
from karoptimus.runtime.cancel import CancellationToken
from karoptimus.runtime.log import Log
from karoptimus.runtime.session import Busy, Session


class Downloads:
    def __init__(self, active=False, still=True):
        self.active, self.still, self.rests = active, still, False

    def pause(self):
        self.rests = True

    def go_on(self):
        self.rests = False

    def wait_still(self):
        return self.still


@pytest.fixture
def line() -> Downloads:
    return Downloads()


def test_the_four_modes(line):
    machine = Session(line)
    assert machine.mode is Mode.IDLE
    line.active = True
    assert machine.mode is Mode.DOWNLOADING
    check = machine.enter(Mode.CHECKING, "Quick Check")
    assert machine.mode is Mode.CHECKING and line.rests
    machine.leave(check)
    assert machine.mode is Mode.DOWNLOADING and not line.rests
    with machine.ai("Karo"):
        assert machine.mode is Mode.AI and line.rests
        with machine.ai("Karo's voice"):
            pass
        assert line.rests                       # the outer one still wants quiet
    assert machine.mode is Mode.DOWNLOADING and not line.rests


def test_a_check_has_the_machine_alone(line, monkeypatch):
    monkeypatch.setattr(session, "GIVE_WAY_S", 0.05)
    machine = Session(line)
    check = machine.enter(Mode.CHECKING, "Quick Check")
    for mode in (Mode.CHECKING, Mode.AI):
        with pytest.raises(Busy, match="health check is running"):
            machine.enter(mode, "another")
    machine.leave(check)
    with machine.ai("Karo"), pytest.raises(Busy, match="Karo is still working"):
        machine.enter(Mode.CHECKING, "Quick Check")
    machine.leave(machine.enter(Mode.CHECKING, "Quick Check"))
    assert machine.mode is Mode.IDLE and not line.rests


def test_a_check_waits_a_moment_for_an_ai_that_is_just_ending(line):
    machine = Session(line)
    token = machine.enter(Mode.AI, "Karo's voice")
    threading.Timer(0.1, machine.leave, (token,)).start()
    assert not machine.enter(Mode.CHECKING, "Quick Check").is_cancelled() and machine.mode is Mode.CHECKING


def test_an_open_line_would_look_like_a_leak_so_no_ai_begins(line):
    line.still = False
    machine = Session(line)
    with pytest.raises(Busy, match="just being paused"), machine.ai("Karo"):
        pytest.fail("it began")
    assert machine.mode is Mode.IDLE and not line.rests


def test_leaving_the_screen_stops_everybody_and_then_frees_the_memory(line):
    machine, order = Session(line), []
    begun = threading.Event()

    def answer():
        stop = threading.Event()
        with machine.ai("Karo", stop.set):
            begun.set()
            stop.wait(5)
        order.append("stopped")
    threading.Thread(target=answer).start()
    assert begun.wait(5)
    assert machine.put_away(lambda: order.append("freed")) and order[-1] == "freed"


def test_the_memory_is_freed_after_two_seconds_even_if_somebody_hangs(line):
    machine, freed = Session(line), []
    assert session.LEAVE_WITHIN_S == 2.0
    machine.enter(Mode.CHECKING, "a check that hears nothing", CancellationToken())
    begin = time.monotonic()
    assert not machine.put_away(lambda: freed.append(True), within_s=0.1)
    assert freed and time.monotonic() - begin < 1


# ---- Does this line cost money? ----

@pytest.mark.parametrize("told, expected", [("u 1", True), ("u 2", False), ("u 3", True), ("u 4", False),
                                            ("u 0", None), ("", None)])
def test_linux_asks_networkmanager(told, expected):
    assert metered.linux(lambda command: told if command[0] == "busctl" else "") is expected


@pytest.mark.parametrize("told, expected", [("Unrestricted", False), ("Fixed", True), ("Variable", True),
                                            ("Unknown", None), ("", None)])
def test_windows_asks_winrt(told, expected):
    assert metered.windows(lambda command: told if "NetworkInformation" in command[-1] else "") is expected


def test_a_phone_asks_java_and_a_strange_system_says_nothing():
    assert metered.is_metered(lambda: True) is True and metered.is_metered(system="plan9") is None


def test_a_system_without_the_program_says_nothing(monkeypatch):
    def none(*_, **__):
        raise FileNotFoundError
    monkeypatch.setattr(subprocess, "run", none)
    assert metered.linux() is None and metered.windows() is None


def test_this_very_system_answers_or_says_that_it_cannot():
    assert metered.is_metered() in (True, False, None)


# ---- The log ----

def test_the_log_holds_no_name_and_no_path(tmp_path):
    log = Log(tmp_path / "session.jsonl", Filter([], ["dana"]).text)
    log.write("error", told="Dana can't open /srv/dana/secret.txt on aa:bb:cc:dd:ee:ff", code=4)
    line = json.loads(log.last())
    assert "dana" not in log.last().lower() and REMOVED in line["told"] and line["code"] == 4


def test_the_log_stays_small_and_hands_out_the_last_fifty_lines(tmp_path):
    log = Log(tmp_path / "session.jsonl", str, most=20_000)
    for number in range(1000):
        log.write("line", number=number)
    assert sum(path.stat().st_size for path in tmp_path.iterdir()) <= 20_000 and len(list(tmp_path.iterdir())) == 2
    assert [json.loads(line)["number"] for line in log.last().splitlines()] == list(range(950, 1000))


def test_a_log_that_cannot_be_written_stops_nobody(tmp_path):
    (tmp_path / "file").write_text("no folder")
    log = Log(tmp_path / "file/session.jsonl", str)
    log.write("start")
    assert log.last() == ""
