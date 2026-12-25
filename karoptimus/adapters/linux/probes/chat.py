"""Longer talks with the model: against the processor, fresh starts, long chats, pauses, and four people at once."""

import http.client
import http.server
import json
import statistics
import threading
import time

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.linux import models
from karoptimus.adapters.linux.bench import Linux, probe
from karoptimus.adapters.linux.crew import pause
from karoptimus.adapters.linux.engine import Answer, Engine, NoEngine
from karoptimus.adapters.linux.probes.ai import OTHER, PROMPT
from karoptimus.engine import roofline


def kl(right: np.ndarray, other: np.ndarray) -> float:
    """How far the chances of the next word are apart, in nats, as the mean of all steps. NaN stays NaN."""
    def logs(logits: np.ndarray) -> np.ndarray:
        shifted = logits - logits.max(axis=1, keepdims=True)
        return shifted - np.log(np.exp(shifted).sum(axis=1, keepdims=True))
    p, q = logs(right), logs(other)
    return float((np.exp(p) * (p - q)).sum(axis=1).mean())


@probe("AI-03")
def the_right_answer(bench: Linux) -> Found:
    """The processor says 48 words. The card must give the same chances at each step, KL(card || processor)."""
    header, go_on = bench.header(), bench.run.go_on
    slow = Engine(bench.model(), layers=0)
    try:
        words = slow.write(PROMPT, 48, go_on).tokens
        known = slow.follow(PROMPT, words, go_on)
    finally:
        slow.close()
    clean = kl(bench.engine().follow(PROMPT, words, go_on), known)
    name = "output_norm.weight"
    if name not in header.tensors:
        raise NotChecked("NO_SENSOR", "this model has no layer whose weights can be changed for the planted fault")
    # Not the highest exponent bit: that one can turn the whole answer into NaN, and a NaN has no distance to compare
    with models.FlippedCopy(bench.model(), header.tensors[name][0], 28) as flipped:
        broken = Engine(flipped)
        try:
            planted = kl(broken.follow(PROMPT, words, go_on), known)
        finally:
            broken.close()
    packed = "q4" in bench.model_name().lower()
    sort = "a compressed model, because no uncompressed one is here" if packed else "the model"
    coverage = f"{len(words) + 1} steps, card against processor, {sort}"
    return Found(Measurement([metric("kl_planted", planted, "nats", 6), metric("kl_clean", clean, "nats", 6),
                              metric("kl_separation", planted / max(clean, 1e-6), "ratio", 1)], 1, coverage),
                 Measurement([metric("kl_divergence", clean, "nats", 6)], 2, coverage))


@probe("AI-04")
def fresh_starts(bench: Linux, tokens: int = 128) -> Found:
    """The shared engine stays loaded. Each round loads the model once more beside it, asks, and unloads."""
    bench.engine()
    if not bench.nvidia:
        raise NotChecked("NO_SENSOR", "the card doesn't tell how much memory is free")
    go_on, rounds = bench.run.go_on, max(4, round(bench.lasting(20)))

    def one(late_s: float = 0) -> Answer:
        engine = Engine(bench.model())
        try:
            return engine.write(PROMPT, tokens, go_on, pauses={0: late_s} if late_s else None)
        finally:
            engine.close()
    one()       # the first round also fills the caches of the system
    pause(1, go_on)
    before = bench.nvidia.memory_gb()[0]
    answers = [one() for _ in range(rounds)]
    pause(1, go_on)
    lost = before - bench.nvidia.memory_gb()[0]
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
                            metric("memory_back", lost < 0.1, "bool")], rounds,
                           f"{len(found)} times loaded, asked for {tokens} tokens and unloaded")
    return Found(measured([*answers[:-1], late]), measured(answers))


@probe("AI-05")
def long_chat(bench: Linux) -> Found:
    if not bench.nvidia:
        raise NotChecked("NO_SENSOR", "the card doesn't tell how much memory is free")
    header, go_on = bench.header(), bench.run.go_on
    context = min(16384, header.fact(".context_length"))
    kv_gb, weights_gb = header.cache_bytes(context) / 1e9, header.bytes_per_token / 1e9
    free = bench.nvidia.memory_gb()[0]
    if kv_gb + header.file_bytes / 1e9 + 0.5 > free:
        raise NotChecked("LOW_MEMORY", f"a chat of {context} tokens doesn't fit into {free:.1f} GB")
    gb_s = bench.run.values.get("vram_gb_s") or bench.card().copy_gb_s()
    short = bench.engine()
    short.write(OTHER, 32, go_on)
    eta = roofline.calibrate(statistics.median(short.write(OTHER, 128, go_on).tok_s for _ in range(3)), gb_s,
                             weights_gb)
    engine = Engine(bench.model(), context=context)
    try:
        left = bench.nvidia.memory_gb()[0]
        on_card, layers, _ = engine.placement()
        piece = engine.words(OTHER + " ")
        text = (piece * (context // len(piece) + 1))[:context - 300]
        engine.write(text[:64], 32, go_on)
        speed = engine.write(text, 256, go_on).tok_s
    finally:
        engine.close()
    used = header.cache_bytes(len(text) + 128) / 1e9    # what one token really has to read from the memory of the chat

    def measured(kv: float, tok_s: float) -> Measurement:
        plan = roofline.forecast(gb_s, weights_gb + used, eta)
        return Measurement([metric("forecast_ratio", tok_s / plan.forecast_tok_s, "ratio", 3),
                            metric("tok_s", tok_s, "tok/s", 1),
                            metric("forecast_tok_s", plan.forecast_tok_s, "tok/s", 1),
                            metric("on_card", on_card == layers and left + kv_gb - kv > 0, "bool"),
                            metric("kv_gb", kv, "GB", 3), metric("context_tokens", len(text) + 256, "count")], 3,
                           f"256 tokens after a chat of {len(text)}")
    return Found(measured(left + kv_gb + 4, speed), measured(kv_gb, speed))


@probe("AI-06")
def longest_pause(bench: Linux) -> Found:
    engine, go_on = bench.engine(), bench.run.go_on

    def measured(answer: Answer) -> Measurement:
        return Measurement([metric("longest_gap_s", max(answer.gaps), "s", 4),
                            metric("p99_gap_s", float(np.percentile(answer.gaps, 99)), "s", 4)], 3,
                           f"the gaps between {len(answer.gaps) + 1} tokens")
    return Found(measured(engine.write(PROMPT, 32, go_on, pauses={9: 2.0})),
                 measured(engine.write(PROMPT, 1500, go_on)))


class Server:
    """Answers HTTP on 127.0.0.1 only, with a free port. Each question gets a person of its own on the same weights."""

    def __init__(self, engine: Engine, hang_on: int | None = None):
        self.let_go = threading.Event()
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if asked["person"] == hang_on:
                    server.let_go.wait(60)
                    return
                person = engine.person()
                try:
                    said = person.write(asked["prompt"], asked["tokens"])
                finally:
                    person.close()
                body = json.dumps({"tokens": said}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_: object) -> None:
                """Nothing about the questions is written anywhere."""
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "Server":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.let_go.set()
        self._server.shutdown()
        self._server.server_close()     # waits for the threads that still answer


def ask(port: int, person: int, tokens: int, wait_s: float) -> float | None:
    """Tokens per second of a complete answer, or nothing."""
    start = time.perf_counter()
    line = http.client.HTTPConnection("127.0.0.1", port, timeout=wait_s)
    try:
        line.request("POST", "/", json.dumps({"person": person, "prompt": PROMPT, "tokens": tokens}))
        answer = line.getresponse()
        said = json.loads(answer.read())["tokens"] if answer.status == 200 else []
        return tokens / (time.perf_counter() - start) if len(said) == tokens else None
    except (OSError, http.client.HTTPException, ValueError):
        return None
    finally:
        line.close()


@probe("AI-07")
def four_people(bench: Linux) -> Found:
    engine, tokens = bench.engine(), 128

    def together(hang_on: int | None, wait_s: float) -> Measurement:
        speeds: dict[int, float | None] = {}
        with Server(engine, hang_on) as server:
            crew = [threading.Thread(target=lambda one=one: speeds.update({one: ask(server.port, one, tokens, wait_s)}))
                    for one in range(4)]
            for one in crew:
                one.start()
            while any(one.is_alive() for one in crew):
                pause(0.1, bench.run.go_on)
        done = [speed for speed in speeds.values() if speed]
        return Measurement([metric("complete_answers", len(done), "count"),
                            metric("tok_s", statistics.median(done) if done else 0, "tok/s", 1)], 2,
                           f"4 questions at once over HTTP on this machine, {tokens} tokens each, own small server")
    try:
        real = together(None, 60)
        return Found(together(2, 8), real)
    except NoEngine as error:
        raise NotChecked("LOW_MEMORY", str(error)) from error
