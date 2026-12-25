"""The Linux adapter: which probe belongs to which test, and what kind of machine this is.

It measures and never judges, needs no root, and imports each heavy package only when it's used.
"""

import platform
import time
from importlib import metadata
from pathlib import Path

from karoptimus.adapters import graphics, models, probes_ai, probes_compute, probes_heat, probes_host, probes_readings
from karoptimus.adapters.base import Context, NotChecked, Probe
from karoptimus.adapters.engine_llama import Engine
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
        self._errors_before: dict[str, int] = {}
        self._card: graphics.Card | None = None
        self._engine: Engine | None = None
        self._heat: probes_heat.HeatRun | None = None
        self.heat_s = {"rest_s": 60, "load_s": 900, "slow_s": 60}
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
            self._run_started, self._wall_started = context.sidecar.now(), time.time()
            self._errors_before = probes_readings.counters(self.sensors.sys, self.card_folder)
        tests = {
            "PWR-01": lambda: probes_readings.pwr_01(self.sensors),
            "SSD-01": lambda: probes_readings.ssd_01(context, Path.home()),
            "CPU-02": lambda: probes_compute.cpu_02(context),
            "CPU-04": lambda: probes_compute.cpu_04(context),
            "CPU-01": lambda: probes_host.cpu_01(context),
            "CPU-03": lambda: probes_host.cpu_03(context),
            "CPU-05": lambda: probes_host.cpu_05(context),
            "CPU-06": lambda: probes_host.cpu_06(context),
            "RAM-01": lambda: probes_host.ram_01(context, self.sensors.memory()),
            "RAM-02": lambda: probes_host.ram_02(context, self.sensors.memory()),
            "RAM-03": lambda: probes_host.ram_03(context, self.sensors.memory()[0]),
            "RAM-04": lambda: probes_host.ram_04(context, self.sensors.memory()[0], self.cache_bytes(), None),
            "RAM-05": lambda: probes_host.ram_05(context, self.sensors.memory(), self.needed_gb(context) - 1),
            "COOL-01": lambda: probes_heat.cool_01(self.heat(context)),
            "COOL-02": lambda: probes_heat.cool_02(self.heat(context)),
            "COOL-04": lambda: probes_heat.cool_04(context, self.heat(context)),
            "COOL-05": lambda: probes_heat.cool_05(self.heat(context).loaded["gpu0"], self.heat_target_c(),
                                                   self.heat_s["load_s"]),
            "COOL-06": lambda: probes_heat.cool_06(context, self.heat(context)),
            "GPU-01": lambda: probes_compute.gpu_01(context, self.card()),
            "VRAM-01": lambda: probes_compute.vram_01(context, self.card(), self.free_gb, self.needed_gb(context),
                                                      self.programs()),
            "VRAM-02": lambda: probes_compute.vram_02(context, self.card(), self.free_gb(), self.memory().total / 1e9),
            "VRAM-04": lambda: probes_compute.vram_04(context, self.card()),
            "SYS-01": lambda: probes_ai.sys_01(context, self.engine(context), self.card().name),
            "AI-01": lambda: probes_ai.ai_01(context, self.engine(context), context.model is None),
            "AI-02": lambda: probes_ai.ai_02(context, self.engine(context), probes_ai.find_model(context)),
            "SYS-06": lambda: probes_readings.sys_06(context, self.versions()),
            "COOL-03": lambda: probes_readings.cool_03(context, self.heat_limit_c(), self._run_started),
            "PCIE-01": lambda: self._pcie_01(context),
            "SYS-03": lambda: probes_readings.sys_03(self.sensors.sys, self.card_folder, self._errors_before,
                                                     self._wall_started),
        }
        if test_id not in tests:
            raise NotChecked("NO_ADAPTER")
        return tests[test_id]()

    def _pcie_01(self, context: Context) -> Probe:
        if self.card_folder is None:
            raise NotChecked("NO_LINK")
        limits = probes_readings.link_limits(self.card_folder)
        card = self.card()
        probes_compute.copy_to_card(context, card, 1)     # wakes the link up; it needs a moment to reach full speed
        started = context.sidecar.now()
        gb_s = probes_compute.copy_to_card(context, card, 3)
        seconds, samples = context.sidecar.now() - started, context.sidecar.since(started, "gpu0")
        halved = [{**values, "pcie_lanes": max(1, limits[1] // 2)} for values in samples]
        return Probe(probes_readings.link_state(halved, limits, gb_s, seconds),
                     probes_readings.link_state(samples, limits, gb_s, seconds))

    # ---- What the tests share: the card, the engine, the memory ----

    def card(self) -> graphics.Card:
        if self._card is None:
            try:
                self._card = graphics.Card("NVIDIA")
            except ImportError as error:
                raise NotChecked("NO_ADAPTER", "wgpu isn't installed") from error
            except graphics.NoCard as error:
                raise NotChecked("NO_GPU", str(error)) from error
        return self._card

    def engine(self, context: Context) -> Engine:
        if self._engine is None:
            self._engine = probes_ai.open_engine(probes_ai.find_model(context))
        return self._engine

    def heat(self, context: Context) -> probes_heat.HeatRun:
        """A quarter of an hour of load, once per run. Five tests look at it."""
        if self._heat is None:
            card = self.card() if self.has_graphics() else None
            self._heat = probes_heat.heat_run(context, card, self.sensors.fans, **self.heat_s)
        return self._heat

    def heat_limit_c(self) -> float | None:
        return self.nvidia.heat_limit_c() if self.nvidia else None

    def heat_target_c(self) -> float | None:
        return self.nvidia.heat_target_c() if self.nvidia else None

    def cache_bytes(self) -> int:
        """The largest cache of the processor."""
        sizes = [text(file) for file in Path("/sys/devices/system/cpu/cpu0/cache").glob("index*/size")]
        return max((int(size[:-1]) * 1024 for size in sizes if size and size.endswith("K")), default=32 * 1024 ** 2)

    def memory(self):
        found = self.nvidia.value("nvmlDeviceGetMemoryInfo") if self.nvidia else None
        if found is None:
            raise NotChecked("NO_SENSOR", "the card doesn't tell its free memory")
        return found

    def free_gb(self) -> float:
        return self.memory().free / 1e9

    @staticmethod
    def needed_gb(context: Context) -> float:
        """Weights, the running text and 1 GB for the rest. The running text is small at 1024 tokens."""
        weights = context.model.stat().st_size if context.model else models.REFERENCE.size
        return weights * 1.05 / 1e9 + 1

    def programs(self) -> str:
        """The programs on the card by name and size. The plain name only: a path would show private folders."""
        found = []
        held_by = self.nvidia.programs() if self.nvidia else {}
        for pid, held in sorted(held_by.items(), key=lambda one: -(one[1] or 0)):
            name = text(Path(f"/proc/{pid}/comm")) or "unknown"
            if held and held >= 0.1:
                found.append(f"{name} {held:.1f} GB")
        return ", ".join(found[:5]) or "none above 0.1 GB"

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
        for name, package in (("engine", "llama-cpp-python"), ("wgpu", "wgpu")):
            try:
                found[name] = metadata.version(package)
            except metadata.PackageNotFoundError:
                pass
        return {name: value for name, value in found.items() if value and value != "None"}

    def close(self) -> None:
        if self._engine:
            self._engine.close()
        if self._card:
            self._card.close()
        if self.nvidia:
            self.nvidia.close()
