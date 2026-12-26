"""Reads the list of models and refuses an entry that could lead to a wrong file or a wrong forecast."""

import re
from functools import cache
from importlib.resources import files

import yaml

from karoptimus.engine.gguf_meta import Shape
from karoptimus.registry.load import CatalogError, _Loader, _need

LISTS = ("best", "more", "research")
KEYS = {"id", "list", "rank", "parameters_b", "license", "url", "sha256", "size_bytes", "weights_gb", "read_gb",
        "architecture", "layers", "heads", "kv_heads", "head_width", "context_length"}
EXPERTS = {"experts", "experts_used"}
SIZES = ("rank", "size_bytes", "layers", "heads", "kv_heads", "head_width", "context_length")
# One exact commit, so that nobody can put another file behind the same address.
URL = re.compile(r"https://huggingface\.co/[\w.-]+/[\w.-]+/resolve/[0-9a-f]{40}/[\w.-]+\.gguf")


def read_models(data: bytes) -> list[dict]:
    try:
        document = yaml.load(data.decode("utf-8"), Loader=_Loader)      # the safe loader, minus aliases
    except (UnicodeDecodeError, yaml.YAMLError, RecursionError) as error:
        raise CatalogError(f"unreadable list of models: {str(error)[:200]}") from None
    _need(isinstance(document, dict) and document.get("schema_version") == "1.0", "unknown version of the model list")
    models = document.get("models")
    _need(isinstance(models, list) and bool(models), "the list of models is empty")
    for model in models:
        _need(isinstance(model, dict) and KEYS <= set(model) <= KEYS | EXPERTS, "a model has missing or unknown keys")
        name = str(model["id"])
        _need(re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,80}", name) is not None, f"{name!r:.90}: strange ID")
        _need(model["list"] in LISTS, f"{name}: unknown list")
        _need(all(type(model[key]) is int and model[key] > 0 for key in SIZES), f"{name}: a size isn't a whole number")
        _need(URL.fullmatch(str(model["url"])) is not None, f"{name}: the address names no exact commit")
        _need(re.fullmatch(r"[0-9a-f]{64}", str(model["sha256"])) is not None, f"{name}: broken SHA-256")
        _need(abs(model["weights_gb"] - model["size_bytes"] / 1e9) < 1e-6, f"{name}: two different sizes")
        _need(0 < model["read_gb"] <= model["weights_gb"], f"{name}: read_gb can't be right")
        _need(0 <= model.get("experts_used", 0) <= model.get("experts", 0), f"{name}: more experts asked than it has")
    for key in ("id", "sha256", "rank"):
        _need(len({model[key] for model in models}) == len(models), f"two models with the same {key}")
    return models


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
