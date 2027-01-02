"""The arithmetic behind the other 56 Linux tests, with made-up readings. No hardware is needed."""

import ipaddress
import struct
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from karoptimus import sysprobe
from karoptimus.adapters.base import Stopped
from karoptimus.adapters.linux import logs, network
from karoptimus.adapters.linux.bench import Linux
from karoptimus.adapters.shared import clock
from karoptimus.adapters.shared.bench import MODULES, PROBES
from karoptimus.engine.history import History
from karoptimus.registry.load import ids_for_level, installed

for module in MODULES:
    __import__(f"karoptimus.adapters.shared.probes.{module}")
from karoptimus.adapters.shared.probes import (  # noqa: E402
    chat,
    circuits,
    drive,
    host,
    past,
    together,
    training,
)


def test_all_71_tests_have_a_function():
    assert set(PROBES) == {test["id"] for test in installed()["tests"]}
    assert len(PROBES) == 71


def test_hot_tests_come_late_and_the_look_back_last():
    ordered = Linux.order(None, ids_for_level(installed(), "L3_SOAK"))
    assert ordered[:3] == ["PWR-01", "SSD-01", "VRAM-01"] and ordered[-2:] == ["COOL-03", "SYS-03"]
    assert ordered.index("SSD-03") < ordered.index("COOL-01") < ordered.index("MIX-01")


# ---- Main memory ----

def test_a_field_of_memory_shows_one_flipped_bit_and_nothing_else():
    with host.Field(0.07) as field:
        for invert in (False, True):
            field.fill(3, invert, lambda: None)
            assert field.wrong_bits(3, invert, lambda: None) == 0
        field.flip()
        assert field.wrong_bits(3, True, lambda: None) == 1
        assert field.wrong_bits(4, True, lambda: None) > 1000       # another seed is another pattern


def test_known_sums_notice_one_bit():
    sums = host.KnownSums()
    assert sums.answer() == sums.known != sums.answer(flip=True)


# ---- The card ----

def test_ulp_errors():
    exact = np.array([1.0, 1.0, 2.0, 1e-42])
    got = np.array([1.0, 1.0 + 2 ** -23, 2.0 - 2 ** -22, 0.0], dtype=np.float32)
    assert circuits.ulp_error(got, exact, np.float32).tolist() == [0.0, 1.0, 1.0, 0.0]
    assert np.isnan(circuits.ulp_error(np.array([np.nan], dtype=np.float32), np.array([1.0]), np.float32)[0])


def test_an_answer_that_never_comes_is_noticed():
    import threading
    never = threading.Event()
    assert circuits.answers_in_time(lambda: None, 5)
    assert not circuits.answers_in_time(lambda: never.wait(5), 0.05)
    never.set()


@pytest.mark.parametrize("growths, fine", [([3.0, 3.1], True), ([3.0, 1.51], True), ([3.0, 1.5], False),
                                           ([3.0, float("nan")], False)])
def test_a_chain_whose_time_does_not_grow_is_no_clock(growths, fine):
    if fine:
        clock.check_growth(growths)
    else:
        with pytest.raises(clock.NoChain):
            clock.check_growth(growths)


def test_the_chain_needs_every_step():
    """The last sum holds all steps, so none of them can be left out."""
    ones, sums = np.ones(1024), np.empty(1024)
    np.add.accumulate(ones, out=sums)
    assert sums[-1] == 1024 and ones.nbytes + sums.nbytes == 16 * 1024


# ---- Drive and network ----

@pytest.mark.parametrize("allowed, record", [(False, {}), (True, {"critical_warning": 1, "media_errors": 0})])
def test_a_damaged_drive_gets_no_scratch_file(monkeypatch, allowed, record):
    monkeypatch.setattr(drive.storage, "drive_record", lambda: record)
    bench = SimpleNamespace(run=SimpleNamespace(writes_allowed=allowed, seen={}))
    with pytest.raises(drive.NotChecked) as told, drive.scratch_file(bench, 0.1):
        pass
    assert told.value.reason_code == "WEAR"


def test_listeners_and_addresses(tmp_path):
    head = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
    line = "   0: {}:1F90 00000000:0000 {} 0 0 0 1000 0 {} 1\n"
    (tmp_path / "tcp").write_text(head + line.format("0100007F", "0A", 11) + line.format("00000000", "0A", 12)
                                  + line.format("00000000", "01", 13))
    found = network.sockets(tmp_path)
    assert [entry["local"] for entry in found] == ["127.0.0.1", "0.0.0.0", "0.0.0.0"]
    assert network.open_listeners(found, {"11", "13"}) == 0
    assert network.open_listeners(found, {"11", "12"}) == 1
    assert network.address("00000000000000000000000001000000:1F90") == "::1"


@pytest.mark.parametrize("field, shown, home", [
    ("0100007F", "127.0.0.1", True), ("0200007F", "127.0.0.2", True), ("00000000", "0.0.0.0", False),
    ("0101A8C0", "192.168.1.1", False),
    ("00000000000000000000000001000000", "::1", True),
    ("0000000000000000FFFF00000100007F", "::ffff:127.0.0.1", True),
    ("0000000000000000FFFF00000101A8C0", "::ffff:192.168.1.1", False),
    ("0000000000000000FFFF000000000000", "::ffff:0.0.0.0", False),
    ("00000000000000000000000000000000", "::", False),
    ("B80D0120000000000000000001000000", "2001:db8::1", False),
    ("00000000000000000000010034120000", "::1:0:0" , None),
])
def test_only_loopback_is_home(field, shown, home):
    """Addresses as a little-endian machine prints them. Whoever starts with ::1 isn't ::1."""
    import sys
    if sys.byteorder != "little":
        pytest.fail("write the addresses of this machine's byte order into this test")
    told = network.address(field + ":1F90")
    if home is None:
        assert told.startswith("::1:") and not network.at_home(told)
        return
    # Systems spell ::ffff:0.0.0.0 differently, so the addresses are compared and not their spelling.
    assert (ipaddress.ip_address(told), network.at_home(told)) == (ipaddress.ip_address(shown), home)


def test_what_goes_out_and_what_stays():
    def entry(far, state="01", inode="1"):
        return {"far": far, "local": "0.0.0.0", "state": state, "tcp": True, "inode": inode}
    quiet = [entry("127.0.0.1"), entry("::1"), entry("::ffff:127.0.0.1"), entry("0.0.0.0"), entry("::"),
             entry("::ffff:0.0.0.0"), entry("8.8.8.8", inode="somebody else's")]
    assert network.going_out(quiet, {"1"}) == set()
    for far in ("8.8.8.8", "2001:db8::1", "::ffff:8.8.8.8", "192.168.1.1"):
        assert network.going_out([entry(far)], {"1"}) == {"1"}
    everywhere = [entry("0.0.0.0", "0A") | {"local": local} for local in ("0.0.0.0", "::", "::ffff:0.0.0.0")]
    assert network.open_listeners(everywhere, {"1"}) == 3


# ---- AI and training ----

def test_kl_is_zero_for_equal_chances_and_grows_with_distance():
    logits = np.random.default_rng(1).normal(0, 3, (4, 50))
    assert chat.kl(logits, logits) == pytest.approx(0, abs=1e-12)
    assert chat.kl(logits, logits + 5) == pytest.approx(0, abs=1e-12)       # a shift changes no chance
    assert chat.kl(logits, logits[:, ::-1]) > 0.5
    assert np.isnan(chat.kl(logits, np.full_like(logits, np.nan)))


def free_room(monkeypatch, usable, total=1000.0, read_only=False):
    room = SimpleNamespace(drive_free_gb=usable, drive_total_gb=total, drive_read_only=read_only)
    params = {"window_rounds": 5, "write_share": 0.25, "write_most_gb": 64, "left_min_gb": 10}
    return SimpleNamespace(sensors=SimpleNamespace(room=lambda: room), shorter=1.0, platform="linux",
                           run=SimpleNamespace(catalog=installed(), params=lambda _: params, writes_allowed=True,
                                               seen={"SSD-01": {}}, go_on=lambda: None))


@pytest.mark.parametrize("usable, gb, fine", [(25, 4, True), (24.9, 4, False), (19, 0, False), (21, 0, True)])
def test_a_scratch_file_leaves_the_room_of_a_long_run(monkeypatch, usable, gb, fine):
    bench = free_room(monkeypatch, usable)
    if fine:
        assert drive.check_room(bench, gb) == usable
        return
    with pytest.raises(drive.NotChecked) as told:
        drive.check_room(bench, gb)
    assert told.value.reason_code == "LOW_STORAGE"


@pytest.mark.parametrize("rounds, fine", [
    ([100, 100, 100, 100], False), ([100, 100, 100, 100, 100], True), ([110, 90, 100, 110, 90], True),
    ([111, 90, 100, 110, 90], False), ([95, 97.5, 100, 102.5, 105], True), ([94, 97, 100, 103, 106], False)])
def test_steady_means_spread_and_slope(rounds, fine):
    assert drive.steady(rounds, 5) == fine


@pytest.mark.parametrize("usable, speeds, rounds", [(1000, [9, 5, 3, 2, 2, 2, 2, 2], 8), (1000, [9, 5] * 20, 16),
                                                    (100, [2] * 9, 5)])
def test_the_drive_is_filled_until_it_is_steady_or_the_allowance_is_used(monkeypatch, usable, speeds, rounds):
    """The clock and the drive are made up. Written may be 25% of the room, 64 GB at most."""
    import contextlib
    now, written, left = [0.0], [0], iter(speeds)
    current = [None]

    def write(block, at):
        if at == 0:
            current[0] = next(left)
        written[0] += len(block)
        now[0] += len(block) / current[0] / 1e9
    monkeypatch.setattr(drive, "scratch_file", lambda *_: contextlib.nullcontext(
        SimpleNamespace(write=write, flush=lambda: None)))
    monkeypatch.setattr(drive.time, "perf_counter", lambda: now[0])
    found = PROBES["SSD-06"](free_room(monkeypatch, usable))
    assert f"of {rounds} rounds" in found.real.coverage
    assert written[0] / 1e9 <= min(usable / 4, 64)
    assert found.plant.metrics[0]["value"] > 0.20


def test_a_file_that_closes_in_the_middle_hides_no_socket(monkeypatch):
    def readlink(path):
        if path.endswith("/4"):
            raise FileNotFoundError(path)
        return f"socket:[{path[-1]}0]"
    monkeypatch.setattr(network.os, "listdir", lambda _: ["3", "4", "5"])
    monkeypatch.setattr(network.os, "readlink", readlink)
    assert network.inodes_of("self") == {"30", "50"}


FAKE_SERVER = """
import http.server, json, os, sys, threading, time
told = dict(zip(sys.argv[1::2], sys.argv[2::2]))
assert told["--host"] == "127.0.0.1" and told["--parallel"] == "4"
key = os.environ["LLAMA_API_KEY"]
assert len(key) >= 32 and key not in " ".join(sys.argv)
inside, most, lock = 0, 0, threading.Lock()
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self): self.say({"status": "ok"})
    def do_POST(self):
        global inside, most
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers["Authorization"] != "Bearer " + key: return self.send_error(401)
        with lock: inside += 1; most = max(most, inside)
        time.sleep(0.5)
        with lock: inside -= 1
        self.say({"tokens_predicted": asked["n_predict"] if most == 4 or told["--model"] == "alone" else 0})
    def say(self, what):
        body = json.dumps(what).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_): pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(told["--port"])), Handler).serve_forever()
"""


def test_four_people_ask_at_once_and_a_silent_door_is_noticed(tmp_path):
    """The made-up server answers only if all four were inside at the same time."""
    import socket
    import sys
    (tmp_path / "server.py").write_text(FAKE_SERVER)
    command = [sys.executable, str(tmp_path / "server.py")]
    with chat.LlamaServer(command, Path("model"), 4, lambda: None) as server:
        assert chat.ask(server.port, 8, 5) is None, "another program of this computer gets no answer"
        found = chat.ask_all([server.port] * 4, 8, 20, lambda: None, server.key)
        assert found.metrics[0]["value"] == 4
        with socket.create_server(("127.0.0.1", 0)) as silent:
            planted = chat.ask_all([server.port] * 3 + [silent.getsockname()[1]], 8, 3, lambda: None, server.key)
        assert planted.metrics[0]["value"] == 3
    assert server._process.poll() is not None


def test_without_llama_server_nobody_claims_an_answer(monkeypatch):
    monkeypatch.setattr(chat.shutil, "which", lambda _: None)
    with pytest.raises(chat.NotChecked) as told:
        PROBES["AI-07"](SimpleNamespace(run=SimpleNamespace(go_on=None)))
    assert told.value.reason_code == "NO_ADAPTER"


def test_a_server_that_does_not_start_is_no_verdict():
    import sys
    with (pytest.raises(chat.NotChecked) as told,
          chat.LlamaServer([sys.executable, "-c", "raise SystemExit(1)"], Path("model"), 4, lambda: None)):
        pass
    assert told.value.reason_code == "NO_ADAPTER"


def test_a_card_that_says_no_halfway_gets_its_memory_back():
    from karoptimus.adapters.shared.cells import SLAB, Cells
    given, back = [], []

    def buffer(size):
        if len(given) == 3:
            raise MemoryError("the card is full")
        given.append(size)
        return SimpleNamespace(destroy=lambda: back.append(size))
    with pytest.raises(MemoryError):
        Cells(SimpleNamespace(buffer=buffer), 5 * SLAB / 1e9)
    assert len(given) == 3 and sorted(back) == sorted(given)


def test_a_straight_line_through_memory():
    minutes = [0, 1, 2, 3]
    assert training.straight_line(minutes, [100, 120, 140, 160]) == (pytest.approx(20), pytest.approx(1))
    assert training.straight_line(minutes, [100, 100, 100, 100]) == (0.0, 0.0)


def test_a_net_full_of_nan_is_no_twin():
    with pytest.raises(RuntimeError, match="ran away"):
        training.fingerprint(SimpleNamespace(weights=lambda: np.array([np.nan])))


def test_the_part_with_errors_is_named():
    assert together.named(dict.fromkeys(together.PARTS, 0)) == []
    assert together.named({"Processor": 0, "Memory": 2, "SSD": 1})[0]["value"] == "Memory"


# ---- The past ----

def test_a_kernel_that_gets_ready_for_errors_reports_none():
    assert logs.count_errors(["RAS: Correctable Errors collector initialized."]) == (0, 0)
    assert logs.count_errors(["pcieport 0000:00:1c.0: AER: enabled with IRQ 122"]) == (0, 0)
    assert logs.count_errors(["mce: [Hardware Error]: Machine check events logged"]) == (1, 0)


def test_a_frozen_run_is_seen_by_the_next_one(tmp_path):
    path = tmp_path / "pulse.db"
    first = History(path)
    assert first.before is None
    first.mark("GPU-04")
    assert History(path).before == {"ended": False, "running_test": "GPU-04"}
    first.mark("", ended=True)
    assert History(path).before["ended"]


def bench_with(history, on_card=25):
    return SimpleNamespace(boot="this", run=SimpleNamespace(history=history), card=lambda: SimpleNamespace(name="RTX"),
                           engine=lambda: SimpleNamespace(placement=lambda: (on_card, 25, "RTX")))


def test_thirty_clean_starts_are_needed_but_one_bad_one_is_enough(tmp_path):
    history = History(tmp_path / "pulse.db")
    with pytest.raises(past.NotChecked, match="1 of 30"):
        past.after_a_restart(bench_with(history))
    history.starts = {str(number): True for number in range(29)}
    assert past.after_a_restart(bench_with(history)).real.metrics[0]["value"] == 0
    history.starts = {}
    assert past.after_a_restart(bench_with(history, on_card=0)).real.metrics[0]["value"] == 1
    history.add("2026-12-25T00:00:00Z", True, {}, {})
    assert History(tmp_path / "pulse.db").starts == {"this": False}


# ---- The optional helper ----

def module(slot: bytes, speed: int) -> bytes:
    body = bytearray(0x22)
    body[0], body[1], body[0x10], body[0x12] = 17, 0x22, 1, 0x22
    struct.pack_into("<H", body, 0x0A, 64)
    struct.pack_into("<H", body, 0x0C, 16384)
    struct.pack_into("<H", body, 0x20, speed)
    return bytes(body) + slot + b"\0SERIAL123\0\0"


def test_the_helper_reads_modules_without_serial_numbers():
    table = module(b"Controller0-ChannelA-DIMM0", 5600) + module(b"Controller1-ChannelA-DIMM0", 5600)
    facts = {"memory": sysprobe.memory_modules(table)}
    assert [one["type"] for one in facts["memory"]] == ["DDR5", "DDR5"] and "SERIAL" not in str(facts)
    assert sysprobe.rated_gb_s(facts) == pytest.approx(89.6)
    assert sysprobe.rated_gb_s({"memory": facts["memory"][:1] * 2}) == pytest.approx(44.8)     # both on one channel
    assert sysprobe.rated_gb_s(None) is None


@pytest.mark.parametrize("words, shown", [
    ("Controller0-ChannelA-DIMM0", "Controller0-ChannelA"), ("DIMM_A1", "DIMM_A1"), ("P0 CHANNEL B", "P0 CHANNEL B"),
    ("BANK 0", "BANK 0"), ("4C530001230815", "module 3"), ("ChannelA-9F8E7D6C", "module 3"),
    ("12345678-1234-4234-8234-123456789abc", "module 3"), ("", "")])
def test_a_serial_number_in_the_name_of_a_slot_stays_out(words, shown):
    assert sysprobe.slot_name(words, 3) == shown


def test_the_helper_opens_nothing_but_its_two_files(tmp_path):
    (tmp_path / "secret").write_text("x")
    with pytest.raises(PermissionError):
        sysprobe.read(tmp_path / "secret")
    assert {path.as_posix() for path in sysprobe.ALLOWED} == {"/sys/firmware/dmi/tables/DMI",
                                                       "/sys/class/powercap/intel-rapl:0/energy_uj"}


def test_the_helper_only_reads():
    source = Path(sysprobe.__file__).read_text(encoding="utf-8")
    assert not [word for word in ("write_", "subprocess", "socket", "unlink", "chmod", '"w"') if word in source]


def test_a_crew_brings_its_errors_home():
    from karoptimus.adapters.here import system
    from karoptimus.adapters.shared.crew import Crew
    core = min(system.cores())

    def broken(_: int) -> None:
        raise ValueError("no")
    with pytest.raises(RuntimeError, match="broke off"), Crew([core], broken) as crew:
        crew.work_for(1, lambda: None)

    def stop() -> None:
        raise Stopped("too hot")
    with pytest.raises(Stopped), Crew([core], lambda _: None) as crew:
        crew.work_for(1, stop)
