"""Reads the list of models and refuses an entry that could lead to a wrong file or a wrong forecast."""

import re
from functools import cache
from importlib.resources import files

import yaml

from karoptimus.engine.gguf_meta import Shape
from karoptimus.registry.load import CatalogError, _Loader, _need

VERSIONS = ("1.0", "1.1")
LISTS = ("best", "more", "research")
KEYS = {"id", "list", "rank", "parameters_b", "license", "url", "sha256", "size_bytes", "weights_gb", "read_gb",
        "architecture", "layers", "heads", "kv_heads", "head_width", "context_length"}
# Lists from 1.1 on also say what a model is for, and hold the companions. `family` makes the offer of a match varied,
# so a bundle with an older list keeps the choice that its own version made.
NEWER = {"name", "family", "kinds"}
EXPERTS = {"experts", "experts_used", "unfiltered", "origin", "eyes"}
KINDS = ("chat", "code", "reasoning", "vision")
COMPANION = {"id", "name", "kind", "family", "rank", "license", "engine", "guide", "start", "needs_gb", "files"}
COMPANION_MORE = {"needs_source", "maker_speed"}
COMPANION_KINDS = ("image", "audio", "video", "embed")
SIZES = ("rank", "size_bytes", "layers", "heads", "kv_heads", "head_width", "context_length")
# One exact commit, so that nobody can put another file behind the same address.
URL = re.compile(r"https://huggingface\.co/[\w.-]+/[\w.-]+/resolve/[0-9a-f]{40}/[\w.-]+\.gguf")
FILE = re.compile(r"https://huggingface\.co/[\w.-]+/[\w.-]+/resolve/[0-9a-f]{40}/(?:[\w-][\w.-]*/)*[\w-][\w.-]*")
PAGE = re.compile(r"https://[a-z0-9.-]+/[\w./-]*")


def _document(data: bytes) -> dict:
    try:
        document = yaml.load(data.decode("utf-8"), Loader=_Loader)      # the safe loader, minus aliases
    except (UnicodeDecodeError, yaml.YAMLError, RecursionError) as error:
        raise CatalogError(f"unreadable list of models: {str(error)[:200]}") from None
    _need(isinstance(document, dict) and document.get("schema_version") in VERSIONS,
          "unknown version of the model list")
    return document


def _known_file(name: str, file: object, address: re.Pattern) -> None:
    _need(isinstance(file, dict) and {"url", "sha256", "size_bytes"} <= set(file), f"{name}: a file isn't described")
    _need(address.fullmatch(str(file["url"])) is not None, f"{name}: the address names no exact commit")
    _need(re.fullmatch(r"[0-9a-f]{64}", str(file["sha256"])) is not None, f"{name}: broken SHA-256")
    _need(type(file["size_bytes"]) is int and file["size_bytes"] > 0, f"{name}: a size isn't a whole number")


def _different(entries: list[dict], *keys: str) -> None:
    for key in keys:
        _need(len({entry[key] for entry in entries}) == len(entries), f"two models with the same {key}")


def read_models(data: bytes) -> list[dict]:
    """The language models. KarOptimus can forecast their speed and try them itself."""
    document = _document(data)
    models, keys = document.get("models"), KEYS | (NEWER if document["schema_version"] != "1.0" else set())
    _need(isinstance(models, list) and bool(models), "the list of models is empty")
    for model in models:
        _need(isinstance(model, dict) and keys <= set(model) <= keys | EXPERTS, "a model has missing or unknown keys")
        name = str(model["id"])
        _need(re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,80}", name) is not None, f"{name!r:.90}: strange ID")
        _need(model["list"] in LISTS, f"{name}: unknown list")
        _need(all(type(model[key]) is int and model[key] > 0 for key in SIZES), f"{name}: a size isn't a whole number")
        _known_file(name, model, URL)
        if "eyes" in model:
            _known_file(name, model["eyes"], URL)
        _need("kinds" not in model or (bool(model["kinds"]) and set(model["kinds"]) <= set(KINDS)),
              f"{name}: unknown kind")
        _need(abs(model["weights_gb"] - model["size_bytes"] / 1e9) < 1e-6, f"{name}: two different sizes")
        _need(0 < model["read_gb"] <= model["weights_gb"], f"{name}: read_gb can't be right")
        _need(0 <= model.get("experts_used", 0) <= model.get("experts", 0), f"{name}: more experts asked than it has")
    _different(models, "id", "sha256", "rank")
    return models


def read_companions(data: bytes) -> list[dict]:
    """Models for images, sound, video and search. Other programs run them. Older lists have none."""
    found = _document(data).get("companions", [])
    _need(isinstance(found, list), "the companions are no list")
    for one in found:
        _need(isinstance(one, dict) and COMPANION <= set(one) <= COMPANION | COMPANION_MORE,
              "a companion has missing or unknown keys")
        name = str(one["id"])
        _need(re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,80}", name) is not None, f"{name!r:.90}: strange ID")
        _need(one["kind"] in COMPANION_KINDS, f"{name}: unknown kind")
        _need(PAGE.fullmatch(str(one["guide"])) is not None, f"{name}: strange address of its guide")
        _need(isinstance(one["files"], list) and bool(one["files"]), f"{name}: no files")
        for file in one["files"]:
            _known_file(name, file, FILE)
        on_card = sum(file["size_bytes"] for file in one["files"] if not file.get("main_memory")) / 1e9
        _need("needs_source" in one or abs(one["needs_gb"] - on_card) < 0.001, f"{name}: needs_gb isn't its files")
    _different(found, "id")
    return found


def shape(model: dict) -> Shape:
    return Shape(**{key: model[key] for key in ("weights_gb", "read_gb", "layers", "heads", "kv_heads", "head_width",
                                                "context_length", "architecture")},
                 experts=model.get("experts", 0), experts_used=model.get("experts_used", 0))


@cache
def installed_models_bytes() -> bytes:
    return files("karoptimus.registry").joinpath("models_catalog.yaml").read_bytes()


@cache
def installed_models() -> list[dict]:
    return read_models(installed_models_bytes())


@cache
def installed_companions() -> list[dict]:
    return read_companions(installed_models_bytes())
