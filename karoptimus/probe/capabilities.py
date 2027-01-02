"""What this program may read here, asked before anything is measured. The answers go into the report as they are.

Each answer is a plain word: "yes", "no", or why not. Nothing is guessed, and nobody is asked for more rights.
"""

import os
import shutil
import sys
from pathlib import Path

from karoptimus.probe.drivers import desktop_linux, desktop_win_mac


def readable(path: Path) -> str:
    try:
        with path.open("rb") as file:
            file.read(1)
    except PermissionError:
        return "no (EACCES)"
    except FileNotFoundError:
        return "no (not there)"
    except OSError as error:
        return f"no ({error.strerror or type(error).__name__})"
    return "yes"


def yes(told: object) -> str:
    return "yes" if told else "no"


def is_admin() -> bool:
    if hasattr(os, "geteuid"):
        return os.geteuid() == 0
    import ctypes
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def nvml() -> str:
    try:
        import pynvml
        pynvml.nvmlInit()
    except ImportError:
        return "no (no NVIDIA package)"
    except Exception as error:      # the package has its own errors, and a missing driver is one of them
        return f"no ({type(error).__name__})"
    pynvml.nvmlShutdown()
    return "yes"


def of_android(sdk: int | None, memory: tuple | None, headroom: float | None, thermal: Path) -> dict[str, str]:
    """The caller has asked Java. Here stands what its answers mean."""
    zones = sorted(thermal.glob("thermal_zone*/temp")) if os.access(thermal, os.R_OK) else []
    return {"sdk": str(sdk or "unknown"),
            "memory_info": f"{memory[1] / 1e9:.1f} GB, {memory[0] / 1e9:.1f} GB free" if memory else "no",
            "thermal_files": readable(zones[0]) if zones else "no (EACCES)",
            "thermal_headroom": "yes" if headroom else "no (answers 0.0 or NaN)"}


def of_desktop(root: Path = desktop_linux.SYS) -> dict[str, str]:
    found = {"admin": yes(is_admin()), "nvml": nvml(), "rocm": yes(shutil.which("rocm-smi") or shutil.which("amd-smi"))}
    if sys.platform == "darwin":
        found["metal"] = yes(any(desktop_win_mac.graphics().values()))
    if sys.platform == "win32":
        found["drive_health"] = yes(desktop_win_mac.windows_drives())
    if sys.platform.startswith("linux"):
        found |= {"temperatures": yes(desktop_linux.temperatures_c(root)), "pcie_links": yes(desktop_linux.links(root)),
                  "drive_health": yes(any(desktop_linux.drives(root).values()))}
    return found


def of_server(root: Path = desktop_linux.SYS) -> dict[str, str]:
    """Which of a server's own instruments are here. A BMC is asked by fleet runs only, and only by its address."""
    return {"dcgm": yes(shutil.which("dcgmi")), "edac": yes(desktop_linux.memory_errors(root)),
            "pcie_aer": yes(desktop_linux.link_errors(root)), "infiniband": yes(shutil.which("ibstat"))}
