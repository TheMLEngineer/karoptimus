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

import pytest
from test_downloader import DATA, get, left, plenty, server  # noqa: F401
from test_gui_state import demo, pretend, until_done, window  # noqa: F401

from app_flet import jobs, library
from app_flet.control import Control, NoRoom
from app_flet.jobs import CANCELLED, InnerJob, Job
from karoptimus.cli import main
from karoptimus.engine.gpu_lease import CardNotFree, GPULeaseArbiter, born, evict, lease_path
from karoptimus.karo import egress, session, worker
from karoptimus.karo.worker import Inside, WorkerDied, WorkerError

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

