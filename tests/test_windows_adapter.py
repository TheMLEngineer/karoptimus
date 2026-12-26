"""The Windows adapter without Windows: what its libraries and tools answer is a table of bytes or a text, and here
those are written by hand. The same code meets a real Windows in test_this_machine.py."""

import json
import struct
import subprocess

import pytest

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.shared.doors import LISTEN, going_out, open_listeners
from karoptimus.adapters.windows import api, events, gpu, network, sensors, storage, system
from karoptimus.engine.judge import judge_test
from karoptimus.registry.load import installed

TESTS = {test["id"]: test for test in installed()["tests"]}


# ---- Cores ----

def core(speed: int, mask: int, group: int = 0) -> bytes:
    piece = struct.pack("<BB20xH", 1, speed, 1) + struct.pack("<QH6x", mask, group)
    return struct.pack("<II", system.CORES, len(piece) + 8) + piece


def cache(level: int, size: int) -> bytes:
    piece = struct.pack("<BBHII", level, 8, 64, size, 0) + bytes(20) + struct.pack("<QH6x", 1, 0)
    return struct.pack("<II", system.CACHES, len(piece) + 8) + piece


def test_a_processor_with_two_kinds_of_cores():
    table = core(1, 0b11) + core(1, 0b1100) + core(0, 0b10000) + core(0, 0b100000)
    assert system.read_cores(table) == {0: "fast", 2: "fast", 4: "small", 5: "small"}
    assert system.read_cores(table, allowed=0b111000) == {3: "fast", 4: "small", 5: "small"}


def test_one_kind_of_core_and_a_second_group():
    assert system.read_cores(core(0, 0b11) + core(0, 0b11, group=1)) == {0: "core", 64: "core"}


def test_the_largest_cache_and_a_table_that_ends_too_early():
    table = cache(1, 32768) + core(0, 1) + cache(3, 36 * 1024 ** 2)
    assert system.read_cache(table) == 36 * 1024 ** 2
    assert system.read_cache(b"") is None and system.read_cores(table[:5]) == {}
    assert system.read_cores(struct.pack("<II", 0, 0) + bytes(40)) == {}        # a length of 0 must not hang


# ---- Power ----

@pytest.mark.parametrize(("plan", "mode", "saver", "told"), [
    ("Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced)", None, 0, False),
    ("Power Scheme GUID: a1841308-3541-4fab-bc81-f71556f20b4a  (Power saver)", None, 0, True),
    ("Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e", "961cc777-2547-4f9d-8174-7d86181b8a7a", 0, True),
    ("Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e", None, 1, True),
    ("", None, 0, None),
])
def test_each_of_the_three_ways_to_save_power(plan, mode, saver, told):
    assert system.saves_power(plan, mode, saver) is told


def test_the_battery_report():
    one = ("<Battery><Id>x</Id><DesignCapacity>90000</DesignCapacity><FullChargeCapacity>81000</FullChargeCapacity>"
           "</Battery>")
    history = "<FullChargeCapacity>1</FullChargeCapacity>"
    assert sensors.read_battery_report(f"<r><Batteries>{one}</Batteries>{history}</r>") == (81.0, 90.0)
    assert sensors.read_battery_report(f"<r>{one}{one}</r>") == (162.0, 180.0)
    assert sensors.read_battery_report("<r></r>") is None


def test_pages_of_ordinary_files_are_no_swapping():
    assert sensors.held_back([100.0], []) == [] and sensors.held_back([100.0], [100.0, 0.0]) == []
    assert sensors.held_back([62.0], []) == ["OTHER"] and sensors.held_back([62.0], [100.0, 80.0]) == ["THERMAL"]
    assert sensors.held_back([], []) is None and sensors.held_back([0.0], [0.0]) is None      # not kept here
    assert sensors.came_back(5000, 12.0, None) == 0.0       # the first look
    assert sensors.came_back(5000, 12.0, 12.0) == 0.0       # a program reads a large file through the memory
    assert sensors.came_back(5000, 12.5, 12.0) == 20.48     # the page file is growing


# ---- Drive ----

def health_page(warning: int = 0, spare: int = 100, used: int = 3, media: int = 0, kelvin: int = 310) -> bytes:
    page = bytearray(512)
    struct.pack_into("<BHBBB", page, 0, warning, kelvin, spare, 10, used)
    page[160:176] = media.to_bytes(16, "little")
    return struct.pack("<2I10I", 48, 48, 3, 2, 2, 0, 40, 512, 0, 0, 0, 0) + bytes(page)


def test_the_health_page_of_an_nvme_drive():
    assert storage.read_health_page(health_page(warning=0b101, media=7)) == {
        "critical_warning": 2, "avail_spare": 100, "spare_thresh": 10, "percent_used": 3, "media_errors": 7,
        "source": "the drive's own record, read through the NVMe driver of Windows"}
    assert storage.read_health_page(health_page(kelvin=0)) is None      # an empty page is no healthy drive
    assert storage.read_health_page(health_page()[:300]) is None and storage.read_health_page(b"") is None


def test_the_heat_of_a_drive():
    told = struct.pack("<IIhhH2x8x", 40, 40, 85, 82, 1) + struct.pack("<Hhhh8x", 0, 44, 82, 0)
    assert storage.read_heat(told) == (44.0, 85.0)
    assert storage.read_heat(told[:20]) is None
    assert storage.read_heat(struct.pack("<IIhhH2x8x", 40, 40, 0, 0, 1) + struct.pack("<Hhhh8x", 0, 44, 0, 0)) == (
        44.0, None)


@pytest.mark.parametrize(("number", "name"), [(17, "nvme"), (11, "sata"), (7, "usb"), (99, "unknown")])
def test_the_way_to_the_drive(number, name):
    assert storage.read_bus(bytes(28) + struct.pack("<I", number) + bytes(8)) == name


def test_the_word_of_windows_about_a_drive():
    two = json.dumps([{"DeviceId": "0", "HealthStatus": 0}, {"DeviceId": "1", "HealthStatus": 2}])
    assert storage.read_health_status(two, 0) is True and storage.read_health_status(two, 1) is False
    assert storage.read_health_status('{"DeviceId": "0", "HealthStatus": 1}', 0) is False       # one drive, no list
    for silent in (None, "", "no json", two.replace("2", "5"), "[]"):
        assert storage.read_health_status(silent, 1) is None


@pytest.fixture
def drive(monkeypatch):
    """A drive that answers as told. An exception is an answer too."""
    def set_up(page, word=None):
        def ask(what, *_):
            if isinstance(page, Exception):
                raise page
            return page
        monkeypatch.setattr(storage, "_drive_number", lambda: 0)
        monkeypatch.setattr(storage, "_ask_drive", ask)
        monkeypatch.setattr(api, "powershell", lambda script: word)
    return set_up


def judged(record: dict) -> str:
    from karoptimus.adapters.shared.probes.readings import health
    found = health(record)
    line = {"phase": "real", "metrics": found.metrics, **found.fields()}
    bad = health(record | ({"health_ok": False} if "health_ok" in record else {"critical_warning": 1}))
    return judge_test(TESTS["SSD-01"], 0, {"phase": "plant", "metrics": bad.metrics, **bad.fields()}, line, False)[0]


def test_the_full_record_is_judged_in_full(drive):
    drive(health_page())
    assert judged(storage.drive_record()) == "OK"
    drive(health_page(media=1))
    assert judged(storage.drive_record()) == "FAIL"
    drive(health_page(used=85))
    assert judged(storage.drive_record()) == "NOTE"


@pytest.mark.parametrize("refused", [PermissionError(13, "access denied"), OSError(None, "not supported", None, 50),
                                     b""])
def test_a_drive_that_says_nothing_leaves_the_word_of_windows(drive, refused):
    drive(refused, '{"DeviceId": "0", "HealthStatus": 0}')
    assert storage.drive_record() == {"health_ok": True, "source": "what Windows says about the drive"}
    assert judged(storage.drive_record()) == "OK"
    drive(refused, '{"DeviceId": "0", "HealthStatus": 2}')
    assert judged(storage.drive_record()) == "FAIL"
    drive(refused, None)
    with pytest.raises(NotChecked) as told:
        storage.drive_record()
    assert told.value.reason_code == "NO_SENSOR"


# ---- System log ----

def event(provider: str, number: int, level: int = 3, **data: str) -> str:
    more = "".join(f"<Data Name='{name}'>{value}</Data>" for name, value in data.items())
    return (f"<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System><Provider Name='{provider}'"
            f" Guid='{{x}}'/><EventID Qualifiers='0'>{number}</EventID><Level>{level}</Level></System>"
            f"<EventData>{more}</EventData></Event>")


@pytest.fixture
def log(monkeypatch):
    asked = []

    def set_up(*lines: str, code: int = 0, wide: bool = True):
        text = "<Events>" + "".join(lines) + "</Events>"
        data = ("\ufeff" + text).encode("utf-16-le") if wide else text.encode()

        def tool(*words, **_):
            asked.append(words)
            return subprocess.CompletedProcess(words, code, b"" if code else data, b"")
        monkeypatch.setattr(api, "tool", tool)
        return asked
    return set_up


@pytest.mark.parametrize(("told", "counts"), [
    (event(events.WHEA, 17), (1, 0)), (event(events.WHEA, 19), (1, 0)), (event(events.WHEA, 18, 2), (0, 1)),
    (event(events.WHEA, 1, 2), (0, 1)), (event(events.WHEA, 1, 3), (1, 0)), (event(events.WHEA, 5, 4), (0, 0)),
    (event("Display", 4101), (0, 1)), (event("nvlddmkm", 14, 2), (1, 0)), (event("nvlddmkm", 1, 4), (0, 0)),
    (event("disk", 7, 2), (0, 1)), (event("disk", 153), (1, 0)), (event("stornvme", 11, 2), (0, 1)),
    (event("stornvme", 129), (1, 0)), (event("Ntfs", 55, 2), (0, 1)), (event("Ntfs", 98, 4), (0, 0)),
])
@pytest.mark.parametrize("wide", [True, False])
def test_every_kind_of_event(log, told, counts, wide):
    log(told, wide=wide)
    assert events.count_errors(events.old_lines(30)) == counts


def test_a_link_error_counts_once_and_as_one_of_the_link(log):
    log(event(events.WHEA, 17, ErrorSource="4"), event(events.WHEA, 18, 2, ErrorSource="3"),
        event(events.WHEA, 1, 2, ErrorSource="4"))
    assert events.count_errors(events.new_lines(0)) == (0, 1)
    assert events.link_errors(0) == {"aer_correctable": 1, "aer_uncorrectable": 1}


@pytest.mark.parametrize("ask", [lambda: events.new_lines(0), lambda: events.old_lines(30),
                                 lambda: events.link_errors(0), lambda: events.lost_cards(0),
                                 lambda: events.hard_resets(30)])
def test_a_log_that_nobody_may_read_is_no_clean_log(log, ask):
    log(code=api.ACCESS_DENIED)
    with pytest.raises(NotChecked) as told:
        ask()
    assert told.value.reason_code == "PRIVILEGE"


def test_an_empty_log_is_clean_and_a_broken_one_is_not(log, monkeypatch):
    log()
    assert events.new_lines(0) == [] and events.hard_resets(30) == (0, 0)
    log("<Event><broken")
    with pytest.raises(NotChecked) as told:
        events.new_lines(0)
    assert told.value.reason_code == "NO_SENSOR"


def test_drivers_may_write_characters_that_xml_forbids(log):
    log(event("disk", 7, 2, text="\x01\x0b"))
    assert events.count_errors(events.new_lines(0)) == (0, 1)


def test_the_question_names_the_time_and_the_sources(log):
    asked = log()
    events.new_lines(1_766_700_000)
    words = " ".join(asked[0])
    assert "@SystemTime>='2025-12-25T22:00:00.000Z'" in words and "WHEA-Logger" in words and "qe System" in words
    assert "rd:" not in words and " cl " not in words       # only reads


def test_hard_resets_and_starts(log):
    log(event(events.POWER, 41, 1), event(events.STARTS, 12, 4), event(events.STARTS, 12, 4))
    assert events.hard_resets(30) == (1, 2)


def test_a_card_that_hung(log, monkeypatch, tmp_path):
    log(event("Display", 4101), event("disk", 7, 2))
    monkeypatch.setattr(events, "REPORTS", tmp_path / "missing")
    assert events.lost_cards(0) == 1
    for name in ("a.dmp", "b.dmp"):
        (tmp_path / name).write_bytes(b"")
    monkeypatch.setattr(events, "REPORTS", tmp_path)
    assert events.lost_cards(0) == 2 and events.lost_cards(4e9) == 1        # the log here ignores the time

    class Closed:
        def iterdir(self):
            raise PermissionError
    monkeypatch.setattr(events, "REPORTS", Closed())
    assert events.lost_cards(0) == 1 and "can't read" in events.card_lines()


def test_the_planted_events_are_caught():
    assert events.count_errors([events.PLANTED_NEW]) == (0, 1)
    assert events.count_errors([events.PLANTED_OLD]) == (1, 0)


# ---- Card ----

def test_the_memory_of_each_program_on_the_card():
    assert gpu.memory_by_pid({"pid_12_luid_0x0_0xA_phys_0": 1.5e9, "pid_12_luid_0x0_0xB_phys_0": 0.5e9,
                              "pid_7_luid_0x0_0xA_phys_0": 0.0, "_Total": 9e9}) == {12: 2.0}


def test_a_card_of_another_maker_tells_what_is_missing(monkeypatch):
    class Memory:
        def read(self):
            return {"card": {"luid_a": 3e9}, "programs": {"pid_5_x": 1e9},
                    "busy": {"pid_5_luid_a_engtype_3D": 40.0, "pid_6_luid_a_engtype_3D": 25.0, "x_VideoDecode": 9.0}}
    monkeypatch.setattr(gpu, "_Memory", Memory)
    card = gpu.OtherCard("AMD Radeon RX 7900 XTX", 25.75, "32.0.1")
    values, missing = card.look()
    assert values == {"util_pct": 65, "mem_used_gb": 3.0}
    assert missing["temp_c"] == missing["power_w"] == missing["throttle"] == "NO_SENSOR"
    assert card.memory_gb() == (22.75, 25.75) and card.programs() == {5: 1.0} and card.replays() is None
    look = sensors.card_source(card).ask()
    assert look.readings[0].temp_c is None and look.missing["aer_correctable"] == "NO_SENSOR"


# ---- Connections ----

def test_all_four_tables():
    v4, far4, home4 = bytes([192, 168, 0, 5]), bytes([93, 184, 216, 34]), bytes([127, 0, 0, 1])
    home6, far6 = bytes(15) + b"\1", bytes([0x20, 1]) + bytes(14)
    tcp4 = struct.pack("<I", 3) + b"".join(struct.pack("<I4sI4sII", *row) for row in (
        (2, bytes(4), 80, bytes(4), 0, 10), (5, v4, 1, far4, 443, 10), (5, home4, 2, home4, 3, 10)))
    tcp6 = struct.pack("<I", 2) + b"".join(struct.pack("<16sII16sIIII", *row) for row in (
        (home6, 0, 1, home6, 0, 2, 5, 11), (far6, 0, 1, far6, 0, 443, 5, 11)))
    udp4 = struct.pack("<I", 2) + struct.pack("<4sII", home4, 1, 12) + struct.pack("<4sII", bytes(4), 2, 12)
    udp6 = struct.pack("<I", 1) + struct.pack("<16sIII", bytes(16), 0, 5, 12)
    rows = [*network.read_table(tcp4 + bytes(90), network.V4, True), *network.read_table(tcp6, network.V6, True),
            *network.read_table(udp4, network.V4, False), *network.read_table(udp6, network.V6, False)]
    assert [row["pid"] for row in rows] == [10, 10, 10, 11, 11, 12, 12, 12]
    assert [row["state"] == LISTEN for row in rows] == [True, *[False] * 7]
    keys = {row["inode"] for row in rows}
    assert len(keys) == 8 and open_listeners(rows, keys) == 1
    outside = going_out(rows, keys)
    assert outside == {rows[place]["inode"] for place in (1, 4, 6, 7)}      # a UDP socket for all counts as outside


def test_the_best_way_out():
    def way(target: bytes, stop: bytes, metric: int) -> bytes:
        return struct.pack("<4s4sI4s10I", target, bytes(4) if target == bytes(4) else b"\xff\xff\xff\0", 0, stop,
                           3, 4, 3, 0, 0, metric, 0, 0, 0, 0)
    near, far = bytes([192, 168, 0, 1]), bytes([10, 0, 0, 1])
    table = struct.pack("<I", 3) + way(bytes(4), far, 50) + way(bytes(4), near, 25) + way(bytes([10, 0, 0, 0]), far, 1)
    assert network.read_router(table) == "192.168.0.1"
    assert network.read_router(struct.pack("<I", 0)) is None


# ---- Names ----

def test_windows_11_calls_itself_10():
    assert system.windows_name("Windows 10 Pro", 26100) == "Windows 11 Pro"
    assert system.windows_name("Windows 10 Pro", 19045) == "Windows 10 Pro"
    assert system.windows_name("Windows Server 2025 Datacenter", 26100) == "Windows Server 2025 Datacenter"


def test_no_driver_and_no_administrator():
    """The promise of this adapter, read from its own source."""
    from pathlib import Path
    source = "\n".join(file.read_text(encoding="utf-8") for file in Path(system.__file__).parent.rglob("*.py")).lower()
    for word in ("winring0.sys", "runas", "createservice", "ntloaddriver", "sc.exe", "set-itemproperty", "setvalueex"):
        assert word not in source
    assert "winring0" in source     # it says that it isn't used
