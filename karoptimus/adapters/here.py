"""The parts that differ from system to system, for the one that this program runs on.

`system` knows cores, memory and programs, `storage` opens files past the system's cache and asks the drive for its
health, `network` lists connections, and `logs` reads what the system wrote down about failing hardware. All four
systems offer the same names, so a test never asks where it runs.
"""

import importlib
import os
import sys
from collections.abc import Mapping

SYSTEMS = {"linux": "linux", "win32": "windows", "darwin": "macos", "android": "android"}


def which(platform: str, variables: Mapping[str, str]) -> str:
    """Python calls Android by its name since 3.13. Older ones say Linux, and there Android's own variables tell it."""
    if platform == "linux" and ("ANDROID_ROOT" in variables or "ANDROID_DATA" in variables):
        return "android"
    return SYSTEMS.get(platform, "linux")


NAME = which(sys.platform, os.environ)
PARTS = ("system", "storage", "network", "events" if NAME == "windows" else "logs")
system, storage, network, logs = (importlib.import_module(f"karoptimus.adapters.{NAME}.{part}") for part in PARTS)


def _sensors():
    return importlib.import_module(f"karoptimus.adapters.{NAME}.sensors")


def _bench():
    return importlib.import_module(f"karoptimus.adapters.{NAME}.bench")


def sensors():
    return _sensors().Sensors()


def card():
    """The graphics card with its readings, or None."""
    return _sensors().find_card()


def card_source(found):
    return _sensors().card_source(found)


def engine_kind():
    """The class that loads a language model on this system."""
    return _bench().Machine.engine_kind


def metered() -> bool | None:
    """Does this line cost money by the megabyte? None: nobody can tell. So far only phones are asked."""
    return importlib.import_module("karoptimus.adapters.android.api").metered() if NAME == "android" else None


def machine():
    """The whole workbench of this system, for one run."""
    return _bench().Machine()
