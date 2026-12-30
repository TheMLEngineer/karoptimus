"""The proof that nothing leaves this machine while Karo works. Three layers, because each has a blind spot.

1. A hook inside Python refuses every connection beyond this machine before it begins, and every program and every
   written file that Karo didn't announce. It can't see what native code does.
2. A watcher reads the kernel's own tables of connections the whole time. Karo's model lives in a process of its own,
   and the watcher sits outside of it. The kernel sees native code too, but a connection shorter than the pause
   between two looks can slip through.
3. Both are tried out first, with a connection that is planted inside the watched process. A watcher that misses it
   proves nothing.
"""

import contextlib
import ipaddress
import os
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from urllib.parse import urlsplit

from karoptimus.adapters.process import children

LOOK_EVERY_S = 0.05
NOWHERE = ("192.0.2.1", 9)      # RFC 5737: this address belongs to nobody. Connecting UDP to it sends no packet
# How the watchdog asks a Mac about heat, power and the graphics chip. These two only read, and without them no model
# could be watched there. Nothing else may be asked of them.
WATCHDOG_ASKS = (("/usr/bin/pmset", "-g"), ("/usr/sbin/ioreg", "-r"))
_WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC


class ZeroEgressViolationError(RuntimeError):
    """Something tried to leave this machine, or a connection was open."""


class NotAllowed(RuntimeError):
    """Karo has no tools: it starts no programs and writes no files."""


class _State:
    hooked = False
    closed = 0              # how many blocks want the door closed
    offline = 0             # how many runs want no network. They may start programs and write files
    speaking = False        # a speech program was announced
    planting = False
    refused = 0
    thread: int | None = None


def _local(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if host is None or host in ("", "localhost"):
        return True
    try:
        return ipaddress.ip_address(str(host).split("%")[0]).is_loopback
    except ValueError:
        return False        # a name. Only asking what it means would already leave the machine


def _refuse(what: str) -> None:
    _State.refused += 1
    raise ZeroEgressViolationError(f"refused: {what}")


def _hook(event: str, arguments: tuple) -> None:
    if not (_State.closed or _State.offline):
        return
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = arguments[1]
        if isinstance(address, tuple) and not _local(address[0]) and not (
                _State.planting and address == NOWHERE and event == "socket.connect"):
            _refuse(f"{event} beyond this machine")
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        if not _local(arguments[0]):
            _refuse(f"{event} for a name on the network")
    elif event == "urllib.Request":
        if not _local(urlsplit(str(arguments[0])).hostname):
            _refuse("a web address beyond this machine")
    elif not _State.closed:
        return
    elif event in ("os.system", "os.exec", "os.posix_spawn", "os.fork", "os.forkpty", "subprocess.Popen", "pty.spawn"):
        words = tuple(map(str, arguments[1])) if len(arguments) > 1 and isinstance(arguments[1], list | tuple) else ()
        asks = words[:2] in WATCHDOG_ASKS and str(arguments[0]) == words[0]
        if not (_State.speaking or asks):
            raise NotAllowed(f"Karo starts no programs: {event}")
    elif event == "open":
        path, _, flags = arguments
        if isinstance(path, str | bytes | os.PathLike) and isinstance(flags, int) and flags & _WRITES \
                and not os.fsdecode(path).startswith("/dev/") and os.fsdecode(path) != os.devnull:
            raise NotAllowed("Karo writes no files")


def _listen() -> None:
    """A hook can never be taken out again, so it stays and asks whether the door is closed right now."""
    if not _State.hooked:
        sys.addaudithook(_hook)
        _State.hooked = True


@contextlib.contextmanager
def no_network() -> Iterator[None]:
    """For a run with --offline. Each test that needs the network leaves it out by itself. This is the second lock: a
    test that forgets it is refused before the first packet."""
    _listen()
    _State.offline += 1
    try:
        yield
    finally:
        _State.offline -= 1


@contextlib.contextmanager
def door_closed() -> Iterator[None]:
    _listen()
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True     # Python itself would write files too
    _State.closed += 1
    try:
        yield
    finally:
        _State.closed -= 1
        sys.dont_write_bytecode = before


@contextlib.contextmanager
def speaking() -> Iterator[None]:
    _State.speaking = True
    try:
        yield
    finally:
        _State.speaking = False


@contextlib.contextmanager
def planted_connection() -> Iterator[bool]:
    """A real socket with a partner outside. No packet is sent. False if this machine has no way out at all."""
    _State.planting = True
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as planted:
            try:
                planted.connect(NOWHERE)
            except OSError:
                yield False
            else:
                yield True
    finally:
        _State.planting = False


def refused() -> int:
    return _State.refused


def attempt_is_refused() -> bool:
    """Tries to leave this machine. True if the hook stops it. It doesn't count as somebody's attempt."""
    before = _State.refused
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as attempt:
            attempt.connect(NOWHERE)        # UDP: even if it worked, no packet would leave
    except ZeroEgressViolationError:
        _State.refused = before
        return True
    return False


class ThisProgram:
    """What the watcher tries itself out on. Karo's worker offers the same three things, done inside the worker."""

    def __init__(self) -> None:
        self._planted = None

    def plant(self) -> bool:
        self._planted = planted_connection()
        return self._planted.__enter__()

    def unplant(self) -> None:
        self._planted.__exit__(None, None, None)

    def attempt_is_refused(self) -> bool:
        return attempt_is_refused()

    def refused(self) -> int:
        return refused()


def _outside(pids: set[int]) -> set[str]:
    from karoptimus.adapters.here import network
    from karoptimus.adapters.shared.doors import going_out
    ours = set()
    for pid in pids:
        ours |= network.inodes_of(pid)
    return going_out(network.sockets(), ours) if ours else set()


def outside_now() -> set[str]:
    """Connections of this program and its children that go beyond this machine, from the kernel's tables."""
    return _outside({os.getpid()} | children())


def outside_of(pid: int, me_too: bool = False) -> set[str]:
    """The same for Karo's worker and what it started. Speech programs are started here, so they count as well."""
    found = {pid} | children(pid)
    return _outside(found | {os.getpid()} | children() if me_too or _State.speaking else found)


@dataclass(frozen=True)
class Proof:
    """The answer of NIC-05 for this conversation."""
    status: str                     # OK, FAIL or NOT_CHECKED
    external_connections: int | None
    looks: int
    refused: int                    # attempts that the hook stopped before they began
    plants_caught: bool
    told: str

    def document(self) -> dict:
        return {"test": "NIC-05", "status": self.status, "external_connections": self.external_connections,
                "looks": self.looks, "refused_attempts": self.refused, "plants_caught": self.plants_caught,
                "told": self.told}


class Watcher:
    """Looks at the kernel's tables until the block ends. A look that gives None was none: nothing of it ran then."""

    def __init__(self, look: Callable[[], set[str] | None] = outside_now, every_s: float = LOOK_EVERY_S, subject=None):
        self._look, self._every_s, self._subject = look, every_s, subject or ThisProgram()
        self.ended = False
        self._stop, self._thread = threading.Event(), threading.Thread(target=self._watch, daemon=True)
        self.seen: set[str] = set()
        self.looks, self.error = 0, None
        self.plants_caught = False
        self._refused_before = 0

    def try_out(self) -> bool:
        """Plants a connection and an attempt. Both have to be caught, and nothing else may be open."""
        before = self._look()
        planted = self._subject.plant()
        try:
            caught = len(self._look() - before) == 1 if planted else True
        finally:
            self._subject.unplant()
        self.plants_caught = self._subject.attempt_is_refused() and caught
        return self.plants_caught

    def _watch(self) -> None:
        while not self.error and not self._stop.wait(self._every_s):
            self._count_a_look()

    def _count_a_look(self) -> None:
        try:
            if (seen := self._look()) is not None:
                self.seen |= seen
                self.looks += 1
        except Exception as error:
            self.error = error

    def __enter__(self) -> "Watcher":
        self.try_out()
        self._refused_before = self._subject.refused()
        self._count_a_look()        # before the first word, also when this machine is so busy that threads come late
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.ended = True
        self._stop.set()
        self._thread.join(5)
        with contextlib.suppress(Exception):
            self.seen |= self._look() or set()

    def check(self) -> None:
        """Between two answers. One open connection ends the conversation."""
        if self.seen:
            raise ZeroEgressViolationError(f"{len(self.seen)} connections beyond this machine were open")

    def proof(self) -> Proof:
        refused = self._subject.refused() - self._refused_before
        if self.error or not self.looks:
            return Proof("NOT_CHECKED", None, self.looks, refused, self.plants_caught,
                         f"the watcher broke off: {self.error}")
        if not self.plants_caught:
            return Proof("NOT_CHECKED", None, self.looks, refused, False, "a planted connection wasn't noticed")
        if self.seen or refused:
            return Proof("FAIL", len(self.seen), self.looks, refused, True, "something tried to leave this machine")
        return Proof("OK", 0, self.looks, 0, True,
                     f"no connection beyond this machine in {self.looks} looks, {self._every_s * 1000:.0f} ms apart")


def worst(found: list[Proof]) -> Proof:
    """Of all workers of one conversation or one piece of work. One leak is never forgotten."""
    if not found:
        return Proof("NOT_CHECKED", None, 0, 0, False, "nobody was asked yet, or nobody can look on this system")
    return min(found, key=lambda proof: ("FAIL", "NOT_CHECKED", "OK").index(proof.status))


@contextlib.contextmanager
def watched() -> Iterator[Watcher]:
    """The door closed and the watcher awake, for one conversation."""
    from karoptimus.adapters import here  # noqa: F401  loaded before the door closes
    with door_closed(), Watcher() as watcher:
        time.sleep(0)
        yield watcher
