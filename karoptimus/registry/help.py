"""Reads the plain-English help: what a code means, and what a person can do."""

from functools import cache
from importlib.resources import files

import yaml

from karoptimus.registry.load import CatalogError, _Loader, _need, installed


def read_help(data: bytes, codes: set[str], reasons: set[str] | None = None) -> dict[str, dict]:
    """Every code of the catalog needs an entry, and no entry may be without a code. With `reasons`, the known reason
    codes, it's the other part: what to do if a test found no verdict."""
    try:
        document = yaml.load(data.decode("utf-8"), Loader=_Loader)      # the safe loader, minus aliases
    except (UnicodeDecodeError, yaml.YAMLError, RecursionError) as error:
        raise CatalogError(f"unreadable help texts: {str(error)[:200]}") from None
    _need(isinstance(document, dict) and document.get("schema_version") == "1.0", "unknown version of the help texts")
    entries, more = document.get("codes"), document.get("reasons")
    _need(isinstance(entries, dict) and set(entries) == codes, "the help texts and the catalog name different codes")
    _need(isinstance(more, dict), "no help for a test without a verdict")
    _need(reasons is None or set(more) <= reasons, "help for a reason code that the catalog doesn't know")
    for code, entry in [*entries.items(), *more.items()]:
        _need(isinstance(entry, dict) and set(entry) == {"means", "next"}, f"{code}: missing or unknown keys")
        steps = entry["next"]
        _need(isinstance(steps, list) and 1 <= len(steps) <= 3, f"{code}: one to three steps")
        _need(all(isinstance(text, str) and 10 <= len(text) <= 300 for text in (entry["means"], *steps)),
              f"{code}: a text is empty or too long")
    return entries if reasons is None else more


def _installed(reasons: set[str] | None = None) -> dict[str, dict]:
    data = files("karoptimus.registry").joinpath("help_codes.yaml").read_bytes()
    return read_help(data, {test["help_code"] for test in installed()["tests"]}, reasons)


@cache
def installed_help() -> dict[str, dict]:
    """By help code: for a FAIL or a NOTE."""
    return _installed()


@cache
def installed_reasons() -> dict[str, dict]:
    """By reason code: for a test without a verdict, where a person can do something about it."""
    return _installed(set(installed()["reason_codes"]))
