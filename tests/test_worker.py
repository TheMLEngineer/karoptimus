"""Karo's model in a process of its own: the protocol, the lease of the card, and the proof from outside.

The worker in here is a real process with the real protocol and the real closed door. Only its model is made up, so
these tests need no graphics card.
"""

import json
import os
import subprocess
import sys
import threading
import time

import pytest

from karoptimus.engine import bundle, gpu_lease
from karoptimus.engine.gpu_lease import CardNotFree, GPULeaseArbiter, born, evict, lease_path
from karoptimus.karo import session
from karoptimus.karo.egress import ZeroEgressViolationError
from karoptimus.karo.worker import Worker, WorkerDied, WorkerError
from karoptimus.registry.models import installed_models

PRETEND = """
import socket, sys, time
from karoptimus.karo import worker
class Model:
    def __init__(self, path, context, patient=False):
        if path.name == "missing": raise RuntimeError("it doesn't fit")
        print("noise from a library")
    def about(self): return {"layers": 0}
    def count(self, text): return len(text.split())
    def close(self): pass
    def answer(self, messages, most, say):
        asked = messages[-1]["content"]
        if "leave" in asked:
            try: socket.create_connection(("192.0.2.1", 9), timeout=0.1)
            except Exception as error: asked = type(error).__name__
        if "start" in asked:
            import subprocess
            subprocess.run([sys.executable, "-c", ""])
        if "slow" in asked: time.sleep(60)
        if "leak" in asked:     # as native code would do it, past the hook
            from karoptimus.karo import egress
            egress._State.planting = True
            self.open = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.open.connect(egress.NOWHERE)
            egress._State.planting = False
            time.sleep(0.3)
        for piece in ("You said: ", asked[-30:]): say(piece)
        return (1, 2), "You said: " + asked[-30:]
    def chat(self, messages, most, say, go_on, **more):
        return {"text": self.answer(messages, most, say)[1], "tok_s": 50.0}
class Finder(Model):
    def __init__(self, path, context): pass
    def about(self): return {"finds": True}
    def embed(self, texts, go_on):
        return [[float("tomato" in text), float("loan" in text), 0.1] for text in texts]
worker.Finder = Finder
worker.main(Model)
"""
COMMAND = (sys.executable, "-c", PRETEND)


def new_worker() -> Worker:
    return Worker(COMMAND)


@pytest.fixture
def worker():
    made = new_worker()
    yield made
    made.kill()


def nothing_held(pid: int) -> float:
    return 0.0


# ---- The protocol ----

def test_an_answer_comes_in_pieces_and_library_noise_stays_out(worker):
    heard = []
    worker.load("x")
    assert worker.pid != os.getpid() and worker.count("three small words") == 3
    tokens, text = worker.answer([{"role": "user", "content": "hello"}], 10, lambda: None, heard.append)
    assert (tokens, text) == ((1, 2), "You said: hello") and heard == ["You said: ", "hello"]


def test_an_error_leaves_the_worker_alive(worker):
    with pytest.raises(WorkerError, match="doesn't fit"):
        worker.load("missing")
    with pytest.raises(WorkerError, match="no model"):
        worker.count("x")
    with pytest.raises(WorkerError, match="unknown method"):
        worker.ask("__init__")
    assert worker.alive and worker.load("x") == {"layers": 0}


def test_a_worker_that_dies_or_sleeps_is_named(worker):
    worker.load("x")
    with pytest.raises(WorkerDied, match="silent"):
        worker.ask("answer", wait_s=0.5, messages=[{"content": "slow"}], most=1)
    assert not worker.alive
    with pytest.raises(WorkerDied):
        worker.count("x")


def test_the_worker_ends_when_nobody_is_left():
    with subprocess.Popen(COMMAND, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as alone:
        alone.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"load","params":{"model":"x","context":1}}\n'
                          b'{"jsonrpc":"2.0","id":2,"method":"answer",'
                          b'"params":{"messages":[{"content":"slow"}],"most":1}}\n')
        alone.stdin.flush()
        assert json.loads(alone.stdout.readline())["id"] == 1
        alone.stdin.close()
        assert alone.wait(10) == 0      # in the middle of an answer that would take a minute


# ---- The proof from outside ----

def test_the_worker_is_watched_from_outside_and_ok(worker):
    worker.load("x")
    worker.answer([{"content": "hello"}], 1, lambda: None, lambda piece: None)
    proof = worker.watcher.proof()
    assert (proof.status, proof.external_connections, proof.plants_caught) == ("OK", 0, True)


def test_a_way_out_is_refused_inside_the_worker(worker):
    worker.load("x")
    text = worker.answer([{"content": "leave"}], 1, lambda: None, lambda piece: None)[1]
    assert text == "You said: ZeroEgressViolationError" and worker.refused() == 1
    assert worker.watcher.proof().status == "FAIL"


def test_the_worker_starts_no_program(worker):
    worker.load("x")
    with pytest.raises(WorkerError, match="NotAllowed"):
        worker.answer([{"content": "start"}], 1, lambda: None, lambda piece: None)


def test_a_connection_past_the_hook_is_seen_by_the_kernel(worker):
    worker.load("x")
    text = worker.answer([{"content": "leak"}], 1, lambda: None, lambda piece: None)[1]
    if text == "You said: leak":        # a machine without any network can't even open the socket
        assert worker.watcher.proof().status == "FAIL"
        with pytest.raises(ZeroEgressViolationError):
            worker.watcher.check()


# ---- The lease ----

def test_nothing_runs_before_the_first_question():
    started = []
    lease = GPULeaseArbiter(lambda: started.append(1), held=lambda pid: pytest.fail("nobody to ask about"))
    assert (lease.pid, lease.held_gb(), started) == (None, 0.0, []) and not lease_path().exists()
    assert lease.unload() == 0.0 and lease.terminate() == 0.0 and lease.tick() is False


def test_five_minutes_without_a_question_unload_the_worker():
    now = [0.0]
    lease = GPULeaseArbiter(new_worker, clock=lambda: now[0], held=nothing_held)
    with lease.use() as worker:
        now[0] = 1000.0
        assert lease.tick() is False        # busy is not idle
    now[0] = 1299.9
    assert lease.tick() is False and lease.pid == worker.pid
    now[0] = 1300.0
    assert lease.tick() is True and lease.pid is None and not worker.alive and not lease_path().exists()
    with lease.use() as another:
        assert another.pid != worker.pid
    lease.close()


def test_a_test_ends_karo_in_the_middle_of_an_answer():
    """From another program too: only the file tells where the worker is."""
    lease = GPULeaseArbiter(new_worker, held=nothing_held)
    found = []

    def ask():
        with lease.use() as worker:
            worker.load("x")
            found.append(worker)
            try:
                worker.answer([{"content": "slow"}], 1, lambda: None, lambda piece: None)
            except WorkerDied as died:
                found.append(died)
    asking = threading.Thread(target=ask)
    asking.start()
    while not found and asking.is_alive():
        time.sleep(0.01)
    time.sleep(0.2)
    began, told = time.monotonic(), []
    assert evict(told.append, nothing_held) is True and told
    asking.join(10)
    assert isinstance(found[1], WorkerDied) and time.monotonic() - began < 5
    assert born(found[0].pid) is None and not lease_path().exists() and lease.pid is None
    assert evict(held=nothing_held) is False
    with lease.use() as again:      # the next question simply starts a new one
        assert again.pid != found[0].pid
    lease.close()


def test_a_run_ends_karo_before_anything_else(monkeypatch):
    from karoptimus.engine import runner

    class First(Exception):
        pass

    def first(say):
        raise First
    monkeypatch.setattr(runner.gpu_lease, "evict", first)
    for level in ("L1_SMOKE", "PULSE"):
        with pytest.raises(First):
            runner.run(None, level, plant_all=lambda: pytest.fail("too early"))


def test_memory_that_stays_is_an_error(monkeypatch):
    monkeypatch.setattr(gpu_lease, "FREE_WITHIN_S", 0.1)
    lease = GPULeaseArbiter(new_worker, held=lambda pid: 2.5)
    with lease.use():
        pass
    with pytest.raises(CardNotFree, match="2.50 GB"):
        lease.terminate()


@pytest.mark.parametrize("content", ["", "{}", "[]", '{"pid": "x", "born": 1}', '{"pid": -1, "born": "1"}'])
def test_a_broken_lease_ends_nobody(content):
    lease_path().parent.mkdir(parents=True)
    lease_path().write_text(content)
    assert evict(held=nothing_held) is False


def test_the_number_of_somebody_else_is_left_alone():
    """The worker is long gone, and its number belongs to another program now."""
    with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as other:
        lease_path().parent.mkdir(parents=True)
        lease_path().write_text(json.dumps({"pid": other.pid, "born": "1"}))
        assert evict(held=nothing_held) is False and other.poll() is None
        assert born(other.pid) == born(other.pid) is not None and not lease_path().exists()
        other.communicate(b"\n")


# ---- Which model, and the conversation ----

def test_the_model_follows_the_free_memory(tmp_path):
    listed = {model["id"]: model for model in installed_models()}
    assert (session.default_model(6.0), session.default_model(5.99), session.default_model(None)) == (
        session.LARGE, session.SMALL, session.SMALL)
    assert {listed[name]["license"] for name in (session.LARGE, session.SMALL)} == {"Apache-2.0"}
    here = {session.SMALL: tmp_path}
    assert session.choose(12, here.get) == (session.SMALL, tmp_path)
    assert session.choose(12, {}.get) == (session.LARGE, None)
    assert session.choose(3, {session.LARGE: tmp_path}.get) == (session.SMALL, None)      # never a larger one


def test_a_conversation_survives_its_worker(demo_bundle):
    talk = session.Session(bundle.replay(demo_bundle), "x", start=new_worker)
    talk.arbiter._held = nothing_held
    assert talk.arbiter.pid is None and talk.proof().status == "NOT_CHECKED"
    assert talk.ask("How are you?").text.endswith("How are you?")
    first = talk.arbiter.pid
    talk.arbiter.terminate()
    assert talk.ask("And now?").text.endswith("And now?") and talk.arbiter.pid != first
    assert [turn["content"] for turn in talk._karo._turns][::2] == ["How are you?", "And now?"]
    talk.close()
    assert talk.packet_tokens > 100 and talk.proof().status == "OK"


def test_one_leak_is_never_forgotten(demo_bundle):
    talk = session.Session(bundle.replay(demo_bundle), "x", start=new_worker)
    talk.arbiter._held = nothing_held
    try:
        talk.ask("leave")
    except ZeroEgressViolationError:
        pass
    talk.arbiter.unload()
    talk.ask("And now?")
    talk.close()
    assert talk.proof().status == "FAIL"
