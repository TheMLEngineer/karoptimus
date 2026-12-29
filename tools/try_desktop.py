"""Unpacks a finished app from packaging/build_flet_desktop.py somewhere else, opens it, and lets it show what it does.

    python tools/try_desktop.py out/desktop/karoptimus-linux-x64.tar.gz [--keep answers.json]

It needs a screen. On a Linux machine without one: xvfb-run -a python tools/try_desktop.py ... The window opens, runs
the proof of the detector, a made-up run, a real quick check without network and both replays through its own Python,
loads the AI engine and the way to the graphics card, fetches the engines behind Get and starts them, writes down a
known recording, lets a small model answer one question, and closes. On Linux it is installed with install.sh first and
started from there, and afterwards uninstall.sh has to leave nothing. Exit 0 only if every step did what it should.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from karoptimus.engine import desktop_entry  # noqa: E402

NEVER = (".gguf", ".sqlite3", ".db", ".part")
PROGRAMS = {"linux": "karoptimus", "win32": "karoptimus.exe", "darwin": "*.app/Contents/MacOS/*"}
BESIDE = {"win32": ("vcruntime140.dll", "msvcp140.dll")}        # not every Windows has them
LONGEST_S = 1200
NO_LIBRARY = 0xC0000135             # Windows: a library that the program needs isn't here
# John F. Kennedy in 1961, public domain, 11 seconds. whisper.cpp brings it along for its own tests.
SPEECH = ("https://raw.githubusercontent.com/ggml-org/whisper.cpp/5eaee0cc9024eb9e9a99469199920c8b7f5cb9ec/samples/"
          "jfk.wav", "59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e")


def fetch_speech(file: Path) -> None:
    with urllib.request.urlopen(SPEECH[0], timeout=60) as answer:
        sound = answer.read(1_000_000)
    assert hashlib.sha256(sound).hexdigest() == SPEECH[1], "this isn't the recording that was expected"
    file.write_bytes(sound)


def unpack(archive: Path, folder: Path) -> Path:
    """With the program of the system, as a person would do it."""
    if sys.platform == "darwin":
        command = ["ditto", "-x", "-k", str(archive), str(folder)]
    elif sys.platform == "win32":       # its own tar knows .zip. The one that Git brings doesn't
        command = [str(Path(os.environ["SystemRoot"]) / "System32" / "tar.exe"), "-xf", str(archive), "-C", str(folder)]
    else:
        command = ["tar", "-xzf", str(archive), "-C", str(folder)]
    subprocess.run(command, check=True, timeout=600)
    (top,) = folder.iterdir()
    assert top.name == archive.name.removesuffix(".zip").removesuffix(".tar.gz"), top.name
    return top


def look_into(top: Path) -> None:
    """The license, the libraries that a fresh system lacks, and nothing that never belongs into a release."""
    names = {path.name.lower() for path in top.iterdir()}
    assert {"license.txt", "notice.txt", *BESIDE.get(sys.platform, ())} <= names, names
    strange = [str(path.relative_to(top)) for path in top.rglob("*") if path.name.endswith(NEVER)]
    assert not strange, strange
    if sys.platform.startswith("linux"):
        assert all(os.access(top / name, os.X_OK) for name in ("install.sh", "uninstall.sh"))
        missing = [str(place) for place in desktop_entry.icons(top).values() if not place.is_file()]
        assert not missing, missing


def at_home(home: Path, words: dict[str, str]) -> dict[str, str]:
    """The same surroundings for somebody else, so nothing of the person who runs this is touched."""
    return {name: text for name, text in words.items() if name not in ("XDG_DATA_HOME", "XDG_CONFIG_HOME")} | {
        "HOME": str(home)}


def script(path: Path, home: Path) -> None:
    done = subprocess.run([str(path)], env=at_home(home, dict(os.environ)), stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=600)
    print(done.stdout + done.stderr, flush=True)
    assert done.returncode == 0, f"{path.name} ended with {done.returncode}"


def install(top: Path, home: Path) -> Path:
    """As a person on Linux does it, into a home of its own. Returns the command that the app has now."""
    home.mkdir()
    script(top / "install.sh", home)
    shutil.rmtree(top)                  # "You can delete the unpacked folder now"
    look_at_the_dock(home)
    return home / ".local/bin/karoptimus"


def look_at_the_dock(home: Path) -> None:
    """The entry and every size of the icon, after install.sh and again after the window was open."""
    data, program = home / ".local/share", desktop_entry.installed_place(home) / "karoptimus"
    place = data / f"applications/{desktop_entry.APP_ID}.desktop"
    assert place.read_text(encoding="utf-8") == desktop_entry.entry(program), place.read_text(encoding="utf-8")
    for name, source in desktop_entry.icons(program.parent).items():
        assert (data / "icons/hicolor" / name).read_bytes() == source.read_bytes(), name
    if shutil.which("desktop-file-validate"):
        told = subprocess.run(["desktop-file-validate", str(place)], capture_output=True, text=True, timeout=30)
        assert told.returncode == 0 and not told.stdout, told.stdout


def uninstall(home: Path) -> None:
    look_at_the_dock(home)
    script(desktop_entry.installed_place(home) / "uninstall.sh", home)
    left = [str(path.relative_to(home)) for path in home.rglob("*") if "karoptimus" in path.name]
    assert not left, left


def tell(window: subprocess.Popen) -> None:
    """The window takes too long. What is it doing, and has it started anything?"""
    if sys.platform == "win32":
        return
    listed = subprocess.run(["ps", "-A", "-o", "pid,ppid,stat,time,args"], capture_output=True, text=True, timeout=30)
    print("\n".join(line[:200] for line in listed.stdout.splitlines() if str(window.pid) in line.split()[:2]))
    for thread in Path(f"/proc/{window.pid}/task").glob("*"):
        print(*(" ".join((thread / name).read_text().split()) for name in ("comm", "wchan")))


def ask(program: Path, folder: Path) -> dict:
    """Opens the window and waits until it has written its answers and is gone."""
    answers = folder / "answers.json"
    fetch_speech(answers.with_suffix(".wav"))
    # Nobody else's Python: a build machine names its own one here, and a person's desktop doesn't.
    words = {name: text for name, text in os.environ.items()
             if not name.startswith(("PYTHON", "FLET_")) and name != "LD_LIBRARY_PATH"} | {
        "KAROPTIMUS_PROOF": str(answers), "KAROPTIMUS_STATE": str(folder / "state"),
        "XDG_CACHE_HOME": str(folder / "cache")}
    with open(folder / "said.txt", "w+", encoding="utf-8", errors="replace") as said:
        if sys.platform.startswith("linux"):
            words = at_home(folder / "home", words)
        window = subprocess.Popen([str(program)], cwd=folder, env=words, stdin=subprocess.DEVNULL, stdout=said,
                                  stderr=subprocess.STDOUT)
        try:
            until = time.monotonic() + LONGEST_S
            while not answers.exists() and window.poll() is None and time.monotonic() < until:
                time.sleep(0.5)
            if not answers.exists() and window.poll() is None:
                tell(window)
            code = window.wait(timeout=60) if answers.exists() else window.poll()
        finally:
            if window.poll() is None:
                window.kill()
            said.seek(0)
            print("The window said:", said.read()[-3000:] or "nothing", flush=True)
    assert answers.exists(), f"no answers, the window ended with {code}"
    return json.loads(answers.read_text(encoding="utf-8")) | {"window_ended_with": code}


def main(words: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--keep", type=Path, help="a copy of the answers")
    asked = parser.parse_args(words)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        folder = Path(place).resolve()
        (folder / "app").mkdir()
        top = unpack(asked.archive.resolve(), folder / "app")
        look_into(top)
        (program,) = top.glob(PROGRAMS[sys.platform])
        if sys.platform.startswith("linux"):
            program = install(top, folder / "home")
        found = ask(program, folder)
        if sys.platform.startswith("linux"):
            uninstall(folder / "home")
    print(json.dumps(found, indent=1))
    if asked.keep:
        asked.keep.write_text(json.dumps(found, indent=1), encoding="utf-8")
    assert "error" not in found, found["error"]
    assert found["packaged"] and found["version"] == version, found["version"]
    assert "version" in found["ai_engine"] and "version" in found["graphics"], "the AI engine or the way to the card"
    for name, one in found["studio"].items():       # a virtual machine has no driver for the engine of the card
        no_driver = name == "stable-diffusion.cpp" and one.get("help", 0) % 2 ** 32 == NO_LIBRARY
        assert "error" not in one and (one.get("help", 0) == 0 or no_driver), f"{name}: {one}"
        assert "Failed: " in one["said"] or one["said"].startswith("no build"), f"{name}: {one}"
    assert "Paris" in found["chat"].get("said", ""), found["chat"]
    heard = found["speech"]
    assert "what you can do for your country" in heard.get("said", "") and heard["door"] == "OK", heard
    assert heard["button"] or sys.platform.startswith("linux"), heard       # Linux needs a small program to record
    said = {step["command"].split(" --")[0]: step["said"] for step in found["steps"]}
    assert [step["exit"] for step in found["steps"]] == [0] * len(found["steps"]) and len(said) == 6
    assert said["a timer"].startswith("OFF"), said["a timer"]
    assert "4 of 4 = VERIFIED" in said["verify-detector"]
    assert "IDENTICAL" in said["replay demo.zip"] and "IDENTICAL" in said["replay mine.zip"]
    assert found["window_ended_with"] == 0, found["window_ended_with"]
    print(f"{asked.archive.name} works")
    return 0


if __name__ == "__main__":
    sys.exit(main())
