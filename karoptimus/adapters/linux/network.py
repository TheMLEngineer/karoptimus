"""The kernel's own tables of connections, and the way to the router."""

import os
import socket
import struct
from collections.abc import Callable
from pathlib import Path

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.linux.files import text
from karoptimus.adapters.shared.doors import LISTEN, at_home, going_out, nowhere, open_listeners, ping_with

__all__ = ["LISTEN", "at_home", "going_out", "nowhere", "open_listeners"]       # for the tests, from one place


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


def router() -> str:
    for line in (text(Path("/proc/net/route")) or "").splitlines()[1:]:
        fields = line.split()
        if fields[1] == "00000000":
            return socket.inet_ntoa(bytes.fromhex(fields[2])[::-1])
    raise NotChecked("NO_LINK", "no way out of this machine")


def ping(where: str, count: int, go_on: Callable[[], None]) -> list[float]:
    return ping_with(["ping", "-n", "-c", str(count), "-i", "0.2", "-W", "1", where], go_on)
