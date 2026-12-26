"""llama.cpp on the card, one token at a time, so that the watchdog is asked between two tokens."""

import ctypes
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from karoptimus.adapters.shared.models import CONTEXT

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
    def __init__(self, model: Path, context: int = CONTEXT, layers: int = -1, kv_kind: str = "F16"):
        """With `layers` 0 the processor does everything, and the card isn't asked for anything.

        Flash attention is asked for by name. Without it long chats take half as long again, and the default of the
        package is off."""
        global _LISTENER
        try:
            import llama_cpp
        except ImportError as error:
            raise NoEngine("llama-cpp-python isn't installed") from error
        if _LISTENER is None:
            _LISTENER = llama_cpp.llama_log_callback(lambda level, text, _: _LOG.append(text.decode(errors="replace")))
        llama_cpp.llama_log_set(_LISTENER, ctypes.c_void_p())
        begin, kind = len(_LOG), getattr(llama_cpp, f"GGML_TYPE_{kv_kind}")
        self._llama = llama_cpp.Llama(str(model), n_gpu_layers=layers, n_ctx=context, verbose=False, seed=1,
                                      offload_kqv=layers != 0, op_offload=layers != 0, flash_attn=True,
                                      type_k=kind, type_v=kind)
        self.log = "".join(_LOG[begin:])
        self._think_less(llama_cpp)
        self.context = context

    def _think_less(self, llama_cpp) -> None:
        """Some models write long thoughts before they answer. Their template has a switch for that, but the package
        doesn't pass it on. So it's set at the top of the template. An answer has a limit, and thoughts fill it."""
        template = self._llama.metadata.get("tokenizer.chat_template", "")
        if "enable_thinking" not in template:
            return
        llama = self._llama
        words = {name: llama._model.token_get_text(token) if token != -1 else ""
                 for name, token in (("eos_token", llama.token_eos()), ("bos_token", llama.token_bos()))}
        llama.chat_handler = llama_cpp.llama_chat_format.Jinja2ChatFormatter(
            "{%- set enable_thinking = false -%}" + template, stop_token_ids=[llama.token_eos()], **words
        ).to_chat_handler()

    @property
    def flash_attn(self) -> bool:
        """What the engine says it does, not what it was asked for. Some models can't, and then it says so."""
        return bool(re.search(r"flash_attn\s*=\s*(?:enabled|1)\b", self.log)) and not re.search(
            r"flash_attn.*(?:forcing off|not compatible|disabled)", self.log)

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

    def write(self, prompt: str | list[int], count: int, go_on: Callable[[], None] = lambda: None,
              wait: float = 0, pauses: dict[int, float] | None = None) -> Answer:
        """Always takes the most likely token. Two planted faults make real pauses: `wait` in every step, as a share of
        it, and `pauses` in single steps, in seconds.

        The engine only hands work to the card and returns. The step is over when the card's answer can be read.
        """
        llama = self._llama
        llama.reset()
        tokens, answers, gaps = [], [], []
        start = last = time.perf_counter()
        words = self.words(prompt) if isinstance(prompt, str) else prompt
        for at in range(0, len(words), 2048):
            llama.eval(words[at:at + 2048])
            go_on()
        for place in range(count + 1):
            logits = np.ctypeslib.as_array(llama._ctx.get_logits(), shape=(llama.n_vocab(),)).copy()
            tokens.append(int(np.argmax(logits)))
            answers.append(logits)
            if wait:
                time.sleep(wait * (time.perf_counter() - last))
            if pauses and place in pauses:
                time.sleep(pauses[place])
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

    def answer(self, messages: list[dict], most: int, go_on: Callable[[], None] = lambda: None,
               say: Callable[[str], None] = lambda piece: None) -> tuple[tuple[int, ...], str]:
        """A chat in the model's own form, always with the most likely token. Returns the tokens and the text."""
        llama, pieces = self._llama, []
        llama.reset()
        begin = None
        for chunk in llama.create_chat_completion(messages, temperature=0.0, seed=42, max_tokens=most, stream=True):
            go_on()
            piece = chunk["choices"][0]["delta"].get("content")
            if piece:
                if begin is None:
                    begin = llama.n_tokens      # the question is in the memory now, the answer comes after it
                pieces.append(piece)
                say(piece)
        end = llama.n_tokens
        return tuple(int(token) for token in llama.input_ids[begin or end:end]), "".join(pieces)

    def follow(self, prompt: str, tokens: tuple[int, ...], go_on: Callable[[], None] = lambda: None) -> np.ndarray:
        """The logits after the prompt and after each of these tokens, whatever this engine itself would have said."""
        llama, found = self._llama, []
        llama.reset()
        llama.eval(self.words(prompt))
        for token in (*tokens, None):
            found.append(np.ctypeslib.as_array(llama._ctx.get_logits(), shape=(llama.n_vocab(),)).astype(np.float64))
            go_on()
            if token is not None:
                llama.eval([token])
        return np.array(found)

    def close(self) -> None:
        self._llama.close()
