"""The one conversation of AI Studio: words, photos, pictures and clips in a row, whichever model answers.

    way = thread.plan("Create an image of a fox", library, found, device)
        "z-image-turbo-q4_0"        this model is here and does it
        Offer(name="flux…", …)      it isn't here yet, and one tap brings it and goes on
        Offer(name="", why="…")     this device can't, and the card says what it would need

Nothing is ever fetched because of a guess about what somebody meant. No Flet in here.
"""

from dataclasses import dataclass, field

from karoptimus.registry.models import comfortable, floor, runs_on
from karoptimus.runtime import router
from karoptimus.runtimes import manager, recipes
from karoptimus.runtimes.session import Turn
from karoptimus.shells.app.library import PARTS, REFERENCE, Library, size_of, title_of
from karoptimus.shells.app.state import DEVICE, MOBILE
from karoptimus.shells.app.workspace import Tab

DOES = {router.CHAT: "Chat offline", router.VISION: "Ask about photos offline", router.CODING: "Get help with code "
        "offline", router.REASONING: "Think through hard questions offline", router.IMAGE: "Create images offline",
        router.VIDEO: "Create videos offline"}
NEEDS = {router.VIDEO: "Offline video creation", router.IMAGE: "Offline image creation",
         router.VISION: "Reading photos offline"}
MAKES = (router.IMAGE, router.VIDEO)


@dataclass(frozen=True)
class Device:
    """What this machine has in all, not what is free right now. None: nobody knows."""
    ram_gb: float | None = None
    vram_gb: float | None = None

    @property
    def told(self) -> str:
        has = [f"{gb:.0f} GB {kind}" for gb, kind in ((self.vram_gb, "VRAM"), (self.ram_gb, "RAM")) if gb]
        return " and ".join(has) or "less"


@dataclass(eq=False)
class Offer:
    modality: str
    name: str = ""                      # the model that would do it. Empty: none can
    title: str = ""
    size: int = 0                       # bytes to fetch
    why: str = ""
    wanted: bool = False                # somebody tapped the button, so it goes on by itself once the model is here

    @property
    def head(self) -> str:
        return DOES[self.modality] if self.name else f"{NEEDS.get(self.modality, 'This')} doesn't run here"

    @property
    def button(self) -> str:
        return "Download & Create" if self.modality in MAKES else "Download & Answer"


def _does(entry: dict, modality: str) -> bool:
    return router.KIND.get(modality, modality) in (entry.get("kinds") or [entry.get("kind")])


@dataclass(eq=False)
class Thread:
    turns: list[Turn] = field(default_factory=list)     # the rooms of all models for words share this very list
    pinned: str = ""                    # the model that somebody chose by hand. Empty: Auto
    tab: Tab | None = None              # who worked last
    photos: list[str] = field(default_factory=list)
    shape: str = recipes.SHAPES[0]
    think: bool = False
    error: str = ""

    def new(self) -> None:
        self.turns.clear()
        self.photos, self.error = [], ""

    # ---- Who does it ----

    @staticmethod
    def ready(library: Library) -> list[dict]:
        """What can be chosen by hand: every model for words, pictures or clips that is here with its engine."""
        return sorted((library.entries[name] for name in library.here - PARTS if library.is_ready(name) and
                       manager.modality_of(library.entries[name]) in ("chat", "vision", *MAKES)), key=title_of)

    @staticmethod
    def _smooth(library: Library, found: dict | None, device: Device) -> set[str]:
        if found:
            return {one.name for one in library.discover(found)[0]}
        return {name for name, entry in library.entries.items()
                if "vram_est_mb" in entry and comfortable(entry, device.ram_gb, device.vram_gb)}

    def _here(self, modality: str, ready: list[dict], smooth: set[str]) -> dict | None:
        """The best one that is here and runs well. One without refusals, or the tiny one of the health check, only
        answers if somebody chose it."""
        able = [one for one in ready if _does(one, modality) and not one.get("unfiltered") and one["id"] != REFERENCE]
        if fits := [one for one in able if one["id"] in smooth]:
            return router.best(modality, fits)
        return min(able, key=size_of, default=None)

    def speaker(self, library: Library, found: dict | None = None, device: Device = Device()) -> dict | None:
        """Who would answer plain words right now."""
        return library.entries.get(self.pinned) or self._here(
            router.CHAT, self.ready(library), self._smooth(library, found, device))

    def modality(self, text: str, library: Library, found: dict | None = None, device: Device = Device()) -> str:
        """What the page is about to do with these words. The same rules as `plan`, for the line above the field."""
        if chosen := library.entries.get(self.pinned):
            kind = manager.modality_of(chosen)
            if kind in MAKES:
                return kind
            return router.VISION if self.photos else router.CHAT
        smooth, ready = self._smooth(library, found, device), self.ready(library)
        coding = {router.CODING} if self._here(router.CODING, ready, smooth) else set()
        return router.classify_turn(text, self.photos, installed=coding)

    def plan(self, text: str, library: Library, found: dict | None, device: Device) -> str | Offer:
        modality = self.modality(text, library, found, device)
        chosen = library.entries.get(self.pinned)
        if chosen and library.is_ready(self.pinned) and (modality != router.VISION or "eyes" in chosen):
            return self.pinned
        smooth, ready = self._smooth(library, found, device), self.ready(library)
        if here := self._here(modality, ready, smooth):
            return here["id"]
        return self._offer(modality, library, smooth, device) or self._cannot(modality, library, device)

    @staticmethod
    def _offer(modality: str, library: Library, smooth: set[str], device: Device) -> Offer | None:
        able = [entry for name, entry in library.entries.items() if name not in PARTS and _does(entry, modality) and
                not entry.get("unfiltered") and entry.get("list") != "research" and name != REFERENCE
                and "vram_est_mb" in entry and library.can_open(name)]
        chosen = router.best(modality, [one for one in able if one["id"] in smooth]) or min(
            (one for one in able if runs_on(one, device.ram_gb, device.vram_gb)), key=size_of, default=None)
        return chosen and Offer(modality, chosen["id"], title_of(chosen), library.to_fetch(chosen["id"]))

    @staticmethod
    def _cannot(modality: str, library: Library, device: Device) -> Offer:
        does = NEEDS.get(modality, DOES[modality])
        able = [entry for name, entry in library.entries.items() if _does(entry, modality) and "vram_est_mb" in entry
                and library.can_open(name)]
        if not able:
            return Offer(modality, why=f"{does} has no engine for this {DEVICE} yet. It works in KarOptimus on a "
                                       "computer." if MOBILE else
                                       f"{does} has no engine for this system yet.")
        vram, ram = floor(able)
        return Offer(modality, why=f"{does} needs at least {vram:.0f} GB VRAM or {ram:.0f} GB RAM. "
                                   f"Your {DEVICE} has {device.told}.")

    # ---- What stands on the page ----

    def show(self, text: str, offer: Offer) -> None:
        self.turns += [Turn("user", text, tuple(self.photos), aside=True), Turn("assistant", aside=True, offer=offer)]
        self.photos = []

    def begin(self, text: str) -> tuple[Turn, Turn]:
        """A picture or a clip begins. Its place is there at once."""
        pair = Turn("user", text, aside=True), Turn("assistant", aside=True)
        self.turns += pair
        return pair

    def drop(self, *turns: Turn) -> None:
        for turn in turns:
            if any(turn is one for one in self.turns):
                del self.turns[next(at for at, one in enumerate(self.turns) if one is turn)]

    def question_of(self, answer: Turn) -> Turn:
        return self.turns[next(at for at, one in enumerate(self.turns) if one is answer) - 1]

    def waiting(self, library: Library) -> Turn | None:
        """An offer that somebody took, and its model has arrived."""
        return next((turn for turn in self.turns if turn.offer and turn.offer.wanted
                     and library.is_ready(turn.offer.name)), None)
