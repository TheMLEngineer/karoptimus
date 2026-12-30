"""What the four ways to a loudspeaker have in common.

Each system has a file `speaker.py` with two names. `there()` says without a sound whether anything can be played.
`play(pieces, rate, go_on)` plays pieces of sound one after the other, 16 bits each and one channel, and comes back when
the last one has been heard. As soon as `go_on` says no it falls silent, in the middle of a word. False: nothing worked.
"""

import tempfile
import time
import wave
from collections.abc import Callable, Iterable
from pathlib import Path

WIDTH = 2               # bytes a sample
BEAT_S = 0.02           # so often it asks whether to go on
SPARE_S = 5.0           # a player that needs so much longer than the sound itself hangs

GoOn = Callable[[], bool]


def as_wav(path: Path, sound: bytes, rate: int) -> Path:
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(WIDTH)
        file.setframerate(rate)
        file.writeframes(sound)
    return path


def by_files(pieces: Iterable[bytes], rate: int, go_on: GoOn, begin: Callable[[Path], Callable[[], bool]],
             silence: Callable[[], None]) -> bool:
    """For a system whose own player wants files. `begin` starts one and gives a question: does it still play?
    Only what Karo says becomes a file, in a folder of its own, and it's gone right after."""
    with tempfile.TemporaryDirectory(prefix="karoptimus-") as folder:
        for number, sound in enumerate(pieces):
            if not go_on():
                break
            until = time.monotonic() + len(sound) / WIDTH / rate + SPARE_S
            try:
                plays = begin(as_wav(Path(folder) / f"{number}.wav", sound, rate))
                while plays() and go_on() and time.monotonic() < until:
                    time.sleep(BEAT_S)
            except (OSError, RuntimeError):
                return False
            finally:
                silence()
    return True
