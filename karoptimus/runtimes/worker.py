"""A finished engine at work, in a process of its own: pictures, clips and recordings.

This worker speaks the same language as Karo's (karo/worker.py) and stands under the same watch: the door is closed,
and the watcher outside sees the connections of the engine too, because it's this worker's child. The engine starts
for one piece of work and ends with it, so between two pictures it holds nothing on the card.
"""

import contextlib
import os
import queue
import shutil
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from karoptimus.adapters.process import for_others, python, reap
from karoptimus.engine.gpu_lease import born
from karoptimus.engine.matcher import SPARE_GB
from karoptimus.karo import egress
from karoptimus.karo.worker import Server, Worker, serve
from karoptimus.runtimes import manager, recipes

COMMAND = python("karoptimus.runtimes.worker")
LONGEST_S = 3600
PATIENT_S = 8 * 3600         # for a picture that the main memory or the processor has to help with
CONVERTERS = {"ffmpeg": ("-nostdin", "-loglevel", "error", "-y", "-i", "{0}", "-ar", "16000", "-ac", "1", "{1}"),
              "afconvert": ("-f", "WAVE", "-d", "LEI16@16000", "-c", "1", "{0}", "{1}")}
READS = (".wav", ".mp3", ".flac", ".ogg")


class Failed(RuntimeError):
    """The engine gave up. The sentence is for the person."""


def converter() -> str | None:
    """A program that is on this machine anyway and can read what whisper.cpp can't, such as .m4a."""
    return next((found for name in CONVERTERS if (found := shutil.which(name))), None)


def hears(name: str) -> bool:
    return name.lower().endswith(READS) or (name.lower().endswith((".m4a", ".aac", ".mp4")) and converter() is not None)


class Child:
    """One engine from its start to its end, with every line it says."""

    def __init__(self, command: list[str]):
        with egress.speaking():
            self._process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                env=for_others(), shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.pid = self._process.pid
            try:
                self.born = born(self.pid)      # macOS needs a program to tell it, so it's asked before the door closes
            except BaseException:
                reap(self._process)
                raise
        self._lines: queue.SimpleQueue = queue.SimpleQueue()
        self.last: deque[str] = deque(maxlen=60)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        """A progress bar has no line break, only the sign that sends the cursor back."""
        rest = b""
        with contextlib.suppress(OSError, ValueError):
            while piece := self._process.stdout.read1(4096):
                *lines, rest = (rest + piece).replace(b"\r", b"\n").replace(b"\x1b[K", b"\n").split(b"\n")
                for line in lines:
                    self._lines.put(line.decode(errors="replace"))
        self._lines.put(rest.decode(errors="replace"))
        self._lines.put(None)

    def wait(self, hear: Callable[[str], None], go_on: Callable[[], None], longest_s: float = LONGEST_S) -> int:
        until = time.monotonic() + longest_s
        try:
            while True:
                go_on()
                if time.monotonic() > until:
                    raise Failed("It took far too long and was stopped.")
                try:
                    line = self._lines.get(timeout=0.2)
                except queue.Empty:
                    continue
                if line is None:
                    return self._process.wait(10)
                if line.strip():
                    self.last.append(line)
                    hear(line)
        finally:
            self.end()

    def end(self) -> None:
        reap(self._process)


class EngineServer(Server):
    """`make` gives the watchdog that looks on while an engine works."""

    def __init__(self, write: Callable[[dict], None], make: Callable):
        super().__init__(write, make)
        self._child: Child | None = None
        self._device: tuple[str | None] | None = None

    METHODS = ("hello", "load", "draw", "listen", "unload", "plant", "unplant", "attempt", "refused", "quit")

    def load(self, engine: str) -> dict:
        """Compares every file of the engine with its sum. Nothing goes onto the card yet."""
        self._engine, self._program = engine, manager.program(engine)
        return {"engine": manager.NAMES[engine]}

    def _run(self, command: list[str], longest_s: float = LONGEST_S, tell: bool = True) -> str:
        def hear(line: str) -> None:
            if tell and (found := recipes.progress(line)):
                self._write({"jsonrpc": "2.0", "method": "piece", "params": {"text": f"{found[0]:.3f} {found[1]}"}})
        guard = self._make()

        def go_on() -> None:
            guard.go_on()
            if self.stop.is_set():
                raise Failed("Stopped")
        with guard:
            self._child = Child(command)
            self._write({"jsonrpc": "2.0", "method": "started",
                         "params": {"pid": self._child.pid, "born": self._child.born}})
            try:
                code = self._child.wait(hear, go_on, longest_s)
            finally:
                child, self._child = self._child, None
        told = "\n".join(child.last)
        if code:
            raise Failed(recipes.problem(told))
        return told

    def _card(self) -> str | None:
        """Which of the devices is the card, or the processor if there is none. The engine is only asked once."""
        from karoptimus.adapters import here
        if here.NAME == "macos":
            return None
        if self._device is None:
            card = here.card()
            try:
                name = card.name() if card else None
            finally:
                if card:
                    card.close()
            self._device = (recipes.device_of(self._run([str(self._program), "--list-devices"], 60, False), name)
                            or recipes.CPU,)
        return self._device[0]

    @staticmethod
    def _free_gb() -> float | None:
        from karoptimus.adapters import here
        if not (card := here.card()):
            return None
        try:
            found = card.memory_gb()
        finally:
            card.close()
        return found[0] if found else None

    def draw(self, family: str, files: list[str], prompt: str, shape: str, out: str, seed: int,
             preview: str | None = None, steps: int | None = None, needs_gb: float = 0,
             frames: int = 0) -> dict:
        began, device, free = time.monotonic(), self._card(), None
        if device and device != recipes.CPU:
            free = self._free_gb()
        small_card = free is not None and needs_gb + SPARE_GB > free
        self._run([str(self._program), *recipes.drawing(
            family, [Path(file) for file in files], prompt, shape, Path(out), seed, device,
            Path(preview) if preview else None, steps, small_card, frames)],
            PATIENT_S if small_card or device == recipes.CPU else LONGEST_S)
        if not Path(out).is_file():
            raise Failed("The engine wrote no picture. Try it once more.")
        return {"seconds": time.monotonic() - began}

    def listen(self, model: str, recording: str, out: str, threads: int) -> dict:
        """`out` without an ending. The recording itself is only read."""
        began, source = time.monotonic(), recording
        if not recording.lower().endswith(READS):
            program = converter()
            if program is None:
                raise Failed("This kind of recording can't be read here. WAV, MP3, FLAC and OGG files work.")
            source = f"{out}.source.wav"
            asked = CONVERTERS[Path(program).stem.lower()]
            self._run([program, *(part.format(recording, source) for part in asked)], 600, False)
        self._run([str(self._program), *recipes.listening(Path(model), Path(source), Path(out), threads)])
        if not Path(f"{out}.json").is_file():
            raise Failed(recipes.problem("failed to read audio"))
        return {"seconds": time.monotonic() - began}

    def unload(self) -> bool:
        if self._child:
            self._child.end()
        return True


class EngineWorker(Worker):
    """The side that asks. It has the same watcher, the same `quit` and the same `kill` as Karo's worker."""

    def __init__(self, command: tuple[str, ...] = COMMAND, watch_me: bool = False):
        super().__init__(command, watch_me)

    def load(self, engine: str) -> dict:
        return self.ask("load", engine=engine)

    def draw(self, say: Callable[[str], None], **asked: object) -> dict:
        return self.ask("draw", say, wait_s=PATIENT_S, **asked)

    def listen(self, say: Callable[[str], None], **asked: object) -> dict:
        return self.ask("listen", say, wait_s=LONGEST_S, **asked)


def guard():
    from karoptimus.adapters.shared.tryit import Guard
    return Guard()


def cores() -> int:
    """Threads for a recording: the real cores, and one is left for everybody else."""
    from karoptimus.adapters.here import system
    with contextlib.suppress(Exception):
        return max(1, len(system.cores()) - 1)
    return max(1, (os.cpu_count() or 2) // 2)


if __name__ == "__main__":
    serve(EngineServer, guard)
