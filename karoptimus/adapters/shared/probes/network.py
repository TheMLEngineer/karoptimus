"""Downloads, the way to the own router, and who listens or calls home. No name and no address is written down."""

import hashlib
import os
import socket
import time

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.here import network, system
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.doors import LISTEN, going_out, open_listeners

MANIFEST = "https://pypi.org/pypi/numpy/2.0.0/json"      # says which files belong to it, with their SHA-256
KNOWN_AI = {"ollama", "llama-server", "lm-studio", "lmstudio", "vllm", "koboldcpp", "jan", "comfyui", "localai",
            "text-generation", "open-webui"}


def published_file() -> tuple[str, str, int]:
    """Address, checksum and size of a source package of about 18 MB."""
    import httpx
    try:
        entries = httpx.get(MANIFEST, timeout=20).raise_for_status().json()["urls"]
    except httpx.HTTPError as error:
        raise NotChecked("NO_LINK", "no network") from error
    entry = next(entry for entry in entries if entry["packagetype"] == "sdist")
    return entry["url"], entry["digests"]["sha256"], entry["size"]


def download(bench: Bench, url: str, start: int = 0, stop_at: int | None = None) -> bytes:
    import httpx
    headers = {"Range": f"bytes={start}-"} if start else {}
    data = bytearray()
    with httpx.stream("GET", url, headers=headers, timeout=30, follow_redirects=True) as answer:
        answer.raise_for_status()
        if start and answer.status_code != 206:
            raise NotChecked("NO_LINK", "the server doesn't continue downloads")
        for piece in answer.iter_bytes(256 * 1024):
            bench.run.go_on()
            data += piece
            if stop_at and len(data) >= stop_at:
                return bytes(data[:stop_at])        # the cable is cut here
    return bytes(data)


def equal(data: bytes, known: str, seconds: float, coverage: str) -> Measurement:
    return Measurement([metric("sha256_equal", hashlib.sha256(data).hexdigest() == known, "bool"),
                        metric("mb_s", len(data) / 1e6 / seconds, "MB/s", 1)], round(seconds, 1), coverage)


@probe("NIC-01")
def the_right_file(bench: Bench) -> Found:
    url, known, size = published_file()
    start = time.perf_counter()
    data = download(bench, url)
    seconds = time.perf_counter() - start
    spoiled = bytearray(data)
    spoiled[len(data) // 2] ^= 1
    return Found(equal(bytes(spoiled), known, seconds, "the same download with one changed byte"),
                 equal(data, known, seconds, f"{size / 1e6:.1f} MB from a public package index"))


@probe("NIC-02")
def cut_and_resume(bench: Bench) -> Found:
    url, known, size = published_file()
    cut = size * 2 // 5
    start = time.perf_counter()
    first = download(bench, url, stop_at=cut)
    rest = download(bench, url, start=cut)
    seconds = time.perf_counter() - start
    too_early = download(bench, url, start=cut - 1)
    return Found(equal(first + too_early, known, seconds, "continued one byte too early"),
                 equal(first + rest, known, seconds, f"{size / 1e6:.1f} MB, cut at 40% and continued"))


@probe("NIC-03")
def loss_and_jitter(bench: Bench) -> Found:
    count = max(10, round(100 * min(1.0, bench.shorter * 5)))
    start = time.perf_counter()
    times = network.ping(network.router(), count, bench.run.go_on)
    if not times:
        raise NotChecked("NO_LINK", "the router doesn't answer pings")

    def measured(lost: int) -> Measurement:
        jitter = float(np.percentile(times, 99) - np.percentile(times, 50))
        return Measurement([metric("lost_pings", lost, "count"), metric("jitter_ms", jitter, "ms", 2)],
                           round(time.perf_counter() - start, 1), f"{count} pings to the own router")
    return Found(measured(10), measured(count - len(times)))


# ---- Who listens, who calls ----

@probe("NIC-04")
def door_closed(bench: Bench) -> Found:
    """AI programs are the known ones by name, and everything that holds memory on the card. Only their number is
    written down. Which program it is stays on this screen."""
    holders = set(bench.gpu.programs()) if bench.gpu else set()
    entries, ours, names = network.sockets(), set(), set()
    for pid, name in system.programs().items():
        if pid in holders or bench.ai_inside or any(name.lower().startswith(known) for known in KNOWN_AI):
            found = network.inodes_of(pid)
            ours |= found
            if open_listeners(entries, found):
                names.add(name)
    if names:
        bench.run.say(f"Open to the whole network: {', '.join(sorted(names))}")
    planted = {"local": "0.0.0.0", "far": "0.0.0.0", "state": LISTEN, "tcp": True, "inode": "planted"}

    def measured(count: int) -> Measurement:
        return Measurement([metric("open_listeners", count, "count")], coverage="all AI programs of this user")
    return Found(measured(open_listeners([*entries, planted], ours | {"planted"})),
                 measured(open_listeners(entries, ours)))


def calls_outside() -> set[str]:
    """Connections of this program that go beyond this machine."""
    return going_out(network.sockets(), network.inodes_of(os.getpid()))


@probe("NIC-05")
def nothing_leaves(bench: Bench) -> Found:
    """Looks at our own connections after every single token. Where the system counts the bytes of each program, they
    also show a call that was shorter than the time between two looks."""
    engine, seen = bench.engine(), set()
    before, sent = calls_outside(), bench.sent_bytes()

    def look() -> None:
        bench.run.go_on()
        seen.update(calls_outside() - before)
    engine.write("Tell me about the sea.", 128, look)

    def measured(count: int, coverage: str) -> Measurement:
        return Measurement([metric("outside_connections", count, "count")], 1, coverage)
    real, now = measured(len(seen), "a look after each of 128 tokens"), bench.sent_bytes()
    if sent is not None and now is not None:
        real = measured(max(len(seen), int(now > sent)), f"a look after each of 128 tokens, {now - sent} bytes sent")
    try:
        with socket.create_connection(("www.cloudflare.com", 443), timeout=5):
            engine.write("Tell me about the sea.", 8, look)
    except OSError as error:
        raise NotChecked("NO_LINK", "no network, so the planted connection can't be opened") from error
    return Found(measured(len(seen), "with one connection opened on purpose"), real)
