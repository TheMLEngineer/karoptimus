"""The Linux adapter. It measures and never judges, needs no root, and imports each heavy package only when used."""

import platform
from pathlib import Path

from karoptimus.adapters import probes_compute, probes_readings
from karoptimus.adapters.base import Context, NotChecked, Probe
from karoptimus.adapters.linux_sensors import LinuxSensors, graphics_source, number, text
from karoptimus.adapters.nvidia import NoNvidia, Nvidia
from karoptimus.engine.telemetry import Source

# The drive's health comes before anything writes. The last three look back at the whole run.
FIRST = ("PWR-01", "SSD-01")
LAST = ("COOL-03", "PCIE-01", "SYS-03")
CARD_PARTS = ("GPU", "VRAM", "PCIE", "AI", "COOL")


class Linux:
    name = "linux"

    def __init__(self) -> None:
        self.sensors = LinuxSensors()
        self.nvidia: Nvidia | None = None
        self.card_folder: Path | None = None
        self._run_started: float | None = None
        try:
            self.nvidia = Nvidia()
            self.card_folder = self._folder_of(self.nvidia.value("nvmlDeviceGetPciInfo_v3"))
        except NoNvidia:
            pass    # a machine without an NVIDIA card is a normal machine; its graphics tests say NO_GPU

    @staticmethod
    def _folder_of(pci) -> Path | None:
        if pci is None:
            return None
        folder = Path(f"/sys/bus/pci/devices/{pci.domain:04x}:{pci.bus:02x}:{pci.device:02x}.0")
        return folder if folder.exists() else None

    def sources(self) -> list[Source]:
        card = [graphics_source(self.nvidia, self.card_folder)] if self.nvidia else []
        return [*self.sensors.sources(), *card]

    # ---- The tests ----

    def has_graphics(self) -> bool:
        return self.nvidia is not None

    def speed_waits(self) -> bool:
        snapshot = probes_readings.power_snapshot(self.sensors)
        return snapshot["on_mains"] is False or probes_readings.saver_on(snapshot) is True

    def order(self, test_ids: list[str]) -> list[str]:
        middle = [test_id for test_id in test_ids if test_id not in (*FIRST, *LAST)]
        return [*(test_id for test_id in FIRST if test_id in test_ids), *middle,
                *(test_id for test_id in LAST if test_id in test_ids)]

    def devices(self, test_id: str) -> set[str]:
        part = test_id.split("-")[0]
        return ({"gpu0"} if part in CARD_PARTS or test_id == "SYS-01" else set()) | (
            {"ssd0"} if part == "SSD" else set())

    def probe(self, test_id: str, context: Context) -> Probe:
        if self._run_started is None:
            self._run_started = context.sidecar.now()
        tests = {
            "PWR-01": lambda: probes_readings.pwr_01(self.sensors),
            "SSD-01": lambda: probes_readings.ssd_01(context, Path.home()),
            "CPU-02": lambda: probes_compute.cpu_02(context),
            "COOL-03": lambda: self._cool_03(context),
        }
        if test_id not in tests:
            raise NotChecked("NO_ADAPTER")
        return tests[test_id]()

    def _cool_03(self, context: Context) -> Probe:
        return probes_readings.cool_03(context, self.nvidia.heat_limit_c() if self.nvidia else None,
                                       self._run_started)

    # ---- What kind of machine this is ----

    def machine(self, machine_id: str) -> dict:
        """The machine in the report. No serial number, no name, no path; the filter cleans it once more."""
        release = platform.freedesktop_os_release()
        cpu = next((line.split(":", 1)[1].strip() for line in (text(Path("/proc/cpuinfo")) or "").splitlines()
                    if line.startswith("model name")), platform.machine())
        _, ram_gb = self.sensors.memory()
        return {"id": machine_id, "os": f"{release.get('PRETTY_NAME', 'Linux')}, kernel {platform.release()}",
                "cpu": cpu, "ram_gb": round(ram_gb, 1), "unified_memory": False, "gpus": self._cards(),
                "storage": self._drives(), "drivers": self.versions()}

    def _cards(self) -> list[dict]:
        if self.nvidia is None:
            return []
        ask = self.nvidia.value
        memory, ecc = ask("nvmlDeviceGetMemoryInfo"), ask("nvmlDeviceGetEccMode")
        return [{"name": self.nvidia.text(ask("nvmlDeviceGetName")),
                 "vram_gb": None if memory is None else round(memory.total / 1e9, 1),
                 "ecc": bool(ecc[0]) if ecc else None,
                 "pcie_gen_max": ask("nvmlDeviceGetMaxPcieLinkGeneration"),
                 "pcie_lanes_max": ask("nvmlDeviceGetMaxPcieLinkWidth")}]

    @staticmethod
    def _drives() -> list[str]:
        found = []
        for drive in sorted(Path("/sys/block").glob("*")):
            size = number(drive / "size") or 0
            if (drive / "device").exists() and size and text(drive / "removable") == "0":
                kind = "NVMe SSD" if drive.name.startswith("nvme") else \
                       "SSD" if text(drive / "queue/rotational") == "0" else "hard disk"
                found.append(f"{kind}, {size * 512 / 1e9:.0f} GB")
        return found

    def versions(self) -> dict[str, str]:
        """What SYS-06 compares with the best day."""
        found = {"kernel": platform.release(), "firmware": text(Path("/sys/class/dmi/id/bios_version"))}
        if self.nvidia:
            nv = self.nvidia._nv
            found["gpu driver"] = self.nvidia.text(nv.nvmlSystemGetDriverVersion())
            found["gpu firmware"] = self.nvidia.text(self.nvidia.value("nvmlDeviceGetVbiosVersion"))
        return {name: value for name, value in found.items() if value and value != "None"}

    def close(self) -> None:
        if self.nvidia:
            self.nvidia.close()
