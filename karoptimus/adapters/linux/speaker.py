"""The loudspeaker on Linux: one of the small programs that every desktop brings along. The sound goes through a pipe,
so one program plays all sentences without a gap and nothing becomes a file."""

import contextlib
import os
import select
import shutil
import subprocess
import time
from collections.abc import Iterable, Iterator

from karoptimus.adapters.process import for_others, reap
from karoptimus.adapters.shared.speaker import BEAT_S, SPARE_S, WIDTH, GoOn

PIECE = 4096


def _commands(rate: int) -> list[list[str]]:
    told = (("aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(rate), "-c", "1", "-"),
            ("paplay", "--raw", "--format=s16le", f"--rate={rate}", "--channels=1"),
            ("pw-play", "--raw", "--format", "s16", "--rate", str(rate), "--channels", "1", "-"))
    return [[found, *more] for name, *more in told if (found := shutil.which(name))]


def there() -> bool:
    return bool(_commands(24_000))


def play(pieces: Iterable[bytes], rate: int, go_on: GoOn) -> bool:
    sounds = iter(pieces)
    first = next(sounds, b"")
    return not first or any(_play(command, first, sounds, rate, go_on) for command in _commands(rate))


def _play(command: list[str], first: bytes, sounds: Iterator[bytes], rate: int, go_on: GoOn) -> bool:
    """False if this program took nothing at all. Then the next one may try, with the same first piece."""
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               env=for_others(), shell=False, bufsize=0)
    pipe, seconds, begun = process.stdin.fileno(), 0.0, time.monotonic()
    os.set_blocking(pipe, False)
    try:
        sound = first
        while sound:
            seconds += len(sound) / WIDTH / rate
            while sound:
                if not go_on():
                    return True
                if select.select([], [pipe], [], BEAT_S)[1]:
                    sound = sound[os.write(pipe, sound[:PIECE]):]
            sound = next(sounds, b"") if go_on() else b""
        process.stdin.close()               # now it plays what it has, and ends
        until = time.monotonic() + seconds + SPARE_S
        while process.poll() is None and go_on() and time.monotonic() < until:
            time.sleep(BEAT_S)
        return process.poll() in (0, None)
    except OSError:                         # it's gone. Did it ever play?
        return time.monotonic() - begun > 1
    finally:
        with contextlib.suppress(OSError):
            process.stdin.close()
        reap(process)
