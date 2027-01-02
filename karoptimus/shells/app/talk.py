"""The microphone of AI Studio and of Karo: from the first tap to words in the message field. No Flet in here.

One tap begins, one tap ends, and the words stand in the field. They are never sent by themselves, because every engine
mishears now and then, and the person should see it first. A recording belongs to the field where it began. Whoever goes
somewhere else, starts a check, or takes the phone app off the screen has ended it, so no microphone stays open unseen.
"""

import asyncio
import contextlib
import math
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from karoptimus.karo.worker import WorkerDied, WorkerError
from karoptimus.runtimes import dictation
from karoptimus.shells.app.library import Library
from karoptimus.shells.app.state import DEVICE

OFF, OPENING, LISTENING, WRITING = "", "opening", "listening", "writing"
BEAT_S = 0.05
GONE_WITHIN_S = 10
LAST_S = 10             # so long before the end of a recording its time changes its colour
QUIET_DB, LOUD_DB = -52.0, -12.0        # between these a bar grows from a dot to its full height

TITLE = "Talk instead of typing"
WHY = f"Your words become text right on this {DEVICE}. Your voice is never saved and never sent."
HONEST = "Made for English. Hindi, Tamil and many other languages don't come out well yet."
READY = "Ready. Tap the microphone and speak."
NO_WORDS = "No words arrived. Check that the right microphone is on, then try again."
STOPPED = "The microphone's engine stopped before it was done. Try it once more."
CHECKING = "A health check is running. The microphone works again right after it."


def bars(levels: Sequence[float], count: int) -> list[float]:
    """The last loudnesses as heights from 0 to 1, the newest at the right. Ears count in decibels, so this does too."""
    last = list(levels)[-count:]
    heights = [(20 * math.log10(max(level, 1e-6)) - QUIET_DB) / (LOUD_DB - QUIET_DB) for level in last]
    return [0.0] * (count - len(heights)) + [min(1.0, max(0.0, height)) for height in heights]


def joined(before: str, said: str, most: int | None = None) -> str:
    """What was in the field stays, and the new words come behind it."""
    return " ".join(part for part in (before.strip(), said) if part)[:most]


class Talk:
    def __init__(self, library: Library, folder: Callable[[], Path], checking: Callable[[], bool],
                 possible: Callable[[], bool] = dictation.possible, choose: Callable[[], str] = dictation.chosen_here,
                 make: Callable[..., dictation.Recording] = dictation.Recording,
                 choose_for_hindi: Callable[[], str] = dictation.for_hindi_here,
                 resting: Callable[..., contextlib.AbstractContextManager] = lambda *_: contextlib.nullcontext()):
        self._library, self._folder, self._checking, self._resting = library, folder, checking, resting
        self._possible, self._choose, self._make = possible, choose, make
        self.possible = False               # nobody sees a button before this is known
        self._chosen, self._choose_for_hindi = dictation.BASE, choose_for_hindi
        self.hindi, self._for_hindi = False, dictation.SMALL        # `hindi`: Karo is set to it
        self.phase, self.place = OFF, ""    # `place`: the field that the words belong to
        self._recording: dictation.Recording | None = None
        self._enough = self._cancelled = False

    def look(self) -> None:
        """Once, in a thread: can this machine do it, and which model suits it? A machine that can't gets no button."""
        with contextlib.suppress(Exception):
            self._chosen, self._for_hindi = self._choose(), self._choose_for_hindi()
            self.possible = self._possible()

    # ---- The model ----

    @property
    def model(self) -> str:
        """The one that suits this machine, or another one that is here already."""
        names = (*((self._for_hindi, dictation.TURBO) if self.hindi else ()), self._chosen, dictation.SMALL,
                 dictation.BASE, dictation.TINY)
        return next((name for name in names if self._library.is_ready(name)), self._chosen)

    @property
    def better_for_hindi(self) -> str | None:
        """A larger model to offer. Only to somebody who has chosen Hindi, and only as long as it isn't here."""
        wanted = self.hindi and self.possible and not self._library.is_ready(self._for_hindi)
        return self._for_hindi if wanted else None

    @property
    def ready(self) -> bool:
        return self._library.is_ready(self.model)

    # ---- A recording ----

    @property
    def seconds(self) -> float:
        return self._recording.seconds if self._recording else 0.0

    @property
    def nearly_over(self) -> bool:
        return self.seconds >= dictation.LONGEST_S - LAST_S

    @property
    def levels(self) -> list[float]:
        return list(self._recording.levels) if self._recording else []

    async def listen(self, place: str) -> str:
        """Lasts from the first tap to the words. An empty text: somebody has changed their mind."""
        if self.phase:
            return ""
        if self._checking():
            raise ValueError(CHECKING)
        self.phase, self.place, self._enough, self._cancelled = OPENING, place, False, False
        rest = self._resting("The microphone", self.cancel)
        rests = False
        try:
            await asyncio.to_thread(rest.__enter__)
            rests = True
            recording = self._recording = self._make(self._library.entries[self.model], self._folder())
            recording.begin()
            while not (self._enough or self._cancelled or recording.ended):
                await asyncio.sleep(BEAT_S)
                if recording.hears:
                    self.phase = LISTENING
            if self._cancelled:
                return ""
            if recording.error:             # told at once, before the engine is up
                raise recording.error
            self.phase = WRITING
            said = await asyncio.to_thread(recording.finish)
            if not said and not self._cancelled:
                raise ValueError(NO_WORDS)
            return "" if self._cancelled else said
        except (WorkerDied, WorkerError) as error:
            if self._cancelled:             # that's how it ends when somebody stops it in the middle
                return ""
            told = str(error).removeprefix("CantHear: ")
            raise RuntimeError(told if isinstance(error, WorkerError) else STOPPED) from error
        finally:
            await asyncio.to_thread(self._let_go)
            if rests:
                rest.__exit__(None, None, None)

    def _let_go(self) -> None:
        recording, self._recording = self._recording, None
        if recording:
            recording.cancel()              # after `finish` there's nothing left to do for it
        self.phase, self.place = OFF, ""

    def enough(self) -> None:
        """Done speaking. Now it's written down."""
        self._enough = True

    def cancel(self) -> None:
        """At any time. The words are gone, and so is the sound."""
        if self.phase:
            self._cancelled = True
            if recording := self._recording:        # the window doesn't wait for it
                threading.Thread(target=recording.cancel, daemon=True).start()

    async def leave(self) -> None:
        """The same, and back only when nothing of it runs any more. For whoever needs the whole machine now."""
        self.cancel()
        until = time.monotonic() + GONE_WITHIN_S
        while self.phase and time.monotonic() < until:
            await asyncio.sleep(BEAT_S)

    def close(self) -> None:
        """The window closes. No microphone and no engine stay behind."""
        self._cancelled = True
        if recording := self._recording:
            recording.cancel()

    def seen(self, place: str) -> None:
        """Which field stands on the screen. An open microphone that nobody sees is closed."""
        if self.phase in (OPENING, LISTENING) and place != self.place:
            self.cancel()
