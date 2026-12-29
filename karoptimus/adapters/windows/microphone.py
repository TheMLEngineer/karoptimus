"""The microphone on Windows, through winmm. That part of Windows is as old as sound itself and turns whatever the
microphone delivers into the 16,000 samples a second that are asked for here.
"""

import ctypes
import time
from ctypes import wintypes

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
from karoptimus.adapters.windows import api

ANY_DEVICE, PCM = 0xFFFFFFFF, 1         # WAVE_MAPPER: the one from the settings. WAVE_FORMAT_PCM
DONE = 1                                # WHDR_DONE
NO_DEVICE = (2, 6)                      # MMSYSERR_BADDEVICEID, MMSYSERR_NODRIVER
PIECES = 8                              # how many wait to be filled, so nothing is lost while Python does other things
REFUSED = ("Windows didn't open the microphone. Look into Settings > Privacy & security > Microphone, and let desktop "
           "apps use it. Then try again.")


class Format(ctypes.Structure):
    """WAVEFORMATEX, 18 bytes without a gap"""
    _pack_ = 1
    _layout_ = "ms"
    _fields_ = [("tag", ctypes.c_uint16), ("channels", ctypes.c_uint16), ("rate", ctypes.c_uint32),
                ("bytes_a_second", ctypes.c_uint32), ("block", ctypes.c_uint16), ("bits", ctypes.c_uint16),
                ("more", ctypes.c_uint16)]


class Piece(ctypes.Structure):
    """WAVEHDR"""
    _fields_ = [("data", ctypes.c_void_p), ("size", ctypes.c_uint32), ("recorded", ctypes.c_uint32),
                ("user", ctypes.c_size_t), ("flags", ctypes.c_uint32), ("loops", ctypes.c_uint32),
                ("next", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]


def _winmm(name: str, *kinds: object):
    return api.function("winmm", name, wintypes.UINT, *kinds)


def there() -> bool:
    return True         # winmm is part of every Windows. A microphone may be plugged in later


def _open() -> ctypes.c_void_p:
    device = ctypes.c_void_p()
    wanted = Format(PCM, 1, RATE, RATE * WIDTH, WIDTH, 8 * WIDTH, 0)
    code = _winmm("waveInOpen", ctypes.POINTER(ctypes.c_void_p), wintypes.UINT, ctypes.POINTER(Format),
                  ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD)(ctypes.byref(device), ANY_DEVICE,
                                                                    ctypes.byref(wanted), 0, 0, 0)
    if code:
        raise NoMicrophone(NONE_FOUND if code in NO_DEVICE else REFUSED) from OSError(f"waveInOpen returned {code}")
    return device


def record(hear: Hear, go_on: GoOn) -> None:
    if not _winmm("waveInGetNumDevs")():
        raise NoMicrophone(NONE_FOUND)
    device, size = _open(), int(RATE * PIECE_S) * WIDTH
    rooms = [ctypes.create_string_buffer(size) for _ in range(PIECES)]
    pieces = [Piece(data=ctypes.addressof(room), size=size) for room in rooms]

    def ask(name: str, piece: Piece) -> int:
        return _winmm(name, ctypes.c_void_p, ctypes.POINTER(Piece), wintypes.UINT)(device, ctypes.byref(piece),
                                                                                  ctypes.sizeof(Piece))
    try:
        for piece in pieces:
            if ask("waveInPrepareHeader", piece) or ask("waveInAddBuffer", piece):
                raise NoMicrophone(REFUSED)
        if _winmm("waveInStart", ctypes.c_void_p)(device):
            raise NoMicrophone(REFUSED)
        place, until = 0, time.monotonic() + FIRST_WITHIN_S
        while go_on():
            piece = pieces[place]
            if not piece.flags & DONE:
                if time.monotonic() > until:
                    raise NoMicrophone(NONE_FOUND)      # unplugged, or it never began
                time.sleep(0.01)
                continue
            hear(ctypes.string_at(piece.data, piece.recorded))
            until = time.monotonic() + FIRST_WITHIN_S
            if ask("waveInAddBuffer", piece):
                raise NoMicrophone(NONE_FOUND)
            place = (place + 1) % PIECES
    finally:
        _winmm("waveInReset", ctypes.c_void_p)(device)      # hands all pieces back, also the empty ones
        for piece in pieces:
            ask("waveInUnprepareHeader", piece)
        _winmm("waveInClose", ctypes.c_void_p)(device)
