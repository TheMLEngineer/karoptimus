"""Cores, memory, programs and versions, from /sys and /proc."""

import os
import platform
from pathlib import Path

from karoptimus.adapters.linux.files import cpu_list, number, text
from karoptimus.adapters.linux.sensors import words
from karoptimus.sysprobe import LAPTOPS

CPUS, PROC = Path("/sys/devices/system/cpu"), Path("/proc")
CHASSIS, SUPPLIES = Path("/sys/class/dmi/id/chassis_type"), Path("/sys/class/power_supply")
CARDS = (("DiscreteGPU", "Vulkan"),)        # kinds of card and ways to talk to them, the best first
PINNING = True          # a program may choose its core
PROCESSES = True        # a program may start others of its own


def cores() -> dict[int, str]:
    """One logical processor for each real core that we may use, with its kind: "fast" and "small", or "core"."""
    small = set(cpu_list(text(Path("/sys/devices/cpu_atom/cpus")) or ""))
    seen, found = set(), {}
    for cpu in sorted(os.sched_getaffinity(0)):
        siblings = text(CPUS / f"cpu{cpu}/topology/thread_siblings_list") or str(cpu)
        if siblings not in seen:
            seen.add(siblings)
            found[cpu] = ("small" if cpu in small else "fast") if small else "core"
    return found


def pin(cpu: int) -> None:
    os.sched_setaffinity(0, {cpu})      # 0 is this thread only


def told_ghz(cpu: int) -> float | None:
    """What the system claims about its clock."""
    return number(CPUS / f"cpu{cpu}/cpufreq/scaling_cur_freq", 1e6)


def cache_bytes() -> int | None:
    """The largest cache of the processor."""
    sizes = [text(file) or "" for file in (CPUS / "cpu0/cache").glob("index*/size")]
    return max((int(size[:-1]) * 1024 for size in sizes if size.endswith("K")), default=None)


def read_cpu_times(line: str) -> tuple[float, float] | None:
    """Work and all, in ticks since the start. Waiting for a drive isn't work."""
    name, *ticks = line.split()[:9] or [""]
    if name != "cpu" or len(ticks) < 5:
        return None
    counted = [float(tick) for tick in ticks]
    return sum(counted) - counted[3] - counted[4], sum(counted)


def cpu_times() -> tuple[float, float] | None:
    return read_cpu_times((text(PROC / "stat") or "").partition("\n")[0])


def boot_id() -> str:
    return text(PROC / "sys/kernel/random/boot_id") or ""


def power_saver() -> bool | None:
    profile = text(Path("/sys/firmware/acpi/platform_profile"))
    return None if profile is None else profile in ("low-power", "quiet", "cool")


def memory_modules() -> dict | None:
    """What the firmware says about the modules. Only root may read that here, so sysprobe.py asks for it."""
    return None


# ---- Programs. Only names, never command lines ----

def own_memory_mib() -> float:
    pages = int((text(PROC / "self/statm") or "0 0").split()[1])
    return pages * os.sysconf("SC_PAGE_SIZE") / 1024 ** 2


def programs() -> dict[int, str]:
    return {int(folder.name): text(folder / "comm") or "" for folder in PROC.glob("[0-9]*")}


def program_name(pid: int) -> str:
    return text(PROC / str(pid) / "comm") or "unknown"


def children(pid: int) -> set[int]:
    """The programs that this one started itself. Raises OSError if it has ended."""
    found: set[int] = set()
    for task in os.listdir(f"/proc/{pid}/task"):
        with open(f"/proc/{pid}/task/{task}/children", encoding="ascii") as file:
            found |= set(map(int, file.read().split()))
    return found


def memory_by_program(proc: Path = PROC) -> dict[str, float]:
    """GB of each program without us, without what it shares with others. The same name counts together."""
    held: dict[str, float] = {}
    for status in proc.glob("[0-9]*/status"):
        if status.parent.name == str(os.getpid()):
            continue
        told = dict(line.split(":", 1) for line in (text(status) or "").splitlines() if ":" in line)
        if size := told.get("RssAnon", "").split():
            name = told["Name"].strip()
            held[name] = held.get(name, 0) + int(size[0]) * 1024 / 1e9
    return held


# ---- What the report says about the machine ----

def name() -> str:
    for line in (text(Path("/etc/os-release")) or "").splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip('"')
    return "Linux"


def full_name() -> str:
    return f"{name()}, Linux {platform.release()}"


def form_factor() -> str:
    """The firmware knows its case by a number, and everybody may read it. Else a battery inside tells it."""
    try:
        return "laptop" if int(text(CHASSIS) or "") in LAPTOPS else "desktop"
    except ValueError:
        return "laptop" if any(SUPPLIES.glob("BAT*")) else "desktop"


def processor() -> str:
    for line in (text(PROC / "cpuinfo") or "").splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return platform.machine()


def versions() -> dict[str, str | None]:
    return {"kernel": platform.release(), "system": name(), "bios": text(Path("/sys/class/dmi/id/bios_version")),
            "microcode": words(PROC / "cpuinfo").get("microcode")}
