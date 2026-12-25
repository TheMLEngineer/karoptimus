"""The speed forecast. A chip can't write tokens faster than it reads the model, so memory speed sets the limit.

limit = GB/s / GB read per token, forecast = eta x limit. eta is the share of the limit that this machine really
reaches with a small reference model.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Forecast:
    limit_tok_s: float
    forecast_tok_s: float


def limit(bandwidth_gb_s: float, gb_per_token: float) -> float:
    if bandwidth_gb_s <= 0 or gb_per_token <= 0:
        raise ValueError("bandwidth and size must be above zero")
    return bandwidth_gb_s / gb_per_token


def calibrate(tok_s: float, bandwidth_gb_s: float, gb_per_token: float) -> float:
    """eta from a measurement. Above 1 means that something was measured wrongly, so it isn't hidden here."""
    return tok_s / limit(bandwidth_gb_s, gb_per_token)


def forecast(bandwidth_gb_s: float, gb_per_token: float, eta: float) -> Forecast:
    if eta <= 0:
        raise ValueError("eta must be above zero")
    top = limit(bandwidth_gb_s, gb_per_token)
    return Forecast(top, eta * top)
