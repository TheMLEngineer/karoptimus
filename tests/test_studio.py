"""AI Studio without a window: the queue behind `Get`, the tabs behind `Open`, and that only one of them ever holds the
card. Nothing is downloaded and no real model runs. That's what `pytest -m live` and tools/gui_smoke.py are for."""

import asyncio
import contextlib
import dataclasses
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import ROOT
from test_gui_state import demo, until_done, window, window_of  # noqa: F401
from test_runtimes import ENTRIES, EYES, NOMIC, SDXL, WAN, WHISPERS, cache, nothing_held, start  # noqa: F401
from test_worker import new_worker

from karoptimus.engine import gpu_lease, kinds
from karoptimus.engine.gguf_meta import WrongModel
from karoptimus.engine.gpu_lease import born
from karoptimus.karo import voice
from karoptimus.karo.worker import WorkerError
from karoptimus.runtime.session import Session
from karoptimus.runtimes import dictation, manager, session
from karoptimus.shells.app import workspace
from karoptimus.shells.app.control import Busy
from karoptimus.shells.app.library import FILTERS, REFERENCE, UNFILTERED, Library, Speeds, size_of
from karoptimus.shells.app.state import DEVICE, THREAD
from karoptimus.shells.app.workspace import Desk, harmless, pieces, plain, save_picture

SMALL = ENTRIES["qwen2.5-0.5b-instruct-q4_k_m"]


@pytest.fixture
def library(tmp_path):
    letters: list[dict] = []
    made = Library(lambda: tmp_path / "models", Speeds(tmp_path / "speeds.json"), letters.append,
                   tmp_path / "own.json", runs=lambda modality: True)
    made.letters = letters
    yield made
    made.close()


def ended(library: Library) -> None:
    until = time.monotonic() + 10
    while library.queue and time.monotonic() < until:
        time.sleep(0.005)
    assert not library.queue


def put(entry: dict, folder: Path) -> list[Path]:
    """The files of a model, empty but as long as the list says. Windows would write every zero of them, 130 GB in
    one test, unless a file is marked as sparse. Then it stores none, as Linux and macOS do."""
    parts = manager.parts(entry, folder)
    for part in parts:
        part.target.parent.mkdir(parents=True, exist_ok=True)
        part.target.touch()
        if os.name == "nt":
            subprocess.run(["fsutil", "sparse", "setflag", str(part.target)], check=True, capture_output=True)
        with part.target.open("r+b") as file:
            file.seek(part.order.size - 1)
            file.write(b"\0")
    return [part.target for part in parts]


# ---- No dead ends ----

def test_no_card_sends_anybody_to_a_terminal():
    """The old app had guides with steps for ComfyUI and a terminal. Now there's only Get, and it does all of it."""
    text = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "karoptimus/shells/app").glob("*.py")).lower()
    for old in ("show me how", "comfyui", "open a terminal", "git clone", "step 1", "copy these"):
        assert old not in text, old


def test_every_card_has_an_engine_that_runs_here(window, demo):  # noqa: F811
    window.open(demo)
    window.set_unfiltered(True)
    window.library._runs, window.library._can = lambda modality: modality in ("chat", "code", "reasoning"), {}
    fit, large = window.library.discover(window.found)
    assert fit and {manager.modality_of(ENTRIES[one.name]) for one in [*fit, *large]} <= {"chat", "code", "reasoning"}
    window.library._runs, window.library._can = lambda modality: False, {}
    assert window.library.discover(window.found) == ([], []) and window.library.three(window.found) == []


# ---- Discover ----

def looked(window) -> None:  # noqa: F811
    """The look at the main memory comes as a letter."""
    until = time.monotonic() + 10
    while window.where is None and time.monotonic() < until:
        window.deliver()
        time.sleep(0.005)
    assert window.where


def test_what_runs_smoothly_and_what_may_run_slowly(window, demo):  # noqa: F811
    window.open(demo)
    looked(window)
    fit, slow = window.library.discover(window.found, where=window.where)
    assert fit and all(one.wants_gb <= one.free_gb and not one.slow and not one.why_slow for one in fit)
    assert slow and all(one.slow and one.pace for one in slow)
    assert all(one.why_slow or one.wants_gb <= one.free_gb for one in slow)
    assert not {one.name for one in fit} & {one.name for one in slow}
    assert all(one.best_for.startswith("Best for") and one.licence and one.size_gb > 0 for one in [*fit, *slow])
    assert slow == sorted(slow, key=lambda one: one.needs_gb)


@pytest.mark.parametrize("speed_was_measured", [True, False])
def test_a_phone_sees_its_models_right_after_a_quick_check(window, demo, speed_was_measured):  # noqa: F811
    """16 GB, 85%, not plugged in. In version 1.2.4 this page said "First a Quick Check" for ever."""
    window.open(demo)
    report = json.loads(json.dumps(window.state.mine.report))
    report["machine"] |= {"gpus": [], "ram_gb": 16.0}
    values = {"RAM-05": {"free_gb": 5.15}, "RAM-04": {"measured_gb_s": 31.0} if speed_was_measured else {}}
    told = [{**test, "metrics": []} for test in report["tests"] if test["id"] not in (*values, "AI-01", "VRAM-01")]
    told += [{**told[0], "id": name, "metrics": [{"name": key, "value": value, "unit": "x"}
                                                 for key, value in found.items()]} for name, found in values.items()]
    window.state.match, window.state.mine = None, dataclasses.replace(window.state.mine, report=report | {
        "tests": told})
    window.find_ai()
    fit, slow = window.library.discover(window.found, where=window.where)
    assert {"qwen3-1.7b-q4_k_m", REFERENCE} <= {one.name for one in fit}
    assert slow and not {one.name for one in fit} & {one.name for one in slow}
    assert all(one.pace == "Speed after first use" for one in fit)
    assert speed_was_measured or not any("tok/s" in one.pace for one in [*fit, *slow] if one.kind != "audio")


def test_no_model_is_hidden_because_it_is_large_or_slow(window, demo):  # noqa: F811
    """People choose for themselves. Every model of the list with an engine here has a button."""
    window.open(demo)
    window.set_unfiltered(True)
    for free in (0.1, 2.0, 6.0, 12.0, 24.0, 96.0):
        window.found["fast_memory_free_gb"] = free
        for one in window.found["candidates"]:
            one["fits"] = one["weights_gb"] + one["kv_gb"] + one.get("eyes_gb", 0) + 1 <= free
            one["forecast_tok_s"] = min(one["forecast_tok_s"], 9.0) if one["model"].startswith("gemma") else \
                one["forecast_tok_s"]
        for one in window.found["companions"]:
            one["fits"] = one["needs_gb"] + 1 <= free
        fit, slow = window.library.discover(window.found, where=window.where)
        shown = {one.name for one in [*fit, *slow]}
        assert shown == {name for name, entry in ENTRIES.items() if manager.modality_of(entry)
                         and entry.get("list") != "research"}, free
        assert all(one.slow for one in [*fit, *slow] if one.wants_gb > free + 0.01)
        assert {one.name for one in slow} >= {name for name in shown if name.startswith("gemma") and "files" not in
                                              ENTRIES[name]}


def test_download_anyway_still_stops_at_a_full_drive(window, demo, monkeypatch):  # noqa: F811
    from karoptimus.runtime import room
    from karoptimus.shells.app.library import NoRoom
    window.open(demo)
    slow = window.library.discover(window.found)[1][-1]
    monkeypatch.setattr(room, "room", lambda folder: room.Room(slow.size_gb + 2, 500.0))
    with pytest.raises(NoRoom, match="GB of room"):
        window.before_get(slow.name)


def test_the_strip_below_the_report_is_diverse(window, demo):  # noqa: F811
    window.open(demo)
    three = window.library.three(window.found)
    assert len(three) == 3 and len({one.name for one in three}) == 3 and three[0].kind == "chat"
    assert three[1].kind in ("code", "reasoning") and three[2].kind in ("image", "video", "audio", "vision")


def test_each_filter_shows_its_kind_only(window, demo):  # noqa: F811
    window.open(demo)
    for key in FILTERS:
        fit, large = window.library.discover(window.found, key, window.where)
        for one in [*fit, *large]:
            entry = ENTRIES[one.name]
            assert key == "all" or key in (entry.get("kinds") or [entry["kind"]]) and one.kind == key
    assert window.library.discover(window.found, UNFILTERED) == ([], [])
    window.set_unfiltered(True)
    assert all(one.unfiltered for one in window.library.discover(window.found, UNFILTERED)[0])


def test_every_kind_has_one_line():
    assert set(kinds.BEST_FOR) >= set(FILTERS) - {"all"}
    assert all(line.startswith("Best for ") and len(line) < 60 for line in kinds.BEST_FOR.values())


def test_a_speed_is_measured_here_or_called_a_forecast(tmp_path, window, demo):  # noqa: F811
    window.open(demo)
    name = window.library.three(window.found)[0].name
    assert window.library.three(window.found)[0].pace.startswith("~")
    window.library.speeds.note(name, 48.6)
    assert window.library.three(window.found)[0].pace == "49 tok/s"
    again = Speeds(window._folder.with_name("speeds.json"))
    again.note("a", None)
    assert again.told(name, "chat") == "49 tok/s" and again.told("a", "chat") is None
    again.note("p", 15.7)
    assert (again.told("p", "image"), again.told("p", "audio")) == ("16 s / image", "16× real-time")
    (tmp_path / "broken.json").write_text("[1]")
    assert Speeds(tmp_path / "broken.json").told("p", "image") is None


# ---- Get ----

def test_get_fetches_one_after_the_other_and_tells_how_far(library):
    began = []

    def fetch(entry, folder, go_on, say, metered):
        began.append(entry["id"])
        assert sum(one.now for one in library.queue) == 1
        say(5, 10)
        put(entry, folder)
        return SimpleNamespace(status="ok", detail="")
    library._fetch = fetch
    library.get(SMALL["id"])
    library.get(SDXL["id"])
    library.get(SMALL["id"])            # pressed twice
    ended(library)
    assert began == [SMALL["id"], SDXL["id"]]
    assert [letter["kind"] for letter in library.letters] == ["getting", "got"] * 2
    library.look_again()
    assert {SMALL["id"], SDXL["id"]} <= library.here


def test_cancel_ends_one_and_not_the_next(library):
    inside = threading.Event()

    def fetch(entry, folder, go_on, say, metered):
        inside.set()
        while entry["id"] == SMALL["id"]:
            go_on()
            time.sleep(0.005)
        return SimpleNamespace(status="ok", detail="")
    library._fetch = fetch
    library.get(SMALL["id"])
    library.get(SDXL["id"])
    assert inside.wait(10) and library.getting(SMALL["id"]) and library.active
    library.cancel(SMALL["id"])
    assert library.getting(SMALL["id"]) is None
    ended(library)
    assert [letter["status"] for letter in library.letters] == ["stopped", "ok"]


def test_a_check_of_the_hardware_pauses_a_download(library):
    begun = []

    def fetch(entry, folder, go_on, say, metered):
        begun.append(True)
        while len(begun) == 1:
            go_on()
            time.sleep(0.005)
        return SimpleNamespace(status="ok", detail="")
    library._fetch = fetch
    library.get(SMALL["id"])
    while not begun:
        time.sleep(0.005)
    library.pause()
    until = time.monotonic() + 10
    while library.queue[0].now and time.monotonic() < until:
        time.sleep(0.005)
    assert library.paused and len(begun) == 1 and library.getting(SMALL["id"])
    library.go_on()
    ended(library)
    assert len(begun) == 2 and library.letters[-1]["status"] == "ok"


def test_an_error_stops_one_download_and_not_the_queue(library):
    def fetch(entry, folder, go_on, say, metered):
        if entry["id"] == SMALL["id"]:
            raise OSError("the cable")
        return SimpleNamespace(status="ok", detail="")
    library._fetch = fetch
    library.get(SMALL["id"])
    library.get(SDXL["id"])
    ended(library)
    assert [letter["status"] for letter in library.letters] == ["refused", "ok"]


def test_news_of_a_download_become_words(window):  # noqa: F811
    window.mail.put({"kind": "got", "name": SDXL["id"], "status": "corrupt", "detail": "sha256"})
    window.deliver()
    assert window.state.message == "SDXL 1.0 arrived damaged, so it was thrown away. Tap Get to fetch it again."
    window.mail.put({"kind": "got", "name": SDXL["id"], "status": "ok", "detail": ""})
    window.deliver()
    assert window.state.toasts == ["SDXL 1.0 is ready."] and window.state.message == ""     # the old trouble is over


# ---- My Models ----

def test_installed_models_and_delete(library, tmp_path):
    files = put(SMALL, tmp_path / "models")
    library.look_again()
    found = library.installed()
    assert [one.name for one in found] == [SMALL["id"]] and found[0].note and found[0].size_gb > 0.4
    assert library.delete(SMALL["id"]) == SMALL["size_bytes"] and not files[0].exists() and library.installed() == []


def test_an_uninstall_tells_what_it_frees_and_frees_it(library, tmp_path, cache):  # noqa: F811
    """Weights, eyes, the rest of a broken download, and the engine that nobody else needs."""
    engine = cache / "runtimes/sd"
    engine.mkdir(parents=True)
    (engine / "sd-cli").write_bytes(b"x" * 1000)
    put(EYES, tmp_path / "models")
    put(SDXL, tmp_path / "models")
    put(WAN, tmp_path / "models")
    library.look_again()
    eyes = library.frees(EYES["id"])
    assert eyes == EYES["size_bytes"] + EYES["eyes"]["size_bytes"] == library.delete(EYES["id"])
    assert library.frees(WAN["id"]) == library.delete(WAN["id"]) and engine.is_dir()        # the other one needs it
    assert library.frees(SDXL["id"]) == size_of(SDXL) + 1000 == library.delete(SDXL["id"])
    assert not engine.exists() and library.installed() == [] and library.free_gb > 0
    assert not [path for path in (tmp_path / "models").rglob("*") if path.is_file()]


def test_a_stopped_download_can_be_resumed_or_removed(library, tmp_path):
    folder = tmp_path / "models"
    folder.mkdir()
    rest = folder / (manager.parts(SMALL, folder)[0].target.name + ".part")
    rest.write_bytes(b"x" * 5000)
    library.look_again()
    (one,) = library.installed()
    assert one.begun and one.note == "Download not finished" and library.begun(SMALL["id"])
    assert not library.is_ready(SMALL["id"]) and library.frees(SMALL["id"]) == 5000
    assert library.delete(SMALL["id"]) == 5000 and not rest.exists() and not library.begun(SMALL["id"])


def test_two_models_share_a_file_and_the_second_keeps_it(library, tmp_path):
    models = [entry for entry in ENTRIES.values() if manager.modality_of(entry) in ("image", "video")]
    for entry in models:
        put(entry, tmp_path / "models")
    library.look_again()
    for entry in models:
        kept = library.needed_elsewhere(entry["id"])
        library.delete(entry["id"])
        assert all(path.exists() for path in kept)
    left = [path.name for path in (tmp_path / "models").rglob("*") if path.is_file()]
    assert left == ["Qwen3-4B-Instruct-2507-Q4_K_M.gguf"]     # it helps one to draw, and it's a chat model too
    library.look_again()
    library.delete("qwen3-4b-instruct-2507-q4_k_m")
    assert not [path for path in (tmp_path / "models").rglob("*") if path.is_file()]


def test_a_file_of_the_person_is_never_deleted(library, tmp_path, monkeypatch):
    from karoptimus.shells.app import library as module
    mine = tmp_path / "Mine-7B.gguf"
    mine.write_bytes(b"GGUF")
    with pytest.raises(WrongModel):
        library.add_own(mine)
    monkeypatch.setattr(module, "read_header", lambda path: SimpleNamespace(shape=SimpleNamespace(layers=32)))
    name = library.add_own(mine)
    assert library.installed()[0].own and json.loads((tmp_path / "own.json").read_text()) == [str(mine)]
    again = Library(library._folder, library.speeds, print, tmp_path / "own.json", runs=lambda modality: True)
    assert name in again.entries
    assert library.delete(name) == 0 and mine.exists() and name not in library.entries
    assert json.loads((tmp_path / "own.json").read_text()) == []


# ---- Open: only one of them holds the card ----

@pytest.fixture
def desk(tmp_path, start):  # noqa: F811
    def make(entry, made, folder):
        if entry["id"] == SDXL["id"]:
            room = session.Studio(entry, made, folder, start)
        elif entry["id"] == WHISPERS["id"]:
            room = session.Dictation(entry, made, folder, start)
        elif entry["id"] == NOMIC["id"]:
            room = session.Search(entry, folder, new_worker)
        else:
            room = session.Chat(entry, folder, new_worker)
        room.arbiter._held = nothing_held
        return room
    made = Desk(lambda: tmp_path / "models", tmp_path / "made", Speeds(tmp_path / "speeds.json"), make=make)
    yield made
    made.close_all()


def test_open_loads_nothing(desk):
    tabs = [desk.open(entry) for entry in (SMALL, SDXL, WHISPERS, EYES)]
    assert [tab.modality for tab in tabs] == ["chat", "image", "audio", "vision"]
    assert set(manager.MODALITIES.values()) == set(manager.NAMES) and "embed" in manager.MODALITIES
    assert all(not tab.loaded and tab.held_gb == 0.0 for tab in tabs) and not gpu_lease.loaded()
    assert desk.open(SDXL) is tabs[1] and len(desk.tabs) == 4


def test_two_that_fit_side_by_side_both_stay(desk, tmp_path, monkeypatch):
    monkeypatch.setattr(gpu_lease.ROUTER, "_usable", lambda: 20_000)
    (tmp_path / "talk.wav").write_bytes(b"RIFF")
    board, ear = desk.open(SDXL), desk.open(WHISPERS)
    assert asyncio.run(desk.draw(board, "A red fox")) and asyncio.run(desk.listen(ear, tmp_path / "talk.wav"))
    desk.look()
    assert board.loaded and ear.loaded
    desk.release_all()
    assert not board.loaded and not ear.loaded and gpu_lease.ROUTER.used_vram_mb == 0


def test_a_picture_a_recording_and_the_card_is_free_again(desk, tmp_path, monkeypatch):
    monkeypatch.setattr(gpu_lease.ROUTER, "_usable", lambda: 6_000)
    (tmp_path / "talk.wav").write_bytes(b"RIFF")
    board, ear = desk.open(SDXL), desk.open(WHISPERS)
    assert asyncio.run(desk.draw(board, "A red fox")) and board.loaded and board.egress["status"] == "OK"
    assert board.egress["external_connections"] == 0 and not board.busy and board.preview is None
    painter = board.room.arbiter.pid
    assert asyncio.run(desk.listen(ear, tmp_path / "talk.wav")) and ear.room.transcripts[-1].text == "Hello world."
    assert desk.look() and not board.loaded and ear.loaded and born(painter) is None     # the first had to go
    asyncio.run(desk.free_all())
    assert ear.held_gb == 0.0 and not ear.loaded and not gpu_lease.loaded()
    assert Speeds(tmp_path / "speeds.json").told(SDXL["id"], "image")
    assert Speeds(tmp_path / "speeds.json").told(WHISPERS["id"], "audio") is None      # 9 s are too short to say


def test_the_person_finds_a_text_by_its_meaning(desk, tmp_path):
    folder = tmp_path / "notes"
    folder.mkdir()
    (folder / "garden.md").write_text("The tomatoes need water every morning.")
    (folder / "bank.txt").write_text("The loan ends in the spring.")
    (folder / "picture.png").write_bytes(b"\0\1")
    tab = desk.open(NOMIC)
    assert tab.modality == "embed" and not asyncio.run(desk.find(tab, "  "))
    assert asyncio.run(desk.read(tab, [folder])) and tab.loaded and tab.egress["status"] == "OK"
    assert asyncio.run(desk.find(tab, "tomatoes")) and tab.room.hits[0].file.name == "garden.md"
    assert not asyncio.run(desk.read(tab, [folder])) and "Nothing new" in tab.error
    asyncio.run(desk.free(tab))
    assert not gpu_lease.loaded() and len(tab.room.read_files) == 2     # the card is free, and the search goes on
    assert asyncio.run(desk.find(tab, "loan")) and tab.room.hits[0].file.name == "bank.txt"
    assert Speeds(tmp_path / "speeds.json").told(NOMIC["id"], "embed").endswith("passages / s")


def test_stop_ends_an_engine_that_does_not_listen(desk, monkeypatch):
    """A large model may read a long question for minutes. Then its worker is ended, and the card is free."""
    monkeypatch.setattr(workspace, "STOP_WITHIN_S", 0.3)
    tab = desk.open(SMALL)

    async def both():
        asking = asyncio.ensure_future(desk.ask(tab, "slow"))
        while tab.room.arbiter.pid is None:
            await asyncio.sleep(0.02)
        begun = time.monotonic()
        desk.stop(tab)
        assert not await asking and time.monotonic() - begun < 15
    asyncio.run(both())
    assert not tab.busy and not tab.error and not gpu_lease.loaded()


def test_a_health_check_empties_the_card_first(window, desk):  # noqa: F811
    window.desk = desk
    board = desk.open(SDXL)
    asyncio.run(desk.draw(board, "A red fox"))
    worker = board.room.arbiter.pid
    assert born(worker) is not None
    asyncio.run(window.run("l1"))
    assert born(worker) is None and not board.loaded and board.held_gb == 0.0 and not gpu_lease.loaded()
    until_done(window)


def test_only_one_thing_at_a_time(window, desk):  # noqa: F811
    window.desk = desk
    board, ear = desk.open(SDXL), desk.open(WHISPERS)

    async def both():
        drawing = asyncio.ensure_future(desk.draw(board, "slow"))
        while not board.share:
            await asyncio.sleep(0.02)
        assert not await desk.listen(ear, Path("talk.wav")) and "still working" in ear.error
        with pytest.raises(Busy, match="SDXL 1.0 is still working"):
            await window.run("l1")
        desk.stop(board)
        return await drawing
    assert asyncio.run(both()) is False
    assert not board.error and not board.busy           # somebody wanted it, so it isn't an error
    desk._taken = lambda: "A health check is running."
    assert not asyncio.run(desk.draw(board, "A fox")) and board.error == "A health check is running."


def test_what_goes_wrong_is_told_in_words(desk, tmp_path):
    board, ear = desk.open(SDXL), desk.open(WHISPERS)
    assert not asyncio.run(desk.draw(board, "memory")) and "smaller model" in board.error
    assert not asyncio.run(desk.listen(ear, tmp_path / "notes.txt")) and ".wav" in ear.error
    assert plain(WorkerError("too little memory free for it")).startswith(f"This {DEVICE} has too little memory")
    assert plain(WorkerError("")) == "WorkerError"
    assert plain(WorkerError("DoesNotFit: the chat alone needs 3 GB of main memory, and only 1 GB are free now")
                 ).startswith(f"This {DEVICE} has too little memory")


def test_closing_a_tab_and_deleting_its_model(window, desk, tmp_path):  # noqa: F811
    window.desk = desk
    put(SDXL, tmp_path / "models")
    window.library.look_again()
    board = window.open_model(SDXL["id"])
    assert (window.state.space, window.state.studio) == ("studio", THREAD)
    assert window.thread.pinned == SDXL["id"]
    asyncio.run(desk.draw(board, "A red fox"))
    worker = board.room.arbiter.pid
    asyncio.run(window.uninstall(SDXL["id"]))
    assert born(worker) is None and desk.tabs == [] and window.thread.pinned == "" and not gpu_lease.loaded()
    assert window.library.installed() == [] and "Uninstalled" in window.state.toasts[-1]
    assert not [path for path in (tmp_path / "models").rglob("*") if path.is_file()]
    fit, slow = window.library.discover({"candidates": [], "companions": [], "fast_memory_free_gb": 1.0})
    assert (fit, slow) == ([], []) and not window.library.is_ready(SDXL["id"])          # so its card says Get again


# ---- What a tab shows ----

def test_programs_stand_apart_from_words():
    text = "Here it is:\n```python\nprint(1)\n```\nDone."
    assert pieces(text) == [("", "Here it is:"), ("python", "print(1)"), ("", "Done.")]
    assert pieces("```\nstill being wri") == [("code", "still being wri")]
    assert pieces("only words") == [("", "only words")] and pieces("") == []


def test_an_answer_never_makes_the_window_fetch_a_picture():
    assert "![" not in harmless("![x](https://example.com/a.png) and ! [y](https://example.com/b.png)")


def test_a_saved_picture_replaces_nothing(tmp_path):
    made = tmp_path / "a-fox.png"
    made.write_bytes(b"one")
    first = save_picture(made, tmp_path / "Pictures")
    assert first == tmp_path / "Pictures/KarOptimus/a-fox.png" and save_picture(made, tmp_path / "Pictures") == first
    made.write_bytes(b"two")
    assert save_picture(made, tmp_path / "Pictures").name == "a-fox-2.png" and first.read_bytes() == b"one"


def test_old_pictures_go_and_new_ones_stay(desk, monkeypatch):
    import os
    desk.made.mkdir()
    old, new = desk.made / "old.png", desk.made / "new.png"
    old.write_bytes(b"x")
    new.write_bytes(b"x")
    os.utime(old, (1_000_000, 1_000_000))
    desk.tidy()
    assert not old.exists() and new.exists()


def test_the_words_on_the_shield_are_measured():
    """"0 bytes sent online" stands on every workspace, so it has to come from the proof and not from a wish."""
    badge = (ROOT / "karoptimus/shells/app" / "space.py").read_text(encoding="utf-8")
    assert "0 bytes sent online" in badge and 'proof["status"] != "OK"' in badge and workspace.KEEP_DAYS == 7
    for file in ("studio.py", "karo_view.py"):
        text = (ROOT / "karoptimus/shells/app" / file).read_text(encoding="utf-8")
        assert "0 bytes sent online" not in text
        assert re.search(r"shield\.show\(.*fetching\(\), (proof|state\.egress)", text)


def test_what_the_app_asks_for_never_pushes_the_first_answer_off_the_screen():
    """On a phone the card is taller than the answer. The page follows the newest line, but not this one."""
    text = (ROOT / "karoptimus/shells/app" / "studio.py").read_text(encoding="utf-8")
    assert "self.calibration.show(asks)" in text
    assert "self.scroll.auto_scroll = not turns, bool(turns) and not asks" in text


# ---- Quiet lines, and what My Models leaves out ----

def test_my_models_shows_no_parts_of_the_app(library, tmp_path):
    for name in (voice.NAME, dictation.BASE, SMALL["id"]):
        put(library.entries[name], tmp_path / "models")
    library.look_again()
    assert [one.name for one in library.installed()] == [SMALL["id"]]
    assert library.parts_here == sorted([voice.NAME, dictation.BASE])       # for Karo Voice & Storage


def slow_line(library):
    """A download with an open line, until it's told to rest."""
    opened, closed = threading.Event(), threading.Event()

    def fetch(entry, folder, go_on, say, metered):
        closed.clear()
        opened.set()
        try:
            while True:
                go_on()
                time.sleep(0.002)
        finally:
            closed.set()
    library._fetch = fetch
    library.get(SMALL["id"])
    assert opened.wait(10)
    return opened, closed


def test_a_download_lets_go_of_its_line_before_an_ai_works(library):
    opened, closed = slow_line(library)
    session = Session(library)
    with session.ai("Karo"):
        assert closed.is_set() and library.paused and library.getting(SMALL["id"])
        opened.clear()
        with session.ai("Karo's voice"):
            pass
        assert library.paused and not opened.wait(0.1)          # the outer one still wants quiet
    assert opened.wait(10) and not library.paused
    library.cancel(SMALL["id"])
    ended(library)


def test_the_downloads_go_on_after_an_error(library):
    opened, _ = slow_line(library)
    session = Session(library)
    opened.clear()
    with pytest.raises(WorkerError), session.ai("Studio"):
        raise WorkerError("it broke")
    assert opened.wait(10) and not library.paused
    library.cancel(SMALL["id"])
    ended(library)


def test_the_studio_asks_for_quiet_around_its_work(tmp_path):
    order = []

    @contextlib.contextmanager
    def resting(who, stop):
        assert stop == room.stop
        order.append(f"{who} rests")
        yield
        order.append(f"{who} goes on")
    room = SimpleNamespace(arbiter=SimpleNamespace(pid=None, held_gb=lambda: 0.0),
                           proof=lambda: SimpleNamespace(document=lambda: {"status": "OK"}), stop=print)
    desk = Desk(lambda: tmp_path, tmp_path / "made", Speeds(tmp_path / "s.json"), resting=resting)
    tab = workspace.Tab("a", "A", "text", room)
    asyncio.run(desk._work(tab, "Thinking", lambda: order.append("works")))
    assert order == ["A rests", "works", "A goes on"]
