"""Who may hold the graphics card's memory. Tests always win: before a run, Karo's process is ended the hard way.

A test of the memory is worthless if a language model still lies in it. So the model lives in a process of its own,
starts with the first question and not with the program, and goes after 5 minutes without one. Its number is written
into a small file, so a test that somebody starts in another window finds it too.
"""

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Protocol

from karoptimus.engine.history import default_path
from karoptimus.schemas.load import write_json

IDLE_S = 300.0
FREE_WITHIN_S = 5.0


class CardNotFree(RuntimeError):
    """The process is gone or won't go, and the card still counts its memory. No test may start like this."""


class Holder(Protocol):
    pid: int
    alive: bool
    def quit(self) -> None: ...
    def kill(self) -> None: ...


def lease_path() -> Path:
    return default_path().with_name("gpu_lease.json")


def born(pid: int) -> str | None:
    """When this process began, or None if none lives. A number alone could belong to somebody else by now."""
    if sys.platform.startswith(("linux", "android")):
        try:
            state, *more = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").rpartition(")")[
                2].split()
        except OSError:
            return None
        return None if state in "ZX" else more[18]
    if sys.platform == "darwin":
        told = subprocess.run(["/bin/ps", "-o", "stat=", "-o", "lstart=", "-p", str(pid)], capture_output=True,
                              text=True, shell=False, timeout=5, check=False).stdout.split(maxsplit=1)
        return None if len(told) < 2 or told[0].startswith("Z") else told[1].strip()    # Z: it has ended
    if sys.platform == "win32":
        return _born_on_windows(pid)
    return None


def _born_on_windows(pid: int) -> str | None:
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    process = ctypes.c_void_p(kernel.OpenProcess(0x101000, False, pid))    # SYNCHRONIZE and a few plain facts
    if not process:
        return None
    try:
        # Its exit code stands there a moment before it has really ended. Only the wait tells the end itself.
        times = [ctypes.c_ulonglong() for _ in range(4)]
        if kernel.WaitForSingleObject(process, 0) == 0 or not kernel.GetProcessTimes(process,
                                                                                    *map(ctypes.byref, times)):
            return None
        return str(times[0].value)
    finally:
        kernel.CloseHandle(process)


def held_gb(pid: int) -> float | None:
    """What the driver says this process holds on the card. None: nobody here can tell."""
    from karoptimus.adapters import here
    card = here.card()
    if card is None:
        return None
    try:
        return card.programs().get(pid, 0.0)
    finally:
        card.close()


def _wait_until_free(pid: int, held: Callable[[int], float | None]) -> float | None:
    until = time.monotonic() + FREE_WITHIN_S
    while (gb := held(pid)):
        if time.monotonic() > until:
            raise CardNotFree(f"Karo's process ended, but the card still counts {gb:.2f} GB for it")
        time.sleep(0.05)
    return gb


def evict(say: Callable[[str], None] = lambda text: None, held: Callable[[int], float | None] = held_gb) -> bool:
    """Ends the worker that the file names, whichever program started it. True if there was one."""
    path = lease_path()
    try:
        lease = json.loads(path.read_text(encoding="utf-8"))
        pid, began = int(lease["pid"]), str(lease["born"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    found = pid > 0 and born(pid) == began
    if found and pid == os.getpid():        # on Android Karo works inside the program. Nobody ends himself
        raise CardNotFree("Karo is still loaded in this program. Unload the model first")
    if found:
        say("Ending Karo first, so that the card is free")
        with contextlib.suppress(OSError):         # it has just ended by itself
            os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        until = time.monotonic() + FREE_WITHIN_S
        while born(pid) == began:
            if time.monotonic() > until:
                raise CardNotFree("Karo's process doesn't end")
            time.sleep(0.02)
        _wait_until_free(pid, held)
    path.unlink(missing_ok=True)
    return found


class GPULeaseArbiter:
    """Starts the worker when it's needed and sees to it that it goes again."""

    def __init__(self, start: Callable[[], Holder], idle_s: float = IDLE_S,
                 clock: Callable[[], float] = time.monotonic, held: Callable[[int], float | None] = held_gb):
        self._start, self._idle_s, self._clock, self._held = start, idle_s, clock, held
        self._holder: Holder | None = None
        self._lock, self._busy, self._last = threading.RLock(), 0, clock()
        self._closed = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def pid(self) -> int | None:
        holder = self._holder
        return holder.pid if holder and holder.alive else None

    def held_gb(self) -> float | None:
        """0.0 without a worker, and that's how every program starts."""
        pid = self.pid
        return self._held(pid) if pid else 0.0

    @contextlib.contextmanager
    def use(self) -> Iterator[Holder]:
        """The worker, started now if there is none. It isn't idle as long as this block lasts."""
        with self._lock:
            if self._holder and not self._holder.alive:
                self._holder.kill()         # ended from outside. This only tidies up
                self._holder = None
            if self._holder is None:
                self._holder = self._start()
                self._write()
                if self._thread is None:
                    self._thread = threading.Thread(target=self._look_after, daemon=True)
                    self._thread.start()
            holder = self._holder
            self._busy += 1
        try:
            yield holder
        finally:
            with self._lock:
                self._busy -= 1
                self._last = self._clock()

    def _write(self) -> None:
        path = lease_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        new = path.with_name(f"{path.name}.{os.getpid()}")
        new.write_text(write_json({"pid": self._holder.pid, "born": born(self._holder.pid)}), encoding="utf-8",
                       newline="\n")
        os.replace(new, path)

    def _look_after(self) -> None:
        while not self._closed.wait(min(5.0, self._idle_s / 4)):
            self.tick()

    def tick(self) -> bool:
        """Unloads a worker that nobody has asked for `idle_s` seconds."""
        with self._lock:
            if self._holder is None or self._busy or self._clock() - self._last < self._idle_s:
                return False
            self.unload()
            return True

    def unload(self) -> float | None:
        """The polite way. Returns what the card still counts for the worker: 0.0, or None if nobody can tell."""
        with self._lock:
            return self._end(lambda holder: holder.quit())

    def terminate(self) -> float | None:
        """The hard way, for a test that wants to start now. It doesn't wait for an answer that is being written."""
        return self._end(lambda holder: holder.kill())

    def _end(self, how: Callable[[Holder], None]) -> float | None:
        holder, self._holder = self._holder, None
        if holder is None:
            return 0.0
        how(holder)
        left = _wait_until_free(holder.pid, self._held)
        try:
            mine = json.loads(lease_path().read_text(encoding="utf-8")).get("pid") == holder.pid
        except (OSError, ValueError, AttributeError):
            mine = False
        if mine:
            lease_path().unlink(missing_ok=True)
        return left

    def close(self) -> None:
        self._closed.set()
        self.unload()
