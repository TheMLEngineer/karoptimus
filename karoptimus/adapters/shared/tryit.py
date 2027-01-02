"""Trying a model for real: loads it, asks it, times it, with the watchdog looking on the whole time."""

import statistics
from collections.abc import Callable
from pathlib import Path

from karoptimus.adapters import here
from karoptimus.adapters.base import Stopped
from karoptimus.engine import roofline
from karoptimus.engine.gguf_meta import Shape, read_header
from karoptimus.engine.matcher import CONTEXT, SPARE_GB
from karoptimus.engine.setup import SPEED_PROMPT, DoesNotFit, Said
from karoptimus.engine.spill import split
from karoptimus.engine.telemetry import Sidecar
from karoptimus.engine.watchdog import Watchdog
from karoptimus.registry.load import installed
from karoptimus.runtime import cancel

ANSWER_TOKENS = 768         # room for a model that thinks a little before it answers
THOUGHT_TOKENS = 3072       # and for one that is made for thinking
SPEED_TOKENS = 128


class _Nobody:
    """Outside a run nothing is written down."""

    def sample(self, *_: object, **__: object) -> None:
        pass


class Guard:
    """The watchdog of a run, for work outside of a run. `go_on` raises Stopped as soon as something is wrong."""

    def __init__(self) -> None:
        self.sensors, self.gpu = here.sensors(), here.card()
        self.watchdog = Watchdog(installed()["watchdog"])
        sources = [*self.sensors.sources(), *([here.card_source(self.gpu)] if self.gpu else [])]
        self.sidecar = Sidecar(_Nobody(), self.watchdog, sources, 0.1)

    def __enter__(self) -> "Guard":
        self.watchdog.set_active(["gpu0"] if self.gpu else [])
        self.sidecar.look_once()
        self.sidecar.__enter__()
        return self

    def __exit__(self, *_: object) -> None:
        self.sidecar.__exit__()
        if self.gpu:
            self.gpu.close()

    def go_on(self) -> None:
        cancel.check()
        self.sidecar.check()
        if self.watchdog.look():
            raise Stopped(self.watchdog.reason)

    def too_hot(self) -> str | None:
        """Before a long piece of work: is anything at its limit right now?"""
        self.sidecar.check()
        return self.watchdog.look()

    def ram_gb(self) -> float:
        found = self.sensors.memory_gb()
        return found[0] if found else 0.0

    def free_gb(self) -> float:
        """Of the fast memory, right now and not when the report was made."""
        found = self.gpu.memory_gb() if self.gpu else self.sensors.memory_gb()
        return found[0] if found else 0.0


class LoadedModel:
    """One model on this machine, as engine/setup.py wants it. `patient`: the person has chosen a model that is too
    large for the fast memory, so the processor and the main memory help."""

    def __init__(self, path: Path, guard: Guard, context: int = CONTEXT, kind: str = "F16",
                 eyes: Path | None = None, patient: bool = False):
        self.shape: Shape = read_header(path).shape
        self.kind, self._go_on = kind, guard.go_on
        room = min(context, self.shape.context_length)
        needed, free = self.shape.weights_gb + self.shape.kv_gb(room, kind) + SPARE_GB, guard.free_gb()
        eyes_gb = eyes.stat().st_size / 1e9 if eyes else 0.0
        needed, more = needed + eyes_gb, {"eyes": eyes} if eyes else {}
        layers, self.shared = [-1], needed > free
        if needed > free:       # never load it anyway: other programs would lose their memory
            if not patient:
                raise DoesNotFit(f"{needed:.1f} GB needed with the chat, and only {free:.1f} GB are free now")
            ram_gb = guard.ram_gb()
            parts = split(self.shape, free if guard.gpu else None, ram_gb, room, kind, eyes_gb)
            if parts.chat_gb + SPARE_GB > ram_gb:
                raise DoesNotFit(f"the chat alone needs {parts.chat_gb + SPARE_GB:.1f} GB of main memory, and only "
                                 f"{ram_gb:.1f} GB are free now")
            layers = list(dict.fromkeys([parts.on_card, parts.on_card // 2, 0]))    # a driver may want more for itself
        for place, count in enumerate(layers):
            guard.go_on()
            try:
                self.engine = here.engine_kind()(path, room, kv_kind=kind, layers=count, **more)
                break
            except (ValueError, RuntimeError) as error:
                if place == len(layers) - 1:
                    raise DoesNotFit(f"the engine can't load it: {error}"[:200]) from error

    @property
    def flash_attn(self) -> bool:
        return self.engine.flash_attn

    @property
    def thinks(self) -> bool:
        return self.engine.thinks

    def placement(self) -> tuple[int, int, str]:
        return self.engine.placement()

    def say(self, question: str) -> Said:
        tokens, text = self.engine.answer([{"role": "user", "content": question}],
                                          THOUGHT_TOKENS if self.thinks else ANSWER_TOKENS, self._go_on)
        return Said(tokens, text)

    def speed(self) -> tuple[float, roofline.Load]:
        self.engine.write(SPEED_PROMPT, 32, self._go_on)       # the first tokens wake the card up
        found = [self.engine.write(SPEED_PROMPT, SPEED_TOKENS, self._go_on).tok_s for _ in range(3)]
        tokens = len(self.engine.words(SPEED_PROMPT)) + SPEED_TOKENS / 2
        return statistics.median(found), self.shape.load(tokens, self.flash_attn, self.kind)

    def close(self) -> None:
        self.engine.close()


def loader(path: Path, guard: Guard, context: int = CONTEXT, kind: str = "F16") -> Callable[[], LoadedModel]:
    return lambda: LoadedModel(path, guard, context, kind)
