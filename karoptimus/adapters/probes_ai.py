"""The AI tests: is the model on the right chip, is it as fast as it can be, and does it repeat itself exactly?"""

import statistics
from pathlib import Path

from karoptimus.adapters import models
from karoptimus.adapters.base import Context, Measurement, NotChecked, Probe, metric
from karoptimus.adapters.engine_llama import Engine, FlippedCopy, NoEngine
from karoptimus.engine import roofline

PROMPTS = ("Explain in simple words how a refrigerator moves heat.",
           "Write a short story about a lighthouse keeper and a storm.")
CALIBRATED = "η was measured in this same run, with another prompt. From the next clean run on, it comes from earlier"


def find_model(context: Context) -> Path:
    """The user's file, or the reference model from an earlier day, or a download if the user asked for one."""
    if context.model:
        return context.model
    found = models.cached()
    if found:
        return found
    if not context.download:
        raise NotChecked("USER_SKIPPED", "no model here: give one with --model, or add --download-ref-model")
    if not context.writes_allowed:
        raise NotChecked("USER_SKIPPED", "nothing is written to a drive that reports a fault")
    try:
        return models.fetch(stop=context.go_on)
    except (models.NoModel, OSError) as error:
        raise NotChecked("USER_SKIPPED", f"no model: {error}") from error


def open_engine(model: Path) -> Engine:
    try:
        return Engine(model)
    except NoEngine as error:
        raise NotChecked("NO_ADAPTER", str(error)) from error


# ---- SYS-01 ----

def layers(chip: str | None, on_card: int, total: int, chosen: str, fits: bool) -> Measurement:
    return Measurement([
        metric("layers_on_card_ratio", round(on_card / total, 3), "ratio"), metric("vram_says_fits", fits, "bool"),
        metric("on_chosen_chip", chip == chosen, "bool"), metric("layers_on_card", on_card, "count"),
        metric("layers_total", total, "count"), metric("chip_in_use", chip or "processor", "text")], 0,
        "the engine's own log for 1 model")


def sys_01(context: Context, engine: Engine, chosen: str) -> Probe:
    before = context.done.get("VRAM-01")
    if before is None:
        raise NotChecked("NO_BASELINE", "without VRAM-01 nobody knows if the model fits")
    fits = next(entry["value"] for entry in before.metrics if entry["name"] == "headroom_gb") >= 0
    return Probe(layers(engine.chip, engine.layers // 2, engine.layers, chosen, True),
                 layers(engine.chip, engine.on_card, engine.layers, chosen, fits))


# ---- AI-01 ----

def ai_01(context: Context, engine: Engine, is_reference: bool, count: int = 128) -> Probe:
    before = context.done.get("VRAM-04")
    if before is None or engine.on_card < engine.layers:
        raise NotChecked("NO_BASELINE", "the forecast needs the card's memory speed, and all layers on the card")
    gb_s = next(entry["value"] for entry in before.metrics if entry["name"] == "measured_gb_s")

    def speed(prompt: str, rounds: int, pause_s: float = 0) -> float:
        return statistics.median(engine.write(prompt, count, context.go_on, pause_s)[2] for _ in range(rounds))

    speed(PROMPTS[0], 1)        # the first round also builds the shaders
    known = context.history.reference("eta")
    here = roofline.calibrate(speed(PROMPTS[0], 5), gb_s, engine.card_gb)
    told = roofline.forecast(gb_s, engine.card_gb, known or here)
    fast = speed(PROMPTS[1], 5)
    slow = speed(PROMPTS[1], 2, pause_s=1 / fast)
    if is_reference:
        context.remember["eta"] = here

    def measured(tok_s: float, rounds: int) -> Measurement:
        return Measurement([
            metric("forecast_ratio", round(tok_s / told.forecast_tok_s, 3), "ratio"),
            metric("share_of_limit", round(tok_s / told.limit_tok_s, 3), "ratio"),
            metric("tok_s", round(tok_s, 1), "tok/s"),
            metric("forecast_tok_s", round(told.forecast_tok_s, 1), "tok/s"),
            metric("limit_tok_s", round(told.limit_tok_s, 1), "tok/s"),
            metric("eta", round(known or here, 3), "ratio"),
            metric("gb_per_token", round(engine.card_gb, 3), "GB")], round(rounds * count / tok_s, 1),
            f"{rounds} times {count} tokens", mode=None if known else "RUN:LIMITED",
            limited=None if known else CALIBRATED)
    return Probe(measured(slow, 2), measured(fast, 5))


# ---- AI-02 ----

def ai_02(context: Context, engine: Engine, model: Path, runs: int = 20, count: int = 48) -> Probe:
    def output(source: Engine) -> tuple:
        ids, chances, _ = source.write(PROMPTS[0], count, context.go_on)
        return tuple(ids), tuple(chances)       # exact, to the last bit

    def measured(outputs: list[tuple]) -> Measurement:
        return Measurement([metric("distinct_outputs", len(set(outputs)), "count", expected=1),
                            metric("distinct_token_lists", len({ids for ids, _ in outputs}), "count"),
                            metric("runs", len(outputs), "count")], 0,
                           f"{len(outputs)} runs of {count} tokens, token IDs and log-probabilities, engine "
                           f"{engine.version}")

    outputs = [output(engine) for _ in range(runs)]
    try:
        copy = FlippedCopy(model)
    except (NoEngine, OSError) as error:
        raise NotChecked("PLANT_MISSED", f"the planted fault couldn't be made: {error}") from error
    try:
        broken = open_engine(copy.path)
        try:
            plant = measured([outputs[0], output(broken)])
        finally:
            broken.close()
    finally:
        copy.close()
    return Probe(plant, measured(outputs))
