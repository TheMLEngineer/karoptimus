"""Trying a model for real: loads it, asks it, times it, with the watchdog looking on the whole time."""

import statistics
from collections.abc import Callable
from pathlib import Path

from karoptimus.adapters.base import Stopped
from karoptimus.adapters.linux.engine import Engine
from karoptimus.adapters.linux.nvidia import NoNvidia, Nvidia
from karoptimus.adapters.linux.sensors import Sensors, card_source
from karoptimus.engine import roofline
from karoptimus.engine.gguf_meta import Shape, read_header
from karoptimus.engine.matcher import CONTEXT, SPARE_GB
from karoptimus.engine.setup import SPEED_PROMPT, DoesNotFit, Said
from karoptimus.engine.telemetry import Sidecar
from karoptimus.engine.watchdog import Watchdog
from karoptimus.registry.load import installed

ANSWER_TOKENS = 768         # room for a model that thinks before it answers
SPEED_TOKENS = 128


class _Nobody:
    """Outside a run nothing is written down."""

    def sample(self, *_: object, **__: object) -> None:
        pass


class Guard:
    """The watchdog of a run, for work outside of a run. `go_on` raises Stopped as soon as something is wrong."""

    def __init__(self) -> None:
        self.sensors = Sensors()
        try:
            self.nvidia: Nvidia | None = Nvidia()
        except NoNvidia:
            self.nvidia = None
        self.watchdog = Watchdog(installed()["watchdog"])
        sources = [*self.sensors.sources(), *([card_source(self.nvidia)] if self.nvidia else [])]
        self.sidecar = Sidecar(_Nobody(), self.watchdog, sources, 0.1)

    def __enter__(self) -> "Guard":
        self.watchdog.set_active(["gpu0"] if self.nvidia else [])
        self.sidecar.look_once()
        self.sidecar.__enter__()
        return self

    def __exit__(self, *_: object) -> None:
        self.sidecar.__exit__()
        if self.nvidia:
            self.nvidia.close()

    def go_on(self) -> None:
        self.sidecar.check()
        if self.watchdog.look():
            raise Stopped(self.watchdog.reason)

    def too_hot(self) -> str | None:
        """Before a long piece of work: is anything at its limit right now?"""
        self.sidecar.check()
        return self.watchdog.look()

    def free_gb(self) -> float:
        """Of the fast memory, right now and not when the report was made."""
        found = self.nvidia.memory_gb() if self.nvidia else self.sensors.memory_gb()
        return found[0] if found else 0.0


class LoadedModel:
    """One model on this machine, as engine/setup.py wants it."""

    def __init__(self, path: Path, guard: Guard, context: int = CONTEXT, kind: str = "F16"):
        self.shape: Shape = read_header(path).shape
        self.kind, self._go_on = kind, guard.go_on
        room = min(context, self.shape.context_length)
        needed, free = self.shape.weights_gb + self.shape.kv_gb(room, kind) + SPARE_GB, guard.free_gb()
        if needed > free:       # never load it anyway: other programs would lose their memory
            raise DoesNotFit(f"{needed:.1f} GB needed with the chat, and only {free:.1f} GB are free now")
        guard.go_on()
        try:
            self.engine = Engine(path, room, kv_kind=kind)
        except (ValueError, RuntimeError) as error:
            raise DoesNotFit(f"the engine can't load it: {error}"[:200]) from error

    @property
    def flash_attn(self) -> bool:
        return self.engine.flash_attn

    def placement(self) -> tuple[int, int, str]:
        return self.engine.placement()

    def say(self, question: str) -> Said:
        tokens, text = self.engine.answer([{"role": "user", "content": question}], ANSWER_TOKENS, self._go_on)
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
