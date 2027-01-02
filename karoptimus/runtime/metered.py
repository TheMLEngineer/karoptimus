"""Does this line cost money by the megabyte? Each system is asked in its own way, and nothing is sent for it.

None means that the system doesn't tell. A guess of the system counts as a yes, because asking once too often is
better than a bill.
"""

import ctypes
import subprocess
import sys
import threading
from collections.abc import Callable

SECONDS = 5
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NETWORK_MANAGER = ("busctl", "--system", "get-property", "org.freedesktop.NetworkManager",
                   "/org/freedesktop/NetworkManager", "org.freedesktop.NetworkManager", "Metered")
WINRT = ("powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "[Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,"
         "ContentType=WindowsRuntime]::GetInternetConnectionProfile().GetConnectionCost().NetworkCostType")


def _run(command: tuple[str, ...]) -> str:
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=SECONDS, check=True, creationflags=HIDDEN).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def linux(run: Callable[[tuple[str, ...]], str] = _run) -> bool | None:
    """NMMetered: 1 yes, 2 no, 3 probably yes, 4 probably no, 0 unknown."""
    return {"u 1": True, "u 2": False, "u 3": True, "u 4": False}.get(run(NETWORK_MANAGER))


def windows(run: Callable[[tuple[str, ...]], str] = _run) -> bool | None:
    """NetworkCostType: a plan with a limit is Fixed, one that is paid by use is Variable."""
    return {"Unrestricted": False, "Fixed": True, "Variable": True}.get(run(WINRT))


class _Block(ctypes.Structure):
    """What a function of C looks like for Apple's libraries: a small object with the function in it."""
    _fields_ = [("isa", ctypes.c_void_p), ("flags", ctypes.c_int), ("reserved", ctypes.c_int),
                ("invoke", ctypes.c_void_p), ("descriptor", ctypes.c_void_p)]


class _Descriptor(ctypes.Structure):
    _fields_ = [("reserved", ctypes.c_ulong), ("size", ctypes.c_ulong)]


_GLOBAL_BLOCK = 1 << 28
_kept: list = []            # the system may still call a block a moment after it was told to stop


def macos() -> bool | None:
    """NWPathMonitor tells its first answer at once. A hotspot is expensive, and Low Data Mode is constrained."""
    try:
        system = ctypes.CDLL("/usr/lib/libSystem.dylib")
        network = ctypes.CDLL("/System/Library/Frameworks/Network.framework/Network")
        kind = ctypes.c_void_p.in_dll(system, "_NSConcreteGlobalBlock")
        network.nw_path_monitor_create.restype = ctypes.c_void_p
        system.dispatch_queue_create.restype = ctypes.c_void_p
    except (OSError, ValueError, AttributeError):
        return None
    for name in ("nw_path_is_expensive", "nw_path_is_constrained"):
        getattr(network, name).restype, getattr(network, name).argtypes = ctypes.c_bool, [ctypes.c_void_p]
    told, answer = threading.Event(), []

    def look(_block: int, path: int) -> None:
        if not answer:
            answer.append(network.nw_path_get_status(ctypes.c_void_p(path)) == 1 and (
                network.nw_path_is_expensive(path) or network.nw_path_is_constrained(path)))
        told.set()
    call = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(look)
    about = _Descriptor(0, ctypes.sizeof(_Block))
    block = _Block(ctypes.addressof(kind), _GLOBAL_BLOCK, 0, ctypes.cast(call, ctypes.c_void_p).value,
                   ctypes.addressof(about))
    _kept[:] = [*_kept[-8:], (call, about, block)]
    monitor = ctypes.c_void_p(network.nw_path_monitor_create())
    line = ctypes.c_void_p(system.dispatch_queue_create(b"karoptimus.metered", None))
    network.nw_path_monitor_set_queue(monitor, line)
    network.nw_path_monitor_set_update_handler(monitor, ctypes.byref(block))
    network.nw_path_monitor_start(monitor)
    told.wait(SECONDS)
    network.nw_path_monitor_cancel(monitor)
    return bool(answer[0]) if answer else None


def is_metered(android: Callable[[], bool | None] | None = None, system: str = sys.platform) -> bool | None:
    """`android`: the question to the ConnectivityManager. Only the app itself can ask Java."""
    if android:
        return android()
    return {"linux": linux, "win32": windows, "darwin": macos}.get(system, lambda: None)()
