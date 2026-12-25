"""The reference model: which file it is, and whether it's the right one. What is inside tells engine/gguf_meta.py."""

import os
from collections.abc import Callable
from pathlib import Path

from karoptimus.engine import downloader
from karoptimus.engine.gguf_meta import Header, WrongModel, read_header

NAME = "qwen2.5-0.5b-instruct-q4_k_m.gguf"      # Apache-2.0, 491 MB
URL = ("https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/"
       "9217f5db79a29953eb74d5343926648285ec7e67/" + NAME)
SHA256 = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
SIZE = 491_400_032
CONTEXT = 2048
__all__ = ["Header", "WrongModel", "read_header"]     # for the probes, from one place


class NoRoom(RuntimeError):
    """The drive has too little room for this file."""


def folder() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "karoptimus/models"


def cached(where: Path | None = None) -> Path | None:
    path = (where or folder()) / NAME
    return path if path.is_file() and path.stat().st_size == SIZE else None


def fetch(where: Path | None = None, go_on: Callable[[], None] = lambda: None, web=None) -> Path:
    """Downloads the reference model, goes on where an earlier try stopped, and keeps it only if its sum is right."""
    if found := cached(where):
        return found
    done = downloader.fetch(downloader.Order(URL, SIZE, SHA256), (where or folder()) / NAME, web=web, go_on=go_on)
    if done.status == "ok":
        return done.path
    raise {"no_room": NoRoom, "corrupt": WrongModel}.get(done.status, ConnectionError)(done.detail)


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
