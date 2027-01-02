"""A finished app shows that it works. tools/try_desktop.py opens it with KAROPTIMUS_PROOF=<file>.

The window comes up as always. Then it starts the command line in the same way as a real run does, writes what came out
into that file, and closes. A packaged app has no Python beside it, so nobody could ask it these things from outside.
What it shall write down lies beside that file, with the ending .wav.
"""

import importlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path

from karoptimus import __version__
from karoptimus.adapters.process import packaged
from karoptimus.adapters.shared import models
from karoptimus.adapters.shared.microphone import RATE, WIDTH, GoOn, Hear
from karoptimus.engine import scheduler
from karoptimus.karo.worker import new_worker
from karoptimus.runtime import atomic
from karoptimus.runtimes import dictation, manager
from karoptimus.runtimes.worker import Child, EngineWorker
from karoptimus.shells.app.jobs import COMMAND

STEPS = (("verify-detector",), ("demo", "--out", "demo.zip"), ("replay", "demo.zip"),
         ("run", "--level", "l1", "--offline", "--no-program-names", "--bundle", "mine.zip"), ("replay", "mine.zip"))
LONGEST_S = 1200


def engine() -> dict:
    """Does the AI engine load, and could it use a graphics card?"""
    try:
        found = importlib.import_module("llama_cpp")
        return {"version": found.__version__, "for_graphics_cards": bool(found.llama_supports_gpu_offload())}
    except Exception as error:      # also a library of the system that is missing
        return {"error": f"{type(error).__name__}: {error}"[:300]}


def graphics() -> dict:
    """Does the way to the graphics cards open? A virtual machine may have no card at all, and that's no error."""
    try:
        wgpu = importlib.import_module("wgpu")
        return {"version": wgpu.__version__,
                "cards": [card.info["device"] for card in wgpu.gpu.enumerate_adapters_sync()]}
    except Exception as error:
        return {"error": f"{type(error).__name__}: {error}"[:300]}


def studio(folder: Path) -> dict:
    """The engines behind `Get`: fetched, compared with their sums, asked for their help, and then started by a worker
    of this very app. Its model is an empty file, so the right end is a sentence for people about that."""
    told, empty = {}, folder / "empty.bin"
    empty.touch()
    for engine in (manager.SD, manager.WHISPER):
        name = manager.NAMES[engine]
        if manager.build_for(engine) is None:
            told[name] = {"said": "no build for this system"}
            continue
        done = manager.install(engine)
        if done.status != "ok":
            told[name] = {"error": f"{done.status}: {done.detail}"}
            continue
        child = Child([str(manager.program(engine)), "--help"])
        told[name] = {"help": child.wait(lambda _: None, lambda: None, 60)}
        worker = EngineWorker()
        try:
            worker.load(engine)
            if engine == manager.SD:
                worker.draw(lambda _: None, family="sdxl", files=[str(empty)], prompt="a tree", shape="Square 1:1",
                            out=str(folder / "tree.png"), seed=1)
            else:
                worker.listen(lambda _: None, model=str(empty), recording=str(folder / "a.wav"),
                              out=str(folder / "a"), threads=1)
            told[name]["error"] = "it made something out of nothing"
        except Exception as error:
            told[name]["said"] = f"{type(error).__name__}: {error}"[:300]
        finally:
            worker.kill()
    return told


def chat() -> dict:
    """The smallest model there is, 0.5 GB, answers in a worker of this very app, with the door closed and the watchdog
    awake. So a lock that shuts out too much on one system can't hide."""
    try:
        model, worker = models.fetch(), new_worker()
        try:
            about = worker.load(model, 512)
            told = worker.chat([{"role": "user", "content": "What is the capital of France?"}], 24, lambda _: None)
            return {"said": told["text"], "layers_on_card": about["layers_on_card"]}
        finally:
            worker.kill()
    except Exception as error:
        return {"error": f"{type(error).__name__}: {error}"[:500]}


def recorded(file: Path) -> bytes:
    """What a microphone would have delivered while somebody said this."""
    with wave.open(str(file)) as opened:
        if (opened.getframerate(), opened.getsampwidth(), opened.getnchannels()) != (RATE, WIDTH, 1):
            raise ValueError("the recording has another form than a microphone gives")
        return opened.readframes(opened.getnframes())


def speech(file: Path) -> dict:
    """The engine and the model behind the microphone, fetched and used as by the button, in a worker of this very app.
    Only the sound comes out of a file, because a machine that tests an app has nobody who speaks."""
    try:
        entry, sound, spoken = dictation.ENTRIES[dictation.BASE], recorded(file), threading.Event()
        if (done := manager.get(entry)).status != "ok":
            return {"error": f"{done.status}: {done.detail}"}

        def record(hear: Hear, go_on: GoOn) -> None:
            hear(sound)
            spoken.set()
        one = dictation.Recording(entry, record=record)
        one.begin()
        spoken.wait(60)
        return {"said": one.finish(), "door": one.proof().status, "button": dictation.possible(),
                "chosen": dictation.chosen_here()}
    except Exception as error:
        return {"error": f"{type(error).__name__}: {error}"[:500]}


def background(folder: Path) -> dict:
    """What a timer would start, without a word from this window: only what the timer itself hands down. Everything is
    off here, so the right answer is OFF."""
    words, more = scheduler.command("pulse"), scheduler.handed_down()
    if more and sys.platform == "win32":        # a finished app starts there through a small file
        timers = scheduler.TaskScheduler(folder)
        for path, content in timers.files("pulse", "startup").items():
            atomic.write(path, content)
        words, more = ["cmd.exe", "/d", "/c", str(folder / f"{scheduler.NAME}-pulse.cmd")], {}
    clean = {name: text for name, text in os.environ.items() if not name.startswith(("PYTHON", "FLET_"))}
    done = subprocess.run(words, cwd=folder, env=clean | more, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120, shell=False)
    return {"command": "a timer", "exit": done.returncode, "said": (done.stdout + done.stderr)[-3000:]}


def answers(recording: Path) -> dict:
    steps = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for step in STEPS:
            done = subprocess.run([*COMMAND, *step], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=LONGEST_S, shell=False)
            steps.append({"command": " ".join(step), "exit": done.returncode,
                          "said": (done.stdout + done.stderr)[-3000:]})
        steps.append(background(Path(folder)))
        engines, heard = studio(Path(folder)), speech(recording)
    return {"version": __version__, "packaged": packaged(), "ai_engine": engine(), "graphics": graphics(),
            "studio": engines, "speech": heard, "chat": chat(), "steps": steps}


def write(file: Path) -> None:
    try:
        found = answers(file.with_suffix(".wav"))
    except Exception as error:
        found = {"error": f"{type(error).__name__}: {error}"}
    atomic.write(file, json.dumps(found, indent=1))      # whoever waits for it never reads half of it
