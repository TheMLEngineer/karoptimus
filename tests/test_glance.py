"""One card for each number: the words, the colour, and the place on the bar. The strict verdict always comes first."""

import dataclasses

import pytest

from karoptimus.engine import bundle, glance, overview
from karoptimus.engine.glance import ATTENTION, BELOW, BETTER, FASTER, MEASURED, ON_TARGET, PEAK

LAPTOP = {"cpu": "Intel(R) Core(TM) i9-14900HX", "gpus": [{"name": "NVIDIA GeForce RTX 4090 Laptop GPU",
                                                          "vram_gb": 17.2}]}
NOBODY = {"cpu": "Quantum Potato 9000", "gpus": [{"name": "Mystery Card"}]}


def told(card: glance.Glance) -> tuple:
    return card.actual_text, card.expected_text, card.verdict_pill, card.tone


@pytest.mark.parametrize("device, value, pill, tone", [
    ("cpu", 62, BETTER, "good"), ("cpu", 88, ON_TARGET, "calm"), ("cpu", 98, PEAK, "warn"), ("cpu", 100, PEAK, "warn"),
    ("cpu", 104, ATTENTION, "bad"),
    ("gpu0", 50, BETTER, "good"), ("gpu0", 81, ON_TARGET, "calm"), ("gpu0", 85, PEAK, "warn"),
    ("gpu0", 92, ATTENTION, "bad"),
    ("ssd0", 25, BETTER, "good"), ("ssd0", 50, ON_TARGET, "calm"), ("ssd0", 69, PEAK, "warn"),
    ("ssd0", 81, ATTENTION, "bad")])
def test_every_state_of_heat(device, value, pill, tone):
    card = glance.temperature({**LAPTOP, "limits": {"cpu": 100, "gpu0": 87}}, device, value)
    assert (card.verdict_pill, card.tone, card.actual_text) == (pill, tone, f"{value} °C")
    assert card.expected_text.startswith("Expected: ") and card.expected_text.endswith(" °C")


def test_the_words_of_the_processor():
    assert told(glance.temperature(LAPTOP, "cpu", 98)) == ("98 °C", "Expected: 80–97 °C", PEAK, "warn")


@pytest.mark.parametrize("value, pill, tone", [(560, FASTER, "good"), (518, ON_TARGET, "calm"), (300, BELOW, "warn")])
def test_every_state_of_the_graphics_memory(value, pill, tone):
    card = glance.vram_speed(LAPTOP, value)
    assert told(card) == (f"{value} GB/s", "Expected: 460–540 GB/s", pill, tone)
    assert (card.ideal_low, card.ideal_high) == (460, 540)


@pytest.mark.parametrize("value, forecast, pill", [
    (600, 500, FASTER), (500, 500, ON_TARGET), (390, 500, BELOW), (120, None, ON_TARGET), (20, None, MEASURED),
    (5, None, BELOW)])
def test_every_state_of_the_ai_speed(value, forecast, pill):
    assert glance.ai_speed(value, forecast).verdict_pill == pill


@pytest.mark.parametrize("card, pill, actual, expected", [
    (glance.ssd_wear(1), ON_TARGET, "1%", "Expected: below 80%"),
    (glance.ssd_wear(80), ATTENTION, "80%", "Expected: below 80%"),
    (glance.vram_free(12.3, 17.2, 1.5), ON_TARGET, "12.3 GB", "Expected: 1.5 GB or more of 17"),
    (glance.vram_free(1.0, 17.2, 1.5), BELOW, "1.0 GB", "Expected: 1.5 GB or more of 17"),
    (glance.pcie_link(8, 4, 8, 4), ON_TARGET, "Gen4 x8", "Expected: Gen4 x8"),
    (glance.pcie_link(4, 4, 8, 4), BELOW, "Gen4 x4", "Expected: Gen4 x8"),
    (glance.pcie_link(8, 1, 8, 4), BELOW, "Gen1 x8", "Expected: Gen4 x8"),
    (glance.cpu_speed(1.04), ON_TARGET, "104%", "Expected: 80–110% of its own speed"),
    (glance.cpu_speed(1.2), FASTER, "120%", "Expected: 80–110% of its own speed"),
    (glance.cpu_speed(0.5), BELOW, "50%", "Expected: 80–110% of its own speed"),
    (glance.cpu_speed(0.5, first_day=True), ON_TARGET, "50%", "Expected: 40–110% of its own speed"),
    (glance.cpu_speed(1.7, own=False), ON_TARGET, "170%", "Expected: 100% of its rated speed or more"),
    (glance.battery(0.91), ON_TARGET, "91%", "Expected: 80% or more of new"),
    (glance.battery(0.72), BELOW, "72%", "Expected: 80% or more of new"),
    (glance.ram_speed(60, 89.6), MEASURED, "60 GB/s", "Rated: 89.6 GB/s"),
    (glance.ram_speed(60), MEASURED, "60 GB/s", "Compared with its own best run")])
def test_every_other_card(card, pill, actual, expected):
    assert (card.verdict_pill, card.actual_text, card.expected_text) == (pill, actual, expected)


def test_a_chip_that_nobody_knows_gets_its_number_and_no_range():
    """No guess may look like a fact. The word is neutral, the tone calm, and the bar has no green part."""
    for card in (glance.temperature(NOBODY, "cpu", 71), glance.temperature(NOBODY, "gpu0", 71),
                 glance.vram_speed(NOBODY, 212.4)):
        assert (card.verdict_pill, card.tone, card.ideal_pos) == (MEASURED, "calm", None)
        assert card.expected_text == glance.NO_RANGE and 0 < card.actual_pos < 1
    hot = glance.temperature({**NOBODY, "limits": {"cpu": 90}}, "cpu", 95)
    assert told(hot) == ("95 °C", "Limit: 90 °C", ATTENTION, "bad")
    assert glance.temperature({**NOBODY, "limits": {"cpu": 90}}, "cpu", 70).verdict_pill == MEASURED


@pytest.mark.parametrize("value", [-20, 0, 1, 80, 97, 100, 130, 4000])
@pytest.mark.parametrize("make", [lambda v: glance.temperature(LAPTOP, "cpu", v), lambda v: glance.ssd_wear(v),
                                  lambda v: glance.ai_speed(v, 100), lambda v: glance.vram_speed(LAPTOP, v)])
def test_nothing_is_ever_drawn_outside_of_its_bar(make, value):
    card = make(value)
    low, high = card.ideal_pos
    assert 0 <= card.actual_pos <= 1 and 0 <= low < high <= 1 and card.bar_min < card.bar_max


def test_the_strict_verdict_comes_first():
    """A card may be more careful than the test behind it, but never kinder."""
    good = glance.vram_speed(LAPTOP, 518)
    assert glance.no_better_than(good, "OK") == good
    assert glance.no_better_than(good, "NOTE").verdict_pill == BELOW
    assert glance.no_better_than(good, "FAIL").tone == "bad"
    peak = glance.temperature(LAPTOP, "cpu", 98)
    assert glance.no_better_than(peak, "NOTE") == peak


def test_a_whole_report(demo_bundle):
    opened = bundle.replay(demo_bundle)
    cards = glance.of_report(opened.report, opened.telemetry)
    keys = [card.key for card in cards]
    assert len(set(keys)) == len(keys) >= 6 and keys == sorted(keys, key=glance.ORDER.index)
    assert all(card.tone in ("good", "calm", "warn", "bad") and card.actual_text and card.expected_text
               for card in cards)
    assert glance.of_report({**opened.report, "tests": []}, []) == []
    failed = {**opened.report, "tests": [test | ({"status": "FAIL"} if test["id"] == "SSD-01" else {})
                                         for test in opened.report["tests"]]}
    assert next(card for card in glance.of_report(failed, opened.telemetry) if card.key == "ssd_wear").tone == "bad"


def test_the_brake_at_full_heat_is_never_calm(demo_bundle):
    """COOL-03 with a FAIL: the device that came closest to its limit needs attention, whatever its number is."""
    opened = bundle.replay(demo_bundle)
    report = {**opened.report, "tests": [test | ({"status": "FAIL"} if test["id"] == "COOL-03" else {})
                                         for test in opened.report["tests"]]}
    if report["machine"].get("cpu"):
        cards = {card.key: card for card in glance.of_report(report, opened.telemetry)}
        assert "bad" in {cards[key].tone for key in ("cpu_temp", "gpu_temp") if key in cards} or not cards


def test_a_live_reading_never_praises_a_machine_that_only_warms_up():
    assert glance.live(LAPTOP, "cpu", "temp_c", 45).verdict_pill == ON_TARGET
    assert glance.live(LAPTOP, "cpu", "temp_c", 98).verdict_pill == PEAK
    assert glance.live(LAPTOP, "cpu", "power_w", 45) is None and glance.live(LAPTOP, "ram", "temp_c", 45) is None
    assert glance.live(LAPTOP, "cpu", "temp_c", None) is None


def test_a_card_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        glance.ssd_wear(1).label = "x"


# ---- A phone: no graphics card, no degrees ----

def phone_report(demo_bundle, **changed) -> tuple[dict, list]:
    """A healthy 16 GB phone at 85%, not plugged in, as the quick check writes it."""
    opened = bundle.replay(demo_bundle)
    values = {"PWR-01": {"power_saver": False, "charge_pct": 85.0}, "RAM-05": {"free_gb": 5.15, "low_memory": False},
              "RAM-04": {"measured_gb_s": 31.0}, "SSD-04": {"read_gb_s": 0.84}, "COOL-03": {"any_brake": False},
              "AI-01": {"tok_s": 38.0}}
    tests = [{"id": name, "status": changed.get(name, "OK"), "blocks_ai": False, "code": f"KO-{name}", "seconds": 1,
              "plant": None, "metrics": [{"name": key, "value": value, "unit": "x"} for key, value in told.items()]}
             for name, told in values.items()]
    machine = {**opened.report["machine"], "os": "Android 16", "cpu": "Example Chip 9", "gpus": [], "ram_gb": 16.0,
               "form_factor": "phone"}
    beat = {"kind": "sample", "device": "cpu", "values": {"thermal_headroom": 0.62}}
    return {**opened.report, "machine": machine, "tests": tests}, [beat, beat | {
        "planted": True, "values": {"thermal_headroom": 1.4}}]


def test_a_phone_has_cards_of_its_own(demo_bundle):
    cards = {card.label: card for card in glance.of_report(*phone_report(demo_bundle))}
    assert list(cards) == ["Memory Ready for AI", "AI Speed", "Memory Speed", "Storage Speed", "Thermal Comfort"]
    assert told(cards["Memory Ready for AI"]) == ("5.2 GB free", "Expected: 1.5 GB or more of 16", ON_TARGET, "calm")
    assert told(cards["Storage Speed"]) == ("840 MB/s", "Expected: 200 MB/s or more", ON_TARGET, "calm")
    assert told(cards["Thermal Comfort"])[:3] == ("Cool · Plenty of headroom",
                                                  "Heat at 62% of the point where it slows down", ON_TARGET)
    assert all(0 <= card.actual_pos <= 1 for card in cards.values())


def test_a_warm_phone_says_so_and_no_number_is_made_up(demo_bundle):
    report, telemetry = phone_report(demo_bundle, **{"COOL-03": "NOTE"})
    warm = glance.of_report(report, telemetry)[-1]
    assert (warm.actual_text, warm.verdict_pill) == ("Warm · Easing speed", BELOW)
    silent = glance.of_report(report, [])[-1]
    assert "%" not in silent.actual_text + silent.expected_text and silent.verdict_pill == BELOW


def test_every_ring_of_a_quick_check_on_a_phone_is_filled(demo_bundle):
    report, _ = phone_report(demo_bundle)
    assert {ring.name for ring in overview.rings(report) if ring.judged} == {"Compute", "Memory", "Thermals", "Storage"}
    without = {**report, "tests": [test for test in report["tests"] if test["id"] != "SSD-04"]}
    assert [ring.name for ring in overview.shown(overview.rings(without))] == ["Compute", "Memory", "Thermals"]
    assert len(overview.shown(overview.rings({**report, "tests": []}))) == 4
