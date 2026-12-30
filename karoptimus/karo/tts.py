"""Speech, if a program for it is installed. None comes with KarOptimus and none is imported: some of them have
licences that don't fit into this package. They run as programs of their own, without a shell and with a time limit.

Without any of them Karo stays silent. That's never an error.
"""

import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from karoptimus.adapters.process import for_others
from karoptimus.karo.egress import speaking

LONGEST = 1200          # letters. Nobody listens longer, and the time is limited
TIMEOUT_S = 15
ENGINES = ("piper-cli", "sherpa-cli", "spd-say", "espeak-ng")
CHOICES = ("auto", *ENGINES, "none")


@dataclass(frozen=True)
class Spoken:
    engine: str | None      # None: silent
    told: str


def _piper(text: str, out: Path) -> tuple[list[str], str | None] | None:
    voice = os.environ.get("KAROPTIMUS_PIPER_VOICE")        # a .onnx file that the person has chosen
    program = shutil.which("piper")
    return ([program, "--model", voice, "--output_file", str(out)], text) if program and voice else None


def _sherpa(text: str, out: Path) -> tuple[list[str], str | None] | None:
    voice, program = os.environ.get("KAROPTIMUS_SHERPA_VOICE"), shutil.which("sherpa-onnx-offline-tts")
    if not program or not voice:
        return None
    folder = Path(voice)            # a folder with one .onnx file, tokens.txt and espeak-ng-data
    model = next(iter(sorted(folder.glob("*.onnx"))), None)
    return ([program, f"--vits-model={model}", f"--vits-tokens={folder / 'tokens.txt'}",
             f"--vits-data-dir={folder / 'espeak-ng-data'}", f"--output-filename={out}", text], None) if model else None


def _espeak(text: str, out: Path) -> tuple[list[str], str | None] | None:
    program = shutil.which("espeak-ng")
    return ([program, "--stdin", "-w", str(out)], text) if program else None


TO_FILE: dict[str, Callable[[str, Path], tuple[list[str], str | None] | None]] = {
    "piper-cli": _piper, "sherpa-cli": _sherpa, "espeak-ng": _espeak}


def clean(text: str) -> str:
    """One line without control characters, and never with a dash in front, where a program would see an option."""
    line = " ".join("".join(letter if letter.isprintable() else " " for letter in text).split())
    return line[:LONGEST].lstrip("- ")


def _run(command: list[str], text: str | None) -> bool:
    try:
        with speaking():
            done = subprocess.run(command, input=text, text=True, shell=False, timeout=TIMEOUT_S,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, env=for_others())
        return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _one(engine: str, text: str, out: Path | None) -> bool:
    if engine == "spd-say":             # speaks by itself and can't write a file
        program = shutil.which("spd-say")
        return bool(program) and out is None and _run([program, "--wait", "--", text], None)
    if out:
        made = TO_FILE[engine](text, out)
        return bool(made) and _run(*made) and out.is_file() and out.stat().st_size > 44     # more than a WAV head
    player = shutil.which("aplay") or shutil.which("paplay")
    if not player:
        return False
    with tempfile.TemporaryDirectory(prefix="karoptimus-") as folder:
        wav = Path(folder) / "karo.wav"
        made = TO_FILE[engine](text, wav)
        return bool(made) and _run(*made) and wav.is_file() and _run([player, str(wav)], None)


class Program:
    """One of these programs in the place of Karo's own voice, for as long as that isn't there."""

    def say(self, text: str, language: str, go_on: Callable[[], bool]) -> bool:
        return go_on() and speak(text, "auto").engine is not None

    def close(self) -> None:
        """Each sentence was a program of its own, and that has ended."""


def speak(text: str, engine: str = "none", out: Path | None = None) -> Spoken:
    """Tries the chosen engine, or with `auto` all of them in their order. Falls silent if none works."""
    if engine not in CHOICES:
        raise ValueError(f"unknown speech engine: {engine}")
    line = clean(text)
    if engine == "none" or not line:
        return Spoken(None, "silent")
    for name in ENGINES if engine == "auto" else (engine,):
        if _one(name, line, out):
            return Spoken(name, f"written to {out.name}" if out else "spoken")
    return Spoken(None, "no speech program works here, so Karo stays silent")
