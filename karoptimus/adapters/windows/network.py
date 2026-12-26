"""Windows' own tables of connections, and the way to the router."""

import ctypes
import ipaddress
import struct
import time
from collections.abc import Callable
from ctypes import wintypes

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.shared.doors import CONNECTED, LISTEN, at_home
from karoptimus.adapters.windows import api

V4, V6, LISTENS = 2, 23, 2
ANYWHERE = "255.255.255.255"
PING_EVERY_S, PING_WAIT_MS = 0.2, 1000


def _entry(pid: int, tcp: bool, state: int, local: bytes, far: bytes | None, ports: tuple[int, int]) -> dict:
    """Windows doesn't say who the partner of a UDP socket is. So each one that isn't bound to this machine alone
    counts as one that may talk to anybody. The key names nobody: it's only a number to tell two sockets apart."""
    here = str(ipaddress.ip_address(local))
    there = str(ipaddress.ip_address(far)) if far is not None else "127.0.0.1" if at_home(here) else ANYWHERE
    return {"local": here, "far": there, "state": LISTEN if tcp and state == LISTENS else CONNECTED, "tcp": tcp,
            "pid": pid, "inode": str(hash((pid, tcp, local, far, ports)))}


def read_table(table: bytes, family: int, tcp: bool) -> list[dict]:
    """The four tables have four different kinds of lines."""
    line = struct.Struct({(V4, True): "<I4sI4sII", (V6, True): "<16sII16sIIII", (V4, False): "<4sII",
                          (V6, False): "<16sIII"}[family, tcp])
    count, found = struct.unpack_from("<I", table)[0], []
    for told in line.iter_unpack(table[4:4 + count * line.size]):
        if (family, tcp) == (V4, True):
            state, local, port, far, far_port, pid = told
        elif tcp:
            local, _, port, far, _, far_port, state, pid = told
        else:
            local, port, pid = told[0], told[-2], told[-1]
            state, far, far_port = 0, None, 0
        found.append(_entry(pid, tcp, state, local, far, (port, far_port)))
    return found


def _table(family: int, tcp: bool) -> bytes:
    ask = api.function("iphlpapi", "GetExtendedTcpTable" if tcp else "GetExtendedUdpTable", wintypes.DWORD,
                       ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL, wintypes.ULONG, ctypes.c_int, wintypes.ULONG)
    size = wintypes.DWORD(1 << 16)
    for _ in range(10):         # the table may grow between two questions
        room = ctypes.create_string_buffer(size.value)
        wrong = ask(room, ctypes.byref(size), False, family, 5 if tcp else 1, 0)       # all, each with its owner
        if not wrong:
            return room.raw
        if wrong != 122:        # too small
            break
        size.value += 4096
    raise OSError("Windows doesn't show its connections")


def sockets() -> list[dict]:
    """All TCP and UDP sockets with their owners."""
    return [entry for family in (V4, V6) for tcp in (True, False)
            for entry in read_table(_table(family, tcp), family, tcp)]


def inodes_of(pid: int) -> set[str]:
    """The keys of all sockets of a program."""
    return {entry["inode"] for entry in sockets() if entry["pid"] == pid}


def read_router(table: bytes) -> str | None:
    """The next stop of the best way that leads everywhere."""
    count, ways = struct.unpack_from("<I", table)[0], []
    for told in struct.iter_unpack("<4s4sI4s10I", table[4:4 + count * 56]):
        target, mask, _, stop, *more = told
        if target == mask == bytes(4) and stop != bytes(4):
            ways.append((more[5], str(ipaddress.ip_address(stop))))
    return min(ways)[1] if ways else None


def router() -> str:
    ask = api.function("iphlpapi", "GetIpForwardTable", wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL)
    size = wintypes.DWORD()
    ask(None, ctypes.byref(size), False)
    size.value += 1024
    room = ctypes.create_string_buffer(size.value)
    found = None if ask(room, ctypes.byref(size), False) else read_router(room.raw)
    if found is None:
        raise NotChecked("NO_LINK", "no way out of this machine")
    return found


def ping(where: str, count: int, go_on: Callable[[], None]) -> list[float]:
    """The times of all answers in ms, by our own clock: Windows itself only counts whole milliseconds."""
    door = api.function("iphlpapi", "IcmpCreateFile", ctypes.c_void_p)()
    if door in (None, api.NO_HANDLE):
        raise NotChecked("NO_LINK", "Windows sends no pings here")
    send = api.function("iphlpapi", "IcmpSendEcho", wintypes.DWORD, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                        wintypes.WORD, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD)
    address, = struct.unpack("=I", ipaddress.ip_address(where).packed)
    data, answer, times = ctypes.create_string_buffer(32), ctypes.create_string_buffer(256), []
    try:
        for _ in range(count):
            go_on()
            start = time.perf_counter()
            came = send(door, address, data, len(data), None, answer, len(answer), PING_WAIT_MS)
            took = time.perf_counter() - start
            if came and struct.unpack_from("<I", answer.raw, 4)[0] == 0:        # 0: the target itself has answered
                times.append(took * 1000)
            time.sleep(max(0.0, PING_EVERY_S - took))
    finally:
        api.function("iphlpapi", "IcmpCloseHandle", wintypes.BOOL, ctypes.c_void_p)(door)
    return times
