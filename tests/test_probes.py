"""What the real probes conclude from a reading. The readings here are made up, so this runs without the hardware."""

import hashlib
import struct
import time
from email.utils import formatdate
from types import SimpleNamespace

import httpx
import numpy as np
import pytest

from karoptimus.adapters import models, probes_ai
from karoptimus.adapters import probes_compute as compute
from karoptimus.adapters import probes_readings as readings
from karoptimus.adapters.base import Context, Measurement, NotChecked
from karoptimus.adapters.engine_llama import NoEngine, placement, tensor_offset
from karoptimus.engine import faults, roofline
from karoptimus.engine.judge import judge_line, marks_for
from karoptimus.registry.load import installed, metric_names

TESTS = {test["id"]: test for test in installed()["tests"]}


def verdict(test_id: str, measured: Measurement) -> str:
    """The judge's word, with the real marks. And every name must be known, or the recorder would drop the value."""
    assert not {entry["name"] for entry in measured.metrics} - set(metric_names(installed()))
    line = {"metrics": measured.metrics, **measured.fields()}
    return judge_line(marks_for(TESTS[test_id], line), line)[0]


# ---- PWR-01, COOL-03 ----

@pytest.mark.parametrize("on_mains, profiles, expected", [
    (True, ["balanced", "balance_performance"], "OK"), (True, ["performance"], "OK"),
    (True, ["quiet"], "NOTE"), (True, ["balanced", "power"], "NOTE"), (False, ["balanced"], "NOTE"),
    (True, [], "NOT_CHECKED"), (None, ["balanced"], "NOT_CHECKED")])
def test_power(on_mains, profiles, expected):
    assert verdict("PWR-01", readings.power_mode({"on_mains": on_mains, "profiles": profiles})) == expected


@pytest.mark.parametrize("card, processor, expected", [
    ([{"throttle": [], "temp_c": 60}], [{"throttle": []}], "OK"),
    ([{"throttle": ["POWER_CAP"], "temp_c": 60}], [], "NOTE"),
    ([{"throttle": [], "temp_c": 60}], [{"throttle": ["THERMAL"], "temp_c": 50}], "NOTE"),
    ([{"throttle": ["HW_BRAKE"], "temp_c": 60}, {"throttle": [], "temp_c": 90}], [], "FAIL"),   # cool, yet braked
    ([{"throttle": ["HW_BRAKE"], "temp_c": 96}], [], "NOTE"),                                   # hot: it does its job
    ([{"temp_c": 60}], [], "NOT_CHECKED"),
])
def test_brakes(card, processor, expected):
    assert verdict("COOL-03", readings.brakes(card, processor, 97.0, 10)) == expected


# ---- SSD-01 ----

GOOD = {"fresh": True, "warnings": [], "avail_spare": 100, "spare_thresh": 10, "percent_used": 1, "media_errors": 0}


@pytest.mark.parametrize("change, expected, sick", [
    ({}, "OK", False), ({"warnings": ["spare"]}, "FAIL", True), ({"media_errors": 3}, "FAIL", True),
    ({"percent_used": 100}, "NOTE", False), ({"avail_spare": None}, "NOT_CHECKED", False)])
def test_drive_health(change, expected, sick):
    record = GOOD | change
    assert verdict("SSD-01", readings.drive_health(record)) == expected and readings.is_sick(record) is sick


@pytest.mark.parametrize("healthy, expected", [(True, "OK"), (False, "FAIL")])
def test_a_drive_that_only_says_yes_or_no(healthy, expected):
    assert verdict("SSD-01", readings.drive_health({"healthy": healthy})) == expected
    assert readings.is_sick({"healthy": healthy}) is not healthy


# ---- PCIE-01 ----

@pytest.mark.parametrize("states, expected", [
    ([(4, 8)] * 30, "OK"), ([(1, 8)] * 3 + [(4, 8)] * 27, "OK"),       # the link needed a moment to wake up
    ([(4, 4)] * 30, "NOTE"), ([(3, 8)] * 30, "NOTE")])
def test_the_link(states, expected):
    samples = [{"pcie_gen": generation, "pcie_lanes": lanes} for generation, lanes in states]
    assert verdict("PCIE-01", readings.link_state(samples, (4, 8), 12.0, 3)) == expected


def test_the_limits_come_from_both_ends(tmp_path):
    card = tmp_path / "slot" / "card"
    card.mkdir(parents=True)
    for end, speed, width in ((card, "16.0 GT/s PCIe", 16), (card.parent, "32.0 GT/s PCIe", 8)):
        (end / "max_link_speed").write_text(speed)
        (end / "max_link_width").write_text(str(width))
    assert readings.link_limits(card) == (4, 8)
    (card / "max_link_width").unlink()
    with pytest.raises(NotChecked) as why:
        readings.link_limits(card)
    assert why.value.reason_code == "NO_LINK"


# ---- SYS-03 ----

@pytest.mark.parametrize("line, expected", [
    ("usb 1-4: new high-speed USB device number 12", (0, 0)),
    ("NVRM: Xid (PCI:0000:01:00): 79, pid=1234, GPU has fallen off the bus.", (0, 1)),
    ("NVRM: Xid (PCI:0000:01:00): 13, pid=1234, Graphics Exception", (1, 0)),       # usually a program's fault
    ("r8169 0000:6e:00.0 eth0: RTL8125B, 00:00:00:00:00:00, XID 641, IRQ 194", (0, 0)),       # a network chip's name
    ("{1}[Hardware Error]: event severity: uncorrected", (0, 1)),
    ("EDAC MC0: 1 CE memory read error, corrected error", (1, 0)),
    ("pcieport 0000:00:1c.0: PCIe Bus Error: severity=Corrected, type=Physical Layer", (1, 0)),
    ("pcieport 0000:00:1c.0: PCIe Bus Error: severity=Uncorrected (Non-Fatal)", (0, 1)),
    ("nvme0n1: critical medium error, dev nvme0n1, sector 123", (0, 1)),
])
def test_kernel_lines(line, expected):
    assert readings.count_log([line]) == expected


def test_only_new_errors_count(tmp_path):
    before = {"corrected aer": 5, "uncorrected aer": 1}
    assert verdict("SYS-03", readings.new_errors(before, dict(before), [], 30)) == "OK"
    assert verdict("SYS-03", readings.new_errors(before, before | {"corrected aer": 6}, [], 30)) == "NOTE"
    assert verdict("SYS-03", readings.new_errors(before, before | {"uncorrected aer": 2}, [], 30)) == "FAIL"
    (tmp_path / "aer_dev_fatal").write_text("Undefined 0\nTOTAL_ERR_FATAL 2\n")
    assert readings.counters(tmp_path, tmp_path) == {"uncorrected aer_dev_fatal": 2}


# ---- SYS-06 ----

def test_versions_and_clock():
    then = {"kernel": "7.0", "gpu driver": "595"}
    assert verdict("SYS-06", readings.what_changed(then, then, 0.4)) == "OK"
    assert verdict("SYS-06", readings.what_changed(then, then, 61)) == "NOTE"
    changed = readings.what_changed(then | {"gpu driver": "600"}, then, 0.4)
    assert verdict("SYS-06", changed) == "NOTE"
    assert {"name": "changed_item", "value": "gpu driver", "unit": "text"} in changed.metrics
    assert readings.differences({"a": "1"}, {"b": "1"}) == ["a", "b"]       # something new and something gone


@pytest.mark.parametrize("lags, expected", [((0, 0), 0), ((10, 0), 0), ((0, 300), 0), ((90, 90), 90),
                                            ((None, 5), 5), ((None, None), None)])
def test_a_cached_answer_does_not_blame_the_clock(lags, expected):
    waiting = iter(lags)

    def server(request: httpx.Request) -> httpx.Response:
        lag = next(waiting)
        if lag is None:
            raise httpx.ConnectError("offline")
        return httpx.Response(200, headers={"date": formatdate(time.time() - lag, usegmt=True)})
    client = httpx.Client(transport=httpx.MockTransport(server))
    if expected is None:
        with pytest.raises(NotChecked):
            readings.clock_skew(client)
    else:
        assert readings.clock_skew(client) == pytest.approx(expected, abs=1.1)


def test_the_first_day_keeps_the_clock_and_waits_with_the_rest(monkeypatch):
    monkeypatch.setattr(readings, "clock_skew", lambda: 0.3)
    context = SimpleNamespace(history=SimpleNamespace(last_versions=lambda: None))
    with pytest.raises(NotChecked) as why:
        readings.sys_06(context, {"kernel": "7"})
    assert why.value.reason_code == "NO_BASELINE" and why.value.metrics[0]["value"] == 0.3


# ---- GPU-01 and the memory of the card ----

def test_whole_numbers_never_leave_the_exact_range():
    a, b = compute.whole_numbers(64, np.random.default_rng(1))
    assert 64 * np.abs(a).max() * np.abs(b).max() <= faults.EXACT_LIMIT


def test_the_bound_lets_rounding_pass_and_catches_an_exponent_bit():
    rng = np.random.default_rng(2)
    a, b = (rng.uniform(-1, 1, size=(256, 256)).astype(np.float32) for _ in range(2))
    c = a @ b
    assert not compute.outside_bound(a, b, c, 20, rng)
    row, column = np.argwhere((np.abs(c) > 0.01) & (np.abs(c) < 1))[0]
    faults.flip_bit(c, int(row), int(column), 30)
    assert compute.outside_bound(a, b, c, 20, rng)
    c[0, 0] = np.nan
    assert compute.outside_bound(a, b, c, 20, rng)


@pytest.mark.parametrize("free, filled, expected", [(12, 12, "OK"), (1, 1, "NOTE"), (12, 1, "NOTE")])
def test_room_counts_what_could_really_be_filled(free, filled, expected):
    assert verdict("VRAM-01", compute.room(free, 1.5, filled, "none")) == expected


# ---- The AI tests ----

LOG = """llama_prepare_model_devices: using device Vulkan0 (NVIDIA GeForce RTX 4090 Laptop GPU) (0000:01:00.0) - 1 MiB
load_tensors: offloaded 25/25 layers to GPU
load_tensors:   CPU_Mapped model buffer size =    89.26 MiB
load_tensors:      Vulkan0 model buffer size =   373.71 MiB
"""


def test_the_placement_comes_from_the_engines_log():
    chip, on_card, total, gb = placement(LOG)
    assert (chip, on_card, total) == ("NVIDIA GeForce RTX 4090 Laptop GPU", 25, 25)
    assert gb == pytest.approx(0.3919, 1e-3)
    with pytest.raises(NoEngine):
        placement("nothing about layers")


@pytest.mark.parametrize("chip, on_card, fits, expected", [
    ("card", 25, True, "OK"), ("card", 12, True, "FAIL"), ("card", 12, False, "NOTE"), ("other", 25, True, "FAIL"),
    (None, 0, True, "FAIL")])
def test_layers(chip, on_card, fits, expected):
    assert verdict("SYS-01", probes_ai.layers(chip, on_card, 25, "card", fits)) == expected


def test_the_forecast():
    eta = roofline.calibrate(400, 500, 0.4)
    assert eta == pytest.approx(0.32)
    told = roofline.forecast(500, 0.4, eta)
    assert told.limit_tok_s == pytest.approx(1250) and told.forecast_tok_s == pytest.approx(400)
    for wrong in ((0, 0.4, 0.5), (500, 0, 0.5), (500, 0.4, 0), (500, 0.4, 1.1)):
        with pytest.raises(ValueError):
            roofline.forecast(*wrong)


def gguf(tensors: list[tuple[str, int, int]]) -> bytes:
    """A tiny model file. Each tensor: name, how many FP32 numbers, where its data starts."""
    def words(value: str) -> bytes:
        return struct.pack("<Q", len(value)) + value.encode()
    head = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), 4)
    head += words("general.name") + struct.pack("<I", 8) + words("tiny")
    head += words("words") + struct.pack("<IIQ", 9, 8, 2) + words("a") + words("bc")
    head += words("scores") + struct.pack("<IIQ", 9, 6, 3) + bytes(12)
    head += words("general.alignment") + struct.pack("<II", 4, 64)
    for name, numbers, offset in tensors:
        head += words(name) + struct.pack("<IQIQ", 1, numbers, 0, offset)
    return head + bytes(-len(head) % 64)


def test_finding_one_tensor_in_a_model_file():
    head = gguf([("other", 16, 0), ("output_norm.weight", 8, 64)])
    data = head + bytes(64) + np.arange(8, dtype=np.float32).tobytes()
    start, numbers, kind = tensor_offset(data, "output_norm.weight")
    assert (numbers, kind) == (8, 0) and np.frombuffer(data, np.float32, 8, start).tolist() == list(range(8))
    with pytest.raises(NoEngine):
        tensor_offset(data, "missing")
    with pytest.raises(NoEngine):
        tensor_offset(b"PK\3\4" + data[4:], "other")


@pytest.mark.parametrize("change", [{}, {"download": True, "writes_allowed": False}])
def test_no_model_is_the_users_choice_and_no_crash(change, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    context = Context(installed(), None, None, None, **change)
    with pytest.raises(NotChecked) as why:
        probes_ai.find_model(context)
    assert why.value.reason_code == "USER_SKIPPED" and not list(tmp_path.iterdir())


# ---- The download ----

CONTENT = bytes(range(256)) * 9000
TINY = models.Model("tiny.gguf", "https://example.com/tiny.gguf", len(CONTENT), hashlib.sha256(CONTENT).hexdigest())


class Server:
    """Answers like a real server, and may break off, ignore ranges, or send something else."""

    def __init__(self, content: bytes = CONTENT, ranges: bool = True, status: int = 200):
        self.content, self.ranges, self.status, self.asked = content, ranges, status, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        wanted = request.headers.get("range")
        self.asked.append(wanted)
        if self.status != 200:
            return httpx.Response(self.status)
        if wanted and self.ranges:
            return httpx.Response(206, content=self.content[int(wanted[6:-1]):])
        return httpx.Response(200, content=self.content)

    def fetch(self, where, **more):
        with httpx.Client(transport=httpx.MockTransport(self)) as client:
            return models.fetch(TINY, where, client=client, **more)


def test_a_download_is_checked_and_then_found_again(tmp_path):
    assert models.cached(TINY, tmp_path) is None
    path = Server().fetch(tmp_path)
    assert path.read_bytes() == CONTENT and models.cached(TINY, tmp_path) == path
    path.write_bytes(CONTENT[:-1] + b"x")       # one byte rots on the drive
    assert models.cached(TINY, tmp_path) is None


def test_a_broken_download_goes_on_where_it_stopped(tmp_path):
    def stop():
        raise InterruptedError
    (tmp_path / "tiny.gguf.part").write_bytes(CONTENT[:1000])
    with pytest.raises(InterruptedError):
        Server().fetch(tmp_path, stop=stop)
    server = Server()
    assert server.fetch(tmp_path).read_bytes() == CONTENT and server.asked == ["bytes=1000-"]


def test_a_server_without_ranges_starts_over(tmp_path):
    (tmp_path / "tiny.gguf.part").write_bytes(b"old" * 100)
    assert Server(ranges=False).fetch(tmp_path).read_bytes() == CONTENT


@pytest.mark.parametrize("server", [Server(b"x" * len(CONTENT)), Server(CONTENT + b"more"), Server(CONTENT[:-5]),
                                    Server(status=503)])
def test_a_wrong_file_is_never_used(server, tmp_path):
    with pytest.raises(models.NoModel):
        server.fetch(tmp_path)
    assert models.cached(TINY, tmp_path) is None and not (tmp_path / "tiny.gguf").exists()


def test_the_reference_model_is_pinned():
    assert len(models.REFERENCE.sha256) == 64 and "/resolve/main/" not in models.REFERENCE.url
