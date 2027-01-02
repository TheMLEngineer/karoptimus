"""Phase 4: the words of a turn choose the kind of model, and the ledger decides who has to go before it loads."""

import json
import re
import threading
import time

import pytest
from test_worker import new_worker, nothing_held

from karoptimus.engine import gpu_lease
from karoptimus.engine.gpu_lease import GPULeaseArbiter, born, evict, lease_path
from karoptimus.registry.models import TIERS, card, installed_companions, installed_models, runs_on, shape
from karoptimus.runtime.router import (
    AUTO,
    CHAT,
    CODING,
    IMAGE,
    MODALITIES,
    REASONING,
    VIDEO,
    VISION,
    Router,
    best,
    classify_turn,
)

PNG = ["photo.PNG"]


# ---- What a turn asks for ----

@pytest.mark.parametrize("text, wanted", [
    ("Create an image of a red fox in the snow", IMAGE),
    ("Please draw me a small, quiet picture of our garden", IMAGE),
    ("make a logo for a bakery", IMAGE),
    ("Generate a poster", IMAGE),
    ("Make a video of waves at night", VIDEO),
    ("generate a short 5 second clip showing a train", VIDEO),
    ("create an animation of a bouncing ball", VIDEO),
    ("[Image] a red fox", IMAGE), ("[Video] a red fox", VIDEO),
    ("Tell me about foxes", CHAT), ("", CHAT),
    ("I made a picture yesterday. What is a good frame?", CHAT),
    ("How do I create an image of my hard drive?", CHAT),
    ("Make a picture gallery component in React", CHAT),
    ("make a photo of a lake", IMAGE), ("make a movie of a cat", VIDEO), ("Make a photo album in React", CHAT),
    ("Explain how to create images with AI", CHAT), ("Please tell me how to make a video of my screen", CHAT),
    ("I want to learn how to draw a picture", CHAT), ("Can I make a video of my screen?", CHAT),
    ("Write a story that will make the picture of her clear", CHAT), ("Can you make a picture of a dog?", IMAGE),
])
def test_the_words_choose(text, wanted):
    assert classify_turn(text) == wanted


@pytest.mark.parametrize("word", [
    "docker", "container", "iso", "disk image", "backup", "base64", "html", "css", "matplotlib", "svg", "chart",
    "mermaid", "python script", "ffmpeg command"])
def test_technical_words_never_make_a_picture_or_a_clip(word):
    for text in (f"Create an image of a {word}", f"Make a {word.upper()} video of the steps", f"[Image] {word}",
                 f"generate a video for my {word}"):
        assert classify_turn(text) == CHAT
        assert classify_turn(text, PNG) == VISION


def test_a_part_of_a_word_is_no_technical_word():
    assert classify_turn("Create an image of an isolated house") == IMAGE


def test_the_choice_of_the_person_wins_over_everything():
    for modality in MODALITIES:
        assert classify_turn("Create an image of a docker container", PNG, modality) == modality


def test_an_attached_photo_wants_a_model_that_sees():
    assert classify_turn("What is this?", PNG) == VISION
    assert classify_turn("What is this?", ["notes.txt"]) == CHAT
    assert classify_turn("Create an image of a fox like this one", PNG) == IMAGE


@pytest.mark.parametrize("text", [
    "```python\nprint(1)\n```", "Traceback (most recent call last):\n  File ...", "Refactor this function",
    "please debug it", "Error\n    at com.shop.Main.run(Main.java:12)"])
def test_code_goes_to_the_model_for_code_if_there_is_one(text):
    assert classify_turn(text, installed={CHAT, CODING}) == CODING
    assert classify_turn(text, installed={CHAT}) == CHAT


def test_the_best_model_of_a_kind():
    entries = [{"id": "a", "kinds": ["chat"], "rank": 9}, {"id": "b", "kinds": ["code"], "rank": 2},
               {"id": "c", "kinds": ["code"], "rank": 5}, {"id": "d", "kinds": ["chat", "vision"], "rank": 3},
               {"id": "e", "kind": "image", "rank": 1}]
    assert [best(kind, entries)["id"] for kind in (CHAT, CODING, VISION, IMAGE)] == ["a", "c", "d", "e"]
    assert best(VIDEO, entries) is None and best(REASONING, entries) is None and AUTO not in MODALITIES


# ---- The ledger ----

def resident(router: Router, events: list, name: str, size: float | None) -> None:
    router.make_room(name, size)
    events.append(f"load {name}")
    router.hold(name, size, lambda: events.append(f"unload {name}"))


def test_the_oldest_goes_before_the_next_one_loads():
    events, router = [], Router(lambda: 10_000)
    for name in ("chat", "code"):
        resident(router, events, name, 4_000)
    assert router.used_vram_mb == 8_000 and router.residents == ("chat", "code")
    router.touch("chat")                                # now the one for code was used the longest ago
    resident(router, events, "vision", 5_000)
    assert events == ["load chat", "load code", "unload code", "load vision"]
    assert router.residents == ("chat", "vision") and router.used_vram_mb == 9_000


def test_as_many_go_as_it_takes_and_never_more():
    events, router = [], Router(lambda: 10_000)
    for name in "abc":
        resident(router, events, name, 3_000)
    assert router.make_room("d", 6_000) == ["a", "b"] and router.residents == ("c",)
    assert router.make_room("e", 7_000) == [] and router.make_room("huge", 90_000) == ["c"]


@pytest.mark.parametrize("usable, sizes", [(None, (1, 1)), (10_000, (None, 1)), (10_000, (1, None))])
def test_without_a_number_only_one_lies_there(usable, sizes):
    events, router = [], Router(lambda: usable)
    for name, size in zip("ab", sizes, strict=True):
        resident(router, events, name, size)
    assert events == ["load a", "unload a", "load b"] and router.residents == ("b",)


def test_a_model_that_does_not_go_keeps_the_next_one_out():
    def stays():
        raise RuntimeError("the card still counts 2.5 GB")
    router = Router(lambda: 1_000)
    router.hold("a", 900, stays)
    with pytest.raises(RuntimeError, match="still counts"):
        router.make_room("b", 900)
    assert router.residents == ("a",)


def test_release_all_leaves_nothing_even_if_one_fails():
    def stays():
        raise RuntimeError("no")
    events, router = [], Router(lambda: 10_000)
    router.hold("bad", 10, stays)
    resident(router, events, "good", 10)
    with pytest.raises(RuntimeError):
        router.release_all()
    assert events[-1] == "unload good" and router.residents == ("bad",)
    router.gone("bad")
    router.release_all()
    assert router.used_vram_mb == 0


# ---- With real child processes ----

@pytest.fixture
def usable(monkeypatch):
    def set_to(size):
        monkeypatch.setattr(gpu_lease.ROUTER, "_usable", lambda: size)
    yield set_to
    gpu_lease.ROUTER.release_all()


def lease(size):
    return GPULeaseArbiter(new_worker, held=nothing_held, vram_est_mb=size)


def test_two_that_fit_stay_and_a_health_check_ends_both(usable):
    usable(10_000)
    small, other, large = lease(3_000), lease(4_000), lease(9_000)
    for one in (small, other):
        with one.use():
            pass
    pids = [small.pid, other.pid]
    told = json.loads(lease_path().read_text())
    assert None not in pids and [told["pid"], *(one["pid"] for one in told["others"])] == pids[::-1]
    with large.use():
        assert small.pid is None and other.pid is None and [born(pid) for pid in pids] == [None, None]
    with small.use():
        assert large.pid is None
    with other.use():
        assert small.pid is not None
    assert evict(held=nothing_held) is True and not lease_path().exists()
    until = time.monotonic() + 5            # the system needs a moment to hand over the end of a program
    while (small.pid or other.pid) and time.monotonic() < until:
        time.sleep(0.01)
    assert small.pid is None and other.pid is None


def test_one_that_goes_leaves_the_other_in_the_file(usable):
    usable(10_000)
    first, second = lease(3_000), lease(3_000)
    for one in (first, second):
        with one.use():
            pass
    second.unload()
    assert json.loads(lease_path().read_text())["pid"] == first.pid and gpu_lease.loaded()
    gpu_lease.ROUTER.release_all()
    assert not gpu_lease.loaded() and gpu_lease.ROUTER.used_vram_mb == 0 and not lease_path().exists()


def test_two_that_ask_at_once_do_not_wait_for_each_other_forever(usable):
    usable(5_000)
    leases = [lease(3_000), lease(3_000)]

    def ask(one):
        for _ in range(4):
            with one.use():
                pass
    asking = [threading.Thread(target=ask, args=(one,), daemon=True) for one in leases]
    for thread in asking:
        thread.start()
    for thread in asking:
        thread.join(60)
    assert not any(thread.is_alive() for thread in asking)


# ---- The list knows what each model needs ----

EVERYTHING = {"chat", "vision", "reasoning", "code", "audio", "embed", "image", "video"}
ALL = [*installed_models(), *installed_companions()]


@pytest.mark.parametrize("entry", ALL, ids=lambda entry: entry["id"])
def test_each_entry_says_what_it_needs_and_the_number_is_the_sum_of_its_parts(entry):
    seen = card(entry)
    assert set(seen) == {"id", "display_name", "modalities", "engine", "tier", "file_size_mb", "vram_est_mb",
                         "min_ram_gb", "min_vram_gb", "quality_badge", "urls", "sha256", "license"}
    assert len(seen["urls"]) == len(seen["sha256"]) and all(re.fullmatch("[0-9a-f]{64}", one) for one in seen["sha256"])
    if "kinds" in entry:
        needs = entry["weights_gb"] + shape(entry).kv_gb(8192) + entry.get("eyes", {}).get("size_bytes", 0) / 1e9 + 0.5
        assert seen["engine"] == "llama" and entry["min_ram_gb"] * 1000 > entry["size_bytes"] / 1e6
    else:
        needs = entry["needs_gb"] + (1.5 if entry["kind"] in ("image", "video") else 0.5)
    assert entry["vram_est_mb"] == pytest.approx(1000 * needs, abs=2)


@pytest.mark.parametrize("ram_gb, vram_gb, offered", [
    (3.6, 0, {"chat", "vision", "reasoning", "audio", "embed"}),                 # a phone with 4 GB draws no pictures
    (6, 0, {"chat", "vision", "reasoning", "audio", "embed", "image"}),
    (8, 0, {"chat", "vision", "reasoning", "code", "audio", "embed", "image"}),
    (31, 16, EVERYTHING), (512, 80, EVERYTHING), (None, None, EVERYTHING)])
def test_what_each_machine_is_offered(ram_gb, vram_gb, offered):
    assert {kind for entry in ALL if runs_on(entry, ram_gb, vram_gb) for kind in card(entry)["modalities"]} == offered


def test_the_ladder_from_a_small_phone_to_a_server():
    known = {entry["id"]: entry for entry in ALL}
    drawn = known["stable-diffusion-1.5-q4_0"]
    assert drawn["min_ram_gb"] == 6 and not runs_on(drawn, 4, 0) and runs_on(drawn, 6, 0)
    assert known["qwen3.5-0.8b-q4_k_m"]["min_ram_gb"] == 3.5 and known["qwen-image-2512-q4_0"]["min_vram_gb"] == 12
    assert not runs_on(known["wan2.1-t2v-14b-fp16"], 64, 24) and runs_on(known["wan2.1-t2v-14b-fp16"], 256, 80)
    assert {entry["tier"] for entry in ALL} == set(TIERS)
