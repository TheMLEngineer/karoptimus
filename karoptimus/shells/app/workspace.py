"""The open models of AI Studio, one tab each. No Flet in here: studio.py only draws what these say.

A tab holds nothing until somebody uses it. Then its worker takes the card, whoever held it before gives it back, and
after 2 quiet minutes, when a phone shows another app or when a health check begins, the card is empty again.
"""

import asyncio
import contextlib
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from karoptimus.adapters import here
from karoptimus.engine.gpu_lease import CardNotFree
from karoptimus.karo.egress import ZeroEgressViolationError
from karoptimus.karo.worker import WorkerDied, WorkerError
from karoptimus.runtime.atomic import copy
from karoptimus.runtimes import manager, recipes, session
from karoptimus.runtimes.worker import READS, hears
from karoptimus.shells.app.library import Speeds, size_of, title_of
from karoptimus.shells.app.state import DEVICE, MOBILE

TROUBLE = (WorkerDied, WorkerError, CardNotFree, ZeroEgressViolationError, manager.NotHere, OSError, ValueError)
STOP_WITHIN_S = 20          # an engine that doesn't hear Stop until then is ended, and the card is free
LARGE = 10_000_000_000      # bytes. A model from this size on takes a while to wake up
LONG_ENOUGH_S = 20          # a shorter recording says nothing about the speed: the engine always hears 30 s at once
KEEP_DAYS = 7               # pictures that nobody saved
RECORDINGS = [ending.lstrip(".") for ending in READS] + ["m4a"]


@dataclass(eq=False)
class Tab:
    name: str
    title: str
    modality: str
    room: session.Workspace
    busy: bool = False
    said: str = ""                          # what happens right now, in a few words
    share: float | None = None              # how far. None: nobody can tell
    error: str = ""
    loaded: bool = False
    held_gb: float | None = 0.0             # None: nobody can tell
    egress: dict | None = None
    # What the person has set up for the next piece of work
    photos: list[str] = field(default_factory=list)
    think: bool = False
    shape: str = recipes.SHAPES[0]
    preview: Path | None = None
    recording: str = ""
    stopped: bool = False
    number: int = 0                         # of the piece of work

    @property
    def chats(self) -> bool:
        return self.modality in ("chat", "vision")

    @property
    def shared(self) -> bool:
        """The main memory helps the card with this model."""
        return bool(getattr(self.room, "shared", False))

    @property
    def may_think(self) -> bool:
        return bool(self.room.about.get("may_think")) and not self.room.about.get("thinks")


def plain(error: Exception) -> str:
    """An error of the engine in words that help."""
    told = str(error).strip() or type(error).__name__
    low = told.lower()
    if "too little memory free" in low or "of main memory" in low:
        return (f"This {DEVICE} has too little memory free right now. Close a few {'apps' if MOBILE else 'programs'} "
                "and try again.")
    if "doesn't fit" in low or "didn't fit" in low or "out of memory" in low or "failed to load" in low:
        return ("There isn't enough free graphics memory right now. Close other programs that use the graphics card, "
                "or open a smaller model.")
    return told[:300]


class Desk:
    def __init__(self, folder: Callable[[], Path], made: Path, speeds: Speeds,
                 taken: Callable[[], str] = lambda: "", make: Callable[..., session.Workspace] = session.workspace,
                 resting: Callable[..., contextlib.AbstractContextManager] = lambda *_: contextlib.nullcontext()):
        """`taken` says who else uses the machine right now, and nothing if nobody does. `resting` keeps the downloads
        quiet while an AI works, where that's needed."""
        self._resting = resting
        self._folder, self.made, self._speeds, self._taken, self._make = folder, made, speeds, taken, make
        self.tabs: list[Tab] = []
        self.let_go: list[Callable[[], None]] = []      # told when everything has to be given back at once

    # ---- Tabs ----

    def tab(self, name: str | None) -> Tab | None:
        return next((tab for tab in self.tabs if tab.name == name), None)

    def open(self, entry: dict) -> Tab:
        """At once, because nothing is loaded yet."""
        if found := self.tab(entry["id"]):
            return found
        made = Tab(entry["id"], title_of(entry), manager.modality_of(entry),
                   self._make(entry, self.made, self._folder()))
        self.tabs.append(made)
        return made

    async def close(self, tab: Tab) -> None:
        if tab in self.tabs:
            self.tabs.remove(tab)
        await asyncio.to_thread(tab.room.close)

    @property
    def busy(self) -> Tab | None:
        return next((tab for tab in self.tabs if tab.busy), None)

    def look(self) -> bool:
        """The arbiter ends an idle worker by itself, and another tab may have taken the card. True if so."""
        changed = False
        for tab in self.tabs:
            loaded = tab.room.arbiter.pid is not None
            if loaded != tab.loaded:
                tab.loaded, changed = loaded, True
                if not loaded:
                    tab.held_gb = 0.0
        return changed

    # ---- Work ----

    async def _work(self, tab: Tab, said: str, action: Callable) -> object | None:
        """One piece of work of one tab. What goes wrong becomes a sentence in this tab."""
        if self.busy:
            tab.error = f"{self.busy.title} is still working. One thing at a time, or both would be slow."
            return None
        if told := self._taken():
            tab.error = told
            return None
        tab.busy, tab.error, tab.said, tab.share, tab.stopped = True, "", said, None, False
        tab.number += 1

        def quietly() -> object:
            with self._resting(tab.title, tab.room.stop):
                return action()
        try:
            return await asyncio.to_thread(quietly)
        except TROUBLE as error:
            tab.error = "" if tab.stopped else plain(error)
            return None
        finally:
            tab.busy, tab.said, tab.share, tab.preview = False, "", None, None
            tab.loaded = tab.room.arbiter.pid is not None
            tab.held_gb = await asyncio.to_thread(tab.room.arbiter.held_gb)
            tab.egress = tab.room.proof().document()

    async def ask(self, tab: Tab, question: str) -> bool:
        if not question.strip():
            return False
        photos, tab.photos = tuple(tab.photos), []

        def say(_: str) -> None:
            tab.said = ""
        waking = ("Thinking" if tab.loaded else "Waking up. A large model takes a moment"
                  if size_of(tab.room.entry) > LARGE else "Waking up")
        answer = await self._work(tab, waking, lambda: tab.room.ask(question, say, photos, tab.think))
        if answer is None:
            tab.photos = list(photos) if tab.error else []
            return False
        if answer.tok_s:
            self._speeds.note(tab.name, answer.tok_s)
        return True

    async def draw(self, tab: Tab, prompt: str, lasts_s: int | None = None) -> bool:
        def say(share: float, word: str) -> None:
            tab.share, tab.said = share, word
        self.made.mkdir(parents=True, exist_ok=True)
        preview = self.made / "preview.png"
        preview.unlink(missing_ok=True)

        def work() -> session.Picture:
            tab.preview = preview
            return tab.room.draw(prompt, tab.shape, say, preview, lasts_s=lasts_s)
        picture = await self._work(tab, "Warming up", work)
        if picture is not None:
            self._speeds.note(tab.name, picture.seconds)
        return picture is not None

    async def listen(self, tab: Tab, recording: Path) -> bool:
        if not hears(recording.name):
            tab.error = ("This recording can't be read here. Choose a .wav or an .mp3 file."
                         if recording.suffix.lower() in (".m4a", ".aac", ".mp4") else
                         "Choose a recording that ends in .wav, .mp3 or .m4a.")
            return False

        def say(share: float, word: str) -> None:
            tab.share, tab.said = share, word
        tab.recording = recording.name
        found = await self._work(tab, "Listening", lambda: tab.room.listen(recording, say))
        if found is not None and found.lasts_s >= LONG_ENOUGH_S:
            self._speeds.note(tab.name, found.pace)
        return found is not None

    async def read(self, tab: Tab, chosen: list[Path]) -> bool:
        """Files or folders, for a model that finds texts."""
        def say(share: float, word: str) -> None:
            tab.share, tab.said = share, word
        rate = await self._work(tab, "Reading", lambda: tab.room.read(chosen, say))
        if rate:
            self._speeds.note(tab.name, rate)
        return rate is not None

    async def find(self, tab: Tab, question: str) -> bool:
        if not question.strip():
            return False
        return await self._work(tab, "Searching", lambda: tab.room.find(question)) is not None

    def stop(self, tab: Tab) -> None:
        if tab.busy:
            tab.stopped, tab.said = True, "Stopping"
            tab.room.stop()
            last = threading.Timer(STOP_WITHIN_S, self._end, (tab, tab.number))
            last.daemon = True
            last.start()

    @staticmethod
    def _end(tab: Tab, number: int) -> None:
        """A large model may read a long question for minutes before it hears anything."""
        if tab.busy and tab.number == number:
            with contextlib.suppress(*TROUBLE):
                tab.room.free()

    # ---- The card ----

    async def free(self, tab: Tab) -> None:
        tab.stopped = tab.busy
        tab.held_gb = await asyncio.to_thread(tab.room.free)
        tab.loaded = tab.room.arbiter.pid is not None

    async def free_all(self) -> None:
        for tab in self.tabs:
            if tab.room.arbiter.pid is not None:
                await self.free(tab)

    def release_all(self) -> None:
        """At once, also in the middle of an answer."""
        for tab in self.tabs:
            tab.stopped = tab.busy
            tab.held_gb, tab.loaded = tab.room.arbiter.terminate(), False
        for told in self.let_go:
            told()

    def close_all(self) -> None:
        for tab in self.tabs:
            tab.room.close()
        self.tabs.clear()

    def tidy(self) -> None:
        """Pictures of last week that nobody saved."""
        with_age = [(path, path.stat().st_mtime) for path in self.made.glob("*") if path.is_file()] \
            if self.made.is_dir() else []
        for path, changed in with_age:
            if time.time() - changed > KEEP_DAYS * 86400:
                path.unlink(missing_ok=True)


# ---- An answer, cut into words and programs ----

_FENCE = re.compile(r"^[ \t]*```([^\n`]*)$", re.MULTILINE)


def pieces(text: str) -> list[tuple[str, str]]:
    """[("", words), ("python", code), …]. A program that is still being written counts too."""
    found, at, inside = [], 0, None
    for mark in _FENCE.finditer(text):
        part = text[at:mark.start()].strip("\n")
        if part.strip() or inside is not None:
            found.append((inside or "code", part) if inside is not None else ("", part))
        inside, at = (mark[1].strip() if inside is None else None), mark.end()
    rest = text[at:].strip("\n")
    if rest.strip():
        found.append((inside or "code", rest) if inside is not None else ("", rest))
    return found


def harmless(words: str) -> str:
    """An answer may name a picture somewhere on the internet, and the window would fetch it. So no answer gets a
    picture, only its name."""
    return re.sub(r"!\s*\[", "[", words)


# ---- Clips ----

def still(clip: bytes) -> bytes | None:
    """The first picture of a clip, as a picture of its own. None: this file is no clip. A WebP is a list of chunks,
    each with 4 letters, its length and its bytes, and a frame (ANMF) holds one picture behind 16 bytes about it."""
    if clip[:4] != b"RIFF" or clip[8:12] != b"WEBP":
        return None
    at = 12
    while at + 8 <= len(clip):
        size = int.from_bytes(clip[at + 4:at + 8], "little")
        if clip[at:at + 4] == b"ANMF":
            frame = clip[at + 24:at + 8 + size]
            place = 0
            while place + 8 <= len(frame):              # the see-through part, if there is one, isn't needed
                long = 8 + int.from_bytes(frame[place + 4:place + 8], "little")
                if frame[place:place + 4] in (b"VP8 ", b"VP8L"):
                    chunk = frame[place:place + long + long % 2]
                    return b"RIFF" + (4 + len(chunk)).to_bytes(4, "little") + b"WEBP" + chunk
                place += long + long % 2
        at += 8 + size + size % 2
    return None


# ---- Where pictures go ----

def pictures_folder() -> Path:
    """The person's own folder for pictures, whatever it's called in their language."""
    if here.NAME == "linux" and (program := shutil.which("xdg-user-dir")):
        told = subprocess.run([program, "PICTURES"], capture_output=True, text=True, timeout=5, shell=False,
                              stdin=subprocess.DEVNULL).stdout.strip()
        if told and Path(told) != Path.home():
            return Path(told)
    if here.NAME == "windows":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
                return Path(os.path.expandvars(winreg.QueryValueEx(key, "My Pictures")[0]))
        except OSError:
            pass
    return Path.home() / "Pictures"


def save_picture(made: Path, folder: Path | None = None) -> Path:
    """A copy in Pictures/KarOptimus. It never replaces another one."""
    where = (folder or pictures_folder()) / "KarOptimus"
    where.mkdir(parents=True, exist_ok=True)
    target, count = where / made.name, 2
    while target.exists():
        if target.read_bytes() == made.read_bytes():
            return target
        target, count = where / f"{made.stem}-{count}{made.suffix}", count + 1
    copy(made, target)
    return target
