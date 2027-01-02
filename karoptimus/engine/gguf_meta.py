"""What a GGUF model file says about itself. Reads only the header, never the weights, and needs no other package.

The file may come from anywhere, so nothing in it is believed: every count has an upper limit, every piece must really
be there, and a file that breaks a rule ends as one clear error.
"""

import os
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from karoptimus.engine import roofline

_SIZES = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
_TEXT, _LIST = 8, 9
VERSIONS = (2, 3)
MOST_FACTS, MOST_TENSORS, LONGEST_TEXT, LONGEST_LIST, DEEPEST = 100_000, 100_000, 50_000_000, 20_000_000, 4
SHORT_LIST = 1024       # shorter lists of numbers are kept, because some models name one value per layer


class WrongModel(RuntimeError):
    """The file isn't what it should be."""


@dataclass(frozen=True)
class Shape:
    """All that a forecast needs to know about a model."""
    weights_gb: float           # the whole file
    read_gb: float              # what the chip reads of it for one token
    layers: int
    heads: int
    kv_heads: float             # the mean over the layers
    head_width: int
    context_length: int
    architecture: str = ""
    experts: int = 0
    experts_used: int = 0

    def kv_gb(self, tokens: float, kind: str = "F16") -> float:
        return roofline.kv_gb(self.layers, tokens, self.kv_heads, self.head_width, kind)

    def load(self, tokens: float, flash_attn: bool = True, kind: str = "F16") -> roofline.Load:
        """What one token reads while so many tokens are in the chat."""
        return roofline.Load(self.read_gb, self.kv_gb(tokens, kind),
                             0.0 if flash_attn else roofline.scores_gb(self.layers, self.heads, tokens))


@dataclass(frozen=True)
class Header:
    facts: dict[str, object]
    tensors: dict[str, tuple[int, int]]     # name: place in the file and size, both in bytes
    file_bytes: int
    version: int = field(default=3)

    def fact(self, ending: str, instead: int | None = None) -> int:
        value = next((value for name, value in self.facts.items() if name.endswith(ending)), instead)
        if isinstance(value, list):
            value = max(value, default=0)
        if value is None:
            raise WrongModel(f"the model doesn't tell its {ending.rsplit('.', 1)[-1]}")
        return int(value)

    @property
    def architecture(self) -> str:
        return str(self.facts.get("general.architecture", ""))

    @property
    def layers(self) -> int:
        return self.fact(".block_count")

    @property
    def kv_heads(self) -> float:
        """One number for all layers, or a list with one per layer. Without either, each head has its own."""
        found = self._told(".attention.head_count_kv")
        if not isinstance(found, list) or not found:
            found = [found if isinstance(found, int) else self.fact(".attention.head_count")] * max(1, self.layers)
        return sum(heads * share for heads, share in zip(found, self._remembers(len(found)), strict=True)) / len(found)

    def _told(self, ending: str) -> object:
        return next((value for name, value in self.facts.items() if name.endswith(ending)), None)

    def _remembers(self, layers: int) -> list[float]:
        """How much of the usual keys and values each layer keeps. In some models only every fourth layer keeps any, the
        last ones use those of the layers before them, or most of them keep narrower ones."""
        every, borrowed = self.fact(".full_attention_interval", 0), self.fact(".shared_kv_layers", 0)
        narrow, pattern = self.fact(".attention.key_length_swa", 0), self._told(".sliding_window_pattern")
        width = self.fact(".attention.key_length", 0)
        if not narrow or not width or not isinstance(pattern, list) or len(pattern) != layers:
            narrow, width, pattern = 1, 1, [False] * layers
        return [0.0 if (every and (at + 1) % every) or at >= layers - borrowed else
                narrow / width if pattern[at] else 1.0 for at in range(layers)]

    @property
    def head_width(self) -> int:
        heads = self.fact(".attention.head_count")
        return self.fact(".attention.key_length", 0) or (self.fact(".embedding_length") // heads if heads else 0)

    @property
    def shape(self) -> Shape:
        found = Shape(self.file_bytes / 1e9, self.bytes_per_token / 1e9, self.layers,
                      self.fact(".attention.head_count"), self.kv_heads, self.head_width,
                      self.fact(".context_length"), self.architecture, self.fact(".expert_count", 0),
                      self.fact(".expert_used_count", 0))
        if min(found.read_gb, found.layers, found.heads, found.kv_heads, found.head_width, found.context_length) <= 0:
            raise WrongModel("the model names a size of zero")
        return found

    def cache_bytes(self, context: int = 2048) -> int:
        """The KV cache in FP16: two values per layer, token and channel."""
        return round(roofline.kv_gb(self.layers, context, self.kv_heads, self.head_width) * 1e9)

    @property
    def bytes_per_token(self) -> int:
        """What the chip reads for one token. The table of words is only looked up, unless it's also the last layer.
        Of a mixture of experts only the few that are asked are read."""
        table = self.tensors.get("token_embd.weight", (0, 0))[1] if "output.weight" in self.tensors else 0
        total = sum(size for _, size in self.tensors.values()) - table
        experts, used = self.fact(".expert_count", 0), self.fact(".expert_used_count", 0)
        if 0 < used < experts:
            asked = sum(size for name, (_, size) in self.tensors.items() if "_exps." in name)
            total -= round(asked * (1 - used / experts))
        return total


class _Reader:
    def __init__(self, file: BinaryIO):
        self.file = file

    def take(self, size: int) -> bytes:
        data = self.file.read(size)
        if len(data) != size:
            raise WrongModel("the header of the model is cut off")
        return data

    def number(self, form: str):
        return struct.unpack(form, self.take(struct.calcsize(form)))[0]

    def count(self, most: int, what: str) -> int:
        found = self.number("<Q")
        if found > most:
            raise WrongModel(f"the model claims {found} {what}, and that can't be right")
        return found

    def text(self) -> str:
        return self.take(self.count(LONGEST_TEXT, "letters in one word")).decode("utf-8", "replace")

    def value(self, kind: int, depth: int = 0) -> object:
        if kind == _TEXT:
            return self.text()
        if kind == _LIST:
            if depth >= DEEPEST:
                raise WrongModel("the model holds lists inside lists without an end")
            inner, count = self.number("<I"), self.count(LONGEST_LIST, "entries in one list")
            if inner in _SIZES:
                data = self.take(count * struct.calcsize(_SIZES[inner]))
                if count > SHORT_LIST:
                    return count        # nobody needs a long one, its length is enough
                return [number for number, in struct.iter_unpack(_SIZES[inner], data)]
            for _ in range(count):
                self.value(inner, depth + 1)
            return count
        if kind not in _SIZES:
            raise WrongModel(f"the model holds a value of the unknown kind {kind}")
        return self.number(_SIZES[kind])


def read_header(path: Path) -> Header:
    with open(path, "rb") as file:
        size = os.fstat(file.fileno()).st_size
        read = _Reader(file)
        if file.read(4) != b"GGUF":
            raise WrongModel("this isn't a GGUF file")
        version = read.number("<I")
        if version not in VERSIONS:
            raise WrongModel(f"GGUF version {version} is unknown here, only 2 and 3 are")
        tensor_count, fact_count = read.count(MOST_TENSORS, "tensors"), read.count(MOST_FACTS, "facts")
        facts, places = {}, []
        for _ in range(fact_count):
            name = read.text()
            facts[name] = read.value(read.number("<I"))
        for _ in range(tensor_count):
            name, sides = read.text(), read.number("<I")
            if sides > 8:
                raise WrongModel(f"a tensor with {sides} dimensions can't be right")
            if not name:        # a header that ends in a hole reads like this, and the sizes in it would be wrong
                raise WrongModel("the model holds a tensor without a name. Its header may be cut off")
            read.take(8 * sides + 4)
            places.append((read.number("<Q"), name))
        step = facts.get("general.alignment", 32)
        if not isinstance(step, int) or step <= 0:
            raise WrongModel("the model names an impossible alignment")
        begin = (file.tell() + step - 1) // step * step
    places.sort()
    ends = [place for place, _ in places[1:]] + [size - begin]
    if places and places[-1][0] > size - begin:
        raise WrongModel("the model names tensors behind the end of the file. It may be cut off")
    return Header(facts, {name: (begin + place, end - place) for (place, name), end in zip(places, ends, strict=True)},
                  size, version)
