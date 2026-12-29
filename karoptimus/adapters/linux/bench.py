"""The workbench on Linux. Nearly everything is shared. Only the counters of the links are read here."""

from pathlib import Path

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.linux import system
from karoptimus.adapters.linux.sensors import link_errors, link_limits
from karoptimus.adapters.shared.bench import Bench

DEVICES = Path("/sys/bus/pci/devices")


class Linux(Bench):
    name, platform, system = "linux", "linux", system
    errors_from = "the system log and all PCIe counters"
    rated_ram = "the rated speed of the memory can't be read without root"

    def link_errors(self) -> dict[str, int]:
        """Of all PCIe devices together. The drive sits on this bus too."""
        total = {"aer_correctable": 0, "aer_uncorrectable": 0}
        for device in DEVICES.glob("*"):
            for name, count in link_errors(device).items():
                total[name] += count
        return total

    def link_limits(self) -> tuple[int, int]:
        if not self.gpu:
            raise NotChecked("NO_LINK", "no card that tells about its link")
        return link_limits(DEVICES / self.gpu.pci_address())


Machine = Linux
