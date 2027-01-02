"""Installs the built wheel into a fresh environment and uses it there, far away from this folder.

    python tools/try_install.py out/dist [--extra linux] [--without-window]

First the core alone: the proof of the detector, a made-up run and its replay, and no Flet anywhere. Then with the
window, whose `karoptimus-gui --help` must answer without a screen. Exit 0 only if every step did what it should.
"""

import argparse
import os
import subprocess
import sys
import tempfile
import tomllib
import venv
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PARTS = ("karoptimus/", "karoptimus/shells/app/", "karoptimus/specs/")
NEVER = (".gguf", ".zip", ".sqlite3", ".db", ".part", ".pyc")
WITHOUT_THE_WINDOW = """
import sys
import karoptimus.shells.cli, karoptimus.adapters.here
loaded = {"flet", "karoptimus.shells.app"} & set(sys.modules)
assert not loaded, loaded
assert ROOT not in karoptimus.__file__, karoptimus.__file__
print(karoptimus.__version__)
""".replace("ROOT", repr(str(ROOT)))


def look_into(wheel: Path) -> None:
    """The core, the window, the specs, the licence, nothing else, and nothing that never belongs into a package."""
    names = zipfile.ZipFile(wheel).namelist()
    for part in PARTS:
        assert any(name.startswith(part) for name in names), f"{part} is missing"
    strange = [name for name in names if not name.startswith(PARTS) and ".dist-info/" not in name]
    strange += [name for name in names if name.endswith(NEVER)]
    assert not strange, strange
    assert {"LICENSE", "NOTICE"} <= {name.rsplit("/", 1)[-1] for name in names if "/licenses/" in name}


class Place:
    def __init__(self, folder: Path):
        self.folder = folder
        venv.create(folder / "env", with_pip=True)
        self.programs = folder / "env" / ("Scripts" if os.name == "nt" else "bin")
        # its own home, and no way back to the files of this folder
        self.words = {name: text for name, text in os.environ.items() if name != "PYTHONPATH"} | {
            "KAROPTIMUS_STATE": str(folder / "state"), "PYTHONIOENCODING": "utf-8"}

    def run(self, *command: str, code: int = 0) -> str:
        print("$", " ".join(command), flush=True)
        program = str(self.programs / command[0]) + (".exe" if os.name == "nt" else "")
        done = subprocess.run([program, *command[1:]], cwd=self.folder, env=self.words, capture_output=True,
                              text=True, encoding="utf-8", timeout=900)
        assert done.returncode == code, f"exit {done.returncode}, not {code}\n{done.stdout}\n{done.stderr}"
        return done.stdout + done.stderr


def main(words: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dist", type=Path, help="the folder with the wheel")
    parser.add_argument("--extra", default="linux", help="the extra of this system")
    parser.add_argument("--without-window", action="store_true", help="skip the step that installs Flet")
    asked = parser.parse_args(words)
    (wheel,) = asked.dist.glob("*.whl")
    (source,) = asked.dist.glob("*.tar.gz")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    assert wheel.name == f"karoptimus-{version}-py3-none-any.whl" and source.name == f"karoptimus-{version}.tar.gz"
    look_into(wheel)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        place = Place(Path(folder))
        place.run("python", "-m", "pip", "install", "-q", str(wheel.resolve()))
        assert place.run("python", "-c", WITHOUT_THE_WINDOW).strip() == version
        assert "4 of 4 = VERIFIED" in place.run("karoptimus", "verify-detector")
        place.run("karoptimus", "demo", "--out", "demo.zip")
        assert "IDENTICAL" in place.run("karoptimus", "replay", "demo.zip")
        assert "karoptimus[gui]" in place.run("karoptimus-gui", "--help", code=1)       # it says what is missing
        if not asked.without_window:
            place.run("python", "-m", "pip", "install", "-q", f"{wheel.resolve()}[{asked.extra},gui]")
            assert "Opens the window" in place.run("karoptimus-gui", "--help")
            assert version in place.run("karoptimus-gui", "--version")
            assert "4 of 4 = VERIFIED" in place.run("karoptimus", "verify-detector")
    print(f"{wheel.name} works in a fresh environment")
    return 0


if __name__ == "__main__":
    sys.exit(main())
