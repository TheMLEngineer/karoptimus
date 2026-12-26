"""The parts that differ from system to system, for the one that this program runs on.

`system` knows cores, memory and programs, `storage` opens files past the system's cache and asks the drive for its
health, `network` lists connections, and `logs` reads what the system wrote down about failing hardware. All three
systems offer the same names, so a test never asks where it runs.
"""

import importlib
import sys

SYSTEMS = {"linux": "linux", "win32": "windows", "darwin": "macos"}
NAME = SYSTEMS.get(sys.platform, "linux")
PARTS = ("system", "storage", "network", "events" if NAME == "windows" else "logs")
system, storage, network, logs = (importlib.import_module(f"karoptimus.adapters.{NAME}.{part}") for part in PARTS)


def _sensors():
    return importlib.import_module(f"karoptimus.adapters.{NAME}.sensors")


def sensors():
    return _sensors().Sensors()


def card():
    """The graphics card with its readings, or None."""
    return _sensors().find_card()


def card_source(found):
    return _sensors().card_source(found)


def machine():
    """The whole workbench of this system, for one run."""
    return importlib.import_module(f"karoptimus.adapters.{NAME}.bench").Machine()
