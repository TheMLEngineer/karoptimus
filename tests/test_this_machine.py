"""The adapter of this system against this system: real libraries, real tools, a real run. No graphics card is needed.

GitHub runs it on its Windows and macOS machines for every change: pytest -m live
"""

import contextlib
import gzip
import json
import os
import socket
import subprocess
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from tiny_gguf import gguf

from karoptimus.adapters import here
from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.here import logs, network, storage, system
from karoptimus.adapters.shared import clock, models
from karoptimus.adapters.shared.doors import going_out, open_listeners
from karoptimus.karo import egress

pytestmark = pytest.mark.live
MIB = 1024 ** 2


def aligned(size: int):
    import mmap
    return mmap.mmap(-1, size)


# A virtual Linux machine, such as GitHub's, has no files about power. Windows and macOS always answer.
PROFILE = here.NAME != "linux" or Path("/sys/firmware/acpi/platform_profile").exists()
MAINS = here.NAME != "linux" or any(Path("/sys/class/power_supply").glob("*/online"))


# ---- System ----

def test_cores_memory_and_names():
    cores = system.cores()
    assert 1 <= len(cores) <= os.cpu_count() and set(cores.values()) <= {"core", "fast", "small"}
    assert (system.cache_bytes() or 0) >= MIB
    assert 5 < system.own_memory_mib() < 4096
    told = {"name": system.full_name(), "processor": system.processor(), "cores": cores, "boot": system.boot_id(),
            "ghz": system.told_ghz(next(iter(cores))), "saver": system.power_saver(), "versions": system.versions(),
            "modules": system.memory_modules()}
    print(json.dumps(told, default=str, indent=1))
    assert told["name"] and told["processor"] and told["boot"]
    assert told["saver"] in ((True, False) if PROFILE else (None,))
    assert told["versions"]["kernel"] and system.boot_id() == told["boot"]


def test_every_core_can_be_chosen_and_keeps_a_true_clock():
    params = {"n_short": 256, "n_long": 1024}
    for cpu in system.cores():
        thread = threading.Thread(target=system.pin, args=(cpu,))
        thread.start()
        thread.join()
    found = clock.pace(list(system.cores()), tuple(params.values()), 1)
    print(found)
    assert all(0.05 < one.ns_per_step < 20 for one in found.values())


def test_programs_and_children():
    with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as child:
        assert child.pid in system.programs() and child.pid in system.children(os.getpid())
        assert "python" in system.program_name(child.pid).lower()
        child.communicate(b"\n")
    assert system.program_name(2 ** 22 + 1) == "unknown"
    with pytest.raises(OSError):
        system.children(2 ** 22 + 1)
    assert sum(system.memory_by_program().values()) > 0


def test_the_own_memory_grows_with_us():
    before = system.own_memory_mib()
    held = np.ones(100 * MIB, dtype=np.uint8)
    assert 80 < system.own_memory_mib() - before < 200 and held[5]


def test_all_sensors_say_something_or_why_not():
    sensors = here.sensors()
    looks = {source.name: source.ask() for source in sensors.sources()}
    time.sleep(1)
    looks |= {source.name: source.ask() for source in sensors.sources()}
    print({name: (look.values, look.missing) for name, look in looks.items()})
    free, total = sensors.memory_gb()
    assert 0 < free < total and sensors.room().drive_free_gb > 0
    values = {name for look in looks.values() for name in look.values}
    assert {"mem_used_gb", "swap_in_mb_s"} <= values
    print({"mains": sensors.on_mains(), "battery": sensors.battery, "fans": sensors.fans(),
           "wh": sensors.battery_wh() if sensors.battery else None})


# ---- Drive ----

def test_direct_reads_and_writes(tmp_path):
    path, block = tmp_path / "direct.bin", aligned(4 * MIB)
    view = np.frombuffer(block, dtype=np.uint8)
    view[:] = np.random.default_rng(1).integers(0, 256, len(block), np.uint8)
    file = storage.DirectFile(path, new=True)
    for place in range(8):
        view[0] = place
        file.write(block, place * len(block))
    file.flush()

    def one(place: int) -> bool:
        back = aligned(4 * MIB)
        same = file.read(back, place * len(back)) == len(back)
        got = np.frombuffer(back, dtype=np.uint8)
        return bool(same and got[0] == place and (got[1:] == view[1:]).all())
    with ThreadPoolExecutor(4) as pool:
        assert all(pool.map(one, list(range(8)) * 4))
    small = aligned(storage.SMALL)
    assert file.read(small, 5 * storage.SMALL) == storage.SMALL
    assert bytes(small) == view[5 * storage.SMALL:6 * storage.SMALL].tobytes()
    file.close()
    assert not path.exists()        # the name goes with the file, or even before


def test_a_file_that_is_already_there(tmp_path):
    path, size = tmp_path / "old.bin", 8 * MIB
    path.write_bytes(np.random.default_rng(2).bytes(size))
    file, block = storage.DirectFile(path), aligned(MIB)
    assert file.read(block, 3 * MIB) == MIB and bytes(block) == path.read_bytes()[3 * MIB:4 * MIB]
    file.close()
    assert path.exists()


def test_a_spoiled_copy_differs_in_one_bit_and_is_gone_afterwards(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    source = tmp_path / "model.gguf"
    source.write_bytes(np.random.default_rng(3).bytes(3 * MIB))
    with storage.FlippedCopy(source, MIB, 13) as spoiled:
        both = [np.frombuffer(path.read_bytes(), dtype=np.uint8) for path in (source, spoiled)]
        assert np.flatnonzero(both[0] != both[1]).tolist() == [MIB + 1] and both[0][MIB + 1] ^ both[1][MIB + 1] == 32
    assert not [file for file in tmp_path.rglob("*") if file.is_file() and file != source]


def test_the_drive_tells_its_health_or_why_not():
    try:
        record = storage.drive_record()
    except NotChecked as told:
        print(told.reason_code, told.detail)
        assert told.reason_code in ("NO_SENSOR", "PRIVILEGE")
    else:
        print(record)
        assert "health_ok" in record or {"critical_warning", "media_errors", "avail_spare"} <= set(record)
    print("bus", storage.bus())
    if here.NAME == "macos":        # what a virtual drive leaves out can't be read by anybody
        for part in (storage._about("/"), storage._drive()):
            print({name: part.get(name) for name in ("BusProtocol", "SMARTStatus", "VirtualOrPhysical", "WholeDisk",
                                                     "ParentWholeDisk", "SolidState", "Error")}, sorted(part))


# ---- System log ----

def test_the_log_can_be_read_or_says_that_it_cannot():
    for ask in (lambda: logs.new_lines(time.time() - 60), lambda: logs.old_lines(30), lambda: logs.hard_resets(30),
                lambda: logs.lost_cards(time.time() - 60)):
        try:
            found = ask()
        except NotChecked as told:
            print(told.reason_code, told.detail)
            assert told.reason_code == "PRIVILEGE"
        else:
            print(found if not isinstance(found, list) else (len(found), logs.count_errors(found)))
    assert logs.count_errors([logs.PLANTED_NEW])[1] == 1 and sum(logs.count_errors([logs.PLANTED_OLD])) == 1
    print(logs.card_lines())


# ---- Connections ----

def test_a_door_that_we_open_is_seen():
    before = open_listeners(network.sockets(), network.inodes_of(os.getpid()))
    with socket.create_server(("0.0.0.0", 0)), socket.create_server(("127.0.0.1", 0)):
        assert open_listeners(network.sockets(), network.inodes_of(os.getpid())) == before + 1


def test_a_connection_at_home_is_none_to_the_outside():
    before = going_out(network.sockets(), network.inodes_of(os.getpid()))
    with (socket.create_server(("127.0.0.1", 0)) as server, socket.create_connection(server.getsockname()),
          socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp):
        udp.bind(("127.0.0.1", 0))
        assert going_out(network.sockets(), network.inodes_of(os.getpid())) == before


def test_a_planted_connection_is_seen_here_and_in_a_child():
    before = egress.outside_now()
    with egress.planted_connection() as planted:
        assert len(egress.outside_now() - before) == (1 if planted else 0)
    code = ("import socket\ns = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)\ns.connect(('192.0.2.1', 9))\n"
            "print('open', flush=True)\ninput()")
    with subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        assert child.stdout.readline().strip() == b"open"
        assert len(egress.outside_of(child.pid)) == 1 and len(egress.outside_now() - before) == 1
        child.communicate(b"\n")


def test_the_router_and_a_ping():
    with contextlib.suppress(NotChecked):
        router = network.router()
        times = network.ping(router, 5, lambda: None)
        print(len(times), "of 5 answers")
        assert len(times) <= 5 and all(0 < ms < 1100 for ms in times)
    assert len(network.ping("127.0.0.1", 5, lambda: None)) == 5


# ---- A whole run ----

ONLY = ("PWR-01 PWR-04 COOL-03 CPU-01 CPU-02 CPU-03 CPU-04 CPU-05 CPU-06 RAM-01 RAM-02 RAM-03 RAM-04 RAM-05 SSD-01 "
        "SSD-02 SSD-03 SSD-04 SSD-05 NIC-01 NIC-02 NIC-03 NIC-04 SYS-02 SYS-03 SYS-06 MIX-04 COOL-04 COOL-05 COOL-06 "
        "PCIE-01 GPU-01 VRAM-01 SYS-04").split()
MUST_RUN = {"PWR-01", "CPU-01", "CPU-02", "CPU-03", "CPU-04", "CPU-06", "RAM-01", "RAM-02", "RAM-03", "RAM-05",
            "SSD-03", "SSD-04", "SSD-05", "NIC-04"}


def test_a_real_run_without_a_card(tmp_path, monkeypatch):
    from karoptimus.engine import bundle, runner
    from karoptimus.engine.history import History
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    model = tmp_path / "any.gguf"
    model.write_bytes(gguf() + np.random.default_rng(4).bytes(256 * MIB))
    models.folder().mkdir(parents=True, exist_ok=True)
    machine = here.machine()
    machine.shorter = 0.05
    try:
        finished = runner.run(machine, "L2_PART", "Processor", only=ONLY, model=model, say=print,
                              history=History(tmp_path / "history.db"))
    finally:
        machine.close()
    tests = {test["id"]: test for test in finished.replay.report["tests"]}
    for test_id, test in tests.items():
        values = {one["name"]: one["value"] for one in test.get("metrics", [])}
        print(test_id, test["status"], test.get("reason_code", ""), values, test.get("coverage", ""))
    with zipfile.ZipFile(BytesIO(finished.data)) as pack:
        packed = {name: pack.read(name) for name in pack.namelist() if ".jsonl" in name}
    lines = [line for name, data in packed.items() for line in
             (gzip.decompress(data) if name.endswith(".gz") else data).decode().splitlines() if "broke off" in line]
    assert not lines, "\n".join(lines)
    assert set(tests) == set(ONLY) and bundle.replay(finished.data).difference is None
    for test_id, test in tests.items():
        assert test["status"] != "FAIL", test_id
        if test_id == "CPU-05" and len(here.system.cores()) < 3:
            continue        # the median of two cores holds the slow one itself, so no slow core can stand out
        assert test.get("reason_code") not in ("PLANT_MISSED", "WATCHDOG_ABORT"), test_id
        if test["status"] != "NOT_CHECKED":
            assert test["plant"]["caught"], test_id
    if here.NAME == "macos":
        assert tests["CPU-05"]["reason_code"] == "NO_PINNING" and tests["PCIE-01"]["reason_code"] == "NO_LINK"
    if here.NAME == "windows":
        assert tests["COOL-06"]["reason_code"] == "NO_SENSOR"
    if not (PROFILE and MAINS):
        assert tests["PWR-01"]["reason_code"] == "NO_SENSOR"        # and never an OK that nobody measured
    try:
        storage.drive_record()
        guarded = set()
    except NotChecked:      # a drive that tells nothing about its health isn't written to
        guarded = {"SSD-03", "SSD-04"}
        assert all(tests[test_id]["status"] == "NOT_CHECKED" for test_id in guarded)
    silent = {test_id: tests[test_id].get("reason_code") for test_id in MUST_RUN - guarded - (
        set() if PROFILE and MAINS else {"PWR-01"})
              if tests[test_id]["status"] == "NOT_CHECKED"}
    assert not silent, silent

