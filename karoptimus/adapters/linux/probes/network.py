"""Downloads, the way to the own router, and who listens or calls home. No name and no address is written down."""

import hashlib
import ipaddress
import os
import re
import socket
import struct
import subprocess
import time
from pathlib import Path

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.linux.bench import Linux, probe
from karoptimus.adapters.linux.files import text

MANIFEST = "https://pypi.org/pypi/numpy/2.0.0/json"      # says which files belong to it, with their SHA-256
KNOWN_AI = {"ollama", "llama-server", "lm-studio", "lmstudio", "vllm", "koboldcpp", "jan", "comfyui", "localai",
            "text-generation", "open-webui"}
LISTEN = "0A"


def published_file() -> tuple[str, str, int]:
    """Address, checksum and size of a source package of about 18 MB."""
    import httpx
    try:
        entries = httpx.get(MANIFEST, timeout=20).raise_for_status().json()["urls"]
    except httpx.HTTPError as error:
        raise NotChecked("NO_LINK", "no network") from error
    entry = next(entry for entry in entries if entry["packagetype"] == "sdist")
    return entry["url"], entry["digests"]["sha256"], entry["size"]


def download(bench: Linux, url: str, start: int = 0, stop_at: int | None = None) -> bytes:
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
def the_right_file(bench: Linux) -> Found:
    url, known, size = published_file()
    start = time.perf_counter()
    data = download(bench, url)
    seconds = time.perf_counter() - start
    spoiled = bytearray(data)
    spoiled[len(data) // 2] ^= 1
    return Found(equal(bytes(spoiled), known, seconds, "the same download with one changed byte"),
                 equal(data, known, seconds, f"{size / 1e6:.1f} MB from a public package index"))


@probe("NIC-02")
def cut_and_resume(bench: Linux) -> Found:
    url, known, size = published_file()
    cut = size * 2 // 5
    start = time.perf_counter()
    first = download(bench, url, stop_at=cut)
    rest = download(bench, url, start=cut)
    seconds = time.perf_counter() - start
    too_early = download(bench, url, start=cut - 1)
    return Found(equal(first + too_early, known, seconds, "continued one byte too early"),
                 equal(first + rest, known, seconds, f"{size / 1e6:.1f} MB, cut at 40% and continued"))


def router() -> str:
    for line in (text(Path("/proc/net/route")) or "").splitlines()[1:]:
        fields = line.split()
        if fields[1] == "00000000":
            return socket.inet_ntoa(bytes.fromhex(fields[2])[::-1])
    raise NotChecked("NO_LINK", "no way out of this machine")


@probe("NIC-03")
def loss_and_jitter(bench: Linux) -> Found:
    count = max(10, round(100 * min(1.0, bench.shorter * 5)))
    start = time.perf_counter()
    with subprocess.Popen(["ping", "-n", "-c", str(count), "-i", "0.2", "-W", "1", router()], stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as ping:
        while ping.poll() is None:
            bench.run.go_on()
            time.sleep(0.1)
        times = [float(ms) for ms in re.findall(r"time=([\d.]+)", ping.stdout.read())]
    if not times:
        raise NotChecked("NO_LINK", "the router doesn't answer pings")

    def measured(lost: int) -> Measurement:
        jitter = float(np.percentile(times, 99) - np.percentile(times, 50))
        return Measurement([metric("lost_pings", lost, "count"), metric("jitter_ms", jitter, "ms", 2)],
                           round(time.perf_counter() - start, 1), f"{count} pings to the own router")
    return Found(measured(10), measured(count - len(times)))


# ---- Who listens, who calls ----

def sockets(folder: Path = Path("/proc/net")) -> list[dict]:
    """All TCP and UDP sockets: local and far address, state, and the number that leads to their program."""
    found = []
    for name in ("tcp", "tcp6", "udp", "udp6"):
        for line in (text(folder / name) or "").splitlines()[1:]:
            fields = line.split()
            found.append({"local": address(fields[1]), "far": address(fields[2]), "state": fields[3],
                          "tcp": name.startswith("tcp"), "inode": fields[9]})
    return found


def address(field: str) -> str:
    """The kernel prints an address as whole numbers of 32 bits, in the byte order of this machine: one for IPv4,
    four for IPv6."""
    digits = field.split(":")[0]
    numbers = [int(digits[at:at + 8], 16) for at in range(0, len(digits), 8)]
    raw = struct.pack(f"={len(numbers)}I", *numbers)
    return socket.inet_ntop(socket.AF_INET if len(raw) == 4 else socket.AF_INET6, raw)


def at_home(address_: str) -> bool:
    """Loopback only: 127.0.0.0/8, ::1, and the first kind written as IPv6. "All addresses" isn't home."""
    found = ipaddress.ip_address(address_)
    return (getattr(found, "ipv4_mapped", None) or found).is_loopback


def nowhere(address_: str) -> bool:
    """The far end of a socket without a partner: all zeros."""
    found = ipaddress.ip_address(address_)
    return (getattr(found, "ipv4_mapped", None) or found).is_unspecified


def inodes_of(pid: int | str) -> set[str]:
    """The numbers of all sockets of a program. A file that is closed in the middle must not hide the others."""
    found = set()
    try:
        names = os.listdir(f"/proc/{pid}/fd")
    except OSError:
        return found        # somebody else's program, or it has just ended
    for name in names:
        try:
            target = os.readlink(f"/proc/{pid}/fd/{name}")
        except OSError:
            continue        # closed since, such as the folder that was just read
        if target.startswith("socket:["):
            found.add(target[8:-1])
    return found


def open_listeners(entries: list[dict], inodes: set[str]) -> int:
    return sum(entry["tcp"] and entry["state"] == LISTEN and entry["inode"] in inodes
               and not at_home(entry["local"]) for entry in entries)


@probe("NIC-04")
def door_closed(bench: Linux) -> Found:
    """AI programs are the known ones by name, and everything that holds memory on the card. Only their number is
    written down. Which program it is stays on this screen."""
    holders = set(bench.nvidia.programs()) if bench.nvidia else set()
    ours, names = set(), set()
    for folder in Path("/proc").glob("[0-9]*"):
        name = (text(folder / "comm") or "").lower()
        if int(folder.name) in holders or any(name.startswith(known) for known in KNOWN_AI):
            found = inodes_of(folder.name)
            ours |= found
            if open_listeners(sockets(), found):
                names.add(name)
    entries = sockets()
    if names:
        bench.run.say(f"Open to the whole network: {', '.join(sorted(names))}")
    planted = {"local": "0.0.0.0", "far": "0.0.0.0", "state": LISTEN, "tcp": True, "inode": "planted"}

    def measured(count: int) -> Measurement:
        return Measurement([metric("open_listeners", count, "count")], coverage="all AI programs of this user")
    return Found(measured(open_listeners([*entries, planted], ours | {"planted"})),
                 measured(open_listeners(entries, ours)))


def calls_outside() -> set[str]:
    """Connections of this program that go beyond this machine."""
    return going_out(sockets(), inodes_of("self"))


def going_out(entries: list[dict], inodes: set[str]) -> set[str]:
    return {entry["inode"] for entry in entries if entry["inode"] in inodes and entry["state"] != LISTEN
            and not at_home(entry["far"]) and not nowhere(entry["far"])}


@probe("NIC-05")
def nothing_leaves(bench: Linux) -> Found:
    """Looks at our own connections after every single token."""
    engine, seen = bench.engine(), set()
    before = calls_outside()

    def look() -> None:
        bench.run.go_on()
        seen.update(calls_outside() - before)
    engine.write("Tell me about the sea.", 128, look)

    def measured(count: int, coverage: str) -> Measurement:
        return Measurement([metric("outside_connections", count, "count")], 1, coverage)
    real = measured(len(seen), "a look after each of 128 tokens")
    try:
        with socket.create_connection(("www.cloudflare.com", 443), timeout=5):
            engine.write("Tell me about the sea.", 8, look)
    except OSError as error:
        raise NotChecked("NO_LINK", "no network, so the planted connection can't be opened") from error
    return Found(measured(len(seen), "with one connection opened on purpose"), real)
