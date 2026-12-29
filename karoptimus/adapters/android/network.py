"""The connections of this app, and the way to the router. Android shows an app nobody else's connections."""

import contextlib
import os
import socket
import stat
import struct
import time
from collections.abc import Callable
from pathlib import Path

from karoptimus.adapters.android import api
from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.shared.doors import CONNECTED, LISTEN

FILES = Path("/proc/self/fd")
WAIT_S, PAUSE_S = 1.0, 0.2


def describe(line: socket.socket, inode: str) -> dict | None:
    """One socket in the form of all systems. Sockets inside the phone don't count."""
    if line.family not in (socket.AF_INET, socket.AF_INET6):
        return None
    nobody = "0.0.0.0" if line.family == socket.AF_INET else "::"
    tcp = line.type == socket.SOCK_STREAM
    waits = tcp and bool(line.getsockopt(socket.SOL_SOCKET, getattr(socket, "SO_ACCEPTCONN", 30)))
    try:
        far = line.getpeername()[0]
    except OSError:
        far = nobody        # nobody is at the other end
    return {"local": line.getsockname()[0].split("%")[0], "far": far.split("%")[0], "tcp": tcp, "inode": inode,
            "state": LISTEN if waits else CONNECTED}


def sockets() -> list[dict]:
    """All open sockets of this app, also those of native code: the kernel lists every open file."""
    found = []
    for name in os.listdir(FILES):
        with contextlib.suppress(OSError):      # closed in this moment
            about = os.stat(FILES / name)
            if stat.S_ISSOCK(about.st_mode):
                with socket.socket(fileno=os.dup(int(name))) as line:
                    if entry := describe(line, str(about.st_ino)):
                        found.append(entry)
    return found


def inodes_of(pid: int) -> set[str]:
    """Everything that `sockets` finds belongs to this app."""
    return {entry["inode"] for entry in sockets()} if pid == os.getpid() else set()


def router() -> str:
    found = api.gateway()
    if found is None:
        raise NotChecked("NO_LINK", "no way out of this phone")
    return found


def checksum(packet: bytes) -> int:
    total = sum(struct.unpack(f"!{len(packet) // 2}H", packet))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def question(number: int) -> bytes:
    """An ICMP echo request."""
    head = struct.pack("!BBHHH", 8, 0, 0, 0, number)
    return struct.pack("!BBHHH", 8, 0, checksum(head + b"KarOptim"), 0, number) + b"KarOptim"


def _answer(line: socket.socket, number: int, until: float) -> bool:
    while (left := until - time.perf_counter()) > 0:
        line.settimeout(left)
        try:
            told = line.recv(1024)
        except TimeoutError:
            return False
        except OSError:         # such as "no way to this address"
            return False
        if len(told) >= 8 and told[0] == 0 and struct.unpack_from("!H", told, 6)[0] == number:
            return True         # an older answer that comes late is passed over
    return False


def ping(where: str, count: int, go_on: Callable[[], None]) -> list[float]:
    """The times of all answers in ms. Linux lets every program ask this way, without root and without a tool."""
    times = []
    try:
        line = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
    except OSError as error:
        raise NotChecked("SANDBOX", "this phone doesn't let an app ping") from error
    with line:
        for number in range(count):
            go_on()
            start = time.perf_counter()
            with contextlib.suppress(OSError):
                line.sendto(question(number), (where, 0))
                if _answer(line, number, start + WAIT_S):
                    times.append((time.perf_counter() - start) * 1000)
            time.sleep(PAUSE_S)
    return times
