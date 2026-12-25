"""The small reference model for the AI tests: where it lies, and how it gets there.

Nothing is downloaded unless the user asked for it. A broken download goes on where it stopped, and a file is used
only if its SHA-256 is the one written here.
"""

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Model:
    file: str
    url: str
    size: int
    sha256: str


# Qwen2.5 0.5B Instruct, Q4_K_M, Apache-2.0. The address names one fixed revision, so the file can't change under us.
REFERENCE = Model(
    "qwen2.5-0.5b-instruct-q4_k_m.gguf",
    "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/"
    "qwen2.5-0.5b-instruct-q4_k_m.gguf",
    491_400_032, "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db")


class NoModel(RuntimeError):
    """The model isn't there and couldn't be fetched."""


def folder() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "karoptimus" / "models"


def sha256_of(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def cached(model: Model = REFERENCE, where: Path | None = None) -> Path | None:
    """The model on this machine, checked every time: a flipped bit on the drive would look like a sick card."""
    path = (where or folder()) / model.file
    if path.is_file() and path.stat().st_size == model.size and sha256_of(path) == model.sha256:
        return path
    return None


def fetch(model: Model = REFERENCE, where: Path | None = None, stop: Callable[[], None] = lambda: None,
          client=None) -> Path:
    """Downloads the model, or the rest of it. `stop` may raise between two pieces."""
    try:
        import httpx
    except ImportError as error:
        raise NoModel("httpx isn't installed") from error
    where = where or folder()
    where.mkdir(parents=True, exist_ok=True)
    part = where / (model.file + ".part")
    own = client is None
    client = client or httpx.Client(follow_redirects=True, timeout=30, headers={"User-Agent": "karoptimus"})
    try:
        have = part.stat().st_size if part.exists() else 0
        if have >= model.size:      # complete but never accepted, or too long: not to be trusted
            part.unlink()
            have = 0
        with client.stream("GET", model.url, headers={"Range": f"bytes={have}-"} if have else {}) as answer:
            answer.raise_for_status()
            going_on = answer.status_code == 206        # a server that ignores the range sends the whole file
            with part.open("ab" if going_on else "wb") as file:
                size = have if going_on else 0
                for piece in answer.iter_bytes(1 << 20):
                    stop()
                    size += len(piece)
                    if size > model.size:
                        raise NoModel("the server sent more than the model")
                    file.write(piece)
                file.flush()
                os.fsync(file.fileno())
    except httpx.HTTPError as error:
        raise NoModel(f"the download broke off: {type(error).__name__}") from error
    finally:
        if own:
            client.close()
    if part.stat().st_size != model.size:
        raise NoModel("the download is incomplete; the next run goes on from here")
    if sha256_of(part) != model.sha256:
        part.unlink()
        raise NoModel("the file has the wrong SHA-256 and was thrown away")
    part.replace(where / model.file)
    return where / model.file
