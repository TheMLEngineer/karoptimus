"""The arithmetic of the Linux tests, checked without hardware."""

import hashlib
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from karoptimus.adapters.linux import models
from karoptimus.adapters.linux.bench import MODULES, PROBES, Linux
from karoptimus.engine import roofline
from karoptimus.engine.judge import is_caught, judge_line
from karoptimus.registry.load import ids_for_level, installed, metric_names

for module in MODULES:
    __import__(f"karoptimus.adapters.linux.probes.{module}")
from karoptimus.adapters.linux.probes import graphics, heat, readings  # noqa: E402

TESTS = {test["id"]: test for test in installed()["tests"]}


def status(test_id, measurement):
    return judge_line(TESTS[test_id]["marks"], {"metrics": measurement.metrics})[0]


def test_every_smoke_test_has_its_function():
    assert set(ids_for_level(installed(), "L1_SMOKE")) | {"CPU-02"} <= set(PROBES)
    assert set(PROBES) <= set(TESTS)


def test_health_comes_before_writes_and_the_look_back_comes_last():
    ids = ids_for_level(installed(), "L1_SMOKE")
    ordered = Linux.order(None, ids)
    assert sorted(ordered) == sorted(ids)
    assert ordered.index("SSD-01") < ordered.index("VRAM-02") and ordered[-2:] == ["COOL-03", "SYS-03"]


def test_a_hardware_brake_far_from_the_limit_is_a_fail_and_heat_is_a_note():
    cold = ({"temp_c": 77.0, "throttle": ["HW_BRAKE"]}, 100.0)
    hot = ({"temp_c": 97.0, "throttle": ["THERMAL"]}, 100.0)
    calm = ({"temp_c": 60.0, "throttle": []}, 100.0)
    assert status("COOL-03", readings.brakes([calm, cold], "")) == "FAIL"
    assert status("COOL-03", readings.brakes([calm, hot], "")) == "NOTE"
    assert status("COOL-03", readings.brakes([calm], "")) == "OK"
    assert status("COOL-03", readings.brakes([({"temp_c": 60.0}, 100.0)], "")) == "NOT_CHECKED"


@pytest.mark.parametrize("line, expected", [
    ("NVRM: Xid (PCI:0000:01:00): 79, pid=1", (0, 1)), ("NVRM: Xid (PCI:0000:01:00): 63, pid=1", (1, 0)),
    ("NVRM: Xid (PCI:0000:01:00): 92, pid=1", (1, 0)), ("NVRM: Xid (PCI:0000:01:00): 31, pid=1, timeout", (1, 0)),
    ("NVRM: Xid (PCI:0000:01:00): 154, GPU recovery action changed", (0, 1)),
    ("EDAC MC0: 1 UE uncorrected error", (0, 1)),
    ("nvme nvme0: I/O tag 5 QID 1 timeout, aborting", (0, 1)), ("PCIe Bus Error: severity=Corrected, type=", (1, 0)),
    ("EDAC MC0: 1 CE corrected error", (1, 0)), ("wlan0: associated", (0, 0)),
    ("nvidia 0000:01:00.0: enabling device", (0, 0)),
])
def test_kernel_lines_are_sorted_by_how_bad_they_are(line, expected):
    assert readings.count_errors([line]) == expected


def test_the_numbers_of_the_drivers_errors_are_kept():
    assert {48, 58, 62, 64, 74, 79, 80, 94, 95, 109, 119, 120, 140, 154} == readings.HARD_XIDS
    log = [f"NVRM: Xid (PCI:0000:01:00): {number}, pid=7, name=x" for number in (79, 13, 79)]
    assert readings.xids([*log, "usb 1-1: new device"]) == [79, 13, 79]
    assert readings.name_xids(log)[0]["value"] == "13, 79" and readings.name_xids([]) == []
    assert "xid_numbers" in metric_names(installed())


@pytest.mark.parametrize("answer, may_read, wanted", [
    ((0, "one\ntwo\n", ""), True, ["one", "two"]),
    ((0, "", ""), True, []),
    ((1, "", ""), True, []),                                    # journalctl -g has found nothing
    ((0, "", ""), False, "PRIVILEGE"),                          # an empty page for a user without rights
    ((1, "", ""), False, "PRIVILEGE"),
    ((1, "", "No journal files were opened"), True, "PRIVILEGE"),
])
def test_a_log_that_nobody_may_read_is_not_a_clean_log(monkeypatch, answer, may_read, wanted):
    def run(words, **_):
        code, out, err = answer if "-n" not in words else (0, "a line\n" if may_read else "", "")
        return SimpleNamespace(returncode=code, stdout=out, stderr=err)
    monkeypatch.setattr(readings.subprocess, "run", run)
    if isinstance(wanted, list):
        assert readings.journal("-g", "x") == wanted
        return
    with pytest.raises(readings.NotChecked) as told:
        readings.journal("-g", "x")
    assert told.value.reason_code == wanted


def test_the_bound_for_fp32_accepts_rounding_and_refuses_a_flipped_exponent():
    rng = np.random.default_rng(5)
    a, b = (rng.standard_normal((128, 128), dtype=np.float32) for _ in range(2))
    c = a @ b
    assert graphics.outside_the_bound(a, b, c, 20, rng) == 0
    for row in range(20):       # large and small numbers
        broken = c.copy()
        words = broken.view(np.uint32)
        words[row, 4] ^= np.uint32(1 << graphics.growing_bit(int(words[row, 4])))
        assert graphics.outside_the_bound(a, b, broken, 20, rng) > 0
    c[3, 4] = np.nan
    assert graphics.outside_the_bound(a, b, c, 20, rng) > 0


def test_a_link_with_half_its_lanes_is_a_note():
    assert status("PCIE-01", graphics.link(8, 16, 4, 4, "")) == "NOTE"
    assert status("PCIE-01", graphics.link(8, 8, 4, 4, "")) == "OK"


def test_the_weaker_end_sets_the_limit_of_the_link(tmp_path):
    for end, lanes, speed in ((tmp_path, 8, "32.0 GT/s PCIe"), (tmp_path / "card", 16, "16.0 GT/s PCIe")):
        end.mkdir(exist_ok=True)
        (end / "max_link_width").write_text(str(lanes))
        (end / "max_link_speed").write_text(speed)
    assert graphics.link_limits(tmp_path / "card") == (8, 4)


def test_the_forecast():
    eta = roofline.calibrate(200, 500, 0.5)
    assert eta == pytest.approx(0.2)
    plan = roofline.forecast(500, 5, eta)
    assert (plan.limit_tok_s, plan.forecast_tok_s) == (100, pytest.approx(20))
    for wrong in ((0, 1, 1), (1, 0, 1), (1, 1, 0)):
        with pytest.raises(ValueError):
            roofline.forecast(*wrong)


def test_every_value_that_a_plant_shows_is_known_to_the_recorder():
    assert {"headroom_gb", "eta", "chip_in_use", "longest_dispatch_ms"} <= metric_names(installed())
    assert is_caught(TESTS["VRAM-01"]["marks"], "NOTE", {"metrics": graphics.room(1, 2, 1, "").metrics})


# ---- The heat run ----

def test_the_last_minute_is_compared_with_minute_three():
    steady, fading = [100.0] * 180, [130.0] * 12 + [100.0] * 156 + [70.0] * 12      # 15 min in steps of 5 s
    assert status("COOL-01", heat.last_against_early({"card": steady}, 900)) == "OK"
    result = heat.last_against_early({"processor": steady, "card": fading}, 900)
    values = {metric["name"]: metric["value"] for metric in result.metrics}
    assert values["part"] == "card" and values["hot_speed_ratio"] == 0.7
    assert values["first_10_s_ratio"] == pytest.approx(130 / 70, abs=0.001)
    assert status("COOL-01", result) == "NOTE"


def test_a_rising_or_throttled_curve_is_a_note():
    flat = [{"temp_c": 80.0, "throttle": ["POWER_CAP"]}] * 40
    rising = [{"temp_c": 80.0 + place / 10, "throttle": []} for place in range(40)]
    assert status("COOL-02", heat.levelling({"gpu0": flat}, 300)) == "OK"     # a power cap isn't heat
    assert status("COOL-02", heat.levelling({"gpu0": flat, "cpu": rising}, 300)) == "NOTE"
    assert status("COOL-02", heat.levelling({"gpu0": [{"temp_c": 80.0, "throttle": ["THERMAL"]}]}, 300)) == "NOTE"
    assert status("COOL-02", heat.levelling({"gpu0": []}, 300)) == "NOT_CHECKED"


def test_a_brake_far_below_the_limit_points_to_a_hot_spot():
    normal = {"temp_c": 87.0, "throttle": ["THERMAL"]}
    assert status("COOL-05", heat.hot_spot([normal], 87.0, 1)) == "OK"
    assert status("COOL-05", heat.hot_spot([normal, {"temp_c": 65.0, "throttle": ["THERMAL"]}], 87.0, 1)) == "NOTE"


def test_the_fan_that_gains_least_counts():
    calm = {"cpu": 2400.0, "gpu": 0.0}
    assert status("COOL-06", heat.speeding_up(calm, {"cpu": 4800.0, "gpu": 3000.0})) == "OK"
    assert status("COOL-06", heat.speeding_up(calm, {"cpu": 2400.0, "gpu": 3000.0})) == "NOTE"
    assert status("COOL-06", heat.speeding_up(calm, {"cpu": 4800.0, "gpu": 0.0})) == "NOTE"


# ---- The model file ----

def tiny_model(path):
    def words(text):
        return struct.pack("<Q", len(text)) + text.encode()
    facts = {"tiny.block_count": 2, "tiny.embedding_length": 64, "tiny.attention.head_count": 4,
             "tiny.attention.head_count_kv": 2}
    data = b"GGUF" + struct.pack("<IQQ", 3, 3, len(facts) + 1)
    data += words("tokenizer.list") + struct.pack("<IIQ", 9, 8, 2) + words("a") + words("bc")
    for name, value in facts.items():
        data += words(name) + struct.pack("<II", 4, value)
    for name, place in (("token_embd.weight", 0), ("output.weight", 64), ("output_norm.weight", 96)):
        data += words(name) + struct.pack("<IQIQ", 1, 8, 0, place)
    data += b"\0" * (-len(data) % 32)
    path.write_bytes(data + bytes(128))
    return path


def test_the_header_of_a_model_is_read_without_the_weights(tmp_path):
    path = tiny_model(tmp_path / "tiny.gguf")
    header = models.read_header(path)
    assert header.layers == 2 and header.cache_bytes(100) == 2 * 2 * 2 * 100 * 16 * 2
    assert {name: size for name, (_, size) in header.tensors.items()} == {
        "token_embd.weight": 64, "output.weight": 32, "output_norm.weight": 32}
    assert header.bytes_per_token == 64
    (tmp_path / "no.gguf").write_bytes(b"nothing here")
    with pytest.raises(models.WrongModel):
        models.read_header(tmp_path / "no.gguf")


class Web:
    """A small web server that breaks off once in the middle."""

    def __init__(self, data):
        self.data, self.asked = data, []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def stream(self, _method, _url, headers):
        self.asked.append(headers)
        have = int(headers["Range"][6:-1]) if headers else 0
        rest = self.data[have:]

        class Answer:
            status_code = 206 if have else 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def raise_for_status(self):
                pass

            def iter_bytes(self, _):
                yield rest[:len(rest) // 2]
                if not have:
                    raise ConnectionError("cut")
                yield rest[len(rest) // 2:]
        return Answer()


def test_a_broken_download_goes_on_where_it_stopped(tmp_path, monkeypatch):
    data = bytes(range(256)) * 40
    monkeypatch.setattr(models, "SHA256", hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(models, "SIZE", len(data))
    web = Web(data)
    with pytest.raises(ConnectionError):
        models.fetch(tmp_path, client=web)
    assert models.cached(tmp_path) is None
    assert models.fetch(tmp_path, client=web).read_bytes() == data
    assert web.asked == [{}, {"Range": f"bytes={len(data) // 2}-"}]
    assert models.cached(tmp_path) and models.fetch(tmp_path, client=None).name == models.NAME


def test_a_wrong_download_is_thrown_away(tmp_path, monkeypatch):
    web = Web(b"something else" * 10)
    with pytest.raises(ConnectionError):
        models.fetch(tmp_path, client=web)
    with pytest.raises(models.WrongModel):
        models.fetch(tmp_path, client=web)
    assert list(tmp_path.iterdir()) == []


def test_without_a_model_the_reason_is_plain(tmp_path, monkeypatch):
    from karoptimus.adapters.base import NotChecked
    monkeypatch.setattr(models, "folder", lambda: tmp_path)
    bench = SimpleNamespace(run=SimpleNamespace(model=None, download=False))
    with pytest.raises(NotChecked) as told:
        Linux.model(bench)
    assert told.value.reason_code == "USER_SKIPPED"
