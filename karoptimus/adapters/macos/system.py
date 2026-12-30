"""Cores, memory, programs and versions, from the libraries of macOS."""

import ctypes
import os
import platform
import struct

from karoptimus.adapters.macos import api

CARDS = (("IntegratedGPU", "Metal"), ("DiscreteGPU", "Metal"))     # Apple's graphics is part of the processor
PINNING = False         # the system puts every program where it likes and ignores all wishes
PROCESSES = True        # a program may start others of its own


def cores() -> dict[int, str]:
    """As many places for work as there are real cores. Nobody can say which core does it, so they have one kind."""
    return dict.fromkeys(range(api.number("hw.physicalcpu") or os.cpu_count() or 1), "core")


def pin(cpu: int) -> None:
    """Not possible here. The tests that need it are left out, and all others keep every core busy anyway."""


def told_ghz(cpu: int) -> None:
    return None


def cache_bytes() -> int | None:
    sizes = [api.number(name) for name in ("hw.perflevel0.l2cachesize", "hw.l2cachesize", "hw.l3cachesize")]
    return max((size for size in sizes if size), default=None)


def cpu_times() -> None:
    """Not told here. The load of the last minute stands in for it."""
    return None


def boot_id() -> str:
    return api.words("kern.bootsessionuuid") or ""


def power_saver() -> bool | None:
    told = api.machine_info("isLowPowerModeEnabled", ctypes.c_bool)
    return None if told is None else bool(told)


def memory_modules() -> None:
    return None


# ---- Programs. Only names, never command lines ----

def _footprint(pid: int) -> int | None:
    """Bytes that count for this program alone, as the Activity Monitor shows them. Only programs of this user."""
    room = ctypes.create_string_buffer(256)
    if api.libc("proc_pid_rusage", ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)(pid, 0, room):
        return None
    return struct.unpack_from("<10Q", room.raw, 16)[7]


def own_memory_mib() -> float:
    return (_footprint(os.getpid()) or 0) / 1024 ** 2


def _name(pid: int) -> str:
    room = ctypes.create_string_buffer(256)
    api.libc("proc_name", ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)(pid, room, len(room))
    return room.value.decode("utf-8", "replace")


def pids() -> list[int]:
    ask = api.libc("proc_listallpids", ctypes.c_int, ctypes.c_void_p, ctypes.c_int)
    room = (ctypes.c_int * (ask(None, 0) + 256))()
    return [pid for pid in room[:max(0, ask(room, ctypes.sizeof(room)))] if pid > 0]


def programs() -> dict[int, str]:
    return {pid: _name(pid) for pid in pids()}


def program_name(pid: int) -> str:
    return _name(pid) or "unknown"


def children(pid: int) -> set[int]:
    """The programs that this one started itself. Raises OSError if it has ended."""
    os.kill(pid, 0)         # only asks whether it lives
    room = (ctypes.c_int * 1024)()
    count = api.libc("proc_listchildpids", ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int)(
        pid, room, ctypes.sizeof(room))
    return {child for child in room[:max(0, count)] if child > 0}


def memory_by_program() -> dict[str, float]:
    """GB of each program of this user, without us. The same name counts together."""
    held: dict[str, float] = {}
    for pid, name in programs().items():
        if pid != os.getpid() and (size := _footprint(pid)):
            held[name] = held.get(name, 0) + size / 1e9
    return held


# ---- What the report says about the machine ----

def name() -> str:
    return f"macOS {platform.mac_ver()[0]}"


def full_name() -> str:
    return f"{name()}, build {api.words('kern.osversion')}"


def read_form(model: str, battery: bool) -> str:
    """Newer ones only call themselves "Mac16,1", whatever they are. Of all Macs only a MacBook has a battery."""
    return "laptop" if "MacBook" in model or battery else "desktop"


def form_factor() -> str:
    return read_form(api.words("hw.model") or "", "InternalBattery" in api.text("/usr/bin/pmset", "-g", "batt"))


def processor() -> str:
    return api.words("machdep.cpu.brand_string") or platform.machine()


def versions() -> dict[str, str | None]:
    """The firmware comes with the system here, so the build stands for both."""
    return {"kernel": platform.release(), "system": full_name()}
