"""The model file: which one, is it the right one, and what is inside. Reads only the header, never the weights."""

import hashlib
import os
import struct
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from karoptimus.engine import roofline
from karoptimus.engine.room import enough_for

NAME = "qwen2.5-0.5b-instruct-q4_k_m.gguf"      # Apache-2.0, 491 MB
URL = ("https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/"
       "9217f5db79a29953eb74d5343926648285ec7e67/" + NAME)
SHA256 = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
SIZE = 491_400_032
CONTEXT = 2048


class WrongModel(RuntimeError):
    """The file isn't what it should be."""


class NoRoom(RuntimeError):
    """The drive has too little room for this file."""


def folder() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "karoptimus/models"


def sha256(path: Path) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def cached(where: Path | None = None) -> Path | None:
    path = (where or folder()) / NAME
    return path if path.is_file() and path.stat().st_size == SIZE else None


def fetch(where: Path | None = None, go_on: Callable[[], None] = lambda: None, client=None) -> Path:
    """Downloads the reference model, goes on where an earlier try stopped, and keeps it only if its sum is right."""
    where = where or folder()
    if found := cached(where):
        return found
    import httpx
    where.mkdir(parents=True, exist_ok=True)
    if problem := enough_for(where, SIZE):
        raise NoRoom(problem)
    part = where / (NAME + ".part")
    have = part.stat().st_size if part.exists() else 0
    with client or httpx.Client(follow_redirects=True, timeout=30) as web:
        with web.stream("GET", URL, headers={"Range": f"bytes={have}-"} if have else {}) as answer:
            answer.raise_for_status()
            with open(part, "ab" if have and answer.status_code == 206 else "wb") as file:
                for piece in answer.iter_bytes(1024 * 1024):
                    go_on()
                    file.write(piece)
    if sha256(part) != SHA256:
        part.unlink()
        raise WrongModel("the downloaded model has the wrong checksum and was thrown away")
    part.replace(where / NAME)
    return where / NAME


# ---- What is inside ----

_SIZES = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
_TEXT, _LIST = 8, 9


@dataclass(frozen=True)
class Header:
    facts: dict[str, object]
    tensors: dict[str, tuple[int, int]]     # name: place in the file and size, both in bytes
    file_bytes: int

    def fact(self, ending: str) -> int:
        return int(next(value for name, value in self.facts.items() if name.endswith(ending)))

    @property
    def layers(self) -> int:
        return self.fact(".block_count")

    def cache_bytes(self, context: int = CONTEXT) -> int:
        """The KV cache in FP16: two values per layer, token and channel."""
        width = self.fact(".embedding_length") // self.fact(".attention.head_count")
        return 2 * 2 * self.layers * context * width * self.fact(".attention.head_count_kv")

    def load(self, tokens: float, flash_attn: bool, kind: str = "F16") -> roofline.Load:
        """What one token reads while so many tokens are in the chat."""
        heads = self.fact(".attention.head_count")
        width = self.fact(".embedding_length") // heads
        return roofline.Load(self.bytes_per_token / 1e9,
                             roofline.kv_gb(self.layers, tokens, self.fact(".attention.head_count_kv"), width, kind),
                             0.0 if flash_attn else roofline.scores_gb(self.layers, heads, tokens))

    @property
    def bytes_per_token(self) -> int:
        """What the chip reads for one token. The table of words is only looked up, unless it's also the last layer."""
        table = self.tensors.get("token_embd.weight", (0, 0))[1] if "output.weight" in self.tensors else 0
        return sum(size for _, size in self.tensors.values()) - table


def read_header(path: Path) -> Header:
    with open(path, "rb") as file:
        def number(form: str):
            return struct.unpack(form, file.read(struct.calcsize(form)))[0]

        def words() -> str:
            return file.read(number("<Q")).decode("utf-8", "replace")

        def value(kind: int) -> object:
            if kind == _TEXT:
                return words()
            if kind == _LIST:
                inner, count = number("<I"), number("<Q")
                for _ in range(count):
                    value(inner)
                return count        # nobody needs the word list, its length is enough
            return number(_SIZES[kind])
        if file.read(4) != b"GGUF":
            raise WrongModel("this isn't a GGUF file")
        number("<I")
        tensor_count, fact_count = number("<Q"), number("<Q")
        facts = {}
        for _ in range(fact_count):
            name = words()
            facts[name] = value(number("<I"))
        places = []
        for _ in range(tensor_count):
            name = words()
            for _ in range(number("<I")):
                number("<Q")
            number("<I")
            places.append((number("<Q"), name))
        step = int(facts.get("general.alignment", 32))
        begin = (file.tell() + step - 1) // step * step
    size = path.stat().st_size
    places.sort()
    ends = [place for place, _ in places[1:]] + [size - begin]
    return Header(facts, {name: (begin + place, end - place) for (place, name), end in zip(places, ends, strict=True)},
                  size)


class FlippedCopy:
    """The planted fault of AI-02: the same model with one flipped bit, in memory and never on the drive."""

    def __init__(self, path: Path, place: int, bit: int):
        self._file = os.memfd_create("karoptimus")
        with open(path, "rb") as source:
            left = path.stat().st_size
            while left:
                left -= os.sendfile(self._file, source.fileno(), path.stat().st_size - left, left)
        old = os.pread(self._file, 1, place + bit // 8)[0]
        os.pwrite(self._file, bytes([old ^ 1 << bit % 8]), place + bit // 8)
        self.path = Path(f"/proc/self/fd/{self._file}")

    def __enter__(self) -> Path:
        return self.path

    def __exit__(self, *_: object) -> None:
        os.close(self._file)
