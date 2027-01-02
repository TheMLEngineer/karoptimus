"""The one place for facts about hardware and about models. Python and the website read the same two files.

    hardware_profiles.json   what a maker says about a chip, always with its source. It never judges
    models_catalog.json      models with an exact file, its size, its SHA-256 and its license
"""

import json
from importlib.resources import files


def text(name: str) -> bytes:
    return files(__name__).joinpath(f"{name}.json").read_bytes()


def _once(pairs: list[tuple[str, object]]) -> dict:
    if len(dict(pairs)) != len(pairs):
        raise ValueError("the same key appears twice")
    return dict(pairs)


def _no_constant(word: str) -> None:
    raise ValueError(f"{word} is no number")


def read(data: bytes) -> object:
    """JSON without double keys and without NaN. Raises ValueError, also for text that isn't UTF-8."""
    return json.loads(data.decode("utf-8"), object_pairs_hook=_once, parse_constant=_no_constant)
