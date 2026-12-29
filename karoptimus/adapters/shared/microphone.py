"""What the four ways to a microphone have in common.

Each system has a file `microphone.py` with two names. `there()` says without opening anything whether recording can be
offered at all. `record(hear, go_on)` opens the microphone, hands on pieces of sound until `go_on` says no, and closes
it again. The sound is 16,000 samples a second, 16 bits each, one channel. It stays in memory and never becomes a file.
"""

from collections.abc import Callable

RATE, WIDTH = 16_000, 2                 # samples a second, bytes a sample
PIECE_S = 0.05                          # how long one piece of sound is
FIRST_WITHIN_S = 5.0                    # a microphone that says nothing for so long is none

Hear = Callable[[bytes], None]
GoOn = Callable[[], bool]

NONE_FOUND = "No microphone was found. Connect one, or switch it on in the sound settings, and try again."


class NoMicrophone(RuntimeError):
    """The sentence is for the person."""
