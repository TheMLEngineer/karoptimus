"""Phase 7: AI Studio is one page. Words, photos, pictures and clips stand in one conversation, the right model answers
by itself, and nothing is fetched before somebody taps the button that says so."""

import asyncio
import re
from pathlib import Path

import flet as ft
import pytest
from test_gui_state import demo, window  # noqa: F401
from test_phone_window import app, resize  # noqa: F401
from test_studio import EYES, SDXL, SMALL, desk, put, start  # noqa: F401
from test_ui_geometry import inside, words

from karoptimus.registry.models import floor, installed_companions, runs_on
from karoptimus.runtime import router
from karoptimus.runtimes import recipes
from karoptimus.runtimes.session import Picture, Turn
from karoptimus.shells.app import status, studio, workspace
from karoptimus.shells.app.library import FILTERS
from karoptimus.shells.app.state import MODELS, THREAD
from karoptimus.shells.app.thread import Device, Offer, Thread
from karoptimus.shells.app.workspace import Desk

LAPTOP, PHONE, BIG = Device(32, 16), Device(4, 0), Device(256, 96)
IMAGE, CLIP = "Create an image of a red fox", "Create a 4-second video of a paper boat"


def pick(app) -> object:  # noqa: F811
    app.control.show("studio")
    app.sync()
    return app.faces["studio"].view


# ---- The page ----

def test_the_bar_holds_auto_models_and_new_chat(app):  # noqa: F811
    page = pick(app)
    assert page.model.word.value == "Auto" and page.models.content == "Models" and page.new.tooltip == "New Chat"
    assert page.new.disabled                    # nothing to begin anew


def test_the_page_only_invites_to_what_an_engine_here_can_do(app, monkeypatch):  # noqa: F811
    """A phone has an engine for words only. It once suggested a picture there, and then said that it can't."""
    library = app.control.library
    for able, invited in ((("chat", "vision", "image", "video"), True), (("chat",), False)):
        monkeypatch.setattr(library, "runs", able.__contains__)
        page = studio.StudioView(app)
        resize(app, 1200, 800)
        page.sync()
        told = words(page.root) + page.words.hint_text + str([getattr(one, "content", "") for one in inside(page.start)
                                                              if isinstance(getattr(one, "content", ""), str)])
        assert ("lighthouse" in told, "paper boat" in told, "picture" in told) == (invited,) * 3
        assert page.attach.visible == invited and "heat pump" in told and "can be wrong" in told


def test_attach_words_microphone_send_on_both_pages(app):  # noqa: F811
    page, karo = pick(app), app.faces["karo"]
    assert page.composer.controls == [page.attach, page.words, page.mic.line, page.mic.button, page.send, page.halt]
    row = next(one for one in inside(karo.foot) if isinstance(one, ft.Row) and karo.words in one.controls)
    assert row.controls == [karo.attach, karo.words, karo.mic.line, karo.mic.face, karo.send, karo.halt]


def test_send_becomes_stop_while_a_model_works(app, desk):  # noqa: F811
    app.control.desk = desk
    page = pick(app)
    assert page.send.visible and page.send.disabled and not page.halt.visible
    page.words.value = "Hello"
    app.sync()
    assert not page.send.disabled
    board = desk.open(SDXL)
    board.busy = True
    app.sync()
    assert page.halt.visible and not page.send.visible and page.new.disabled
    board.busy = False


# ---- Who does it ----

def everything_here(library, *names) -> None:
    library.is_ready = lambda name: name in names
    library._here = set(names)


@pytest.mark.parametrize("text, name", [
    ("Explain a heat pump", "qwen3-4b-q4_k_m"), (IMAGE, "z-image-turbo-q4_0"), (CLIP, "wan2.1-t2v-1.3b"),
    ("How do I create a docker image?", "qwen3-4b-q4_k_m"), ("Traceback (most recent call last)",
                                                            "qwen2.5-coder-7b-instruct-q4_k_m")])
def test_auto_takes_the_best_that_is_here(window, text, name):  # noqa: F811
    everything_here(window.library, "qwen3-4b-q4_k_m", "z-image-turbo-q4_0", "stable-diffusion-1.5-q4_0",
                    "wan2.1-t2v-1.3b", "qwen2.5-coder-7b-instruct-q4_k_m", SMALL["id"],
                    "qwen3-14b-abliterated-q4_k_m")
    assert Thread().plan(text, window.library, None, LAPTOP) == name


def test_a_photo_goes_to_a_model_that_sees(window):  # noqa: F811
    everything_here(window.library, "qwen3-4b-q4_k_m", EYES["id"])
    thread = Thread(photos=["cat.jpg"])
    assert thread.plan("What is this?", window.library, None, LAPTOP) == EYES["id"]
    thread.pinned = "qwen3-4b-q4_k_m"           # it was chosen by hand, and it's blind
    assert thread.plan("What is this?", window.library, None, LAPTOP) == EYES["id"]


def test_a_model_chosen_by_hand_answers_everything(window):  # noqa: F811
    everything_here(window.library, SMALL["id"], "qwen3-4b-q4_k_m", "z-image-turbo-q4_0")
    thread = Thread(pinned=SMALL["id"])
    assert thread.plan(IMAGE, window.library, None, LAPTOP) == SMALL["id"]
    thread.pinned = "z-image-turbo-q4_0"
    assert thread.plan("a red fox", window.library, None, LAPTOP) == "z-image-turbo-q4_0"


def test_shapes_and_thinking_can_be_chosen_before_the_first_answer(app):  # noqa: F811
    page, library = pick(app), app.control.library
    thinker = next(name for name, one in library.entries.items() if {"chat", "reasoning"} <= set(one.get("kinds", ())))
    everything_here(library, "z-image-turbo-q4_0", thinker)
    for name, shapes, think in (("z-image-turbo-q4_0", True, False), (thinker, False, True),
                                (SMALL["id"], False, False)):
        app.control.choose(name)
        app.sync()
        assert (page.shapes.visible, page.think.visible) == (shapes, think), name
    app.control.choose("")
    page.words.value = IMAGE
    app.sync()
    assert page.shapes.visible


def test_the_tiny_model_of_the_check_never_passes_for_the_best(window):  # noqa: F811
    everything_here(window.library, SMALL["id"])
    way = Thread().plan("Hello", window.library, None, LAPTOP)
    assert isinstance(way, Offer) and way.name and way.name != SMALL["id"] and way.button == "Download & Answer"


@pytest.mark.parametrize("text, modality", [(IMAGE, "image"), (CLIP, "video")])
def test_a_model_that_is_missing_is_offered_once_and_not_fetched(window, desk, text, modality):  # noqa: F811
    window.desk = desk
    everything_here(window.library)
    window._device = LAPTOP
    assert asyncio.run(window.send(text))
    asked, answer = window.thread.turns
    offer = answer.offer
    assert (asked.text, offer.modality, offer.button) == (text, modality, "Download & Create")
    assert offer.name and offer.size > 1e9 and runs_on(window.library.entries[offer.name], 32, 16)
    assert window.library.queue == [] and desk.tabs == []           # nothing was guessed into a download


def test_a_small_phone_hears_what_a_clip_needs(window):  # noqa: F811
    everything_here(window.library)
    way = Thread().plan(CLIP, window.library, None, PHONE)
    assert not way.name and way.why.startswith("Offline video creation needs at least 10 GB VRAM or 13 GB RAM.")
    assert way.why.endswith("has 4 GB RAM.")
    window.library._runs, window.library._can = lambda modality: False, {}
    assert "no engine for this" in Thread().plan(IMAGE, window.library, None, BIG).why


def test_the_floor_is_the_one_of_the_smallest_model():
    clips = [one for one in installed_companions() if one["kind"] == "video"]
    vram, ram = floor(clips)
    assert any(runs_on(one, None, vram) for one in clips) and any(runs_on(one, ram, 0) for one in clips)
    assert not any(runs_on(one, 4, 0) for one in clips)
    with pytest.raises(ValueError):
        floor([])


# ---- Download & Create ----

def test_one_tap_brings_the_model_and_goes_on_without_typing_again(app, desk, monkeypatch):  # noqa: F811
    control = app.control
    control.desk, control._device = desk, LAPTOP
    here: set[str] = set()
    control.library.is_ready = lambda name: name in here
    page = pick(app)
    page.words.value = IMAGE
    asyncio.run(page.ask())
    app.sync()
    answer = control.thread.turns[-1]
    answer.offer = Offer("image", SDXL["id"], "SDXL 1.0", 4_000_000_000)
    page.bubbles[-1]._shown = None
    app.sync()
    card = page.bubbles[-1]
    assert page.words.value == "" and "Create images offline" in words(card)
    buttons = [one for one in inside(card) if isinstance(one, ft.Button | ft.FilledButton | ft.TextButton)]
    assert [one.content for one in buttons] == ["Download & Create"]
    fetched = []

    async def get(name: str) -> None:
        fetched.append(name)
    monkeypatch.setattr(app, "get", get)
    assert control.next_offer() is None         # not even with the model here, because nobody tapped yet
    asyncio.run(page.take(answer))
    assert fetched == [SDXL["id"]] and control.next_offer() is None
    here.add(SDXL["id"])
    assert control.next_offer() is answer
    asyncio.run(control.go_on_with(answer))
    asked, made = control.thread.turns
    assert asked.text == IMAGE and made.made and made.made.prompt == "a red fox" and control.next_offer() is None


def test_a_cancelled_download_never_draws_later(window):  # noqa: F811
    offer = Offer("image", SDXL["id"], "SDXL", 1, wanted=True)
    window.thread.show(IMAGE, offer)
    window.cancel_get(SDXL["id"])
    window.library.is_ready = lambda name: True
    assert not offer.wanted and window.next_offer() is None


def test_a_download_that_may_not_begin_leaves_the_button(app, monkeypatch):  # noqa: F811
    page = pick(app)
    app.control.thread.show(IMAGE, Offer("image", SDXL["id"], "SDXL", 1))
    app.control.set_offline(True)
    turn = app.control.thread.turns[-1]
    with pytest.raises(ValueError, match="Offline mode"):
        asyncio.run(page.take(turn))
    assert not turn.offer.wanted


# ---- One conversation ----

def test_pictures_and_words_stand_in_one_talk_and_only_words_are_told_to_a_model(window, desk):  # noqa: F811
    window.desk = desk
    everything_here(window.library, SDXL["id"], SMALL["id"])
    window.library.speeds.note(SDXL["id"], 1)
    window.thread.pinned = SMALL["id"]
    assert asyncio.run(window.send("Hello"))
    window.thread.pinned = ""
    assert asyncio.run(window.send(IMAGE))
    window.thread.pinned = SMALL["id"]
    assert asyncio.run(window.send("And now?"))
    turns = window.thread.turns
    assert [bool(turn.made) for turn in turns] == [False, False, False, True, False, False]
    assert [turn.aside for turn in turns] == [False, False, True, True, False, False]
    assert desk.tab(SMALL["id"]).room.turns is turns
    window.new_chat()
    assert turns == [] and desk.tab(SMALL["id"]).room.turns == []


def test_the_words_come_back_after_an_error(app, desk):  # noqa: F811
    app.control.desk = desk
    everything_here(app.control.library, SDXL["id"])
    app.control._device = LAPTOP
    page = pick(app)
    page.words.value = "Create an image of memory"
    asyncio.run(page.ask())
    app.sync()
    assert page.words.value == "Create an image of memory" and page.wrong.visible and app.control.thread.turns == []


def test_the_line_at_the_top_tells_of_the_other_engine(app, desk):  # noqa: F811
    app.control.desk = desk
    board = desk.open(SDXL)
    board.busy = True
    assert status.news(app.control).text == "Switching to Image Engine…"
    board.share = 0.4
    assert status.news(app.control) .text == "Creating your image"
    board.busy = False


@pytest.mark.parametrize("text, told", [
    (IMAGE, ("a red fox", None)), (CLIP, ("a paper boat", 4)), ("Please draw me a small, quiet picture of a lake",
                                                                ("small, quiet picture of a lake", None)),
    ("Make a logo for a bakery", ("logo for a bakery", None)), ("a red fox", ("a red fox", None)),
    ("Create a video", ("video", None))])
def test_a_model_for_pictures_hears_what_to_show_and_not_the_order(text, told):
    assert router.wish(text) == told


def test_a_clip_lasts_as_long_as_asked_and_never_longer_than_it_can():
    assert recipes.frames("wan") == 33 and recipes.frames("wan", 4) == 65 and recipes.frames("wan", 60) == 81
    assert recipes.frames("sdxl", 4) == 0 and all((recipes.frames("wan", s) - 1) % 4 == 0 for s in range(1, 9))
    asked = recipes.drawing("wan", [Path("a")] * 3, "a boat", recipes.SHAPES[0], Path("b.webp"), 1, frames=65)
    assert asked[asked.index("--video-frames") + 1] == "65"


# ---- Pictures in the main memory ----

def chunk(name: bytes, data: bytes) -> bytes:
    return name + len(data).to_bytes(4, "little") + data + b"\0" * (len(data) % 2)


def clip_of(*frames: bytes) -> bytes:
    body = b"WEBP" + chunk(b"VP8X", bytes(10)) + chunk(b"ANIM", bytes(6)) + b"".join(
        chunk(b"ANMF", bytes(16) + chunk(b"VP8 ", frame)) for frame in frames)
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def test_a_clip_shows_its_first_picture_until_somebody_plays_it():
    first = workspace.still(clip_of(b"first", b"second"))
    assert first == b"RIFF" + (4 + 14).to_bytes(4, "little") + b"WEBP" + chunk(b"VP8 ", b"first")
    assert workspace.still(b"\x89PNG") is None and workspace.still(b"RIFF\0\0\0\0WEBP") is None
    assert workspace.still(clip_of(b"first")[:40]) is None


def test_at_most_eight_pictures_stay_and_none_after_the_app_was_put_away(app, tmp_path):  # noqa: F811
    page = pick(app)
    made = []
    for number in range(10):
        path = tmp_path / f"{number}.png"
        path.write_bytes(b"picture %d" % number)
        made.append(Picture(path, "a fox", "Square 1:1", 5, 1))
        app.control.thread.turns += [Turn("user", IMAGE, aside=True), Turn("assistant", aside=True, made=made[-1])]
    app.sync()
    app.sync()
    assert studio.MOST_MEDIA == 8 and list(page._media_cache) == [one.path for one in made[2:]]
    assert "Show the picture" in {getattr(one, "content", None) for one in inside(page.bubbles[1])}
    asyncio.run(page.bring_back(made[0]))
    assert made[0].path in page._media_cache and len(page._media_cache) == 8
    app.control.desk.release_all()
    app.sync()
    assert not page._media_cache
    assert not [one for bubble in page.bubbles for one in inside(bubble) if isinstance(one, ft.Image)]


def test_a_picture_has_save_and_copy_and_a_clip_also_play(app, tmp_path):  # noqa: F811
    page = pick(app)
    (tmp_path / "a.webp").write_bytes(clip_of(b"first", b"second"))
    made = Picture(tmp_path / "a.webp", "a boat", "Wide 16:9", 60, 1, 4.1)
    app.control.thread.turns += [Turn("user", CLIP, aside=True), Turn("assistant", aside=True, made=made)]
    app.sync()

    def seen() -> list[str]:
        return [one.content for one in inside(page.bubbles[-1]) if isinstance(getattr(one, "content", None), str)]
    assert seen() == ["Play", "Save", "Copy"] and "4 s clip" in words(page.bubbles[-1])
    asyncio.run(page.play(made))
    app.sync()
    assert seen()[0] == "Pause"


# ---- The models ----

@pytest.mark.parametrize("width, columns", [(390, 1), (800, 2), (1300, 3)])
def test_the_cards_stand_in_one_two_or_three_columns(app, width, columns):  # noqa: F811
    app.control.show("studio")
    app.control.state.studio = MODELS
    resize(app, width, 900)
    app.sync()
    face = app.faces["studio"].view
    assert len(face.grid.controls[0].controls) == columns


@pytest.mark.parametrize("device", [Device(3.6, 0), Device(6, 0), Device(8, 4), LAPTOP, BIG, Device(None, None)])
@pytest.mark.parametrize("kind", ["all", "chat", "vision"])
def test_the_first_section_is_never_empty(window, device, kind):  # noqa: F811
    ready, full = window.library.shelf(None, kind, None, device.ram_gb, device.vram_gb)
    assert any(one.kind in ("chat", "vision") for one in ready)
    assert not {one.name for one in ready} & {one.name for one in full}
    assert all(re.match(r"Needs [\d.]+ GB", one.wants) for one in full) and all("tok/s" not in one.pace for one in full)


def test_no_filter_leads_to_an_empty_page(window, demo):  # noqa: F811
    window.open(demo)
    for found in (None, window.found):
        for kind in FILTERS:
            ready, full = window.library.shelf(found, kind, window.where, 32, 16)
            assert ready or full, kind
            assert all(one.wants for one in full)


def test_the_models_open_beside_the_chat_and_lead_back(app):  # noqa: F811
    page = pick(app)
    asyncio.run(page.open_models())
    app.sync()
    space = app.faces["studio"]
    assert space.bar.visible and space.title.value == "Models" and space.view.fit_head.value == "Ready for This Device"
    assert "Full Library (Needs More Memory)" in words(space.view.full_head)
    assert app.control.library.queue == []
    asyncio.run(space.back())
    app.sync()
    assert app.control.state.studio == THREAD and not space.bar.visible


def test_a_desk_without_pages_can_still_let_go(tmp_path):
    assert Desk(lambda: tmp_path, tmp_path, None).release_all() is None
