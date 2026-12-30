"""Cores, memory, this program and the versions, as far as an app may know them."""

import contextlib
import mmap
import os
import platform
import sys
from pathlib import Path

from karoptimus.adapters.android import api
from karoptimus.adapters.android.files import number, text

CPUS, PROC = Path("/sys/devices/system/cpu"), Path("/proc")
CARDS = ()              # version 1.0 uses no graphics chip of a phone
PINNING = hasattr(os, "sched_setaffinity")      # an app may choose among the cores that Android gives it
PROCESSES = False       # an app can't start a second Python, so everything runs in threads
RANKS = {1: ("core",), 2: ("small", "fast"), 3: ("small", "middle", "fast"), 4: ("small", "middle", "fast", "fastest")}


def cores() -> dict[int, str]:
    """The cores that this app may use now, and their kind by the clock they can reach."""
    allowed = sorted(os.sched_getaffinity(0)) if PINNING else range(os.cpu_count() or 1)
    speeds = {cpu: number(CPUS / f"cpu{cpu}/cpufreq/cpuinfo_max_freq") for cpu in allowed}
    if None in speeds.values():
        return dict.fromkeys(allowed, "core")
    steps = sorted(set(speeds.values()))
    names = RANKS.get(len(steps)) or tuple(f"kind {place + 1}" for place in range(len(steps)))
    return {cpu: names[steps.index(speed)] for cpu, speed in speeds.items()}


def pin(cpu: int) -> None:
    """Android may take a core away at any moment. Then the thread runs on, just not where it wanted to."""
    if PINNING:
        with contextlib.suppress(OSError):
            os.sched_setaffinity(0, {cpu})      # 0 is this thread only


def told_ghz(cpu: int) -> float | None:
    return number(CPUS / f"cpu{cpu}/cpufreq/scaling_cur_freq", 1e6)


def cache_bytes() -> int | None:
    sizes = [text(file) or "" for file in (CPUS / "cpu0/cache").glob("index*/size")]
    return max((int(size[:-1]) * 1024 for size in sizes if size.endswith("K")), default=None)


def cpu_times() -> None:
    """Not told here. The load of the last minute stands in for it."""
    return None


def boot_id() -> str:
    if told := text(PROC / "sys/kernel/random/boot_id"):
        return told
    count = api.starts()
    return "" if count is None else f"start {count}"


def power_saver() -> bool | None:
    return api.power_saver()


def memory_modules() -> None:
    return None


# ---- Programs. An app sees only itself ----

def own_memory_mib() -> float:
    pages = int((text(PROC / "self/statm") or "0 0").split()[1])
    return pages * mmap.PAGESIZE / 1024 ** 2


def programs() -> dict[int, str]:
    return {os.getpid(): "karoptimus"}


def program_name(pid: int) -> str:
    return programs().get(pid, "unknown")


def children(pid: int) -> set[int]:
    return set()


def memory_by_program() -> dict[str, float]:
    return {}


# ---- What the report says about the phone ----

def name() -> str:
    return f"Android {api.phone().get('release') or ''}".strip()


def full_name() -> str:
    told = api.phone()
    return f"{name()}, API {told['sdk']}, {told['model']}" if told else name()


def form_factor() -> str:
    return api.form_factor()


def processor() -> str:
    return api.phone().get("chip") or platform.machine() or sys.platform


def versions() -> dict[str, str | None]:
    told = api.phone()
    kernel = os.uname().release if hasattr(os, "uname") else platform.release()     # the second names Android itself
    return {"kernel": kernel, "system": f"{name()} {told.get('build') or ''}".strip(),
            "patch": told.get("patch")}
