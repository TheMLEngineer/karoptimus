"""The workbench on macOS. Nearly all tests are the shared ones."""

from karoptimus.adapters.macos import system
from karoptimus.adapters.shared.bench import Bench

SHARED = "the graphics chip uses the common memory, and only the share that Metal allows it is tested"


class Mac(Bench):
    name, platform, system = "macos", "macos", system
    own_modules = ("heat",)
    rated_ram = "macOS doesn't tell the rated speed of the memory"
    less = {"COOL-02": "macOS tells its heat in words and not in degrees",
            "COOL-03": "macOS tells that it slows down, but not which brake it was and at how many degrees",
            "CPU-01": "macOS lets nobody choose a core, so a wrong one can't be named",
            "VRAM-01": SHARED, "VRAM-02": SHARED, "VRAM-03": SHARED, "VRAM-04": SHARED, "VRAM-05": SHARED,
            "NIC-04": "macOS shows only the connections of this user's programs",
            "SYS-03": "macOS doesn't publish how it writes about failing hardware, so only known words are found",
            "SYS-04": "macOS doesn't publish how it writes about a hanging card, so only known words are found"}


Machine = Mac
