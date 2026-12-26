"""Optional: builds a desktop program with Flet's own tool, for people who don't want to install Python.

    python packaging/build_flet_desktop.py            shows the command and what is missing
    python packaging/build_flet_desktop.py --build    runs it

The result lies in out/desktop. Nobody publishes it: it isn't signed, so Windows and macOS warn before it starts.
`flet build` makes a Flutter program that carries Python. It uses no PyInstaller. A program can only be built on its
own system, and Flet may download Flutter for that, about 1 GB. No model is ever packed in.
"""

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = {"linux": "linux", "win32": "windows", "darwin": "macos"}


def command(target: str) -> list[str]:
    return [sys.executable, "-m", "flet_cli.cli", "build", target, str(ROOT), "--module-name", "app_flet.main",
            "--output", str(ROOT / "out" / "desktop"), "--yes"]


def missing(target: str) -> list[str]:
    needed = {"linux": ("clang", "cmake", "ninja", "pkg-config"), "windows": ("cmake",), "macos": ("xcodebuild", "pod")}
    lacks = [name for name in needed[target] if not shutil.which(name)]
    return lacks if importlib.util.find_spec("flet_cli") else ["flet-cli (pip install flet-cli)", *lacks]


def main(words: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", action="store_true", help="run the command, not only show it")
    asked = parser.parse_args(words)
    target = TARGETS.get(sys.platform)
    if target is None:
        print(f"No desktop program for {sys.platform}")
        return 1
    lacks, build = missing(target), command(target)
    print("Command:", " ".join(build))
    print("Missing:", ", ".join(lacks) or "nothing")
    if lacks:
        return 1
    return subprocess.run(build, cwd=ROOT).returncode if asked.build else 0


if __name__ == "__main__":
    sys.exit(main())
