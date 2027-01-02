"""Karo's language model in a process of its own, so that ending the process gives every byte of the card back.

The two sides talk in JSON-RPC 2.0, one line each way, over the worker's standard input and output. There is no port
that anybody else could reach. Inside the worker the door is closed the whole time (see egress.py): no connection
beyond this machine, no program, no written file. If the other side goes away, the worker ends itself.
"""

import contextlib
import json
import os
import queue
import signal
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import karoptimus
from karoptimus.adapters.process import children, python, reap
from karoptimus.engine.gpu_lease import end, family
from karoptimus.karo import egress
from karoptimus.schemas.load import write_json

COMMAND = python("karoptimus.karo.worker")
CONTEXT = 8192
START_S, LOAD_S, STEP_S = 30, 180, 120      # the longest silence that is still believed
STOPPED = "Stopped"
PATIENT_S = 1800                            # and from a model that the main memory or the drive has to help with


class WorkerDied(RuntimeError):
    """The process ended or fell silent. Its memory is free again, and the next question starts a new one."""


class WorkerError(RuntimeError):
    """The worker is fine and says no, for example because the model doesn't fit."""


# ---- The side that asks ----

class Worker:
    """One running worker. It holds nothing on the card until `load`."""

    def __init__(self, command: tuple[str, ...] = COMMAND, watch_me: bool = False):
        root = str(Path(karoptimus.__file__).parent.parent)
        path = os.pathsep.join([root, *filter(None, [os.environ.get("PYTHONPATH")])])
        self._process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, env={**os.environ, "PYTHONPATH": path},
                                         text=True, encoding="utf-8", shell=False)
        self.pid = self._process.pid
        self._lines: queue.SimpleQueue = queue.SimpleQueue()
        self._next, self._lock = 0, threading.Lock()
        self._kin: dict[int, str] = {}          # programs that the worker started, and when each of them began
        threading.Thread(target=self._read, daemon=True).start()
        self.watcher: egress.Watcher | None = None
        try:
            self.ask("hello", wait_s=START_S)
            self.watcher = egress.Watcher(lambda: egress.outside_of(self.pid, watch_me), subject=self)
            self.watcher.__enter__()
        except BaseException:
            self.kill()
            raise

    def _read(self) -> None:
        try:
            for line in self._process.stdout:
                self._lines.put(json.loads(line))
        except (ValueError, OSError):
            pass
        self._lines.put(None)

    @property
    def alive(self) -> bool:
        return self._process.poll() is None

    def ask(self, method: str, say: Callable[[str], None] | None = None, wait_s: float = STEP_S, **params) -> object:
        with self._lock:
            self._next += 1
            try:
                self._process.stdin.write(
                    write_json({"jsonrpc": "2.0", "id": self._next, "method": method, "params": params}) + "\n")
                self._process.stdin.flush()
                while True:
                    line = self._lines.get(timeout=wait_s)
                    if line is None:
                        end(self._kin)          # who died so suddenly could end nobody else any more
                        reap(self._process)     # whoever hears of its end may count on it
                        raise WorkerDied(f"Karo's worker ended during {method}")
                    if line.get("method") == "piece":
                        if say:
                            say(line["params"]["text"])
                    elif line.get("method") == "started":
                        self._kin[line["params"]["pid"]] = line["params"]["born"]
                    elif line.get("id") == self._next:
                        break
            except queue.Empty:
                self.kill()
                raise WorkerDied(f"Karo's worker was silent for {wait_s:.0f} s during {method}") from None
            except (OSError, ValueError) as error:
                raise WorkerDied(f"Karo's worker is gone: {error}") from None
        if "error" in line:
            raise WorkerError(line["error"]["message"])
        return line["result"]

    def stop(self) -> None:
        """Ends the answer that is being written, and keeps the model. From any thread, and nobody waits for it."""
        with contextlib.suppress(OSError, ValueError):
            self._process.stdin.write(write_json({"jsonrpc": "2.0", "method": "stop"}) + "\n")
            self._process.stdin.flush()

    # What the watcher needs, done inside the worker.
    def plant(self) -> bool:
        return self.ask("plant")

    def unplant(self) -> None:
        self.ask("unplant")

    def attempt_is_refused(self) -> bool:
        return self.ask("attempt")

    def refused(self) -> int:
        return self._refused if not self.alive else self._remember(self.ask("refused"))

    _refused = 0

    def _remember(self, count: int) -> int:
        self._refused = count
        return count

    def load(self, model: Path, context: int = CONTEXT, **more: object) -> dict:
        return self.ask("load", wait_s=PATIENT_S if more.get("patient") else LOAD_S, model=str(model), context=context,
                        **more)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.ask("embed", wait_s=PATIENT_S, texts=texts)

    def count(self, text: str) -> int:
        return self.ask("count", text=text)

    def answer(self, messages: list[dict], most: int, go_on: Callable[[], None],
               say: Callable[[str], None]) -> tuple[tuple[int, ...], str]:
        def piece(text: str) -> None:
            go_on()
            say(text)
        found = self.ask("answer", piece, messages=messages, most=most)
        return tuple(found["tokens"]), found["text"]

    def chat(self, messages: list[dict], most: int, say: Callable[[str], None], wait_s: float = STEP_S,
             **more: object) -> dict:
        """A free conversation, with photos and with `stop`. Returns the text and how fast it was."""
        return self.ask("chat", say, wait_s, messages=messages, most=most, **more)

    def _stop_watching(self) -> None:
        if self.watcher and not self.watcher.ended:
            try:
                self.refused()
            except (WorkerDied, WorkerError):
                pass
            self.watcher.__exit__()

    def quit(self, wait_s: float = 5) -> None:
        """The polite way: the model is closed first. If that takes too long, the process is ended."""
        self._stop_watching()
        try:
            self.ask("quit", wait_s=wait_s)
            self._process.wait(wait_s)
        except (WorkerDied, WorkerError, subprocess.TimeoutExpired):
            pass
        self.kill()

    def kill(self) -> None:
        """At once, whatever it's doing, and with everything that it started. The driver takes back everything that a
        dead process held."""
        end(self._kin)
        if self._process.poll() is None:
            kin = family(self.pid)
            self._process.kill()
            end(kin)
        reap(self._process)
        if self.watcher and not self.watcher.ended:
            self.watcher.__exit__()
        for pipe in (self._process.stdin, self._process.stdout):
            try:
                pipe.close()
            except OSError:
                pass


class Inside(Worker):
    """The same worker inside this program, for Android: an app can't start a process of its own there.

    Nothing of Karo runs between two questions, so the door is closed for exactly as long as one is worked on. That
    holds for the whole program. And nobody can end this one from outside: `kill` waits for the next word."""

    def __init__(self, watch_me: bool = False, make: Callable | None = None, kind: Callable | None = None):
        self.pid = os.getpid()
        self._server, self._say = (kind or Server)(self._piece, make or Model), None
        self._lock, self._gone = threading.Lock(), False
        self._works = True              # between two questions the app may fetch a model, and that's no leak of Karo's
        self.watcher = egress.Watcher(lambda: egress.outside_of(self.pid) if self._works else None, subject=self)
        self.watcher.__enter__()
        self._works = False

    def stop(self) -> None:
        self._server.stop.set()

    def _piece(self, line: dict) -> None:
        if self._gone:
            raise WorkerDied("Karo was stopped")
        if self._say:
            self._say(line["params"]["text"])

    @property
    def alive(self) -> bool:
        return not self._gone

    def ask(self, method: str, say: Callable[[str], None] | None = None, wait_s: float = STEP_S, **params) -> object:
        if self._gone:
            raise WorkerDied("Karo was unloaded")
        if method == "load":        # loaded before the door closes, because loading a library may write its cache
            _load_libraries()
        with self._lock, egress.door_closed():
            self._say, before, self._works = say, self._works, True
            self._server.stop.clear()
            try:
                return getattr(self._server, method)(**params)
            except (WorkerDied, egress.ZeroEgressViolationError):
                raise
            except Exception as error:
                raise WorkerError(f"{type(error).__name__}: {error}"[:500]) from error
            finally:
                self._works = before

    def quit(self, wait_s: float = 5) -> None:
        self._stop_watching()
        self.kill()

    def kill(self) -> None:
        self._gone = True
        with self._lock:
            self._server.unload()
        if not self.watcher.ended:
            self.watcher.__exit__()


def new_worker(watch_me: bool = False) -> Worker:
    from karoptimus.adapters.here import system
    return Worker(watch_me=watch_me) if system.PROCESSES else Inside(watch_me)


# ---- The worker itself ----

class Model:
    """The real one: llama.cpp with the watchdog of a run looking on."""
    stopped = staticmethod(lambda: False)       # the server sets it

    def __init__(self, path: Path, context: int, eyes: str | None = None, patient: bool = False):
        from karoptimus.adapters.shared.tryit import Guard, LoadedModel
        self._guard = Guard().__enter__()
        try:
            self._loaded = LoadedModel(path, self._guard, context, eyes=Path(eyes) if eyes else None, patient=patient)
        except BaseException:
            self._guard.__exit__()
            raise

    def count(self, text: str) -> int:
        return len(self._loaded.engine.words(text))

    def about(self) -> dict:
        on_card, layers, chip = self._loaded.placement()
        return {"layers_on_card": on_card, "layers": layers, "chip": chip, "shared": self._loaded.shared,
                "thinks": self._loaded.thinks, "may_think": getattr(self._loaded.engine, "may_think", False)}

    def answer(self, messages: list[dict], most: int, say: Callable[[str], None]) -> tuple[tuple[int, ...], str]:
        def may_go_on() -> None:
            self._guard.go_on()
            if self.stopped():
                raise RuntimeError(STOPPED)
        return self._loaded.engine.answer(messages, most, may_go_on, say, fresh=False)

    def chat(self, messages: list[dict], most: int, say: Callable[[str], None], go_on: Callable[[], bool],
             **more: object) -> dict:
        def may_go_on() -> bool:
            self._guard.go_on()
            return go_on()
        return self._loaded.engine.chat(messages, most, say, may_go_on, **more)

    def close(self) -> None:
        self._loaded.close()
        self._guard.__exit__()


class Finder:
    """A model that turns texts into places, so that texts with the same meaning lie close together."""

    def __init__(self, path: Path, context: int):
        from karoptimus.adapters.shared.finder import TextPlaces
        from karoptimus.adapters.shared.tryit import SPARE_GB, Guard
        self._guard = Guard().__enter__()
        try:
            needed = path.stat().st_size / 1e9 + SPARE_GB
            self._loaded = TextPlaces(path, context, self._guard.gpu is not None and self._guard.free_gb() > needed)
        except BaseException:
            self._guard.__exit__()
            raise

    def about(self) -> dict:
        return {"finds": True}

    def embed(self, texts: list[str], go_on: Callable[[], bool]) -> list[list[float]]:
        found = []
        for text in texts:
            self._guard.go_on()
            if not go_on():
                raise RuntimeError("Stopped")
            found.append(self._loaded.place(text))
        return found

    def close(self) -> None:
        self._loaded.close()
        self._guard.__exit__()


class Server:
    def __init__(self, write: Callable[[dict], None], make: Callable[..., Model]):
        self._write, self._make = write, make
        self.stop = threading.Event()
        self._model: Model | None = None
        self._planted = None

    def _loaded(self) -> Model:
        if self._model is None:
            raise RuntimeError("no model is loaded")
        return self._model

    def hello(self) -> dict:
        return {"pid": os.getpid(), "version": karoptimus.__version__}

    def load(self, model: str, context: int, finds: bool = False, **more: object) -> dict:
        self.unload()
        self._model = (Finder if finds else self._make)(Path(model), context, **more)
        self._model.stopped = self.stop.is_set
        return self._model.about()

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._loaded().embed(texts, lambda: not self.stop.is_set())

    def count(self, text: str) -> int:
        return self._loaded().count(text)

    def answer(self, messages: list[dict], most: int) -> dict:
        def piece(text: str) -> None:
            if self.stop.is_set():
                raise RuntimeError(STOPPED)
            self._write({"jsonrpc": "2.0", "method": "piece", "params": {"text": text}})
        tokens, text = self._loaded().answer(messages, most, piece)
        return {"tokens": list(tokens), "text": text}

    def chat(self, messages: list[dict], most: int, **more: object) -> dict:
        def piece(text: str) -> None:
            self._write({"jsonrpc": "2.0", "method": "piece", "params": {"text": text}})
        return self._loaded().chat(messages, most, piece, lambda: not self.stop.is_set(), **more)

    def unload(self) -> bool:
        if self._model:
            model, self._model = self._model, None
            model.close()
        return True

    def plant(self) -> bool:
        self._planted = egress.planted_connection()
        return self._planted.__enter__()

    def unplant(self) -> bool:
        self._planted.__exit__(None, None, None)
        return True

    def attempt(self) -> bool:
        return egress.attempt_is_refused()

    def refused(self) -> int:
        return egress.refused()

    def quit(self) -> bool:
        return self.unload()

    METHODS = ("hello", "load", "count", "answer", "chat", "embed", "unload", "plant", "unplant",
               "attempt", "refused", "quit")

    def handle(self, line: str) -> bool:
        """False after the last one."""
        number = None
        try:
            asked = json.loads(line)
            number, method = asked["id"], asked["method"]
            self.stop.clear()
            if method not in self.METHODS:
                self._write({"jsonrpc": "2.0", "id": number, "error": {"code": -32601, "message": "unknown method"}})
                return True
            self._write({"jsonrpc": "2.0", "id": number, "result": getattr(self, method)(**asked.get("params", {}))})
            return method != "quit"
        except Exception as error:      # the other side decides what an error means. The worker stays
            self._write({"jsonrpc": "2.0", "id": number,
                         "error": {"code": -32000, "message": f"{type(error).__name__}: {error}"[:500]}})
            return True


def _load_libraries() -> None:
    from karoptimus.adapters.shared import tryit  # noqa: F401
    try:
        import llama_cpp  # noqa: F401
    except ImportError:
        pass                # `load` says it in words


def main(make: Callable[..., Model] = Model) -> None:
    if make is Model:       # loaded before the door closes, because loading a library may write its cache
        _load_libraries()
    serve(Server, make)


def serve(kind: Callable[[Callable[[dict], None], Callable], Server], make: Callable) -> None:
    """The life of a worker: one question after the other, until the other side is gone."""
    # Whatever a library prints must not end up between the lines of the protocol.
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    asked: queue.SimpleQueue = queue.SimpleQueue()

    def read() -> None:
        for line in sys.stdin:
            if '"method":"stop"' in line.replace(" ", "") and '"id"' not in line:
                server.stop.set()       # in the middle of an answer, so it can't wait for its turn
            else:
                asked.put(line)
        with contextlib.suppress(Exception):
            for pid in children():          # what this worker started goes with it
                os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        os._exit(0)     # nobody is there any more. Even a long answer ends here, and the card is free

    def write(line: dict) -> None:
        answers.write(write_json(line) + "\n")
        answers.flush()

    server = kind(write, make)
    threading.Thread(target=read, daemon=True).start()
    with egress.door_closed():
        while server.handle(asked.get()):
            pass


if __name__ == "__main__":
    main()
