"""The doors into macOS: its libraries through ctypes, a few objects of Objective-C, and its tools."""

import ctypes
import subprocess
from functools import cache

FOUNDATION = "/System/Library/Frameworks/Foundation.framework/Foundation"


@cache
def function(library: str, name: str, result: object, *kinds: object):
    """A function of a system library. The kinds matter: without them an address would be cut to 32 bits."""
    found = ctypes.CDLL(library, use_errno=True)[name]      # by index: a new object each time, with kinds of its own
    found.restype, found.argtypes = result, kinds
    return found


def libc(name: str, result: object, *kinds: object):
    return function("/usr/lib/libSystem.B.dylib", name, result, *kinds)


def sysctl(name: str) -> bytes | None:
    ask = libc("sysctlbyname", ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
               ctypes.c_size_t)
    size = ctypes.c_size_t()
    if ask(name.encode(), None, ctypes.byref(size), None, 0) or not size.value:
        return None
    room = ctypes.create_string_buffer(size.value)
    return room.raw[:size.value] if ask(name.encode(), room, ctypes.byref(size), None, 0) == 0 else None


def number(name: str) -> int | None:
    told = sysctl(name)
    return int.from_bytes(told, "little") if told and len(told) in (4, 8) else None


def words(name: str) -> str | None:
    told = sysctl(name)
    return told.split(b"\0")[0].decode("utf-8", "replace") if told else None


def tool(*command: str, timeout: float = 60) -> subprocess.CompletedProcess:
    """One of the tools that come with macOS."""
    return subprocess.run(command, capture_output=True, timeout=timeout, shell=False, check=False,
                          stdin=subprocess.DEVNULL)


def text(*command: str, timeout: float = 60) -> str:
    """What a tool prints, or nothing if it isn't there or refuses."""
    try:
        answer = tool(*command, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return answer.stdout.decode("utf-8", "replace") if answer.returncode == 0 else ""


# ---- Objective-C ----

def send(thing: int, message: str, result: object = ctypes.c_void_p) -> object:
    """Asks an object. An object that isn't there gives no answer, and nobody may ask it: that would be a crash."""
    if not thing:
        return None
    name = function("/usr/lib/libobjc.A.dylib", "sel_registerName", ctypes.c_void_p, ctypes.c_char_p)
    return function("/usr/lib/libobjc.A.dylib", "objc_msgSend", result, ctypes.c_void_p, ctypes.c_void_p)(
        thing, name(message.encode()))


def thing_of(name: str) -> int | None:
    """A class of Foundation."""
    ctypes.CDLL(FOUNDATION)
    return function("/usr/lib/libobjc.A.dylib", "objc_getClass", ctypes.c_void_p, ctypes.c_char_p)(name.encode())


def machine_info(message: str, result: object) -> object:
    """NSProcessInfo: the state of heat and the low power mode."""
    return send(send(thing_of("NSProcessInfo"), "processInfo"), message, result)
