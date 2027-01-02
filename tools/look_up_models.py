"""Asks Hugging Face about every file of specs/models_catalog.json, and refuses a list with a wrong number in it.

    python tools/look_up_models.py              each file: is it there, with this size, SHA-256 and license?
    python tools/look_up_models.py --shapes     also reads the header of each GGUF file and compares the numbers in it
    python tools/look_up_models.py --describe OWNER/NAME FILE.gguf      prints an entry for a new one

Nothing is downloaded but headers: a HEAD request names size and SHA-256, and of a GGUF file only the first megabytes
are read, where its shape stands. The requests name no person and no machine.
"""

import argparse
import json
import re
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from karoptimus.engine.gguf_meta import Shape, WrongModel, read_header  # noqa: E402
from karoptimus.registry import models as registry  # noqa: E402

SITE = "https://huggingface.co"
ADDRESS = re.compile(rf"{SITE}/([\w.-]+/[\w.-]+)/resolve/([0-9a-f]{{40}})/([\w./-]+)")
# How Hugging Face writes the licenses that the list names. A tag may also stand at the makers' own page.
TAGS = {"Apache-2.0": "apache-2.0", "MIT": "mit", "Gemma Terms of Use": "gemma",
        "Llama 3.1 Community License": "llama3.1", "Llama 3.2 Community License": "llama3.2",
        "DeepSeek Model License": "deepseek-license", "Llama 4 Community License": "llama4",
        "CreativeML Open RAIL-M": "creativeml-openrail-m",
        "Qwen Research License": "qwen-research", "CreativeML Open RAIL++-M": "openrail++", "LTX Open RAIL-M": "other"}
HEAD_BYTES = (4_000_000, 16_000_000, 48_000_000)


class _Stay(urllib.request.HTTPRedirectHandler):
    """The answer of Hugging Face itself names the sum of the file. The store behind it doesn't."""

    def redirect_request(self, *_):
        return None


def head(url: str) -> dict:
    asked = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "model-list-check"})
    try:
        answer = urllib.request.build_opener(_Stay).open(asked, timeout=30)
    except urllib.error.HTTPError as told:
        if told.code not in (301, 302, 303, 307, 308):
            raise
        answer = told
    if "X-Linked-ETag" not in answer.headers and answer.headers.get("Location", "").startswith("/"):
        return head(SITE + answer.headers["Location"])          # the repository has another name now
    return {"sha256": answer.headers.get("X-Linked-ETag", "").strip('"'),
            "size_bytes": int(answer.headers.get("X-Linked-Size", 0))}


def page(url: str) -> int:
    asked = urllib.request.Request(url, headers={"User-Agent": "model-list-check"})
    try:
        with urllib.request.urlopen(asked, timeout=30) as answer:
            return answer.status
    except urllib.error.HTTPError as told:
        return told.code


def about(repository: str, revision: str = "main") -> dict:
    asked = urllib.request.Request(f"{SITE}/api/models/{repository}/revision/{revision}",
                                   headers={"User-Agent": "model-list-check"})
    with urllib.request.urlopen(asked, timeout=30) as answer:
        return json.load(answer)


def licenses(repository: str, revision: str = "main") -> set[str]:
    told = about(repository, revision)
    card = told.get("cardData") or {}
    return {tag.removeprefix("license:") for tag in told.get("tags", []) if tag.startswith("license:")} | {
        str(card[key]) for key in ("license", "license_name") if card.get(key)}


def far_shape(url: str, size: int) -> Shape:
    """The shape out of the first megabytes. The rest of the file is a hole, so its length is right."""
    for most in HEAD_BYTES:
        asked = urllib.request.Request(url, headers={"User-Agent": "model-list-check",
                                                     "Range": f"bytes=0-{min(most, size) - 1}"})
        with urllib.request.urlopen(asked, timeout=120) as answer, tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "head.gguf"
            path.write_bytes(answer.read(most))
            with open(path, "r+b") as file:
                file.truncate(size)
            try:
                return read_header(path).shape
            except WrongModel as error:
                told = error
    raise told


def describe(repository: str, name: str) -> str:
    revision = about(repository)["sha"]
    url = f"{SITE}/{repository}/resolve/{revision}/{name}"
    found = head(url)
    entry = {"url": url, "sha256": found["sha256"], "size_bytes": found["size_bytes"]}
    try:
        seen = far_shape(url, found["size_bytes"]) if name.endswith(".gguf") else None
    except WrongModel:          # the eyes of a language model, or a model for images: no words, so no forecast
        seen = None
    if seen:
        entry |= {"weights_gb": found["size_bytes"] / 1e9, "read_gb": seen.read_gb, "architecture": seen.architecture,
                  "layers": seen.layers, "heads": seen.heads, "kv_heads": seen.kv_heads, "head_width": seen.head_width,
                  "context_length": seen.context_length}
        if seen.experts:
            entry |= {"experts": seen.experts, "experts_used": seen.experts_used}
    return f"{json.dumps(entry)}\nlicense here: {', '.join(sorted(licenses(repository))) or 'not named'}"


def wrong(file: dict, license_name: str, origin: str | None) -> list[str]:
    """What the list says otherwise than Hugging Face about one file."""
    repository, revision, _ = ADDRESS.fullmatch(file["url"]).groups()
    found, told = head(file["url"]), []
    for key in ("sha256", "size_bytes"):
        if found[key] != file[key]:
            told.append(f"{key} is {found[key]} there and {file[key]} here")
    if license_name not in TAGS:
        told.append(f"unknown license {license_name}")
    elif TAGS[license_name] not in licenses(repository, revision) | (licenses(origin) if origin else set()):
        told.append(f"neither {repository} nor its origin names {license_name}")
    return told


def main() -> int:
    asked = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    asked.add_argument("--shapes", action="store_true")
    asked.add_argument("--describe", nargs=2, metavar=("REPOSITORY", "FILE"))
    asked = asked.parse_args()
    if asked.describe:
        print(describe(*asked.describe))
        return 0
    bad = count = 0
    for entry in [*registry.installed_models(), *registry.installed_companions()]:
        if "guide" in entry and (code := page(entry["guide"])) != 200:
            count, bad = count + 1, bad + 1
            print(f"WRONG  {entry['id']}: {entry['guide']} answers {code}")
        for file in entry.get("files") or [entry, *([entry["eyes"]] if "eyes" in entry else [])]:
            told = wrong(file, file.get("license", entry["license"]), file.get("origin", entry.get("origin")))
            if asked.shapes and "layers" in file and not told:
                far, near = far_shape(file["url"], file["size_bytes"]), registry.shape(entry)
                told += [f"{key} is {getattr(far, key)} there and {getattr(near, key)} here" for key in
                         Shape.__dataclass_fields__ if getattr(far, key) != getattr(near, key)
                         ] if far.architecture == near.architecture else ["another architecture"]
            count, bad = count + 1, bad + bool(told)
            print(f"{'WRONG' if told else 'right'}  {entry['id']}: {file['url'].rsplit('/', 1)[1]}"
                  + "".join(f"\n       {line}" for line in told), flush=True)
    print(f"{count} files, {bad} wrong")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
