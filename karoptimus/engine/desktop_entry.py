"""The K in the dock and in the app grid of a Linux desktop.

Wayland shows a program under its icon only if two things lie in the person's own folders: an entry with the name of
the app, and the icon itself. The finished app puts them there at each start of its window, so they always point at the
place where the app lies now. packaging/linux/install.sh writes the very same entry. Nothing here needs root, and
nothing here can keep the window from opening.
"""

import contextlib
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from karoptimus.adapters.process import packaged
from karoptimus.runtime import atomic

APP_ID = "com.karoptimus.app"
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
MARK = "X-KarOptimus-Entry=true"        # this one is ours, so we may replace it and uninstall.sh may delete it
PNG, SVG = b"\x89PNG\r\n\x1a\n", b"<svg"
COMMENT = "Test your machine. Before you trust its AI."
REFRESH_S = 15


def data_home(variables: Mapping[str, str] = os.environ) -> Path:
    told = variables.get("XDG_DATA_HOME", "")
    return Path(told) if told.startswith("/") else Path.home() / ".local/share"


def installed_place(home: Path | None = None) -> Path:
    """Where packaging/linux/install.sh puts the app."""
    return (home or Path.home()) / ".local/opt/karoptimus"


def wanted(variables: Mapping[str, str] = os.environ, system: str = sys.platform) -> bool:
    """Only for the window of the finished app on a Linux desktop. Not in a test, not without a screen, and not inside
    a package that brings an entry of its own."""
    screen = variables.get("WAYLAND_DISPLAY") or variables.get("DISPLAY")
    return (system.startswith("linux") and packaged(variables) and bool(screen)
            and not any(name in variables for name in ("PYTEST_CURRENT_TEST", "FLATPAK_ID", "SNAP", "APPIMAGE")))


def entry(program: Path) -> str:
    """The desktop entry of a program at this place."""
    path = str(program)
    if not program.is_absolute() or any(letter in path for letter in "%\n\r\t"):
        raise ValueError(f"this path can't stand in a desktop entry: {path!r}")
    plain = path.replace("\\", "\\\\")          # every value of such a file reads \\ as one \
    quoted = path
    for letter in '\\"`$':                      # and inside the quotes of Exec four letters need one more
        quoted = quoted.replace(letter, "\\" + letter)
    quoted = quoted.replace("\\", "\\\\")
    return (f"[Desktop Entry]\nType=Application\nName=KarOptimus\nComment={COMMENT}\nExec=\"{quoted}\" %U\n"
            f"TryExec={plain}\nIcon={APP_ID}\nTerminal=false\nCategories=Utility;\n"
            f"StartupWMClass={APP_ID}\n{MARK}\n")


def program_of(written: str) -> Path | None:
    """The program that an entry of ours starts. None: it isn't ours."""
    lines = written.splitlines()
    told = next((line.removeprefix("TryExec=") for line in lines if line.startswith("TryExec=")), "")
    return Path(told.replace("\\\\", "\\")) if told and MARK in lines else None


def icons(bundle: Path) -> dict[str, Path]:
    """Every size of the sculpted K inside the finished app, by its place in an icon theme."""
    beside = {f"{size}x{size}/apps/{APP_ID}.png": bundle / f"share/icons/hicolor/{size}x{size}/apps/{APP_ID}.png"
              for size in SIZES}
    return beside | {f"scalable/apps/{APP_ID}.svg": bundle / f"share/icons/hicolor/scalable/apps/{APP_ID}.svg"}


def register(program: Path | None = None, data: Path | None = None, home: Path | None = None) -> list[Path]:
    """Puts the icons and the entry where the desktop looks for them. Returns what is new, and nothing if everything
    was right already."""
    program, data = program or Path(sys.executable), data or data_home()
    place = data / "applications" / f"{APP_ID}.desktop"
    text, new = entry(program), []
    theme = data / "icons/hicolor"
    for name, source in icons(program.parent).items():
        content = source.read_bytes()
        if not content.startswith(SVG if source.suffix == ".svg" else PNG):
            raise ValueError(f"{source.name} in {source.parent.parent.name} is no picture")
        if _differs(theme / name, content):
            new.append(_replace(theme / name, content))
    if place.is_symlink():                      # somebody keeps it elsewhere on purpose
        pass
    elif _differs(place, text.encode()) and not _belongs_to_installed(place, program, home):
        new.append(_replace(place, text.encode()))
    if new:
        refresh(data)
    return new


def show_our_sign() -> None:
    """For each start of the window. Without it a Linux desktop shows a program that was only unpacked under a sign that
    isn't ours. The window works all the same, so an error is told and stops nothing."""
    if wanted():
        try:
            register()
        except (OSError, ValueError) as error:
            print(f"karoptimus: the dock may show another icon: {error}", file=sys.stderr, flush=True)


def _replace(path: Path, content: bytes) -> Path:
    if path.is_symlink():       # an icon of an older version that pointed elsewhere. The file behind it isn't ours
        path.unlink()
    return atomic.write(path, content)


def _differs(path: Path, content: bytes) -> bool:
    try:
        return path.read_bytes() != content
    except OSError:
        return True


def _belongs_to_installed(place: Path, program: Path, home: Path | None) -> bool:
    """A copy that somebody only tries out doesn't take the dock away from the installed one."""
    installed = installed_place(home) / "karoptimus"
    try:
        return program != installed and program_of(place.read_text(encoding="utf-8", errors="replace")) == installed \
            and os.access(installed, os.X_OK)
    except OSError:
        return False


def refresh(data: Path) -> None:
    """Tells the desktop to look again. Both programs are only a help: without them it notices a little later."""
    theme = data / "icons/hicolor"
    with contextlib.suppress(OSError):
        os.utime(theme)                         # a cache that is older than its folder doesn't count any more
    commands = [["update-desktop-database", "-q", str(data / "applications")]]
    if (theme / "icon-theme.cache").exists():   # a first cache would hide what other programs put there later
        commands.append(["gtk-update-icon-cache", "-q", "-f", "-t", str(theme)])
    for command in commands:
        if found := shutil.which(command[0]):
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                subprocess.run([found, *command[1:]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=REFRESH_S, shell=False, check=False)
