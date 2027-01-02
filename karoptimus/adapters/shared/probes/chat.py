"""Longer talks with the model: against the processor, fresh starts, long chats, pauses, and four people at once."""

import http.client
import json
import os
import secrets
import shutil
import socket
import statistics
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.process import reap
from karoptimus.adapters.shared import exam
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.crew import pause
from karoptimus.adapters.shared.engine import Answer, Engine
from karoptimus.adapters.shared.probes.ai import OTHER, PROMPT, shares
from karoptimus.adapters.shared.probes.drive import flipped_copy, room_for_a_copy
from karoptimus.engine import roofline


def kl(right: np.ndarray, other: np.ndarray) -> float:
    """How far the chances of the next word are apart, in nats, as the mean of all steps. NaN stays NaN."""
    def logs(logits: np.ndarray) -> np.ndarray:
        shifted = logits - logits.max(axis=1, keepdims=True)
        return shifted - np.log(np.exp(shifted).sum(axis=1, keepdims=True))
    p, q = logs(right), logs(other)
    return float((np.exp(p) * (p - q)).sum(axis=1).mean())


@probe("AI-03")
def the_right_answer(bench: Bench) -> Found:
    """The processor says 48 words. The card must give the same chances at each step, KL(card || processor)."""
    room_for_a_copy(bench, bench.model())
    go_on = bench.run.go_on
    slow = Engine(bench.model(), layers=0)
    try:
        words = slow.write(PROMPT, 48, go_on).tokens
        known = slow.follow(PROMPT, words, go_on)
    finally:
        slow.close()
    packed = "q4" in bench.model_name().lower()
    sort = "a compressed model, because no uncompressed one is here" if packed else "the model"
    return against(bench, words, known, f"{len(words) + 1} steps, card against processor, {sort}")


def against(bench: Bench, words: tuple[int, ...], known: np.ndarray, coverage: str) -> Found:
    """The engine follows the same words, first as it is and then with one flipped bit in the model."""
    header, go_on = bench.header(), bench.run.go_on
    clean = kl(bench.engine().follow(PROMPT, words, go_on), known)
    name = "output_norm.weight"
    if name not in header.tensors:
        raise NotChecked("NO_SENSOR", "this model has no layer whose weights can be changed for the planted fault")
    # Not the highest exponent bit: that one can turn the whole answer into NaN, and a NaN has no distance to compare
    with flipped_copy(bench, bench.model(), header.tensors[name][0], 28) as flipped:
        broken = Engine(flipped)
        try:
            planted = kl(broken.follow(PROMPT, words, go_on), known)
        finally:
            broken.close()
    return Found(Measurement([metric("kl_planted", planted, "nats", 6), metric("kl_clean", clean, "nats", 6),
                              metric("kl_separation", planted / max(clean, 1e-6), "ratio", 1)], 1, coverage),
                 Measurement([metric("kl_divergence", clean, "nats", 6)], 2, coverage))


def held_gb(card) -> float | None:
    """What the card's memory holds now. With one memory for all, only the chip's own counter tells its share."""
    if card.shares_memory:
        return card.look()[0].get("mem_used_gb")
    free, total = card.memory_gb()
    return total - free


@probe("AI-04")
def fresh_starts(bench: Bench, tokens: int = 128) -> Found:
    """The shared engine stays loaded. Each round loads the model once more beside it, asks, and unloads."""
    bench.engine()
    bench.ai_memory_gb()        # says it if nobody can tell
    go_on, rounds = bench.run.go_on, max(4, round(bench.lasting(20)))

    def one(late_s: float = 0) -> Answer:
        engine = Engine(bench.model())
        try:
            return engine.write(PROMPT, tokens, go_on, pauses={0: late_s} if late_s else None)
        finally:
            engine.close()
    one()       # the first round also fills the caches of the system
    pause(1, go_on)
    before = bench.ai_held_gb()
    answers = [one() for _ in range(rounds)]
    pause(1, go_on)
    after = bench.ai_held_gb()
    back = None if before is None or after is None else after - before < 0.1
    late = one(9 * statistics.median(answer.first_s for answer in answers))

    def measured(found: list[Answer]) -> Measurement:
        speeds, firsts = [answer.tok_s for answer in found], [answer.first_s * 1000 for answer in found]
        speed, first = statistics.median(speeds), statistics.median(firsts)
        return Measurement([metric("speed_spread", (max(speeds) - min(speeds)) / speed, "ratio", 3),
                            metric("tok_s_range", max(speeds) - min(speeds), "tok/s", 1),
                            metric("tok_s_median", speed, "tok/s", 1),
                            metric("ttft_spread", (max(firsts) - min(firsts)) / first, "ratio", 3),
                            metric("ttft_range_ms", max(firsts) - min(firsts), "ms", 2),
                            metric("ttft_median_ms", first, "ms", 2),
                            metric("memory_back", back, "bool")], rounds,
                           f"{len(found)} times loaded, asked for {tokens} tokens and unloaded")
    return Found(measured([*answers[:-1], late]), measured(answers))


@probe("AI-05")
def long_chat(bench: Bench) -> Found:
    """The forecast knows only the short chat. The long one then tells how fast the chat memory is really read, and
    the history keeps that for later forecasts."""
    free = bench.ai_memory_gb()[0]
    header, go_on = bench.header(), bench.run.go_on
    context = min(bench.chat_tokens, header.fact(".context_length"))
    kv_gb = header.cache_bytes(context) / 1e9
    if kv_gb + header.file_bytes / 1e9 + 0.5 > free:
        raise NotChecked("LOW_MEMORY", f"a chat of {context} tokens doesn't fit into {free:.1f} GB")
    gb_s = bench.run.values.get("vram_gb_s") or bench.card().copy_gb_s()
    short = bench.engine()
    short.write(OTHER, 32, go_on)
    first = statistics.median(short.write(OTHER, 128, go_on).tok_s for _ in range(3))
    few = header.shape.load(len(short.words(OTHER)) + 64, short.flash_attn)
    machine = roofline.calibrate(first, gb_s, few, bench.on_card, short.flash_attn)
    engine = bench.engine_kind(bench.model(), context=context)
    try:
        left = bench.ai_memory_gb()[0]
        on_card, layers, _ = engine.placement()
        piece = engine.words(OTHER + " ")
        text = (piece * (context // len(piece) + 1))[:context - 300]
        engine.write(text[:64], 32, go_on)
        speed, flash = engine.write(text, 256, go_on).tok_s, engine.flash_attn
    finally:
        engine.close()
    many = header.shape.load(len(text) + 128, flash)    # only what is really in the chat, not the room for it
    plan = roofline.forecast(machine, many)
    bench.run.values[f"eta_kv {bench.model_name()}"] = roofline.refine(machine, (few, first), (many, speed)).eta_kv

    def measured(kv: float, tok_s: float) -> Measurement:
        return Measurement([metric("forecast_ratio", tok_s / plan.forecast_tok_s, "ratio", 3),
                            metric("tok_s", tok_s, "tok/s", 1),
                            metric("forecast_tok_s", plan.forecast_tok_s, "tok/s", 1),
                            metric("on_card", on_card == layers and left + kv_gb - kv > 0, "bool"),
                            metric("kv_gb", kv, "GB", 3), metric("context_tokens", len(text) + 256, "count"),
                            *shares(machine, flash)], 3,
                           f"256 tokens after a chat of {len(text)}")
    return Found(measured(left + kv_gb + 4, speed), measured(kv_gb, speed))


@probe("AI-06")
def longest_pause(bench: Bench) -> Found:
    engine, go_on = bench.engine(), bench.run.go_on

    def measured(answer: Answer) -> Measurement:
        return Measurement([metric("longest_gap_s", max(answer.gaps), "s", 4),
                            metric("p99_gap_s", float(np.percentile(answer.gaps, 99)), "s", 4)], 3,
                           f"the gaps between {len(answer.gaps) + 1} tokens")
    return Found(measured(engine.write(PROMPT, 32, go_on, pauses={9: 2.0})),
                 measured(engine.write(PROMPT, 1500, go_on)))


class LlamaServer:
    """llama.cpp's own server, if it's installed: one set of weights and a slot for each person, on 127.0.0.1 only.

    Every program of this computer can reach that address. So each start has its own random key, and it travels in the
    environment: arguments stand in the list of processes, where everybody reads them."""

    def __init__(self, command: list[str], model: Path, people: int, go_on: Callable[[], None], context: int = 512):
        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]
        self._go_on, self.key = go_on, secrets.token_urlsafe(32)
        self._command = [*command, "--model", str(model), "--host", "127.0.0.1", "--port", str(self.port),
                         "--parallel", str(people), "--ctx-size", str(people * context), "--n-gpu-layers", "99"]

    def __enter__(self) -> "LlamaServer":
        self._process = subprocess.Popen(self._command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, env=os.environ | {"LLAMA_API_KEY": self.key})
        try:
            end = time.monotonic() + 60
            while not self._ready():
                if self._process.poll() is not None or time.monotonic() > end:
                    raise NotChecked("NO_ADAPTER", "llama-server doesn't start with this model")
                pause(0.1, self._go_on)
        except BaseException:
            self.__exit__()
            raise
        return self

    def _ready(self) -> bool:
        line = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            line.request("GET", "/health")
            return line.getresponse().status == 200
        except (OSError, http.client.HTTPException):
            return False
        finally:
            line.close()

    def __exit__(self, *_: object) -> None:
        self._process.terminate()
        try:
            self._process.wait(10)
        except subprocess.TimeoutExpired:
            reap(self._process)


def ask(port: int, tokens: int, wait_s: float, key: str = "") -> float | None:
    """Tokens per second of a complete answer, or nothing."""
    start = time.perf_counter()
    line = http.client.HTTPConnection("127.0.0.1", port, timeout=wait_s)
    try:
        line.request("POST", "/completion", json.dumps(
            {"prompt": PROMPT, "n_predict": tokens, "ignore_eos": True, "temperature": 0, "cache_prompt": False}),
            {"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
        answer = line.getresponse()
        said = json.loads(answer.read())["tokens_predicted"] if answer.status == 200 else 0
        return tokens / (time.perf_counter() - start) if said == tokens else None
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return None
    finally:
        line.close()


def ask_all(ports: list[int], tokens: int, wait_s: float, go_on: Callable[[], None], key: str = "") -> Measurement:
    """Everybody asks in the same moment."""
    speeds: dict[int, float | None] = {}
    gate = threading.Barrier(len(ports))

    def one(place: int) -> None:
        gate.wait(60)
        speeds[place] = ask(ports[place], tokens, wait_s, key)
    crew = [threading.Thread(target=one, args=(place,), daemon=True) for place in range(len(ports))]
    for thread in crew:
        thread.start()
    while any(thread.is_alive() for thread in crew):
        pause(0.1, go_on)
    done = [speed for speed in speeds.values() if speed]
    return Measurement([metric("complete_answers", len(done), "count"),
                        metric("tok_s", statistics.median(done) if done else 0, "tok/s", 1)], 2,
                       f"{len(ports)} questions at once to llama-server on this machine, {tokens} tokens each")


@probe("AI-07")
def four_people(bench: Bench) -> Found:
    """The planted fault: one of the four talks to a door behind which nobody answers."""
    program, go_on = shutil.which("llama-server"), bench.run.go_on
    if program is None:
        raise NotChecked("NO_ADAPTER", "llama-server, which can serve four people at once, isn't installed")
    command, card = [program], bench.gpu.name() if bench.gpu else ""
    if card and (where := exam.server_device(command, card)):
        command += ["--device", where]
    with LlamaServer(command, bench.model(), 4, go_on) as server, socket.create_server(("127.0.0.1", 0)) as silent:
        ask(server.port, 16, 60, server.key)        # the first answer also pays for waking up the card
        real = ask_all([server.port] * 4, 128, 60, go_on, server.key)
        plant = ask_all([server.port] * 3 + [silent.getsockname()[1]], 128, 8, go_on, server.key)
    return Found(plant, real)
