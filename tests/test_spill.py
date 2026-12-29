"""A model that is larger than the graphics memory: how the work is divided, and that nobody is promised a speed."""

import pytest

from karoptimus.engine import matcher, roofline, spill
from karoptimus.engine.spill import Here, RamLook, slow, speed, split
from karoptimus.registry.models import installed_models, shape

ENTRIES = {entry["id"]: entry for entry in installed_models()}
Q14 = shape(ENTRIES["qwen3-14b-q4_k_m"])
LARGE = shape(ENTRIES["qwen3-32b-q4_k_m"])
# The laptop of the sample report: what AI-01 and VRAM-04 measured there, and STREAM Copy in the main memory.
CARD = matcher.Memory("graphics card", 11.8, roofline.Machine(505.0, 1.0, 0.92, 0.7), True, True, ())
PROCESSOR = matcher.Memory("main memory", 11.8, roofline.Machine(69.9, 2.0, 0.7, 0.56), True, False, ())


def entry(name: str, **changes) -> dict:
    return matcher.candidate(name, shape(ENTRIES[name]), CARD) | {"kinds": ["chat"]} | changes


def test_what_fits_stays_whole_and_the_rest_is_divided():
    whole = split(Q14, 11.8, 14.0)
    assert whole.whole and whole.on_card == Q14.layers + 1 and whole.ram_gb == whole.chat_gb == 0 and not whole.drive
    parts = split(LARGE, 11.8, 14.0)
    each = (LARGE.weights_gb + LARGE.kv_gb(8192)) / parts.layers
    assert 0 < parts.on_card < parts.layers and not parts.drive
    assert parts.on_card * each + spill.WORK_GB + matcher.SPARE_GB <= 11.8
    assert parts.ram_gb == pytest.approx((parts.layers - parts.on_card) * each)


@pytest.mark.parametrize("card, ram, layers, drive", [(None, 64.0, 0, False), (0.4, 64.0, 0, False),
                                                      (None, 8.0, 0, True), (6.0, 4.0, None, True)])
def test_no_card_a_full_card_and_little_memory(card, ram, layers, drive):
    parts = split(LARGE, card, ram)
    assert parts.drive == drive and (layers is None or parts.on_card == layers) and parts.on_card >= 0


def test_the_whole_file_is_never_counted_twice():
    for free in (0.0, 2.0, 5.5, 9.0, 11.8, 16.0, 30.0):
        parts = split(LARGE, free, 64.0)
        on_card = parts.on_card * (LARGE.weights_gb + LARGE.kv_gb(8192)) / parts.layers
        assert on_card + parts.ram_gb == pytest.approx(LARGE.weights_gb + LARGE.kv_gb(8192))


@pytest.mark.parametrize("on_card, measured", [(32, 15.0), (20, 7.5), (10, 4.8)])
def test_the_estimate_against_a_real_model_on_a_real_laptop(monkeypatch, on_card, measured):
    """Qwen3-14B on an RTX 4090 Laptop GPU with that many of its 41 layers on the card, measured on 2026-12-29."""
    monkeypatch.setattr(spill, "split", lambda *_, **__: spill.Split(on_card, 41, 1.0, 0.1, False))
    told = speed(Q14, Here(CARD, 14.0, 69.9))
    assert told == pytest.approx(measured, rel=0.25) and told < measured * 1.05      # rather too little than too much


def test_no_number_without_a_measurement():
    assert speed(LARGE, Here(CARD, 14.0, None)) is None             # nobody measured the main memory
    assert speed(LARGE, Here(PROCESSOR, 64.0, 69.9)) is None        # and no AI ran on this processor yet
    assert speed(LARGE, Here(CARD, 3.0, 69.9)) is None              # the drive would decide it


def test_the_honest_tags():
    here = Here(CARD, 14.0, 69.9)
    assert slow(entry("qwen3-14b-q4_k_m"), Q14, here) is None
    told, why = slow(entry("qwen3-32b-q4_k_m"), LARGE, here)
    assert told.startswith("~") and told.endswith(" tok/s") and why == "Uses system RAM"
    assert slow(entry("qwen3-32b-q4_k_m"), LARGE, None) == (spill.LATER, spill.RAM)
    assert slow(entry("qwen3-32b-q4_k_m"), LARGE, Here(CARD, 3.0, 69.9)) == ("Very slow", spill.DRIVE)
    assert slow(entry("qwen3-14b-q4_k_m", forecast_tok_s=6.4), Q14, here) == ("~6 tok/s", "")
    assert slow(entry("qwen3-14b-q4_k_m", forecast_tok_s=None, limit_tok_s=7.6), Q14, here) == ("At most 8 tok/s", "")
    assert slow(entry("qwen3-14b-q4_k_m", forecast_tok_s=None, limit_tok_s=40.0), Q14, here) is None
    assert slow(entry("qwen3-14b-q4_k_m", forecast_tok_s=0.4), Q14, here)[0] == "Under 1 tok/s"


@pytest.mark.parametrize("one, told", [
    ({"fits": True, "kind": "image"}, None), ({"fits": False, "kind": "image"}, (spill.LATER, spill.RAM)),
    ({"fits": False, "kind": "image", "needs_a_card": True}, ("Can take many minutes", spill.PROCESSOR)),
    ({"fits": False, "kind": "video", "needs_a_card": True}, ("Can take hours", spill.PROCESSOR))])
def test_pictures_and_clips(one, told):
    assert slow(one, None, None) == told


def test_the_look_at_the_main_memory_is_quick_and_real():
    from karoptimus.adapters.shared import ram
    found = ram.look()
    assert isinstance(found, RamLook) and found.free_gb > 0
    assert ram.look(55.5).gb_s == 55.5 and ram.copy_gb_s(1 << 20) > 0.5
