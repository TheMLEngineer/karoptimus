"""The microphone on a Mac, through an audio queue of the AudioToolbox. macOS asks the person itself when an app wants
to listen for the first time, and until they have answered it only delivers silence.
"""

import ctypes
import queue
import time

from karoptimus.adapters.macos import api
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

TOOLBOX = "/System/Library/Frameworks/AudioToolbox.framework/AudioToolbox"
AVFOUNDATION = "/System/Library/Frameworks/AVFoundation.framework/AVFoundation"
OBJC = "/usr/lib/libobjc.A.dylib"
PCM, SIGNED_AND_PACKED = int.from_bytes(b"lpcm", "big"), 4 | 8
SOUND = b"soun"                                 # AVMediaTypeAudio
NOT_ASKED, RESTRICTED, DENIED, ALLOWED = range(4)       # AVAuthorizationStatus
ANSWER_WITHIN_S = 60.0
PIECES = 8
REFUSED = ("macOS doesn't let KarOptimus use the microphone. Allow it in System Settings > Privacy & Security > "
           "Microphone, then open KarOptimus again.")


class Format(ctypes.Structure):
    """AudioStreamBasicDescription"""
    _fields_ = [("rate", ctypes.c_double), ("kind", ctypes.c_uint32), ("flags", ctypes.c_uint32),
                ("bytes_a_packet", ctypes.c_uint32), ("frames_a_packet", ctypes.c_uint32),
                ("bytes_a_frame", ctypes.c_uint32), ("channels", ctypes.c_uint32), ("bits", ctypes.c_uint32),
                ("reserved", ctypes.c_uint32)]


class Piece(ctypes.Structure):
    """The beginning of AudioQueueBuffer, as far as it's needed."""
    _fields_ = [("room", ctypes.c_uint32), ("data", ctypes.c_void_p), ("size", ctypes.c_uint32)]


FILLED = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(Piece), ctypes.c_void_p,
                          ctypes.c_uint32, ctypes.c_void_p)


def there() -> bool:
    return True         # the AudioToolbox is part of every macOS


def allowed() -> int:
    """What the person has decided about this app. Asking changes nothing."""
    ctypes.CDLL(AVFOUNDATION)
    name = api.function(OBJC, "sel_registerName", ctypes.c_void_p, ctypes.c_char_p)
    kind = api.function(OBJC, "objc_msgSend", ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p)(
        api.thing_of("NSString"), name(b"stringWithUTF8String:"), SOUND)
    devices = api.thing_of("AVCaptureDevice")
    if not devices or not kind:
        return NOT_ASKED
    return api.function(OBJC, "objc_msgSend", ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(
        devices, name(b"authorizationStatusForMediaType:"), kind)


def _queue(name: str, *kinds: object):
    return api.function(TOOLBOX, name, ctypes.c_int32, *kinds)


def record(hear: Hear, go_on: GoOn) -> None:
    if allowed() in (RESTRICTED, DENIED):
        raise NoMicrophone(REFUSED)
    size, line = int(RATE * PIECE_S) * WIDTH, ctypes.c_void_p()
    wanted = Format(RATE, PCM, SIGNED_AND_PACKED, WIDTH, 1, WIDTH, 1, 8 * WIDTH, 0)
    heard: queue.SimpleQueue = queue.SimpleQueue()
    again = _queue("AudioQueueEnqueueBuffer", ctypes.c_void_p, ctypes.POINTER(Piece), ctypes.c_uint32, ctypes.c_void_p)

    def _filled(_: int, whose: int, piece: object, *more: object) -> None:
        """Called by macOS on a thread of its own."""
        heard.put(ctypes.string_at(piece.contents.data, piece.contents.size) if piece.contents.size else b"")
        again(whose, piece, 0, None)
    filled = FILLED(_filled)            # this name keeps it alive until the line is closed
    if _queue("AudioQueueNewInput", ctypes.POINTER(Format), FILLED, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
              ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p))(ctypes.byref(wanted), filled, None, None, None, 0,
                                                               ctypes.byref(line)):
        raise NoMicrophone(NONE_FOUND)
    try:
        for _ in range(PIECES):
            piece = ctypes.POINTER(Piece)()
            if _queue("AudioQueueAllocateBuffer", ctypes.c_void_p, ctypes.c_uint32,
                      ctypes.POINTER(ctypes.POINTER(Piece)))(line, size, ctypes.byref(piece)) or \
                    again(line, piece, 0, None):
                raise NoMicrophone(NONE_FOUND)
        if _queue("AudioQueueStart", ctypes.c_void_p, ctypes.c_void_p)(line, None):
            raise NoMicrophone(REFUSED if allowed() != ALLOWED else NONE_FOUND)
        if allowed() != ALLOWED:
            _wait_for_the_answer(go_on)
            while not heard.empty():            # the silence from before the answer
                heard.get()
        until = time.monotonic() + FIRST_WITHIN_S
        while go_on():
            try:
                sound = heard.get(timeout=0.1)
            except queue.Empty:
                if time.monotonic() > until:
                    raise NoMicrophone(NONE_FOUND) from None
                continue
            until = time.monotonic() + FIRST_WITHIN_S
            if sound:
                hear(sound)
    finally:
        _queue("AudioQueueStop", ctypes.c_void_p, ctypes.c_ubyte)(line, 1)
        _queue("AudioQueueDispose", ctypes.c_void_p, ctypes.c_ubyte)(line, 1)


def _wait_for_the_answer(go_on: GoOn) -> None:
    """The question of macOS stands on the screen now."""
    until = time.monotonic() + ANSWER_WITHIN_S
    while go_on() and (answer := allowed()) != ALLOWED:
        if answer in (RESTRICTED, DENIED) or time.monotonic() > until:
            raise NoMicrophone(REFUSED)
        time.sleep(0.2)
