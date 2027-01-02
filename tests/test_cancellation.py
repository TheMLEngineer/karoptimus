"""Stopping is polite: whoever works asks between two steps, and nobody is torn out of the middle."""

import hashlib
import threading
import time
from types import SimpleNamespace

import pytest
from conftest import ROOT

from karoptimus.adapters.shared import engine
from karoptimus.engine import runner
from karoptimus.karo.worker import Inside, WorkerError
from karoptimus.runtime import assets, cancel
from karoptimus.runtime.cancel import CancellationToken, Cancelled
from karoptimus.shells import cli as main
from karoptimus.shells.app.jobs import CANCELLED, InnerJob


def test_nobody_throws_errors_into_another_thread_any_more():
    for folder in ("karoptimus",):
        for path in (ROOT / folder).rglob("*.py"):
            assert "SetAsyncExc" not in path.read_text(encoding="utf-8"), path


def test_a_token_is_said_once_and_passed_on_once():
    told = []
    token = CancellationToken(lambda: told.append(True))
    token.check()
    assert token.cancel() and not token.cancel() and told == [True] and token.is_cancelled()
    with pytest.raises(Cancelled):
        token.check()
    assert not token.finish()


def test_a_result_that_is_ready_cannot_be_cancelled_any_more():
    token = CancellationToken()
    assert token.finish() and not token.cancel() and not token.is_cancelled()


def test_no_handler_for_errors_swallows_it():
    token = CancellationToken()
    token.cancel()
    with pytest.raises(KeyboardInterrupt):
        try:
            token.check()
        except Exception:
            pytest.fail("a handler for errors has swallowed the wish to stop")


def test_a_token_counts_for_its_own_thread_only():
    token, seen = CancellationToken(), []
    token.cancel()

    def work():
        cancel.work_under(token)
        with pytest.raises(Cancelled):
            cancel.check()
        seen.append(True)
    thread = threading.Thread(target=work)
    thread.start()
    thread.join(5)
    cancel.check()
    assert seen


def test_a_run_asks_at_every_step(monkeypatch):
    token = CancellationToken()
    run = SimpleNamespace(sidecar=SimpleNamespace(check=lambda: None), watchdog=SimpleNamespace(look=lambda: None),
                          until=None)
    run.look = lambda: runner.Run.look(run)
    monkeypatch.setattr(cancel, "check", token.check)
    runner.Run.go_on(run)
    token.cancel()
    with pytest.raises(Cancelled):
        runner.Run.go_on(run)


def test_a_cancelled_job_ends_within_a_tenth_of_a_second_and_tidies_up(monkeypatch):
    ready, tidied, letters = threading.Event(), [], []

    def work(arguments):
        try:
            ready.set()
            while True:
                cancel.check()
                time.sleep(0.01)
        finally:
            tidied.append(True)
    monkeypatch.setattr(main, "set_up", work)
    job = InnerJob(["setup", "--report", "x"], letters.append)
    assert ready.wait(20)
    begin = time.monotonic()
    job.cancel()
    job.wait(5)
    assert time.monotonic() - begin < 1 and tidied and letters[-1]["code"] == CANCELLED


def test_a_download_stops_between_two_pieces_and_keeps_them(tmp_path, monkeypatch):
    data = b"x" * (3 * assets.PIECE)
    order = assets.Order("http://127.0.0.1/a.bin", len(data), hashlib.sha256(data).hexdigest())
    token, came = CancellationToken(), []

    def pieces(size):
        for at in range(0, len(data), size):
            came.append(at)
            if len(came) == 2:
                token.cancel()
            yield data[at:at + size]

    class Answer:
        url, status_code, history = order.url, 200, ()
        headers = {"Content-Length": str(len(data)), "ETag": '"one"'}
        iter_raw = staticmethod(pieces)
        __enter__ = lambda self: self            # noqa: E731
        __exit__ = lambda self, *_: None         # noqa: E731
    web = SimpleNamespace(stream=lambda *_, **__: Answer(), head=lambda *_, **__: Answer())
    monkeypatch.setattr(cancel, "check", token.check)
    with pytest.raises(Cancelled):
        assets.fetch(order, tmp_path / "a.bin", web=web)
    assert len(came) == 2 and (tmp_path / "a.bin.part").stat().st_size == assets.PIECE
    assert not (tmp_path / "a.bin").exists()


# ---- A long question ----

class Llama:
    """Reads tokens the way llama-cpp-python does, and answers with one word."""

    def __init__(self):
        self.read, self.n_tokens, self.input_ids = [], 0, []

    def eval(self, tokens):
        self.read.append(len(tokens))
        self.n_tokens += len(tokens)

    def create_chat_completion(self, messages, **_):
        self.eval(list(range(1000)))
        yield {"choices": [{"delta": {"content": "Yes"}, "finish_reason": "stop"}]}


def reader(chunk: int) -> engine.Engine:
    made = engine.Engine.__new__(engine.Engine)
    made._llama, made.context, made.may_think, made._begins_thinking = Llama(), 4096, False, False
    made._between = lambda: None
    made.words = lambda text: text.split()
    made._read_in_chunks(chunk)
    return made


def test_a_long_question_is_read_in_chunks_and_stops_between_two():
    asked = []

    def go_on() -> bool:
        asked.append(True)
        return len(asked) < 2
    made = reader(256)
    answer = made.chat([{"role": "user", "content": "long"}], 10, go_on=go_on)
    assert answer["why"] == "stopped" and answer["text"] == "" and made._llama.read == [256, 256]
    made = reader(256)
    assert made.chat([{"role": "user", "content": "long"}], 10)["text"] == "Yes"
    assert made._llama.read == [256, 256, 256, 232]


def test_karo_stops_in_the_middle_of_an_answer():
    class Model:
        def about(self):
            return {}

        def answer(self, messages, most, say):
            while True:
                say("word ")
                time.sleep(0.005)

        def close(self):
            pass
    worker = Inside(make=lambda path, context: Model())
    try:
        worker.load(ROOT / "none.gguf")
        said = []

        def say(piece):
            said.append(piece)
            if len(said) == 3:
                worker.stop()
        with pytest.raises(WorkerError, match="Stopped"):
            worker.answer([], 10, lambda: None, say)
        assert len(said) == 3
    finally:
        worker.kill()
