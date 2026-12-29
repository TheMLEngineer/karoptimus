"""How to start one of our own modules in a process of its own.

Usually that's `python -m module`. A finished app from `flet build` has no `python` beside it: the interpreter sits
inside the app. That app looks at its command line first. If it begins like the helpers of Python's own
`multiprocessing`, the app opens no window and acts as a plain interpreter, with the packages and paths that it hands
down in its environment.
"""

import contextlib
import os
import subprocess
import sys
from collections.abc import Mapping

GONE_WITHIN_S = 10.0
AS_PYTHON = ("from multiprocessing.spawn import is_forking; import runpy, sys; "
             "runpy.run_module(sys.argv.pop(1), run_name='__main__', alter_sys=True)")


def packaged(variables: Mapping[str, str] = os.environ) -> bool:
    """Are we inside a finished app, or in a process that one has started?"""
    return "FLET_DART_BRIDGE_PORT" in variables


def for_others(variables: Mapping[str, str] = os.environ) -> dict[str, str]:
    """The environment for a foreign program. What a finished app tells its own Python would break any other Python, and
    a speech program may be written in it."""
    return {name: text for name, text in variables.items() if not (packaged(variables) and name.startswith("PYTHON"))}


def python(module: str, inside: bool | None = None) -> tuple[str, ...]:
    if packaged() if inside is None else inside:
        return sys.executable, "-P", "-c", AS_PYTHON, module
    return sys.executable, "-m", module


def reap(process: subprocess.Popen, wait_s: float = GONE_WITHIN_S) -> bool:
    """Ends a program if it still runs and collects it. False if even that didn't help: a program that hangs inside a
    driver can't be ended by anybody, and then nobody here waits for it forever."""
    if process.poll() is None:
        with contextlib.suppress(OSError):
            process.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(wait_s)
    if sys.platform == "win32":     # there an exit code stands a moment before the program is really gone
        import _winapi
        return _winapi.WaitForSingleObject(int(process._handle), int(wait_s * 1000)) == 0
    return process.poll() is not None


def children(pid: int | None = None) -> set[int]:
    """All programs that this one started, and theirs."""
    from karoptimus.adapters.here import system
    found, ask = set(), [pid or os.getpid()]
    while ask:
        with contextlib.suppress(OSError):      # it has ended in the meantime
            new = system.children(ask.pop()) - found
            found |= new
            ask += new
    return found
