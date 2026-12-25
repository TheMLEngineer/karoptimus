"""What this machine says about itself without root: heat, clocks, fans, battery, lid, memory, drive and card.

Every class method is one source for the sidecar. A sensor that isn't there becomes a reason code. The folders are
parameters, so that the tests can build a small machine out of text files.
"""

import os
import shutil
import statistics
import time
from collections.abc import Callable
from pathlib import Path

from karoptimus.adapters.linux.files import number, text, why_missing
from karoptimus.engine.telemetry import Look, Source
from karoptimus.engine.watchdog import Reading

PAGE = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096


def words(path: Path) -> dict[str, str]:
    """Files such as /proc/meminfo: a name, then a value."""
    lines = (line.replace(":", " ").split() for line in (text(path) or "").splitlines())
    return {parts[0]: parts[1] for parts in lines if len(parts) > 1}


class Sensors:
    def __init__(self, sys_folder: Path = Path("/sys"), proc_folder: Path = Path("/proc"), home: Path | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.sys, self.proc, self.home, self._clock = sys_folder, proc_folder, home or Path.home(), clock
        self._chips = {text(chip / "name"): chip for chip in sorted((sys_folder / "class/hwmon").glob("hwmon*"))}
        supplies = {supply: text(supply / "type") for supply in sorted((sys_folder / "class/power_supply").glob("*"))}
        self.battery = next((supply for supply, kind in supplies.items() if kind == "Battery"), None)
        self._mains = [supply for supply, kind in supplies.items() if kind == "Mains"]
        self._swap: tuple[float, float] | None = None
        self._cpu_shutdown_c = self._shutdown_c()

    # ---- Processor ----

    def _heat_file(self) -> Path | None:
        """The sensor for the whole processor: Intel's coretemp, AMD's k10temp, else the mainboard's."""
        for name in ("coretemp", "k10temp", "zenpower", "acpitz"):
            if name in self._chips:
                chip = self._chips[name]
                whole = [file for file in chip.glob("temp*_label")
                         if (text(file) or "").startswith(("Package", "Tctl"))]
                return Path(str(whole[0]).replace("_label", "_input")) if whole else chip / "temp1_input"
        return None

    def cpu(self) -> Look:
        values, missing, heat = {}, {}, self._heat_file()
        if heat and (now_c := number(heat, 1000)) is not None:
            values["temp_c"] = now_c
        else:
            missing["temp_c"] = why_missing(heat) if heat else "NO_SENSOR"
        clocks = [number(file, 1000) for file in
                  (self.sys / "devices/system/cpu").glob("cpu[0-9]*/cpufreq/scaling_cur_freq")]
        if known := [clock for clock in clocks if clock]:
            values["clock_mhz"] = round(statistics.median(known))
        else:
            missing["clock_mhz"] = "NO_SENSOR"
        fans = self.fans()
        if fans:
            values["fan_rpm"] = fans.get("cpu_fan", max(fans.values()))
        else:
            missing["fan_rpm"] = "NO_SENSOR"
        missing["power_w"] = why_missing(self.sys / "class/powercap/intel-rapl:0/energy_uj")
        limit = number(Path(str(heat).replace("_input", "_crit")), 1000) if heat else None
        return Look(values, missing, (Reading("cpu", temp_c=values.get("temp_c"), temp_limit_c=limit,
                                              shutdown_c=self._cpu_shutdown_c),))

    def _shutdown_c(self) -> float | None:
        """Where the system switches off because of this chip, if the kernel names that point. The limit of the sensor
        itself is something else: there an Intel chip only slows down, and short peaks at 97 to 100 °C are normal."""
        for zone in sorted((self.sys / "class/thermal").glob("thermal_zone*")):
            if text(zone / "type") == "x86_pkg_temp":
                for kind in zone.glob("trip_point_*_type"):
                    if text(kind) == "critical":
                        return number(Path(str(kind).replace("_type", "_temp")), 1000)
        return None

    def heat_limit_c(self) -> float | None:
        heat = self._heat_file()
        return number(Path(str(heat).replace("_input", "_crit")), 1000) if heat else None

    def processor_brakes(self) -> int:
        """How often the whole chip has slowed itself down because of heat since the start of the system."""
        counts = [number(file) for file in
                  (self.sys / "devices/system/cpu").glob("cpu[0-9]*/thermal_throttle/package_throttle_count")]
        return int(max((count for count in counts if count is not None), default=0))    # all cores tell the same

    def fans(self) -> dict[str, float]:
        """Every fan that has a name, in turns per minute."""
        found = {}
        for chip in self._chips.values():
            for label in sorted(chip.glob("fan*_label")):
                rpm = number(Path(str(label).replace("_label", "_input")))
                if rpm is not None:
                    found[text(label) or label.name] = rpm
        return found

    # ---- Power, lid, memory ----

    def on_mains(self) -> bool | None:
        states = [number(supply / "online") for supply in self._mains]
        known = [state for state in states if state is not None]
        return any(state == 1 for state in known) if known else None

    def lid_closed(self) -> bool | None:
        states = [text(file) or "" for file in (self.proc / "acpi/button/lid").glob("*/state")]
        return any("closed" in state for state in states) if states else None

    def memory_gb(self) -> tuple[float, float] | None:
        """Free for new programs, and all."""
        info = words(self.proc / "meminfo")
        try:
            return int(info["MemAvailable"]) * 1024 / 1e9, int(info["MemTotal"]) * 1024 / 1e9
        except KeyError:
            return None

    def swap_in_mb_s(self) -> float | None:
        """How fast memory comes back from the drive. The first look has nothing to compare with."""
        pages, now = words(self.proc / "vmstat").get("pswpin"), self._clock()
        if pages is None:
            return None
        before, self._swap = self._swap, (now, float(pages))
        if before is None or now <= before[0]:
            return None
        return round((float(pages) - before[1]) * PAGE / 1e6 / (now - before[0]), 3)

    def machine(self) -> Look:
        """Battery, lid and memory. The watchdog needs all three."""
        memory, values, missing = self.memory_gb() or (None, None), {}, {}
        charge = number(self.battery / "capacity") if self.battery else None
        if charge is not None:
            values["charge_pct"] = charge
        else:
            missing["charge_pct"] = "NO_SENSOR" if self.battery else "NO_BATTERY"
        if (swapped := self.swap_in_mb_s()) is not None:
            values["swap_in_mb_s"] = swapped
        if memory[0] is not None:
            values["mem_used_gb"] = round(memory[1] - memory[0], 2)
        return Look(values, missing, (Reading(charge_pct=charge, on_mains=self.on_mains(), memory_free_gb=memory[0],
                                              memory_total_gb=memory[1], lid_closed=self.lid_closed()),))

    # ---- Drive ----

    def drive(self) -> Look:
        """Its heat, and the room on it. Linux keeps some room for itself: what we may use and what is really empty
        are two numbers. The first must stay above 20 GB, the second above 15%."""
        room = shutil.disk_usage(self.home)
        readings = [Reading("ssd0", drive_free_gb=room.free / 1e9),
                    Reading("ssd0", drive_free_gb=(room.total - room.used) / 1e9, drive_total_gb=room.total / 1e9)]
        chip = self._chips.get("nvme")
        heat = number(chip / "temp1_input", 1000) if chip else None
        if heat is None:
            return Look({}, {"temp_c": "NO_SENSOR"}, tuple(readings))
        readings.append(Reading("ssd0", temp_c=heat, temp_limit_c=number(chip / "temp1_crit", 1000)))
        return Look({"temp_c": heat}, {}, tuple(readings))

    def sources(self) -> list[Source]:
        return [Source("sysfs", "cpu", self.cpu), Source("procfs", "machine", self.machine),
                Source("hwmon nvme", "ssd0", self.drive, every_s=1.0)]


def link_errors(device: Path) -> dict[str, int]:
    """The error counters that the kernel keeps for one PCIe device."""
    found = {}
    for name, kinds in {"aer_correctable": ["correctable"], "aer_uncorrectable": ["fatal", "nonfatal"]}.items():
        counts = [int(count) for kind in kinds for word, count in words(device / f"aer_dev_{kind}").items()
                  if word.startswith("TOTAL_ERR")]
        if counts:
            found[name] = sum(counts)
    return found


def card_source(nvidia, sys_folder: Path = Path("/sys")) -> Source:
    """The NVIDIA card. A card that has switched itself off is left asleep: asking would wake it up."""
    device = sys_folder / "bus/pci/devices" / nvidia.pci_address()
    limits = nvidia.heat_limits()

    def ask() -> Look:
        if text(device / "power/runtime_status") == "suspended":
            return Look()
        values, missing = nvidia.look()
        errors = link_errors(device)
        missing |= {name: "NO_SENSOR" for name in ("aer_correctable", "aer_uncorrectable") if name not in errors}
        return Look(values | errors, missing, (Reading("gpu0", temp_c=values.get("temp_c"), temp_limit_c=limits.stop_c,
                                                       shutdown_c=limits.shutdown_c),))
    return Source("pynvml", "gpu0", ask)
