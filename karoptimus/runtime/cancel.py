"""Stopping work politely. Nobody is torn out of the middle of a step: whoever works asks between two steps, and ends
by itself, with every file closed and every byte given back."""

import threading
from collections.abc import Callable
from contextvars import ContextVar


class Cancelled(KeyboardInterrupt):
    """A person wants this to end. It isn't an Exception, so nothing that catches errors can swallow it."""


class CancellationToken:
    """One for each piece of work. `tell` passes the wish on to a program outside of this one, once."""

    def __init__(self, tell: Callable[[], None] | None = None):
        self._wanted, self._tell, self._lock = threading.Event(), tell, threading.Lock()
        self._over = False

    def cancel(self) -> bool:
        """From any thread. False: it came too late, or it was said before."""
        with self._lock:
            if self._over or self._wanted.is_set():
                return False
            self._wanted.set()
        if self._tell:
            self._tell()
        return True

    def finish(self) -> bool:
        """The work has its result. From here on nobody can cancel it. False: somebody already has."""
        with self._lock:
            self._over = True
            return not self._wanted.is_set()

    def is_cancelled(self) -> bool:
        return self._wanted.is_set()

    def check(self) -> None:
        """Called at least ten times a second by everything that takes long."""
        if self._wanted.is_set():
            raise Cancelled


_MINE: ContextVar[CancellationToken | None] = ContextVar("token", default=None)


def work_under(token: CancellationToken) -> None:
    """Everything that this thread does from now on ends with this token."""
    _MINE.set(token)


def check() -> None:
    """For work that doesn't know who has started it. Without a token it does nothing."""
    if token := _MINE.get():
        token.check()
