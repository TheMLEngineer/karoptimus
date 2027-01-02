"""The voice of Karo: from a text to a calm voice, on this device only, in English and in Hindi.

Kokoro-82M (Apache-2.0) makes the sound and ONNX Runtime (MIT) runs it, on the processor only, so a chat keeps its place
on the graphics card. The sounds of the words come from `g2p.py`. The work is done by a worker of the same kind as
Karo's: a process of its own with the door closed, watched from outside. It lives for one answer, so between two answers
nothing of it takes any memory. On a phone it works inside the app, with the door closed for the same time.

Sentence by sentence: the first one is heard while the next one is made, and `stop` ends it in the middle of a word.
"""

import base64
import contextlib
import json
import queue
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy

from karoptimus.adapters.process import python
from karoptimus.adapters.shared.speaker import as_wav
from karoptimus.karo import g2p
from karoptimus.karo.egress import Proof, worst
from karoptimus.karo.worker import Inside, Server, Worker, serve
from karoptimus.runtime.atomic import write
from karoptimus.runtimes import manager
from karoptimus.runtimes.worker import cores, guard

COMMAND = python("karoptimus.karo.voice")
RATE = 24_000
MOST_THREADS = 4                    # more of them hardly help
LOUDNESS = {g2p.ENGLISH: 1.3, g2p.HINDI: 0.9}       # the two voices aren't equally loud
SAYS_WITHIN_S = 60.0
LONGEST_S = 600.0                   # of one answer on the command line
AHEAD = 2                           # so many sentences wait, ready to be heard

_MAKER = "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/1939ad2a8e416c0acfeecc08a694d14ef25f2231/"
NAME = "karo-voice-kokoro"
ENTRY = {
    "id": NAME, "name": "Karo's voice", "kind": "speak", "license": "Apache-2.0",
    "engine": manager.NAMES[manager.VOICE],
    "files": [
        {"url": f"{_MAKER}onnx/model_quantized.onnx", "size_bytes": 92_361_116,
         "sha256": "fbae9257e1e05ffc727e951ef9b9c98418e6d79f1c9b6b13bd59f5c9028a1478"},
        {"url": f"{_MAKER}voices/af_bella.bin", "size_bytes": 522_240,
         "sha256": "f69d836209b78eb8c66e75e3cda491e26ea838a3674257e9d4e5703cbaf55c8b"},
        {"url": f"{_MAKER}voices/hf_alpha.bin", "size_bytes": 522_240,
         "sha256": "040be6a4425411cc01fda5fd06693c76bfa78572632852bc8cda9c99232ffb56"}]}
ENTRIES = {NAME: ENTRY}


# ---- What the person has chosen ----

AUTO, WHEN_ASKED_ALOUD, ALWAYS, MUTED = "auto", "mic", "always", "muted"
LANGUAGES = {AUTO: "Auto (English & Hindi)", g2p.ENGLISH: "English", g2p.HINDI: "Hindi"}
REPLIES = {WHEN_ASKED_ALOUD: "When using mic", ALWAYS: "Always", MUTED: "Muted"}


def saved(folder: Path) -> tuple[str, str]:
    """Language and when to speak. A broken file, or none, is the usual."""
    try:
        told = json.loads((folder / "voice.json").read_text(encoding="utf-8"))
        language, replies = told["language"], told["replies"]
        return (language if language in LANGUAGES else AUTO), (replies if replies in REPLIES else WHEN_ASKED_ALOUD)
    except (OSError, ValueError, KeyError, TypeError):
        return AUTO, WHEN_ASKED_ALOUD


def save(folder: Path, language: str, replies: str) -> None:
    if language not in LANGUAGES or replies not in REPLIES:
        raise ValueError("unknown choice for the voice")
    write(folder / "voice.json", json.dumps({"language": language, "replies": replies}) + "\n")


def wanted(replies: str, by_mic: bool, tapped: bool | None = None) -> bool:
    """Speak when spoken to, stay quiet when typed to. A tap on the loudspeaker beats both until the window closes."""
    return tapped if tapped is not None else replies == ALWAYS or (replies == WHEN_ASKED_ALOUD and by_mic)


# ---- The worker ----

class Mouth:
    def __init__(self, model: Path, voices: dict[str, str]):
        import onnxruntime
        onnxruntime.disable_telemetry_events()
        how = onnxruntime.SessionOptions()
        how.intra_op_num_threads, how.inter_op_num_threads = min(cores(), MOST_THREADS), 1
        how.log_severity_level = 4
        self._session = onnxruntime.InferenceSession(str(model), how, providers=["CPUExecutionProvider"])
        self._voices = {language: numpy.fromfile(path, "<f4").reshape(-1, 1, 256) for language, path in voices.items()}

    def about(self) -> dict:
        return {"says": sorted(self._voices), "chips": self._session.get_providers()}

    def say(self, ids: list[int], language: str) -> numpy.ndarray:
        styles = self._voices[language]
        ids = ids[:len(styles) - 1]
        with guard() as watchdog:
            watchdog.go_on()
            return self._session.run(None, {
                "input_ids": numpy.array([[0, *ids, 0]], numpy.int64), "style": styles[len(ids)],
                "speed": numpy.array([1.0], numpy.float32)})[0].reshape(-1)

    def close(self) -> None:
        self._session = None


class MouthServer(Server):
    METHODS = ("hello", "load", "say", "unload", "plant", "unplant", "attempt", "refused", "quit")

    def load(self, model: str, voices: dict[str, str]) -> dict:
        self.unload()
        self._model = self._make(Path(model), voices)
        return self._model.about()

    def say(self, ids: list[int], language: str) -> str:
        return base64.b64encode(as_sound(self._loaded().say(ids, language), LOUDNESS[language])).decode("ascii")


class IntoFile:
    """A loudspeaker that writes down what it's given, for the command line."""

    def __init__(self, out: Path):
        self._out = out

    def play(self, pieces: Iterator[bytes], rate: int, go_on: Callable[[], bool]) -> bool:
        as_wav(self._out, b"".join(pieces), rate)
        return True


def aloud(text: str, out: Path | None = None) -> str | None:
    """For the command line: back when it's silent again. None if Karo's voice isn't here."""
    if not (manager.runs_here("speak") and manager.is_here(ENTRY)):
        return None
    mouth = Voice(speaker=IntoFile(out) if out else None)
    mouth.say(text)
    mouth.done()
    mouth.wait(LONGEST_S)
    mouth.stop()
    if mouth.error:
        raise mouth.error
    return f"written to {out.name}" if out else "spoken"


def as_sound(wave: numpy.ndarray, louder: float = 1.0) -> bytes:
    """Numbers from -1 to 1 as what a loudspeaker takes."""
    return (numpy.clip(numpy.nan_to_num(wave) * louder, -0.98, 0.98) * 32767).astype("<i2").tobytes()


def new_worker() -> Worker:
    from karoptimus.adapters.here import system
    if system.PROCESSES:
        return Worker(COMMAND)
    _load_libraries()
    return Inside(make=Mouth, kind=MouthServer)


def _load_libraries() -> None:
    from karoptimus.adapters.shared import tryit  # noqa: F401
    with contextlib.suppress(ImportError):
        import onnxruntime  # noqa: F401


# ---- One answer, aloud ----

class Voice:
    """`say` takes whatever comes, `done` says that nothing more comes, and `stop` ends it at once. None of them waits.
    `own`: the voice that the system brings along, for as long as Kokoro isn't there."""

    def __init__(self, language: str = AUTO, where: Path | None = None, ready: bool = True,
                 start: Callable[[], Worker] = new_worker, speaker=None, own: Callable[[], object] | None = None,
                 resting: Callable[..., contextlib.AbstractContextManager] = lambda *_: contextlib.nullcontext()):
        from karoptimus.adapters import here
        self._language, self._start, self._resting = language, start, resting
        self._files = [str(part.target) for part in manager.parts(ENTRY, where)]
        self._speaker, self._own = speaker or here.speaker(), own or here.own_voice
        self._texts: queue.SimpleQueue[str | None] = queue.SimpleQueue()
        self._sounds: queue.Queue[bytes | None] = queue.Queue(AHEAD)
        self._stopped, self._closed = threading.Event(), False
        self._worker: Worker | None = None
        self._proof: Proof | None = None
        self.error: BaseException | None = None
        self.heard = False                  # was there any sound at all?
        self._threads = [threading.Thread(target=one, daemon=True) for one in (
            (self._make, self._play) if ready else (self._borrow,))]
        for thread in self._threads:
            thread.start()

    # ---- From outside ----

    @property
    def stopped(self) -> bool:
        """From outside, or because no loudspeaker works. Then `error` says so."""
        return self._stopped.is_set() and self.error is None

    @property
    def speaking(self) -> bool:
        return any(thread.is_alive() for thread in self._threads)

    def say(self, text: str) -> None:
        if not self._closed:
            for part in g2p.chunks(text):
                self._texts.put(part)

    def done(self) -> None:
        self._closed = True
        self._texts.put(None)

    def stop(self) -> None:
        self._stopped.set()
        self.done()

    def _failed(self, error: BaseException) -> None:
        if not self._stopped.is_set():          # what breaks because somebody ended it is no error
            self.error = self.error or error

    def wait(self, wait_s: float | None = None) -> None:
        for thread in self._threads:
            thread.join(wait_s)

    def proof(self) -> Proof:
        """Not one connection while it spoke. The voice of the system is a program of its own and isn't watched."""
        return worst([self._proof] if self._proof else [])

    # ---- Three threads ----

    def _go_on(self) -> bool:
        return not self._stopped.is_set()

    def _parts(self) -> Iterator[str]:
        """What there is to say, for as long as somebody may still add to it."""
        while self._go_on():
            try:
                text = self._texts.get(timeout=0.1)
            except queue.Empty:
                continue
            if text is None:
                return
            yield text

    def _make(self) -> None:
        try:
            with self._resting("Karo's voice", self.stop):
                self._make_all()
        except BaseException as error:
            self._failed(error)
        finally:
            self._put(None)

    def _make_all(self) -> None:
        try:
            for text in self._parts():
                if self._worker is None:            # not before there's something to say
                    self._worker = self._start()
                    self._worker.ask("load", model=self._files[0],
                                     voices=dict(zip((g2p.ENGLISH, g2p.HINDI), self._files[1:], strict=True)))
                language = g2p.route(text, self._language)
                if ids := g2p.ids(g2p.sounds(text, language)):
                    self._put(base64.b64decode(self._worker.ask("say", wait_s=SAYS_WITHIN_S, ids=ids,
                                                                language=language)))
        finally:
            self._put(None)
            self._end()

    def _put(self, sound: bytes | None) -> None:
        while self._go_on():
            with contextlib.suppress(queue.Full):
                return self._sounds.put(sound, timeout=0.1)

    def _next(self) -> bytes | None:
        while self._go_on():
            with contextlib.suppress(queue.Empty):
                return self._sounds.get(timeout=0.1)
        return None

    def _play(self) -> None:
        def pieces() -> Iterator[bytes]:
            while sound := self._next():
                yield sound
                self.heard = True
        try:
            if not self._speaker.play(pieces(), RATE, self._go_on):
                raise RuntimeError("No loudspeaker was found, so Karo stays silent.")
        except BaseException as error:
            self._failed(error)
            self._stopped.set()                 # nobody makes sentences that nobody hears

    def _borrow(self) -> None:
        own = None
        try:
            for text in self._parts():
                own = own or self._own()
                self.heard = own.say(text, g2p.route(text, self._language), self._go_on) or self.heard
        except BaseException as error:
            self._failed(error)
        finally:
            if own:
                own.close()

    def _end(self) -> None:
        worker, self._worker = self._worker, None
        if worker:
            with contextlib.suppress(Exception):
                worker.refused()
                if worker.watcher:
                    worker.watcher.check()
            worker.kill()
            self._proof = worker.watcher.proof() if worker.watcher else None


if __name__ == "__main__":
    _load_libraries()
    serve(MouthServer, Mouth)
