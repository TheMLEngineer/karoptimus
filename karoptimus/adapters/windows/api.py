"""The doors into Windows: its libraries through ctypes, its performance counters, its registry and its tools."""

import ctypes
import subprocess
from ctypes import wintypes
from functools import cache

ACCESS_DENIED, PENDING = 5, 997
NO_HANDLE = ctypes.c_void_p(-1).value
QUERY_LIMITED = 0x1000          # the few facts about a program that everybody may ask for


@cache
def function(library: str, name: str, result: object, *kinds: object):
    """A function of a system library. The kinds matter: without them a handle would be cut to 32 bits."""
    found = getattr(ctypes.WinDLL(library, use_last_error=True), name)
    found.restype, found.argtypes = result, kinds
    return found


def last_error() -> int:
    return ctypes.get_last_error()


def failed(what: str) -> OSError:
    return OSError(None, f"{what}: {ctypes.FormatError(last_error()).strip()}", None, last_error())


def close(handle: int) -> None:
    function("kernel32", "CloseHandle", wintypes.BOOL, ctypes.c_void_p)(handle)


def open_file(path: str, access: int = 0, how: int = 3, flags: int = 0) -> int:
    """CreateFileW. `how` 3 opens what is there, 1 makes a new one. Others may go on using the file."""
    create = function("kernel32", "CreateFileW", ctypes.c_void_p, wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                      ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
    handle = create(path, access, 7, None, how, flags, None)
    if handle in (None, NO_HANDLE):
        raise failed(path)
    return handle


def control(handle: int, code: int, question: bytes, most: int) -> bytes:
    """DeviceIoControl: asks a drive or a volume."""
    ask = function("kernel32", "DeviceIoControl", wintypes.BOOL, ctypes.c_void_p, wintypes.DWORD, ctypes.c_char_p,
                   wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p)
    answer, size = ctypes.create_string_buffer(most), wintypes.DWORD()
    if not ask(handle, code, question or None, len(question), answer, most, ctypes.byref(size), None):
        raise failed("the drive")
    return answer.raw[:size.value]


def tool(*words: str, timeout: float = 60) -> subprocess.CompletedProcess:
    """One of the tools that come with Windows, without a window of its own."""
    return subprocess.run(words, capture_output=True, timeout=timeout, shell=False, check=False,
                          stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def powershell(script: str) -> str | None:
    """For the few facts that only WMI tells. None if it gives no answer."""
    try:
        answer = tool("powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                      "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ErrorActionPreference='Stop'; " + script)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return answer.stdout.decode("utf-8", "replace").strip() if answer.returncode == 0 else None


def registry(key: str, name: str) -> object:
    """A value below HKEY_LOCAL_MACHINE, or None."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as found:
            return winreg.QueryValueEx(found, name)[0]
    except OSError:
        return None


def subkeys(key: str) -> list[str]:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as found:
            return [winreg.EnumKey(found, place) for place in range(winreg.QueryInfoKey(found)[0])]
    except OSError:
        return []


# ---- Performance counters ----

class _Value(ctypes.Structure):
    _fields_ = [("status", wintypes.DWORD), ("value", ctypes.c_double)]


class _Item(ctypes.Structure):
    _fields_ = [("name", wintypes.LPWSTR), ("told", _Value)]


class Counters:
    """A few counters that are always read together. A name with (*) gives one value for each thing that it counts.

    Counters of speed need two looks. The first look at them gives nothing, and that is no error."""
    AS_NUMBER, MORE_DATA = 0x200, 0x800007D2

    def __init__(self, **paths: str):
        self._query, self._counters = ctypes.c_void_p(), {}
        if self._pdh("PdhOpenQueryW", ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(
                None, None, ctypes.byref(self._query)):
            raise OSError("Windows gives no performance counters")
        add = self._pdh("PdhAddEnglishCounterW", ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p)
        for name, path in paths.items():
            counter = ctypes.c_void_p()
            if add(self._query, path, None, ctypes.byref(counter)) == 0:      # else this Windows doesn't have it
                self._counters[name] = counter

    @staticmethod
    def _pdh(name: str, *kinds: object):
        return function("pdh", name, wintypes.DWORD, *kinds)

    def read(self) -> dict[str, dict[str, float]]:
        """For each counter the names of the things and their values. One that can't be read isn't there."""
        if self._pdh("PdhCollectQueryData", ctypes.c_void_p)(self._query):
            return {}
        ask = self._pdh("PdhGetFormattedCounterArrayW", ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                        ctypes.c_void_p, ctypes.c_void_p)
        found = {}
        for name, counter in self._counters.items():
            size, count = wintypes.DWORD(), wintypes.DWORD()
            if ask(counter, self.AS_NUMBER, ctypes.byref(size), ctypes.byref(count), None) != self.MORE_DATA:
                continue
            room = ctypes.create_string_buffer(size.value)
            if ask(counter, self.AS_NUMBER, ctypes.byref(size), ctypes.byref(count), room) == 0:
                items = ctypes.cast(room, ctypes.POINTER(_Item))
                found[name] = {items[at].name: items[at].told.value for at in range(count.value)
                               if items[at].told.status in (0, 1)}
        return found

    def close(self) -> None:
        self._pdh("PdhCloseQuery", ctypes.c_void_p)(self._query)
