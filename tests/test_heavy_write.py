"""SSD-06 writes up to 64 GB. It may do so only after somebody has said yes to that, and at no other time."""

import asyncio
from types import SimpleNamespace

import pytest
from test_gui_state import demo, pretend, until_done, window  # noqa: F401
from test_runner import Machine, count, go, statuses  # noqa: F401

from karoptimus.adapters import here
from karoptimus.adapters.base import Found, Measurement, metric
from karoptimus.engine import runner
from karoptimus.registry.load import ids_for_level, installed
from karoptimus.runtime import room
from karoptimus.shells import cli as main

SSD = ids_for_level(installed(), "L2_PART", "SSD")


def steady(written: list):
    """A stand-in for SSD-06 that notes that it was asked, as if it had written its gigabytes."""
    def probe(run):
        written.append("64 GB")
        values = {"round_spread": 0.05, "round_trend": 0.02, "round_range_mb_s": 50, "round_drift_mb_s": 20,
                  "round_mean_mb_s": 1000}
        slow = values | {"round_spread": 0.7, "round_range_mb_s": 700}
        return Found(*(Measurement([metric(name, value, "ratio" if name in ("round_spread", "round_trend") else "MB/s")
                                    for name, value in told.items()], 1, "made up", simulated=True)
                       for told in (slow, values)))
    return probe


def test_the_part_ssd_never_asks_for_the_heavy_test_by_itself(go):  # noqa: F811
    assert "SSD-06" in SSD
    written = []
    machine = Machine({"SSD-06": steady(written)})
    replay, _ = go(machine, only=("SSD-06",))
    assert written == [] and machine.asked == []
    assert statuses(replay) == {"SSD-06": ("NOT_CHECKED", "USER_SKIPPED")}
    assert any("--allow-heavy-write" in str(line) for line in replay.telemetry)     # and it says what would change that


def test_with_a_yes_it_runs(go):  # noqa: F811
    written = []
    replay, _ = go(Machine({"SSD-06": steady(written)}), only=("SSD-06",), heavy_writes=True)
    assert written == ["64 GB"] and statuses(replay) == {"SSD-06": ("OK", None)}


@pytest.mark.parametrize("more, allowed", [([], False), (["--allow-heavy-write"], True)])
def test_the_command_line_needs_the_word(monkeypatch, capsys, more, allowed):
    asked = []

    def run(machine, level, part, **given):
        asked.append((level, part, given["heavy_writes"]))
        verdict = {"line": "made up", "status": "OK", "ai_setup": "ready"}
        return SimpleNamespace(data=b"", replay=SimpleNamespace(
            report={"tests": [], "verdict": verdict, "run": {"exit_code": 0},
                    "machine": {"cpu": "made up", "gpus": []}}))
    monkeypatch.setattr(main, "this_machine", lambda: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(main.runner, "run", run)
    monkeypatch.setattr(here, "heavy_write_gb", lambda: 41.5)
    assert main.main(["run", "--level", "l2", "--part", "SSD", *more]) == 0
    told = capsys.readouterr()
    assert asked == [("L2_PART", "SSD", allowed)]
    assert "41.5 GB" in (told.err if allowed else told.out) and ("left out" in told.out) != allowed


def test_no_other_way_leads_to_it():
    catalog = installed()
    for level in ("L1_SMOKE", "L3_SOAK", "L4_BURN_IN", "PULSE"):
        assert not set(runner.HEAVY_WRITES) & set(ids_for_level(catalog, level)), level
    assert runner.Run.__dataclass_fields__["heavy_writes"].default is False


@pytest.mark.parametrize("usable, gb", [(1000, 64), (256, 64), (100, 25), (40, 10)])
def test_the_number_in_the_question_is_the_limit_of_the_test(monkeypatch, usable, gb):
    params = next(test for test in installed()["tests"] if test["id"] == "SSD-06")["method_params"]
    assert room.heavy_write_gb(params, usable) == gb
    monkeypatch.setattr(here, "sensors", lambda: SimpleNamespace(room=lambda: SimpleNamespace(drive_free_gb=usable)))
    monkeypatch.setattr(here, "NAME", "linux")
    assert here.heavy_write_gb() == gb
    monkeypatch.setattr(here, "NAME", "android")        # there it never runs, so nobody is asked
    assert here.heavy_write_gb() is None


def test_the_window_hands_the_yes_on_and_only_the_yes(window, monkeypatch):  # noqa: F811
    given = []
    monkeypatch.setattr(window, "_start", lambda working, arguments: given.append(arguments) or asyncio.sleep(0))
    asyncio.run(window.run("l2", "SSD"))
    asyncio.run(window.run("l2", "SSD", heavy_writes=True))
    assert ["--allow-heavy-write" in arguments for arguments in given] == [False, True]
    window._heavy_write_gb = lambda: 12.5
    assert window.heavy_write_gb("SSD") == 12.5 and window.heavy_write_gb("Cooling") is None
