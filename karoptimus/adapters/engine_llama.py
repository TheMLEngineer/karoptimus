"""llama.cpp, the AI engine: loads a GGUF model, tells where each layer went, and writes words at temperature 0."""

import ctypes
import mmap
import os
import re
import shutil
import struct
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

MIB = 1024 * 1024


class NoEngine(RuntimeError):
    """The engine isn't installed, or it can't load this model."""


_LOG: list[str] = []
_LISTENER = None


def _listen(library) -> None:
    """The engine tells the placement of the layers only in its log. It has one listener for the whole program and
    calls it at any time, even while closing. So ours is made once and never thrown away."""
    global _LISTENER
    if _LISTENER is None:
        _LISTENER = library.llama_log_callback(lambda level, words, data: _LOG.append(words.decode(errors="replace")))
        library.llama_log_set(_LISTENER, ctypes.c_void_p(0))


class Engine:
    def __init__(self, model: str | Path, n_ctx: int = 1024):
        try:
            import llama_cpp
        except ImportError as error:
            raise NoEngine("llama-cpp-python isn't installed") from error
        self._lib, self.version = llama_cpp, llama_cpp.__version__
        _listen(llama_cpp)
        _LOG.clear()
        try:
            self._model = llama_cpp.Llama(str(model), n_gpu_layers=-1, n_ctx=n_ctx, verbose=False, seed=1,
                                          split_mode=llama_cpp.LLAMA_SPLIT_MODE_NONE, main_gpu=0)
        except ValueError as error:
            raise NoEngine("the engine can't load this model") from error
        self.chip, self.on_card, self.layers, self.card_gb = placement("".join(_LOG))
        self._words = self._model.n_vocab()

    def tokens(self, prompt: str) -> list[int]:
        return self._model.tokenize(prompt.encode(), add_bos=False, special=True)

    def write(self, prompt: str, count: int, go_on: Callable[[], None] = lambda: None,
              pause_s: float = 0) -> tuple[list[int], list[float], float]:
        """Always the likeliest word. Returns the token IDs, their log-probabilities, and tokens per second.

        `pause_s` is the planted fault: a real wait after each token.
        """
        self._model.reset()
        self._model.eval(self.tokens(prompt))
        ids, chances = [], []
        start = time.perf_counter()
        for number in range(count):
            if number % 16 == 0:
                go_on()
            scores = np.ctypeslib.as_array(self._lib.llama_get_logits_ith(self._model.ctx, -1),
                                           shape=(self._words,)).astype(np.float64)
            best = int(scores.argmax())
            top = scores[best]
            ids.append(best)
            chances.append(float(-np.log(np.exp(scores - top).sum())))      # depends on every score, not only the best
            self._model.eval([best])        # goes on after an end mark, so that every run has the same length
            if pause_s:
                time.sleep(pause_s)
        return ids, chances, count / (time.perf_counter() - start)

    def close(self) -> None:
        self._model.close()


def placement(log: str) -> tuple[str | None, int, int, float]:
    """From the engine's log: the chip in use, the layers on it, all layers, and the GB of weights on it."""
    chip = re.search(r"using device \S+ \((.+?)\) \(", log)
    layers = re.search(r"offloaded (\d+)/(\d+) layers", log)
    sizes = re.findall(r"load_tensors:\s+(\S+) model buffer size =\s+([\d.]+) MiB", log)
    on_card = sum(float(size) for place, size in sizes if not place.startswith("CPU"))
    if layers is None:
        raise NoEngine("the engine didn't say where it put the layers")
    return chip and chip[1], int(layers[1]), int(layers[2]), on_card * MIB / 1e9


# ---- The planted fault: a copy of the model in memory with one wrong bit ----

_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_TEXT, _LIST = 8, 9


def tensor_offset(data, wanted: str) -> tuple[int, int, int]:
    """Where one tensor starts in a GGUF file, how many numbers it holds, and its type (0 is FP32)."""
    at = 0

    def take(form: str):
        nonlocal at
        value = struct.unpack_from("<" + form, data, at)[0]
        at += struct.calcsize("<" + form)
        return value

    def words() -> bytes:
        nonlocal at
        length = take("Q")
        at += length
        return bytes(data[at - length:at])

    def skip(kind: int):
        nonlocal at
        if kind == _TEXT:
            words()
        elif kind == _LIST:
            inner, count = take("I"), take("Q")
            if inner in _SIZES:
                at += _SIZES[inner] * count
            else:
                for _ in range(count):
                    skip(inner)
        else:
            at += _SIZES[kind]

    if bytes(data[:4]) != b"GGUF":
        raise NoEngine("not a GGUF file")
    at = 4
    if take("I") not in (2, 3):
        raise NoEngine("unknown GGUF version")
    tensors, pairs = take("Q"), take("Q")
    align, found = 32, None
    for _ in range(pairs):
        name, kind = words(), take("I")
        if name == b"general.alignment":
            align = take("I")
        else:
            skip(kind)
    for _ in range(tensors):
        name = words()
        numbers = 1
        for _ in range(take("I")):
            numbers *= take("Q")
        kind, offset = take("I"), take("Q")
        if name.decode() == wanted:
            found = offset, numbers, kind
    if found is None:
        raise NoEngine(f"no tensor {wanted} in this model")
    return -(-at // align) * align + found[0], found[1], found[2]


class FlippedCopy:
    """The model with one exponent bit flipped, in the machine's memory. The file on the drive stays untouched."""

    def __init__(self, model: Path, number: int = 7, bit: int = 25):
        self._file = os.memfd_create("karoptimus-plant")
        try:
            with model.open("rb") as source, os.fdopen(os.dup(self._file), "wb") as target:
                shutil.copyfileobj(source, target, 1 << 24)
            with mmap.mmap(self._file, 0) as data:
                start, numbers, kind = tensor_offset(data, "output_norm.weight")
                if kind != 0 or number >= numbers:
                    raise NoEngine("the layer for the planted fault isn't plain FP32")
                data[start + 4 * number + bit // 8] ^= 1 << (bit % 8)
        except BaseException:
            os.close(self._file)
            raise
        self.path = f"/proc/self/fd/{self._file}"

    def close(self) -> None:
        os.close(self._file)
