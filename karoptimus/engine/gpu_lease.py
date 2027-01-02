"""Who may hold the graphics card's memory. Tests always win: before a run, Karo's process is ended the hard way.

A test of the memory is worthless if a language model still lies in it. So the model lives in a process of its own,
starts with the first question and not with the program, and goes after 2 minutes without one. Its number is written
into a small file, so a test that somebody starts in another window finds it too.

The same holds for everything else that wants the card: a chat, a picture, a recording. The router (runtime/router.py)
decides who may stay when the next one comes. Two may lie next to each other if both sizes are known and both really
fit. Otherwise the one that was used the longest ago goes first. A worker may have a child that does the work, such as
the engine for pictures. They count as one, and they go together.
"""

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Protocol

from karoptimus.adapters.process import children
from karoptimus.engine.history import default_path
from karoptimus.runtime import atomic
from karoptimus.runtime.router import Router
from karoptimus.schemas.load import write_json

IDLE_S = 120.0
FREE_WITHIN_S = 5.0
SPARE_MB = 1000            # of the card, for everybody else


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
        told = subprocess.run(["/bin/ps", "-o", "stat=", "-o", "lstart=", "-p", str(pid)], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, shell=False, timeout=5, check=False).stdout.split(
                                  maxsplit=1)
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


def _named() -> list[tuple[int, str]]:
    """The workers that the file names, dead or alive."""
    try:
        lease = json.loads(lease_path().read_text(encoding="utf-8"))
        return [(int(one["pid"]), str(one["born"])) for one in (lease, *lease.get("others", ()))]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def _alive() -> list[tuple[int, str]]:
    return [(pid, began) for pid, began in _named() if pid > 0 and born(pid) == began]


def loaded() -> bool:
    """Is a worker of Karo alive, in whichever window?"""
    return bool(_alive())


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


def family(pid: int) -> dict[int, str]:
    """This process and everything that it started, each with its birth. Asked before anybody is ended: a child whose
    parent is gone can't be found any more."""
    return {one: began for one in (pid, *children(pid)) if (began := born(one)) is not None}


def end(kin: dict[int, str]) -> None:
    """The hard way. The parent goes first, so it can't start another one."""
    for pid, began in kin.items():
        if born(pid) == began:
            with contextlib.suppress(OSError):         # it has just ended by itself
                os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))


def _held_by(kin: Iterable[int], held: Callable[[int], float | None]) -> float | None:
    """None if nobody can tell for any of them."""
    told = [gb for pid in kin if (gb := held(pid)) is not None]
    return sum(told) if told else None


def _wait_until_free(kin: Iterable[int], held: Callable[[int], float | None]) -> float | None:
    until = time.monotonic() + FREE_WITHIN_S
    while (gb := _held_by(kin, held)):
        if time.monotonic() > until:
            raise CardNotFree(f"Karo's process ended, but the card still counts {gb:.2f} GB for it")
        time.sleep(0.05)
    return gb


def evict(say: Callable[[str], None] = lambda text: None, held: Callable[[int], float | None] = held_gb,
          but: Iterable[int] = ()) -> bool:
    """Ends every worker that the file names, whichever program started it, except those in `but`. True if there was
    one."""
    found = [(pid, began) for pid, began in _alive() if pid not in set(but)]
    if any(pid == os.getpid() for pid, _ in found):     # on Android Karo works inside the program. Nobody ends himself
        raise CardNotFree("Karo is still loaded in this program. Unload the model first")
    if found:
        say("Ending Karo first, so that the card is free")
        kin = {one: birth for pid, began in found for one, birth in (family(pid) | {pid: began}).items()}
        end(kin)
        until = time.monotonic() + FREE_WITHIN_S
        while any(born(one) == birth for one, birth in kin.items()):
            if time.monotonic() > until:
                raise CardNotFree("Karo's process doesn't end")
            time.sleep(0.02)
        _wait_until_free(kin, held)
    if not but and _named():
        lease_path().unlink(missing_ok=True)
    return bool(found)


def usable_vram_mb() -> float | None:
    """What all of our models together may take: what is free on the card, and what they hold already. None without a
    card, or if the driver doesn't tell both."""
    from karoptimus.adapters import here
    if not (card := here.card()):
        return None
    try:
        told, programs = card.memory_gb(), card.programs()
    finally:
        card.close()
    if not told:
        return None
    ours = {pid for lease in ROUTER.residents if (one := lease.pid) for pid in (one, *children(one))}
    return 1000 * (told[0] + sum(gb for pid, gb in programs.items() if pid in ours)) - SPARE_MB


_STARTING = threading.Lock()                            # two that want the card at once come one after the other
ROUTER = Router(usable_vram_mb)


class GPULeaseArbiter:
    """Starts the worker when it's needed and sees to it that it goes again. The router knows all
    arbiters of this program. `vram_est_mb` is what the model will need. None: unknown, so it lies there alone."""

    def __init__(self, start: Callable[[], Holder], idle_s: float = IDLE_S,
                 clock: Callable[[], float] = time.monotonic, held: Callable[[int], float | None] = held_gb,
                 vram_est_mb: float | None = None):
        self.vram_est_mb = vram_est_mb
        self._start, self._idle_s, self._clock, self._held = start, idle_s, clock, held
        self._holder: Holder | None = None
        self._lock, self._busy, self._last = threading.RLock(), 0, clock()
        self._closed = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def pid(self) -> int | None:
        holder = self._holder
        return holder.pid if holder and holder.alive else None

    @property
    def busy(self) -> bool:
        return self._busy > 0

    def held_gb(self) -> float | None:
        """0.0 without a worker, and that's how every program starts."""
        pid = self.pid
        return _held_by((pid, *children(pid)), self._held) if pid else 0.0

    @contextlib.contextmanager
    def use(self) -> Iterator[Holder]:
        """The worker, started now if there is none. It isn't idle as long as this block lasts."""
        with self._lock:
            if self._holder and not self._holder.alive:
                self._holder.kill()         # ended from outside. This only tidies up
                self._holder = None
                ROUTER.gone(self)
            if self._holder is None:
                with _STARTING:
                    self._make_room()
                    self._holder = self._start()
                    ROUTER.hold(self, self.vram_est_mb, self.give_way)
                    self._write()
                if self._thread is None:
                    self._thread = threading.Thread(target=self._look_after, daemon=True)
                    self._thread.start()
            ROUTER.touch(self)
            holder = self._holder
            self._busy += 1
        try:
            yield holder
        finally:
            with self._lock:
                self._busy -= 1
                self._last = self._clock()

    def _make_room(self) -> None:
        ROUTER.make_room(self, self.vram_est_mb)
        evict(held=self._held, but=[pid for other in ROUTER.residents if (pid := other.pid)])

    def give_way(self) -> None:
        """Somebody else wants the card. Politely if there is time, at once in the middle of an answer."""
        if self._holder is None:            # it's ending already, or it's waiting for its own turn to start
            return
        if self._busy:
            self.terminate()
        else:
            self.unload()

    @staticmethod
    def _write() -> None:
        """Every worker of this program, the newest first."""
        here = [{"pid": pid, "born": born(pid)} for other in reversed(ROUTER.residents) if (pid := other.pid)]
        if here:
            atomic.write(lease_path(), write_json(here[0] | {"others": here[1:]}))
        else:
            lease_path().unlink(missing_ok=True)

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
        kin = (holder.pid,) if holder.pid == os.getpid() else (holder.pid, *children(holder.pid))
        how(holder)
        left = _wait_until_free(kin, self._held)
        ROUTER.gone(self)
        if holder.pid in (pid for pid, _ in _named()):
            self._write()
        return left

    def close(self) -> None:
        self._closed.set()
        self.unload()
