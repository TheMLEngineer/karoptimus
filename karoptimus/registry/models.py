"""Reads the list of models and refuses an entry that could lead to a wrong file or a wrong forecast."""

import re
from functools import cache

import yaml

from karoptimus import specs
from karoptimus.engine.gguf_meta import Shape
from karoptimus.registry.load import CatalogError, _Loader, _need

VERSIONS = ("1.0", "1.1", "1.2")
LISTS = ("best", "more", "research")
KEYS = {"id", "list", "rank", "parameters_b", "license", "url", "sha256", "size_bytes", "weights_gb", "read_gb",
        "architecture", "layers", "heads", "kv_heads", "head_width", "context_length"}
# Lists from 1.1 on also say what a model is for, and hold the companions. `family` makes the offer of a match varied,
# so a bundle with an older list keeps the choice that its own version made.
NEWER = {"name", "family", "kinds"}
EXPERTS = {"experts", "experts_used", "unfiltered", "origin", "eyes"}
KINDS = ("chat", "code", "reasoning", "vision")
# Lists from 1.2 on say what a machine needs for a model, so that nobody is offered one that can't run there.
FLOORS = {"tier", "vram_est_mb", "min_ram_gb", "min_vram_gb"}
TIERS = ("entry", "mid", "workstation", "server")
BADGES = dict(zip(TIERS, ("Light and quick", "Balanced", "Strong", "The best there is"), strict=True))
ENGINES = {"stable-diffusion.cpp": "sd_image", "llama.cpp": "llama"}        # and "video" for everything that moves
COMPANION = {"id", "name", "kind", "family", "rank", "license", "engine", "guide", "start", "needs_gb", "files"}
COMPANION_MORE = {"needs_source", "maker_speed"}
COMPANION_KINDS = ("image", "audio", "video", "embed")
SIZES = ("rank", "size_bytes", "layers", "heads", "head_width", "context_length")
# One exact commit, so that nobody can put another file behind the same address.
URL = re.compile(r"https://huggingface\.co/[\w.-]+/[\w.-]+/resolve/[0-9a-f]{40}/[\w.-]+\.gguf")
FILE = re.compile(r"https://huggingface\.co/[\w.-]+/[\w.-]+/resolve/[0-9a-f]{40}/(?:[\w-][\w.-]*/)*[\w-][\w.-]*")
PAGE = re.compile(r"https://[a-z0-9.-]+/[\w./-]*")


def _document(data: bytes) -> dict:
    try:
        # Bundles from before version 2.0.0 hold the list as YAML. They must still replay.
        document = specs.read(data) if data.startswith(b"{") else yaml.load(data.decode("utf-8"), Loader=_Loader)
    except (ValueError, yaml.YAMLError, RecursionError) as error:
        raise CatalogError(f"unreadable list of models: {str(error)[:200]}") from None
    _need(isinstance(document, dict) and document.get("schema_version") in VERSIONS,
          "unknown version of the model list")
    return document


def _floors(document: dict) -> set[str]:
    return FLOORS if document["schema_version"] == "1.2" else set()


def _sound_floors(name: str, entry: dict) -> None:
    if "tier" in entry:
        _need(entry["tier"] in TIERS, f"{name}: unknown tier")
        _need(type(entry["vram_est_mb"]) is int and entry["vram_est_mb"] > 0, f"{name}: vram_est_mb can't be right")
        _need(all(type(entry[key]) in (int, float) for key in ("min_ram_gb", "min_vram_gb")) and
              entry["min_ram_gb"] > 0 <= entry["min_vram_gb"], f"{name}: a floor can't be right")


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
    models = document.get("models")
    keys = KEYS | (NEWER if document["schema_version"] != "1.0" else set()) | _floors(document)
    _need(isinstance(models, list) and bool(models), "the list of models is empty")
    _need(all(str(page).startswith("https://") for page in document.get("licenses", {}).values()),
          "the address of a license is no https address")
    for model in models:
        _need(isinstance(model, dict) and keys <= set(model) <= keys | EXPERTS, "a model has missing or unknown keys")
        name = str(model["id"])
        _need(re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,80}", name) is not None, f"{name!r:.90}: strange ID")
        _need(model["list"] in LISTS, f"{name}: unknown list")
        _need(all(type(model[key]) is int and model[key] > 0 for key in SIZES), f"{name}: a size isn't a whole number")
        _need(type(model["kv_heads"]) in (int, float) and model["kv_heads"] > 0, f"{name}: kv_heads can't be right")
        _sound_floors(name, model)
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
    document = _document(data)
    found, keys = document.get("companions", []), COMPANION | _floors(document)
    _need(isinstance(found, list), "the companions are no list")
    for one in found:
        _need(isinstance(one, dict) and keys <= set(one) <= keys | COMPANION_MORE,
              "a companion has missing or unknown keys")
        name = str(one["id"])
        _need(re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,80}", name) is not None, f"{name!r:.90}: strange ID")
        _sound_floors(name, one)
        _need(one["kind"] in COMPANION_KINDS, f"{name}: unknown kind")
        _need(PAGE.fullmatch(str(one["guide"])) is not None, f"{name}: strange address of its guide")
        _need(isinstance(one["files"], list) and bool(one["files"]), f"{name}: no files")
        for file in one["files"]:
            _known_file(name, file, FILE)
        on_card = sum(file["size_bytes"] for file in one["files"] if not file.get("main_memory")) / 1e9
        _need("needs_source" in one or abs(one["needs_gb"] - on_card) < 0.001, f"{name}: needs_gb isn't its files")
    _different(found, "id")
    return found


def license_page(entry: dict) -> str:
    """Where the license of a model can be read. Empty for a person's own file."""
    return installed_licenses().get(entry["license"], "")


def shape(model: dict) -> Shape:
    return Shape(**{key: model[key] for key in ("weights_gb", "read_gb", "layers", "heads", "kv_heads", "head_width",
                                                "context_length", "architecture")},
                 experts=model.get("experts", 0), experts_used=model.get("experts_used", 0))


def card(entry: dict) -> dict:
    """An entry of either kind in one and the same form, for whoever shows or routes it. Everything comes from the
    entry, so nothing stands in the list twice."""
    files = entry.get("files") or [entry, *([entry["eyes"]] if "eyes" in entry else [])]
    return {"id": entry["id"], "display_name": entry["name"], "modalities": entry.get("kinds") or [entry["kind"]],
            "engine": "video" if entry.get("kind") == "video" else
                      ENGINES.get(entry.get("engine", "llama.cpp"), entry.get("engine")),
            "quality_badge": BADGES[entry["tier"]], "license": entry["license"],
            "file_size_mb": round(sum(file["size_bytes"] for file in files) / 1e6),
            "urls": [file["url"] for file in files], "sha256": [file["sha256"] for file in files],
            **{key: entry[key] for key in sorted(FLOORS)}}


def runs_on(entry: dict, ram_gb: float | None, vram_gb: float | None) -> bool:
    """Does this machine reach the floors? `ram_gb` and `vram_gb` are everything it has, not what is free right now.
    None: nobody knows, and then nothing is ruled out. `vram_gb` 0: no graphics memory of its own."""
    if vram_gb and entry["min_vram_gb"] <= vram_gb and entry["vram_est_mb"] <= 1000 * vram_gb:
        return True
    if vram_gb == 0 and entry["min_vram_gb"] and entry.get("kind") == "video" and ram_gb is not None:
        return ram_gb >= max(entry["min_ram_gb"], entry["min_vram_gb"] * 1.6)       # shared memory, as in a Mac
    return ram_gb is None or (ram_gb >= entry["min_ram_gb"] and (not vram_gb or vram_gb >= entry["min_vram_gb"]))


def comfortable(entry: dict, ram_gb: float | None, vram_gb: float | None) -> bool:
    """It runs here and leaves room for everything else. A guess for a machine without a report."""
    if not runs_on(entry, ram_gb, vram_gb):
        return False
    room = 900 * vram_gb if vram_gb else 400 * ram_gb if ram_gb else None
    return room is None or entry["vram_est_mb"] <= room


def floor(entries: list[dict]) -> tuple[float, float]:
    """The least that any of them needs: graphics memory, or main memory if there is no graphics card."""
    if not entries:
        raise ValueError("no model, no floor")
    vram = min(max(entry["min_vram_gb"], entry["vram_est_mb"] / 1000) for entry in entries)
    return vram, min(max(entry["min_ram_gb"], entry["min_vram_gb"] * 1.6) for entry in entries)


@cache
def installed_models_bytes() -> bytes:
    return specs.text("models_catalog")


@cache
def installed_licenses() -> dict[str, str]:
    """Each license with the address of its text."""
    return _document(installed_models_bytes())["licenses"]


@cache
def installed_models() -> list[dict]:
    return read_models(installed_models_bytes())


@cache
def installed_companions() -> list[dict]:
    return read_companions(installed_models_bytes())
