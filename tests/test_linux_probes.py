"""The arithmetic of the Linux tests, checked without hardware."""

import struct
from types import SimpleNamespace

import numpy as np
import pytest

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.linux import logs
from karoptimus.adapters.linux.bench import Linux
from karoptimus.adapters.linux.sensors import link_limits
from karoptimus.adapters.shared import models
from karoptimus.adapters.shared.bench import MODULES, PROBES
from karoptimus.engine import roofline
from karoptimus.engine.judge import is_caught, judge_line
from karoptimus.registry.load import ids_for_level, installed, metric_names
from karoptimus.runtime import assets as downloader

for module in MODULES:
    __import__(f"karoptimus.adapters.shared.probes.{module}")
from karoptimus.adapters.shared.probes import graphics, heat, host, readings  # noqa: E402


def below(value):
    return np.nextafter(value, -np.inf).item()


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
    assert logs.count_errors([line]) == expected


def test_the_numbers_of_the_drivers_errors_are_kept():
    assert {48, 58, 62, 64, 74, 79, 80, 94, 95, 109, 119, 120, 140, 154} == logs.HARD_XIDS
    log = [f"NVRM: Xid (PCI:0000:01:00): {number}, pid=7, name=x" for number in (79, 13, 79)]
    assert logs.xids([*log, "usb 1-1: new device"]) == [79, 13, 79]
    assert logs.name_xids(log)[0]["value"] == "13, 79" and logs.name_xids([]) == []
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
    monkeypatch.setattr(logs.subprocess, "run", run)
    if isinstance(wanted, list):
        assert logs.journal("-g", "x") == wanted
        return
    with pytest.raises(logs.NotChecked) as told:
        logs.journal("-g", "x")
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
    assert link_limits(tmp_path / "card") == (8, 4)


def test_the_forecast_by_hand():
    small = roofline.Load(0.4)
    machine = roofline.calibrate(500, 500, small)        # 2 ms, of which 0.4 / (0.8 x 500) = 1 ms are reading
    assert (machine.t0_ms, machine.eta_w, machine.eta_kv) == (pytest.approx(1), 0.8, pytest.approx(0.64))
    assert roofline.forecast(machine, small).forecast_tok_s == pytest.approx(500)
    large = roofline.forecast(machine, roofline.Load(8, 0.64))      # 1 + 20 + 2 ms
    assert large.forecast_tok_s == pytest.approx(1000 / 23) and large.limit_tok_s == pytest.approx(500 / 8.64)
    assert roofline.calibrate(300, 60, roofline.Load(0.1), on_card=False).eta_w == 0.70


def test_one_factor_for_all_sizes_would_be_far_too_low_for_a_large_model():
    machine = roofline.calibrate(500, 500, roofline.Load(0.4))
    old = 500 * 0.4 / 8         # tokens per second, scaled by size alone
    assert roofline.forecast(machine, roofline.Load(8)).forecast_tok_s > 1.8 * old


def test_the_memory_of_the_chat():
    assert roofline.kv_gb(24, 1000, 2, 64) == pytest.approx(2 * 24 * 1000 * 2 * 64 * 2 / 1e9)
    for kind, share in (("Q8_0", 1.0625 / 2), ("Q4_0", 0.5625 / 2)):
        assert roofline.kv_gb(24, 1000, 2, 64, kind) == pytest.approx(share * roofline.kv_gb(24, 1000, 2, 64))
    assert roofline.scores_gb(24, 14, 1000) == pytest.approx(2 * 24 * 14 * 1000 * 4 / 1e9)


def test_the_measured_long_chat_of_december_26():
    """RTX 4090 Laptop, 505 GB/s: 1.746 ms with an empty chat, 2.239 ms with 15,900 tokens, 3.467 without flash."""
    def load(tokens, flash):
        scores = 0 if flash else roofline.scores_gb(24, 14, tokens)
        return roofline.Load(0.39186, roofline.kv_gb(24, tokens, 2, 64), scores)
    machine = roofline.calibrate(1000 / 1.746, 505.3, load(100, True))
    assert 1000 / 2.239 / roofline.forecast(machine, load(15980, True)).forecast_tok_s == pytest.approx(1.05, abs=0.03)
    without = roofline.calibrate(1000 / 1.836, 505.3, load(100, False), flash_attn=False)
    assert without.eta_kv == 0.45
    assert 1000 / 3.467 / roofline.forecast(without, load(15980, False)).forecast_tok_s > 0.80


def test_a_second_point_turns_a_guess_into_a_measurement():
    true = roofline.Machine(500, 0.7, 0.9, 0.5)
    small, chat, large = roofline.Load(0.4), roofline.Load(0.4, 0.5), roofline.Load(5, 0.1)

    def speed(load):
        return roofline.forecast(true, load).forecast_tok_s
    start = roofline.calibrate(speed(small), 500, small)
    assert roofline.refine(start, (small, speed(small)), (chat, speed(chat))).eta_kv == pytest.approx(0.5)
    better = roofline.refine(start, (small, speed(small)), (large, speed(large)))
    assert better.eta_w == pytest.approx(0.9, abs=0.02) and better.t0_ms == pytest.approx(0.7, abs=0.05)
    assert roofline.refine(start, (small, 500), (chat, 600)) == start       # longer and faster: that point is wrong


def test_the_second_model_must_be_large_and_its_share_stays_in_bounds():
    small, large = roofline.Load(0.4), roofline.Load(5)
    start = roofline.calibrate(500, 500, small)

    def with_second(load, share):       # a machine whose true share is `share`
        tok_s = 1000 / (1000 / 500 + 1000 * (load.weights_gb - 0.4) / (share * 500))
        return roofline.refine(start, (small, 500), (load, tok_s))
    for true, found in ((0.93, 0.93), (0.98, 0.98), (1.15, 0.98), (0.50, 0.50), (0.30, 0.50)):
        better = with_second(large, true)
        assert better.eta_w == pytest.approx(found) and better.eta_kv == pytest.approx(0.8 * found)
        assert better.t0_ms >= 0
    assert with_second(roofline.Load(2.0), 0.93).eta_w == pytest.approx(0.93)       # exactly at the limit
    assert with_second(roofline.Load(below(2.0)), 0.93) == start                    # a smaller one changes nothing
    assert with_second(large, 5.0) == start                                         # faster than the memory


def test_a_machine_that_is_better_than_usual_has_no_negative_overhead():
    machine = roofline.calibrate(110, 500, roofline.Load(4))
    assert machine.t0_ms == 0 and machine.eta_w == pytest.approx(0.88)
    assert roofline.forecast(machine, roofline.Load(4)).forecast_tok_s == pytest.approx(110)


def test_a_forecast_from_nothing_is_refused():
    fine = roofline.Machine(1, 0, 1, 1)
    for machine, load in ((roofline.Machine(0, 0, 1, 1), roofline.Load(1)), (fine, roofline.Load(0)),
                          (roofline.Machine(1, 0, 0, 1), roofline.Load(1))):
        with pytest.raises(ValueError):
            roofline.forecast(machine, load)
    with pytest.raises(ValueError):
        roofline.calibrate(0, 1, roofline.Load(1))
    assert roofline.Forecast(100, 250).eta == 1.0 and roofline.Forecast(100, 0.1).eta == 0.01


@pytest.mark.parametrize("log, on", [
    ("llama_context: flash_attn            = enabled", True), ("llama_context: flash_attn = disabled", False),
    ("flash_attn = 1", True), ("flash_attn = 0", False), ("", False),
    ("flash_attn = enabled\nllama_init: flash_attn is not compatible with Grok - forcing off", False)])
def test_flash_attention_is_what_the_engine_says(log, on):
    from karoptimus.adapters.shared.engine import Engine
    engine = object.__new__(Engine)
    engine.log = log
    assert engine.flash_attn == on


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


def test_without_degrees_every_brake_counts_and_silence_is_no_answer():
    def throttled(looks):
        return {one["name"]: one["value"] for one in heat.levelling({"cpu": looks}, 300).metrics}
    assert throttled([{"throttle": []}]) == {"rise_c": None, "throttled": False}
    assert throttled([{"throttle": ["OTHER"]}]) == {"rise_c": None, "throttled": True}
    assert throttled([{"clock_mhz": 3000}]) == {"rise_c": None, "throttled": None}       # nobody was asked
    told = readings.brakes([({"throttle": ["OTHER"]}, None)], "")
    assert {one["name"]: one["value"] for one in told.metrics} == {"hw_brake": None, "margin_c": None,
                                                                  "any_brake": True}


# ---- The weakest core ----

@pytest.mark.parametrize("kinds", [{0: "core", 1: "core"}, {0: "fast", 1: "fast", 2: "small", 3: "small", 4: "alone"},
                                   {number: "core" for number in range(8)}])
def test_the_weakest_core_is_found_even_among_two(monkeypatch, kinds):
    """With two cores the median of both held the slow one too: 1.3 became 1.13, below the mark (board, question 7)."""
    monkeypatch.setattr(host.system, "cores", lambda: kinds)
    monkeypatch.setattr(host, "pace", lambda cpus, lengths, seconds, stretch: {
        cpu: SimpleNamespace(ns_per_step=(2.0 if kinds[cpu] == "small" else 1.0) * stretch.get(cpu, 1))
        for cpu in cpus})
    bench = SimpleNamespace(lasting=lambda seconds: seconds, run=SimpleNamespace(
        params=lambda _: {"n_short": 256, "n_long": 1024}, go_on=lambda: None))
    found = host.weakest_core(bench)
    planted, real = ({one["name"]: one["value"] for one in part.metrics} for part in (found.plant, found.real))
    assert planted["slowest_core_ratio"] == 1.3 and planted["core_id"] == 1
    assert real["slowest_core_ratio"] == 1.0
    assert status("CPU-05", found.plant) == "NOTE" and status("CPU-05", found.real) == "OK"


def test_a_core_without_a_twin_is_not_compared(monkeypatch):
    monkeypatch.setattr(host.system, "cores", lambda: {0: "fast", 1: "small"})
    with pytest.raises(NotChecked):
        host.weakest_core(SimpleNamespace(lasting=float, run=SimpleNamespace(
            params=lambda _: {"n_short": 256, "n_long": 1024})))


def test_one_heat_run_counts_its_time_once():
    seen = heat.HeatRun(900)
    parts = [heat.Measurement(seconds=900) for _ in range(3)]
    assert [seen.once(heat.Measurement(), part).real.seconds for part in parts] == [900, 0, 0]


def test_a_brake_far_below_the_limit_points_to_a_hot_spot():
    normal = {"temp_c": 87.0, "throttle": ["THERMAL"]}
    assert status("COOL-05", heat.hot_spot([normal], 87.0, 1)) == "OK"
    assert status("COOL-05", heat.hot_spot([normal, {"temp_c": 65.0, "throttle": ["THERMAL"]}], 87.0, 1)) == "NOTE"


@pytest.mark.parametrize("idle, load, zone_c, fine", [
    (0, 1200, 85, True),                                                    # it stood still and turns
    (0, 0, 64.9, True), (0, 0, 65, False), (3000, 0, 90, False), (0, 0, None, False),
    (2400, 2760, 85, True), (2400, 2699, 85, False),                        # 15% more
    (1000, 1150, 85, True), (3000, 3300, 85, True), (3000, 3299, 85, False),     # or 300 rpm more
    (4800, 4800, 95, True), (4400, 4000, 95, True), (4500, 4000, 95, False), (3999, 3999, 95, False),
    (2500, 2500, 69.9, True), (2500, 2500, 70, False), (2499, 2499, 60, False), (2500, 2500, None, False),
    (2400, 2400, 85, False),                                                # the planted fault
])
def test_a_fan_does_its_work_in_one_of_five_ways(idle, load, zone_c, fine):
    rules = TESTS["COOL-06"]["method_params"]
    assert heat.fan_is_fine(idle, load, zone_c, rules) == fine
    result = heat.judge_fans({"cpu_fan": idle, "other": 0}, {"cpu_fan": load, "other": 900}, {"cpu_fan": zone_c}, rules)
    assert status("COOL-06", result) == ("OK" if fine else "NOTE")
    shown = {metric["name"]: metric["value"] for metric in result.metrics}
    assert fine or (shown["fan"], shown["rpm_idle"], shown["rpm_load"]) == ("cpu_fan", idle, load)


def test_each_fan_is_compared_with_the_heat_of_its_own_zone():
    late = {"cpu": [{"temp_c": 90.0}, {"fan_rpm": 4800}], "gpu0": [{"temp_c": 70.0}]}
    names = ["cpu_fan", "gpu_fan", "mid_fan"]
    assert heat.zone_heat(late, names) == {"cpu_fan": 90.0, "gpu_fan": 70.0, "mid_fan": 90.0}
    assert heat.zone_heat({}, names) == dict.fromkeys(names)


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


def test_the_reference_model_comes_through_the_checked_download(tmp_path, monkeypatch):
    answers = iter(["no_room", "corrupt", "interrupted", "ok"])

    def fetch(order, target, **_):
        assert (order.url, order.size, order.sha256) == (models.URL, models.SIZE, models.SHA256)
        assert target == tmp_path / models.NAME
        return downloader.Fetched(next(answers), target, detail="told")
    monkeypatch.setattr(downloader, "fetch", fetch)
    for error in (models.NoRoom, models.WrongModel, ConnectionError):
        with pytest.raises(error, match="told"):
            models.fetch(tmp_path)
    assert models.fetch(tmp_path) == tmp_path / models.NAME
    monkeypatch.setattr(models, "SIZE", 3)
    (tmp_path / models.NAME).write_bytes(b"abc")
    assert models.fetch(tmp_path) == tmp_path / models.NAME        # it's there, so nothing is asked


def test_without_a_model_the_reason_is_plain(tmp_path, monkeypatch):
    from karoptimus.adapters.base import NotChecked
    monkeypatch.setattr(models, "folder", lambda: tmp_path)
    bench = SimpleNamespace(run=SimpleNamespace(model=None, download=False))
    with pytest.raises(NotChecked) as told:
        Linux.model(bench)
    assert told.value.reason_code == "USER_SKIPPED"
