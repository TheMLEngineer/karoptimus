"""Fetches the engines that KarOptimus names for this system, checks them, and lets each one start once.

    python tools/try_engines.py [--listen]

It writes only into a temporary folder. `--listen` also fetches the model for dictation (0.6 GB) and lets it write down
11 seconds of a speech from 1961, so the whole way from `Get` to the first text has been gone on this system.

Exit 0 only if every engine for this system came whole and started. A system without a build of the makers is named and
isn't an error: there the window shows no `Get`. An engine for the graphics card that misses the card's own library is
named too, because a virtual machine has none.
"""

import argparse
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

SPEECH = ("https://raw.githubusercontent.com/ggml-org/whisper.cpp/v1.8.0/samples/jfk.wav", 352_078,
          "59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e")
WRITER = "whisper-large-v3-turbo-q5_0"
NO_LIBRARY = 0xC0000135             # Windows: a library that the program needs isn't here


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--listen", action="store_true")
    asked = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        os.environ["XDG_CACHE_HOME"] = str(Path(place) / "cache")
        wrong = sum(not works(engine) for engine in ("sd", "whisper"))
        if asked.listen:
            wrong += not listens(Path(place) / "work")
    return min(wrong, 1)


def works(engine: str) -> bool:
    from karoptimus.adapters import here
    from karoptimus.runtimes import manager
    name, build = manager.NAMES[engine], manager.build_for(engine)
    if build is None:
        print(f"{name}: no build of its makers for {here.NAME} on {platform.machine()}, so no Get")
        return True
    if manager.system_version(here.NAME) < build.lowest:
        print(f"{name}: this system is too old for it, so no Get")
        return True
    done = manager.install(engine)
    if done.status != "ok":
        print(f"{name}: {done}")
        return False
    program = manager.program(engine)       # compares every file with its sum
    try:
        ran = subprocess.run([str(program), "--help"], capture_output=True, text=True, errors="replace", timeout=120,
                             shell=False, check=False)
    except OSError as error:
        print(f"{name} {build.release}: it doesn't start: {error}")
        return False
    said = (ran.stdout + ran.stderr).strip()
    if engine == manager.SD and here.NAME == "windows" and ran.returncode % 2 ** 32 == NO_LIBRARY:
        print(f"{name} {build.release}: whole, but this machine has no graphics driver, so it can't start here")
        return True
    print(f"{name} {build.release}: {build.size / 1e6:.0f} MB, exit code {ran.returncode}, {len(said)} letters of help")
    return ran.returncode == 0 and "--threads" in said


def listens(out: Path) -> bool:
    from karoptimus.registry.models import installed_companions
    from karoptimus.runtime import assets as downloader
    from karoptimus.runtimes import manager, session
    model = next(one for one in installed_companions() if one["id"] == WRITER)
    if not manager.openable(model):
        print(f"{model['name']}: no Get on this system")
        return True
    out.mkdir(parents=True)
    speech = downloader.fetch(downloader.Order(*SPEECH), out / "speech.wav")
    done = manager.get(model) if speech.status == "ok" else speech
    if done.status != "ok":
        print(f"{model['name']}: {done}")
        return False
    room = session.workspace(model, out)
    try:
        told = room.listen(speech.path)
        proof = room.proof()
        print(f"{model['name']}: {told.lasts_s:.0f} s of speech in {told.seconds:.0f} s: {told.text}\n  {proof}")
    finally:
        room.close()
    return "ask not what your country can do for you" in told.text and not proof.external_connections


if __name__ == "__main__":
    sys.exit(main())
