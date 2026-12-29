"""The four ways to a microphone, without one. What each system answers is made up here, and everything after it is the
real recorder. The same code meets real systems in .github/workflows/microphone.yml, where a sound card leads what is
played back into the input."""

import ctypes
import tomllib
from types import SimpleNamespace

import pytest
from conftest import ROOT
from fake_phone import FakePhone
from test_android_adapter import phone  # noqa: F401

from karoptimus.adapters import here
from karoptimus.adapters.android import microphone as on_android
from karoptimus.adapters.linux import microphone as on_linux
from karoptimus.adapters.macos import microphone as on_a_mac
from karoptimus.adapters.shared import microphone as shared
from karoptimus.adapters.shared.microphone import NoMicrophone
from karoptimus.adapters.windows import microphone as on_windows

PIECE = int(shared.RATE * shared.PIECE_S) * shared.WIDTH
CONFIG = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["flet"]


class Heard(list):
    """Takes `most` pieces. Then the person is done."""

    def __init__(self, most: int = 3):
        super().__init__()
        self.most = most

    def go_on(self) -> bool:
        return len(self) < self.most


@pytest.fixture(autouse=True)
def nobody_waits(monkeypatch):
    for module in (on_linux, on_windows, on_a_mac, on_android):
        monkeypatch.setattr(module, "FIRST_WITHIN_S", 0.05)


def test_every_system_has_the_same_two_names():
    for module in (on_linux, on_windows, on_a_mac, on_android):
        assert callable(module.there) and callable(module.record)
    assert here.microphone().__name__ == f"karoptimus.adapters.{here.NAME}.microphone"
    assert (shared.RATE, shared.WIDTH, PIECE) == (16_000, 2, 1600)


# ---- Linux ----

class Program:
    """A recorder that gives these pieces and then nothing more. `ends`: it goes by itself."""

    def __init__(self, pieces: list[bytes], ends: bool):
        self.left, self.ends, self.collected = list(pieces), ends, 0
        self.stdout = SimpleNamespace(read=lambda size: self.left.pop(0) if self.left else b"", close=lambda: None)

    def ready(self) -> bool:
        return bool(self.left) or self.ends


@pytest.fixture
def linux(monkeypatch):
    def with_programs(*programs: Program) -> list[list[str]]:
        waiting, started, running = list(programs), [], []

        def start(command, **how):
            assert how["shell"] is False and how["stdin"] == on_linux.subprocess.DEVNULL
            started.append(command)
            running.append(waiting.pop(0))
            return running[-1]
        monkeypatch.setattr(on_linux.shutil, "which", lambda name: f"/usr/bin/{name}")
        monkeypatch.setattr(on_linux.subprocess, "Popen", start)
        monkeypatch.setattr(on_linux.select, "select",
                            lambda *_: ([1] if running[-1].ready() else [], [], []))
        monkeypatch.setattr(on_linux, "reap", lambda program: setattr(program, "collected", program.collected + 1))
        return started
    return with_programs


def test_linux_takes_the_first_program_that_gives_a_sound(linux):
    silent, speaks = Program([], ends=True), Program([b"a" * PIECE, b"b" * PIECE, b"c" * PIECE], ends=False)
    started, heard = linux(silent, speaks), Heard()
    on_linux.record(heard.append, heard.go_on)
    assert [command[0] for command in started] == ["/usr/bin/arecord", "/usr/bin/parecord"]
    assert [piece[:1] for piece in heard] == [b"a", b"b", b"c"] and (silent.collected, speaks.collected) == (1, 1)


def test_linux_says_when_no_microphone_or_no_program_is_there(linux, monkeypatch):
    programs = [Program([], ends=False) for _ in range(3)]
    linux(*programs)
    with pytest.raises(NoMicrophone, match="No microphone was found"):
        on_linux.record(Heard().append, lambda: True)
    assert [program.collected for program in programs] == [1, 1, 1] and on_linux.there()
    monkeypatch.setattr(on_linux.shutil, "which", lambda name: None)
    assert not on_linux.there()
    with pytest.raises(NoMicrophone, match="alsa-utils"):
        on_linux.record(Heard().append, lambda: True)


def test_linux_never_asks_a_program_for_a_file():
    for name, *more in on_linux.PROGRAMS:
        assert name in ("arecord", "parecord", "pw-record") and str(shared.RATE) in " ".join(more)
        assert not any("/" in word or word.endswith((".wav", ".raw")) for word in more)


def test_a_recorder_that_breaks_off_gives_what_it_has_heard(linux):
    linux(Program([b"a" * PIECE], ends=True))
    heard = Heard(9)
    on_linux.record(heard.append, heard.go_on)
    assert len(heard) == 1


# ---- Windows ----

class Winmm:
    """Fills every piece that it gets, one after the other, as long as `sound` lasts."""

    def __init__(self, opens: int = 0, devices: int = 1, sounds: int = 99):
        self.opens, self.devices, self.sounds = opens, devices, sounds
        self.open, self.prepared, self.wanted = 0, 0, None

    def __call__(self, name: str, *kinds: object):
        return getattr(self, name)

    def waveInGetNumDevs(self) -> int:
        return self.devices

    def waveInOpen(self, device, which, wanted, *more) -> int:
        self.open, self.wanted = self.open + (not self.opens), wanted._obj
        assert which == on_windows.ANY_DEVICE
        return self.opens

    def waveInPrepareHeader(self, device, piece, size) -> int:
        self.prepared += 1
        return 0

    def waveInUnprepareHeader(self, device, piece, size) -> int:
        self.prepared -= 1
        return 0

    def waveInAddBuffer(self, device, piece, size) -> int:
        header = piece._obj
        header.flags &= ~on_windows.DONE
        if self.sounds:
            self.sounds -= 1
            ctypes.memset(header.data, self.sounds, header.size)
            header.recorded, header.flags = header.size, header.flags | on_windows.DONE
        return 0

    def waveInStart(self, device) -> int:
        return 0

    def waveInReset(self, device) -> int:
        return 0

    def waveInClose(self, device) -> int:
        self.open -= 1
        return 0


@pytest.fixture
def windows(monkeypatch):
    def answers(**what) -> Winmm:
        made = Winmm(**what)
        monkeypatch.setattr(on_windows, "_winmm", made)
        return made
    return answers


def test_windows_records_with_the_microphone_of_the_settings(windows):
    system, heard = windows(), Heard(12)            # more than there are pieces, so they go round
    on_windows.record(heard.append, heard.go_on)
    assert [piece[0] for piece in heard] == list(range(98, 86, -1)) and {len(piece) for piece in heard} == {PIECE}
    wanted = system.wanted
    assert (wanted.tag, wanted.channels, wanted.rate, wanted.bits, wanted.block) == (1, 1, 16_000, 16, 2)
    assert (system.open, system.prepared) == (0, 0)


@pytest.mark.parametrize(("answers", "told"), [
    ({"devices": 0}, "No microphone was found"), ({"opens": 2}, "No microphone was found"),
    ({"opens": 1}, "Privacy & security > Microphone"), ({"sounds": 0}, "No microphone was found")])
def test_windows_says_what_to_do(windows, answers, told):
    system = windows(**answers)
    with pytest.raises(NoMicrophone, match=told):
        on_windows.record(Heard().append, lambda: True)
    assert (system.open, system.prepared) == (0, 0)


def test_the_layout_that_windows_expects():
    assert ctypes.sizeof(on_windows.Format) == 18
    assert ctypes.sizeof(on_windows.Piece) == 48 and on_windows.Piece.flags.offset == 24


# ---- macOS ----

class Toolbox:
    def __init__(self, answers: list[int], sounds: int = 99, opens: int = 0):
        self.answers, self.sounds, self.opens = answers, sounds, opens
        self.pieces, self.filled, self.stopped, self.wanted = [], None, [], None

    def allowed(self) -> int:
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    def __call__(self, name: str, *kinds: object):
        return getattr(self, name.removeprefix("AudioQueue"))

    def NewInput(self, wanted, filled, *more) -> int:
        self.wanted, self.filled = wanted._obj, filled
        return self.opens

    def AllocateBuffer(self, line, size, piece) -> int:
        room = ctypes.create_string_buffer(size)
        self.pieces.append((room, on_a_mac.Piece(size, ctypes.addressof(room), size)))
        piece._obj.contents = self.pieces[-1][1]
        return 0

    def EnqueueBuffer(self, line, piece, count, more) -> int:
        return 0

    def Start(self, line, when) -> int:
        for number in range(min(self.sounds, 20)):
            room, piece = self.pieces[number % len(self.pieces)]
            ctypes.memset(room, number + 1, piece.size)
            self.filled(None, None, ctypes.pointer(piece), None, 0, None)
        return 0

    def Stop(self, line, now) -> int:
        self.stopped.append("stop")
        return 0

    def Dispose(self, line, now) -> int:
        self.stopped.append("dispose")
        return 0


@pytest.fixture
def mac(monkeypatch):
    def answers(allowed: list[int], **what) -> Toolbox:
        made = Toolbox(allowed, **what)
        monkeypatch.setattr(on_a_mac, "_queue", made)
        monkeypatch.setattr(on_a_mac, "allowed", made.allowed)
        return made
    return answers


def test_a_mac_records_sixteen_bits_in_one_channel(mac):
    system, heard = mac([on_a_mac.ALLOWED]), Heard(10)
    on_a_mac.record(heard.append, heard.go_on)
    assert [piece[0] for piece in heard] == list(range(1, 11)) and {len(piece) for piece in heard} == {PIECE}
    wanted = system.wanted
    assert (wanted.rate, wanted.channels, wanted.bits, wanted.bytes_a_frame, wanted.flags) == (16_000, 1, 16, 2, 12)
    assert system.stopped == ["stop", "dispose"]


def test_a_mac_asks_first_and_the_silence_before_the_answer_is_thrown_away(mac, monkeypatch):
    monkeypatch.setattr(on_a_mac.time, "sleep", lambda seconds: None)
    system = mac([on_a_mac.NOT_ASKED, on_a_mac.NOT_ASKED, on_a_mac.NOT_ASKED, on_a_mac.ALLOWED])
    with pytest.raises(NoMicrophone, match="No microphone was found"):
        on_a_mac.record(Heard().append, lambda: True)       # everything so far was silence, and nothing came after it
    assert system.stopped == ["stop", "dispose"]


@pytest.mark.parametrize("answers", [[on_a_mac.DENIED], [on_a_mac.RESTRICTED],
                                     [on_a_mac.NOT_ASKED, on_a_mac.NOT_ASKED, on_a_mac.DENIED]])
def test_a_no_on_a_mac_says_where_to_change_it(mac, monkeypatch, answers):
    monkeypatch.setattr(on_a_mac.time, "sleep", lambda seconds: None)
    mac(answers)
    with pytest.raises(NoMicrophone, match="System Settings > Privacy & Security"):
        on_a_mac.record(Heard().append, lambda: True)


def test_a_mac_without_any_input(mac):
    mac([on_a_mac.ALLOWED], opens=-50)
    with pytest.raises(NoMicrophone, match="No microphone was found"):
        on_a_mac.record(Heard().append, lambda: True)


def test_the_finished_mac_app_may_ask():
    """Without the sentence macOS ends an app that wants to listen, and without the entitlement it hears nothing."""
    assert "leaves it" in CONFIG["macos"]["info"]["NSMicrophoneUsageDescription"]
    assert CONFIG["macos"]["entitlement"]["com.apple.security.device.audio-input"] is True


# ---- Android ----

class Line:
    """android.media.AudioRecord"""
    made: list["Line"] = []
    state, sounds = on_android.READY, 99

    def __init__(self, source, rate, channels, bits, room):
        assert (source, rate, channels, bits) == (6, 16_000, 16, 2) and room >= 64_000
        self.left, self.calls = Line.sounds, []
        Line.made.append(self)

    getMinBufferSize = staticmethod(lambda rate, channels, bits: 1280)

    def getState(self) -> int:
        return Line.state

    def getRecordingState(self) -> int:
        return on_android.RUNS

    def startRecording(self) -> None:
        self.calls.append("start")

    def stop(self) -> None:
        self.calls.append("stop")

    def release(self) -> None:
        self.calls.append("release")

    def read(self, samples: list[int], begin: int, count: int, how: int) -> int:
        assert how == on_android.AT_ONCE
        if not self.left:
            return 0
        self.left -= 1
        samples[:3] = [1, -2, 300]
        return 3


@pytest.fixture
def android(phone, monkeypatch) -> FakePhone:  # noqa: F811
    """`says`: what the person answers. None: Android doesn't even ask, because they said no for good."""
    phone.granted, phone.says, phone.focus, phone.questions, phone.has = False, True, True, [], True
    Line.made, Line.state, Line.sounds = [], on_android.READY, 99
    phone.checkSelfPermission = lambda name: 0 if phone.granted else -1
    phone.getPackageManager = lambda: SimpleNamespace(hasSystemFeature=lambda name: phone.has)
    looks = iter([False] * 3)

    def focus() -> bool:
        if phone.says is None or not phone.questions:
            return True
        if next(looks, None) is None:
            phone.granted = phone.says
            return True
        return False
    activity = SimpleNamespace(requestPermissions=lambda names, number: phone.questions.append(names),
                               hasWindowFocus=focus)
    java = on_android.api._Line.java
    java._holder = SimpleNamespace(mActivity=activity)
    find = java.find
    java.find = lambda name: Line if name == "android.media.AudioRecord" else find(name)
    monkeypatch.setattr(on_android, "NOTICES_WITHIN_S", 0.05)
    monkeypatch.setattr(on_android.time, "sleep", lambda seconds, real=on_android.time.sleep: real(min(seconds, 0.01)))
    return phone


def test_a_phone_asks_the_person_once_and_then_records(android):
    heard = Heard()
    on_android.record(heard.append, heard.go_on)
    assert android.questions == [["android.permission.RECORD_AUDIO"]]
    assert list(heard) == [b"\x01\x00\xfe\xff\x2c\x01"] * 3
    on_android.record(Heard().append, Heard(0).go_on)
    assert len(android.questions) == 1 and [line.calls for line in Line.made] == [["start", "stop", "release"]]


@pytest.mark.parametrize("says", [False, None])
def test_a_no_on_a_phone_says_where_to_change_it(android, says):
    android.says = says
    with pytest.raises(NoMicrophone, match="Settings > Apps > KarOptimus > Permissions"):
        on_android.record(Heard().append, lambda: True)
    assert not Line.made


def test_a_phone_whose_microphone_is_taken_or_missing(android):
    android.granted, Line.state = True, 0
    with pytest.raises(NoMicrophone, match="No microphone was found"):
        on_android.record(Heard().append, lambda: True)
    Line.state, Line.sounds = on_android.READY, 0
    with pytest.raises(NoMicrophone, match="No microphone was found"):
        on_android.record(Heard().append, lambda: True)
    assert [line.calls for line in Line.made] == [["release"], ["start", "stop", "release"]]
    assert on_android.there()
    android.has = False
    assert not on_android.there()


def test_the_phone_app_may_ask_and_needs_no_microphone():
    """A television without one gets the app all the same."""
    assert CONFIG["android"]["permission"][on_android.PERMISSION] is True
    assert CONFIG["android"]["feature"] == {"android.hardware.microphone": False}
