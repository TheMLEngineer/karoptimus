"""Who has the machine right now: a check, an AI, a download, or nobody.

A check has it alone, because a second load would falsify both. While a check runs or an AI answers, downloads rest,
so whatever leaves the machine in that time is worth an alarm (NIC-05). They go on where they stopped.
"""

import contextlib
import threading
from collections.abc import Callable, Iterator
from typing import Protocol

from karoptimus.contracts.types import Mode
from karoptimus.runtime.cancel import CancellationToken

LEAVE_WITHIN_S = 2.0        # an app that left the screen of a phone has no more time than that
GIVE_WAY_S = 3.0


class Busy(RuntimeError):
    """One thing at a time. Its text says what else is going on."""


class Downloads(Protocol):
    """What the queue of the downloads offers."""

    @property
    def active(self) -> bool: ...
    def pause(self) -> None: ...
    def go_on(self) -> None: ...
    def wait_still(self) -> bool: ...


class Session:
    def __init__(self, downloads: Downloads):
        self._downloads, self._lock = downloads, threading.Lock()
        self._changed = threading.Condition(self._lock)
        self._mode = Mode.IDLE
        self._holders: dict[CancellationToken, str] = {}

    @property
    def mode(self) -> Mode:
        with self._lock:
            mode = self._mode
        return Mode.DOWNLOADING if mode is Mode.IDLE and self._downloads.active else mode

    def _no_check(self) -> None:
        if self._mode is Mode.CHECKING:
            raise Busy("A health check is running. Wait for it, or stop it.")

    def enter(self, mode: Mode, who: str, token: CancellationToken | None = None) -> CancellationToken:
        """An AI and its voice may work side by side. A check waits a moment for them, and then has it alone."""
        token = token or CancellationToken()
        with self._changed:
            self._no_check()
            if mode is Mode.CHECKING and not self._changed.wait_for(lambda: not self._holders, GIVE_WAY_S):
                raise Busy(f"{next(iter(self._holders.values()))} is still working. Wait for it, or stop it.")
            self._no_check()                        # another one may have come first while this one waited
            self._mode = mode
            self._holders[token] = who
            self._downloads.pause()
        return token

    def leave(self, token: CancellationToken) -> None:
        with self._changed:
            if self._holders.pop(token, None) is not None and not self._holders:
                self._mode = Mode.IDLE
                self._downloads.go_on()
            self._changed.notify_all()

    @contextlib.contextmanager
    def ai(self, who: str = "An AI", stop: Callable[[], None] | None = None) -> Iterator[CancellationToken]:
        """`stop` ends its answer, from any thread."""
        token = self.enter(Mode.AI, who, CancellationToken(stop))
        try:
            if not self._downloads.wait_still():
                raise Busy("A download is just being paused. Try again in a moment.")
            yield token
        finally:
            self.leave(token)

    def cancel(self) -> None:
        """Asks everybody to stop between two steps."""
        with self._lock:
            tokens = list(self._holders)
        for token in tokens:
            token.cancel()

    def put_away(self, release_all: Callable[[], None], within_s: float = LEAVE_WITHIN_S) -> bool:
        """The app left the screen: stop, wait a moment, and then give back every byte, whoever still works. Returns
        whether everybody had stopped by then."""
        self.cancel()
        with self._changed:
            stopped = self._changed.wait_for(lambda: not self._holders, within_s)
        release_all()
        return stopped
