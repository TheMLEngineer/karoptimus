"""Fetches one large file that is known in advance by size and SHA-256.

Three things can go wrong, and each has its rule:

- The line breaks. The bytes so far stay in `<name>.part`, and `<name>.meta.json` says which version of the file they
  belong to. The next try asks for the rest, but only if the server can prove that the file is still the same
  (RFC 9110, section 13.1.5: If-Range with a strong ETag or a date).
- The server sends something else. A wrong size, a wrong place or a wrong sum ends the download, both files go away,
  and the answer is KO-NIC-01.
- The drive is full. Nothing starts without room for the file, half of it again, and 2 GB.

And nothing starts on a line that costs money by the megabyte, unless the person has said yes to that.

A file gets its real name only after its sum was right.
"""

import email.utils
import errno
import hashlib
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from karoptimus.runtime import atomic, cancel
from karoptimus.runtime.room import enough_for

PIECE = 1024 * 1024
TRIES = 5
WAIT_S = 1.0                # doubled after every try
CORRUPT = "KO-NIC-01"
COSTS = "this line costs money by the megabyte"
FULL = (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC))       # Windows knows no quota
AT_HOME = ("127.0.0.1", "::1", "localhost")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}")
# These can carry a program that runs when the file is opened. No model here comes as one of them. The `.bin` of
# whisper.cpp and of Karo's voices are plain numbers, and no loader of Python ever opens them.
_RUNS = re.compile(r".*\.(pkl|pickle|pt|pth|ckpt|joblib|dill|npy|npz|h5|keras|marshal)|pytorch_model.*\.bin", re.I)
_RANGE = re.compile(r"bytes (\d+)-(\d+)/(\d+|\*)")


class _Mismatch(RuntimeError):
    """What came isn't what was ordered."""


class Refused(RuntimeError):
    """The server doesn't give the file, or the address isn't allowed."""


class _Again(RuntimeError):
    """The line broke, or the server is busy. Worth another try."""


@dataclass(frozen=True)
class Order:
    """What is wanted. Without a known size and sum nothing is fetched."""
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Fetched:
    status: str                     # ok, corrupt, no_room, metered, refused, stopped or interrupted
    path: Path | None = None
    help_code: str | None = None
    detail: str = ""
    received: int = 0               # bytes that came over the line this time
    resumed_at: tuple[int, ...] = ()


def file_sha256(path: Path) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def proof_of_version(headers) -> str | None:
    """What If-Range may name: a strong ETag, or else a date. A weak ETag only promises that the meaning is the same,
    not the bytes, so it's never used, and neither is a date next to it."""
    tag = headers.get("ETag")
    if tag is None:
        tag = headers.get("X-Linked-ETag")
    if tag is not None:
        return tag if re.fullmatch(r'"[\x21\x23-\x7e]+"', tag) else None
    changed, sent = (_date(headers.get(name)) for name in ("Last-Modified", "Date"))
    # A date counts only if the file was already older than a second when it was sent (RFC 9110, 8.8.2.2).
    return headers["Last-Modified"] if changed and sent and (sent - changed).total_seconds() >= 1 else None


def _date(text: str | None):
    try:
        return email.utils.parsedate_to_datetime(text) if text else None
    except ValueError:
        return None


def check_address(url: str, asked: str | None = None) -> None:
    """Only https. The one exception is a server on this machine, for the tests, and no other server may send us to it:
    `asked` is the address that the way began with."""
    parts, begun = urlsplit(url), urlsplit(asked or url)
    if parts.hostname in AT_HOME and begun.hostname in AT_HOME and parts.scheme in ("http", "https"):
        return
    if parts.scheme != "https" or parts.hostname in AT_HOME:
        raise Refused("only https addresses are fetched")


def client(asked: str):
    """A client that looks at every address before it goes there, so also at each step of a redirect."""
    import httpx
    return httpx.Client(follow_redirects=True, timeout=30, event_hooks={
        "request": [lambda request: check_address(str(request.url), asked)]})


def file_name(url: str) -> str:
    """The name that a fetched file gets here. Nothing in an address may lead out of the folder."""
    name = urlsplit(url).path.rsplit("/", 1)[-1]
    if not _NAME.fullmatch(name):
        raise ValueError(f"no safe file name in this address: {name[:80]!r}")
    if _RUNS.fullmatch(name):
        raise ValueError(f"{name[:80]!r} could carry a program, so it's never fetched")
    return name


class _Place:
    """The three names of one file, and what is known about the part."""

    def __init__(self, target: Path):
        self.target = target
        self.part = target.with_name(target.name + ".part")
        self.meta = target.with_name(target.name + ".meta.json")

    def known(self, order: Order) -> tuple[int, str | None]:
        """Bytes that may be kept, and the proof that goes with them. Anything doubtful means: from the beginning."""
        try:
            told = json.loads(self.meta.read_text(encoding="utf-8"))
            have = self.part.stat().st_size
        except (OSError, ValueError):
            return 0, None
        same = isinstance(told, dict) and all(told.get(key) == getattr(order, key) for key in ("url", "size", "sha256"))
        proof = told.get("if_range") if same else None
        return (have, proof) if isinstance(proof, str) and 0 < have <= order.size else (0, None)

    def remember(self, order: Order, proof: str | None) -> None:
        atomic.write(self.meta, json.dumps(
            {"url": order.url, "size": order.size, "sha256": order.sha256, "if_range": proof}))

    def forget(self) -> None:
        self.part.unlink(missing_ok=True)
        self.meta.unlink(missing_ok=True)

    def finish(self) -> None:
        with open(self.part, "rb+") as file:
            os.fsync(file.fileno())
        atomic.take_the_name(self.part, self.target)
        self.meta.unlink(missing_ok=True)


def _look_first(web, order: Order) -> None:
    """HEAD: is it the file that was ordered? The first server names size and sum, the last one is where it lies."""
    answer = web.head(order.url, headers={"Accept-Encoding": "identity"})
    check_address(str(answer.url), order.url)
    if answer.status_code >= 500 or answer.status_code == 429:
        raise _Again(f"the server answered {answer.status_code}")
    if answer.status_code != 200:
        raise Refused(f"the server answered {answer.status_code}")
    linked = next((step.headers for step in (*answer.history, answer) if "X-Linked-Size" in step.headers), {})
    size = linked.get("X-Linked-Size") or answer.headers.get("Content-Length")
    if size is not None and size != str(order.size):
        raise _Mismatch(f"the server offers {size} bytes and not {order.size}")
    tag = linked.get("X-Linked-ETag", "").strip('"')
    if re.fullmatch(r"[0-9a-f]{64}", tag) and tag != order.sha256:
        raise _Mismatch("the server names another SHA-256")


def _begin(answer, order: Order, asked_from: int) -> int:
    """The place where this answer begins, or a refusal."""
    check_address(str(answer.url), order.url)
    if answer.status_code >= 500 or answer.status_code == 429:
        raise _Again(f"the server answered {answer.status_code}")
    if answer.headers.get("Content-Encoding", "identity") != "identity":
        raise _Mismatch("the server packed the file, so the places in it don't fit")
    length = answer.headers.get("Content-Length")
    if answer.status_code == 200:       # the whole file: another version, or a server that can't do parts
        if length is not None and length != str(order.size):
            raise _Mismatch(f"the server sends {length} bytes and not {order.size}")
        return 0
    if answer.status_code == 206 and asked_from:
        found = _RANGE.fullmatch(answer.headers.get("Content-Range", ""))
        if not found or (int(found[1]), int(found[2])) != (asked_from, order.size - 1) or found[3] not in (
                "*", str(order.size)):
            raise _Mismatch(f"asked for the bytes from {asked_from} on, but the server sends "
                            f"{answer.headers.get('Content-Range', 'a part without a place')[:80]!r}")
        return asked_from
    if answer.status_code == 416:
        raise _Mismatch("the server says that the part is longer than the file")
    raise Refused(f"the server answered {answer.status_code}")


def _one_try(web, order: Order, place: _Place, go_on: Callable[[], None], say: Callable[[int, int], None]
             ) -> tuple[int, int]:
    """Returns where it began and how many bytes came."""
    have, proof = place.known(order)
    if have == order.size:
        return have, 0
    headers = {"Accept-Encoding": "identity"}
    if have:
        headers |= {"Range": f"bytes={have}-", "If-Range": proof}
    with web.stream("GET", order.url, headers=headers) as answer:
        begin = _begin(answer, order, have)
        if not begin:
            place.part.unlink(missing_ok=True)
            place.remember(order, proof_of_version(answer.headers))
        at = begin
        with open(place.part, "ab" if begin else "wb") as file:
            for piece in answer.iter_raw(PIECE):
                cancel.check()
                go_on()
                if at + len(piece) > order.size:
                    raise _Mismatch("the server sends more than the file is long")
                file.write(piece)
                at += len(piece)
                say(at, order.size)
    if at < order.size:
        raise _Again("the line broke")
    return begin, at - begin


def fetch(order: Order, target: Path, *, web=None, go_on: Callable[[], None] = lambda: None,
          too_hot: Callable[[], str | None] = lambda: None, say: Callable[[int, int], None] = lambda at, size: None,
          tries: int = TRIES, wait: Callable[[float], None] = time.sleep,
          metered: Callable[[], bool | None] = lambda: False) -> Fetched:
    """Never raises for something that the line, the server or the drive did. An error of `go_on`, such as a stop by
    the watchdog, goes through, and the part stays for the next time."""
    import httpx
    target.parent.mkdir(parents=True, exist_ok=True)
    place, resumed, received = _Place(target), [], 0
    have = place.known(order)[0]
    try:
        check_address(order.url)
        if reason := too_hot():
            return Fetched("stopped", detail=reason)
        if metered():
            return Fetched("metered", detail=COSTS)
        if problem := enough_for(target.parent, order.size, already=have):
            return Fetched("no_room", detail=problem)
    except Refused as error:
        return Fetched("refused", detail=str(error))
    line, own = web or client(order.url), web is None

    def result(status: str, detail: str, code: str | None = None) -> Fetched:
        return Fetched(status, None, code, detail, received, tuple(resumed))
    try:
        looked = False
        for attempt in range(tries):
            if attempt and metered():       # the phone has left the Wi-Fi in the meantime
                return result("metered", f"{COSTS}. With Wi-Fi the next try goes on from here")
            before = place.part.stat().st_size if place.part.exists() else 0
            try:
                if not looked:
                    _look_first(line, order)
                    looked = True
                begin, came = _one_try(line, order, place, go_on, say)
                received += came
                resumed += [begin] if begin else []
                break
            except (httpx.TransportError, _Again) as error:
                after = place.part.stat().st_size if place.part.exists() else 0
                received += max(0, after - before)
                resumed += [before] if before and after >= before and looked else []
                if attempt == tries - 1:
                    return result("interrupted", f"{error or type(error).__name__}. The next try goes on from here")
                wait(WAIT_S * 2 ** attempt)
        if place.part.stat().st_size != order.size or file_sha256(place.part) != order.sha256:
            raise _Mismatch("the file has the wrong SHA-256")
        place.finish()
        return Fetched("ok", target, None, "", received, tuple(resumed))
    except _Mismatch as error:
        place.forget()
        return result("corrupt", f"{error}. What was fetched is deleted", CORRUPT)
    except Refused as error:
        return result("refused", str(error))
    except httpx.HTTPError as error:        # too many redirects, or an answer that is no HTTP
        return result("refused", f"{type(error).__name__}: {error}"[:200])
    except OSError as error:
        if error.errno not in FULL:
            raise
        place.forget()                      # a full drive needs this room more than the next try does
        return result("no_room", "the drive ran full while the file came in. The part is deleted")
    finally:
        if own:
            line.close()
