"""Builds the finished app for this system with Flet's own tool, and packs it into one archive.

    python packaging/build_flet_desktop.py            shows the command and what is missing
    python packaging/build_flet_desktop.py --build    runs it

The archive lies in out/desktop: karoptimus-linux-x64.tar.gz, karoptimus-windows-x64.zip or karoptimus-macos-arm64.zip.
release.yml makes the ones of a release with this file. They aren't signed, so Windows and macOS warn before the first
start. `flet build` makes a Flutter program that carries Python. It uses no PyInstaller. A program can only be built on
its own system, and Flet downloads Flutter for that, about 1 GB. No model is ever packed in.
"""

import argparse
import filecmp
import importlib.util
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out" / "desktop"
TARGETS = {"linux": "linux", "win32": "windows", "darwin": "macos"}
ARCHIVES = {"linux": "karoptimus-linux-x64.tar.gz", "windows": "karoptimus-windows-x64.zip",
            "macos": "karoptimus-macos-arm64.zip"}
PYTHON = "3.13"         # the one inside the app
SPARE = ("bin", "include", "lib", "lib64")      # commands and headers, and second copies of the AI engine's libraries
ENGINE = "https://abetlen.github.io/llama-cpp-python/whl/"


def command(target: str) -> list[str]:
    plain = ["--no-rich-output"] if target == "windows" else []     # its console can't draw the frames
    return [sys.executable, "-m", "flet_cli.cli", "build", target, str(ROOT), "--no-cdn", *plain, "--yes", "--verbose",
            "--python-version", PYTHON, "--output", str(OUT / target)]


def environment(target: str) -> dict[str, str]:
    """The AI engine comes ready-made from the place that docs/INSTALL.md names, and never as source code."""
    return os.environ | {"PIP_EXTRA_INDEX_URL": ENGINE + ("metal" if target == "macos" else "vulkan"),
                         "PIP_ONLY_BINARY": ":all:", "PYTHONUTF8": "1"}


def missing(target: str) -> list[str]:
    needed = {"linux": ("clang", "cmake", "ninja", "pkg-config"), "windows": ("cmake",), "macos": ("xcodebuild", "pod")}
    lacks = [name for name in needed[target] if not shutil.which(name)]
    return lacks if importlib.util.find_spec("flet_cli") else ['flet-cli (pip install "flet[cli]==1.2.0")', *lacks]


def pack(target: str, built: Path, out: Path) -> Path:
    """One folder with the app, the license and the notices of all the software inside."""
    archive = out / ARCHIVES[target]
    folder = out / archive.name.removesuffix(".zip").removesuffix(".tar.gz")
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree(built, folder, symlinks=True)
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(ROOT / name, folder / f"{name}.txt")
    archive.unlink(missing_ok=True)
    if target != "macos":       # there the .app is sealed already
        for name in SPARE:
            shutil.rmtree(folder / "site-packages" / name, ignore_errors=True)
    if target == "linux":
        link_twins(folder)
        for script in ("install.sh", "uninstall.sh"):
            shutil.copyfile(ROOT / "packaging/linux" / script, folder / script)
            (folder / script).chmod(0o755)
        drawn = folder / "share/icons/hicolor/scalable/apps/com.karoptimus.app.svg"
        drawn.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "assets/k_mark.svg", drawn)
    if target == "macos":       # keeps the links and the seal inside the .app, which zipfile would lose
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(folder), str(archive)], check=True)
    elif target == "linux":
        with tarfile.open(archive, "w:gz") as packed:
            packed.add(folder, folder.name, filter=_nobody)
    else:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as packed:
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    packed.write(path, path.relative_to(out).as_posix())
    return archive


def link_twins(folder: Path) -> None:
    """A wheel can't hold links, so libx.so, libx.so.1 and libx.so.1.0.0 of the AI engine are three whole files."""
    for longest in sorted(folder.rglob("*.so.*"), key=lambda path: -len(path.name)):
        if longest.is_symlink():
            continue
        for twin in longest.parent.glob(longest.name.split(".so")[0] + ".so*"):
            if len(twin.name) < len(longest.name) and not twin.is_symlink() and longest.name.startswith(twin.name) and \
                    filecmp.cmp(twin, longest, shallow=False):
                twin.unlink()
                twin.symlink_to(longest.name)


def _nobody(entry: tarfile.TarInfo) -> tarfile.TarInfo:
    """Whose machine built it is nobody's business."""
    entry.uid = entry.gid = 0
    entry.uname = entry.gname = ""
    return entry


def main(words: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", action="store_true", help="run the command, not only show it")
    asked = parser.parse_args(words)
    target = TARGETS.get(sys.platform)
    if target is None:
        print(f"No finished app for {sys.platform}")
        return 1
    lacks, build = missing(target), command(target)
    print("Command:", " ".join(build))
    print("Missing:", ", ".join(lacks) or "nothing", flush=True)
    if lacks:
        return 1
    if not asked.build:
        return 0
    if code := subprocess.run(build, cwd=ROOT, env=environment(target)).returncode:
        return code
    archive = pack(target, OUT / target, OUT)
    print(f"{archive.relative_to(ROOT).as_posix()}: {archive.stat().st_size / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
