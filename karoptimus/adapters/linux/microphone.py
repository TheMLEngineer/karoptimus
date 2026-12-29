"""The microphone on Linux: one of the small programs that every desktop brings along. They ask PipeWire, PulseAudio or
ALSA for the microphone that the person has chosen in the settings, and write the sound into a pipe.
"""

import contextlib
import select
import shutil
import subprocess
import time

from karoptimus.adapters.process import for_others, reap
from karoptimus.adapters.shared.microphone import (
    FIRST_WITHIN_S,
    NONE_FOUND,
    PIECE_S,
    RATE,
    WIDTH,
    GoOn,
    Hear,
    NoMicrophone,
)

PROGRAMS = (("arecord", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(RATE), "-c", "1", "-F", "50000", "-B", "400000"),
            ("parecord", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=1", "--latency-msec=50"),
            ("pw-record", "--raw", "--format", "s16", "--rate", str(RATE), "--channels", "1", "-"))
PIECE = int(RATE * PIECE_S) * WIDTH


def _commands() -> list[list[str]]:
    return [[found, *more] for name, *more in PROGRAMS if (found := shutil.which(name))]


def there() -> bool:
    return bool(_commands())


def _record(command: list[str], hear: Hear, go_on: GoOn) -> bool:
    """False if this program never gave a sound. Then the next one may try."""
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               env=for_others(), shell=False, bufsize=0)
    heard, until = False, time.monotonic() + FIRST_WITHIN_S
    try:
        while go_on():
            if select.select([process.stdout], [], [], 0.1)[0]:
                piece = process.stdout.read(PIECE)
                if not piece:
                    return heard                # it has ended by itself
                heard, until = True, time.monotonic() + FIRST_WITHIN_S
                hear(piece)
            elif time.monotonic() > until:
                return heard
        return True                             # the person was done
    finally:
        reap(process)
        with contextlib.suppress(OSError):
            process.stdout.close()


def record(hear: Hear, go_on: GoOn) -> None:
    if not (commands := _commands()):
        raise NoMicrophone("Recording needs one of the programs arecord, parecord or pw-record. The packages "
                           "alsa-utils, pulseaudio-utils and pipewire-bin bring them.")
    if not any(_record(command, hear, go_on) for command in commands):
        raise NoMicrophone(NONE_FOUND)
