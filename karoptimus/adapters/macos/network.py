"""Connections as macOS shows them for the programs of this user, and the way to the router."""

import ctypes
import ipaddress
import re
import struct
from collections.abc import Callable

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.macos import api, system
from karoptimus.adapters.shared.doors import CONNECTED, LISTEN, ping_with

LIST_FILES, ABOUT_SOCKET, IS_SOCKET = 1, 3, 2
INTERNET, TCP = 1, 2            # kinds of sockets. All others stay inside this machine
V4, LISTENS = 1, 1
HEAD = 24 + 240                 # struct socket_fdinfo: what stands before the addresses
SIZE = 1024                     # larger than the whole struct


def read_socket(told: bytes, pid: int, number: int) -> dict | None:
    """struct socket_fdinfo from sys/proc_info.h. The key is only a number to tell two sockets apart."""
    kind, = struct.unpack_from("<i", told, HEAD - 8)
    if kind not in (INTERNET, TCP):
        return None
    far_port, port = struct.unpack_from("<2i", told, HEAD)
    first = 12 if told[HEAD + 24] & V4 else 0           # an IPv4 address stands at the end of the 16 bytes
    far, local = (str(ipaddress.ip_address(told[HEAD + at + first:HEAD + at + 16])) for at in (32, 48))
    state = struct.unpack_from("<i", told, HEAD + 80)[0] if kind == TCP else None
    return {"local": local, "far": far, "state": LISTEN if state == LISTENS else CONNECTED, "tcp": kind == TCP,
            "pid": pid, "inode": str(hash((pid, number, local, port, far, far_port)))}


def _sockets_of(pid: int) -> list[dict]:
    """Nothing for programs of other users: the kernel doesn't tell about them."""
    ask = api.libc("proc_pidinfo", ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p,
                   ctypes.c_int)
    size = ask(pid, LIST_FILES, 0, None, 0)
    if size <= 0:
        return []
    files = ctypes.create_string_buffer(size + 32 * 8)
    size = ask(pid, LIST_FILES, 0, files, len(files))
    about = api.libc("proc_pidfdinfo", ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
                     ctypes.c_int)
    found, told = [], ctypes.create_string_buffer(SIZE)
    for number, kind in struct.iter_unpack("<iI", files.raw[:max(0, size) // 8 * 8]):
        if kind == IS_SOCKET and about(pid, number, ABOUT_SOCKET, told, SIZE) > HEAD + 84:
            if entry := read_socket(told.raw, pid, number):
                found.append(entry)
    return found


def sockets() -> list[dict]:
    return [entry for pid in system.pids() for entry in _sockets_of(pid)]


def inodes_of(pid: int) -> set[str]:
    """The keys of all sockets of a program."""
    return {entry["inode"] for entry in _sockets_of(pid)}


def read_router(told: str) -> str | None:
    found = re.search(r"gateway:\s*(\d+\.\d+\.\d+\.\d+)", told)
    return found[1] if found else None


def router() -> str:
    found = read_router(api.text("/sbin/route", "-n", "get", "default"))
    if found is None:
        raise NotChecked("NO_LINK", "no way out of this machine")
    return found


def ping(where: str, count: int, go_on: Callable[[], None]) -> list[float]:
    return ping_with(["/sbin/ping", "-n", "-c", str(count), "-i", "0.2", "-W", "1000", where], go_on)     # -W in ms
