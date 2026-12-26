"""Forecast against stopwatch: how fast does a model really write, with a short chat and with a long one?

    python tools/measure_model.py REPORT.zip qwen3-14b-q4_k_m --context 512 4096

The forecast is made first, only from the report of an earlier run and the header of the model file. Then the model
is loaded once for each context and writes 128 tokens, three times, in the middle and at the end of that context.
The watchdog looks on the whole time.
"""

import argparse
import json
import statistics
import sys
from pathlib import Path

from karoptimus.adapters.shared import models
from karoptimus.adapters.shared.tryit import SPEED_TOKENS, Guard, LoadedModel
from karoptimus.engine import gpu_lease, matcher, roofline
from karoptimus.engine.bundle import replay
from karoptimus.engine.gguf_meta import read_header
from karoptimus.registry.models import installed_models

TEXT = "The history of the sea is long. In the beginning, people followed the coast and counted the days. "
TIMES = 3


def measure(path: Path, have: matcher.Memory, context: int, chats: list[int], guard: Guard) -> list[dict]:
    shape = read_header(path).shape
    found = []
    loaded = LoadedModel(path, guard, context)
    try:
        layers = loaded.placement()
        words = loaded.engine.words(TEXT)
        for chat in chats:
            prompt = (words * (chat // len(words) + 1))[:chat - SPEED_TOKENS // 2]      # `chat` is the middle one
            plan = roofline.forecast(have.machine, shape.load(chat, loaded.flash_attn))
            loaded.engine.write(prompt[:64], 32, guard.go_on)       # the first tokens wake the card up
            answers = [loaded.engine.write(prompt, SPEED_TOKENS, guard.go_on) for _ in range(TIMES)]
            measured = statistics.median(answer.tok_s for answer in answers)
            found.append({
                "context": context, "chat_tokens": chat, "layers_on_card": layers[0], "layers": layers[1],
                "flash_attn": loaded.flash_attn, "limit_tok_s": round(plan.limit_tok_s, 1),
                "forecast_tok_s": round(plan.forecast_tok_s, 1), "measured_tok_s": round(measured, 1),
                "each_tok_s": [round(answer.tok_s, 1) for answer in answers],
                "measured_to_forecast": round(measured / plan.forecast_tok_s, 3),
                "equal_answers": sum(answer.tokens == answers[0].tokens for answer in answers), "of": TIMES})
    finally:
        loaded.close()
    return found


def main() -> int:
    ask = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ask.add_argument("report", type=Path)
    ask.add_argument("model", help="a name from the list, or a GGUF file")
    ask.add_argument("--context", type=int, nargs="+", default=[512, 4096])
    arguments = ask.parse_args()
    listed = {model["id"]: model["url"].rsplit("/", 1)[-1] for model in installed_models()}
    path = models.folder() / listed[arguments.model] if arguments.model in listed else Path(arguments.model)
    have = matcher.memory(replay(arguments.report.read_bytes()).report)
    gpu_lease.evict()
    with Guard() as guard:
        for context in arguments.context:
            chats = sorted({min(context // 2, matcher.CHAT_TOKENS), context - SPEED_TOKENS})
            for line in measure(path, have, context, chats, guard):
                print(json.dumps(line), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
