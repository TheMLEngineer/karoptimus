"""What went wrong, in words that somebody may post in public: no name, no path, no address and no serial number.

Nothing sends it. A person copies it, reads it, and decides.
"""

import importlib.util
import platform
import re
import traceback
from pathlib import Path

from karoptimus import __version__
from karoptimus.adapters.process import packaged
from karoptimus.engine.recorder import REMOVED, Filter

ISSUES = "https://github.com/TheMLEngineer/karoptimus/issues/new"
REPORT_BUG, SHARE_HARDWARE = f"{ISSUES}?template=bug_report.md", f"{ISSUES}?template=hardware_report.md"
REPOSITORY = "https://github.com/TheMLEngineer/karoptimus"
PRIVACY, MAIL = "https://karoptimus.com/privacy.html", "hello@karoptimus.com"
TERMS = "https://karoptimus.com/terms.html"
RELEASE = "https://github.com/TheMLEngineer/karoptimus/releases/download/v{0}/karoptimus-{0}-py3-none-any.whl"
OURS = ("karoptimus",)
MOST_STEPS, MOST_WORDS = 8, 300
_MORE = (re.compile(r"(?s)-----BEGIN [A-Z ]*KEY-----.*?(?:-----END [A-Z ]*KEY-----|\Z)"),
         re.compile(r"\b(?:ssh|ecdsa|sk-ssh|sk-ecdsa)-[\w@.-]+\s+AAAA\S*|\b(?:SHA256|MD5):[\w+/=:]{20,}"),
         re.compile(r"(?i)\b(?:bearer|basic)\s+[\w.~+/=-]{8,}"),
         re.compile(r"(?i)\b[\w-]*(?:password|passwd|passphrase|secret|token|api[_-]?key|authorization)[\"']?\s*[:=]\s*"
                    r"(?:\"[^\"]*\"|'[^']*'|\S+)"),
         re.compile(r"(?i)\b(?:hostname|connect to host)\s+\S+"),
         re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*"),
         re.compile(r"(?i)(?<![\w:])[0-9a-f]{0,4}::[0-9a-f:]*[0-9a-f](?!\w)"),
         re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
         re.compile(r"(?i)(?<![\w:])(?:[0-9a-f]{0,4}:){3,7}[0-9a-f]{0,4}(?![\w:])"),
         re.compile(r"(?i)\b\w+://\S+"), re.compile(r"(?i)\b[0-9a-f]{16,}\b"))


def scrubbed(text: str) -> str:
    """The same rules as for a bundle, and a few more, because the words of an error can hold anything."""
    for pattern in _MORE:
        text = pattern.sub(REMOVED, text)
    return Filter([]).text(text)


def _steps(error: BaseException) -> list[str]:
    """Where in our own code. Other people's code is left out, and so is every folder above ours."""
    found = []
    for step in traceback.extract_tb(error.__traceback__):
        parts = Path(step.filename).parts
        place = max((number for number, part in enumerate(parts) if part in OURS), default=None)
        if place is not None:
            found.append(f"  {'/'.join(parts[place:])}:{step.lineno} {step.name}")
    return found[-MOST_STEPS:]


def details(error: BaseException | str) -> str:
    """The card that a person copies."""
    from karoptimus.adapters import here
    if isinstance(error, BaseException):
        told, steps = f"{type(error).__name__}: {error}", _steps(error)
    else:
        told, steps = error, []
    told = " ".join(told.split())
    # First the whole text is cleaned and then it's cut. The other way round, half a name could be left.
    return "\n".join([
        f"KarOptimus {__version__}{', finished app' if packaged() else ''}",
        f"System: {scrubbed(here.system.name())}, {platform.machine()}, Python {platform.python_version()}",
        f"Error: {scrubbed(told)[:MOST_WORDS]}", *map(scrubbed, steps)])


# ---- What is missing here, and one line that brings it ----

def _is_here(package: str) -> bool:
    """Looked for, not loaded, because loading would take a second."""
    try:
        return importlib.util.find_spec(package) is not None
    except (ImportError, ValueError):
        return False


def engine_is_here() -> bool:
    """llama.cpp comes with the extra "ai"."""
    return _is_here("llama_cpp")


def install_line(system: str | None = None, version: str = __version__) -> str:
    """One line that installs this version once more, with the window and the AI."""
    if system is None:
        from karoptimus.adapters import here
        system = here.NAME
    build = "metal" if system == "macos" else "vulkan"
    return (f"uv tool install --force --index https://abetlen.github.io/llama-cpp-python/whl/{build} "
            f'"karoptimus[{system},gui,ai] @ {RELEASE.format(version)}"')


def _system_of(report: dict) -> str:
    system = report["machine"]["os"].lower()
    return next((kind for word, kind in (("windows", "windows"), ("mac", "macos"), ("android", "android"))
                 if word in system), "linux")


def _waits_for_restart() -> bool:
    from karoptimus.adapters.shared.nvidia import Nvidia
    return Nvidia.waits_for_restart()


def missing_graphics(report: dict, package: bool | None = None) -> tuple[str, str] | None:
    """Words and one line to copy, for a run that has found no graphics card. The tests of the processor, the memory
    and the drive ran anyway. `package`: is the part here that talks to a card?"""
    kind = _system_of(report)
    if report["machine"]["gpus"] or kind == "android":
        return None
    if not (_is_here("wgpu") if package is None else package):
        return "This installation lacks the part that talks to a graphics card. This line adds it.", install_line(kind)
    if kind == "linux" and _waits_for_restart():
        return ("Its driver was updated while the machine was running, so no program reaches the card until the next "
                "start. Save your work, start the machine again, then check again.", "systemctl reboot")
    lines = {"linux": ("If this machine has one, its Vulkan driver is probably missing. On Ubuntu and Debian this "
                       "line shows the drivers that fit. Install one, start the machine again, then check again.",
                       "ubuntu-drivers devices"),
             "windows": ("If this machine has one, its driver is probably missing. This line opens Windows Update. "
                         "Look under Advanced options, Optional updates.", "start ms-settings:windowsupdate"),
             "macos": ("On a Mac the driver is part of the system. This line shows whether an update is waiting.",
                       "softwareupdate --list")}
    return lines[kind]


def fix(error: BaseException) -> str | None:
    """The one line that helps against an error on the command line, if there is one."""
    if type(error).__name__ == "NoEngine" and not engine_is_here():
        return install_line()
    return None


def hints(report: dict) -> list[str]:
    """For the end of a run in a terminal: what was left out because something is missing, and how to get it."""
    told = []
    if found := missing_graphics(report):
        told += [f"No graphics card was found. {found[0]}", f"  {found[1]}"]
    if not engine_is_here() and (not found or found[1] != install_line()):
        told += ["The tests of the AI were left out, because this installation holds no AI engine. This line adds it:",
                 f"  {install_line()}"]
    return told
