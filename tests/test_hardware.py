"""Runs on a real Linux machine with an NVIDIA card: pytest -m hardware

Everywhere else these tests aren't even chosen, so they are never "skipped" and never pretend to have run.
"""

import statistics
import time

import pytest
from conftest import RUN_ID

from karoptimus.engine.recorder import Recorder, private_words, read_run, run_bytes
from karoptimus.engine.telemetry import TelemetrySidecar
from karoptimus.engine.watchdog import Watchdog
from karoptimus.registry.load import installed, metric_names

pytestmark = pytest.mark.hardware


@pytest.fixture
def linux():
    from karoptimus.adapters.linux import Linux
    made = Linux()
    yield made
    made.close()


def test_four_seconds_of_real_sensors(linux, tmp_path):
    dog = Watchdog(installed()["watchdog"])
    dog.set_active({"gpu0"})
    with Recorder(tmp_path / "run", RUN_ID, metric_names(installed())) as recorder:
        with TelemetrySidecar(recorder, dog, linux.sources(), 10) as sidecar:
            time.sleep(4)
        assert (sidecar.error, dog.reason) == (None, None)
    lines, _ = read_run(tmp_path / "run")
    assert [line["seq"] for line in lines] == list(range(len(lines)))
    by_device = {device: [line for line in lines if line["device"] == device]
                 for device in ("cpu", "gpu0", "machine", "ssd0", "battery")}
    assert len(by_device["cpu"]) >= 35 and len(by_device["gpu0"]) >= 35     # about 10 per second
    assert 3 <= len(by_device["ssd0"]) <= 6                                 # about 1 per second
    for device, low, high in (("cpu", 20, 105), ("gpu0", 20, 100), ("ssd0", 10, 90)):
        assert all(low < line["values"]["temp_c"] < high for line in by_device[device])
    assert not any(line.get("planted") or line.get("simulated") for line in lines)
    assert not all(line["fresh"] for line in by_device["battery"])      # a charge doesn't change every second
    gaps = [after["t_mono_ns"] - before["t_mono_ns"]
            for before, after in zip(by_device["cpu"], by_device["cpu"][1:], strict=False)]
    assert 90 <= statistics.median(gaps) / 1e6 <= 115


def test_nothing_private_in_real_lines_or_in_the_machine(linux, tmp_path):
    from karoptimus.engine.recorder import Filter
    machine = Filter(metric_names(installed())).clean(linux.machine("m-test"))
    with Recorder(tmp_path / "run", RUN_ID, metric_names(installed())) as recorder:
        words = [word for word in private_words() if len(word) > 2]
        recorder.event("OTHER", detail=f"trouble in {words[0]} on {words[-1]}")
        for source in linux.sources():
            look = source.read()
            recorder.sample(None, source=source.name, device=source.device, period_ms=None, fresh=True,
                            values=look.values, missing=look.missing)
    written = b"".join(run_bytes(tmp_path / "run")).decode() + str(machine)
    assert words and not [word for word in words if word.lower() in written.lower()]
    assert "removed" not in str(machine), machine      # and the filter didn't have to cut anything out
    assert machine["gpus"][0]["name"].startswith("NVIDIA") and machine["ram_gb"] > 1
