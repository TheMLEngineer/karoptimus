"""Karo's voice: how words become sounds in two languages, sentence by sentence into a loudspeaker, silent at once when
somebody says so, and never a byte to the outside. No sound is made here: the loudspeakers are stand-ins."""

import asyncio
import hashlib
import os
import socket
import stat
import sys
import threading
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy
import pytest
from conftest import ROOT

from karoptimus.adapters.android import speaker as android
from karoptimus.adapters.linux import speaker as linux
from karoptimus.adapters.shared import speaker as shared
from karoptimus.karo import g2p, voice
from karoptimus.karo.worker import Inside
from karoptimus.runtimes import dictation, manager
from karoptimus.shells.app import control as window
from karoptimus.shells.app.state import Line
from karoptimus.shells.app.talk import Talk

BELLA, ALPHA = g2p.ENGLISH, g2p.HINDI       # af_bella and hf_alpha


# ---- From letters to sounds ----

@pytest.mark.parametrize("said, sounds", [
    ("Your laptop is healthy.", "jʊɹ lˈæptˌɑp ɪz hˈɛlθi."), ("Karo", "kˈɑɹO")])
def test_english_words_come_from_the_dictionary(said, sounds):
    assert g2p.sounds(said, BELLA) == sounds


def test_numbers_and_units_are_said_as_people_say_them():
    for written, said in (("78 °C", "seventy eight degrees"), ("RTX 4090", "RTX forty ninety"),
                          ("24 GB", "twenty four gigabytes")):
        assert g2p.sounds(written, BELLA).replace(" ", "") == g2p.sounds(said, BELLA).replace(" ", ""), written


@pytest.mark.parametrize("said, sounds", [("नमस्ते", "nˈʌməsteː"), ("आपका", "ˈaːpkaː"), ("ठीक", "ʈʰˈiːk"),
                                          ("सामान्य", "saːmˈaːnjə")])
def test_hindi_leaves_out_the_vowels_that_nobody_says(said, sounds):
    assert g2p.sounds(said, ALPHA) == sounds


def test_an_unknown_word_is_spelled_by_rules_and_nothing_is_ever_empty():
    for word in ("Blorptastic", "Xyzzyq", "Zindagify"):
        assert g2p.ids(g2p.sounds(word, BELLA))
    assert g2p.ids(g2p.sounds("ब्लॉर्प", ALPHA))


def test_every_sound_is_one_that_the_voice_knows():
    text = (ROOT / "README.md").read_text(encoding="utf-8")[:4000]
    for part in g2p.chunks(text):
        signs = g2p.sounds(part, g2p.route(part))
        assert set(signs) <= set(g2p.VOCAB) and len(g2p.ids(signs)) == len(signs) <= 509


@pytest.mark.parametrize("sentence, language, chosen", [
    ("Your phone is fine.", "auto", BELLA), ("आपका फोन ठीक है।", "auto", ALPHA),
    ("Aapka phone theek hai.", "auto", ALPHA), ("Agar aap chahein, toh vents clean karein.", "auto", ALPHA),
    ("Karo is ready.", "auto", BELLA), ("आपका फोन ठीक है।", "en", ALPHA)])
def test_each_sentence_gets_the_voice_of_its_language(sentence, language, chosen):
    """Letters that the English voice can't read go to the Hindi one, whatever the settings say."""
    assert g2p.route(sentence, language) == chosen


def test_a_text_becomes_sentences():
    assert g2p.chunks("It is fine. It got warm!\n- Clean the vents. आप ठीक हैं। हाँ") == [
        "It is fine.", "It got warm!", "Clean the vents.", "आप ठीक हैं।", "हाँ"]
    assert g2p.chunks("  \n ... ") == []
    long = "word " * 400
    assert len(g2p.chunks(long)) > 1 and " ".join(g2p.chunks(long)).split() == long.split()


def test_the_dictionary_is_small_and_was_packed_from_the_pinned_one():
    assert (ROOT / "karoptimus" / "karo" / "words_en.xz").stat().st_size < 1_000_000
    assert "Carnegie Mellon University" in (ROOT / "NOTICE").read_text(encoding="utf-8")


# ---- The files ----

def test_the_files_are_pinned_and_come_through_the_same_downloader():
    parts = manager.parts(voice.ENTRY, Path("models"))
    assert [part.target.name for part in parts] == ["model_quantized.onnx", "af_bella.bin", "hf_alpha.bin"]
    for part in parts:
        assert part.order.url.startswith(
            "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/1939ad2a8e416c0acfeecc08a694d14ef25f2231/")
        assert len(part.order.sha256) == 64 and part.order.size > 500_000
    assert voice.ENTRY["license"] == "Apache-2.0" and manager.modality_of(voice.ENTRY) == "speak"


# ---- One answer, aloud ----

class Mouth:
    """Makes a tenth of a second for each sentence."""
    made: list = []
    slow = 0.0
    leak = False

    def __init__(self, model, voices):
        self.said, self.files = [], (model, voices)
        Mouth.made.append(self)

    def about(self):
        return {}

    def say(self, ids, language):
        self.said.append((len(ids), language))
        time.sleep(self.slow)
        if self.leak:
            socket.create_connection(("192.0.2.1", 80), 0.1)
        return numpy.full(2400, 0.5)

    def close(self):
        self.said.append("closed")


class Loudspeaker:
    def __init__(self, seconds: float = 0.0, works: bool = True):
        self.heard, self.seconds, self.works, self.rate = [], seconds, works, 0

    def play(self, pieces, rate, go_on):
        self.rate = rate
        if not self.works:
            return False
        for sound in pieces:
            until = time.monotonic() + self.seconds
            while time.monotonic() < until and go_on():
                time.sleep(0.005)
            if not go_on():
                break
            self.heard.append(sound)
        return True


@pytest.fixture
def speak(monkeypatch, tmp_path):
    monkeypatch.setattr(Mouth, "made", [])
    monkeypatch.setattr(Mouth, "slow", 0.0)
    monkeypatch.setattr(Mouth, "leak", False)
    made = []

    def one(language="auto", **more) -> voice.Voice:
        made.append(voice.Voice(language, tmp_path, start=lambda: Inside(make=Mouth, kind=voice.MouthServer), **more))
        return made[-1]
    yield one
    for mouth in made:
        mouth.stop()
        mouth.wait(5)
        assert not mouth.speaking


def test_an_answer_is_said_sentence_by_sentence_and_then_nothing_is_left(speak):
    loud = Loudspeaker()
    mouth = speak(speaker=loud)
    mouth.say("Your phone is fine. ")
    mouth.say("आपका फोन ठीक है।")
    mouth.done()
    mouth.wait(10)
    assert mouth.error is None and mouth.heard and not mouth.speaking and not mouth.stopped
    assert [language for _, language in Mouth.made[0].said[:2]] == [BELLA, ALPHA] and Mouth.made[0].said[-1] == "closed"
    assert len(loud.heard) == 2 and loud.rate == 24_000 and mouth._worker is None
    assert numpy.frombuffer(loud.heard[0], "<i2")[0] == int(0.5 * voice.LOUDNESS[BELLA] * 32767)


def test_the_first_sentence_is_heard_before_the_last_one_is_written(speak):
    loud = Loudspeaker()
    mouth = speak(speaker=loud)
    mouth.say("It is fine.")
    until = time.monotonic() + 10
    while not loud.heard and time.monotonic() < until:
        time.sleep(0.01)
    assert loud.heard and mouth.speaking
    mouth.done()


def test_stop_ends_it_in_the_middle_of_a_word(speak):
    loud = Loudspeaker(seconds=30)
    mouth = speak(speaker=loud)
    mouth.say("One. Two. Three. Four. Five. Six.")
    mouth.done()
    time.sleep(0.2)
    begun = time.monotonic()
    mouth.stop()
    mouth.wait(5)
    assert time.monotonic() - begun < 1 and not mouth.speaking and loud.heard == []
    assert mouth.error is None and mouth.stopped
    mouth.say("More.")
    assert not mouth.speaking


def test_nothing_to_say_starts_no_worker(speak):
    mouth = speak(speaker=Loudspeaker())
    mouth.done()
    mouth.wait(5)
    assert Mouth.made == [] and not mouth.heard and mouth.error is None


def test_nic_05_no_connection_while_it_speaks(speak, monkeypatch):
    mouth = speak(speaker=Loudspeaker())
    mouth.say("It is fine.")
    mouth.done()
    mouth.wait(10)
    assert mouth.proof().status != "FAIL" and not mouth.proof().document().get("external_connections")
    monkeypatch.setattr(Mouth, "leak", True)
    leaking = speak(speaker=Loudspeaker())
    leaking.say("It is fine.")
    leaking.done()
    leaking.wait(10)
    assert not leaking.heard and "ZeroEgress" in type(leaking.error).__name__


def test_without_a_loudspeaker_it_says_so(speak):
    mouth = speak(speaker=Loudspeaker(works=False))
    mouth.say("It is fine.")
    mouth.done()
    mouth.wait(5)
    assert "No loudspeaker" in str(mouth.error) and not mouth.heard


def test_until_it_is_here_the_voice_of_the_system_speaks(speak):
    class Own:
        said, closed = [], 0

        def say(self, text, language, go_on):
            self.said.append((text, language))
            return True

        def close(self):
            Own.closed += 1
    mouth = speak(ready=False, own=Own)
    mouth.say("It is fine. आप ठीक हैं।")
    mouth.done()
    mouth.wait(5)
    assert Own.said == [("It is fine.", BELLA), ("आप ठीक हैं।", ALPHA)] and Own.closed == 1
    assert mouth.heard and Mouth.made == []


def test_the_engine_gets_what_the_model_wants(monkeypatch, tmp_path):
    asked = []

    class Session:
        def __init__(self, path, how, providers):
            asked.append((path, providers, how.intra_op_num_threads))

        def get_providers(self):
            return ["CPUExecutionProvider"]

        def run(self, wanted, given):
            asked.append(given)
            return [numpy.zeros((1, 10), numpy.float32)]
    # The engine is a part of the finished apps. A stand-in, so this test runs without it too.
    monkeypatch.setitem(sys.modules, "onnxruntime", SimpleNamespace(
        disable_telemetry_events=lambda: None, InferenceSession=Session,
        SessionOptions=lambda: SimpleNamespace(intra_op_num_threads=0)))
    styles = tmp_path / "style.bin"
    numpy.arange(510 * 256, dtype="<f4").tofile(styles)
    mouth = voice.Mouth(tmp_path / "model.onnx", {BELLA: str(styles)})
    assert mouth.about() == {"says": [BELLA], "chips": ["CPUExecutionProvider"]}
    assert mouth.say([5, 6, 7], BELLA).shape == (10,)
    assert asked[0][1] == ["CPUExecutionProvider"] and 1 <= asked[0][2] <= voice.MOST_THREADS
    assert asked[1]["input_ids"].tolist() == [[0, 5, 6, 7, 0]] and asked[1]["speed"].tolist() == [1.0]
    assert asked[1]["style"].shape == (1, 256) and asked[1]["style"][0, 0] == 3 * 256


# ---- The loudspeakers ----

def program(folder: Path, name: str, text: str) -> None:
    file = folder / name
    file.write_text(f"#!/bin/sh\n{text}\n")
    file.chmod(file.stat().st_mode | stat.S_IXUSR)


def test_linux_plays_through_a_pipe_and_takes_the_next_program_if_one_fails(monkeypatch, tmp_path):
    if os.name != "posix":          # its programs only run where there are such programs
        return
    program(tmp_path, "aplay", "exit 1")
    program(tmp_path, "paplay", f"/bin/cat > '{tmp_path}/heard'")
    monkeypatch.setattr(linux.shutil, "which", lambda name: str(tmp_path / name)
                        if (tmp_path / name).exists() else None)
    pieces = [bytes([1]) * 200_000, bytes([2]) * 200_000]
    assert linux.there() and linux.play(iter(pieces), 24_000, lambda: True)
    assert hashlib.sha256((tmp_path / "heard").read_bytes()).digest() == hashlib.sha256(b"".join(pieces)).digest()
    (tmp_path / "paplay").unlink()
    assert not linux.play(iter(pieces), 24_000, lambda: True)


def test_linux_falls_silent_at_once(monkeypatch, tmp_path):
    if os.name != "posix":
        return
    program(tmp_path, "aplay", "exec /bin/sleep 30")
    monkeypatch.setattr(linux.shutil, "which", lambda name: str(tmp_path / name) if name == "aplay" else None)
    silent = threading.Event()
    threading.Timer(0.3, silent.set).start()
    begun = time.monotonic()
    assert linux.play([bytes(4_000_000)], 24_000, lambda: not silent.is_set())
    assert time.monotonic() - begun < 5


def test_a_player_that_wants_files_gets_real_ones_and_none_stays(tmp_path):
    seen, silences = [], []

    def begin(file: Path):
        with wave.open(str(file), "rb") as sound:
            seen.append((sound.getframerate(), sound.getnchannels(), sound.getsampwidth(), sound.getnframes()))
        seen.append(file)
        return lambda: False
    assert shared.by_files([bytes(400), bytes(800)], 24_000, lambda: True, begin, lambda: silences.append(1))
    assert seen[0] == (24_000, 1, 2, 200) and seen[2] == (24_000, 1, 2, 400) and len(silences) == 2
    assert not seen[1].exists() and not seen[1].parent.exists()

    def broken(file: Path):
        raise OSError("no player")
    assert not shared.by_files([bytes(400)], 24_000, lambda: True, broken, lambda: None)


class Track:
    def __init__(self, *how):
        self.how, self.got, self.calls = how, b"", []

    def getState(self):
        return 1

    def write(self, part, start, size, mode):
        taken = min(size, 3000)
        self.got += bytes(part[:taken])
        return taken

    def getPlaybackHeadPosition(self):
        return len(self.got) // 2

    def __getattr__(self, name):
        return lambda *_: self.calls.append(name)


class Java:
    """AudioTrack and TextToSpeech, as far as Karo needs them."""

    def __init__(self, voices=()):
        self.context, self.tracks, self.spoken, self.calls, self.voices = object(), [], [], [], voices
        self.chosen = None

    def find(self, name):
        java = self
        if name.endswith("AudioTrack"):
            class Kind(Track):
                @staticmethod
                def getMinBufferSize(*how):
                    return 4000

                def __init__(self, *how):
                    super().__init__(*how)
                    java.tracks.append(self)
            return Kind
        if name.endswith("Locale"):
            return lambda language, country: Place(language, country)
        if name.endswith("String"):
            return str
        return lambda context, listener: java

    def getVoices(self):
        return Many(self.voices)

    def setVoice(self, chosen):
        self.chosen = chosen.getName()

    def setSpeechRate(self, rate):
        self.calls.append(rate)

    def speak(self, text, mode, more, name):
        self.spoken.append((text, self.chosen))
        return 0

    def isSpeaking(self):
        return False

    def stop(self):
        self.calls.append("stop")

    def shutdown(self):
        self.calls.append("shutdown")


class Many(list):
    def toArray(self):
        return list(self)


class Place:
    def __init__(self, language, country):
        self.getLanguage, self.getCountry = lambda: language, lambda: country


class Android:
    def __init__(self, name, language, country, network=False, features=()):
        self.getName, self.getLocale = lambda: name, lambda: Place(language, country)
        self.isNetworkConnectionRequired, self.getQuality = lambda: network, lambda: 300
        self.getFeatures = lambda: Many(features)


@pytest.fixture
def phone(monkeypatch):
    def with_voices(*voices) -> Java:
        java = Java(voices)
        monkeypatch.setattr(android.api, "ask", lambda question: question(java))
        return java
    return with_voices


def test_a_phone_plays_all_of_it_and_closes_the_track(phone):
    java, sound = phone(), bytes(range(250)) * 100
    assert android.there() and android.play([sound, sound], 24_000, lambda: True)
    track = java.tracks[0]
    assert track.got == sound * 2 and track.how[1] == 24_000 and track.calls[-1] == "release"
    assert android.play([sound], 24_000, lambda: False) and java.tracks[1].got == b""
    assert java.tracks[1].calls[-3:] == ["pause", "flush", "release"]


def test_the_phones_own_voice_never_needs_a_network(phone):
    java = phone(Android("en-us-x-tpf-network", "en", "US", network=True), Android("en-gb-x-rjs-local", "en", "GB"),
                 Android("en-us-x-tpf-local", "en", "US"), Android("hi-in-x-hia-local", "hi", "IN"),
                 Android("hi-in-x-hic-local", "hi", "IN", features=("notInstalled",)))
    own = android.Own()
    assert own.say("Hello.", "en", lambda: True) and own.say("नमस्ते", "hi", lambda: True)
    assert java.spoken == [("Hello.", "en-us-x-tpf-local"), ("नमस्ते", "hi-in-x-hia-local")]
    own.close()
    own.close()
    assert java.calls.count("shutdown") == 1 and not own.say("Hello.", "en", lambda: True)


def test_a_phone_with_only_voices_of_a_server_stays_silent(phone, monkeypatch):
    monkeypatch.setattr(android, "ANSWERS_WITHIN_S", 0.1)
    java = phone(Android("en-us-x-tpf-network", "en", "US", network=True))
    assert not android.Own().say("Hello.", "en", lambda: True) and java.spoken == []


# ---- What the person has chosen ----

def test_the_choices_are_kept_and_a_broken_file_is_the_usual(tmp_path):
    assert voice.saved(tmp_path) == ("auto", "mic")
    voice.save(tmp_path, "hi", "always")
    assert voice.saved(tmp_path) == ("hi", "always")
    for broken in ("", "[]", '{"language": "xx", "replies": 3}', '{"language": "hi"}'):
        (tmp_path / "voice.json").write_text(broken, encoding="utf-8")
        assert voice.saved(tmp_path) == ("auto", "mic"), broken
    with pytest.raises(ValueError, match="unknown choice"):
        voice.save(tmp_path, "fr", "mic")
    assert list(voice.LANGUAGES.values()) == ["Auto (English & Hindi)", "English", "Hindi"]
    assert list(voice.REPLIES.values()) == ["When using mic", "Always", "Muted"]


@pytest.mark.parametrize("replies, by_mic, tapped, speaks", [
    ("mic", True, None, True), ("mic", False, None, False), ("always", False, None, True),
    ("muted", True, None, False), ("mic", False, True, True), ("always", True, False, False),
    ("muted", False, True, True)])
def test_speak_when_spoken_to_and_stay_quiet_when_typed_to(replies, by_mic, tapped, speaks):
    assert voice.wanted(replies, by_mic, tapped) is speaks


class Said:
    """In the place of a voice, for the window."""
    made: list = []

    def __init__(self, language, where, ready, resting):
        self.language, self.ready, self.said, self.closed, self.stopped = language, ready, [], False, False
        self.speaking, self.error, self.heard = True, None, True
        Said.made.append(self)

    def say(self, text):
        self.said.append(text)

    def done(self):
        self.closed = True

    def stop(self):
        self.stopped, self.speaking = True, False

    def wait(self, wait_s=None):
        self.speaking = False

    def proof(self):
        return voice.worst([])


@pytest.fixture
def karo(tmp_path, monkeypatch):
    monkeypatch.setattr(Said, "made", [])
    made = window.Control(tmp_path / "runs", models_folder=tmp_path / "models", speak=Said)
    made.state.chat = [Line("you", "How is it?"), Line("karo", "It is fine.")]
    return made


def test_the_loudspeaker_reads_the_last_answer_and_a_tap_ends_it(karo):
    karo.tap_speaker()
    assert Said.made[0].said == ["It is fine."] and Said.made[0].closed and karo.state.speaking
    karo.tap_speaker()
    assert Said.made[0].stopped and not karo.state.speaking and karo.state.voice is None
    assert karo.look_at_voice() and not karo.look_at_voice()


def test_a_spoken_question_gets_a_spoken_answer_and_a_typed_one_does_not(karo):
    karo._say("It is fine.")
    assert Said.made == [] and not karo.state.speaking
    karo._say("It is fine.", by_mic=True)
    assert len(Said.made) == 1 and karo.state.speaking
    karo._say("And this.", by_mic=True)             # nobody listens to two answers
    assert Said.made[0].stopped and not Said.made[1].stopped


def test_the_settings_reach_the_voice_and_the_microphone(karo):
    karo.set_voice(language="hi")
    assert karo.talk.hindi and voice.saved(karo._folder.parent) == ("hi", "mic")
    karo._say("ठीक", by_mic=True)
    assert Said.made[0].language == "hi"
    karo.set_voice(replies="muted")
    assert Said.made[0].stopped and not karo.state.speaking
    karo._say("ठीक", by_mic=True)
    assert len(Said.made) == 1
    again = window.Control(karo._folder, models_folder=karo._folder, speak=Said)
    assert (again.state.language, again.state.replies, again.talk.hindi) == ("hi", "muted", True)


def test_a_voice_that_is_not_there_is_told_once_and_calmly(karo):
    karo.tap_speaker()
    Said.made[0].speaking = Said.made[0].heard = False
    assert karo.look_at_voice() and karo.state.message == window.NO_VOICE and karo.state.voice is None
    karo._say("It is fine.", by_mic=True)
    Said.made[1].speaking, Said.made[1].error = False, RuntimeError("the pipe broke")
    assert karo.look_at_voice() and karo.state.message == \
        "Karo's voice stopped: the pipe broke. The answer stands here."


def test_leaving_the_app_or_starting_the_microphone_ends_it(karo):
    karo._say("It is fine.", by_mic=True)
    karo.left_the_screen()
    assert Said.made[0].stopped
    karo._say("It is fine.", by_mic=True)
    asyncio.run(karo.fall_silent())
    assert Said.made[1].stopped and not karo.state.speaking


# ---- The better ear for Hindi ----

def test_the_heavy_model_is_only_for_somebody_who_chose_hindi(tmp_path):
    assert dictation.choose_for_hindi(32, phone=False) == dictation.TURBO
    assert dictation.choose_for_hindi(4, phone=False) == dictation.choose_for_hindi(12, phone=True) == dictation.SMALL

    class Models:
        ready = {dictation.BASE}

        def is_ready(self, name):
            return name in self.ready
    models = Models()
    talk = Talk(models, lambda: tmp_path, lambda: False, lambda: True, lambda: dictation.BASE,
                choose_for_hindi=lambda: dictation.TURBO)
    talk.look()
    assert talk.better_for_hindi is None and talk.model == dictation.BASE
    talk.hindi = True
    assert talk.better_for_hindi == dictation.TURBO and talk.model == dictation.BASE        # it works meanwhile
    models.ready.add(dictation.TURBO)
    assert talk.better_for_hindi is None and talk.model == dictation.TURBO
