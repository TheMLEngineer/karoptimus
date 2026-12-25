"""What Linux tells without root: temperatures, clocks, brakes, battery, memory, drive space, lid.

Everything is read from files under /sys and /proc. Both places are parameters, so a test can use made-up folders.
A value that isn't there goes into `missing` with its reason. Nothing is guessed.
"""

import mmap
import os
import time
from collections.abc import Callable
from pathlib import Path

from karoptimus.engine.telemetry import Look, Source
from karoptimus.engine.watchdog import Reading

CPU_SENSORS = ("coretemp", "k10temp", "zenpower", "cpu_thermal")
CPU_LABELS = ("Package id 0", "Tctl", "Tdie")


def text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def number(path: Path, divide: float = 1) -> float | None:
    found = text(path)
    try:
        return None if found is None else float(found) / divide
    except ValueError:
        return None


def reason(path: Path) -> str:
    """Why a file gives nothing: it's there but locked, or it isn't there."""
    return "PRIVILEGE" if path.exists() and not os.access(path, os.R_OK) else "NO_SENSOR"


def split(asked: dict[str, object], reasons: dict[str, str] | None = None) -> tuple[dict, dict]:
    """Sorts answers into the known ones and the missing ones."""
    reasons = reasons or {}
    return ({name: value for name, value in asked.items() if value is not None},
            {name: reasons.get(name, "NO_SENSOR") for name, value in asked.items() if value is None})


class LinuxSensors:
    def __init__(self, sys: Path = Path("/sys"), proc: Path = Path("/proc"), drive: Path = Path("/"),
                 clock: Callable[[], float] = time.monotonic):
        self.sys, self.proc, self.drive, self._clock = sys, proc, drive, clock
        self._chips = {}
        for chip in sorted(sys.glob("class/hwmon/hwmon*")):
            self._chips.setdefault(text(chip / "name"), chip)
        self._cpu_temp = self._find_cpu_temperature()
        self._cpus = sorted(sys.glob("devices/system/cpu/cpu[0-9]*"))
        self._brakes_before = self.cpu_brake_count()
        self._ticks_before = self._ticks()
        self._swap_before: tuple[float, float] | None = None

    # ---- Processor ----

    def _find_cpu_temperature(self) -> Path | None:
        """The file name without its ending, for example .../temp1. The whole package comes before single cores."""
        for name in CPU_SENSORS:
            chip = self._chips.get(name)
            if chip is None:
                continue
            files = sorted(chip.glob("temp*_input"))
            labels = {text(Path(str(file)[:-6] + "_label")): file for file in files}
            chosen = next((labels[label] for label in CPU_LABELS if label in labels), files[0] if files else None)
            if chosen is not None:
                return Path(str(chosen)[:-6])
        return None

    def cpu_temperature(self) -> tuple[float | None, float | None]:
        """Now, and the processor's own limit."""
        if self._cpu_temp is None:
            return None, None
        limits = [number(Path(f"{self._cpu_temp}_{kind}"), 1000) for kind in ("crit", "max")]
        return number(Path(f"{self._cpu_temp}_input"), 1000), min((limit for limit in limits if limit), default=None)

    def cpu_brake_count(self) -> int | None:
        """How often the processor slowed itself down for heat since the system started."""
        counts = [number(cpu / "thermal_throttle" / f"{kind}_throttle_count")
                  for cpu in self._cpus for kind in ("core", "package")]
        known = [count for count in counts if count is not None]
        return int(sum(known)) if known else None

    def _ticks(self) -> tuple[int, int] | None:
        """Busy and total time of all cores together, from /proc/stat."""
        first = (text(self.proc / "stat") or "").splitlines()[:1]
        parts = [int(part) for part in first[0].split()[1:9]] if first else []
        return (sum(parts) - parts[3] - parts[4], sum(parts)) if len(parts) == 8 else None

    def cpu(self) -> Look:
        now_c, limit_c = self.cpu_temperature()
        clocks = [number(cpu / "cpufreq/scaling_cur_freq", 1000) for cpu in self._cpus]
        clocks = [clock for clock in clocks if clock]
        ticks, before = self._ticks(), self._ticks_before
        busy = None
        if ticks and before and ticks[1] > before[1]:
            busy = round(min(100.0, max(0.0, 100 * (ticks[0] - before[0]) / (ticks[1] - before[1]))), 1)
        self._ticks_before = ticks
        brakes, brakes_before = self.cpu_brake_count(), self._brakes_before
        self._brakes_before = brakes
        power = self.sys / "class/powercap/intel-rapl:0/energy_uj"
        values, missing = split({
            "temp_c": now_c, "clock_mhz": round(sum(clocks) / len(clocks)) if clocks else None, "util_pct": busy,
            "fan_rpm": self.fan("cpu_fan"),
            "throttle": None if brakes is None or brakes_before is None else
                        ["THERMAL"] if brakes > brakes_before else [],
            "power_w": None}, {"power_w": reason(power)})
        return Look(values, missing, Reading("cpu", temp_c=now_c, temp_limit_c=limit_c))

    def fan(self, label: str) -> float | None:
        for chip in self._chips.values():
            for file in chip.glob("fan*_label"):
                if text(file) == label:
                    return number(Path(str(file)[:-6] + "_input"))
        return None

    def fans(self) -> dict[str, float]:
        """Every fan with a name, in turns per minute."""
        found = {}
        for chip in self._chips.values():
            for file in sorted(chip.glob("fan*_label")):
                rpm = number(Path(str(file)[:-6] + "_input"))
                if rpm is not None:
                    found[text(file) or file.name] = rpm
        return found

    # ---- Drive, battery, memory ----

    def ssd(self) -> Look | None:
        chip = self._chips.get("nvme")
        if chip is None:
            return None
        now_c, limit_c = number(chip / "temp1_input", 1000), number(chip / "temp1_crit", 1000)
        values, missing = split({"temp_c": now_c})
        return Look(values, missing, Reading("ssd0", temp_c=now_c, temp_limit_c=limit_c))

    def supplies(self, kind: str) -> list[Path]:
        found = [supply for supply in sorted(self.sys.glob("class/power_supply/*")) if text(supply / "type") == kind]
        return [supply for supply in found if text(supply / "scope") != "Device"]    # a mouse has a battery, too

    def on_mains(self) -> bool | None:
        """None: this system doesn't say. A machine without any battery is always on mains."""
        states = [text(supply / "online") for supply in self.supplies("Mains")]
        if states:
            return "1" in states
        return None if self.supplies("Battery") else True

    def battery(self) -> Look | None:
        batteries = self.supplies("Battery")
        if not batteries:
            return None
        volts, watts = number(batteries[0] / "voltage_now", 1e6), number(batteries[0] / "power_now", 1e6)
        if watts is None and volts is not None:
            amps = number(batteries[0] / "current_now", 1e6)
            watts = None if amps is None else round(volts * amps, 3)
        charge = number(batteries[0] / "capacity")
        values, missing = split({"charge_pct": charge, "power_w": watts})
        return Look(values, missing, Reading("battery", charge_pct=charge, on_mains=self.on_mains()))

    def memory(self) -> tuple[float | None, float | None]:
        """Free for new programs, and all, in GB."""
        lines = dict(line.split(":", 1) for line in (text(self.proc / "meminfo") or "").splitlines() if ":" in line)

        def gb(name: str) -> float | None:
            return int(lines[name].split()[0]) * 1024 / 1e9 if name in lines else None
        return gb("MemAvailable"), gb("MemTotal")

    def lid_closed(self) -> bool | None:
        states = [text(file) or "" for file in self.proc.glob("acpi/button/lid/*/state")]
        return any("closed" in state for state in states) if states else None

    def drive_space(self) -> tuple[float, float, float]:
        """In GB: what programs may still use, what is unused on the drive, and all."""
        found = os.statvfs(self.drive)
        return tuple(blocks * found.f_frsize / 1e9 for blocks in (found.f_bavail, found.f_bfree, found.f_blocks))

    def _swapped_in(self) -> float | None:
        """MB per second that came back from the drive since the last look."""
        lines = dict(line.split() for line in (text(self.proc / "vmstat") or "").splitlines())
        if "pswpin" not in lines:
            return None
        megabytes, now = int(lines["pswpin"]) * mmap.PAGESIZE / 1e6, self._clock()
        before, self._swap_before = self._swap_before, (megabytes, now)
        if before is None or now <= before[1]:
            return 0.0
        return round((megabytes - before[0]) / (now - before[1]), 2)

    def machine(self) -> Look:
        free, total = self.memory()
        usable, unused, drive = self.drive_space()
        values, missing = split({"mem_used_gb": None if free is None else round(total - free, 2),
                                 "swap_in_mb_s": self._swapped_in()})
        return Look(values, missing, Reading(
            "machine", memory_free_gb=free, memory_total_gb=total, drive_free_gb=usable, drive_unused_gb=unused,
            drive_total_gb=drive, lid_closed=self.lid_closed()))

    def sources(self) -> list[Source]:
        """All but the graphics card. The drive is asked once a second, because each question is a command to it."""
        return [Source("sysfs", "cpu", self.cpu), Source("procfs", "machine", self.machine),
                Source("sysfs", "ssd0", self.ssd, every_s=1), Source("sysfs", "battery", self.battery, every_s=1)]


def graphics_source(nvidia, pci: Path | None) -> Source:
    """The card, as a source. A sleeping card isn't asked, because the question alone would wake it."""
    limit_c = nvidia.heat_limit_c()

    def errors(kind: str) -> int | None:
        lines = (text(pci / f"aer_dev_{kind}") or "").splitlines() if pci else []
        return next((int(line.split()[1]) for line in lines if line.startswith("TOTAL_ERR")), None)

    def read() -> Look | None:
        if pci is not None and text(pci / "power/runtime_status") == "suspended":
            return None
        values, missing = nvidia.sample()
        fatal, nonfatal = errors("fatal"), errors("nonfatal")
        more, gone = split({"aer_correctable": errors("correctable"),
                            "aer_uncorrectable": None if fatal is None or nonfatal is None else fatal + nonfatal})
        return Look(values | more, missing | gone,
                    Reading("gpu0", temp_c=values.get("temp_c"), temp_limit_c=limit_c))
    return Source("pynvml", "gpu0", read)
