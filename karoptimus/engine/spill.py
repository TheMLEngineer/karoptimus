"""A model that is larger than the fast memory, or slower than people read. It may run all the same, if the person wants
it to: the card takes as many layers as really fit, and the processor does the rest out of the main memory. What doesn't
even fit there is read from the drive again and again.

Nothing here refuses a model. It says how the work is divided and, only where both speeds were measured on this very
machine, about how fast it will write. Pure: whoever asks brings the numbers.
"""

from dataclasses import dataclass

from karoptimus.engine import matcher, roofline
from karoptimus.engine.gguf_meta import Shape

WORK_GB = 0.5           # what the engine needs on the card for its sums, on top of the layers
RAM_ETA = 0.45          # what a processor reaches of the measured copy speed while it calculates its layers
RAM, DRIVE, PROCESSOR = "Uses system RAM", "Reads from your drive", "Runs on the processor"
SECTION, NOTE = "May run slowly on your {}", "They may work slowly here, but you can still download and try them."
BADGE = "May run slowly"
LATER = "Speed after first use"


@dataclass(frozen=True)
class RamLook:
    """The main memory right now. None: its speed isn't known."""
    free_gb: float
    gb_s: float | None = None


@dataclass(frozen=True)
class Here:
    """Both memories of this machine: the fast one as its report tells it, and the main one as it is right now."""
    fast: matcher.Memory
    ram_free_gb: float
    ram_gb_s: float | None = None

    @property
    def has_card(self) -> bool:
        return self.fast.where != "main memory"


@dataclass(frozen=True)
class Split:
    on_card: int            # layers. The engine counts the output as one more
    layers: int
    ram_gb: float           # what lies in the main memory, the chat of these layers included
    chat_gb: float          # the part of it that can't be read from the drive again
    drive: bool             # the main memory is too small as well

    @property
    def whole(self) -> bool:
        return self.on_card >= self.layers


def split(shape: Shape, card_free_gb: float | None, ram_free_gb: float, context: int = matcher.CONTEXT,
          kind: str = "F16", eyes_gb: float = 0.0) -> Split:
    """`card_free_gb` None: there is no card, or it shares its memory with the processor."""
    layers, chat = shape.layers + 1, shape.kv_gb(min(context, shape.context_length), kind)
    each = (shape.weights_gb + chat) / layers
    if card_free_gb is None:
        on_card = 0
    elif shape.weights_gb + chat + eyes_gb + matcher.SPARE_GB <= card_free_gb:
        on_card = layers
    else:
        on_card = max(0, min(layers - 1, int((card_free_gb - matcher.SPARE_GB - WORK_GB - eyes_gb) / each)))
    left = layers - on_card
    return Split(on_card, layers, left * each, left * chat / layers, left * each + matcher.SPARE_GB > ram_free_gb)


def speed(shape: Shape, here: Here, eyes_gb: float = 0.0) -> float | None:
    """Tokens a second with a chat of usual length. None: a part of it was never measured here, or the drive would
    decide it."""
    parts = split(shape, here.fast.free_gb if here.has_card else None, here.ram_free_gb, eyes_gb=eyes_gb)
    if parts.drive or not here.has_card or not here.fast.tells_speed:
        return None
    load = shape.load(min(matcher.CHAT_TOKENS, shape.context_length), here.fast.flash_attn)
    share = parts.on_card / parts.layers
    ms = roofline.token_ms(here.fast.machine, load) - here.fast.machine.t0_ms
    if parts.whole:
        return 1000 / (here.fast.machine.t0_ms + ms)
    if not here.ram_gb_s:
        return None
    return 1000 / (here.fast.machine.t0_ms + share * ms + (1 - share) * load.gb / (RAM_ETA * here.ram_gb_s) * 1000)


def _told(tok_s: float) -> str:
    return f"~{tok_s:.0f} tok/s" if tok_s >= 1.5 else "~1 tok/s" if tok_s >= 0.75 else "Under 1 tok/s"


def slow(one: dict, shape: Shape | None, here: Here | None) -> tuple[str, str] | None:
    """The honest tag of an entry of a report, for example ("~6 tok/s", "Uses system RAM"). None: it runs smoothly, as
    far as anybody can tell. `shape` None: a model that another engine runs, such as one for pictures."""
    if shape is None:
        if one["fits"]:
            return None
        if one.get("needs_a_card"):
            return "Can take hours" if one["kind"] == "video" else "Can take many minutes", PROCESSOR
        return LATER, RAM
    if one["fits"]:
        if matcher.usable(one):
            return None
        told = one.get("forecast_tok_s")
        if "compact" in one:        # nobody measured how fast this memory is, so nobody names a limit either
            return LATER, ""
        return (_told(told) if told else f"At most {max(1, one['limit_tok_s']):.0f} tok/s", "")
    if here is None:
        return LATER, RAM
    eyes = one.get("eyes_gb", 0)
    if split(shape, here.fast.free_gb if here.has_card else None, here.ram_free_gb, eyes_gb=eyes).drive:
        return "Very slow", DRIVE
    found = speed(shape, here, eyes)
    return (_told(found) if found else LATER), RAM
