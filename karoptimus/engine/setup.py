"""Try it: a model that should fit has to prove it, on this machine, before anybody relies on it.

Four gates, in this order. A model that is only too large or too slow makes room for the next smaller one, twice at
most. A model whose answers differ or make no sense ends the setup at once, because then a smaller model would only
hide the fault.

1. SYS-01  every layer lies on the chip that was meant, with flash attention asked for
2. AI-02   the same question three times at temperature 0 gives the same tokens, and the right answer
3. AI-01   at least 0.80 of the forecast. A processor that no model ran on yet has none: this run measures its speed
4. READING faster than people read, 11 tokens per second
"""

import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

from karoptimus.engine import roofline
from karoptimus.engine.downloader import file_name
from karoptimus.engine.matcher import READING_TOK_S

LEAST_OF_FORECAST = 0.80
MOST_STEPS_DOWN = 2
RUNS = 3
# No number in the example: a small model copied it instead of adding.
QUESTION = 'Calculate 17 + 25. Reply only with JSON in the form {"sum": <number>}.'
RIGHT = 42
SPEED_PROMPT = "The history of the sea is long. In the beginning,"
CODES = {1: "KO-SYS-01", 2: "KO-AI-02", 3: "KO-AI-01", 4: "KO-AI-01"}


@dataclass(frozen=True)
class Said:
    tokens: tuple[int, ...]
    text: str


class Trial(Protocol):
    """A model that is loaded and ready."""
    flash_attn: bool
    thinks: bool                    # it writes down its thoughts first, and nobody can switch that off

    def placement(self) -> tuple[int, int, str]: ...
    def say(self, question: str) -> Said: ...
    def speed(self) -> tuple[float, roofline.Load]: ...     # tokens per second, and what each token had to read
    def close(self) -> None: ...


class DoesNotFit(RuntimeError):
    """The memory that the forecast counted on is gone, or the engine can't load this model."""


@dataclass(frozen=True)
class Choice:
    """One model to try, and how to get it ready. `load` may raise DoesNotFit."""
    name: str
    load: Callable[[], Trial]


@dataclass(frozen=True)
class Gate:
    number: int
    test_id: str
    passed: bool
    told: str
    unknown: bool = False           # it isn't passed, but nothing wrong was seen either


@dataclass
class Tried:
    model: str
    gates: list[Gate] = field(default_factory=list)
    tok_s: float | None = None
    forecast_tok_s: float | None = None     # nothing if this run was the first one and had to measure it
    t0_ms: float | None = None      # and then this is what it found: the fixed time of each token
    point: dict | None = None       # the measured speed, for the history

    @property
    def failed(self) -> Gate | None:
        return next((gate for gate in self.gates if not gate.passed), None)


@dataclass
class Setup:
    outcome: str                    # ready, aborted or none
    model: str | None
    help_code: str | None
    tried: list[Tried]

    def document(self) -> dict:
        return {"outcome": self.outcome, "model": self.model, "help_code": self.help_code,
                "steps_down": max(0, len(self.tried) - 1), "tried": [asdict(one) for one in self.tried]}

    def lines(self) -> list[str]:
        found = []
        for one in self.tried:
            found.append(one.model)
            found += [f"  {'passed' if gate.passed else 'FAILED'}  {gate.test_id:<8}{gate.told}" for gate in one.gates]
        return [*found, {"ready": f"{self.model} is ready.",
                         "aborted": "Stopped: the answers can't be trusted, and a smaller model wouldn't change that. "
                                    f"See {self.help_code}.",
                         "none": f"No model passed. See {self.help_code}."}[self.outcome]]


def makes_sense(text: str) -> bool:
    """One JSON object with the right sum. Some models think aloud first, and that part doesn't count. The mark that
    opens a thought may stand in the question already, so only its end counts."""
    answer = text.rpartition("</think>")[2]
    for found in re.findall(r"\{[^{}]*\}", answer):
        try:
            told = json.loads(found)
        except ValueError:
            continue
        if isinstance(told, dict) and type(told.get("sum")) in (int, float) and told["sum"] == RIGHT:
            return True
    return False


def _layers(trial: Trial) -> Gate:
    on_card, total, chip = trial.placement()
    return Gate(1, "SYS-01", total > 0 and on_card == total,
                f"{on_card} of {total} layers on {chip}, flash attention {'on' if trial.flash_attn else 'off'}")


def _answers(trial: Trial) -> Gate:
    said = [trial.say(QUESTION) for _ in range(RUNS)]
    same = len({(one.tokens, one.text) for one in said}) == 1 and len(said[0].tokens) > 0
    sense = all(makes_sense(one.text) for one in said)
    told = f"{RUNS} times {len(said[0].tokens)} tokens, " + ("all the same" if same else "and they differ")
    if same and trial.thinks and "</think>" not in said[0].text:
        return Gate(2, "AI-02", False, told + ", but it was still thinking when the time for an answer was over. So "
                                              "nobody knows whether it answers right", unknown=True)
    return Gate(2, "AI-02", same and sense, told + (", with the right sum" if sense else ", but the answer is wrong"))


def try_it(name: str, trial: Trial, machine: roofline.Machine, first_run: bool = False) -> Tried:
    """All four gates, or as many as it takes until one fails. On a `first_run` there is no forecast to hold against
    the model, so the third gate calibrates the machine instead. The fourth one judges the speed all the same."""
    done = Tried(name)
    for gate in (_layers, _answers):
        done.gates.append(gate(trial))
        if not done.gates[-1].passed:
            return done
    speed, load = trial.speed()
    done.tok_s, done.point = round(speed, 1), load.point(name, speed, machine.gb_s)
    if first_run:
        found = roofline.calibrate(speed, machine.gb_s, load, on_card=False, flash_attn=trial.flash_attn)
        done.t0_ms = round(found.t0_ms, 3)
        done.gates.append(Gate(3, "AI-01", True, f"{speed:.1f} tokens/s measured, the first speed known here. "
                                                 f"{found.t0_ms:.1f} ms of each token don't go into reading memory"))
    else:
        plan = roofline.forecast(machine, load)
        done.forecast_tok_s = round(plan.forecast_tok_s, 1)
        done.gates.append(Gate(3, "AI-01", speed >= LEAST_OF_FORECAST * plan.forecast_tok_s,
                               f"{speed:.1f} tokens/s, {speed / plan.forecast_tok_s:.2f} of the forecast"))
    if done.gates[-1].passed:
        done.gates.append(Gate(4, "READING", speed > READING_TOK_S,
                               f"{speed:.1f} tokens/s, and people read {READING_TOK_S:.0f}"))
    return done


def set_up(choices: list[Choice], machine: roofline.Machine, say: Callable[[str], None] = lambda text: None,
           first_run: bool = False) -> Setup:
    """Tries the first choice and goes down at most two steps. `choices` are ordered from large to small."""
    tried: list[Tried] = []
    for choice in choices[:MOST_STEPS_DOWN + 1]:
        say(f"Trying {choice.name}")
        try:
            trial = choice.load()
        except DoesNotFit as error:
            tried.append(Tried(choice.name, [Gate(1, "SYS-01", False, str(error))]))
            continue
        try:
            tried.append(try_it(choice.name, trial, machine, first_run))
        finally:
            trial.close()
        failed = tried[-1].failed
        if failed is None:
            return Setup("ready", choice.name, None, tried)
        if failed.number == 2 and not failed.unknown:
            return Setup("aborted", None, CODES[2], tried)
    last = tried[-1].failed if tried else None
    return Setup("none", None, CODES[last.number] if last else CODES[1], tried)


def order(models: list[dict], candidates: list[dict]) -> list[dict]:
    """The best one first, then the smaller ones that were offered next to it. A step down is never a step up."""
    offered = {found["model"]: found for found in candidates if found.get("list") in ("best", "more")}
    # The three that are offered come from three families, so often none of them is much smaller. Then the list helps.
    trusted = {model["id"] for model in models if model["list"] == "best" and "chat" in model.get("kinds", ())}
    offered |= {found["model"]: {"list": "more"} for found in candidates
                if found["model"] in trusted - set(offered) and found["fits"]}
    known = [model for model in models if model["id"] in offered]
    best = next((model for model in known if offered[model["id"]]["list"] == "best"), None)
    if best is None:
        return []
    smaller = [model for model in known if model["size_bytes"] < best["size_bytes"]]
    return [best, *sorted(smaller, key=lambda model: -model["size_bytes"])][:MOST_STEPS_DOWN + 1]


def is_there(folder: Path, model: dict) -> Path | None:
    """A file with the right name and size. Its sum was checked before it got this name."""
    path = folder / file_name(model["url"])
    return path if path.is_file() and path.stat().st_size == model["size_bytes"] else None
