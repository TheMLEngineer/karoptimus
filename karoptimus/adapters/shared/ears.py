"""whisper.cpp writes down what somebody says: 16,000 samples a second in, text out. On the processor only.

This talks to its library directly, because a phone may start no other program and because the sound never has to become
a file that way. The library is the one of the release that manager.py pins (whisper.h of that release is the source of
the layouts below), and on a phone it's part of the app. Another release needs a new look at them, so the version is
compared before anything else is asked.
"""

import ctypes
import os
import re
from collections.abc import Callable
from ctypes import POINTER, c_bool, c_char_p, c_float, c_int, c_size_t, c_void_p
from pathlib import Path

import numpy

VERSION = "1.9.6"
RATE = 16_000               # samples a second. Whisper knows no other
IN_THE_APP = "libkaroptimus_ears.so"            # on phones
IN_THE_APP_FAST = "libkaroptimus_ears_fast.so"  # the same for chips since 2018
FAST_CHIP = {"asimddp", "asimdhp"}
NO_SPEECH = 0.8             # above it, the model itself says that nobody has spoken
FRAME = RATE // 50          # 20 ms
DEAD = 0.0005               # of full scale. A microphone that hears a silent room says more than that
LEAST_S = 0.3
VOICE = 0.35                # how sure the detector of voices must be


class CantHear(RuntimeError):
    """The library or the model isn't usable. The sentence is for the person."""


class _Heads(ctypes.Structure):
    _fields_ = [("count", c_size_t), ("heads", c_void_p)]


class _Opening(ctypes.Structure):
    """whisper_context_params"""
    _fields_ = [("use_gpu", c_bool), ("flash_attn", c_bool), ("gpu_device", c_int), ("dtw_token_timestamps", c_bool),
                ("dtw_aheads_preset", c_int), ("dtw_n_top", c_int), ("dtw_aheads", _Heads), ("dtw_mem_size", c_size_t)]


class _Voices(ctypes.Structure):
    """whisper_vad_params"""
    _fields_ = [("threshold", c_float), ("min_speech_duration_ms", c_int), ("min_silence_duration_ms", c_int),
                ("max_speech_duration_s", c_float), ("speech_pad_ms", c_int), ("samples_overlap", c_float)]


class _Detector(ctypes.Structure):
    """whisper_vad_context_params"""
    _fields_ = [("n_threads", c_int), ("use_gpu", c_bool), ("gpu_device", c_int)]


_GO_ON = ctypes.CFUNCTYPE(c_bool, c_void_p)
_SAID = ctypes.CFUNCTYPE(None, c_int, c_char_p, c_void_p)


class _Listening(ctypes.Structure):
    """whisper_full_params"""
    _fields_ = [
        ("strategy", c_int), ("n_threads", c_int), ("n_max_text_ctx", c_int), ("offset_ms", c_int),
        ("duration_ms", c_int), ("translate", c_bool), ("no_context", c_bool), ("no_timestamps", c_bool),
        ("single_segment", c_bool), ("print_special", c_bool), ("print_progress", c_bool), ("print_realtime", c_bool),
        ("print_timestamps", c_bool), ("token_timestamps", c_bool), ("thold_pt", c_float), ("thold_ptsum", c_float),
        ("max_len", c_int), ("split_on_word", c_bool), ("max_tokens", c_int), ("debug_mode", c_bool),
        ("audio_ctx", c_int), ("tdrz_enable", c_bool), ("suppress_regex", c_char_p), ("initial_prompt", c_char_p),
        ("carry_initial_prompt", c_bool), ("prompt_tokens", c_void_p), ("prompt_n_tokens", c_int),
        ("language", c_char_p), ("detect_language", c_bool), ("suppress_blank", c_bool), ("suppress_nst", c_bool),
        ("temperature", c_float), ("max_initial_ts", c_float), ("length_penalty", c_float),
        ("temperature_inc", c_float), ("entropy_thold", c_float), ("logprob_thold", c_float),
        ("no_speech_thold", c_float), ("best_of", c_int), ("beam_size", c_int), ("patience", c_float),
        ("new_segment", c_void_p), ("new_segment_data", c_void_p), ("progress", c_void_p),
        ("progress_data", c_void_p), ("encoder_begin", c_void_p), ("encoder_begin_data", c_void_p),
        ("abort", _GO_ON), ("abort_data", c_void_p), ("logits_filter", c_void_p), ("logits_filter_data", c_void_p),
        ("grammar_rules", c_void_p), ("n_grammar_rules", c_size_t), ("i_start_rule", c_size_t),
        ("grammar_penalty", c_float), ("vad", c_bool), ("vad_model_path", c_char_p), ("vad_params", _Voices)]


@_SAID
def _silent(level: int, text: bytes, data: int) -> None:
    """The library would write into the lines between two processes."""


def in_the_app(told: str | None = None) -> str:
    """Which of the two libraries of the phone app suits this chip. `told` is /proc/cpuinfo."""
    if told is None:
        try:
            told = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
        except OSError:
            told = ""
    found = re.search(r"^Features\s*:(.*)$", told, re.MULTILINE)
    return IN_THE_APP_FAST if found and set(found[1].split()) >= FAST_CHIP else IN_THE_APP


def _open(library: str) -> ctypes.CDLL:
    """`library` is a path, or a name alone for the one inside the phone app."""
    folder = Path(library).parent
    if not Path(library).is_absolute():
        return ctypes.CDLL(library)
    if os.name == "nt":
        os.add_dll_directory(str(folder))
    helpers = [folder / name for name in (("ggml-base.dll", "ggml.dll") if os.name == "nt" else
                                          ("libggml-base.so.1", "libggml.so.1")) if (folder / name).is_file()]
    opened = [ctypes.CDLL(str(path), mode=ctypes.RTLD_GLOBAL) for path in helpers]
    if opened:                  # one library for each kind of processor. The engine takes the fastest that runs here
        load = opened[-1].ggml_backend_load_all_from_path
        load.restype, load.argtypes = None, [c_char_p]
        load(os.fsencode(folder))
    return ctypes.CDLL(library)


def loudness(sound: numpy.ndarray) -> numpy.ndarray:
    """Of every 20 ms, where 1 is the loudest that a microphone can say."""
    count = len(sound) // FRAME
    return numpy.sqrt(numpy.square(sound[:count * FRAME].reshape(count, FRAME)).mean(axis=1)) if count else \
        numpy.zeros(0, numpy.float32)


def is_dead(sound: numpy.ndarray) -> bool:
    """Nothing at all: a microphone that is switched off, muted, or not allowed. Is there a voice in a sound? That's
    for the detector of voices to say. A rule about loudness would throw quiet speakers away."""
    return len(sound) < LEAST_S * RATE or float(loudness(sound).max()) < DEAD


_NO_WORDS = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[♪♫]+")


def only_words(text: str) -> str:
    """Without [BLANK_AUDIO], (music) and the like. That's what the model says about sounds, and nobody said it."""
    return " ".join(_NO_WORDS.sub(" ", text).split())


class Ears:
    def __init__(self, library: str, model: Path, voices: Path | None = None):
        try:
            self._lib = _open(library)
        except OSError as error:
            raise CantHear(f"The engine for speech doesn't start here: {error}"[:300]) from error
        self._kinds()
        version = self._lib.whisper_version().decode("ascii", "replace")
        if version.removesuffix("-dev") != VERSION:     # the makers' own library for the Mac calls itself "-dev"
            raise CantHear(f"The engine for speech is version {version}, and this app knows {VERSION}")
        self._lib.whisper_log_set(_silent, None)
        how = self._lib.whisper_context_default_params()
        how.use_gpu = False
        self._detector = None
        self._context = self._lib.whisper_init_from_file_with_params(os.fsencode(model), how)
        if self._context and voices:
            self._detector = self._lib.whisper_vad_init_from_file_with_params(os.fsencode(voices),
                                                                             _Detector(2, False, 0))
        if not self._context or (voices and not self._detector):
            self.close()
            raise CantHear("The voice model can't be read. Uninstall it in AI Studio, then get it again.")

    def _kinds(self) -> None:
        lib = self._lib
        for name, result, *kinds in (
                ("whisper_version", c_char_p), ("whisper_log_set", None, _SAID, c_void_p),
                ("whisper_context_default_params", _Opening), ("whisper_full_default_params", _Listening, c_int),
                ("whisper_init_from_file_with_params", c_void_p, c_char_p, _Opening),
                ("whisper_full", c_int, c_void_p, _Listening, POINTER(c_float), c_int),
                ("whisper_full_n_segments", c_int, c_void_p), ("whisper_full_lang_id", c_int, c_void_p),
                ("whisper_full_get_segment_text", c_char_p, c_void_p, c_int),
                ("whisper_full_get_segment_no_speech_prob", c_float, c_void_p, c_int),
                ("whisper_lang_str", c_char_p, c_int), ("whisper_free", None, c_void_p),
                ("whisper_vad_default_params", _Voices),
                ("whisper_vad_init_from_file_with_params", c_void_p, c_char_p, _Detector),
                ("whisper_vad_segments_from_samples", c_void_p, c_void_p, _Voices, POINTER(c_float), c_int),
                ("whisper_vad_segments_n_segments", c_int, c_void_p), ("whisper_vad_free_segments", None, c_void_p),
                ("whisper_vad_free", None, c_void_p)):
            function = getattr(lib, name)
            function.restype, function.argtypes = result, kinds

    def _somebody_spoke(self, sound: numpy.ndarray) -> bool:
        """Whisper invents words for a recording without any, so it doesn't get one. Nothing is cut out of the others:
        that would cost a quiet first word."""
        if self._detector is None:
            return True
        how = self._lib.whisper_vad_default_params()
        how.threshold = VOICE
        found = self._lib.whisper_vad_segments_from_samples(self._detector, how,
                                                            sound.ctypes.data_as(POINTER(c_float)), len(sound))
        if not found:
            return True                 # the detector broke. Then the model decides alone
        try:
            return self._lib.whisper_vad_segments_n_segments(found) > 0
        finally:
            self._lib.whisper_vad_free_segments(found)

    def hear(self, sound: numpy.ndarray, threads: int, go_on: Callable[[], bool] = lambda: True) -> dict:
        """`sound`: numbers from -1 to 1. An empty text means that nobody has said a word."""
        sound = numpy.ascontiguousarray(sound, numpy.float32)
        if is_dead(sound) or not self._somebody_spoke(sound):
            return {"text": "", "language": ""}
        how = self._lib.whisper_full_default_params(0)
        how.print_progress = how.print_realtime = how.print_timestamps = how.print_special = False
        how.no_context, how.suppress_nst, how.language, how.n_threads = True, True, b"auto", threads
        broken: list[BaseException] = []

        def enough(_: int) -> bool:
            """Asked by the engine again and again. An error in here would vanish, so it's kept for later."""
            try:
                return bool(broken) or not go_on()
            except BaseException as error:
                broken.append(error)
                return True
        how.abort = _GO_ON(enough)
        code = self._lib.whisper_full(self._context, how, sound.ctypes.data_as(POINTER(c_float)), len(sound))
        if broken:
            raise broken[0]
        if not go_on():
            raise CantHear("Stopped")
        if code:
            raise CantHear("The engine for speech stopped before it was done. Try it once more.")
        said = [self._lib.whisper_full_get_segment_text(self._context, place).decode("utf-8", "replace")
                for place in range(self._lib.whisper_full_n_segments(self._context))
                if self._lib.whisper_full_get_segment_no_speech_prob(self._context, place) < NO_SPEECH]
        language = self._lib.whisper_lang_str(self._lib.whisper_full_lang_id(self._context))
        return {"text": only_words("".join(said)), "language": language.decode("ascii") if language else ""}

    def close(self) -> None:
        if self._detector:
            self._lib.whisper_vad_free(self._detector)
            self._detector = None
        if self._context:
            self._lib.whisper_free(self._context)
            self._context = None
