"""llama.cpp on the card, one token at a time, so that the watchdog is asked between two tokens."""

import base64
import contextlib
import ctypes
import mimetypes
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from karoptimus.adapters.here import system
from karoptimus.adapters.shared.models import CONTEXT

CHUNK = 512 if system.PROCESSES else 256      # tokens of a question between two looks at the Stop button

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


class _Enough(Exception):
    """Somebody has stopped the answer."""


class Engine:
    _seeing = None          # the handler for photos, if the model has eyes

    def __init__(self, model: Path, context: int = CONTEXT, layers: int = -1, kv_kind: str = "F16",
                 eyes: Path | None = None, chunk: int = CHUNK):
        """With `layers` 0 the processor does everything, and the card isn't asked for anything.

        Flash attention is asked for by name. Without it long chats take half as long again, and the default of the
        package is off. `eyes` is the second file of a model that reads photos. A question is read in chunks of
        `chunk` tokens, and between two of them somebody may stop it."""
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
                                      type_k=kind, type_v=kind, n_batch=chunk)
        self._between: Callable[[], None] = lambda: None
        self._read_in_chunks(chunk)
        self.log = "".join(_LOG[begin:])
        self._template = self._llama.metadata.get("tokenizer.chat_template", "")
        self._think_less(llama_cpp)
        if eyes:
            from llama_cpp.llama_chat_format import MTMDChatHandler
            self._seeing = MTMDChatHandler(clip_model_path=str(eyes), verbose=False)
        self.context = context

    def _read_in_chunks(self, chunk: int) -> None:
        whole = self._llama.eval

        def read(tokens) -> None:
            for at in range(0, len(tokens), chunk):
                if at:
                    self._between()
                whole(tokens[at:at + chunk])
        self._llama.eval = read

    def _think_less(self, llama_cpp, think: bool = False) -> None:
        """Some models write long thoughts before they answer. Their template has a switch for that, but the package
        doesn't pass it on. So it's set at the top of the template. An answer has a limit, and thoughts fill it."""
        template, llama = self._template, self._llama
        self.thinks = "think>" in template and "enable_thinking" not in template
        self.may_think, self._thinking, self._begins_thinking = "enable_thinking" in template, think, False
        if not template:
            return
        words = {name: llama._model.token_get_text(token) if token != -1 else ""
                 for name, token in (("eos_token", llama.token_eos()), ("bos_token", llama.token_bos()))}
        if self.may_think:
            template = f"{{%- set enable_thinking = {str(think).lower()} -%}}" + template
            llama.metadata["tokenizer.chat_template"] = template        # the handler for photos reads it from there
        form = llama_cpp.llama_chat_format.Jinja2ChatFormatter(template, stop_token_ids=[llama.token_eos()], **words)
        # Some templates write the first sign themselves, so it never stands in the answer.
        with contextlib.suppress(Exception):        # a template may refuse this question, and then nobody knows
            asked = form(messages=[{"role": "user", "content": "Hi"}]).prompt
            self._begins_thinking = asked.rstrip().endswith("<think>")
        if self.may_think:
            llama.chat_handler = form.to_chat_handler()

    @contextlib.contextmanager
    def _looking(self, messages: list[dict]) -> Iterator[None]:
        """The handler for photos forgets the conversation at every question. So it's only asked if there is a photo."""
        if self._seeing is None or not any(message.get("photos") for message in messages):
            yield
            return
        llama, usual = self._llama, self._llama.chat_handler
        llama.chat_handler = self._seeing
        try:
            yield
        finally:
            llama.chat_handler = usual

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
               say: Callable[[str], None] = lambda piece: None, fresh: bool = True) -> tuple[tuple[int, ...], str]:
        """A chat in the model's own form, always with the most likely token. Returns the tokens and the text.
        A test begins `fresh`, so every run does the same work. A conversation doesn't: what the model has read once,
        such as a whole report, isn't read again for the next question."""
        llama, pieces = self._llama, []
        if fresh:
            llama.reset()
        begin, self._between = None, go_on
        try:
            for chunk in llama.create_chat_completion(messages, temperature=0.0, seed=42, max_tokens=most,
                                                      stream=True):
                go_on()
                piece = chunk["choices"][0]["delta"].get("content")
                if piece:
                    if begin is None:
                        begin = llama.n_tokens      # the question is in the memory now, the answer comes after it
                    pieces.append(piece)
                    say(piece)
        finally:
            self._between = lambda: None
        end = llama.n_tokens
        return tuple(int(token) for token in llama.input_ids[begin or end:end]), "".join(pieces)

    def _with_room(self, messages: list[dict], most: int) -> list[dict]:
        """The newest turns that fit in front of an answer. The first message stays if it's an instruction."""
        def size(message: dict) -> int:
            return len(self.words(message["content"])) + 16 + 1500 * len(message.get("photos", ()))
        head = messages[:1] if messages[0]["role"] == "system" else []
        left = self.context - most - sum(map(size, head))
        kept: list[dict] = []
        for message in reversed(messages[len(head):]):
            left -= size(message)
            if left < 0 and kept:
                break
            kept.insert(0, message)
        while len(kept) > 1 and kept[0]["role"] != "user":
            kept.pop(0)
        return head + kept

    @staticmethod
    def _seen(message: dict) -> dict:
        """A message with photos in the form that the package wants: each photo inside of it, never an address."""
        if not message.get("photos"):
            return {"role": message["role"], "content": message["content"]}
        photos = [{"type": "image_url", "image_url": {"url": f"data:{mimetypes.guess_type(photo)[0] or 'image/png'};"
                   f"base64,{base64.b64encode(Path(photo).read_bytes()).decode()}"}} for photo in message["photos"]]
        return {"role": message["role"], "content": [*photos, {"type": "text", "text": message["content"]}]}

    def chat(self, messages: list[dict], most: int, say: Callable[[str], None] = lambda piece: None,
             go_on: Callable[[], bool] = lambda: True, temperature: float = 0.7, think: bool = False) -> dict:
        """A free conversation. `go_on` may end it early. What the memory still knows of the turns before isn't
        calculated again."""
        if self.may_think and think != self._thinking:
            import llama_cpp
            self._think_less(llama_cpp, think)
        most = min(most, self.context // 2)
        pieces, first, last, begin, why = [], None, None, time.perf_counter(), "stop"
        if self._begins_thinking:
            pieces.append("<think>")
            say(pieces[0])
        kept = self._with_room(messages, most)
        with self._looking(kept):       # the handler is chosen here, once, before the first word
            stream = self._llama.create_chat_completion(
                [self._seen(message) for message in kept], temperature=temperature, top_p=0.9, max_tokens=most,
                stream=True)
        count = 0

        def between() -> None:
            if not go_on():
                raise _Enough
        self._between = between
        try:
            for chunk in stream:
                between()
                choice = chunk["choices"][0]
                why = choice.get("finish_reason") or why
                if piece := choice["delta"].get("content"):
                    last = time.perf_counter()
                    first = first or last
                    count += 1
                    pieces.append(piece)
                    say(piece)
        except _Enough:
            why = "stopped"
            stream.close()
        finally:
            self._between = lambda: None
        return {"text": "".join(pieces), "tokens": count, "why": why,
                "first_s": (first or time.perf_counter()) - begin,
                "tok_s": (count - 1) / (last - first) if count > 1 and last > first else None}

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
