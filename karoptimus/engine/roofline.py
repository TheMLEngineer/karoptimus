"""The speed forecast. For each new word, an AI model reads all its weights once, so memory speed sets the limit.

limit = GB/s ÷ GB read per token. No engine reaches it. η is the share that this machine reached with the small
reference model. forecast = η × limit.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Forecast:
    limit_tok_s: float
    forecast_tok_s: float


def limit(bandwidth_gb_s: float, gb_per_token: float) -> float:
    if bandwidth_gb_s <= 0 or gb_per_token <= 0:
        raise ValueError("the speed and the size must be larger than 0")
    return bandwidth_gb_s / gb_per_token


def calibrate(measured_tok_s: float, bandwidth_gb_s: float, gb_per_token: float) -> float:
    """η from a measured speed."""
    return measured_tok_s / limit(bandwidth_gb_s, gb_per_token)


def forecast(bandwidth_gb_s: float, gb_per_token: float, eta: float) -> Forecast:
    if not 0 < eta <= 1:
        raise ValueError(f"η is a share of the limit, not {eta:.2f}")
    most = limit(bandwidth_gb_s, gb_per_token)
    return Forecast(most, eta * most)
