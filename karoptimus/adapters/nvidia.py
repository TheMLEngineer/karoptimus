"""Readings from an NVIDIA card through NVML. The package is nvidia-ml-py, the module is called pynvml.

A reading that this card doesn't offer ends up in `missing` with its reason. It never raises and is never made up.
"""

BRAKES = {      # NVML's name for the bit, and our name for it
    "nvmlClocksThrottleReasonHwSlowdown": "HW_BRAKE",
    "nvmlClocksThrottleReasonHwPowerBrakeSlowdown": "HW_BRAKE",
    "nvmlClocksThrottleReasonHwThermalSlowdown": "THERMAL",
    "nvmlClocksThrottleReasonSwThermalSlowdown": "THERMAL",
    "nvmlClocksThrottleReasonSwPowerCap": "POWER_CAP",
}


class NoNvidia(RuntimeError):
    """No NVIDIA card, or no driver, or the package isn't installed."""


class Nvidia:
    def __init__(self, index: int = 0):
        try:
            import pynvml
        except ImportError as error:
            raise NoNvidia("nvidia-ml-py isn't installed") from error
        self._nv = pynvml
        try:
            pynvml.nvmlInit()
            self._card = pynvml.nvmlDeviceGetHandleByIndex(index)
        except pynvml.NVMLError as error:
            raise NoNvidia(str(error)) from error

    def _ask(self, function: str, *arguments) -> tuple[object, str | None]:
        """The answer, or None and the reason code."""
        nv = self._nv
        try:
            return getattr(nv, function)(self._card, *arguments), None
        except nv.NVMLError_NoPermission:
            return None, "PRIVILEGE"
        except (nv.NVMLError, AttributeError):
            return None, "NO_SENSOR"    # AttributeError: an older binding doesn't know this question

    def value(self, function: str, *arguments) -> object:
        return self._ask(function, *arguments)[0]

    def text(self, value: object) -> str:
        return value.decode() if isinstance(value, bytes) else str(value)

    def sample(self) -> tuple[dict, dict]:
        """One look at the card: values with their units in the names, and the reason for each missing one."""
        nv = self._nv
        asked = {
            "temp_c": ("nvmlDeviceGetTemperature", nv.NVML_TEMPERATURE_GPU),
            "power_w": ("nvmlDeviceGetPowerUsage",),
            "clock_mhz": ("nvmlDeviceGetClockInfo", nv.NVML_CLOCK_SM),
            "mem_clock_mhz": ("nvmlDeviceGetClockInfo", nv.NVML_CLOCK_MEM),
            "util_pct": ("nvmlDeviceGetUtilizationRates",),
            "mem_used_gb": ("nvmlDeviceGetMemoryInfo",),
            "pcie_gen": ("nvmlDeviceGetCurrPcieLinkGeneration",),
            "pcie_lanes": ("nvmlDeviceGetCurrPcieLinkWidth",),
            "pcie_replays": ("nvmlDeviceGetPcieReplayCounter",),
            "ecc_corrected": ("nvmlDeviceGetTotalEccErrors", nv.NVML_MEMORY_ERROR_TYPE_CORRECTED,
                              nv.NVML_VOLATILE_ECC),
            "ecc_uncorrected": ("nvmlDeviceGetTotalEccErrors", nv.NVML_MEMORY_ERROR_TYPE_UNCORRECTED,
                                nv.NVML_VOLATILE_ECC),
        }
        change = {"power_w": lambda milliwatts: milliwatts / 1000, "util_pct": lambda rates: rates.gpu,
                  "mem_used_gb": lambda info: round(info.used / 1e9, 3)}
        values, missing = {}, {}
        for name, question in asked.items():
            answer, reason = self._ask(*question)
            if reason:
                missing[name] = reason
            else:
                values[name] = change.get(name, lambda plain: plain)(answer)
        brakes, reason = self.brakes()
        if reason:
            missing["throttle"] = reason
        else:
            values["throttle"] = brakes
        return values, missing

    def brakes(self) -> tuple[list[str], str | None]:
        bits, reason = self._ask("nvmlDeviceGetCurrentClocksThrottleReasons")
        if reason:
            return [], reason
        return sorted({name for bit, name in BRAKES.items() if bits & getattr(self._nv, bit)}), None

    def heat_limit_c(self) -> float | None:
        """Where the chip protects itself: the lowest of its hardware limits.

        On an RTX 4090 Laptop, NVML says slowdown 97, shutdown 100 and "GPU max" 105. Taking the last one would let
        the card reach its shutdown before the watchdog moves.
        """
        limits = self.heat_limits()
        known = [limits[name] for name in ("SLOWDOWN", "SHUTDOWN", "GPU_MAX") if limits.get(name)]
        return float(min(known)) if known else None

    def heat_target_c(self) -> float | None:
        """Where the driver begins to slow the card down gently, 87 on an RTX 4090 Laptop. Far below the hardware
        limits, so a gentle brake must be measured from here."""
        limits = self.heat_limits()
        known = [limits[name] for name in ("GPS_CURR", "ACOUSTIC_CURR") if limits.get(name)]
        return float(min(known)) if known else self.heat_limit_c()

    def heat_limits(self) -> dict:
        kinds = [name for name in dir(self._nv) if name.startswith("NVML_TEMPERATURE_THRESHOLD_")
                 and name != "NVML_TEMPERATURE_THRESHOLD_COUNT"]
        return {kind[27:]: self.value("nvmlDeviceGetTemperatureThreshold", getattr(self._nv, kind)) for kind in kinds}

    def programs(self) -> dict[int, float | None]:
        """Process numbers and the graphics memory each one holds, in GB."""
        held: dict[int, float | None] = {}
        for function in ("nvmlDeviceGetComputeRunningProcesses", "nvmlDeviceGetGraphicsRunningProcesses"):
            for process in self.value(function) or []:
                held[process.pid] = None if process.usedGpuMemory is None else round(process.usedGpuMemory / 1e9, 3)
        return held

    def close(self) -> None:
        self._nv.nvmlShutdown()
