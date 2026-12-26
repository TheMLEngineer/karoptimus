"""Reads JSON strictly and checks documents against the three schemas from the spec."""

import json
import math
import re
from datetime import datetime
from functools import cache
from importlib.resources import files

from jsonschema import Draft202012Validator, FormatChecker

NAMES = ("report", "telemetry", "measurement")
MAX_ERRORS = 5

_formats = FormatChecker(formats=["uuid"])
_DATE_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)", re.ASCII)


# jsonschema skips "date-time" without a word when an extra package is missing.
# A check that is silently off is worse than none, so this project brings its own.
@_formats.checks("date-time", raises=ValueError)
def _is_date_time(value: object) -> bool:
    if not isinstance(value, str):
        return True
    if not _DATE_TIME.fullmatch(value):
        return False
    datetime.fromisoformat(value)
    return True


class SchemaError(ValueError):
    """A document that breaks its schema, or text that isn't strict JSON."""


def _refuse_constant(text: str) -> float:
    raise SchemaError(f"{text} is not allowed in JSON; it travels as the string \"{text}\"")


def _finite_float(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise SchemaError(f"the number {text[:40]} is too large")
    return number


def _no_double_keys(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise SchemaError("the same key appears twice in one object")
    return result


def read_json(text: str | bytes) -> object:
    """Strict JSON: no NaN, no Infinity, no number that overflows to infinity, no double keys."""
    try:
        if isinstance(text, bytes):
            text = text.decode("utf-8")
        return json.loads(text, parse_constant=_refuse_constant, parse_float=_finite_float,
                          object_pairs_hook=_no_double_keys)
    except SchemaError:
        raise
    except (ValueError, RecursionError) as error:
        raise SchemaError(f"not readable as JSON: {error}") from None


def write_json(document: object) -> str:
    """One form everywhere: sorted keys, no spaces, no NaN. So the same content has the same bytes on every system."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False)


@cache
def schema(name: str) -> dict:
    return json.loads(files(__package__).joinpath(f"{name}.schema.json").read_text(encoding="utf-8"))


@cache
def _validator(name: str) -> Draft202012Validator:
    Draft202012Validator.check_schema(schema(name))
    return Draft202012Validator(schema(name), format_checker=_formats)


def check(name: str, document: object) -> None:
    """Raises SchemaError with the first few reasons when the document breaks its schema."""
    errors = []
    for error in _validator(name).iter_errors(document):
        errors.append(f"{error.json_path}: {error.message[:200]}")
        if len(errors) == MAX_ERRORS:
            break
    if errors:
        raise SchemaError(f"{name}: " + "; ".join(errors))


def read_lines(name: str, data: bytes) -> list[dict]:
    """A JSON Lines file. Every line must pass, and `seq` must count 0, 1, 2 without a gap."""
    if data and not data.endswith(b"\n"):
        raise SchemaError(f"{name}: the last line is cut off")
    lines = []
    for number, text in enumerate(data.split(b"\n")[:-1]):
        line = read_json(text)
        check(name, line)
        if line["seq"] != number:
            raise SchemaError(f"{name}: line {number} carries seq {line['seq']}, so a line is lost")
        lines.append(line)
    return lines
