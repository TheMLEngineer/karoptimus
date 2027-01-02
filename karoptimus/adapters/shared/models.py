"""The reference model: which file it is, and whether it's the right one. What is inside tells engine/gguf_meta.py."""

import os
from collections.abc import Callable
from pathlib import Path

from karoptimus.engine.gguf_meta import Header, WrongModel, read_header
from karoptimus.runtime import assets as downloader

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


def fetch(where: Path | None = None, go_on: Callable[[], None] = lambda: None, web=None,
          metered: Callable[[], bool | None] = lambda: False) -> Path:
    """Downloads the reference model, goes on where an earlier try stopped, and keeps it only if its sum is right."""
    if found := cached(where):
        return found
    done = downloader.fetch(downloader.Order(URL, SIZE, SHA256), (where or folder()) / NAME, web=web, go_on=go_on,
                            metered=metered)
    if done.status == "ok":
        return done.path
    raise {"no_room": NoRoom, "corrupt": WrongModel}.get(done.status, ConnectionError)(done.detail)
