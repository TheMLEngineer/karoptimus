"""Heat and storage of a phone that hides, lies or says nothing. Nothing of that may ever look like a cool phone."""

import dataclasses
import json
import math

import pytest

from karoptimus.contracts.types import Provenance, Verdict, is_healthy
from karoptimus.engine import measured
from karoptimus.probe.drivers import android_adpf as adpf
from karoptimus.probe.drivers.android_adpf import EveryTenSeconds, Heat
from karoptimus.runtime import karo
from karoptimus.shells.app import health


def looks(answers, times):
    clock, asked = iter(times), []

    def ask():
        asked.append(1)
        return answers[len(asked) - 1]
    ten = EveryTenSeconds(ask, clock=lambda: next(clock))
    return [ten() for _ in times], len(asked), ten


def test_the_forecast_is_asked_every_ten_seconds_at_most():
    found, asked, _ = looks([(0.5, 0), (0.7, 0)], [0, 3, 9.99, 10])
    assert found == [(0.5, 0)] * 3 + [(0.7, 0)] and asked == 2


@pytest.mark.parametrize("first", [0.0, math.nan, None])
def test_the_first_answer_decides_whether_there_is_a_forecast(first):
    found, _, ten = looks([(first, 0), (0.9, 0)], [0, 11])
    assert found == [(None, 0), (None, 0)] and ten.supported is False


def test_a_forecast_that_fails_once_is_not_given_up():
    found, _, ten = looks([(0.4, 0), (math.nan, 0), (0.6, 1)], [0, 10, 20])
    assert [headroom for headroom, _ in found] == [0.4, None, 0.6] and ten.supported


@pytest.mark.parametrize("heat, lied, held_back", [
    (Heat(0.5, 0, 0.98), False, False), (Heat(0.86, 0, 0.98), True, False), (Heat(0.5, 0, 0.80), True, True),
    (Heat(1.0, 0), True, True), (Heat(0.5, 2, 0.9), False, True), (Heat(0.9, 1), False, False),
    (Heat(None, None, 0.99), False, False), (Heat(None, None), False, None)])
def test_a_state_that_stays_zero_is_not_believed(heat, lied, held_back):
    assert heat.lied == lied and heat.held_back == held_back
    assert (heat.status_provenance is Provenance.OEM_UNTRUSTED) == lied


def report(**changes):
    values = {"any_brake": False, "speed_kept": 0.97, "soak_s": 120.0, "thermal_headroom_peak": 0.6,
              "thermal_status": 0, "status_untrusted": False} | changes
    status = "NOTE" if values["any_brake"] else "OK"
    return {"run": {"exit_code": 0, "level": "L1_SMOKE", "app_version": "2.0.0", "started_utc": "2026-12-31T00:00:00Z"},
            "machine": {"id": "m", "cpu": "Chip 9", "form_factor": "phone", "gpus": []},
            "verdict": {"status": status, "line": "OK"},
            "tests": [{"id": "COOL-03", "status": status, "adapter": "android", "coverage": "", "seconds": 120,
                       "metrics": [{"name": name, "value": value, "unit": ""} for name, value in values.items()]}]}


def test_hidden_degrees_say_why_and_what_was_looked_at():
    degrees, speed = measured.of_report(report())
    assert (degrees.value, degrees.verdict, degrees.provenance) == (None, Verdict.UNAVAILABLE, Provenance.UNAVAILABLE)
    told = degrees.engineering_note
    assert told.user_summary == ("Thermal sensor is restricted by Android on this device. Stability was verified using "
                                 "sustained speed testing.")
    assert told.technical_reason == ("Non-rooted Android SELinux policy blocks /sys/class/thermal; CPU die temperature "
                                     "cannot be read directly.")
    assert told.fallback_used == "Monitored ADPF thermal headroom (10s cadence) and 120s sustained compute soak."
    assert (speed.value, speed.unit, speed.verdict) == (97.0, "%", Verdict.PASS)


def first_run(**changes) -> dict:
    """A memory speed on the very first day. It was measured, and there is no earlier one."""
    made = report()
    made["tests"].append({"id": "RAM-04", "status": "NOT_CHECKED", "reason_code": "NO_BASELINE", "adapter": "android",
                          "coverage": "there is no earlier run", "seconds": 1,
                          "metrics": [{"name": "measured_gb_s", "value": 24.7, "unit": "GB/s"}]} | changes)
    return made


def test_a_first_run_says_what_was_measured_and_never_that_it_was_blocked():
    """A phone once said "24.7 GB/s" on one page and "Unavailable" on the next, and Karo said both in one answer."""
    one = measured.of_report(first_run())[-1]
    assert one.value is None and one.verdict is Verdict.UNAVAILABLE         # nothing judged it, so it's no OK either
    assert one.engineering_note.user_summary == "Measured 24.7 GB/s. A later check can compare with it."
    drawn = health.engineering_note(one).content.controls[0].controls[-1].value
    told = json.dumps(dataclasses.asdict(one.engineering_note))
    said = karo._shown({"name": one.name, "value": None, "unit": "", "note_json": told})
    assert drawn == "Not compared yet" and said.startswith("System memory speed: not compared yet. Measured 24.7 GB/s.")
    for lacking in ({"metrics": []}, {"reason_code": "SANDBOX"}):
        other = measured.of_report(first_run(**lacking))[-1]
        assert "Measured" not in other.engineering_note.user_summary
    assert health.engineering_note(other).content.controls[0].controls[-1].value == "Unavailable"


def test_the_note_never_claims_a_test_that_did_not_happen():
    short = measured.of_report(report(speed_kept=None, soak_s=None))[0].engineering_note
    assert "verified" not in short.user_summary and "soak" not in short.fallback_used
    slow = measured.of_report(report(speed_kept=0.7, any_brake=True))
    assert "verified" not in slow[0].engineering_note.user_summary
    assert [one.provenance for one in slow] == [Provenance.UNAVAILABLE, Provenance.OEM_UNTRUSTED,
                                               Provenance.EMPIRICAL_SOAK]
    assert slow[-1].verdict is Verdict.NOTE and not is_healthy(slow)


def test_the_storage_of_the_app_is_measured_and_leaves_nothing(tmp_path):
    found = adpf.storage(tmp_path, mib=4)
    assert found.total_gb >= found.free_gb > 0 and found.wrong_blocks == 0
    assert min(found.write_gb_s, found.read_gb_s, found.small_reads_s) > 0 and list(tmp_path.iterdir()) == []


def test_stop_takes_the_file_away_too(tmp_path):
    def stop():
        if any(tmp_path.iterdir()):
            raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        adpf.storage(tmp_path, stop, mib=4)
    assert list(tmp_path.iterdir()) == []


def test_a_full_phone_still_tells_its_size(tmp_path, monkeypatch):
    monkeypatch.setattr(adpf, "capacity", lambda folder: adpf.Storage(64.0, 0.001))
    assert adpf.storage(tmp_path) == adpf.Storage(64.0, 0.001) and list(tmp_path.iterdir()) == []
