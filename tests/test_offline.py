"""A run with --offline sends not one packet, and says what it couldn't know because of that."""

import asyncio
import contextlib
import json
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from test_gui_state import demo, until_done, window  # noqa: F401
from test_runner import GOOD, Machine, go, statuses  # noqa: F401

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.shared import models
from karoptimus.adapters.shared.bench import Bench
from karoptimus.adapters.shared.probes import graphics, host, network, readings
from karoptimus.engine import runner
from karoptimus.engine.judge import judge_test
from karoptimus.karo import egress
from karoptimus.registry.load import installed

TESTS = {test["id"]: test for test in installed()["tests"]}
AWAY = ("192.0.2.1", 9)         # belongs to nobody, and UDP sends nothing before somebody writes


def bench(offline=True, before=None, now=None, **more):
    history = SimpleNamespace(last_versions=lambda: before)
    return SimpleNamespace(versions=lambda: now or {"gpu": "595", "os": "7.0"}, shorter=1.0, **more,
                           run=SimpleNamespace(offline=offline, history=history, level="L1_SMOKE",
                                               go_on=lambda: None))


def judged(test_id, found):
    lines = [{"metrics": one.metrics, **one.fields()} for one in (found.plant, found.real)]
    return judge_test(TESTS[test_id], 10, *lines, False)


@pytest.fixture
def no_way_out(monkeypatch):
    """Whoever asks for the network fails the test."""
    def asked(*_, **__):
        raise AssertionError("the network was asked")
    monkeypatch.setattr(readings, "clock_skew_s", asked)
    monkeypatch.setattr(network.socket, "create_connection", asked)
    monkeypatch.setitem(sys.modules, "httpx", SimpleNamespace(get=asked, head=asked, stream=asked, HTTPError=OSError))


# ---- SYS-06 ----

@pytest.mark.parametrize("before, status, changed", [
    ({"gpu": "595", "os": "7.0"}, "OK", 0), ({"gpu": "590", "os": "7.0"}, "NOTE", 1)])
def test_versions_are_compared_without_the_clock(no_way_out, before, status, changed):
    found = readings.what_changed(bench(before=before))
    values = {one["name"]: one["value"] for one in found.real.metrics}
    assert values["changed_items"] == changed and "clock_skew_abs_s" not in values
    assert found.real.mode == "RUN:LIMITED" and "offline" in found.real.limited and "clock" in found.real.limited
    assert judged("SYS-06", found) == (status, None)


@pytest.mark.parametrize("before, now, status, changed", [
    ({}, {}, "OK", 0), ({"gpu": "590"}, {}, "NOTE", 1), ({"llama-cpp-python": "0.3.37"}, {}, "NOTE", 1),
    ({"wgpu": "0.32"}, {}, "NOTE", 1), ({"kernel": "7.0.0-47"}, {}, "NOTE", 1), ({"bios": "1.0"}, {}, "NOTE", 1)])
@pytest.mark.parametrize("ours", ["1.2.0", "1.2.1", None])
def test_an_update_of_karoptimus_itself_is_told_and_never_a_finding(no_way_out, before, now, status, changed, ours):
    """Only system, driver, firmware and engine count, and they still count when both changed at once."""
    machine = {"gpu": "595", "llama-cpp-python": "0.3.38", "wgpu": "0.33", "kernel": "7.0.0-48", "bios": "1.1"}
    old = machine | before | ({"karoptimus": ours} if ours else {})
    found = readings.what_changed(bench(before=old, now=machine | {"karoptimus": "1.2.1"}))
    values = {one["name"]: one["value"] for one in found.real.metrics}
    assert values["changed_items"] == changed and "karoptimus" not in values.get("changed_item", "")
    assert judged("SYS-06", found) == (status, None) and found.real.coverage.startswith("5 versions")
    assert ("app_version_changed" in found.real.coverage) == (ours == "1.2.0")
    assert ("karoptimus from 1.2.0 to 1.2.1" in found.real.coverage) == (ours == "1.2.0")


def test_the_arithmetic_that_comes_with_an_update_does_not_count_either(no_way_out):
    old = {"gpu": "595", "karoptimus": "1.2.0", "numpy": "2.5.4"}
    found = readings.what_changed(bench(before=old, now={"gpu": "595", "karoptimus": "1.2.1", "numpy": "2.5.5"}))
    assert judged("SYS-06", found) == ("OK", None)
    assert "karoptimus from 1.2.0 to 1.2.1, numpy from 2.5.4 to 2.5.5" in found.real.coverage


def test_the_real_bench_still_writes_our_own_version_down():
    """It has to stay in the history, or nobody could tell that it changed."""
    own = Bench.versions(SimpleNamespace(system=SimpleNamespace(versions=dict), gpu=None))
    assert set(readings.OURSELVES) <= set(own) and not set(readings.OURSELVES) & set(readings.without_us(own))


def test_the_first_offline_run_has_nothing_to_compare_with(no_way_out):
    with pytest.raises(NotChecked) as told:
        readings.what_changed(bench())
    assert told.value.reason_code == "NO_BASELINE" and told.value.metrics == []


def test_nobody_gets_the_lighter_marks_by_leaving_the_clock_out(monkeypatch):
    """Without the words about what was missing, a line without the clock is no OK."""
    same = {"gpu": "595", "os": "7.0"}
    found = readings.what_changed(bench(before=same))
    found.real.mode = found.real.limited = None
    assert judged("SYS-06", found)[0] == "NOT_CHECKED"
    monkeypatch.setattr(readings, "clock_skew_s", lambda timeout: 90.0)
    found = readings.what_changed(bench(offline=False, before=same))
    assert found.real.mode is None and judged("SYS-06", found) == ("NOTE", None)


def test_the_clock_asks_for_a_header_and_nothing_else(monkeypatch):
    import httpx
    asked = []

    def head(url, timeout):
        asked.append(url)
        return SimpleNamespace(headers={"date": "Sat, 26 Dec 2026 18:35:00 GMT"})
    monkeypatch.setattr(httpx, "head", head)
    monkeypatch.setattr(httpx, "get", lambda *_, **__: pytest.fail("a whole page was asked for"))
    monkeypatch.setattr(readings.time, "time", lambda: 1798310100.5)
    assert readings.clock_skew_s() == 0 and asked == ["https://www.cloudflare.com/",
                                                      "https://www.google.com/generate_204"]


# ---- The network tests ----

@pytest.mark.parametrize("test", [network.the_right_file, network.cut_and_resume, network.loss_and_jitter])
def test_network_tests_are_left_out(no_way_out, monkeypatch, test):
    monkeypatch.setattr(network.network, "ping", lambda *_: pytest.fail("a ping is a packet too"))
    with pytest.raises(NotChecked) as told:
        test(bench())
    assert (told.value.reason_code, told.value.detail) == ("USER_SKIPPED", "offline, as asked")


def test_the_planted_connection_sends_nothing(no_way_out, monkeypatch):
    """NIC-05 still proves that it would see a connection. This one has a partner outside and never writes to it."""
    monkeypatch.setattr(network, "calls_outside", lambda: {"planted"} if egress._State.planting else set())
    found = network.nothing_leaves(bench(engine=lambda: SimpleNamespace(write=lambda text, count, look: look()),
                                         sent_bytes=lambda: 0))
    assert [one.metrics[0]["value"] for one in (found.plant, found.real)] == [1, 0]
    assert judged("NIC-05", found) == ("OK", None)


def test_a_model_is_never_fetched(monkeypatch):
    monkeypatch.setattr(models, "cached", lambda: None)
    monkeypatch.setattr(models, "fetch", lambda **_: pytest.fail("a download began"))
    made = SimpleNamespace(run=SimpleNamespace(model=None, download=True, offline=True), metered=lambda: False)
    with pytest.raises(NotChecked) as told:
        Bench.model(made)
    assert told.value.reason_code == "USER_SKIPPED" and "offline" in told.value.detail


# ---- The second lock ----

def test_the_door_refuses_what_a_test_forgets(tmp_path):
    with egress.no_network():
        for way in (lambda: socket.getaddrinfo("example.org", 443),
                    lambda: socket.create_connection(("198.51.100.4", 443), timeout=1)):
            with pytest.raises(egress.ZeroEgressViolationError):
                way()
        # Unlike with Karo, files and programs are the daily work of a run
        (tmp_path / "file").write_text("written")
        assert subprocess.run([sys.executable, "-c", "print(1)"], capture_output=True, timeout=60).returncode == 0
        with socket.create_server(("127.0.0.1", 0)) as server:
            socket.create_connection(server.getsockname(), timeout=5).close()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line, contextlib.suppress(OSError):
        line.connect(AWAY)      # afterwards the door is open again. A machine without any network says OSError


def test_a_run_closes_the_door_and_opens_it_again(go):  # noqa: F811
    seen = []

    def forgets(run):
        seen.append((run.offline, bool(egress._State.offline)))
        socket.getaddrinfo("example.org", 443)
        raise AssertionError("it got through")
    replay, _ = go(Machine(GOOD | {"CPU-03": forgets}), offline=True)
    assert statuses(replay) == {"CPU-02": ("OK", None), "CPU-03": ("NOT_CHECKED", "NO_SENSOR")}
    assert any("refused" in str(line.get("detail")) for line in replay.telemetry)
    assert seen == [(True, True)] and not egress._State.offline
    go(Machine(GOOD | {"CPU-02": lambda run: seen.append((run.offline, bool(egress._State.offline)))
                      or GOOD["CPU-02"]}))
    assert seen[-1] == (False, False)


# ---- The command and the window ----

@pytest.mark.parametrize("words", [["run", "--level", "l1"], ["pulse"]])
@pytest.mark.parametrize("offline", [True, False])
def test_the_switch_reaches_the_run(monkeypatch, tmp_path, capsys, words, offline):
    cli = sys.modules["karoptimus.shells.cli"]
    monkeypatch.setenv("KAROPTIMUS_STATE", str(tmp_path / "state"))
    monkeypatch.setattr(cli, "this_machine", lambda: SimpleNamespace(close=lambda: None))
    seen = []

    def run(*_, **more):
        seen.append(more)
        raise RuntimeError("enough")
    monkeypatch.setattr(runner, "run", run)
    assert cli.main([*words, *(["--offline"] if offline else [])]) == 4
    assert seen[0]["offline"] is offline
    capsys.readouterr()


def test_the_window_passes_it_on_and_keeps_it(window, monkeypatch):  # noqa: F811
    from karoptimus.shells.app import control
    asked = []
    real = control.jobs.start
    monkeypatch.setattr(control.jobs, "start", lambda arguments, *more: asked.append(arguments) or real(arguments,
                                                                                                      *more))
    window.set_offline(True)
    asyncio.run(window.run("l1"))
    until_done(window)
    asyncio.run(window.pulse())
    until_done(window)
    assert [("--offline" in arguments) for arguments in asked] == [True, True]
    again = control.Control(window._folder, window._command, window._models_folder, free_card_gb=lambda: 12.0)
    assert again.state.offline
    again.close()
    window.set_offline(False)
    asyncio.run(window.run("l1"))
    until_done(window)
    assert "--offline" not in asked[-1] and not window._offline.exists()


def test_offline_the_window_fetches_nothing(window):  # noqa: F811
    window.set_offline(True)
    name = "qwen3-1.7b-q4_k_m"
    with pytest.raises(ValueError, match="Offline mode is on"):
        window.before_get(name)
    with pytest.raises(ValueError, match="Offline mode is on"):
        window.get(name)
    assert not window.library.queue


def test_offline_mode_ends_a_download_in_the_middle(window):  # noqa: F811
    began = threading.Event()

    def fetch(entry, folder, go_on, say, metered):
        began.set()
        while True:
            go_on()
            time.sleep(0.01)
    window.library._fetch = fetch
    window.get("qwen3-1.7b-q4_k_m")
    assert began.wait(10)
    window.set_offline(True)
    end = time.monotonic() + 10
    while window.library.queue and time.monotonic() < end:
        time.sleep(0.01)
    assert not window.library.queue


# ---- Names of programs ----

@pytest.mark.parametrize("named, told", [(True, "server 2.3 GB, note 0.4 GB"),
                                         (False, "a program 2.3 GB, a program 0.4 GB")])
def test_a_bundle_to_share_names_no_program(monkeypatch, named, told):
    made = SimpleNamespace(run=SimpleNamespace(name_programs=named))

    def called(name):
        return Bench.called(made, name)
    monkeypatch.setattr(graphics.system, "program_name", lambda pid: {1: "server", 2: "note"}[pid])
    monkeypatch.setattr(host.system, "memory_by_program", lambda: {"server": 2.3, "note": 0.4})
    assert graphics.program_names({1: 2.3, 2: 0.4}, called) == told == host.largest_programs(called)


def test_the_words_of_the_report_hold_both(go):  # noqa: F811
    limited = Measurement([metric("changed_items", 0, "count")], 1, "2 versions", mode="RUN:LIMITED",
                          limited="offline, as asked: the clock wasn't compared with the internet", simulated=True)
    planted = Measurement([metric("changed_items", 1, "count"), metric("changed_item", "gpu", "text")], 1, "planted",
                          mode="RUN:LIMITED", limited="offline", simulated=True)
    replay, _ = go(Machine({"SYS-06": Found(planted, limited)}), only=("SYS-06",), offline=True)
    assert statuses(replay) == {"SYS-06": ("OK", None)} and "offline" in json.dumps(replay.report)
