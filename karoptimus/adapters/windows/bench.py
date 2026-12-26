"""The workbench on Windows. The tests are the shared ones."""

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.shared.bench import Bench
from karoptimus.adapters.windows import events, system


class Windows(Bench):
    name, platform, system = "windows", "windows", system
    errors_from = "the system log, with its messages about PCIe links"
    rated_ram = "the firmware doesn't tell the speed of the memory"
    less = {"COOL-02": "Windows doesn't tell the heat of the processor without an administrator",
            "COOL-03": "Windows doesn't tell the brakes of the processor. Test CPU-04 judges them by its true clock"}

    def link_errors(self) -> dict[str, int]:
        """Windows writes them into its log. Only those since the start of this run count."""
        return events.link_errors(self.started_epoch) if self.run else super().link_errors()

    def link_limits(self) -> tuple[int, int]:
        """The driver has asked both ends."""
        limits = [self.gpu and getattr(self.gpu, "get", lambda _: None)(f"nvmlDeviceGetMaxPcieLink{name}")
                  for name in ("Width", "Generation")]
        if not all(limits):
            raise NotChecked("NO_SENSOR", "the card doesn't tell what its link can do")
        return limits[0], limits[1]


Machine = Windows
