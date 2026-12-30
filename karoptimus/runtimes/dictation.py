"""Talking instead of typing: from the microphone to a text, on this machine only.

The sound lies in the memory of this program while somebody speaks, goes over a pipe to a worker, and is gone with it.
It never becomes a file. The worker is the same kind as Karo's: a process of its own with the door closed, watched from
outside, and it lives for one recording. It starts while the person is still speaking, so nobody waits for it. It works
on the processor, so a chat keeps its place on the graphics card.
"""

import base64
import contextlib
import threading
from collections import deque
from collections.abc import Callable
from pathlib import Path

import numpy

from karoptimus.adapters.process import python
from karoptimus.adapters.shared import ears
from karoptimus.adapters.shared.microphone import RATE, WIDTH
from karoptimus.karo.egress import Proof, worst
from karoptimus.karo.worker import Inside, Server, Worker, serve
from karoptimus.runtimes import manager
from karoptimus.runtimes.worker import cores, guard

COMMAND = python("karoptimus.runtimes.dictation")
LONGEST_S = 120.0                       # of one recording
WRITES_WITHIN_S = 300.0
LEVELS = 64                             # how many of the last loudnesses are kept for the window
MOST_THREADS = 16                       # more of them hardly help
STRONG_CORES, STRONG_GB = 12, 12.0      # from here on the better model writes within a few seconds
HINDI_GB = 7.0                          # of a computer, for the large one that knows Hindi well
WEAK_GB = 3.5                           # a phone below this has no room for more than the smallest

_MAKER = "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/"
VOICES = {      # tells voices from other sounds. Silero VAD, MIT
    "url": "https://huggingface.co/ggml-org/whisper-vad/resolve/9ffd54a1e1ee413ddf265af9913beaf518d1639b/"
           "ggml-silero-v6.2.0.bin",
    "sha256": "2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987", "size_bytes": 885_098}


def _entry(name: str, title: str, file: str, size: int, sha256: str) -> dict:
    return {"id": name, "name": title, "kind": "dictate", "license": "MIT", "engine": manager.NAMES[manager.EARS],
            "files": [{"url": _MAKER + file, "sha256": sha256, "size_bytes": size}, VOICES]}


TINY, BASE, SMALL = "whisper-tiny-q5_1", "whisper-base-q5_1", "whisper-small-q8_0"
TURBO = "whisper-turbo-q5_0-microphone"         # the same file as Whisper Turbo in AI Studio, so it's fetched once
ENTRIES = {entry["id"]: entry for entry in (
    _entry(TINY, "Whisper Tiny", "ggml-tiny-q5_1.bin", 32_152_673,
           "818710568da3ca15689e31a743197b520007872ff9576237bda97bd1b469c3d7"),
    _entry(BASE, "Whisper Base", "ggml-base-q5_1.bin", 59_707_625,
           "422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898"),
    _entry(SMALL, "Whisper Small", "ggml-small-q8_0.bin", 264_464_607,
           "49c8fb02b65e6049d5fa6c04f81f53b867b5ec9540406812c643f177317f779f"),
    _entry(TURBO, "Whisper Turbo for the microphone", "ggml-large-v3-turbo-q5_0.bin", 574_041_195,
           "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"))}


def choose(count: int, memory_gb: float, phone: bool, fast_chip: bool = True) -> str:
    """Which model suits a machine. Nobody has to know what a model is to talk to one.

    Measured with 30 recordings of Indian and 20 of American English: Tiny gets 73 and 85 of 100 words right, Base 80
    and 90, Small 81 and 93. Small needs about three times as long as Base, so it's for strong processors."""
    if phone:
        return BASE if memory_gb >= WEAK_GB and fast_chip else TINY
    return SMALL if count >= STRONG_CORES and memory_gb >= STRONG_GB else BASE


def choose_for_hindi(memory_gb: float, phone: bool) -> str:
    """Only for somebody who has set Karo to Hindi. Turbo writes Hindi down nearly word for word, and Small gets the
    sense but misspells. A phone would need minutes for Turbo."""
    return SMALL if phone or memory_gb < HINDI_GB else TURBO


def for_hindi_here() -> str:
    from karoptimus.adapters import here
    memory = here.sensors().memory_gb()
    return choose_for_hindi(memory[1] if memory else 0.0, here.NAME == "android")


def chosen_here() -> str:
    from karoptimus.adapters import here
    memory = here.sensors().memory_gb()
    try:
        count = len(here.system.cores())
    except Exception:           # nobody can tell. Then it's no strong machine
        count = 1
    return choose(count, memory[1] if memory else 0.0, here.NAME == "android",
                  ears.in_the_app() == ears.IN_THE_APP_FAST)


def possible() -> bool:
    """Is there an engine, and a way to a microphone? Only then may a window show the button."""
    from karoptimus.adapters import here
    return manager.runs_here("dictate") and here.microphone().there()


def library() -> str:
    """The engine, after every file of it was compared with its sum. A phone finds its own one by name."""
    from karoptimus.adapters import here
    return ears.in_the_app() if here.NAME == "android" else str(manager.program(manager.EARS))


# ---- The worker ----

class Listener:
    """The model, with the watchdog of a run looking on while it works."""

    def __init__(self, engine: str, model: Path, voices: Path):
        self._ears = ears.Ears(engine, model, voices)

    def about(self) -> dict:
        return {"hears": True}

    def hear(self, sound: numpy.ndarray, go_on: Callable[[], bool]) -> dict:
        with guard() as watchdog:
            def may_go_on() -> bool:
                watchdog.go_on()
                return go_on()
            return self._ears.hear(sound, min(cores(), MOST_THREADS), may_go_on)

    def close(self) -> None:
        self._ears.close()


class ListenerServer(Server):
    METHODS = ("hello", "load", "hear", "unload", "plant", "unplant", "attempt", "refused", "quit")

    def load(self, engine: str, model: str, voices: str) -> dict:
        self.unload()
        self._model = self._make(engine, Path(model), Path(voices))
        return self._model.about()

    def hear(self, sound: str) -> dict:
        return self._loaded().hear(as_numbers(base64.b64decode(sound)), lambda: not self.stop.is_set())


def as_numbers(sound: bytes) -> numpy.ndarray:
    """What a microphone gives, as numbers from -1 to 1."""
    return numpy.frombuffer(sound[:len(sound) // WIDTH * WIDTH], "<i2").astype(numpy.float32) / 32768


def new_worker() -> Worker:
    from karoptimus.adapters.here import system
    return Worker(COMMAND) if system.PROCESSES else Inside(make=Listener, kind=ListenerServer)


# ---- One recording ----

class Recording:
    """From the tap on the microphone to the text. `finish` or `cancel` is its end."""

    def __init__(self, entry: dict, where: Path | None = None, start: Callable[[], Worker] = new_worker,
                 record: Callable | None = None, engine: Callable[[], str] = library):
        from karoptimus.adapters import here
        self._files = [part.target for part in manager.parts(entry, where)]
        self._new, self._record, self._engine = start, record or here.microphone().record, engine
        self._pieces: list[bytes] = []
        self._size = 0
        self.levels: deque[float] = deque(maxlen=LEVELS)
        self.error: BaseException | None = None         # of the microphone
        self._broken: BaseException | None = None       # of the worker
        self._done, self._cancelled, self._lock = threading.Event(), threading.Event(), threading.Lock()
        self._worker: Worker | None = None
        self._proof: Proof | None = None
        self._threads = [threading.Thread(target=self._listen, daemon=True),
                         threading.Thread(target=self._wake, daemon=True)]

    def begin(self) -> None:
        for thread in self._threads:
            thread.start()

    # ---- While somebody speaks ----

    @property
    def seconds(self) -> float:
        return self._size / (RATE * WIDTH)

    @property
    def hears(self) -> bool:
        """The microphone is open. Before that the system may still be asking the person."""
        return self._size > 0

    @property
    def ended(self) -> bool:
        """By itself: the time is up, or the microphone is gone."""
        return self._done.is_set() or not self._threads[0].is_alive()

    def _hear(self, sound: bytes) -> None:
        self._pieces.append(sound)
        self._size += len(sound)
        if len(numbers := as_numbers(sound)):
            self.levels.append(float(numpy.sqrt(numpy.square(numbers).mean())))
        if self.seconds >= LONGEST_S:
            self._done.set()

    def _listen(self) -> None:
        try:
            self._record(self._hear, lambda: not self._done.is_set())
        except BaseException as error:
            self.error = error

    def _wake(self) -> None:
        """Starts the worker beside the recording. It takes about a second, and nobody notices it."""
        try:
            worker = self._new()
            try:
                worker.ask("load", engine=self._engine(), model=str(self._files[0]), voices=str(self._files[1]))
            except BaseException:
                worker.kill()
                raise
        except BaseException as error:
            self._broken = error
            return
        with self._lock:
            self._worker = worker
        if self._cancelled.is_set():
            self._end()

    # ---- And afterwards ----

    def finish(self) -> str:
        """Closes the microphone and gives the text. An empty one: nobody has said a word."""
        self._done.set()
        for thread in self._threads:
            thread.join(WRITES_WITHIN_S)
        try:
            if broken := self.error or self._broken:
                raise broken
            if not self._pieces or self._cancelled.is_set():
                return ""
            sound = base64.b64encode(b"".join(self._pieces)).decode("ascii")
            self._pieces.clear()
            worker = self._worker
            found = worker.ask("hear", wait_s=WRITES_WITHIN_S, sound=sound)
            worker.refused()
            if worker.watcher:
                worker.watcher.check()
            return found["text"]
        finally:
            self._end()

    def cancel(self) -> None:
        """At any time, and from any thread. Nothing of the recording stays."""
        self._cancelled.set()
        self._done.set()
        self._end()

    def _end(self) -> None:
        self._pieces.clear()
        with self._lock:
            worker, self._worker = self._worker, None
        if worker:
            with contextlib.suppress(Exception):
                worker.stop()               # inside a phone app nobody can end it from outside
            worker.kill()
            self._proof = worker.watcher.proof() if worker.watcher else None

    def proof(self) -> Proof:
        return worst([self._proof] if self._proof else [])


if __name__ == "__main__":
    serve(ListenerServer, Listener)
