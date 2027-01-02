"""`--live`: what a window hears while the command line works, and `fetch`."""

import io
import json

import pytest
from test_runner import GOOD, Machine

from karoptimus.engine import runner
from karoptimus.engine.history import History
from karoptimus.registry.models import installed_models
from karoptimus.shells import live
from karoptimus.shells.cli import main


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def lines():
    stream, clock = io.StringIO(), Clock()
    made = live.Lines(stream, clock)
    made.clock = clock
    made.told = lambda: [json.loads(line) for line in stream.getvalue().splitlines()]
    return made


def test_a_run_tells_its_detector_its_tests_and_its_readings(tmp_path, lines):
    runner.run(Machine(GOOD), "L2_PART", "Processor", only=["CPU-02", "CPU-03"], history=History(tmp_path / "a.db"),
               say=lines.say, live=lines)
    told = lines.told()
    assert {"kind": "detector", "caught": 4, "of": 4} in told
    tests = [line for line in told if line["kind"] == "test"]
    assert [(line["test_id"], line["place"], line["of"]) for line in tests] == [("CPU-02", 0, 2), ("CPU-03", 1, 2)]
    assert next(line for line in told if line["kind"] == "telemetry")["devices"]["cpu"]["temp_c"] == 50.0


def test_readings_come_a_few_times_a_second_and_keep_every_device(lines):
    for heat in range(100):
        lines.look("cpu", {"temp_c": heat})
        lines.look("gpu0", {"temp_c": heat, "power_w": 90})
        lines.clock.now += 0.01
    told = lines.told()
    assert 3 <= len(told) <= 5       # 2 to 4 each second is what a window draws
    assert told[-1]["devices"].keys() == {"cpu", "gpu0"}


def test_a_download_always_tells_its_end(lines):
    for at in (0, 10, 50, 100):
        lines.download(at, 100)
    assert [(line["at"], line["size"]) for line in lines.told()] == [(0, 100), (100, 100)]


def test_fetch_takes_what_is_here_and_refuses_unknown_names(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    model = min(installed_models(), key=lambda model: model["size_bytes"])
    file = tmp_path / "karoptimus/models" / model["url"].rsplit("/", 1)[-1]
    file.parent.mkdir(parents=True)
    with open(file, "wb") as empty:
        empty.truncate(model["size_bytes"])     # a hole in the file system. It takes no room
    assert main(["fetch", model["id"], "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"model": model["id"], "file": file.name}
    assert main(["fetch", "no-such-model"]) == 4
    assert "unknown model" in capsys.readouterr().err


def test_fetch_names_the_engine_that_we_dont_bring_along(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert main(["fetch", "kokoro-82m"]) == 4
    told = capsys.readouterr().err
    assert "no engine for kokoro-82m" in told and "karoptimus guide kokoro-82m" in told and not list(tmp_path.iterdir())


def test_ctrl_c_judges_nothing(monkeypatch, capsys):
    def stop(*_):
        raise KeyboardInterrupt
    monkeypatch.setattr("karoptimus.shells.cli.faults.plant_all", stop)
    assert main(["verify-detector"]) == 130
    assert "Nothing was judged" in capsys.readouterr().err
