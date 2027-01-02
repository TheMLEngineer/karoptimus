"""The parts that differ from system to system, for the one that this program runs on.

`system` knows cores, memory and programs, `storage` opens files past the system's cache and asks the drive for its
health, `network` lists connections, and `logs` reads what the system wrote down about failing hardware. All four
systems offer the same names, so a test never asks where it runs.
"""

import importlib
import os
import sys
from collections.abc import Mapping
from functools import cache

from karoptimus.registry import help
from karoptimus.runtime.metered import is_metered

SYSTEMS = {"linux": "linux", "win32": "windows", "darwin": "macos", "android": "android"}


def which(platform: str, variables: Mapping[str, str]) -> str:
    """Python calls Android by its name since 3.13. Older ones say Linux, and there Android's own variables tell it."""
    if platform == "linux" and ("ANDROID_ROOT" in variables or "ANDROID_DATA" in variables):
        return "android"
    return SYSTEMS.get(platform, "linux")


NAME = which(sys.platform, os.environ)
PARTS = ("system", "storage", "network", "events" if NAME == "windows" else "logs")
system, storage, network, logs = (importlib.import_module(f"karoptimus.adapters.{NAME}.{part}") for part in PARTS)


@cache
def form_factor() -> str:
    """phone, tablet, laptop or desktop. It doesn't change while the program runs."""
    return system.form_factor()


def device_noun(kind: str | None = None) -> str:
    """What people call this device, or one of the given kind."""
    return help.device_noun(kind or form_factor())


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


def microphone():
    """The way to a microphone: `there()` and `record(hear, go_on)`, see adapters/shared/microphone.py."""
    return importlib.import_module(f"karoptimus.adapters.{NAME}.microphone")


def speaker():
    """The way to a loudspeaker: `there()` and `play(pieces, rate, go_on)`, see adapters/shared/speaker.py."""
    return importlib.import_module(f"karoptimus.adapters.{NAME}.speaker")


def share_sheet():
    """`share(name, data, title)`: puts a file into the downloads and asks the person which app may have it. Phones."""
    return importlib.import_module(f"karoptimus.adapters.{NAME}.share").share


def own_voice():
    """The voice that this system brings along: `say(text, language, go_on)` and `close()`."""
    if NAME == "android":
        return speaker().Own()
    from karoptimus.karo.tts import Program
    return Program()


def engine_kind():
    """The class that loads a language model on this system."""
    return _bench().Machine.engine_kind


def metered() -> bool | None:
    """Does this line cost money by the megabyte? None: the system doesn't tell."""
    return is_metered(importlib.import_module("karoptimus.adapters.android.api").metered if NAME == "android" else None)


def heavy_write_gb() -> float | None:
    """What SSD-06 may write on this drive as it stands now, for the question before it. None: it never runs here."""
    from karoptimus.registry.load import installed
    from karoptimus.runtime import room
    test = next(test for test in installed()["tests"] if test["id"] == "SSD-06")
    if not test["platforms"][NAME].startswith("RUN"):
        return None
    return room.heavy_write_gb(test["method_params"], sensors().room().drive_free_gb)


def machine():
    """The whole workbench of this system, for one run."""
    return _bench().Machine()
