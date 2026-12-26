"""The Android adapter without a phone: Java's answers are made up, everything after them is the real program.

The run of all 71 tests happens in a process of its own, because Python has to believe that it runs on Android before
KarOptimus is imported. See fake_phone.py.
"""

import math
import os
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fake_phone import ROUTER, FakePhone, Things, connect, ended

from karoptimus.adapters import here
from karoptimus.adapters.android import api, logs, move_in, network, sensors, storage, system
from karoptimus.adapters.android import bench as phone_bench
from karoptimus.adapters.android.probes import past
from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.shared import clock, models
from karoptimus.adapters.shared.doors import going_out, open_listeners
from karoptimus.adapters.shared.probes import drive
from karoptimus.engine import bundle, downloader
from karoptimus.engine.telemetry import Sidecar
from karoptimus.engine.watchdog import Reading, Watchdog
from karoptimus.registry.load import ids_for_level, installed
from karoptimus.schemas.load import check, read_lines

# What the order of December 26, 2026 says, word for word and not read from the catalog
REASONS = {
    "NO_ADAPTER": "GPU-01 GPU-02 GPU-03 GPU-04 GPU-05 TRAIN-01 TRAIN-02 TRAIN-03 TRAIN-04 TRAIN-05 PWR-03 SYS-04",
    "SANDBOX": "PWR-04 COOL-04 COOL-05 SSD-01 SYS-03 MIX-02",
    "UNIFIED_MEMORY": "VRAM-01 VRAM-02 VRAM-03 VRAM-04 VRAM-05",
    "NO_LINK": "PCIE-01 PCIE-02 PCIE-03 PCIE-04 PCIE-05",
    "NO_FAN": "COOL-06", "WEAR": "SSD-06", "LOW_MEMORY": "AI-07", "UNATTENDED": "MIX-05"}
CODED = {test_id: reason for reason, ids in REASONS.items() for test_id in ids.split()}
LIMITED = set("PWR-02 PWR-05 COOL-02 COOL-03 CPU-01 CPU-04 CPU-05 RAM-04 RAM-05 SSD-04 SSD-05 NIC-04 SYS-02 AI-03 "
              "AI-05 MIX-01".split())
ALL = [test["id"] for test in installed()["tests"]]
# These need an earlier run, 30 starts, or ten healthy phones that confirm the mark. Their values are on record anyway.
FIRST_RUN = {"RAM-04", "SYS-05", "SYS-06", "MIX-04", "AI-03"}
# A machine that is busy may be slow. A wrong answer has no excuse.
SPEED = {"COOL-01", "COOL-02", "COOL-03", "CPU-04", "CPU-05", "RAM-04", "RAM-05", "SSD-04", "SSD-05", "AI-01", "AI-02",
         "AI-04", "AI-05", "AI-06", "MIX-03"}


@pytest.fixture
def phone(monkeypatch) -> FakePhone:
    """The adapter of this process, with a made-up phone behind it."""
    made_up = FakePhone()
    monkeypatch.setattr(api._Line, "java", connect(made_up))
    monkeypatch.setattr(api._Line, "asked", True)
    monkeypatch.setattr(api, "heat", api.EveryTenSeconds(api._heat))
    return made_up


@pytest.fixture
def no_java(monkeypatch) -> None:
    monkeypatch.setattr(api._Line, "java", None)
    monkeypatch.setattr(api._Line, "asked", True)
    monkeypatch.setattr(api, "heat", api.EveryTenSeconds(api._heat))


# ---- All 71 tests, once ----

@pytest.fixture(scope="module")
def runs(tmp_path_factory) -> list[SimpleNamespace]:
    """Two runs. The second one has the first one to look back at."""
    folder, tests = tmp_path_factory.mktemp("phone"), Path(__file__).parent
    more = {"PYTHONPATH": os.pathsep.join([str(tests.parent), str(tests)])}
    done = subprocess.run([sys.executable, str(tests / "fake_phone.py"), str(folder)], env={**os.environ, **more},
                          capture_output=True, text=True, encoding="utf-8", timeout=600)
    assert done.returncode == 0, done.stderr[-3000:]
    found = []
    for turn in (0, 1):
        name = folder / f"run{turn}.zip"
        with zipfile.ZipFile(name) as file:
            lines = read_lines("measurement", file.read("measurements.jsonl"))
        replay = bundle.replay(name.read_bytes())
        found.append(SimpleNamespace(replay=replay, report=replay.report, lines=lines))
    return found


def test_the_split_is_the_ordered_one():
    assert len(ALL) == 71 and len(CODED) == 32 and len(LIMITED) == 16 and len(set(ALL) - set(CODED)) == 39
    column = {test["id"]: test["platforms"]["android"] for test in installed()["tests"]}
    for test_id in ALL:
        told = column[test_id]
        if test_id in CODED:
            assert told.split(":") == ["N/A" if CODED[test_id] in ("UNIFIED_MEMORY", "NO_LINK", "NO_FAN")
                                       else "NOT_CHECKED", CODED[test_id]]
        else:
            assert told == ("RUN:LIMITED" if test_id in LIMITED else "RUN")


@pytest.mark.parametrize("test_id", ALL)
def test_every_test_on_a_phone(runs, test_id):
    told = {test["id"]: test for test in runs[0].report["tests"]}[test_id]
    lines = {line["phase"]: line for line in runs[0].lines if line["test_id"] == test_id}
    if test_id in CODED:
        assert (told["status"], told["reason_code"]) == ("NOT_CHECKED", CODED[test_id])
        assert told.get("applicable", True) == (CODED[test_id] not in ("UNIFIED_MEMORY", "NO_LINK", "NO_FAN"))
        assert not lines["real"]["metrics"] and "plant" not in lines
    elif test_id in FIRST_RUN:
        assert (told["status"], told["reason_code"]) == ("NOT_CHECKED", "NO_BASELINE")
        assert told["metrics"] or test_id == "MIX-04"
    else:
        assert told["status"] in (("OK", "NOTE") if test_id in SPEED else ("OK",)), told
    if test_id not in CODED and "reason_code" not in lines["real"]:
        assert lines["plant"]["metrics"]
        for line in lines.values():
            assert line.get("mode") == ("RUN:LIMITED" if test_id in LIMITED else None)
            assert bool(line.get("limited")) == (test_id in LIMITED)


def test_with_an_earlier_run_nothing_is_left_open(runs):
    told = {test["id"]: test["status"] for test in runs[1].report["tests"]}
    open_ones = [test for test in runs[1].report["tests"] if test["status"] == "NOT_CHECKED"]
    assert not open_ones, [(test["id"], test["reason_code"], test["metrics"]) for test in open_ones]
    assert set(told) == {"CPU-04", "RAM-04", "SSD-04", "SSD-05", "SYS-06", "MIX-04"}
    assert set(told.values()) <= {"OK", "NOTE"} and told["MIX-04"] == told["SYS-06"] == "OK"
    references = {line["test_id"]: line.get("reference") for line in runs[1].lines if line["phase"] == "real"}
    assert {references[test_id] for test_id in ("CPU-04", "RAM-04", "SSD-04", "SSD-05")} == {"baseline"}


def test_the_bundle_of_a_phone(runs):
    for run in runs:
        assert run.replay.difference is None
        check("report", run.report)
        machine = run.report["machine"]
        assert machine["os"] == "Android 16, API 36, Example Phone 1" and machine["cpu"] == "Example Chip 9"
        assert machine["gpus"] == [] and machine["ram_gb"] == 7.8


# ---- Which system is this? ----

@pytest.mark.parametrize("platform, variables, name", [
    ("android", {}, "android"), ("linux", {"ANDROID_ROOT": "/system"}, "android"),
    ("linux", {"ANDROID_DATA": "/data"}, "android"), ("linux", {}, "linux"), ("win32", {}, "windows"),
    ("win32", {"ANDROID_ROOT": "C:\\sdk"}, "windows"), ("darwin", {"ANDROID_DATA": "x"}, "macos"),
    ("freebsd14", {}, "linux")])
def test_android_is_told_apart(platform, variables, name):
    assert here.which(platform, variables) == name


def test_an_app_keeps_everything_in_its_own_storage(monkeypatch, tmp_path):
    for name in ("HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        monkeypatch.setenv(name, "elsewhere")
    monkeypatch.delenv("FLET_APP_STORAGE_DATA", raising=False)
    move_in()
    assert os.environ["HOME"] == "elsewhere"        # no app, so nothing moves
    monkeypatch.setenv("FLET_APP_STORAGE_DATA", str(tmp_path))
    monkeypatch.delenv("XDG_STATE_HOME")
    move_in()
    assert os.environ["HOME"] == str(tmp_path) and os.environ["XDG_STATE_HOME"] == os.path.join(tmp_path, "state")
    assert os.environ["XDG_CACHE_HOME"] == "elsewhere"      # somebody chose this one


def test_a_quick_check_uses_the_stand_ins():
    ids = ids_for_level(installed(), "L1_SMOKE", graphics=phone_bench.Phone.has_graphics(SimpleNamespace(gpu=None)))
    assert {"CPU-02", "RAM-05", "RAM-01", "RAM-04"} <= set(ids)
    assert not {"GPU-01", "VRAM-01", "VRAM-02", "VRAM-04"} & set(ids)


# ---- Heat: never asked more often than every ten seconds ----

class Notes:
    """A recorder that only keeps the samples."""
    def __init__(self):
        self.lines = []

    def sample(self, test_id, **line):
        self.lines.append(line)


def test_the_forecast_of_the_heat_is_asked_every_ten_seconds_at_most(monkeypatch, phone, tmp_path):
    """Two minutes at ten beats a second. A window beside the run asks too, and gets the same answers."""
    now, asked = [1000.0], []

    def java_heat():
        asked.append(now[0])
        phone.headroom = 0.5 + len(asked) / 100
        return api._heat()
    monkeypatch.setattr(api, "heat", api.EveryTenSeconds(java_heat, clock=lambda: now[0]))
    ours, window, notes = sensors.Sensors(tmp_path), sensors.Sensors(tmp_path), Notes()
    dog = Watchdog(installed()["watchdog"], clock=lambda: now[0])
    side = Sidecar(notes, dog, ours.sources(), 0.1, clock=lambda: now[0])
    for _ in range(1200):
        side.look_once()
        window.cpu()
        now[0] += 0.1
    gaps = np.diff(asked)
    assert len(asked) >= 11 and gaps.min() >= api.HEAT_EVERY_S - 1e-6
    told = [line for line in notes.lines if line["source"] == "PowerManager"]
    assert len(told) >= 11 and all(line["period_ms"] is None or line["period_ms"] >= 10_000 for line in told)
    assert told[-1]["period_ms"] >= 10_000 and dog.reason is None
    for seq, line in enumerate(notes.lines[-50:]):
        check("telemetry", {"v": 1, "run_id": "0b0e7a52-6c1d-4d5e-9a57-3f0d2c9b1a11", "seq": seq, "t_mono_ns": seq,
                            "t_utc": "2026-12-26T12:00:00.000Z", "kind": "sample", "test_id": None, **line})


@pytest.mark.parametrize("headroom, state, flags", [
    (0.4, 0, []), (0.99, 0, []), (1.0, 0, ["THERMAL"]), (0.4, 1, ["THERMAL"]), (None, 3, ["THERMAL"]),
    (None, None, None), (1.2, None, ["THERMAL"])])
def test_when_a_phone_holds_itself_back(headroom, state, flags):
    assert sensors.read_heat(headroom, state) == flags


@pytest.mark.parametrize("sdk, headroom, told", [(36, 0.5, (0.5, 2)), (36, math.nan, (None, 2)), (29, 0.5, (None, 2)),
                                                 (28, 0.5, (None, None))])
def test_older_phones_tell_less_about_heat(phone, sdk, headroom, told):
    phone.sdk, phone.headroom, phone.heat = sdk, headroom, 2
    assert api._heat() == told


def test_critical_heat_stops_the_run(phone, tmp_path):
    dog = Watchdog(installed()["watchdog"])
    for state, stops in ((3, False), (4, True)):
        phone.heat = state
        api.heat._last = None
        for reading in sensors.Sensors(tmp_path).cpu().readings:
            dog.see(reading)
        assert bool(dog.reason) == stops
    assert "critical" in dog.reason
    assert Watchdog(installed()["watchdog"]).see(Reading("cpu", heat_alarm=False)) is None


# ---- Battery, memory and the phone itself ----

def test_battery_and_memory(phone, tmp_path):
    ours = sensors.Sensors(tmp_path)
    assert ours.battery and ours.on_mains() is True and ours.battery_wh() is None
    look = ours.machine()
    assert look.values["charge_pct"] == 84.0 and look.values["mem_used_gb"] == 2.7
    phone.plugged, phone.saver = 0, True
    assert ours.on_mains() is False and system.power_saver() is True
    assert ours.memory_gb() == (5.1, 7.8)
    phone.level = -1
    assert ours.machine().missing["charge_pct"] == "NO_SENSOR"


def test_without_java_the_files_answer_or_nobody(no_java, tmp_path):
    (tmp_path / "meminfo").write_text("MemTotal:        7812344 kB\nMemAvailable:    3906172 kB\n")
    ours = sensors.Sensors(tmp_path, proc=tmp_path)
    free, everything = ours.memory_gb()
    assert everything == pytest.approx(7.99984, rel=1e-4) and free == everything / 2
    assert ours.on_mains() is None and ours.battery is None and api.metered() is None and api.phone() == {}
    assert ours.cpu().missing["throttle"] == "NO_SENSOR" and ours.cpu().readings[0].heat_alarm is None
    assert sensors.Sensors(tmp_path, proc=tmp_path / "none").memory_gb() is None
    for ask in (network.router, lambda: logs.crashes(30)):
        with pytest.raises(NotChecked):
            ask()


def test_only_memory_that_was_swapped_out_can_come_back(no_java, tmp_path):
    (tmp_path / "self").mkdir()
    now = [0.0]

    def write(faults: int, out_kb: int) -> None:
        (tmp_path / "self/stat").write_text(f"7 (a (b) c) S 1 1 1 0 -1 0 500 0 {faults} 0 1 1\n")
        (tmp_path / "self/status").write_text(f"VmRSS:\t 100 kB\nVmSwap:\t {out_kb} kB\n")
    ours = sensors.Sensors(tmp_path, clock=lambda: now[0], proc=tmp_path)
    write(10, 0)
    assert ours.swap_in_mb_s() is None      # nothing to compare with yet
    now[0] = 1.0
    write(5000, 80)
    assert ours.swap_in_mb_s() == 0         # these pages came from files: nothing of ours was swapped out before
    now[0] = 2.0
    write(90_000, 0)
    assert ours.swap_in_mb_s() == round(80 * 1024 / 1e6, 3)


def test_cores_by_the_clock_they_reach(monkeypatch, tmp_path):
    speeds = [1.8e6] * 4 + [2.4e6] * 3 + [3.1e6]
    for cpu, speed in enumerate(speeds):
        folder = tmp_path / f"cpu{cpu}/cpufreq"
        folder.mkdir(parents=True)
        (folder / "cpuinfo_max_freq").write_text(f"{speed:.0f}\n")
    monkeypatch.setattr(system, "CPUS", tmp_path)
    monkeypatch.setattr(system, "PINNING", False)
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    assert list(system.cores().values()) == ["small"] * 4 + ["middle"] * 3 + ["fast"]
    (tmp_path / "cpu7/cpufreq/cpuinfo_max_freq").unlink()
    assert set(system.cores().values()) == {"core"}     # one is a secret, so nobody is sorted


def test_the_name_of_the_phone(phone):
    assert system.full_name() == "Android 16, API 36, Example Phone 1" and system.processor() == "Example Chip 9"
    assert system.versions()["system"] == "Android 16 BP4A.1"
    phone.sdk = 30
    assert system.processor() == "chip9"        # before Android 12 only the code name


# ---- Clock in threads ----

def test_a_chain_in_threads_notices_a_slow_core(monkeypatch):
    monkeypatch.setattr(clock, "system", SimpleNamespace(PROCESSES=False, pin=lambda cpu: None,
                                                         told_ghz=lambda cpu: None))
    alone = clock.pace([0], (256, 1024), 0.3)[0].ns_per_step
    slow = clock.pace([0], (256, 1024), 0.3, stretch=3)[0].ns_per_step
    assert 0.05 < alone < 20 and slow > 2 * alone


def test_a_chain_in_threads_is_really_dependent():
    """1 minus 1 minus 1 and so on: the end holds every step, and no order but this one gives it."""
    assert np.subtract.reduce(np.broadcast_to(np.ones(1), 4096)) == 1 - 4095


# ---- Storage ----

def bench_with(**more) -> SimpleNamespace:
    full = Reading("ssd0", drive_free_gb=100.0, drive_total_gb=128.0, drive_read_only=False)
    run = SimpleNamespace(writes_allowed=True, seen={}, catalog=installed(), go_on=lambda: None)
    return SimpleNamespace(run=run, sensors=SimpleNamespace(room=lambda: full), **more)


@pytest.fixture
def phone_storage(monkeypatch, tmp_path):
    """The rules of a phone, and the files of the system that runs this test."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(drive, "storage", SimpleNamespace(
        OWN_ROOM=storage.OWN_ROOM, drive_record=storage.drive_record, SMALL=storage.SMALL,
        DirectFile=here.storage.DirectFile))


def test_an_app_may_write_to_its_own_storage(phone_storage):
    """Nobody knows the health of the drive, and that alone forbids nothing here."""
    with drive.scratch_file(bench_with(), 0.1) as file:
        assert len(drive.write_random(bench_with(), file, 2 * drive.PIECE)) == 2


def test_a_drive_that_failed_gets_nothing_written(phone_storage):
    bench = bench_with()
    bench.run.writes_allowed = False
    with pytest.raises(NotChecked) as told, drive.scratch_file(bench, 0.1):
        pass
    assert told.value.reason_code == "WEAR"


def test_on_a_computer_an_unknown_health_still_forbids_writes(monkeypatch, phone_storage):
    monkeypatch.setattr(drive.storage, "OWN_ROOM", False)
    with pytest.raises(NotChecked) as told, drive.scratch_file(bench_with(), 0.1):
        pass
    assert told.value.reason_code == "SANDBOX" and here.storage.OWN_ROOM is False


# ---- Before a download: the line and the room ----

ORDER = downloader.Order("https://example.org/model.gguf", 1_000_000, "0" * 64)


class NoWeb:
    def __getattr__(self, name):
        raise AssertionError("nobody may ask the network")


def test_nothing_is_fetched_over_a_line_that_costs(phone, tmp_path):
    phone.metered = True
    done = downloader.fetch(ORDER, tmp_path / "model.gguf", web=NoWeb(), metered=api.metered)
    assert done.status == "metered" and "costs money" in done.detail and not list(tmp_path.glob("model*"))


def test_nothing_is_fetched_without_one_and_a_half_times_the_room(phone, monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(downloader, "enough_for", lambda folder, size, already: asked.append(size) or "too little")
    done = downloader.fetch(ORDER, tmp_path / "model.gguf", web=NoWeb(), metered=api.metered)
    assert done.status == "no_room" and asked == [ORDER.size]


@pytest.mark.parametrize("metered, test_id", [(True, "NIC-01"), (True, "NIC-02")])
def test_the_download_tests_wait_for_wifi(phone, metered, test_id):
    phone.metered = metered
    made = phone_bench.Phone.__new__(phone_bench.Phone)
    with pytest.raises(NotChecked) as told:
        made.probe(test_id)
    assert told.value.reason_code == "USER_SKIPPED" and "Wi-Fi" in told.value.detail


def test_the_reference_model_waits_for_wifi_too(phone, monkeypatch):
    phone.metered = True
    monkeypatch.setattr(models, "cached", lambda: None)
    made = phone_bench.Phone.__new__(phone_bench.Phone)
    made.run = SimpleNamespace(model=None, download=True, go_on=None)
    with pytest.raises(NotChecked, match="Wi-Fi"):
        made.model()


# ---- Network ----

def a_socket(near: str, far: str | None = None, listens: int = 0, kind: int = socket.SOCK_STREAM) -> SimpleNamespace:
    """What Linux says about a socket. Windows and macOS don't answer all of these questions."""
    def getpeername():
        if far is None:
            raise OSError("not connected")
        return far, 443
    return SimpleNamespace(family=socket.AF_INET, type=kind, getsockname=lambda: (near, 5000), getpeername=getpeername,
                           getsockopt=lambda level, name: listens)


def test_sockets_of_this_app_only():
    ours = (a_socket("127.0.0.1", listens=1), a_socket("0.0.0.0", listens=1), a_socket("127.0.0.1", "127.0.0.1"),
            a_socket("0.0.0.0", kind=socket.SOCK_DGRAM))
    told = [network.describe(one, str(number)) for number, one in enumerate(ours)]
    assert [entry["state"] for entry in told[:3]] == ["0A", "0A", "01"]
    assert open_listeners(told, {"0", "1"}) == 1 and open_listeners(told, {"0"}) == 0
    assert going_out(told, {"0", "1", "2", "3"}) == set()
    assert going_out([told[2] | {"far": "198.51.100.4"}], {"2"}) == {"2"}


def test_the_kernels_list_of_open_files(monkeypatch, tmp_path):
    """Names that vanish in this moment, and files that are no sockets, are passed over."""
    for name in ("3", "99999"):
        (tmp_path / name).write_text("no socket")
    monkeypatch.setattr(network, "FILES", tmp_path)
    assert network.sockets() == [] and network.inodes_of(os.getpid() + 1) == set()


def test_the_router_and_the_line(phone):
    assert network.router() == ROUTER and api.metered() is False
    phone.online = False
    assert api.metered() is None
    with pytest.raises(NotChecked) as told:
        network.router()
    assert told.value.reason_code == "NO_LINK"


def test_a_ping_by_hand():
    asked = network.question(5)
    assert network.checksum(asked) == 0 and asked[0] == 8 and len(asked) == 16      # a right packet sums up to zero

    class Line:
        def __init__(self, *answers):
            self.answers = list(answers)

        def settimeout(self, seconds):
            assert seconds > 0

        def recv(self, size):
            if not self.answers:
                raise TimeoutError
            return self.answers.pop(0)
    answer, late = b"\0" + asked[1:], b"\0" + network.question(4)[1:]
    until = time.perf_counter() + 5
    assert network._answer(Line(late, answer), 5, until) and not network._answer(Line(late, asked), 5, until)


def test_a_phone_that_forbids_pings_says_so(monkeypatch):
    def refuse(*_):
        raise PermissionError
    monkeypatch.setattr(network.socket, "socket", refuse)
    with pytest.raises(NotChecked) as told:
        network.ping(ROUTER, 1, lambda: None)
    assert told.value.reason_code == "SANDBOX"


# ---- How the app ended ----

def test_only_crashes_count(phone):
    phone.ends = Things([ended(5, 11, 1), ended(4, 0, 2), ended(2, 7, 3), ended(2, 9, 4), ended(10, 0, 5),
                         ended(5, 11, 45)])
    lines, count, last = logs.crashes(30)
    assert lines == ["native crash", "Java crash", "ended by the signal for bus error"] and count == 5
    assert logs.count_errors(lines) == (0, 3) and logs.count_errors([logs.PLANTED_OLD]) == (0, 1)
    assert last == pytest.approx(time.time() - 86400, abs=5)
    phone.sdk = 29
    with pytest.raises(NotChecked) as told:
        logs.crashes(30)
    assert told.value.reason_code == "NO_SENSOR"


@pytest.mark.parametrize("before, days_ago, resets", [
    (None, 3, 0), ({"ended": True}, 3, 0), ({"ended": False}, 3, 1), ({"ended": False}, 0.5, 0)])
def test_a_phone_that_went_off_leaves_an_unfinished_run(phone, before, days_ago, resets):
    """The last run was a day ago. If Android has seen the app end since then, the phone itself didn't go off."""
    phone.ends = Things([ended(10, 0, days_ago)])
    history = SimpleNamespace(before=before, before_at=time.time() - 86400)
    found = past.past_crashes(SimpleNamespace(run=SimpleNamespace(history=history)))
    assert {one["name"]: one["value"] for one in found.real.metrics}["hard_resets_30d"] == resets


# ---- The model runs on the processor ----

@pytest.mark.parametrize("log, told", [
    ("layer   0: dev = CPU\nlayer   1: dev = CPU\n", (2, 2, "Example Chip 9")),
    ("layer   0: dev = CPU\nlayer   1: dev = Vulkan0\n", (1, 2, "Vulkan0")), ("nothing", (0, 0, "unknown"))])
def test_where_the_layers_are(phone, log, told):
    engine = phone_bench.HostEngine.__new__(phone_bench.HostEngine)
    engine.log = log
    assert engine.placement() == told


def test_products_on_all_cores_are_the_same_products(monkeypatch):
    monkeypatch.setattr(system, "PINNING", False)
    rng = np.random.default_rng(3)
    a, b = (rng.integers(-50, 50, size=(37, 37)).astype(np.float32) for _ in range(2))
    assert (phone_bench.Phone.multiply(None, a, b) == a @ b).all()


def test_the_bursts_notice_one_bit():
    bench = SimpleNamespace(run=SimpleNamespace(go_on=lambda: None, sidecar=SimpleNamespace(now=time.monotonic)))
    with phone_bench.HostBursts(bench, 64) as bursts:
        assert bursts.one(0)[0] == 0 and bursts.one(0, flip=True)[0] == 1


def test_the_telemetry_names_what_a_phone_hides(runs):
    """No degrees, no watts, no clocks: each one is missing for a reason, and never a zero."""
    looks = [line for line in runs[0].replay.telemetry if line["kind"] == "sample" and line["device"] == "cpu"
             and not line.get("planted")]
    assert len(looks) > 10
    for look in looks:
        assert look["missing"] == dict.fromkeys(("temp_c", "power_w", "clock_mhz"), "SANDBOX")
        assert look["values"] == {"thermal_headroom": 0.62, "throttle": []}


@pytest.mark.parametrize("sends, calls", [((500, 500), 0), ((500, 920), 1), ((None, None), 0)])
def test_the_apps_own_bytes_show_a_call_that_no_look_has_seen(monkeypatch, sends, calls):
    """A connection between two looks leaves no trace in the list of sockets. The count of bytes keeps it."""
    from karoptimus.adapters.shared.probes import network as roads
    counted = list(sends)
    planted = [set(), set(), {"9"}]
    monkeypatch.setattr(roads, "calls_outside", lambda: planted.pop(0) if len(planted) > 1 else planted[0])
    monkeypatch.setattr(roads, "socket", SimpleNamespace(create_connection=lambda where, timeout: open(os.devnull)))
    engine = SimpleNamespace(write=lambda *asked, **more: None)
    found = roads.nothing_leaves(SimpleNamespace(engine=lambda: engine, sent_bytes=lambda: counted.pop(0),
                                                 run=SimpleNamespace(go_on=lambda: None)))
    assert {one["name"]: one["value"] for one in found.real.metrics} == {"outside_connections": calls}
