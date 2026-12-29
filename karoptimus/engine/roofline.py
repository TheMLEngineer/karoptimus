"""The speed forecast. For each token a chip reads the weights and the memory of the chat, so memory speed sets the
limit. A fixed part comes on top: starting the work, small sums, choosing the word.

    ms per token = t0 + 1000 x (weights / (eta_w x GB/s) + chat memory / (eta_kv x GB/s))
    limit        = GB/s / (weights + chat memory)

A small model spends much of its time in t0, a large one almost none. With one single factor for both, the forecast
from a small reference model would be far too low for a large one.
"""

from dataclasses import dataclass, replace

GPU_ETA_W, CPU_ETA_W = 0.80, 0.70       # what a chip reaches of its measured copy speed while it reads weights
KV_SHARE = 0.80                         # reading the chat memory is so much less even than reading the weights
KV_WITHOUT_FLASH = 0.45                 # and worse if the attention scores are written out and read again
SECOND_MODEL_GB = 2.0                   # weights from which a model spends nearly all its time reading
ETA_W_LEAST, ETA_W_MOST = 0.50, 0.98    # a measured share outside of this is a disturbed measurement
KV_BYTES = {"F16": 2.0, "Q8_0": 34 / 32, "Q4_0": 18 / 32}       # per value, with the scales of the packed kinds


@dataclass(frozen=True)
class Load:
    """What one token has to read, in GB. `scores_gb` is the extra traffic without flash attention."""
    weights_gb: float
    kv_gb: float = 0.0
    scores_gb: float = 0.0

    @property
    def gb(self) -> float:
        return self.weights_gb + self.kv_gb + self.scores_gb

    def point(self, model: str, tok_s: float, gb_s: float) -> dict:
        """One measured speed, as the history keeps it for later forecasts."""
        return {"model": model, "tok_s": tok_s, "gb_s": gb_s, "weights_gb": self.weights_gb, "kv_gb": self.kv_gb,
                "scores_gb": self.scores_gb}


@dataclass(frozen=True)
class Machine:
    """What this machine makes of its memory speed."""
    gb_s: float
    t0_ms: float
    eta_w: float
    eta_kv: float


@dataclass(frozen=True)
class Forecast:
    limit_tok_s: float
    forecast_tok_s: float

    @property
    def eta(self) -> float:
        """The share of the limit, inside the range that the report allows."""
        return min(1.0, max(0.01, self.forecast_tok_s / self.limit_tok_s))


def kv_gb(layers: int, tokens: float, kv_heads: int, head_width: int, kind: str = "F16") -> float:
    """The keys and values of all tokens that are really there. Room that is reserved but empty isn't read."""
    return 2 * layers * tokens * kv_heads * head_width * KV_BYTES[kind] / 1e9


def scores_gb(layers: int, heads: int, tokens: float) -> float:
    return 2 * layers * heads * tokens * 4 / 1e9


def token_ms(machine: Machine, load: Load) -> float:
    if machine.gb_s <= 0 or load.weights_gb <= 0 or machine.eta_w <= 0 or machine.eta_kv <= 0:
        raise ValueError("bandwidth, size and both shares must be above zero")
    return machine.t0_ms + 1000 * (load.weights_gb / (machine.eta_w * machine.gb_s)
                                   + (load.kv_gb + load.scores_gb) / (machine.eta_kv * machine.gb_s))


def forecast(machine: Machine, load: Load) -> Forecast:
    return Forecast(machine.gb_s / (load.weights_gb + load.kv_gb) if load.weights_gb > 0 else 0.0,
                    1000 / token_ms(machine, load))


def calibrate(tok_s: float, gb_s: float, load: Load, on_card: bool = True, flash_attn: bool = True) -> Machine:
    """t0 from one measurement with a small model. The two shares are the usual ones until a second point is known."""
    if tok_s <= 0:
        raise ValueError("the measured speed must be above zero")
    eta_w = GPU_ETA_W if on_card else CPU_ETA_W
    usual = Machine(gb_s, 0.0, eta_w, KV_SHARE * eta_w if flash_attn else KV_WITHOUT_FLASH)
    reading = token_ms(usual, load)
    if 1000 / tok_s >= reading:
        return replace(usual, t0_ms=1000 / tok_s - reading)
    faster = reading * tok_s / 1000     # better than usual. Then nothing is left for t0, and the shares are higher
    return replace(usual, eta_w=usual.eta_w * faster, eta_kv=usual.eta_kv * faster)


def refine(machine: Machine, first: tuple[Load, float], second: tuple[Load, float]) -> Machine:
    """A second point, load and tokens per second, turns a usual share into a measured one: the one of the weights if
    a larger model ran, at least 2 GB, and the one of the chat memory after a longer chat. A point that can't be right
    changes nothing."""
    (one, one_tok_s), (two, two_tok_s) = first, second
    more_ms, more_w = 1000 / two_tok_s - 1000 / one_tok_s, two.weights_gb - one.weights_gb
    ratio, other_model = machine.eta_kv / machine.eta_w, two.weights_gb >= SECOND_MODEL_GB > one.weights_gb
    if other_model:
        more_gb = more_w + (two.kv_gb + two.scores_gb - one.kv_gb - one.scores_gb) / ratio
    else:
        more_gb = two.kv_gb + two.scores_gb - one.kv_gb - one.scores_gb
    if more_ms <= 0 or more_gb <= 0 or (more_w and not other_model):
        return machine
    share = 1000 * more_gb / (more_ms * machine.gb_s)
    if not 0.05 <= share <= 1.2:
        return machine
    if other_model:
        share = min(ETA_W_MOST, max(ETA_W_LEAST, share))
        found = replace(machine, eta_w=share, eta_kv=share * ratio)
    else:
        found = replace(machine, eta_kv=share)
    return replace(found, t0_ms=max(0.0, 1000 / one_tok_s - token_ms(replace(found, t0_ms=0.0), one)))
