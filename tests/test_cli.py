"""The commands, their words and their exit codes. And the placeholders, which must not pretend."""

import importlib
import json
import subprocess
import sys

import pytest
from conftest import ROOT, unverified_faults

from karoptimus.cli import main as cli
from karoptimus.cli.main import main


def test_verify_detector(capsys):
    assert main(["verify-detector"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines[:4]] == ["BITFLIP", "STALL", "CORRUPT", "READING"]
    assert all("caught" in line for line in lines[:4]) and "simulated" in lines[3]
    assert lines[4] == "4 of 4 = VERIFIED"


def test_verify_detector_with_a_missed_fault(capsys, monkeypatch):
    planted = unverified_faults()
    monkeypatch.setattr(cli.faults, "plant_all", lambda: planted)
    assert main(["verify-detector"]) == 2
    out = capsys.readouterr().out
    assert "3 of 4 = NOT VERIFIED" in out and "MISSED" in out


def test_demo_and_replay(tmp_path, capsys):
    path = tmp_path / "demo.zip"
    assert main(["demo", "--out", str(path)]) == 0
    assert capsys.readouterr().out.startswith("SYNTHETIC: ")
    assert main(["replay", str(path)]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "IDENTICAL"
    assert b"SYNTHETIC: made-up values" in path.read_bytes()
    assert main(["demo", "--out", str(path)]) == 4      # an existing file stays
    assert main(["demo", "--out", str(path), "--force", "--strict"]) == 1
    capsys.readouterr()
    assert main(["replay", str(path)]) == 0


def test_replay_of_a_damaged_bundle(tmp_path, capsys, demo_bundle):
    path = tmp_path / "demo.zip"
    damaged = bytearray(demo_bundle)
    damaged[len(damaged) // 2] ^= 1
    path.write_bytes(damaged)
    assert main(["replay", str(path)]) == 4
    captured = capsys.readouterr()
    assert "IDENTICAL" not in captured.out and "BundleError" in captured.err
    assert main(["replay", str(tmp_path / "nowhere.zip")]) == 4


def test_replay_of_a_forged_verdict(tmp_path, capsys, demo_bundle):
    from test_bundle import repack, unpack
    files = unpack(demo_bundle)
    files["verdict.json"] = files["verdict.json"].replace(b'"status":"NOTE"', b'"status":"OK"')
    path = tmp_path / "forged.zip"
    path.write_bytes(repack(files))
    assert main(["replay", str(path)]) == 1
    assert capsys.readouterr().out.startswith("DIFFERENT: verdict.json.tests")


def test_replay_says_when_the_catalog_is_another_one(tmp_path, capsys, demo_bundle):
    from test_bundle import repack, unpack
    path = tmp_path / "bundle.zip"
    path.write_bytes(demo_bundle)
    main(["replay", str(path)])
    assert "another catalog" not in capsys.readouterr().out
    files = unpack(demo_bundle)
    files["tests_catalog.yaml"] += b"\n# changed\n"
    report = json.loads(files["report.json"])
    from karoptimus.engine.bundle import sha256
    old = report["run"]["registry_sha256"].encode()
    files["report.json"] = files["report.json"].replace(old, sha256(files["tests_catalog.yaml"]).encode())
    path.write_bytes(repack(files))
    assert main(["replay", str(path)]) == 0
    assert "another catalog" in capsys.readouterr().out


def test_list(capsys):
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "71 tests in 13 parts" in out and "COOL-06" in out and "N/A:NO_FAN" in out


def test_run_is_not_built_yet(capsys):
    assert main(["run", "--level", "L1"]) == 4
    assert capsys.readouterr().out.strip() == "Not built yet: Milestone 2"


def test_every_command_speaks_json(tmp_path, capsys):
    path = str(tmp_path / "demo.zip")
    for command, code in [(["verify-detector"], 0), (["demo", "--out", path], 0), (["replay", path], 0), (["list"], 0),
                          (["run"], 4), (["replay", path + "x"], 4)]:
        assert main([*command, "--json"]) == code
        assert isinstance(json.loads(capsys.readouterr().out), dict)


@pytest.mark.parametrize("arguments", [[], ["bogus"], ["demo"], ["list", "--colour"]])
def test_a_typing_mistake_is_an_own_error_and_not_an_unverified_detector(arguments):
    with pytest.raises(SystemExit) as stop:
        main(arguments)
    assert stop.value.code == 4


def test_the_installed_command_works():
    answer = subprocess.run([sys.executable, "-m", "karoptimus.cli.main", "run"], cwd=ROOT, capture_output=True,
                            text=True)
    assert (answer.returncode, answer.stdout.strip()) == (4, "Not built yet: Milestone 2")


@pytest.mark.parametrize("module, function, arguments", [
    ("engine.runner", "run", ["L1_SMOKE"]), ("engine.telemetry", "start", [100]),
    ("engine.roofline", "forecast", [100, 5, 0.5]), ("adapters.linux", "connect", []),
    ("adapters.windows", "connect", []), ("adapters.macos", "connect", []), ("adapters.android", "connect", []),
])
def test_a_placeholder_never_pretends(module, function, arguments):
    loaded = importlib.import_module(f"karoptimus.{module}")
    assert "Milestone 2" in loaded.__doc__
    with pytest.raises(NotImplementedError, match="Milestone 2"):
        getattr(loaded, function)(*arguments)
