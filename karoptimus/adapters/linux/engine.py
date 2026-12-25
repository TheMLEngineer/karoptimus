"""llama.cpp on the card, one token at a time, so that the watchdog is asked between two tokens."""

import ctypes
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from karoptimus.adapters.linux.models import CONTEXT

_LOG: list[str] = []
_LISTENER = None    # one for the whole program. The engine keeps calling it, also while it closes


class NoEngine(RuntimeError):
    """llama-cpp-python isn't installed, or it can't use a card."""


@dataclass(frozen=True)
class Answer:
    tokens: tuple[int, ...]
    logprobs: tuple[float, ...]
    first_s: float                  # until the first token
    gaps: tuple[float, ...]         # between two tokens

    @property
    def tok_s(self) -> float:
        return len(self.gaps) / sum(self.gaps)


def _logprob_of_the_best(logits: np.ndarray) -> float:
    """After the clock has stopped: this takes longer than the card needs for a token."""
    return float(-np.log(np.exp(logits.astype(np.float64) - logits.max()).sum()))


class Engine:
    def __init__(self, model: Path, context: int = CONTEXT, layers: int = -1):
        global _LISTENER
        try:
            import llama_cpp
        except ImportError as error:
            raise NoEngine("llama-cpp-python isn't installed") from error
        if _LISTENER is None:
            _LISTENER = llama_cpp.llama_log_callback(lambda level, text, _: _LOG.append(text.decode(errors="replace")))
        llama_cpp.llama_log_set(_LISTENER, ctypes.c_void_p())
        begin = len(_LOG)
        self._llama = llama_cpp.Llama(str(model), n_gpu_layers=layers, n_ctx=context, verbose=False, seed=1)
        self.log = "".join(_LOG[begin:])

    def placement(self) -> tuple[int, int, str]:
        """Layers on the card, all layers, and the name of the chip that holds them."""
        found = re.search(r"offloaded (\d+)/(\d+) layers", self.log)
        used = re.search(r"layer\s+\d+: dev = (\w+)", self.log)
        names = dict(re.findall(r"(\w+\d) \((.+?)\)", self.log)) | dict(re.findall(r"(\w+\d)\s*: (.+?) \(", self.log))
        if not found:
            return 0, 0, "unknown"
        chip = used[1] if used else "unknown"
        return int(found[1]), int(found[2]), names.get(chip, chip)

    def words(self, text: str) -> list[int]:
        return self._llama.tokenize(text.encode())

    def write(self, prompt: str, count: int, go_on: Callable[[], None] = lambda: None,
              wait: float = 0) -> Answer:
        """Always takes the most likely token. `wait` is the planted fault: a real pause, as a share of each step.

        The engine only hands work to the card and returns. The step is over when the card's answer can be read.
        """
        llama = self._llama
        llama.reset()
        tokens, answers, gaps = [], [], []
        start = last = time.perf_counter()
        llama.eval(self.words(prompt))
        for place in range(count + 1):
            logits = np.ctypeslib.as_array(llama._ctx.get_logits(), shape=(llama.n_vocab(),)).copy()
            tokens.append(int(np.argmax(logits)))
            answers.append(logits)
            if wait:
                time.sleep(wait * (time.perf_counter() - last))
            now = time.perf_counter()
            if place == 0:
                first = now - start
            else:
                gaps.append(now - last)
            last = now
            go_on()
            if place < count:
                llama.eval(tokens[-1:])
        return Answer(tuple(tokens), tuple(map(_logprob_of_the_best, answers)), first, tuple(gaps))

    def close(self) -> None:
        self._llama.close()
