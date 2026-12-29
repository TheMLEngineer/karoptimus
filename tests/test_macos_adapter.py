"""The macOS adapter without a Mac: what its libraries and tools answer is a table of bytes or a text, and here those
are written by hand. The same code meets a real Mac in test_this_machine.py."""

import json
import os
import plistlib
import struct
import subprocess
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.macos import api, logs, metal, network, sensors, storage
from karoptimus.adapters.macos.probes import heat
from karoptimus.adapters.shared.doors import LISTEN, going_out, open_listeners
from karoptimus.adapters.shared.probes import chat, graphics
from karoptimus.engine.judge import judge_test
from karoptimus.registry.load import installed

TESTS = {test["id"]: test for test in installed()["tests"]}


# ---- Heat, power, memory ----

def test_what_pmset_says():
    plugged = "Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t85%; charging; 0:40 remaining present: true\n"
    assert (sensors.read_mains(plugged), sensors.read_charge(plugged)) == (True, 85.0)
    alone = "Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1)\t7%; discharging\n"
    assert (sensors.read_mains(alone), sensors.read_charge(alone)) == (False, 7.0)
    desktop = "Now drawing from 'AC Power'\n"
    assert (sensors.read_mains(desktop), sensors.read_charge(desktop)) == (True, None)
    assert sensors.read_mains("") is None and sensors.read_charge("") is None


def test_the_limit_of_speed():
    assert sensors.read_speed_limit("CPU_Scheduler_Limit \t= 100\n\tCPU_Speed_Limit \t= 62\n") == 62
    assert sensors.read_speed_limit("Note: No thermal warning level has been recorded\n") is None


@pytest.mark.parametrize(("state", "told", "slow"), [
    (0, "", False), (1, "", False), (2, "", True), (3, "", True), (0, "CPU_Speed_Limit = 80", True),
    (None, "CPU_Speed_Limit = 100", False), (None, "", None)])
def test_from_a_serious_state_on_the_chips_are_held_back(monkeypatch, state, told, slow):
    monkeypatch.setattr(api, "machine_info", lambda *_: state)
    monkeypatch.setattr(api, "text", lambda *_, **__: told)
    found = sensors.Sensors()
    assert found.slowed_down() is slow
    look = found.cpu()
    assert look.values == ({} if slow is None else {"throttle": ["THERMAL"] if slow else []})
    assert look.missing["temp_c"] == "NO_SENSOR" and look.missing["power_w"] == "PRIVILEGE"


def test_a_tool_is_asked_every_two_seconds_at_most(monkeypatch):
    asked, now = [], [0.0]
    monkeypatch.setattr(api, "text", lambda *command, **_: asked.append(command) or "Now drawing from 'AC Power'")
    found = sensors.Sensors(clock=lambda: now[0])
    for tenth in range(40):
        now[0] = tenth / 10
        assert found.on_mains() is True
    assert len(asked) == 2


def test_the_battery_and_the_lid():
    told = plistlib.dumps([{"DesignCapacity": 6000, "AppleRawMaxCapacity": 5100, "Voltage": 12000, "Serial": "x"}])
    assert sensors.read_battery(told) == (61.2, 72.0)
    for silent in (b"", b"no list", plistlib.dumps([]), plistlib.dumps([{"DesignCapacity": 6000}])):
        assert sensors.read_battery(silent) is None
    assert sensors.read_lid('  "AppleClamshellState" = Yes') is True
    assert sensors.read_lid('  "AppleClamshellState" = No') is False and sensors.read_lid("") is None


def test_the_counters_of_the_memory():
    told = struct.pack("<4I9Q2I4Q4IQ", 1000, 5000, 2000, 700, *range(9), 1, 2, 11, 12, 4321, 14, 5, 6, 7, 8, 9)
    assert len(told) == 38 * 4
    assert sensors.read_memory(told, 16384) == (3000 * 16384 / 1e9, 4321)


def cool(monkeypatch, looks: list[dict], test_id: str):
    way = {"COOL-02": heat.levels_off, "COOL-03": heat.brakes_of_this_run}[test_id]
    seen = SimpleNamespace(late={"cpu": looks}, load_s=900, once=lambda plant, real: SimpleNamespace(
        plant=plant, real=real))
    monkeypatch.setattr(heat, "heat_run", lambda _: seen)
    bench = SimpleNamespace(started=0, run=SimpleNamespace(sidecar=SimpleNamespace(since=lambda *_: looks)))
    found = way(bench)
    lines = {phase: {"phase": phase, "metrics": result.metrics, **result.fields()} | {
        "mode": "RUN:LIMITED", "limited": "words only"} for phase, result in (("plant", found.plant),
                                                                              ("real", found.real))}
    return judge_test(TESTS[test_id], 0, lines["plant"], lines["real"], False)


@pytest.mark.parametrize("test_id", ["COOL-02", "COOL-03"])
def test_heat_in_words_has_marks_of_its_own(monkeypatch, test_id):
    """Board, December 26, 2026: never slowed down is an OK with less evidence. Silence stays silence."""
    assert cool(monkeypatch, [{"throttle": []}] * 5, test_id) == ("OK", None)
    assert cool(monkeypatch, [{"throttle": []}, {"throttle": ["THERMAL"]}], test_id) == ("NOTE", None)
    with pytest.raises(NotChecked):
        cool(monkeypatch, [{}], test_id)


# ---- Graphics ----

def test_what_the_graphics_chip_tells():
    told = plistlib.dumps([{"model": "Apple M4", "PerformanceStatistics": {
        "Device Utilization %": 37, "In use system memory": 2_500_000_000, "name": "x"}}])
    assert metal.read_statistics(told) == {"Device Utilization %": 37, "In use system memory": 2_500_000_000}
    assert metal.read_statistics(b"") == metal.read_statistics(b"<broken") == {}


def test_a_mac_without_a_chip_for_us_is_never_asked(monkeypatch):
    """Metal gives nil in a session without a screen. A question to nil would end the whole program."""
    monkeypatch.setattr(api, "function", lambda *_: lambda *_: None)
    assert metal.find_device() is None and sensors.find_card() is None
    monkeypatch.undo()
    assert api.send(0, "name") is None and api.send(None, "name") is None


def test_the_smaller_of_two_limits_counts(monkeypatch):
    card = metal.MacCard(1, lambda: (10.0, 34.4))
    monkeypatch.setattr(api, "send", lambda *_: 22_900_000_000)
    monkeypatch.setattr(api, "number", lambda name: 0)
    monkeypatch.setattr(metal, "_statistics", lambda: {"In use system memory": 2_900_000_000})
    assert card.memory_gb() == (10.0, 22.9)     # other programs hold the rest
    card._available = lambda: (30.0, 34.4)
    assert card.memory_gb() == (20.0, 22.9)
    monkeypatch.setattr(api, "number", lambda name: 28_000 if name == "iogpu.wired_limit_mb" else None)
    assert card.limit_gb() == pytest.approx(29.36, abs=0.01)      # the owner's own setting goes first
    card._available = lambda: None
    assert card.memory_gb() is None


@pytest.mark.parametrize(("shares", "wrong", "status"), [(True, 0, "OK"), (True, 1, "NOTE"), (False, 0, "NOTE")])
def test_room_in_a_memory_that_everybody_shares(monkeypatch, shares, wrong, status):
    """Seen on a real macOS machine: 1.3 GB were really filled, and the free memory fell by 0.8 GB only."""
    class Cells:
        def __init__(self, _, size):
            self.gb = size

        def fill(self, *_):
            free[0] -= 0.8

        def wrong_bits(self, *_):
            return wrong

        def close(self):
            pass
    free = [3.3]
    monkeypatch.setattr(graphics, "Cells", Cells)
    monkeypatch.setattr(graphics, "needed_gb", lambda _: 1.2)
    card = SimpleNamespace(shares_memory=shares, memory_gb=lambda: (free[0], 5.0), programs=dict)
    found = graphics.room_for_the_model(SimpleNamespace(
        gpu=card, pid=1, header=lambda: None, card=lambda: None, called=str,
        run=SimpleNamespace(go_on=None)))
    plant, real = ({"metrics": one.metrics, **one.fields()} for one in (found.plant, found.real))
    assert judge_test(TESTS["VRAM-01"], 0, plant, real, False)[0] == status


def test_only_the_chips_own_counter_tells_its_share():
    card = SimpleNamespace(shares_memory=True, look=lambda: ({"mem_used_gb": 1.5}, {}))
    assert chat.held_gb(card) == 1.5
    card.look = lambda: ({}, {"mem_used_gb": "NO_SENSOR"})
    assert chat.held_gb(card) is None
    assert chat.held_gb(SimpleNamespace(shares_memory=False, memory_gb=lambda: (12.0, 17.0))) == 5.0


# ---- Drive ----

def test_the_way_to_the_drive_and_its_word():
    assert storage.read_bus({"BusProtocol": "Apple Fabric"}) == "nvme" and storage.read_bus({}) == "unknown"
    assert storage.read_bus({"BusProtocol": "USB"}) == "usb"
    assert storage.read_smart_status({"SMARTStatus": "Verified"}) is True
    assert storage.read_smart_status({"SMARTStatus": "Failing"}) is False
    assert storage.read_smart_status({"SMARTStatus": "Not Supported"}) is None


def test_smartctl_tells_more_if_somebody_has_it(monkeypatch):
    page = {"critical_warning": 0, "media_errors": 3, "available_spare": 100, "available_spare_threshold": 5,
            "percentage_used": 2, "temperature": 30}
    told = json.dumps({"serial_number": "secret", "nvme_smart_health_information_log": page})
    record = storage.read_smartctl(told)
    assert record["media_errors"] == 3 and record["spare_thresh"] == 5 and "secret" not in str(record)
    for silent in ("", "no json", "{}", told.replace("media_errors", "x")):
        assert storage.read_smartctl(silent) is None
    monkeypatch.setattr(storage, "_drive", lambda: {"SMARTStatus": "Verified", "DeviceIdentifier": "disk0"})
    monkeypatch.setattr(storage.shutil, "which", lambda _: "/opt/homebrew/bin/smartctl")
    monkeypatch.setattr(api, "text", lambda *_, **__: "")       # it's here, but it may not read
    assert storage.drive_record() == {"health_ok": True, "source": "what macOS says about the drive"}
    monkeypatch.setattr(storage, "_drive", dict)
    with pytest.raises(NotChecked):
        storage.drive_record()


# ---- Connections ----

def socket_info(kind: int, local: bytes, far: bytes, state: int = 4, v6: bool = False) -> bytes:
    def padded(address: bytes) -> bytes:
        return bytes(16 - len(address)) + address
    addresses = struct.pack("<iiQIIBB2xI", 443, 50000, 1, 0, 0, 2 if v6 else 1, 64, 0) + padded(far) + padded(local)
    return (bytes(network.HEAD - 8) + struct.pack("<iI", kind, 0) + addresses + bytes(16)
            + struct.pack("<i", state) + bytes(200))


def test_sockets_as_the_kernel_describes_them():
    here, there, home = bytes([192, 168, 0, 5]), bytes([93, 184, 216, 34]), bytes([127, 0, 0, 1])
    rows = [network.read_socket(told, 9, number) for number, told in enumerate((
        socket_info(network.TCP, here, there), socket_info(network.TCP, bytes(4), bytes(4), network.LISTENS),
        socket_info(network.TCP, home, home), socket_info(network.INTERNET, here, there),
        socket_info(network.INTERNET, bytes(4), bytes(4)), socket_info(3, here, there),
        socket_info(network.TCP, bytes(15) + b"\1", bytes(15) + b"\1", v6=True),
        socket_info(network.TCP, b"\x20\1" + bytes(14), b"\x20\1" + bytes(13) + b"\7", v6=True)))]
    assert rows[5] is None      # a socket between two programs of this machine
    rows = [row for row in rows if row]
    keys = {row["inode"] for row in rows}
    assert (rows[0]["local"], rows[0]["far"]) == ("192.168.0.5", "93.184.216.34") and len(keys) == 7
    assert [row["state"] == LISTEN for row in rows] == [False, True, *[False] * 5]
    assert open_listeners(rows, keys) == 1
    assert going_out(rows, keys) == {rows[place]["inode"] for place in (0, 3, 6)}


def test_the_router():
    assert network.read_router("   route to: default\n    gateway: 192.168.64.1\n  interface: en0\n") == "192.168.64.1"
    assert network.read_router("route: writing to routing socket: not in table") is None


# ---- Logs ----

def test_lines_of_the_log():
    told = "\n".join(json.dumps(entry) for entry in (
        {"eventMessage": "disk0s2: I/O error."}, {"eventMessage": "ECC: corrected error at 5"}, {"count": 2},
        {"eventMessage": "IOGPU: GPU Restart"}, {"eventMessage": "nothing special"})) + "\nnoise"
    lines = logs.read_lines(told)
    assert len(lines) == 4 and logs.count_errors(lines) == (1, 2)
    assert logs.count_errors([logs.PLANTED_NEW]) == logs.count_errors([logs.PLANTED_OLD]) == (0, 1)


def test_a_log_that_nobody_may_read_is_no_clean_log(monkeypatch):
    monkeypatch.setattr(api, "tool", lambda *words, **_: subprocess.CompletedProcess(words, 64, b"", b"Must be admin"))
    with pytest.raises(NotChecked) as told:
        logs.new_lines(0)
    assert told.value.reason_code == "PRIVILEGE"


def test_reports_about_crashes(monkeypatch, tmp_path):
    for name in ("panic-full-2026-12-01.panic", "gpuEvent-app-2026-12-01.ips", "Safari-2026-12-01.ips"):
        (tmp_path / name).write_text("x")
    monkeypatch.setattr(logs, "REPORTS", (tmp_path, tmp_path / "missing"))
    monkeypatch.setattr(api, "text", lambda *_, **__: "")
    assert logs.hard_resets(30) == (1, 0) and logs.count_errors(logs.old_lines(30)) == (0, 1)

    class Closed:
        def iterdir(self):
            raise PermissionError
    monkeypatch.setattr(logs, "REPORTS", (tmp_path, Closed()))
    with pytest.raises(NotChecked) as told:
        logs.old_lines(30)
    assert told.value.reason_code == "PRIVILEGE"


# Shaped like the reports of an Apple Silicon Mac: one line that names the kind, then the details.
PANIC_HEAD = {"bug_type": "210", "timestamp": "2026-12-20 03:14:15.00 +0100", "os_version": "macOS 26.2 (25C56)",
              "roots_installed": 0, "incident_id": "11111111-2222-3333-4444-555555555555"}
PANIC = {"build": "macOS 26.2 (25C56)", "product": "Mac16,1", "socId": "8132", "kernel": "Darwin Kernel Version 25.2.0",
         "incident": "11111111-2222-3333-4444-555555555555", "crashReporterKey": "none", "date": "2026-12-20 03:14:15",
         "panicString": "panic(cpu 4 caller 0xfffffe0021a3c1f8): \"DCP PANIC - AXI bus error\" @AppleDCP.cpp:812\n"
                        "Debugger message: panic\nMemory ID: 0x6\nOS release type: User\n",
         "panicFlags": "0x802", "otherString": "\n** Stackshot Succeeded ** Bytes Traced 512 **\n"}
APP_HEAD = {"app_name": "Notes", "bug_type": "309", "timestamp": "2026-12-20 09:00:00.00 +0100",
            "incident_id": "99999999-2222-3333-4444-555555555555"}
APP = {"procName": "Notes", "exception": {"type": "EXC_CRASH", "signal": "SIGABRT"},
       "asi": {"libsystem_c.dylib": ['the text \'"panicString": "x"\' stands in a note']}}


def ips(head: dict, body: dict | None) -> str:
    return json.dumps(head) + "\n" + (json.dumps(body, indent=2) if body is not None else "")


def test_a_crash_of_the_kernel_in_a_new_report(monkeypatch, tmp_path):
    folder = tmp_path / "reports"
    folder.mkdir()
    monkeypatch.setattr(logs, "REPORTS", (folder,))
    monkeypatch.setattr(api, "text", lambda *_, **__: "")

    def write(name: str, text: str, days_ago: float = 1) -> None:
        (folder / name).write_text(text, encoding="utf-8")
        os.utime(folder / name, (time.time() - days_ago * 86400,) * 2)
    write("Notes-2026-12-20-090000.ips", ips(APP_HEAD, APP))
    write("analytics.ips", "no JSON at all \x00")
    write("list.ips", "[1, 2]\n[" + "[" * 5000)
    assert logs.hard_resets(30) == (0, 0)
    write("Kernel-2026-12-20-031415.ips", ips(PANIC_HEAD, PANIC))                   # a name that says little
    assert logs.hard_resets(30) == (1, 0)
    write("panic-full-2026-12-20-031415.0002.ips", ips(PANIC_HEAD, PANIC))          # the same crash once more
    assert logs.hard_resets(30) == (1, 0)
    write("panic-full-2026-12-21.ips", ips(PANIC_HEAD | {"incident_id": "2"}, PANIC)[:400])    # cut off in the middle
    assert logs.hard_resets(30) == (2, 0)
    write("old.ips", ips(PANIC_HEAD | {"incident_id": "3"}, PANIC), days_ago=31)
    assert logs.hard_resets(30) == (2, 0)
    write("one-part.ips", json.dumps({"incident": "4", "panicString": "panic(cpu 0 caller 0x1): x"}))
    write("empty.ips", ips(APP_HEAD | {"incident_id": "5"}, {"panicString": ""}))
    assert logs.hard_resets(30) == (3, 0)


def test_a_report_that_nobody_may_open_is_no_clean_report(monkeypatch, tmp_path):
    def closed(*_, **__):
        raise PermissionError
    (tmp_path / "Kernel-2026-12-20.ips").write_text(ips(PANIC_HEAD, PANIC), encoding="utf-8")
    monkeypatch.setattr(logs, "REPORTS", (tmp_path,))
    monkeypatch.setattr(api, "text", lambda *_, **__: "")
    monkeypatch.setattr(logs, "open", closed, raising=False)
    with pytest.raises(NotChecked) as told:
        logs.hard_resets(30)
    assert told.value.reason_code == "PRIVILEGE"
    (tmp_path / "panic-full-2026-12-20.ips").write_text("x")        # its name says enough
    assert logs.hard_resets(30) == (1, 0)


def test_starts_without_a_year():
    told = ("reboot time                                Fri Dec 26 08:00\n"
            "reboot time                                Tue Dec  2 08:00\n"
            "reboot time                                Mon Jan  5 08:00\n\nwtmp begins Mon Jan  5 08:00\n")
    assert logs.count_starts(told, 30, datetime(2026, 12, 26, 12)) == 2
    assert logs.count_starts(told, 30, datetime(2027, 1, 6, 12)) == 2     # December was last year by then
