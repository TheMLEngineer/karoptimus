"""A bundle from one real machine gives the same verdict, byte by byte, on every system that runs these tests.

tests/fixtures/rtx4090_pulse.zip is a real Pulse from a laptop with Linux and an RTX 4090, as the program wrote it."""

import importlib.util
import json
import re
import zipfile
from pathlib import Path

import pytest

from karoptimus.engine import bundle

HERE = Path(__file__).parent
FIXTURE = HERE / "fixtures" / "rtx4090_pulse.zip"
VERDICT = "46d842f8777fb1dc0733ad9701dc7d8e63c5e4804fdaf1e54831fc25c651bd67"

spec = importlib.util.spec_from_file_location("replay_all", HERE.parent / "tools" / "replay_all.py")
replay_all = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay_all)


def test_the_real_bundle_gives_the_same_verdict_here():
    found = bundle.replay(FIXTURE.read_bytes())
    assert found.difference is None
    assert found.sha256 == VERDICT
    tests = {test["id"]: test["status"] for test in found.report["tests"]}
    assert set(tests) == {"SYS-01", "SYS-06", "AI-01", "AI-02"} and set(tests.values()) == {"OK"}


def test_it_holds_nothing_private():
    with zipfile.ZipFile(FIXTURE) as pack:
        text = "\n".join(pack.read(name).decode() for name in pack.namelist())
        machine = json.loads(pack.read("report.json"))["machine"]
    assert not re.findall(r"/home/|/Users/|\\Users|192\.168\.|GPU-[0-9a-f]{8}-|serial", text)
    assert set(machine) == {"id", "os", "cpu", "ram_gb", "gpus", "storage", "drivers"}


def test_a_folder_of_bundles(tmp_path, capsys):
    for name in ("linux", "macos"):
        (tmp_path / name).mkdir()
        (tmp_path / name / f"{name}.zip").write_bytes(FIXTURE.read_bytes())
    assert replay_all.main([str(tmp_path), "--expect", "linux", "macos"]) == 0
    assert capsys.readouterr().out.count(VERDICT) == 2


def test_a_missing_or_a_changed_bundle_is_no_proof(tmp_path, capsys):
    assert replay_all.main([str(tmp_path)]) == 1        # nothing replayed is no proof either
    data = FIXTURE.read_bytes()
    (tmp_path / "linux.zip").write_bytes(data)
    assert replay_all.main([str(tmp_path), "--expect", "linux", "windows"]) == 1
    assert "windows: no bundle" in capsys.readouterr().out
    place = data.index(b"528.9")
    (tmp_path / "windows.zip").write_bytes(data[:place] + b"928.9" + data[place + 5:])
    assert replay_all.main([str(tmp_path), "--expect", "linux", "windows"]) == 1


@pytest.mark.parametrize("cut", [0, 100, 70_000])
def test_a_cut_bundle_is_refused(tmp_path, cut):
    (tmp_path / "linux.zip").write_bytes(FIXTURE.read_bytes()[:cut])
    assert replay_all.main([str(tmp_path)]) == 1
