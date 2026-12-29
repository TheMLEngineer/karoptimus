"""Tests with a real language model on the card."""

import hashlib
import statistics
from dataclasses import replace

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.engine import Engine
from karoptimus.adapters.shared.probes.drive import flipped_copy, room_for_a_copy
from karoptimus.engine import roofline

PROMPT = "Explain in simple words why a computer needs memory."
OTHER = "Write a short story about a lighthouse in a storm."


@probe("SYS-01")
def the_right_chip(bench: Bench) -> Found:
    on_card, layers, chip = bench.engine().placement()
    if not layers:
        raise NotChecked("NO_SENSOR", "the engine doesn't say where the layers are")
    headroom = bench.run.seen.get("VRAM-01", {}).get("headroom_gb")
    if headroom is None and (bench.gpu or not bench.on_card):     # no VRAM-01 here. The model is loaded: ask the rest
        headroom = bench.ai_memory_gb()[0]
    chosen = bench.card().name
    bench.run.facts |= {"model": bench.model_name(), "chip": chip, "layers_on_card": on_card}
    if bench.run.level == "PULSE":
        bench.run.history.start(bench.boot, on_card == layers and chip == chosen)

    def measured(share: float, fits: bool, coverage: str) -> Measurement:
        return Measurement([metric("layers_on_card_ratio", share / layers, "ratio", 3),
                            metric("vram_says_fits", fits, "bool"), metric("on_chosen_chip", chip == chosen, "bool"),
                            metric("layers_on_card", share, "count"), metric("layers_total", layers, "count"),
                            metric("chip_in_use", chip, "text")], 1, coverage)
    fits = headroom is not None and headroom >= 0
    return Found(measured(layers // 2, True, "as if half of the layers were elsewhere"),
                 measured(on_card, fits, f"the engine's own log for {layers} layers"))


def shares(machine: roofline.Machine, flash_attn: bool) -> list[dict]:
    """What the forecast is made of, so that anybody can work it out again."""
    return [metric("t0_ms", machine.t0_ms, "ms", 4), metric("eta_w", machine.eta_w, "ratio", 3),
            metric("eta_kv", machine.eta_kv, "ratio", 3), metric("flash_attn", flash_attn, "bool"),
            metric("kv_dtype", "F16", "text")]


@probe("AI-01")
def the_forecast(bench: Bench) -> Found:
    """t0 comes from this machine's best runs. On the first day it's measured with one text and used on another.
    If a model of another size ran here before, eta_w is measured too and no longer the usual value."""
    ask = bench.numbers("AI-01", tokens=96 if bench.run.level == "PULSE" else 256, runs=3, warm_up=32)
    tokens, runs = ask["tokens"], ask["runs"]
    engine, header, go_on = bench.engine(), bench.header(), bench.run.go_on
    gb_s = bench.run.values.get("vram_gb_s") or bench.card().copy_gb_s()
    flash, before = engine.flash_attn, len(engine.words(OTHER))
    load = header.shape.load(before + tokens / 2, flash)
    engine.write(OTHER, ask["warm_up"], go_on)      # the first words also pay for waking up
    first = statistics.median(engine.write(OTHER, tokens, go_on).tok_s for _ in range(runs))
    now, name = roofline.calibrate(first, gb_s, load, bench.on_card, flash), f"t0_ms {bench.model_name()}"
    known = bench.run.history.reference(name, higher_is_better=False)
    bench.run.values[name] = now.t0_ms
    machine = replace(now, t0_ms=known) if known else now
    bench.run.facts["speed"] = load.point(bench.model_name(), first, gb_s)
    second = bench.run.history.other_speed(load.weights_gb)
    if second:
        mine = load, 1000 / roofline.token_ms(machine, load)
        machine = roofline.refine(machine, *sorted((mine, second), key=lambda point: point[0].weights_gb))
    plan = roofline.forecast(machine, load)

    def measured(speeds: list[float], first_ms: float) -> Measurement:
        tok_s = statistics.median(speeds)
        source = "this machine's best runs" if known else "another text in this run"
        source += ", eta_w from a second model" if second else ""
        return Measurement([metric("forecast_ratio", tok_s / plan.forecast_tok_s, "ratio", 3),
                            metric("share_of_limit", tok_s / plan.limit_tok_s, "ratio", 3),
                            metric("tok_s", tok_s, "tok/s", 1),
                            metric("forecast_tok_s", plan.forecast_tok_s, "tok/s", 1),
                            metric("limit_tok_s", plan.limit_tok_s, "tok/s", 1), metric("eta", plan.eta, "ratio", 3),
                            metric("ttft_ms", first_ms, "ms", 1), metric("gb_per_token", load.gb, "GB", 4),
                            *shares(machine, flash)], 3, f"{len(speeds)} times {tokens} tokens, t0 from {source}")
    slow = engine.write(PROMPT, 64, go_on, wait=1.0)
    real = [engine.write(PROMPT, tokens, go_on) for _ in range(runs)]
    return Found(measured([slow.tok_s], slow.first_s * 1000),
                 measured([answer.tok_s for answer in real], real[0].first_s * 1000))


@probe("AI-02")
def always_the_same(bench: Bench) -> Found:
    ask = {"runs": 3, "tokens": 32} if bench.run.level == "PULSE" else bench.numbers("AI-02", runs=20, tokens=64)
    runs, tokens = ask["runs"], ask["tokens"]
    room_for_a_copy(bench, bench.model())       # before the first word. A full drive is known at once
    header = bench.header()
    name = next(name for name in ("output_norm.weight", *header.tensors) if name in header.tensors)
    right = {(answer.tokens, answer.logprobs) for answer in
             (bench.engine().write(PROMPT, tokens, bench.run.go_on) for _ in range(runs))}
    if len(said := {answer for answer, _ in right}) == 1:       # Pulse compares it with the answer of other days
        bench.run.facts["temp0_answer"] = hashlib.sha256(repr(*said).encode()).hexdigest()[:16]

    def measured(outputs: set, count: int) -> Measurement:
        return Measurement([metric("distinct_outputs", len(outputs), "count"), metric("runs", count, "count")], 3,
                           f"{count} answers of {tokens} tokens, compared by token and by log-probability")
    with flipped_copy(bench, bench.model(), header.tensors[name][0], 28) as flipped:
        engine = Engine(flipped)
        try:
            wrong = engine.write(PROMPT, tokens, bench.run.go_on)
        finally:
            engine.close()
    return Found(measured(right | {(wrong.tokens, wrong.logprobs)}, runs + 1), measured(right, runs))
