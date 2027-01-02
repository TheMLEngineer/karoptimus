"""The models of AI Studio: which ones fit, which ones are here, and the queue that fetches them. No Flet in here.

One `Get` brings everything that a model needs, its engine included, checked by SHA-256. Downloads run one after the
other in a thread, beside a chat, and wait while the hardware is tested, because both would falsify the numbers. A
download that was stopped goes on where it was.
"""

import contextlib
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from karoptimus.engine import kinds, matcher, spill
from karoptimus.engine.gguf_meta import read_header
from karoptimus.karo import voice
from karoptimus.registry.models import comfortable, installed_companions, installed_models, license_page, shape
from karoptimus.runtime import atomic
from karoptimus.runtime.room import enough_for, room
from karoptimus.runtimes import dictation, manager
from karoptimus.schemas.load import write_json

REST_WITHIN_S = 15.0        # a line that hangs is given up by the downloader before that
ALL, UNFILTERED = "all", kinds.UNFILTERED_KEY
FILTERS = {ALL: "All", "chat": "Chat", "code": "Code", "reasoning": "Reasoning", "vision": "Vision", "image": "Image",
           "audio": "Audio", "video": "Video", "embed": "Search"}
REFERENCE = "qwen2.5-0.5b-instruct-q4_k_m"      # the small model that the health check measures with
MOST = 12                                       # cards that "All" shows before somebody asks for the rest


class NoRoom(RuntimeError):
    """The file and half of it again don't fit."""


class _Stop(Exception):
    """Out of the middle of a download: cancelled, or a check begins."""


@dataclass
class Getting:
    """One model on its way."""
    name: str
    title: str
    at: int = 0
    size: int = 0
    now: bool = False               # the others wait for it
    cancelled: bool = False
    metered_ok: bool = False        # the person has agreed to pay for the line

    @property
    def share(self) -> float:
        return self.at / self.size if self.size else 0.0


@dataclass(frozen=True)
class Offered:
    """What one card shows."""
    name: str
    title: str
    kind: str                       # for its sign, its colour and its "Best for"
    best_for: str
    pace: str
    needs_gb: float
    free_gb: float
    licence: str
    size_gb: float                  # to fetch
    licence_page: str               # where it can be read
    unfiltered: bool = False
    others: tuple[str, ...] = ()    # the other things that it can do
    slow: bool = False              # it stands under "May run slowly on your machine"
    why_slow: str = ""              # "Uses system RAM"
    about: bool = False             # the free memory is a cautious guess
    wants: str = ""                 # "Needs 24 GB RAM", on a card of the full library

    @property
    def wants_gb(self) -> float:
        """What has to be free, with the 1 GB that stays for everybody else."""
        return self.needs_gb + matcher.SPARE_GB


@dataclass(frozen=True)
class Installed:
    name: str
    title: str
    kind: str
    size_gb: float
    can_open: bool
    note: str = ""
    own: bool = False               # a file of the person, which is never deleted
    begun: bool = False             # a download that somebody stopped


def needs_told(entry: dict) -> str:
    """The badge of the hardware that a model was made for. Both numbers come from the list."""
    if "min_ram_gb" not in entry:
        return ""
    ram, vram = f"{entry['min_ram_gb']:g} GB RAM", entry["min_vram_gb"]
    return f"Needs {vram:g} GB VRAM, {ram}" if vram else f"Needs {ram}"


PARTS = frozenset(dictation.ENTRIES) | frozenset(voice.ENTRIES)     # of the app itself, for people


def whole_list() -> dict[str, dict]:
    """The models of the cards, and those of the microphone and of Karo's voice. These have no card, because nobody has
    to choose one."""
    cards = {entry["id"]: entry for entry in [*installed_models(), *installed_companions()]}
    return cards | dictation.ENTRIES | voice.ENTRIES


def own_entry(path: Path) -> dict:
    """A GGUF file that the person brought along. ValueError says why it isn't one."""
    if read_header(path).shape.layers < 1:
        raise ValueError(f"{path.name} holds no model")
    return {"id": f"own:{path.resolve()}", "name": path.stem, "path": str(path.resolve()), "kinds": ["chat"],
            "size_bytes": path.stat().st_size, "license": "Your own file"}


def title_of(entry: dict) -> str:
    return entry.get("name") or entry["id"]


def kind_of(entry: dict) -> str:
    """For its sign and its colour."""
    kind = (entry.get("kinds") or [entry.get("kind")])[0]
    return "audio" if kind in ("dictate", "speak") else kind


def size_of(entry: dict) -> int:
    return sum(part.order.size for part in manager.parts(entry, Path()))


def told_size(size: float) -> str:
    """Bytes for people. A small model isn't "0.1 GB"."""
    return f"{size / 1e9:.1f} GB" if size >= 0.95e9 else f"{max(1, round(size / 1e6))} MB" if size else "0 MB"


class Speeds:
    """How fast each model was on this machine. Only what was measured here, never a forecast."""

    def __init__(self, file: Path):
        self._file = file
        try:
            told = json.loads(file.read_text(encoding="utf-8"))
            self._known = {str(name): float(value) for name, value in told.items()}
        except (OSError, ValueError, AttributeError, TypeError):
            self._known = {}

    def note(self, name: str, value: float | None) -> None:
        if value and value > 0:
            self._known[name] = round(value, 2)
            atomic.write(self._file, write_json(self._known))

    def told(self, name: str, kind: str) -> str | None:
        value = self._known.get(name)
        if value is None:
            return None
        return {"image": f"{value:.0f} s / image", "video": f"{value:.0f} s / clip",
                "audio": f"{value:.0f}× real-time", "embed": f"{value:.0f} passages / s"}.get(
                    kind, f"{value:.0f} tok/s" if value >= 1.5 else f"{value:.1f} tok/s")


class Library:
    def __init__(self, folder: Callable[[], Path], speeds: Speeds, tell: Callable[[dict], None], own: Path,
                 metered: Callable[[], bool | None] = lambda: False, runs: Callable[[str], bool] = manager.runs_here,
                 fetch: Callable = manager.get):
        self.entries, self.speeds, self._own = whole_list(), speeds, own
        for path in self._own_paths():
            with contextlib.suppress(OSError, ValueError):      # moved away since then
                entry = own_entry(path)
                self.entries[entry["id"]] = entry
        self._folder, self._tell, self._metered, self._runs, self._fetch = folder, tell, metered, runs, fetch
        self._can: dict[str, bool] = {}
        self.queue: list[Getting] = []
        self.held = self._resting = False
        self._lock, self._going, self._still = threading.Lock(), threading.Event(), threading.Event()
        self._going.set()
        self._still.set()                   # no connection of a download is open
        self._thread: threading.Thread | None = None
        self._here: set[str] | None = None
        self._listed: tuple[frozenset[str], list[Installed]] | None = None

    # ---- Files that the person brought along ----

    def _own_paths(self) -> list[Path]:
        try:
            return [Path(line) for line in json.loads(self._own.read_text(encoding="utf-8"))]
        except (OSError, ValueError, TypeError):
            return []

    def _keep_own(self) -> None:
        atomic.write(self._own, write_json([entry["path"] for entry in self.entries.values() if "path" in entry]))

    def add_own(self, path: Path) -> str:
        entry = own_entry(path)
        self.entries[entry["id"]] = entry
        self._keep_own()
        self.look_again()
        return entry["id"]

    # ---- What runs, and what is here ----

    def runs(self, modality: str | None) -> bool:
        """Is there an engine for this on this very machine? It's asked once."""
        if modality is None:
            return False
        if modality not in self._can:
            self._can[modality] = self._runs(modality)
        return self._can[modality]

    def can_open(self, name: str) -> bool:
        entry = self.entries.get(name)
        return entry is not None and self.runs(manager.modality_of(entry))

    @property
    def here(self) -> set[str]:
        """The models with all their files on this machine. Looked up again after everything that changes it."""
        if self._here is None:
            self._here = {name for name, entry in self.entries.items() if manager.is_here(entry, self._folder())}
        return self._here

    def look_again(self) -> None:
        self._here = self._listed = None

    def is_ready(self, name: str) -> bool:
        """`Open` instead of `Get`: the model and its engine are here."""
        return name in self.here and self.can_open(name) and manager.ready(self.entries[name], self._folder())

    def _of_others(self, name: str) -> frozenset[Path]:
        """Files that another installed model shares with this one, such as the decoder of a picture."""
        return frozenset(part.target for other in self.here if other != name
                         for part in manager.parts(self.entries[other], self._folder()))

    def begun(self, name: str) -> bool:
        """A stopped download of this model lies on the drive."""
        return any(one.begun and one.name == name for one in self.installed(self._listed[0] if self._listed else
                                                                            frozenset()))

    def begun_bytes(self, name: str) -> int:
        """What a stopped download has left on the drive. It goes on from there, or it's removed."""
        entry = self.entries[name]
        if name in self.here or self.getting(name) or "path" in entry:
            return 0
        shared = self._of_others(name)
        files = [file for part in manager.parts(entry, self._folder()) if part.target not in shared
                 for file in (part.target, part.target.with_name(part.target.name + ".part"))]
        return sum(file.stat().st_size for file in files if file.is_file())

    def getting(self, name: str) -> Getting | None:
        return next((one for one in self.queue if one.name == name and not one.cancelled), None)

    def installed(self, karo: frozenset[str] = frozenset()) -> list[Installed]:
        """Every AI on this drive, also what a stopped download left behind. The microphone and Karo's voice are parts
        of the app for people, so they stand in the settings and not here."""
        if self._listed is None or self._listed[0] != karo:
            self._listed = karo, self._look_for(karo)
        return self._listed[1]

    @property
    def parts_here(self) -> list[str]:
        """What the microphone and Karo's voice have on this drive."""
        return sorted(name for name in PARTS if name in self.here or self.begun_bytes(name))

    def _look_for(self, karo: frozenset[str]) -> list[Installed]:
        found = []
        for name in self.entries.keys() - PARTS:
            if name in self.here:
                entry = self.entries[name]
                note = ("Karo uses this one" if name in karo else "The health check measures with this one"
                        if name == REFERENCE else "")
                found.append(Installed(name, title_of(entry), kind_of(entry), size_of(entry) / 1e9,
                                       self.can_open(name), note, "path" in entry))
            elif left := self.begun_bytes(name):
                entry = self.entries[name]
                found.append(Installed(name, title_of(entry), kind_of(entry), left / 1e9, self.can_open(name),
                                       "Download not finished", begun=True))
        return sorted(found, key=lambda one: (one.begun, bool(one.note), one.title.lower()))

    # ---- The cards ----

    def _offer(self, one: dict, kind: str, found: dict, slow: tuple[str, str] | None = None) -> Offered:
        entry = self.entries[one["model"]]
        told = self.speeds.told(one["model"], kind)
        if not told:
            told = slow[0] if slow else (f"~{one['forecast_tok_s']:.0f} tok/s" if one.get("forecast_tok_s") is not None
                                         else spill.LATER)
        return Offered(one["model"], title_of(entry), kind, kinds.BEST_FOR[kind], told, kinds.needs_gb(one),
                       found["fast_memory_free_gb"],
                       entry["license"], size_of(entry) / 1e9, license_page(entry), bool(one.get("unfiltered")),
                       tuple(kinds.BY_KEY[key].title for key in one.get("kinds", ()) if key != kind),
                       slow is not None, slow[1] if slow else "", not found.get("free_known", True))

    def _slow(self, one: dict, where: spill.Here | None) -> tuple[str, str] | None:
        entry = self.entries[one["model"]]
        return spill.slow(one, shape(entry) if "layers" in entry else None, where)

    def _able(self, one: dict) -> bool:
        return self.can_open(one["model"])

    def three(self, found: dict | None) -> list[Offered]:
        """The strip below a report."""
        if not found:
            return []
        return [self._offer(one, kind, found) for kind, one in kinds.three(found, self._able)]

    def discover(self, found: dict | None, chosen: str = ALL,
                 where: spill.Here | None = None) -> tuple[list[Offered], list[Offered]]:
        """The models that run smoothly here, the best first, and those that may run slowly, the smallest first. The
        person decides, so nothing is hidden because it's large or slow. Only what no engine here can run isn't shown:
        nobody gets a button that ends in disappointment."""
        if not found:
            return [], []
        listed = [one for one in [*found["candidates"], *found.get("companions", ())]
                  if one["model"] in self.entries and self._able(one) and one.get("list") != "research"]
        best = [one["model"] for place in range(3) for offer in kinds.offers(found)
                for one in offer.models[place:place + 1]]           # the best of each kind, then the second ones
        first = {name: best.index(name) for name in best}

        def kind_of(one: dict) -> str:
            own = one.get("kinds") or [one["kind"]]
            return chosen if chosen in own else own[0]

        def wanted(one: dict) -> bool:
            if chosen == UNFILTERED:
                return bool(one.get("unfiltered"))
            return chosen == ALL or chosen in (one.get("kinds") or [one["kind"]])
        shown = [one for one in listed if wanted(one)]
        tags = {one["model"]: self._slow(one, where) for one in shown}
        fit = sorted((one for one in shown if not tags[one["model"]]),
                     key=lambda one: (bool(one.get("unfiltered")), first.get(one["model"], 99)))
        slow = sorted((one for one in shown if tags[one["model"]]), key=kinds.needs_gb)
        return ([self._offer(one, kind_of(one), found) for one in fit],
                [self._offer(one, kind_of(one), found, tags[one["model"]]) for one in slow])

    def _guess(self, entry: dict, kind: str, ram_gb: float | None, vram_gb: float | None) -> Offered:
        """A card before the first check: only what the list says about the model, and no word about its speed."""
        smooth = comfortable(entry, ram_gb, vram_gb)
        return Offered(entry["id"], title_of(entry), kind, kinds.BEST_FOR[kind],
                       self.speeds.told(entry["id"], kind) or spill.LATER, entry["vram_est_mb"] / 1000,
                       vram_gb or ram_gb or 0.0, entry["license"], size_of(entry) / 1e9, license_page(entry),
                       bool(entry.get("unfiltered")),
                       slow=not smooth, about=True, wants=needs_told(entry))

    def shelf(self, found: dict | None, chosen: str = ALL, where: spill.Here | None = None,
              ram_gb: float | None = None, vram_gb: float | None = None,
              unfiltered: bool = False) -> tuple[list[Offered], list[Offered]]:
        """What is ready for this device, and the rest of the list, which needs more memory. The first part is never
        empty as long as an engine for words runs here: then the smallest model for chats stands there."""
        if found:
            fit, more = self.discover(found, chosen, where)
            more = [replace(one, wants=needs_told(self.entries[one.name])) for one in more]
        else:
            listed = []
            for name, entry in self.entries.items():
                own = entry.get("kinds") or [entry.get("kind")]
                hidden = (name in PARTS or "vram_est_mb" not in entry or entry.get("list") == "research" or
                          bool(entry.get("unfiltered")) > unfiltered or not self.can_open(name))
                if not hidden and (chosen in (ALL, *own) or chosen == UNFILTERED and entry.get("unfiltered")):
                    listed.append((entry, self._guess(entry, chosen if chosen in own else own[0], ram_gb, vram_gb)))
            fit = [one for entry, one in sorted(listed, key=lambda pair: -pair[0].get("rank", 0)) if not one.slow]
            more = sorted((one for _, one in listed if one.slow), key=lambda one: one.needs_gb)
        if chosen in (ALL, "chat", "vision") and not any(one.kind in ("chat", "vision") for one in fit):
            least = next((one for one in more if one.kind in ("chat", "vision")), None)
            if least:
                more.remove(least)
                fit.insert(0, least)
        return fit, more

    # ---- Get ----

    def to_fetch(self, name: str) -> int:
        """Bytes that are still missing, the engine included."""
        return manager.to_fetch(self.entries[name], self._folder())

    def before(self, name: str) -> str | None:
        """What the person has to agree to first, in a sentence: this line costs money. None: nothing. It raises
        NoRoom if one and a half times the download doesn't fit."""
        folder, entry = self._folder(), self.entries[name]
        folder.mkdir(parents=True, exist_ok=True)
        size = manager.to_fetch(entry, folder)
        if problem := enough_for(folder, size):
            raise NoRoom(f"{title_of(entry)} isn't fetched: {problem}.")
        if self._metered():
            return (f"You aren't on Wi-Fi. {title_of(entry)} is {told_size(size)}, and this line costs money by the "
                    "megabyte. On Wi-Fi it costs nothing, and a download that broke off goes on there.")
        return None

    def get(self, name: str, metered_ok: bool = False) -> None:
        with self._lock:
            if name in self.here and manager.ready(self.entries[name], self._folder()) or self.getting(name):
                return
            entry = self.entries[name]
            self.queue.append(Getting(name, title_of(entry), 0, manager.to_fetch(entry, self._folder()),
                                      metered_ok=metered_ok))
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._work, daemon=True)
                self._thread.start()

    def cancel(self, name: str) -> None:
        for one in self.queue:
            if one.name == name:
                one.cancelled = True

    def pause(self) -> None:
        """A check begins, or an AI answers. The bytes that are here stay. See runtime/session.py."""
        self._resting = True
        self._going.clear()

    def go_on(self) -> None:
        self._resting = False
        if not self.held:
            self._going.set()

    def hold(self, wanted: bool) -> None:
        """Somebody tapped Pause. It lasts until they tap again, also over a check or an answer in between."""
        self.held = wanted
        if wanted:
            self._going.clear()
        elif not self._resting:
            self._going.set()

    def wait_still(self) -> bool:
        """Has a paused download let go of its line? While an AI works in the same program, as on a phone, the door to
        the internet is closed for all of it, and NIC-05 would take an open line for a leak of the AI."""
        return self._still.wait(REST_WITHIN_S)

    @property
    def paused(self) -> bool:
        return not self._going.is_set()

    @property
    def active(self) -> bool:
        return any(not one.cancelled for one in self.queue)

    def _next(self) -> Getting | None:
        with self._lock:
            for one in [one for one in self.queue if one.cancelled]:
                self.queue.remove(one)
                self._tell({"kind": "got", "name": one.name, "status": "stopped", "detail": ""})
            if not self.queue:
                self._thread = None
            return self.queue[0] if self.queue else None

    def _work(self) -> None:
        while order := self._next():
            if not self._going.wait(0.2):
                order.now = False
                continue
            order.now = True
            self._still.clear()
            if not self._going.is_set():        # somebody asked for rest in this very moment
                self._still.set()
                continue

            def go_on(order: Getting = order) -> None:
                if order.cancelled or not self._going.is_set():
                    raise _Stop
            try:
                done = self._fetch(
                    self.entries[order.name], self._folder(), go_on=go_on,
                    say=lambda at, size, order=order: self._tell(
                        {"kind": "getting", "job": order.name, "name": order.name, "at": at, "size": size}),
                    metered=lambda order=order: self._metered() and not order.metered_ok)
                status, detail = done.status, done.detail
            except _Stop:
                continue            # cancelled ones are taken out by _next, and a paused one begins again
            except Exception as error:      # the queue must go on for the others
                status, detail = "refused", f"{type(error).__name__}: {error}"
            finally:
                self._still.set()
            with self._lock:
                if order in self.queue:
                    self.queue.remove(order)
            self._tell({"kind": "got", "name": order.name, "status": status, "detail": detail})

    # ---- Uninstall ----

    def needed_elsewhere(self, name: str) -> frozenset[Path]:
        """What has to stay: files of the other installed models, and of those that are on their way."""
        return self._of_others(name) | {part.target for one in self.queue if one.name != name and not one.cancelled
                                        for part in manager.parts(self.entries[one.name], self._folder())}

    def _engine_of_nobody(self, name: str) -> str | None:
        """The engine that only this model still needed. The one for chats is a part of KarOptimus and stays."""
        def engine(one: str) -> str | None:
            return manager.MODALITIES.get(manager.modality_of(self.entries[one]))
        others = {*self.here, *(one.name for one in self.queue if not one.cancelled)} - {name}
        mine = engine(name)
        return mine if mine not in (None, *manager.PACKAGES) and mine not in map(engine, others) else None

    def frees(self, name: str) -> int:
        """Bytes that come back with an uninstall: the weights, the eyes, the rest of a download, and an engine that
        nobody else needs."""
        engine = self._engine_of_nobody(name)
        return manager.delete(self.entries[name], self._folder(), self.needed_elsewhere(name), only_count=True) + (
            manager.size_on_disk(engine) if engine else 0)

    @property
    def free_gb(self) -> float | None:
        """Of the drive that holds the models, right now."""
        folder = self._folder()
        there = next((one for one in (folder, *folder.parents) if one.is_dir()), None)
        try:
            return room(there).usable_gb if there else None
        except OSError:
            return None

    def delete(self, name: str) -> int:
        """Everything of a model. A file of the person stays where it is and only leaves the list."""
        freed, engine = self.frees(name), self._engine_of_nobody(name)
        manager.delete(self.entries[name], self._folder(), self.needed_elsewhere(name))
        if engine:
            manager.remove(engine)
        if "path" in self.entries[name]:
            del self.entries[name]
            self._keep_own()
        self.look_again()
        return freed

    def close(self) -> None:
        for one in self.queue:
            one.cancelled = True
