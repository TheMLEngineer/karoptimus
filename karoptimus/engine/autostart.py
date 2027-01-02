"""Pulse after every start, only if the person asks for it. Everything stays in the person's own folders.

Two files, because not every desktop starts the services of systemd for a user, and not every machine has a desktop.
If both begin, the second one sees that this start has its Pulse already and ends at once.
"""

import os
import sys
from pathlib import Path

from karoptimus.runtime.atomic import write

NAME = "karoptimus-pulse"
MARK = "written by karoptimus pulse install-autostart"
DELAY_S = 60            # first the desktop, then Pulse
SERVICE = """# {mark}
[Unit]
Description=KarOptimus Pulse: 30 seconds after a start, is this machine as good as before?

[Service]
Type=oneshot
ExecStartPre=/bin/sleep {delay}
ExecStart={command}
SuccessExitStatus=0 1
TimeoutStartSec=180
NoNewPrivileges=yes

[Install]
WantedBy=default.target
"""
DESKTOP = """[Desktop Entry]
# {mark}
Type=Application
Name=KarOptimus Pulse
Comment=30 seconds after a start, is this machine as good as before?
Exec={command}
X-GNOME-Autostart-Delay={delay}
NoDisplay=true
Terminal=false
"""


def folder() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def _quoted(word: str) -> str:
    """For both kinds of files: in double quotes, and no character that either of them would read as its own."""
    if any(letter in word for letter in '"\\$`%\n'):
        raise ValueError(f"this path can't stand in an autostart file: {word!r}")
    return f'"{word}"'


def files(config: Path, offline: bool = False) -> dict[Path, str]:
    command = f"{_quoted(sys.executable)} -m karoptimus.shells.cli pulse --once-per-start"
    command += " --offline" if offline else ""
    told = {"mark": MARK, "delay": DELAY_S, "command": command}
    return {config / f"systemd/user/{NAME}.service": SERVICE.format(**told),
            config / f"autostart/{NAME}.desktop": DESKTOP.format(**told)}


def _link(config: Path) -> Path:
    return config / f"systemd/user/default.target.wants/{NAME}.service"


def _foreign(path: Path) -> bool:
    return path.exists() and MARK not in path.read_text(encoding="utf-8", errors="replace")


def install(config: Path | None = None, offline: bool = False) -> list[Path]:
    """Writes both files and switches the service on, which is one link. Nothing is started now."""
    if not sys.platform.startswith("linux"):
        raise NotImplementedError("the autostart works on Linux only so far")
    config = config or folder()
    written = files(config, offline)
    if strange := [path for path in written if _foreign(path)]:
        raise FileExistsError(f"{strange[0].name} exists already and isn't from KarOptimus")
    for path, content in written.items():
        write(path, content)
    link = _link(config)
    link.parent.mkdir(parents=True, exist_ok=True)
    if not link.is_symlink():
        link.symlink_to(f"../{NAME}.service")
    return [*written, link]


def uninstall(config: Path | None = None) -> list[Path]:
    """Takes away what `install` wrote, and nothing else."""
    config = config or folder()
    gone, link = [], _link(config)
    if link.is_symlink() and os.readlink(link) == f"../{NAME}.service":
        link.unlink()
        gone.append(link)
    for path in files(config):
        if path.exists() and not _foreign(path):
            path.unlink()
            gone.append(path)
    return gone
