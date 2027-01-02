"""The sensors of an NVIDIA card, through NVML. Consumer cards leave many questions open. Each open one becomes a
reason code and never an error."""

from dataclasses import dataclass

# What makes the card go slower, as NVML names it, and the word for it in our log.
BRAKES = {
    "nvmlClocksThrottleReasonSwPowerCap": "POWER_CAP",
    "nvmlClocksThrottleReasonSwThermalSlowdown": "THERMAL",
    "nvmlClocksThrottleReasonHwThermalSlowdown": "THERMAL",
    "nvmlClocksThrottleReasonHwSlowdown": "HW_BRAKE",
    "nvmlClocksThrottleReasonHwPowerBrakeSlowdown": "HW_BRAKE",
}


class NoNvidia(RuntimeError):
    """No NVIDIA card, or no driver, or no nvidia-ml-py."""


@dataclass(frozen=True)
class HeatLimits:
    """Limits far apart. At `target_c` the driver begins to slow down gently, and that's normal. At `stop_c` the
    chip protects itself, and nothing may ever stay there."""
    target_c: float | None
    stop_c: float | None
    shutdown_c: float | None = None     # here the card switches itself off


class Nvidia:
    shares_memory = False       # what doesn't fit goes to the computer's memory, and the free memory shows it

    def __init__(self, index: int = 0):
        try:
            import pynvml
        except ImportError as error:
            raise NoNvidia("nvidia-ml-py isn't installed") from error
        self.nvml = pynvml
        try:
            pynvml.nvmlInit()
            self.card = pynvml.nvmlDeviceGetHandleByIndex(index)
        except pynvml.NVMLError as error:
            raise NoNvidia(str(error)) from error

    @staticmethod
    def waits_for_restart() -> bool:
        """An update has exchanged the driver's files while the old driver was running. Until the machine starts again,
        no program reaches the card."""
        try:
            import pynvml
            pynvml.nvmlInit()
        except ImportError:
            return False
        except pynvml.NVMLError as error:
            return error.value == pynvml.NVML_ERROR_LIB_RM_VERSION_MISMATCH
        pynvml.nvmlShutdown()
        return False

    def ask(self, question: str, *more: object) -> tuple[object, str | None]:
        """The answer and None, or None and the reason code."""
        try:
            return getattr(self.nvml, question)(self.card, *more), None
        except self.nvml.NVMLError_NoPermission:
            return None, "PRIVILEGE"
        except (self.nvml.NVMLError, AttributeError):       # AttributeError: an older package without this question
            return None, "NO_SENSOR"

    def get(self, question: str, *more: object) -> object:
        return self.ask(question, *more)[0]

    def name(self) -> str:
        name = self.get("nvmlDeviceGetName")
        return name.decode() if isinstance(name, bytes) else str(name)

    def pci_address(self) -> str:
        """As the kernel writes it: 0000:01:00.0."""
        address = self.nvml.nvmlDeviceGetPciInfo(self.card).busId
        address = (address.decode() if isinstance(address, bytes) else address).lower()
        return address[-12:]

    def look(self) -> tuple[dict, dict]:
        """All values of this moment, and the reason for each one that is missing."""
        nvml = self.nvml
        questions = {
            "temp_c": (("nvmlDeviceGetTemperature", nvml.NVML_TEMPERATURE_GPU), None),
            "power_w": (("nvmlDeviceGetPowerUsage",), lambda milliwatts: milliwatts / 1000),
            "clock_mhz": (("nvmlDeviceGetClockInfo", nvml.NVML_CLOCK_SM), None),
            "mem_clock_mhz": (("nvmlDeviceGetClockInfo", nvml.NVML_CLOCK_MEM), None),
            "util_pct": (("nvmlDeviceGetUtilizationRates",), lambda busy: busy.gpu),
            "mem_used_gb": (("nvmlDeviceGetMemoryInfo",), lambda memory: round(memory.used / 1e9, 3)),
            "pcie_gen": (("nvmlDeviceGetCurrPcieLinkGeneration",), None),
            "pcie_lanes": (("nvmlDeviceGetCurrPcieLinkWidth",), None),
            "pcie_replays": (("nvmlDeviceGetPcieReplayCounter",), None),
            "ecc_corrected": (("nvmlDeviceGetTotalEccErrors", nvml.NVML_MEMORY_ERROR_TYPE_CORRECTED,
                               nvml.NVML_VOLATILE_ECC), None),
            "ecc_uncorrected": (("nvmlDeviceGetTotalEccErrors", nvml.NVML_MEMORY_ERROR_TYPE_UNCORRECTED,
                                 nvml.NVML_VOLATILE_ECC), None),
            "throttle": (("nvmlDeviceGetCurrentClocksThrottleReasons",), self._brakes),
        }
        values, missing = {}, {}
        for name, (question, change) in questions.items():
            answer, reason = self.ask(*question)
            if reason:
                missing[name] = reason
            else:
                values[name] = change(answer) if change else answer
        return values, missing

    def _brakes(self, bits: int) -> list[str]:
        return sorted({word for name, word in BRAKES.items() if bits & getattr(self.nvml, name)})

    def heat_limits(self) -> HeatLimits:
        def lowest(*names: str) -> float | None:
            kinds = [getattr(self.nvml, f"NVML_TEMPERATURE_THRESHOLD_{name}", None) for name in names]
            found = [self.get("nvmlDeviceGetTemperatureThreshold", kind) for kind in kinds if kind is not None]
            return min((float(limit) for limit in found if limit), default=None)
        stop = lowest("SLOWDOWN", "SHUTDOWN", "GPU_MAX")
        return HeatLimits(lowest("GPS_CURR", "ACOUSTIC_CURR") or stop, stop, lowest("SHUTDOWN"))

    def memory_gb(self) -> tuple[float, float] | None:
        """Free and total."""
        memory = self.get("nvmlDeviceGetMemoryInfo")
        return None if memory is None else (memory.free / 1e9, memory.total / 1e9)

    def memory_bus(self) -> tuple[int, int] | None:
        """The highest memory clock in MHz and the width of the bus in bits, as the driver reads them from the card."""
        clock = self.get("nvmlDeviceGetMaxClockInfo", self.nvml.NVML_CLOCK_MEM)
        width = self.get("nvmlDeviceGetMemoryBusWidth")
        return (clock, width) if clock and width else None

    def programs(self) -> dict[int, float]:
        """Process numbers with the GB they hold on the card."""
        held: dict[int, float] = {}
        for kind in ("Compute", "Graphics"):
            for process in self.get(f"nvmlDeviceGet{kind}RunningProcesses") or []:
                held[process.pid] = (process.usedGpuMemory or 0) / 1e9
        return held

    def replays(self) -> int | None:
        """How often a packet on the link had to be sent again."""
        return self.get("nvmlDeviceGetPcieReplayCounter")

    def describe(self) -> dict:
        size = self.memory_gb()
        return {"name": self.name(), "vram_gb": round(size[1], 1) if size else None,
                "ecc": self.get("nvmlDeviceGetEccMode") is not None,
                "pcie_gen_max": self.get("nvmlDeviceGetMaxPcieLinkGeneration"),
                "pcie_lanes_max": self.get("nvmlDeviceGetMaxPcieLinkWidth")}

    def versions(self) -> dict[str, str | None]:
        driver = self.nvml.nvmlSystemGetDriverVersion()
        return {"gpu": driver.decode() if isinstance(driver, bytes) else driver,
                "vbios": self.get("nvmlDeviceGetVbiosVersion")}

    def close(self) -> None:
        self.nvml.nvmlShutdown()
