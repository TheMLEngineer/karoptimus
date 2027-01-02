"""Which model answers, and what has to go before it may load. One router for Karo and for everything in AI Studio.

Two parts, and both can be tested without a card. `classify_turn` reads the words of a turn and names the kind of
model for it, by fixed rules and in no time. `Router` keeps the ledger: every model that lies in the graphics memory,
with its size, in the order of its last use. A model that doesn't fit next to the others makes the oldest of them go,
one by one, and only after they are gone does it start to load.

The router starts nothing itself. A model runs in a child process that is spoken to through a pipe, so there is no port
that another program could reach. On Android it runs inside of the app, from the libraries that came with it. Either
way whoever loads a model tells the router how it is unloaded.
"""

import re
import threading
from collections import OrderedDict
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from pathlib import PurePath

AUTO, CHAT, VISION, CODING, REASONING, IMAGE, VIDEO = (
    "auto", "chat", "vision", "coding", "reasoning", "image", "video")
MODALITIES = (CHAT, VISION, CODING, REASONING, IMAGE, VIDEO)
KIND = {CODING: "code"}             # as specs/models_catalog.json calls it, where that differs
PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".heic")

# ---- What a turn asks for ----

_NEVER = re.compile(
    r"\b(?:docker|containers?|iso|disk images?|backups?|base64|html|css|matplotlib|svg|charts?|mermaid|"
    r"python scripts?|ffmpeg commands?)\b", re.IGNORECASE)
_QUESTION = re.compile(r"\s*(?:please\s+)?(?:how|what|why|when|where|which|who|is|are|does|do|did|should|can i|could i|"
                       r"explain|describe|tell|teach|write|summari[sz]e|translate)\b|.*\bhow to\b",
                       re.IGNORECASE | re.DOTALL)        # words are wanted, whatever they are about


def _wish(verbs: str, things: str) -> re.Pattern:
    """"Make me a small, quiet picture of": a verb, at most six words, the thing, and what it shows."""
    return re.compile(rf"\b(?:{verbs})\s+(?:[\w'-]+,?\s+){{0,6}}?(?:{things})\b\s*(?:$|[.,:!?]|(?:of|for|with|showing|"
                      rf"where|in which|that shows|about|from|in|on|at)\b)", re.IGNORECASE)


_VIDEO = _wish("create|generate|make|render|animate", "videos?|clips?|animations?|movies?")
_IMAGE = _wish("create|generate|draw|make|paint|render|design|sketch",
               "images?|pictures?|photos?|wallpapers?|logos?|posters?|illustrations?|drawings?|paintings?")
_CODE = re.compile(r"```|Traceback \(most recent call last\)|^\s+at [\w$.<>]+\(.*\)\s*$|\b(?:refactor|debug)\b",
                   re.IGNORECASE | re.MULTILINE)


def classify_turn(text: str, attachments: Iterable[str] = (), manual_override: str = AUTO,
                  installed: Collection[str] = ()) -> str:
    """The kind of model for this turn. `installed` names the kinds that have a model of their own here: without one
    for code, the model for chats answers those questions too."""
    if manual_override != AUTO:
        return manual_override
    low = text.lower()
    if not _NEVER.search(text):
        asks = _QUESTION.match(text) is not None
        if "[video]" in low or (not asks and _VIDEO.search(text)):
            return VIDEO
        if "[image]" in low or (not asks and _IMAGE.search(text)):
            return IMAGE
    if any(PurePath(name).suffix.lower() in PICTURES for name in attachments):
        return VISION
    return CODING if CODING in installed and _CODE.search(text) else CHAT


_ORDER = re.compile(r"^\s*(?:please\s+|(?:can|could|would) you\s+(?:please\s+)?)?(?:create|generate|make|render|"
                    r"animate|draw|paint|design|sketch)\s+(?:me\s+|us\s+)?(?:an?\s+|the\s+|some\s+)?", re.IGNORECASE)
_LENGTH = re.compile(r"\b(\d{1,2})[\s-]*(?:seconds?|secs?|s)\b(?:\s+long)?[\s,-]*", re.IGNORECASE)
_THING = re.compile(r"^(?:images?|pictures?|videos?|clips?|movies?)\s+(?:of|showing|that shows)\s+", re.IGNORECASE)


def wish(text: str) -> tuple[str, int | None]:
    """"Create a 4-second video of a paper boat" -> ("a paper boat", 4): what a model for pictures or clips is told,
    and how long a clip should last. Words that describe the picture all stay."""
    length = _LENGTH.search(text)
    rest = _LENGTH.sub("", text, count=1) if length else text
    rest = _THING.sub("", _ORDER.sub("", rest)).strip()
    return rest or text.strip(), int(length[1]) if length else None


def best(modality: str, entries: Iterable[dict]) -> dict | None:
    """The best of these models for this kind of work. The list ranks them, and a larger one of the same year ranks
    higher."""
    kind = KIND.get(modality, modality)
    able = [entry for entry in entries if kind in (entry.get("kinds") or [entry.get("kind")])]
    return max(able, key=lambda entry: (entry.get("kinds", [kind])[0] == kind, entry.get("rank", 0)), default=None)


# ---- What lies in the graphics memory ----

@dataclass(frozen=True)
class Resident:
    vram_est_mb: float | None           # None: nobody knows, so nobody may lie next to it
    unload: Callable[[], object]        # comes back when the memory is free again


class Router:
    """`usable_vram_mb` says how much all of our models together may take right now. None: nobody can tell, as without
    a graphics card or on a phone, and then there is only ever one model."""

    def __init__(self, usable_vram_mb: Callable[[], float | None] = lambda: None):
        self._usable = usable_vram_mb
        self._here: OrderedDict[object, Resident] = OrderedDict()       # the first was used the longest ago
        self._lock = threading.RLock()

    @property
    def residents(self) -> tuple[object, ...]:
        with self._lock:
            return tuple(self._here)

    @property
    def used_vram_mb(self) -> float:
        with self._lock:
            return sum(one.vram_est_mb or 0.0 for one in self._here.values())

    def _fits(self, wanted: float | None, usable: float | None) -> bool:
        if not self._here:
            return True
        if wanted is None or usable is None or any(one.vram_est_mb is None for one in self._here.values()):
            return False
        return self.used_vram_mb + wanted <= usable

    def make_room(self, name: object, vram_est_mb: float | None) -> list[object]:
        """Called before a model loads. Unloads what was used the longest ago, until the new one fits. One that is
        larger than everything there is gets the card for itself. Returns who had to go."""
        gone: list[object] = []
        self.gone(name)
        usable = self._usable() if self.residents and vram_est_mb is not None else None
        while True:
            with self._lock:
                if self._fits(vram_est_mb, usable):
                    return gone
                oldest, resident = next(iter(self._here.items()))
            resident.unload()       # without the lock, because it may wait. If it fails, nothing loads
            self.gone(oldest)
            gone.append(oldest)

    def hold(self, name: object, vram_est_mb: float | None, unload: Callable[[], object]) -> None:
        with self._lock:
            self._here[name] = Resident(vram_est_mb, unload)
            self._here.move_to_end(name)

    def touch(self, name: object) -> None:
        with self._lock:
            if name in self._here:
                self._here.move_to_end(name)

    def gone(self, name: object) -> None:
        """It has ended by itself, or somebody else has ended it."""
        with self._lock:
            self._here.pop(name, None)

    def release_all(self) -> None:
        """Every model goes, right now. One that refuses doesn't keep the others."""
        failed: BaseException | None = None
        for name in self.residents:
            with self._lock:
                resident = self._here.get(name)
            if resident is None:
                continue
            try:
                resident.unload()
            except Exception as error:      # noqa: BLE001  told below, after the others have gone
                failed = failed or error
            else:
                self.gone(name)
        if failed:
            raise failed
