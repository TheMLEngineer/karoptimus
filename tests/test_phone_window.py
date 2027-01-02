"""What a phone does differently behind the window. An Android app starts no other program, so runs and Karo work inside
it. It may leave the Wi-Fi, and it may leave the screen. None of that needs a phone here."""

import asyncio
import contextlib
import json
import os
import socket
import threading
import time
from functools import partial
from types import SimpleNamespace

import flet as ft
import pytest
from test_downloader import DATA, get, left, plenty, server  # noqa: F401
from test_gui_state import demo, pretend, until_done, window, words_of  # noqa: F401

from karoptimus.engine.gpu_lease import CardNotFree, GPULeaseArbiter, born, evict, lease_path
from karoptimus.karo import egress, session, worker
from karoptimus.karo.worker import Inside, WorkerDied, WorkerError
from karoptimus.runtime import cancel
from karoptimus.shells import cli as main
from karoptimus.shells.app import jobs, lessons, library, theme
from karoptimus.shells.app import karo_view as karo_face
from karoptimus.shells.app.control import Control, NoRoom
from karoptimus.shells.app.jobs import CANCELLED, InnerJob, Job
from karoptimus.shells.app.main import App
from karoptimus.shells.app.state import Line

# ---- A run in a thread ----

def finish(job, letters: list) -> dict:
    job.wait(30)
    assert not job.running and letters[-1]["kind"] == "done" and {letter["job"] for letter in letters} == {job.number}
    return letters[-1]


def test_a_command_in_a_thread_tells_the_same_as_a_process(tmp_path):
    arguments = ["setup", "--report", str(tmp_path / "none.zip")]
    ends = []
    for kind in (InnerJob, Job):
        letters = []
        ends.append(finish(kind(arguments, letters.append), letters))
    inner, outer = ({key: value for key, value in end.items() if key not in ("job", "error")} for end in ends)
    assert inner == outer and inner["code"] == 4 and "none.zip" in inner["result"]["error"]


def test_news_and_result_of_a_command_in_a_thread(monkeypatch):
    def work(arguments):
        arguments.lines.say("ready")
        arguments.lines.test("GPU-01", "Checked GEMM", 1, 14)
        arguments.lines.look("cpu", {"throttle": []})
        main._say(arguments, "for people", {"for": "programs"})
        return 1
    monkeypatch.setattr(main, "set_up", work)
    letters = []
    done = finish(InnerJob(["setup", "--report", "x"], letters.append), letters)
    assert [letter["kind"] for letter in letters] == ["say", "test", "telemetry", "done"]
    assert (done["code"], done["result"]) == (1, {"for": "programs"})


def test_cancelling_a_thread_cleans_up_and_judges_nothing(monkeypatch):
    tidied, ready = [], threading.Event()

    def work(arguments):
        try:
            ready.set()
            while True:
                cancel.check()          # as every test, every download and every answer does
                time.sleep(0.01)
        finally:
            tidied.append(True)
    monkeypatch.setattr(main, "set_up", work)
    letters = []
    job = InnerJob(["setup", "--report", "x"], letters.append)
    assert ready.wait(20)
    job.cancel()
    job.cancel()        # twice does no harm
    done = finish(job, letters)
    assert (done["code"], done["result"], tidied) == (CANCELLED, None, [True])
    job.cancel()        # and neither does one that comes too late


def test_a_wrong_command_ends_too(capsys):
    letters = []
    assert finish(InnerJob(["dance"], letters.append), letters)["code"] == 4


def test_only_a_system_without_processes_gets_threads(monkeypatch):
    made = []
    monkeypatch.setattr(jobs, "Job", lambda *asked: made.append("process"))
    monkeypatch.setattr(jobs, "InnerJob", lambda *asked: made.append("thread"))
    for processes in (True, False):
        monkeypatch.setattr(jobs, "system", SimpleNamespace(PROCESSES=processes))
        jobs.start(["pulse"], print)
    assert made == ["process", "thread"]


# ---- Karo inside the program ----

class Model:
    def __init__(self, path, context):
        if path.name == "missing":
            raise RuntimeError("it doesn't fit")
        self.closed = False

    def about(self):
        return {"layers": 0}

    def count(self, text):
        return len(text.split())

    def close(self):
        self.closed = True

    def answer(self, messages, most, say):
        asked = messages[-1]["content"]
        if "leave" in asked:
            socket.create_connection(("192.0.2.1", 9), timeout=0.1)
        if "write" in asked:
            with open("letter.txt", "w", encoding="utf-8"):
                pass
        while "slow" in asked:
            say(".")
            time.sleep(0.01)
        say(asked)
        return (1, 2), asked


@pytest.fixture
def karo():
    made = Inside(make=Model)
    yield made
    made.kill()


def ask(karo, words: str) -> str:
    return karo.answer([{"content": words}], 1, lambda: None, lambda piece: None)[1]


def test_karo_answers_without_a_process(karo):
    heard = []
    assert karo.pid == os.getpid() and karo.load("x") == {"layers": 0} and karo.count("three small words") == 3
    assert karo.answer([{"content": "hello"}], 1, lambda: None, heard.append) == ((1, 2), "hello")
    assert heard == ["hello"]
    with pytest.raises(WorkerError, match="doesn't fit"):
        karo.load("missing")
    with pytest.raises(WorkerError, match="no model"):
        karo.count("x")


def test_the_door_is_closed_while_karo_works_and_only_then(karo, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    karo.load("x")
    with pytest.raises(egress.ZeroEgressViolationError):
        ask(karo, "leave")
    with pytest.raises(WorkerError, match="writes no files"):
        ask(karo, "write")
    assert not egress._State.closed
    (tmp_path / "report.zip").write_text("the person exports a report between two questions")
    proof = karo.watcher.proof()
    assert proof.plants_caught and proof.status == "FAIL" and proof.refused == 1


def test_an_honest_conversation_is_proven(karo):
    karo.load("x")
    ask(karo, "hello")
    proof = karo.watcher.proof()
    assert (proof.status, proof.external_connections, proof.plants_caught) == ("OK", 0, True)


def test_unloading_in_the_middle_of_an_answer(karo):
    karo.load("x")
    model, ended = karo._server._model, []

    def talk():
        with contextlib.suppress(WorkerDied):
            ask(karo, "slow")
        ended.append(True)
    talking = threading.Thread(target=talk)
    talking.start()
    time.sleep(0.1)
    karo.kill()
    talking.join(10)
    assert ended and model.closed and not karo.alive and karo.watcher.ended
    with pytest.raises(WorkerDied):
        karo.count("x")


def test_nobody_ends_the_program_itself():
    """The file names this very program, because Karo lives in it. Ending that would close the app."""
    lease_path().parent.mkdir(parents=True)
    lease_path().write_text(json.dumps({"pid": os.getpid(), "born": born(os.getpid())}))
    with pytest.raises(CardNotFree, match="Unload"):
        evict(held=lambda pid: 0.0)


def test_the_lease_works_with_a_karo_inside():
    lease = GPULeaseArbiter(lambda: Inside(make=Model), held=lambda pid: None)
    with lease.use() as inside:
        inside.load("x")
    assert lease.pid == os.getpid() and lease_path().exists()
    assert lease.unload() is None and lease.pid is None and not lease_path().exists()
    assert evict(held=lambda pid: None) is False
    lease.close()


def test_the_worker_that_fits_the_system(monkeypatch):
    from karoptimus.adapters import here
    monkeypatch.setattr(worker, "Worker", lambda watch_me: "process")
    monkeypatch.setattr(worker, "Inside", lambda watch_me: "inside")
    assert worker.new_worker() == "process"
    monkeypatch.setattr(here.system, "PROCESSES", False)
    assert worker.new_worker() == "inside"


@pytest.mark.parametrize("free_gb, model", [(8.0, session.SMALL), (3.5, session.SMALL), (3.4, session.TINY),
                                            (0.0, session.TINY)])
def test_karos_model_on_a_phone(free_gb, model):
    assert session.choose(None, lambda name: None, free_gb) == (model, None)
    assert session.choose(None, lambda name: None) == (session.SMALL, None)     # a computer never takes the tiny one


# ---- Wi-Fi and room ----

def test_leaving_the_wifi_stops_the_download_and_keeps_the_part(server, plenty, tmp_path):  # noqa: F811
    server.plan, on_wifi = ["cut"], [False, True]       # metered? No at the start, yes after the line broke
    done = get(server, tmp_path, metered=lambda: on_wifi.pop(0))
    assert done.status == "metered" and "costs money" in done.detail
    assert left(tmp_path) == ["model.gguf.meta.json", "model.gguf.part"] and len(server.asked) == 1
    done = get(server, tmp_path, metered=lambda: False)
    assert done.status == "ok" and done.path.read_bytes() == DATA and done.resumed_at


@pytest.fixture
def phone_window(tmp_path, demo):  # noqa: F811
    line = SimpleNamespace(costs=False)
    made = Control(tmp_path / "runs", pretend(f"demo={demo}"), tmp_path / "models", free_card_gb=lambda: None,
                   free_phone_gb=lambda: 5.0, metered=lambda: line.costs,
                   library=partial(library.Library, runs=lambda modality: True))
    made.line = line
    yield made
    made.close()


def test_the_window_asks_before_it_uses_mobile_data(phone_window, monkeypatch):
    name = phone_window.karo_model()[0]
    assert name == session.SMALL and phone_window.before_get(name) is None
    phone_window.line.costs = True
    told = phone_window.before_get(name)
    assert "Wi-Fi" in told and "1.3 GB" in told
    monkeypatch.setattr(library, "enough_for", lambda folder, size: "1.3 GB need 3.9 GB of room")
    with pytest.raises(NoRoom, match=r"3\.9 GB"):
        phone_window.before_get(name)


@pytest.mark.parametrize("agreed", [False, True])
def test_a_yes_to_mobile_data_reaches_the_download(phone_window, agreed):
    phone_window.line.costs = True
    asked = threading.Event()

    def fetch(entry, folder, go_on, say, metered):
        fetch.metered = metered()
        asked.set()
        return SimpleNamespace(status="metered" if fetch.metered else "ok", detail="it costs")
    phone_window.library._fetch = fetch
    phone_window.get(session.SMALL, metered_ok=agreed)
    assert asked.wait(10) and fetch.metered is not agreed


def test_the_command_line_refuses_mobile_data_without_a_yes(monkeypatch, tmp_path, capsys):
    from karoptimus.adapters import here
    from karoptimus.adapters.shared import models
    monkeypatch.setattr(here, "metered", lambda: True)
    monkeypatch.setattr(models, "folder", lambda: tmp_path)
    seen = []

    def fetch(order, target, metered, **_):
        seen.append(metered())
        return SimpleNamespace(status="metered" if metered() else "ok", detail="it costs", path=target,
                               received=0)
    monkeypatch.setattr(main.downloader, "fetch", fetch)
    assert main.main(["fetch", "qwen3-1.7b-q4_k_m"]) == 4 and "--metered-ok" in capsys.readouterr().err
    assert main.main(["fetch", "qwen3-1.7b-q4_k_m", "--metered-ok"]) == 0 and seen == [True, False]


# ---- Off the screen ----

def test_a_run_ends_when_the_app_leaves_the_screen_and_a_download_goes_on(phone_window):
    phone_window._command = pretend("wait")
    ended = threading.Event()

    def fetch(entry, folder, go_on, say, metered):
        while not ended.wait(0.01):
            go_on()
        return SimpleNamespace(status="ok", detail="")
    phone_window.library._fetch = fetch
    phone_window.get(session.SMALL)
    phone_window.left_the_screen()
    assert phone_window.library.active and not phone_window.library.paused
    asyncio.run(phone_window.run("l1"))
    phone_window.left_the_screen()
    until_done(phone_window)
    assert "left the screen. Nothing was judged." in phone_window.state.message
    assert phone_window.library.active and not phone_window.library.paused     # it had only waited for the run
    ended.set()
    phone_window.left_the_screen()      # nothing runs, so nothing happens


def test_a_model_that_nobody_can_weigh_is_still_loaded(phone_window):
    phone_window._talk = SimpleNamespace(arbiter=SimpleNamespace(pid=7), close=lambda: None)
    phone_window.state.karo_gb = None
    phone_window.look_at_karo()
    assert phone_window.state.karo_loaded
    phone_window._talk.arbiter.pid = None
    phone_window.look_at_karo()
    assert not phone_window.state.karo_loaded and phone_window.state.karo_gb == 0.0



# ---- Karo's face on a small screen ----

def face_of(window, width):  # noqa: F811
    app = SimpleNamespace(control=window, page=SimpleNamespace(width=width), does=lambda *_: None,
                          run=lambda *_: None, proof=lambda: None, uninstall=None, set_up_now=None)
    return app, karo_face.Karo(app)


@pytest.mark.parametrize("width", [320, 390, 599, 600, 1200, 3840])
def test_the_map_is_never_wider_than_its_card(window, demo, width):  # noqa: F811
    window.open(demo)
    app, face = face_of(window, width)
    face.sync()
    assert lessons.map_width(app) == min(max(240, width - 72), 680)
    row = face.map.content.content.controls[1]
    assert isinstance(row, ft.Row) and row.controls[0].width <= lessons.map_width(app)
    assert row.controls[0].content.fit == ft.BoxFit.CONTAIN


@pytest.mark.parametrize("width", [320, 390, 599, 600, 1200])
def test_a_card_never_squeezes_its_words_beside_buttons_on_a_phone(window, demo, width, monkeypatch):  # noqa: F811
    """In version 1.2.4 the words above the download stood one letter a line, beside its ring and Cancel."""
    window.open(demo)
    monkeypatch.setattr(karo_face, "engine_is_here", lambda: True)
    monkeypatch.setattr(window, "known_karo_model", lambda: (session.SMALL, None))
    app, face = face_of(window, width)
    face.sync()
    assert face.get.visible and isinstance(face.get.content, ft.Column if width < 600 else ft.Row)
    app.page.width = 390 if width >= 600 else 1200          # the window is resized
    face.sync()
    assert isinstance(face.get.content, ft.Row if width < 600 else ft.Column)
    assert any("Get Karo ready" in one for one in words_of(face.get))


def test_the_talk_has_the_screen_to_itself(window, demo):  # noqa: F811
    window.open(demo)
    _, face = face_of(window, 390)
    face.sync()
    assert face.chips.visible and not face.chips.wrap and not face.behind_row.visible and face.voice.visible
    quiet = face.glow()
    window.state.chat += [Line("you", "How is it?"), Line("karo", "All is well.")]
    window.state.asking = True
    face.sync()
    assert not face.chips.visible and face.behind_row.visible
    assert face.based_on.value.startswith("Based on ") and face.based_on.value.endswith(" ›")
    said = "\n".join(words_of(face.root))
    assert "From the report" not in said and "PWR-01" not in said
    assert not any(tone in said for tone in ("Calm", "Direct", "Coach"))
    assert quiet < face.glow()


@pytest.mark.parametrize("light, low, high", [(False, 0.10, 0.22), (True, 0.05, 0.12)])
def test_the_glow_is_faint_and_takes_no_tap(window, demo, light, low, high):  # noqa: F811
    window.open(demo)
    window.state.light = light
    _, face = face_of(window, 390)
    for window.state.asking in (False, True):
        face.sync()
        assert low <= face.glow() <= high
    assert face.mic.face.width == face.mic.face.height == 56 and theme.SAPPHIRE in face.mic.face.gradient.colors


# ---- One window, from a small phone to a large screen ----

SIZES = [(320, 640), (390, 844), (600, 960), (768, 1024), (1200, 800), (1920, 1080), (3840, 2160)]


@pytest.fixture
def app(window, demo):  # noqa: F811
    window.open(demo)
    page = SimpleNamespace(on_error=None, width=390, height=844, theme_mode=None, update=lambda: None,
                           run_task=lambda *_: None, add=lambda *_: None)
    made = App(page, window)
    made.show()
    return made


def resize(app, width: int, height: int) -> None:
    app.page.width, app.page.height = width, height
    app.fit()
    assert app.control.state.trouble == "" or not app.trouble_told.visible, app.control.state.trouble


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_the_studio_opens_on_its_one_page_in_every_size(app, width, height):
    app.control.show("studio")
    resize(app, width, height)
    studio = app.faces["studio"]
    assert not studio.bar.visible and studio.body.content is studio.view.root
    assert studio.view.top.controls[1:] == [studio.view.models, studio.view.new]


def test_a_resized_window_is_drawn_anew_and_a_hair_of_a_change_is_not(app):
    drawn = []
    for face in app.faces.values():
        face.reflow = lambda name=face: drawn.append(name)
    resize(app, 390, 844)
    first = len(drawn)
    for width in (392, 395, 391):
        resize(app, width, 844)
    assert len(drawn) == first
    for width in (610, 780, 1000, 1200, 1400, 1500, 390):       # each step is a new class or far from the last one
        before = len(drawn)
        resize(app, width, 844)
        assert len(drawn) == before + len(app.faces), width


def test_a_large_screen_keeps_the_page_in_its_middle(app):
    """In version 1.2.4 Health stood at the left edge of a window with 1920 points."""
    assert app.room.content.horizontal_alignment == ft.CrossAxisAlignment.STRETCH
    assert app.faces["idle"].root.horizontal_alignment == ft.CrossAxisAlignment.CENTER


def test_the_places_move_from_the_bottom_to_the_side_and_back(app):
    for width, side in ((390, False), (800, True), (1200, True), (390, False)):
        resize(app, width, 844)
        assert (app.side.visible, app.bottom.visible) == (side, not side)
        assert (app.side.content is not None, app.bottom.content is not None) == (side, not side)
    for place in (*app.places.values(), app.gear):              # "AI Studio" in large letters on 320 dp
        assert place.word.no_wrap and place.word.overflow == ft.TextOverflow.VISIBLE and place.word.size == 11


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_every_space_can_be_drawn_at_every_size(app, width, height):
    for space in ("health", "studio", "karo"):
        app.control.show(space)
        resize(app, width, height)
    app.faces["result"].sync()
    assert app.faces["result"].headline.style.size == (26 if width < 600 else 32)


def test_a_card_above_the_field_never_hides_the_last_line(app):
    face, ended = app.faces["karo"], []

    async def to_the_end():
        ended.append(True)
    face.to_the_end = to_the_end
    app.control.state.chat += [Line("you", "How is it?"), Line("karo", "All is well.")]
    asyncio.run(face.foot_grew(None))
    assert ended
    face.scrolled(SimpleNamespace(pixels=10, max_scroll_extent=900))        # somebody reads further up
    asyncio.run(face.foot_grew(None))
    assert len(ended) == 1
    assert face.scroll.controls[0].padding.bottom >= 24


def test_a_lesson_opens_where_it_begins_and_an_answer_where_it_ends(app):
    face, went = app.faces["karo"], []

    async def scroll_to(**where):
        went.append(where)
    face.scroll.scroll_to = scroll_to
    app.control.show("karo")
    app.control.teach("map")
    app.sync()
    asyncio.run(face.to_the_end())
    asked = face.lines.controls[-2]
    assert went == [{"scroll_key": asked.key.value, "duration": 250}] and "Draw my map" in words_of(asked)
    app.control.state.chat += [Line("you", "How is it?"), Line("karo", "All is well.")]
    asyncio.run(face.to_the_end())
    assert went[-1] == {"offset": -1, "duration": 250}


# ---- Letters that everybody can read ----

def light_of(color: str) -> float:
    parts = [int(color[at:at + 2], 16) / 255 for at in (1, 3, 5)]
    red, green, blue = (one / 12.92 if one <= 0.03928 else ((one + 0.055) / 1.055) ** 2.4 for one in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one: str, other: str) -> float:
    dark, light = sorted((light_of(one), light_of(other)))
    return (light + 0.05) / (dark + 0.05)


def on(ground: str, color: str, share: float) -> str:
    """A breath of a colour on a surface."""
    mixed = [round(int(color[at:at + 2], 16) * share + int(ground[at:at + 2], 16) * (1 - share)) for at in (1, 3, 5)]
    return "#" + "".join(f"{part:02x}" for part in mixed)


@pytest.mark.parametrize("look_on", [0, 1])
def test_every_word_stands_out_from_its_ground(look_on):
    """4.5 to 1 is what WCAG asks for."""
    colors = theme.themes()[look_on].color_scheme
    grounds = (colors.surface, colors.surface_container_low, colors.surface_container_high)
    words = (colors.on_surface, colors.on_surface_variant, colors.primary, colors.secondary, colors.tertiary,
             colors.error)
    faint = [(word, ground, round(contrast(word, ground), 2)) for word in words for ground in grounds
             if contrast(word, ground) < 4.5]
    pills = [word for word in words[1:] if contrast(word, on(colors.surface_container_low, word, 0.14)) < 4.5]
    assert not faint and not pills
    assert contrast(colors.on_primary, colors.primary) >= 4.5
