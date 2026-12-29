"""Is it the right answer? On a computer the processor checks the graphics chip. Here the processor is all there is, so
the answer of an earlier day checks the one of today."""

import hashlib
import importlib.metadata
from pathlib import Path

import numpy as np

from karoptimus.adapters.base import Found
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.probes.ai import PROMPT
from karoptimus.adapters.shared.probes.chat import against
from karoptimus.adapters.shared.probes.drive import room_for_a_copy

STEPS = 48


def stored_answer(bench: Bench) -> Path:
    """One for each build of the engine and each model. Another build may honestly answer a little differently."""
    path = bench.model()
    try:
        build = importlib.metadata.version("llama-cpp-python")
    except importlib.metadata.PackageNotFoundError:
        build = "unknown"
    words = f"{build} {path.name} {path.stat().st_size}"
    name = hashlib.sha256(words.encode()).hexdigest()[:16]
    return bench.run.history.path.with_name(f"answer-{name}.npz")


@probe("AI-03", "android")
def the_right_answer(bench: Bench) -> Found:
    room_for_a_copy(bench, bench.model())
    place, go_on = stored_answer(bench), bench.run.go_on
    try:
        with np.load(place) as told:
            words, known = tuple(int(word) for word in told["words"]), told["logits"].astype(np.float64)
        when = "stored on an earlier day"
    except (OSError, ValueError, KeyError):
        words = bench.engine().write(PROMPT, STEPS, go_on).tokens
        known, when = bench.engine().follow(PROMPT, words, go_on), "stored in this run"
        place.parent.mkdir(parents=True, exist_ok=True)
        new = place.with_name(f"{place.stem}.new.npz")
        np.savez(new, words=np.array(words), logits=known.astype(np.float32))
        new.replace(place)
    found = against(bench, words, known, f"{len(words) + 1} steps on the processor against its own answer, {when}")
    for one in (found.plant, found.real):
        one.mode, one.limited = "RUN:LIMITED", "no second chip checks this one, only its own earlier answer"
    return found
