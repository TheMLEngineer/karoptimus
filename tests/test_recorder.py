"""No gaps, no way back, nothing private on the disk, and a crash leaves a readable file."""

import getpass
import json
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from conftest import RUN_ID, as_metrics

from karoptimus.engine import recorder as recorder_module
from karoptimus.engine.recorder import (
    DATABASE,
    MEASUREMENTS,
    REMOVED,
    TELEMETRY,
    Filter,
    Recorder,
    database_lines,
    ended_utc,
    private_words,
    read_run,
)
from karoptimus.schemas.load import SchemaError

SAMPLE = {"source": "test", "device": "cpu", "period_ms": 100, "fresh": True, "values": {"temp_c": 60.5}}
NAMES = ["mismatches", "bus"]


def test_eight_threads_leave_no_gap(tmp_path):
    with Recorder(tmp_path, RUN_ID, NAMES) as recorder:
        start = threading.Barrier(8)

        def work():
            start.wait()
            for _ in range(50):
                recorder.sample("CPU-01", **SAMPLE)

        threads = [threading.Thread(target=work) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    telemetry, _ = read_run(tmp_path)       # raises when a number is missing
    assert [line["seq"] for line in telemetry] == list(range(400))
    times = [line["t_mono_ns"] for line in telemetry]
    assert times == sorted(times)
    assert database_lines(tmp_path, "telemetry") == telemetry


def test_a_slow_clock_makes_every_missing_lock_visible(tmp_path):
    """The clock yields to the other threads at the worst moment. Without the lock, numbers would repeat."""
    import time
    with Recorder(tmp_path, RUN_ID, NAMES, clock=lambda: time.sleep(0.001) or time.monotonic_ns()) as recorder:
        problems = []

        def work():
            try:
                for _ in range(10):
                    recorder.sample(None, **SAMPLE)
            except Exception as error:
                problems.append(error)

        threads = [threading.Thread(target=work) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert not problems
    assert len(read_run(tmp_path)[0]) == 80


def test_time_never_goes_backwards(tmp_path):
    ticks = iter([100, 50, 70, 120])
    with Recorder(tmp_path, RUN_ID, NAMES, clock=lambda: next(ticks)) as recorder:
        for _ in range(4):
            recorder.sample(None, **SAMPLE)
    assert [line["t_mono_ns"] for line in read_run(tmp_path)[0]] == [100, 100, 100, 120]


@pytest.mark.parametrize("table", ["telemetry", "measurements"])
@pytest.mark.parametrize("statement", [
    "UPDATE {} SET line = 'x'", "DELETE FROM {}", "INSERT OR REPLACE INTO {} VALUES (0, 'x')",
    "INSERT INTO {} VALUES (0, 'x') ON CONFLICT (seq) DO UPDATE SET line = 'x'"])
def test_the_database_refuses_changes(tmp_path, table, statement):
    with Recorder(tmp_path, RUN_ID, NAMES) as recorder:
        recorder.begin()
        recorder.measure("real", "CPU-02", as_metrics({"mismatches": 0}), coverage="1 s")
    db = sqlite3.connect(tmp_path / DATABASE)
    try:
        with pytest.raises(sqlite3.DatabaseError, match="append only"):
            db.execute(statement.format(table))
    finally:
        db.close()
    assert len(database_lines(tmp_path, table)) == 1


CHILD = """
import sys, time
from pathlib import Path
from karoptimus.engine.recorder import Recorder
recorder = Recorder(Path(sys.argv[1]), sys.argv[2], ["mismatches"])
recorder.begin()
recorder.begin("GPU-04")
for _ in range(5):
    recorder.sample("GPU-04", source="test", device="gpu0", period_ms=100, fresh=True, values={"temp_c": 70})
print("ready", flush=True)
time.sleep(60)
"""


def test_a_killed_process_leaves_a_readable_file(tmp_path):
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(tmp_path), RUN_ID], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "ready"
    finally:
        child.kill()
        child.wait()
        child.stdout.close()
    telemetry, _ = read_run(tmp_path)
    assert [line["kind"] for line in telemetry] == ["begin", "begin"] + ["sample"] * 5
    assert ended_utc(telemetry) is None     # the finding: this run never ended
    in_database = database_lines(tmp_path, "telemetry")
    assert in_database == telemetry[:len(in_database)] and len(in_database) >= 2


def test_begin_and_end_are_on_the_disk_before_the_call_returns(tmp_path, monkeypatch):
    synced = []
    monkeypatch.setattr(recorder_module, "_to_disk", lambda file: (file.flush(), synced.append(file.name)))
    recorder = Recorder(tmp_path, RUN_ID, NAMES)
    for call in (recorder.begin, recorder.end):
        synced.clear()
        call()
        assert [Path(name).name for name in synced] == [TELEMETRY]
        assert len(database_lines(tmp_path, "telemetry")) == len(read_run(tmp_path)[0])
    synced.clear()
    recorder.sample(None, **SAMPLE)
    assert synced == []
    recorder.close()


def test_the_real_sync_reaches_the_drive(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(recorder_module.sys, "platform", "linux")
    monkeypatch.setattr(recorder_module.os, "fsync", calls.append)
    with open(tmp_path / "file", "w") as file:
        recorder_module._to_disk(file)
        assert calls == [file.fileno()]


def test_a_line_cut_off_by_a_crash_is_left_out(tmp_path):
    with Recorder(tmp_path, RUN_ID, NAMES) as recorder:
        recorder.begin()
        recorder.end()
    path = tmp_path / TELEMETRY
    path.write_bytes(path.read_bytes()[:-20])
    telemetry, _ = read_run(tmp_path)
    assert len(telemetry) == 1 and ended_utc(telemetry) is None


def test_a_finished_run_has_its_end(tmp_path):
    with Recorder(tmp_path, RUN_ID, NAMES) as recorder:
        recorder.begin()
        recorder.begin("CPU-01")
        recorder.end("CPU-01")
        assert ended_utc(read_run(tmp_path)[0]) is None     # the end of a test isn't the end of the run
        recorder.end()
    telemetry, _ = read_run(tmp_path)
    assert ended_utc(telemetry) == telemetry[-1]["t_utc"]


SECRETS = ["zaphod", "heart-of-gold", "/home/zaphod", "S5GXNX0R123456", "aa:bb:cc:dd:ee:ff",
           "GPU-0b0e7a52-1111-2222-3333-3f0d2c9b1a11", r"C:\Users\Zaphod"]


def test_nothing_private_reaches_the_disk(tmp_path):
    sentence = " and ".join([*SECRETS, "serial number: QX77", "user ZAPHOD", "~/models/a.gguf"])
    with Recorder(tmp_path, RUN_ID, NAMES, private=["zaphod", "heart-of-gold", "/home/zaphod"]) as recorder:
        recorder.begin()
        recorder.sample(None, **{**SAMPLE, "source": sentence, "device": "zaphod", "user_name": "zaphod",
                                 "values": {"temp_c": 1, "host": "heart-of-gold"},
                                 "missing": {"fan_rpm": "NO_FAN", "zaphod": "NO_FAN"}})
        recorder.event("OTHER", detail=sentence)
        recorder.measure("real", "SSD-04", [
            {"name": "bus", "value": sentence, "unit": "zaphod", "serial": "S5GXNX0R123456", "limit": sentence},
            {"name": "zaphod", "value": 1, "unit": ""}],
            coverage=sentence, adapter=sentence, limited=sentence, home="/home/zaphod")
        with pytest.raises(SchemaError):
            recorder.begin("zaphod")
        with pytest.raises(SchemaError):
            recorder.event("zaphod")
    everything = b"".join(path.read_bytes() for path in tmp_path.iterdir()).lower()
    for secret in [*SECRETS, "QX77", "a.gguf"]:
        for form in (secret, json.dumps(secret)[1:-1]):
            assert form.lower().encode() not in everything, secret
    telemetry, measurements = read_run(tmp_path)
    assert telemetry[1]["values"] == {"temp_c": 1} and telemetry[1]["missing"] == {"fan_rpm": "NO_FAN"}
    assert [metric["name"] for metric in measurements[0]["metrics"]] == ["bus"]


def test_the_private_words_of_this_machine_are_found():
    words = private_words()
    assert getpass.getuser() in words and str(Path.home()) in words


@pytest.mark.parametrize(("home", "storage", "word"), [
    ("/data/user/0/com.karoptimus.app/files/data", "/data/user/0/com.karoptimus.app/files/data", None),
    ("/Users/trillian", "/Users/trillian/Library/Application Support/com.karoptimus.app/data", "trillian"),
    ("/Users/data", None, "data")])
def test_the_storage_of_an_app_is_nobodys_name(monkeypatch, home, storage, word):
    """On a real Android, "random data" once became "random [removed]", because the home of an app ends with `data`."""
    monkeypatch.setattr(Path, "home", lambda: Path(home))
    monkeypatch.delenv("FLET_APP_STORAGE_DATA", raising=False)
    if storage:
        monkeypatch.setenv("FLET_APP_STORAGE_DATA", str(Path(storage)))
    words = private_words()
    assert str(Path(home)) in words and (word in words if word else "data" not in words)


def test_the_filter_leaves_harmless_text_alone():
    clean = Filter([], private=["al", "trillian"])
    for text in ("30 s, 20 checks per product", "9 of 16 GB, 30 s", "GB/s", "thermal limit", "pynvml", "NOT_CHECKED"):
        assert clean.text(text) == text
    assert clean.text("al is here") == f"{REMOVED} is here"
    assert clean.text("log_trillian_1") == f"log_{REMOVED}_1"


def test_a_recorder_never_writes_over_an_old_run(tmp_path):
    Recorder(tmp_path, RUN_ID, NAMES).close()
    with pytest.raises(FileExistsError):
        Recorder(tmp_path, RUN_ID, NAMES)


def test_a_line_that_breaks_the_schema_is_not_written(tmp_path):
    with Recorder(tmp_path, RUN_ID, NAMES) as recorder:
        with pytest.raises(SchemaError):
            recorder.sample(None, source="test")
        with pytest.raises(SchemaError):
            recorder.measure("real", "CPU-02", as_metrics({"mismatches": 0}))     # no coverage
        recorder.begin()
    assert [line["seq"] for line in read_run(tmp_path)[0]] == [0]
    assert (tmp_path / MEASUREMENTS).read_bytes() == b""
