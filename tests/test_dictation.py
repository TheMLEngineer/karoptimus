"""Talking to an AI: the engine, the model for this very machine, one recording from the first tap to the words, and the
button's side of it. No microphone and no real model takes part, and the worker is a real process behind the real
closed door. tools/try_microphone.py and tests/test_hardware.py do it for real."""

import asyncio
import importlib.util
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy
import pytest
from conftest import ROOT
from test_gui_state import demo, until_done, window  # noqa: F401
from test_runtimes import cache  # noqa: F401

from app_flet import library as app_library
from app_flet import talk
from app_flet.library import Library, Speeds, kind_of, size_of, told_size
from app_flet.state import DISCOVER, Working
from karoptimus.adapters import here
from karoptimus.adapters.shared import ears
from karoptimus.adapters.shared.microphone import NONE_FOUND, NoMicrophone
from karoptimus.karo.worker import Worker, WorkerDied, WorkerError
from karoptimus.registry.models import installed_companions, installed_models
from karoptimus.runtimes import dictation, manager

RATE = ears.RATE
VOICE = (numpy.sin(numpy.arange(RATE) / 9) * 9000).astype("<i2").tobytes()      # one second that isn't silence


# ---- The engine ----

class Engine:
    """whisper.cpp as far as it's asked. `spoken`: does the detector of voices find one?"""

    def __init__(self, spoken: bool = True, version: bytes = b"1.9.6", code: int = 0, context: int = 7,
                 said: tuple = ((b" Hello", 0.1), (b" there. [BLANK_AUDIO]", 0.2), (b" Thank you.", 0.95))):
        self.calls: list[str] = []

        def answer(name: str, value: object = None):
            def call(*given: object) -> object:
                self.calls.append(name)
                return value(*given) if callable(value) else value
            setattr(self, name, call)
        answer("whisper_version", version)
        answer("whisper_log_set")
        answer("whisper_context_default_params", ears._Opening)
        answer("whisper_full_default_params", lambda way: ears._Listening())
        answer("whisper_init_from_file_with_params", lambda model, how: self._opened(how, context))
        answer("whisper_full", lambda context, how, sound, count: self._full(how, count, code))
        answer("whisper_full_n_segments", len(said))
        answer("whisper_full_lang_id", 0)
        answer("whisper_full_get_segment_text", lambda context, place: said[place][0])
        answer("whisper_full_get_segment_no_speech_prob", lambda context, place: said[place][1])
        answer("whisper_lang_str", b"en")
        answer("whisper_free")
        answer("whisper_vad_default_params", ears._Voices)
        answer("whisper_vad_init_from_file_with_params", 8)
        answer("whisper_vad_segments_from_samples", 9)
        answer("whisper_vad_segments_n_segments", int(spoken))
        answer("whisper_vad_free_segments")
        answer("whisper_vad_free")

    def _opened(self, how, context: int) -> int:
        assert how.use_gpu is False         # the graphics card belongs to the model of the conversation
        return context

    def _full(self, how, count: int, code: int) -> int:
        self.how, self.count, self.stopped = how, count, how.abort(None)
        return code


@pytest.fixture
def engine(monkeypatch):
    def with_answers(**what) -> tuple[Engine, ears.Ears]:
        made = Engine(**what)
        monkeypatch.setattr(ears, "_open", lambda name: made)
        return made, ears.Ears("whisper", Path("model.bin"), Path("voices.bin"))
    return with_answers


def loud(seconds: float = 1.0) -> numpy.ndarray:
    return numpy.sin(numpy.arange(int(RATE * seconds)) / 9) * 0.3


def test_the_words_without_the_remarks_about_sounds(engine):
    made, heard = engine()
    assert heard.hear(loud(), 4) == {"text": "Hello there.", "language": "en"}      # "Thank you." was no speech
    how = made.how
    assert (how.language, how.n_threads, how.no_context, how.translate) == (b"auto", 4, True, False)
    assert not (how.print_progress or how.print_realtime or how.print_special or how.print_timestamps)
    heard.close()
    heard.close()
    assert made.calls.count("whisper_free") == made.calls.count("whisper_vad_free") == 1


@pytest.mark.parametrize("sound", [numpy.zeros(RATE), loud(0.1), numpy.full(RATE, 0.0001)])
def test_a_dead_microphone_costs_no_time_and_invents_no_words(engine, sound):
    made, heard = engine()
    assert heard.hear(sound, 4) == {"text": "", "language": ""} and "whisper_full" not in made.calls


def test_a_sound_without_a_voice_never_reaches_the_model(engine):
    made, heard = engine(spoken=False)
    assert heard.hear(loud(), 4)["text"] == "" and "whisper_full" not in made.calls
    assert made.calls.count("whisper_vad_free_segments") == 1


def test_a_stop_and_an_error_of_the_watchdog_come_through(engine):
    made, heard = engine()
    with pytest.raises(ears.CantHear, match="Stopped"):
        heard.hear(loud(), 4, lambda: False)
    assert made.stopped is True

    def too_hot() -> bool:
        raise RuntimeError("the watchdog")
    with pytest.raises(RuntimeError, match="the watchdog"):
        heard.hear(loud(), 4, too_hot)
    assert made.stopped is True


def test_an_engine_that_is_another_one_or_breaks(engine):
    for version in (b"1.9.7", b"1.9.60", b"1.9.7-dev"):
        with pytest.raises(ears.CantHear, match="version 1.9.[67]"):
            engine(version=version)
    engine(version=b"1.9.6-dev")[1].close()         # the one for the Mac, pinned by its sum like all others
    with pytest.raises(ears.CantHear, match="can't be read"):
        engine(context=0)
    with pytest.raises(ears.CantHear, match="Try it once more"):
        engine(code=-3)[1].hear(loud(), 4)


def test_an_engine_that_is_not_there():
    with pytest.raises(ears.CantHear, match="doesn't start here"):
        ears.Ears(str(ROOT / "no" / "library.so"), Path("x"))


@pytest.mark.parametrize(("said", "left"), [
    (" [BLANK_AUDIO]", ""), ("(wind blowing) So", "So"), ("*coughs* Well, ♪♪ yes", "Well, yes"), ("a  b", "a b")])
def test_only_what_somebody_said(said, left):
    assert ears.only_words(said) == left


def test_which_of_the_two_libraries_suits_a_phone():
    new = "processor : 0\nFeatures\t: fp asimd evtstrm aes asimdhp cpuid asimdrdm asimddp\n"
    assert ears.in_the_app(new) == ears.IN_THE_APP_FAST
    assert ears.in_the_app(new.replace("asimddp", "")) == ears.in_the_app("") == ears.IN_THE_APP


# ---- The model for this machine ----

@pytest.mark.parametrize(("cores", "memory_gb", "phone", "fast", "chosen"), [
    (24, 32.0, False, True, dictation.SMALL), (12, 12.0, False, True, dictation.SMALL),
    (8, 32.0, False, True, dictation.BASE), (16, 8.0, False, True, dictation.BASE),
    (8, 7.8, True, True, dictation.BASE), (8, 3.0, True, True, dictation.TINY), (8, 7.8, True, False, dictation.TINY)])
def test_each_machine_gets_the_model_that_suits_it(cores, memory_gb, phone, fast, chosen):
    assert dictation.choose(cores, memory_gb, phone, fast) == chosen


def test_this_machine_has_one_too_and_a_machine_that_tells_nothing_gets_a_small_one(monkeypatch):
    assert dictation.chosen_here() in dictation.ENTRIES
    monkeypatch.setattr(here, "sensors", lambda: SimpleNamespace(memory_gb=lambda: None))
    monkeypatch.setattr(here.system, "cores", lambda: 1 / 0)
    assert dictation.chosen_here() != dictation.SMALL


def test_every_file_of_a_voice_model_is_pinned_and_the_detector_is_fetched_once(tmp_path):
    for name, entry in dictation.ENTRIES.items():
        model, voices = manager.parts(entry, tmp_path)
        assert entry["id"] == name and entry["license"] == "MIT" and voices.order.url == dictation.VOICES["url"]
        for part in (model, voices):
            assert part.order.url.startswith("https://huggingface.co/gg") and "/resolve/main/" not in part.order.url
            assert len(part.order.sha256) == 64
    assert len({manager.parts(entry, tmp_path)[1].target for entry in dictation.ENTRIES.values()}) == 1
    assert not set(dictation.ENTRIES) & {one["id"] for one in [*installed_models(), *installed_companions()]}


def test_a_button_only_with_an_engine_and_a_way_to_a_microphone(monkeypatch):
    for engine, way in ((True, True), (True, False), (False, True)):
        monkeypatch.setattr(manager, "runs_here", lambda modality, engine=engine: modality == "dictate" and engine)
        monkeypatch.setattr(here, "microphone", lambda way=way: SimpleNamespace(there=lambda: way))
        assert dictation.possible() is (engine and way)


def test_the_library_in_the_phone_app_has_the_name_that_the_app_opens():
    """packaging/build_ears.py builds it, and the pinned release is the same one as on a computer."""
    place = importlib.util.spec_from_file_location("build_ears", ROOT / "packaging/build_ears.py")
    build = importlib.util.module_from_spec(place)
    place.loader.exec_module(build)
    assert set(build.BUILDS["arm64-v8a"]) == {ears.IN_THE_APP, ears.IN_THE_APP_FAST}
    assert set(build.BUILDS["x86_64"]) == {ears.IN_THE_APP}
    config = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert build.VERSION.startswith(ears.VERSION + "+") and f'"karoptimus-ears=={build.VERSION}"' in config
    release = build.VERSION.split("+")[1]
    assert all(f"/{release}/" in one.url for (engine, *_), one in manager.BUILDS.items() if engine == manager.EARS)


# ---- One recording ----

PRETEND = """
import time
from karoptimus.karo import worker
from karoptimus.runtimes import dictation
class Pretend:
    def __init__(self, engine, model, voices):
        if engine == "broken": raise RuntimeError("no engine")
    def about(self): return {"hears": True}
    def close(self): pass
    def hear(self, sound, go_on):
        assert -1 <= sound.min() and sound.max() <= 1
        if len(sound) == 32000: time.sleep(60)
        return {"text": f"{len(sound)} samples", "language": "en"}
worker.serve(dictation.ListenerServer, Pretend)
"""
ENTRY = dictation.ENTRIES[dictation.BASE]


def pretend() -> Worker:
    return Worker((sys.executable, "-c", PRETEND))


def speaks(*pieces: bytes, then: str = "waits"):
    def record(hear, go_on) -> None:
        for piece in pieces:
            hear(piece)
        if then == "breaks":
            raise NoMicrophone(NONE_FOUND)
        while then == "waits" and go_on():
            time.sleep(0.005)
    return record


def recording(*pieces: bytes, then: str = "waits", engine: str = "whisper", tmp: Path = Path()) -> dictation.Recording:
    made = dictation.Recording(ENTRY, tmp, pretend, speaks(*pieces, then=then), lambda: engine)
    made.begin()
    return made


def heard(one: dictation.Recording, seconds: float = 1) -> dictation.Recording:
    until = time.monotonic() + 20
    while (one.seconds < seconds or not one.levels) and time.monotonic() < until:    # the loudness comes last
        time.sleep(0.005)
    assert one.seconds == pytest.approx(seconds)
    return one


def is_over(one: dictation.Recording) -> bool:
    for thread in one._threads:
        thread.join(20)
    return one._worker is None and not one._pieces and not any(thread.is_alive() for thread in one._threads)


def test_a_recording_becomes_words_behind_a_closed_door(tmp_path):
    one = heard(recording(VOICE, tmp=tmp_path))
    assert one.hears and not one.ended and 0.1 < one.levels[-1] < 0.3
    assert one.finish() == "16000 samples" and is_over(one)
    assert one.proof().status == "OK" and one.proof().external_connections == 0
    assert not list(tmp_path.rglob("*"))        # no sound ever becomes a file


def test_a_recording_that_somebody_cancels_leaves_nothing(tmp_path):
    one = heard(recording(VOICE, tmp=tmp_path))
    one.cancel()
    assert is_over(one) and one.finish() == ""


def test_writing_down_can_be_cancelled_too():
    one, ended = heard(recording(VOICE, VOICE), 2), []

    def finish() -> None:
        try:
            ended.append(one.finish())
        except WorkerDied:
            ended.append("died")
    writing = threading.Thread(target=finish)
    writing.start()
    time.sleep(1)
    begun = time.monotonic()
    one.cancel()
    writing.join(20)
    assert ended in ([""], ["died"]) and time.monotonic() - begun < 10 and is_over(one)


def test_a_recording_ends_after_two_minutes():
    one = recording(VOICE * int(dictation.LONGEST_S))
    until = time.monotonic() + 20
    while not one.ended and time.monotonic() < until:
        time.sleep(0.005)
    assert one.ended and one.seconds == dictation.LONGEST_S
    one.cancel()


def test_what_broke_is_told():
    one = recording(then="breaks")
    with pytest.raises(NoMicrophone, match="No microphone was found"):
        one.finish()
    assert is_over(one) and one.ended
    one = heard(recording(VOICE, engine="broken"))
    with pytest.raises(WorkerError, match="no engine"):
        one.finish()
    assert is_over(one)
    assert recording(then="ends").finish() == ""        # not one sound came


# ---- The button's side of it ----

class Pretended:
    """A recording for the button. `then`: what `finish` does."""

    def __init__(self, then: object = "some words", error: Exception | None = None, ended: bool = False):
        self.then, self.error, self.ended, self.hears = then, error, ended, not error
        self.seconds, self.levels, self.calls, self.goes = 3.0, [0.1], [], threading.Event()

    def begin(self) -> None:
        self.calls.append("begin")

    def finish(self) -> str:
        self.calls.append("finish")
        if self.then == "slow":
            assert self.goes.wait(20)
            raise WorkerDied("ended in the middle")
        if isinstance(self.then, Exception):
            raise self.then
        return self.then

    def cancel(self) -> None:
        self.calls.append("cancel")
        self.goes.set()


@pytest.fixture
def button(tmp_path):
    def with_recording(one: Pretended, checking: bool = False) -> talk.Talk:
        models = Library(lambda: tmp_path, Speeds(tmp_path / "speeds.json"), lambda letter: None, tmp_path / "own.json")
        return talk.Talk(models, lambda: tmp_path, lambda: checking, lambda: True, lambda: dictation.TINY,
                         lambda entry, where: one)
    return with_recording


async def speaking(one: talk.Talk, place: str = "karo") -> asyncio.Task:
    task = asyncio.ensure_future(one.listen(place))
    for _ in range(400):
        if one.phase == talk.LISTENING or task.done():
            break
        await asyncio.sleep(0.005)
    return task


def test_one_tap_begins_and_one_tap_ends(button):
    async def go() -> None:
        made = Pretended()
        one = button(made)
        task = await speaking(one)
        assert (one.phase, one.place, one.seconds, one.levels) == (talk.LISTENING, "karo", 3.0, [0.1])
        assert await one.listen("studio/x") == ""       # a second recording never begins beside it
        one.enough()
        assert await task == "some words" and (one.phase, one.place, one.seconds, one.levels) == ("", "", 0.0, [])
        assert made.calls == ["begin", "finish", "cancel"]
    asyncio.run(go())


def test_it_ends_by_itself_when_the_time_is_up(button):
    assert asyncio.run(button(Pretended(ended=True)).listen("karo")) == "some words"


def test_a_field_that_nobody_sees_any_more_is_not_listened_for(button):
    async def go() -> None:
        made = Pretended()
        one = button(made)
        task = await speaking(one)
        one.seen("karo")
        assert one.phase == talk.LISTENING
        one.seen("health")
        assert await task == "" and "finish" not in made.calls and made.calls[-1] == "cancel" and not one.phase
    asyncio.run(go())


def test_leaving_waits_until_nothing_runs_any_more(button):
    async def go() -> None:
        one = button(Pretended("slow"))
        task = await speaking(one)
        one.enough()
        while one.phase != talk.WRITING:
            await asyncio.sleep(0.005)
        one.seen("health")                  # writing goes on, because the microphone is closed already
        assert one.phase == talk.WRITING
        await one.leave()
        assert not one.phase and await task == ""
    asyncio.run(go())


@pytest.mark.parametrize(("made", "kind", "told"), [
    (Pretended(""), ValueError, talk.NO_WORDS), (Pretended(error=NoMicrophone(NONE_FOUND)), NoMicrophone, NONE_FOUND),
    (Pretended(WorkerError("CantHear: Try it once more.")), RuntimeError, "Try it once more."),
    (Pretended(WorkerDied("silent for 90 s")), RuntimeError, talk.STOPPED)])
def test_every_failure_is_one_sentence_and_leaves_the_button_ready(button, made, kind, told):
    async def go() -> None:
        one = button(made)
        task = await speaking(one)
        one.enough()
        with pytest.raises(kind) as raised:
            await task
        assert str(raised.value) == told and not one.phase and "cancel" in made.calls
    asyncio.run(go())


def test_never_during_a_check(button):
    made = Pretended()
    with pytest.raises(ValueError, match="health check is running"):
        asyncio.run(button(made, checking=True).listen("karo"))
    assert not made.calls


def test_a_machine_that_cannot_do_it_gets_no_button(button):
    one = button(Pretended())
    assert not one.possible and one.model == dictation.BASE
    one.look()
    assert one.possible and one.model == dictation.TINY and not one.ready
    one._possible = lambda: 1 / 0
    one.possible = False
    one.look()
    assert not one.possible


def test_a_model_that_is_here_already_is_used(button, monkeypatch):
    one = button(Pretended())
    one.look()
    monkeypatch.setattr(one._library, "is_ready", lambda name: name == dictation.SMALL)
    assert one.model == dictation.SMALL and one.ready


def test_the_line_moves_with_the_voice():
    assert talk.bars([], 4) == [0.0] * 4 and talk.bars([0.0, 1.0], 3) == [0.0, 0.0, 1.0]
    quiet, normal = talk.bars([0.005, 0.05], 2)
    assert 0 < quiet < normal < 1 and len(talk.bars([0.1] * 64, 24)) == 24


def test_new_words_come_behind_the_old_ones():
    assert talk.joined("", "Hello.") == "Hello." and talk.joined("I am hungry. ", "Cook!") == "I am hungry. Cook!"
    assert talk.joined("abc", "def", 5) == "abc d"


# ---- In the app ----

def test_a_voice_model_has_no_card_and_no_open_button_but_can_be_uninstalled(tmp_path, cache):  # noqa: F811
    models = Library(lambda: tmp_path, Speeds(tmp_path / "speeds.json"), lambda letter: None, tmp_path / "own.json",
                     runs=lambda modality: True)
    assert set(dictation.ENTRIES) <= set(models.entries) and kind_of(ENTRY) == "audio"
    for part in manager.parts(ENTRY, tmp_path):
        with part.target.open("wb") as file:
            file.truncate(part.order.size)
    (one,) = models.installed()
    assert (one.name, one.kind, one.can_open, one.note) == (dictation.BASE, "audio", False,
                                                           "The microphone uses this one")
    assert models.delete(dictation.BASE) >= size_of(ENTRY) and not models.installed()
    assert not list(tmp_path.glob("ggml*"))


@pytest.mark.parametrize(("size", "told"), [(0, "0 MB"), (400, "1 MB"), (60_592_723, "61 MB"), (491_400_032, "491 MB"),
                                            (999_999_999, "1.0 GB"), (9_001_752_960, "9.0 GB")])
def test_sizes_for_people(size, told):
    assert told_size(size) == told


def test_what_the_window_says_when_the_microphone_is_ready(window):  # noqa: F811
    letter = {"kind": "got", "name": dictation.BASE, "status": "ok", "detail": ""}
    window.mail.put(letter)
    window.deliver()
    assert "beside the message field" in window.state.message
    window.state.message, window.state.space = "", "karo"
    window.mail.put(letter)
    window.deliver()
    assert window.state.message == ""           # the card there says it


def test_the_card_of_the_microphone_puts_the_keyboard_of_a_phone_away():
    """Both have no room on a phone. Another control takes the cursor, and Android closes the keyboard."""
    text = (ROOT / "app_flet" / "microphone.py").read_text(encoding="utf-8")
    offers = text.split("if not self.talk.ready:")[1].split("return")[0]
    assert "if ON_PHONE:" in offers and "await self.button.focus()" in offers


def test_the_places_of_the_window(window):  # noqa: F811
    assert window.place == "health"
    window.show("studio")
    assert window.place == f"studio/{DISCOVER}"
    window.state.studio = "some-model"
    assert window.place == "studio/some-model"
    window.show("karo")
    assert window.place == "karo"


def test_a_check_a_phone_that_goes_dark_and_the_end_of_the_window_close_the_microphone(window, monkeypatch):  # noqa: F811
    asked = []

    async def leave() -> None:
        asked.append("leave")
    monkeypatch.setattr(window.talk, "leave", leave)
    monkeypatch.setattr(window.talk, "cancel", lambda: asked.append("cancel"))
    monkeypatch.setattr(window.talk, "close", lambda: asked.append("close"))
    asyncio.run(window.run("l1"))
    until_done(window)
    window.left_the_screen()
    window.close()
    assert asked == ["leave", "cancel", "close"]
    window.state.working = Working("run", "Quick Check", level="l1")
    assert window.talk._checking()
    window.state.working = None
    assert not window.talk._checking()


def test_the_list_of_the_app_holds_every_model():
    assert set(app_library.whole_list()) == {one["id"] for one in [*installed_models(), *installed_companions()]} | set(
        dictation.ENTRIES)
