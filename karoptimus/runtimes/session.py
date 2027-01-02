"""One open model: a chat, a drawing board, a dictation or a search, with its worker, its place on the card and its
proof.

The window shows these four and does nothing else with them. A workspace holds nothing while nobody uses it. The
first question starts the worker, whoever else held the card has to go first, and after 2 minutes of quiet it's free.
"""

import json
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from karoptimus.engine.gpu_lease import IDLE_S, GPULeaseArbiter
from karoptimus.karo.egress import Proof, worst
from karoptimus.karo.worker import CONTEXT, PATIENT_S, Worker, new_worker
from karoptimus.runtimes import manager, recipes, texts
from karoptimus.runtimes.worker import EngineWorker, cores

Say = Callable[[str], None]
PHOTOS = ("jpg", "jpeg", "png", "bmp", "gif")
ANSWER, THOUGHTS = 1536, 3072           # tokens
MANNERS = "You are a helpful assistant. You run offline on the person's own computer."


class Workspace:
    """What the four have in common."""

    def __init__(self, entry: dict, where: Path | None, start: Callable[[], Worker], idle_s: float = IDLE_S):
        self.entry, self._where, self._new = entry, where, start
        self.arbiter = GPULeaseArbiter(self._start, idle_s, vram_est_mb=entry.get("vram_est_mb"))
        self.about: dict = {}
        self._worker: Worker | None = None
        self._ended: list[Proof] = []

    @property
    def files(self) -> list[Path]:
        return [part.target for part in manager.parts(self.entry, self._where)]

    def _load(self, worker: Worker) -> dict:
        raise NotImplementedError

    def _start(self) -> Worker:
        if self._worker and self._worker.watcher:
            self._ended.append(self._worker.watcher.proof())
        worker = self._new()
        try:
            self.about = self._load(worker)
        except BaseException:
            worker.kill()
            raise
        self._worker = worker
        return worker

    def _checked(self, worker: Worker) -> None:
        worker.refused()        # asked now, because a worker that is ended can't tell any more
        if worker.watcher:
            worker.watcher.check()

    def stop(self) -> None:
        if self._worker and self._worker.alive:
            self._worker.stop()

    def proof(self) -> Proof:
        return worst([*self._ended,
                      *([self._worker.watcher.proof()] if self._worker and self._worker.watcher else [])])

    def free(self) -> float | None:
        """Gives everything back, right now. Returns what the card still counts: 0.0, or None if nobody can tell."""
        return self.arbiter.terminate() if self.arbiter.busy else self.arbiter.unload()

    def close(self) -> None:
        self.stop()
        self.arbiter.close()


# ---- Chat, code and photos ----

@dataclass
class Turn:
    role: str
    text: str = ""
    photos: tuple[str, ...] = ()
    tok_s: float | None = None
    aside: bool = False                 # no words for a language model: a picture, a clip or an offer, and its question
    made: "Picture | None" = None
    offer: object | None = None         # what the page shows in place of an answer. See shells/app/thread.py

    @property
    def parts(self) -> tuple[str, str]:
        """What the model thought first, and what it says."""
        return split_thoughts(self.text)


THOUGHT_MARKS = (("<think>", "</think>"), ("<|channel>thought", "<channel|>"))     # each family writes its own


def split_thoughts(text: str) -> tuple[str, str]:
    for opened, closed in THOUGHT_MARKS:
        begin, mark, rest = text.partition(opened)
        if mark and not begin.strip():
            thought, _, said = rest.partition(closed)
            return thought.strip(), said.lstrip()
    return "", text


class Chat(Workspace):
    def __init__(self, entry: dict, where: Path | None = None, start: Callable[[], Worker] = new_worker,
                 idle_s: float = IDLE_S, room: int = CONTEXT):
        super().__init__(entry, where, start, idle_s)
        self.turns: list[Turn] = []
        self.room = room
        self.sees = "eyes" in entry

    def _load(self, worker: Worker) -> dict:
        """The person has chosen this model, so a large one runs all the same, only slower."""
        model, *eyes = self.files
        return worker.load(model, self.room, patient=True, **({"eyes": str(eyes[0])} if eyes else {}))

    @property
    def shared(self) -> bool:
        """The main memory helps, because the card has no room for all of it."""
        return bool(self.about.get("shared"))

    def ask(self, question: str, say: Say = lambda piece: None, photos: tuple[str, ...] = (),
            think: bool = False) -> Turn:
        """The answer grows in `turns` while it's written, so whoever looks sees it."""
        self.turns += [Turn("user", question.strip(), photos), answer := Turn("assistant")]

        def piece(text: str) -> None:
            answer.text += text
            say(text)
        try:
            with self.arbiter.use() as worker:
                told = [{"role": "system", "content": MANNERS}, *(
                    {"role": turn.role, "content": turn.parts[1],
                     **({"photos": list(turn.photos)} if turn.photos and self.sees else {})}
                    for turn in self.turns[:-1] if not turn.aside)]
                long = think or self.about.get("thinks")
                found = worker.chat(told, THOUGHTS if long else ANSWER, piece, PATIENT_S,
                                    **({"think": True} if think else {}))
                self._checked(worker)
        except BaseException:
            if not answer.text:             # a question without an answer would confuse the next one
                del self.turns[-2:]
            raise
        answer.text, answer.tok_s = found["text"] or "(no answer)", found["tok_s"]
        return answer

    def new(self) -> None:
        self.turns.clear()


# ---- Pictures and clips ----

@dataclass
class Picture:
    path: Path
    prompt: str
    shape: str
    seconds: float
    seed: int
    lasts_s: float = 0                  # of a clip

    @property
    def video(self) -> bool:
        return self.path.suffix == ".webp"


class Studio(Workspace):
    def __init__(self, entry: dict, out: Path, where: Path | None = None,
                 start: Callable[[], EngineWorker] = EngineWorker, idle_s: float = IDLE_S):
        super().__init__(entry, where, start, idle_s)
        self.out = out
        self.pictures: list[Picture] = []

    @property
    def video(self) -> bool:
        return recipes.RECIPES[self.entry["family"]].video

    def _load(self, worker: Worker) -> dict:
        return worker.load(manager.SD)

    def draw(self, prompt: str, shape: str, say: Callable[[float, str], None] = lambda share, word: None,
             preview: Path | None = None, seed: int | None = None, steps: int | None = None,
             lasts_s: int | None = None) -> Picture:
        if not recipes.clean(prompt):
            raise ValueError("Describe what you'd like to see first")
        self.out.mkdir(parents=True, exist_ok=True)
        seed = random.randrange(2 ** 31) if seed is None else seed      # noqa: S311  a seed is no secret
        frames = recipes.frames(self.entry["family"], lasts_s)
        path = _free_name(self.out, recipes.clean(prompt), ".webp" if self.video else ".png")
        with self.arbiter.use() as worker:
            found = worker.draw(_shares(say), family=self.entry["family"], files=[str(file) for file in self.files],
                                prompt=prompt, shape=shape, out=str(path), seed=seed,
                                preview=str(preview) if preview else None, steps=steps,
                                needs_gb=self.entry["needs_gb"], frames=frames)
            self._checked(worker)
        self.pictures.append(Picture(path, recipes.clean(prompt), shape, found["seconds"], seed,
                                     frames / recipes.RECIPES[self.entry["family"]].fps if frames else 0))
        return self.pictures[-1]


def _free_name(folder: Path, prompt: str, ending: str) -> Path:
    name = "-".join("".join(letter if letter.isascii() and letter.isalnum() else " " for letter in prompt.lower())
                    .split()[:6])[:60] or "picture"
    path, count = folder / f"{name}{ending}", 2
    while path.exists():
        path, count = folder / f"{name}-{count}{ending}", count + 1
    return path


def _shares(say: Callable[[float, str], None]) -> Say:
    """An engine counts its steps from 1 again when it develops a clip. A bar never goes back, so from there on it
    says so and only fills the rest."""
    most, late = 0.0, False

    def heard(text: str) -> None:
        nonlocal most, late
        share, word = float(text.partition(" ")[0]), text.partition(" ")[2]
        late = late or share < most
        most = max(most, 0.92 + 0.07 * share if late else share)
        say(most, "Developing" if late else word)
    return heard


# ---- Recordings ----

@dataclass
class Transcript:
    recording: str                      # its name only
    text: str
    seconds: float
    lasts_s: float
    language: str = ""
    lines: list[tuple[float, str]] = field(default_factory=list)

    @property
    def pace(self) -> float | None:
        """How much faster than somebody who listens to it."""
        return self.lasts_s / self.seconds if self.seconds > 0 and self.lasts_s > 0 else None


def read_transcript(told: dict, name: str, seconds: float) -> Transcript:
    parts = [(part["offsets"]["from"] / 1000, part["offsets"]["to"] / 1000, part["text"].strip())
             for part in told.get("transcription", []) if part["text"].strip()]
    return Transcript(name, " ".join(text for _, _, text in parts), seconds, parts[-1][1] if parts else 0.0,
                      told.get("result", {}).get("language", ""), [(begin, text) for begin, _, text in parts])


class Dictation(Workspace):
    def __init__(self, entry: dict, out: Path, where: Path | None = None,
                 start: Callable[[], EngineWorker] = EngineWorker, idle_s: float = IDLE_S):
        super().__init__(entry, where, start, idle_s)
        self.out = out
        self.transcripts: list[Transcript] = []

    def _load(self, worker: Worker) -> dict:
        return worker.load(manager.WHISPER)

    def listen(self, recording: Path, say: Callable[[float, str], None] = lambda share, word: None) -> Transcript:
        """What is written for it in between is deleted again. Only the text stays, in this program."""
        self.out.mkdir(parents=True, exist_ok=True)
        out = self.out / "listening"
        try:
            with self.arbiter.use() as worker:
                found = worker.listen(_shares(say), model=str(self.files[0]), recording=str(recording), out=str(out),
                                      threads=cores())
                self._checked(worker)
            told = json.loads(Path(f"{out}.json").read_text(encoding="utf-8", errors="replace"))
        finally:
            for path in self.out.glob("listening*"):
                path.unlink(missing_ok=True)
        self.transcripts.append(read_transcript(told, recording.name, found["seconds"]))
        return self.transcripts[-1]


# ---- Texts of the person ----

class Search(Workspace):
    """Finds passages by their meaning. What it read stays in this program and is gone with the tab."""
    room = 2048

    def __init__(self, entry: dict, where: Path | None = None, start: Callable[[], Worker] = new_worker,
                 idle_s: float = IDLE_S):
        super().__init__(entry, where, start, idle_s)
        self.passages: list[texts.Passage] = []
        self._places: list[list[float]] = []
        self.question, self.hits = "", []
        self.skipped = 0                # files that hold no text, or too much of it

    @property
    def read_files(self) -> list[Path]:
        return list(dict.fromkeys(one.file for one in self.passages))

    def _load(self, worker: Worker) -> dict:
        return worker.load(self.files[0], self.room, finds=True)

    def _embed(self, kind: int, said: list[str], say: Callable[[float, str], None]) -> list[list[float]]:
        front, found = recipes.FINDERS[self.entry["family"]][kind], []
        with self.arbiter.use() as worker:
            for at in range(0, len(said), 8):
                found += worker.embed([front + text for text in said[at:at + 8]])
                say(len(found) / len(said), "Reading")
            self._checked(worker)
        return found

    def read(self, chosen: list[Path], say: Callable[[float, str], None] = lambda share, word: None) -> float:
        """Reads files, or whole folders. Returns how many passages a second."""
        known, new, self.skipped = set(self.read_files), [], 0
        for path in texts.files_in(chosen):
            if path in known:
                continue
            text = texts.read(path)
            self.skipped += text is None
            new += [texts.Passage(path, piece) for piece in texts.cut(text or "")]
        new = new[:texts.MOST_PASSAGES - len(self.passages)]
        if not new:
            raise ValueError("Nothing new to read there. Text files work, such as .txt, .md, .csv and .html."
                             if not self.passages or known else "There is no text in these files.")
        began = time.monotonic()
        places = self._embed(0, [one.text for one in new], say)
        self.passages, self._places = self.passages + new, self._places + places
        return len(new) / max(0.001, time.monotonic() - began)

    def find(self, question: str) -> list[texts.Hit]:
        place = self._embed(1, [" ".join(question.split())[:1000]], lambda share, word: None)[0]
        self.question, self.hits = question.strip(), texts.closest(place, self._places, self.passages)
        return self.hits

    def forget(self) -> None:
        self.passages, self._places, self.question, self.hits = [], [], "", []


def workspace(entry: dict, out: Path, where: Path | None = None, **more: object) -> Workspace:
    """The right one of the four for an entry of the list."""
    modality = manager.modality_of(entry)
    if modality == "embed":
        return Search(entry, where, **more)
    if modality in ("image", "video"):
        return Studio(entry, out, where, **more)
    return Dictation(entry, out, where, **more) if modality == "audio" else Chat(entry, where, **more)
