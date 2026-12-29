"""Long work runs in a process of its own, through the same command line that everybody can type.

Drawing a window and timing a processor don't go together in one process. So a run is `karoptimus run --json --live`:
progress and readings come as JSON lines on its error stream, the result as one JSON document at the end. Closing its
input stops it, and that also happens by itself if the window dies.

An Android app can't start another program. There the same command runs in a thread of the window, see `InnerJob`.
"""

import contextlib
import ctypes
import json
import subprocess
import threading
from collections import deque
from collections.abc import Callable

from karoptimus.adapters.here import system
from karoptimus.adapters.process import python, reap
from karoptimus.engine.gpu_lease import end, family

NEWS = ("telemetry", "download", "getting")         # only the newest of these counts
COMMAND = python("karoptimus.cli.main")
CANCELLED = 130
CANCEL_WITHIN_S = 30.0


class Mailbox:
    """What other threads want to tell the window. It never grows beyond `most`: a newer reading replaces the one that
    nobody has fetched yet, and pieces of an answer are joined. Results are never dropped."""

    def __init__(self, most: int = 200):
        self._most, self._lock = most, threading.Lock()
        self._letters: deque[dict] = deque()

    def put(self, letter: dict) -> None:
        kind = letter["kind"]
        with self._lock:
            if kind in ("piece", *NEWS):
                for old in self._letters:
                    if old["kind"] == kind and old.get("job") == letter.get("job"):
                        old.update(letter if kind != "piece" else {"text": old["text"] + letter["text"]})
                        return
            if len(self._letters) >= self._most:
                old = next((old for old in self._letters if old["kind"] in ("say", *NEWS)), None)
                if old is not None:
                    self._letters.remove(old)
                elif kind in ("say", *NEWS):
                    return
            self._letters.append(dict(letter))

    def take(self) -> list[dict]:
        with self._lock:
            letters, self._letters = list(self._letters), deque()
        return letters

    def __len__(self) -> int:
        return len(self._letters)


class Job:
    """One command in its own process. Every line it says becomes a letter with this job's number."""

    _count = 0

    def __init__(self, arguments: list[str], tell: Callable[[dict], None], command: tuple[str, ...] = COMMAND):
        Job._count += 1
        self.number, self._tell = Job._count, tell
        self._said: deque[str] = deque(maxlen=20)
        self.cancelled = False
        self._process = subprocess.Popen([*command, *arguments, "--json", "--live"], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                         errors="replace", shell=False)
        self._watcher = threading.Thread(target=self._listen, daemon=True)
        self._watcher.start()

    @property
    def running(self) -> bool:
        return self._watcher.is_alive()

    def cancel(self) -> None:
        """Asks it to end. It closes the card and deletes its files itself, and gives no verdict."""
        self.cancelled = True
        with contextlib.suppress(OSError):
            self._process.stdin.close()
        last_word = threading.Timer(CANCEL_WITHIN_S, self.kill)     # for one that hangs and hears nothing any more
        last_word.daemon = True
        last_word.start()

    def kill(self) -> None:
        """At once, with everything that it started."""
        if self._process.poll() is None:
            end(family(self._process.pid))
            reap(self._process)

    def wait(self, seconds: float | None = None) -> None:
        self._watcher.join(seconds)

    def _listen(self) -> None:
        out: list[str] = []
        reader = threading.Thread(target=lambda: out.append(self._process.stdout.read()), daemon=True)
        reader.start()
        for line in self._process.stderr:
            try:
                letter = json.loads(line)
                if not isinstance(letter, dict) or "kind" not in letter:
                    raise ValueError
            except ValueError:
                self._said.append(line.strip())     # a driver or a library talks, or it's the last word of an error
                continue
            self._tell({**letter, "job": self.number})
        with contextlib.suppress(subprocess.TimeoutExpired):        # it has said its last word, so it's ending
            self._process.wait(CANCEL_WITHIN_S)
        reap(self._process)
        code = self._process.returncode
        reader.join(10)
        for stream in (self._process.stdin, self._process.stdout, self._process.stderr):
            with contextlib.suppress(OSError):
                stream.close()
        try:
            result = json.loads(out[0])
        except (ValueError, IndexError):
            result = None
        told = next((line for line in reversed(self._said) if line), "")
        self._tell({"kind": "done", "job": self.number, "code": CANCELLED if self.cancelled else code,
                    "result": None if self.cancelled else result, "error": "" if result else told})


class InnerJob:
    """One command in a thread of this program, with the same letters and the same end as a `Job`."""

    def __init__(self, arguments: list[str], tell: Callable[[dict], None]):
        Job._count += 1
        self.number, self._tell, self.cancelled = Job._count, tell, False
        self._lock, self._over = threading.Lock(), False
        self._thread = threading.Thread(target=self._work, args=(arguments,), daemon=True)
        self._thread.start()

    @property
    def running(self) -> bool:
        return self._thread.is_alive()

    def cancel(self) -> None:
        """A Ctrl-C for this one thread. It closes everything and deletes its files itself, and gives no verdict."""
        with self._lock:
            if not self._over and not self.cancelled:
                self.cancelled = True
                ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(self._thread.ident),
                                                           ctypes.py_object(KeyboardInterrupt))

    def kill(self) -> None:
        """Nobody can end a thread by force. It ends with the program."""

    def wait(self, seconds: float | None = None) -> None:
        self._thread.join(seconds)

    def _work(self, arguments: list[str]) -> None:
        inside = None
        try:
            from karoptimus.cli import live, main
            inside = live.Inside(lambda letter: self._tell({**letter, "job": self.number}))
            code = main.main([*arguments, "--json"], inside)
            with self._lock:        # from here on nobody cancels any more
                self._over = True
        except (KeyboardInterrupt, SystemExit) as end:
            self._over, code = True, getattr(end, "code", CANCELLED)
        result = None if self.cancelled or inside is None else inside.result
        self._tell({"kind": "done", "job": self.number, "code": CANCELLED if self.cancelled else code,
                    "result": result, "error": ""})


def start(arguments: list[str], tell: Callable[[dict], None], command: tuple[str, ...] | None = None):
    """A process of its own wherever the system allows one."""
    return Job(arguments, tell, command or COMMAND) if command or system.PROCESSES else InnerJob(arguments, tell)
