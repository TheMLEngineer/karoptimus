"""Cores, memory, programs and versions, from the libraries and the registry of Windows."""

import ctypes
import os
import platform
import struct
from ctypes import wintypes

from karoptimus import sysprobe
from karoptimus.adapters.windows import api

CARDS = (("DiscreteGPU", "Vulkan"), ("DiscreteGPU", "D3D12"))      # kinds of card and ways to talk to them, best first
PINNING = True          # a program may choose its core
PROCESSES = True        # a program may start others of its own
GROUP = 64              # Windows counts processors in groups of so many
CORES, CACHES = 0, 2    # what GetLogicalProcessorInformationEx can tell
NO_BATTERY = 128
SAVER = "a1841308-3541-4fab-bc81-f71556f20b4a"              # the power plan of this name
SAVER_OVERLAY = "961cc777-2547-4f9d-8174-7d86181b8a7a"      # the power mode "best power efficiency"
POWER_KEY = r"SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes"
WINDOWS_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
CPU_KEY, BIOS_KEY = (rf"HARDWARE\DESCRIPTION\System\{name}" for name in (r"CentralProcessor\0", "BIOS"))
BOOT_KEY = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management\PrefetchParameters"


# ---- Cores ----

def _pieces(table: bytes):
    """Each entry begins with its kind and its length."""
    at = 0
    while at + 8 <= len(table):
        kind, size = struct.unpack_from("<II", table, at)
        if size < 8:
            return
        yield kind, table[at + 8:at + size]
        at += size


def read_cores(table: bytes, allowed: int = 0) -> dict[int, str]:
    """One logical processor for each core, with its kind. The class with the highest number is the fast one."""
    found = []
    for kind, piece in _pieces(table):
        if kind == CORES:
            mask, group = struct.unpack_from("<QH", piece, 24)
            mask &= allowed if allowed and group == 0 else mask
            if mask:
                found.append((group * GROUP + (mask & -mask).bit_length() - 1, piece[1]))
    classes = {speed for _, speed in found}
    return {cpu: "core" if len(classes) < 2 else "fast" if speed == max(classes) else "small"
            for cpu, speed in sorted(found)}


def read_cache(table: bytes) -> int | None:
    """The largest cache."""
    return max((struct.unpack_from("<I", piece, 4)[0] for kind, piece in _pieces(table) if kind == CACHES),
               default=None)


def _processors(what: int) -> bytes:
    ask = api.function("kernel32", "GetLogicalProcessorInformationEx", wintypes.BOOL, ctypes.c_int, ctypes.c_void_p,
                       ctypes.c_void_p)
    size = wintypes.DWORD()
    ask(what, None, ctypes.byref(size))
    table = ctypes.create_string_buffer(size.value)
    if not ask(what, table, ctypes.byref(size)):
        raise api.failed("the list of processors")
    return table.raw[:size.value]


def cores() -> dict[int, str]:
    """One logical processor for each real core that we may use, with its kind: "fast" and "small", or "core"."""
    ours, all_ = ctypes.c_size_t(), ctypes.c_size_t()
    api.function("kernel32", "GetProcessAffinityMask", wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p,
                 ctypes.c_void_p)(_myself(), ctypes.byref(ours), ctypes.byref(all_))
    return read_cores(_processors(CORES), ours.value)


class _Group(ctypes.Structure):
    _fields_ = [("mask", ctypes.c_size_t), ("group", wintypes.WORD), ("reserved", wintypes.WORD * 3)]


def pin(cpu: int) -> None:
    """Ties this thread to one processor."""
    thread = api.function("kernel32", "GetCurrentThread", ctypes.c_void_p)()
    place = _Group(1 << cpu % GROUP, cpu // GROUP)
    if not api.function("kernel32", "SetThreadGroupAffinity", wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p,
                        ctypes.c_void_p)(thread, ctypes.byref(place), None):
        raise api.failed(f"processor {cpu}")


def clocks_mhz() -> list[int]:
    """What Windows claims about the clock of each processor of the first group."""
    count = api.function("kernel32", "GetActiveProcessorCount", wintypes.DWORD, wintypes.WORD)(0)
    room = ctypes.create_string_buffer(24 * count)
    if api.function("powrprof", "CallNtPowerInformation", ctypes.c_long, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG,
                    ctypes.c_void_p, wintypes.ULONG)(11, None, 0, room, len(room)):       # ProcessorInformation
        return []
    return [struct.unpack_from("<6I", room.raw, 24 * place)[2] for place in range(count)]


def told_ghz(cpu: int) -> float | None:
    clocks = clocks_mhz()
    return clocks[cpu] / 1000 if cpu < len(clocks) and clocks[cpu] else None


def cache_bytes() -> int | None:
    return read_cache(_processors(CACHES))


# ---- Start, power, memory ----

def cpu_times() -> tuple[float, float] | None:
    """Work and all, since the start. Windows counts its idle time as part of the kernel's."""
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    known = api.function("kernel32", "GetSystemTimes", wintypes.BOOL, *[ctypes.c_void_p] * 3)(
        *map(ctypes.byref, (idle, kernel, user)))
    everything = kernel.value + user.value
    return (float(everything - idle.value), float(everything)) if known else None


def boot_id() -> str:
    """Windows counts its starts. Where it doesn't tell the number, all starts look like one, and none is made up."""
    return str(api.registry(BOOT_KEY, "BootId") or "")


class Power(ctypes.Structure):
    _fields_ = [("mains", ctypes.c_ubyte), ("battery", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                ("saver", ctypes.c_ubyte), ("seconds_left", wintypes.DWORD), ("seconds_full", wintypes.DWORD)]


def power() -> Power:
    told = Power(255, 255, 255, 0)
    api.function("kernel32", "GetSystemPowerStatus", wintypes.BOOL, ctypes.c_void_p)(ctypes.byref(told))
    return told


def saves_power(plan: str, mode: str | None, saver: int) -> bool | None:
    """The plan as powercfg prints it, the power mode of Windows 11, and the battery saver. Any one of them counts."""
    if saver == 1 or SAVER in plan.lower() or (mode or "").lower() == SAVER_OVERLAY:
        return True
    return False if plan else None


def power_saver() -> bool | None:
    now = power()
    mode = api.registry(POWER_KEY, f"ActiveOverlay{'Dc' if now.mains == 0 else 'Ac'}PowerScheme")
    try:
        plan = api.tool("powercfg.exe", "/getactivescheme").stdout.decode("ascii", "replace")
    except OSError:
        plan = ""
    return saves_power(plan, mode, now.saver)


def _firmware() -> bytes:
    """The SMBIOS table that WMI makes its answers from. Everybody may read it here."""
    ask = api.function("kernel32", "GetSystemFirmwareTable", wintypes.UINT, wintypes.DWORD, wintypes.DWORD,
                       ctypes.c_void_p, wintypes.DWORD)
    size = ask(0x52534D42, 0, None, 0)      # "RSMB"
    if not size:
        return b""
    table = ctypes.create_string_buffer(size)
    ask(0x52534D42, 0, table, size)
    return table.raw[8:]        # 8 bytes of Windows stand before the table


def memory_modules() -> dict | None:
    table = _firmware()
    return {"memory": sysprobe.memory_modules(table)} if table else None


# ---- Programs. Only names, never command lines ----

class _Memory(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD),
                *((name, ctypes.c_size_t) for name in (
                    "most_here", "here", "most_paged", "paged", "most_fixed", "fixed", "own", "most_own", "private"))]


class _Program(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                ("name", wintypes.WCHAR * 260)]


def _myself() -> int:
    return api.function("kernel32", "GetCurrentProcess", ctypes.c_void_p)()


def _memory_of(process: int) -> _Memory | None:
    found = _Memory(ctypes.sizeof(_Memory))
    known = api.function("kernel32", "K32GetProcessMemoryInfo", wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p,
                         wintypes.DWORD)(process, ctypes.byref(found), found.size)
    return found if known else None


def _with_program(pid: int, ask):
    """Opens a program for one question. None if it has ended or belongs to somebody else."""
    process = api.function("kernel32", "OpenProcess", ctypes.c_void_p, wintypes.DWORD, wintypes.BOOL,
                           wintypes.DWORD)(api.QUERY_LIMITED, False, pid)
    if not process:
        return None
    try:
        return ask(process)
    finally:
        api.close(process)


def own_memory_mib() -> float:
    return _memory_of(_myself()).private / 1024 ** 2


def _table() -> list[tuple[int, int, str]]:
    """Number, parent and name of every program."""
    snapshot = api.function("kernel32", "CreateToolhelp32Snapshot", ctypes.c_void_p, wintypes.DWORD,
                            wintypes.DWORD)(2, 0)
    if snapshot in (None, api.NO_HANDLE):
        raise api.failed("the list of programs")
    try:
        found, one = [], _Program(ctypes.sizeof(_Program))
        step = "Process32FirstW"
        while api.function("kernel32", step, wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p)(
                snapshot, ctypes.byref(one)):
            found.append((one.pid, one.parent, one.name.removesuffix(".exe")))
            step = "Process32NextW"
        return found
    finally:
        api.close(snapshot)


def programs() -> dict[int, str]:
    return {pid: name for pid, _, name in _table()}


def program_name(pid: int) -> str:
    return programs().get(pid, "unknown")


def _began(process: int) -> int | None:
    times = [ctypes.c_ulonglong() for _ in range(4)]
    known = api.function("kernel32", "GetProcessTimes", wintypes.BOOL, *[ctypes.c_void_p] * 5)(
        process, *map(ctypes.byref, times))
    return times[0].value if known else None


def children(pid: int) -> set[int]:
    """The programs that this one started itself. Raises OSError if it has ended.

    Windows gives numbers out again and never corrects the parent. Who is older than its parent has another one."""
    table = _table()
    if pid not in {one for one, _, _ in table}:
        raise ProcessLookupError(pid)
    began = _with_program(pid, _began) or 0
    return {one for one, parent, _ in table if parent == pid and one != pid
            and (_with_program(one, _began) or began) >= began}


def memory_by_program() -> dict[str, float]:
    """GB of each program without us, and without what it shares with others. The same name counts together."""
    held: dict[str, float] = {}
    for pid, name in programs().items():
        if pid != os.getpid() and (found := _with_program(pid, _memory_of)):
            held[name] = held.get(name, 0) + min(found.here, found.private) / 1e9
    return held


# ---- What the report says about the machine ----

def windows_name(product: str, build: int) -> str:
    """Windows 11 still calls itself Windows 10 in this place."""
    return product.replace("Windows 10", "Windows 11") if build >= 22000 else product


def _build() -> tuple[int, str]:
    build = str(api.registry(WINDOWS_KEY, "CurrentBuildNumber") or 0)
    return int(build), f"{build}.{api.registry(WINDOWS_KEY, 'UBR') or 0}"


def name() -> str:
    return windows_name(str(api.registry(WINDOWS_KEY, "ProductName") or "Windows"), _build()[0])


def full_name() -> str:
    return f"{name()}, build {_build()[1]}"


def read_form(chassis: int | None, battery: int) -> str:
    """The case that the firmware names, else the battery. Bit 128 means there's none, or nobody knows."""
    if chassis is not None:
        return "laptop" if chassis in sysprobe.LAPTOPS else "desktop"
    return "desktop" if battery & NO_BATTERY else "laptop"


def form_factor() -> str:
    return read_form(sysprobe.chassis(_firmware()), power().battery)


def processor() -> str:
    return str(api.registry(CPU_KEY, "ProcessorNameString") or platform.machine()).strip()


def versions() -> dict[str, str | None]:
    microcode = api.registry(CPU_KEY, "Update Revision")
    return {"kernel": _build()[1], "system": name(), "bios": api.registry(BIOS_KEY, "BIOSVersion"),
            "microcode": hex(int.from_bytes(microcode, "little") >> 32 or int.from_bytes(microcode, "little"))
            if isinstance(microcode, bytes) else None}
