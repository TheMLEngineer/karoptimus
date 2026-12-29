"""The microphone of a phone, through Android's AudioRecord. Android asks the person when the app wants to listen for
the first time.

Every question to Java goes over the one line in api.py, in short steps. So the watchdog can still ask about the heat
while somebody speaks.
"""

import struct
import time

from karoptimus.adapters.android import api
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

PERMISSION, GRANTED, NUMBER = "android.permission.RECORD_AUDIO", 0, 4711
FOR_SPEECH, ONE_CHANNEL, SIXTEEN_BITS, AT_ONCE = 6, 16, 2, 1    # VOICE_RECOGNITION, CHANNEL_IN_MONO, ..., NON_BLOCKING
READY, RUNS = 1, 3                      # STATE_INITIALIZED, RECORDSTATE_RECORDING
NOTICES_WITHIN_S, ANSWER_WITHIN_S = 2.0, 60.0
KEEPS_S = 2.0                           # how much sound Android keeps while the app does other things
REFUSED = ("Android doesn't let KarOptimus use the microphone. Allow it in Settings > Apps > KarOptimus > Permissions, "
           "then try again.")


def there() -> bool:
    """Is this an app with Java around it, on a device with a microphone?"""
    return bool(api.ask(lambda java: java.context.getPackageManager().hasSystemFeature("android.hardware.microphone")))


def _allowed() -> bool:
    return api.ask(lambda java: java.context.checkSelfPermission(PERMISSION)) == GRANTED


def _ask_the_person(go_on: GoOn) -> None:
    """The question lies over the app, so the app has no focus as long as it's open. If it never loses it, Android
    didn't ask, because the person has said no for good."""
    if _allowed():
        return
    api.ask(lambda java: java.activity.requestPermissions([PERMISSION], NUMBER))
    began, asked = time.monotonic(), False
    while go_on() and not _allowed():
        focus, waited = api.ask(lambda java: bool(java.activity.hasWindowFocus())), time.monotonic() - began
        asked = asked or not focus
        if waited > ANSWER_WITHIN_S or (focus and (asked or waited > NOTICES_WITHIN_S)):
            time.sleep(0.3)             # the yes may come a moment after the question has gone
            if not _allowed():
                raise NoMicrophone(REFUSED)
        time.sleep(0.1)


def _open(java: api.Java) -> object | None:
    kind = java.find("android.media.AudioRecord")
    room = max(kind.getMinBufferSize(RATE, ONE_CHANNEL, SIXTEEN_BITS), int(RATE * WIDTH * KEEPS_S))
    line = kind(FOR_SPEECH, RATE, ONE_CHANNEL, SIXTEEN_BITS, room)
    if line.getState() == READY:
        line.startRecording()
        if line.getRecordingState() == RUNS:
            return line
    line.release()
    return None


def _read(line: object) -> bytes | None:
    """What has come in since the last time. None: the microphone is gone."""
    samples = [0] * int(RATE * PIECE_S)
    found = line.read(samples, 0, len(samples), AT_ONCE)
    return None if found < 0 else struct.pack(f"<{found}h", *samples[:found])


def _close(line: object) -> None:
    line.stop()
    line.release()


def record(hear: Hear, go_on: GoOn) -> None:
    _ask_the_person(go_on)
    if not go_on():
        return
    if (line := api.ask(_open)) is None:
        raise NoMicrophone(NONE_FOUND)
    until = time.monotonic() + FIRST_WITHIN_S
    try:
        while go_on():
            sound = api.ask(lambda java: _read(line))
            if sound is None or (not sound and time.monotonic() > until):
                raise NoMicrophone(NONE_FOUND)
            if sound:
                until = time.monotonic() + FIRST_WITHIN_S
                hear(sound)
            else:
                time.sleep(PIECE_S / 2)
    finally:
        api.ask(lambda java: _close(line))
