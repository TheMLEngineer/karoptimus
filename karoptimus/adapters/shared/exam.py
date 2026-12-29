"""llama.cpp's own exam, test-backend-ops: each operation of the engine on the card, compared with the processor.

It's a program of its own that the person builds or installs. KarOptimus only starts it and reads what it prints.
"""

import os
import re
import shutil
import struct
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from karoptimus.adapters.process import reap

NAME = "test-backend-ops"
LONGEST_S = 3600       # an RTX 4090 needs 4 to 7 minutes. After an hour the program hangs
# SPIR-V, the language of Vulkan's small programs. Each word has 32 bits, and an instruction begins with its length.
SPIRV, HEAD = 0x07230203, 20
STORE, CALL, ADD, SUBTRACT = 62, 12, 129, 131
OTHER_SUMS = (CALL, SUBTRACT, 127, 133, 136, 142, 144, 145, 146, 148)       # negate, times, divided, vectors, matrices
_COLOUR = re.compile(r"\x1b\[[\d;]*m")
_ERROR = re.compile(r"ERR = (\S+) > (\S+)")
_PASSED = re.compile(r"(\d+)/(\d+) tests passed")


@dataclass(frozen=True)
class Result:
    passed: int
    of: int
    kinds: int                  # different operations, and groups of them that the engine does in one go
    unsupported: int            # cases that this card doesn't offer, so the engine wouldn't use them either
    error: float                # the worst one, and the engine's own limit for that operation
    limit: float

    @property
    def over_limit(self) -> float:
        return self.error / self.limit


def _environment(folder: Path | None = None) -> dict[str, str]:
    own = {name: value for name, value in os.environ.items() if name != "GGML_VK_VISIBLE_DEVICES"}
    return own | ({"LD_LIBRARY_PATH": str(folder)} if folder else {})


def _told(command: list[str], *words: str) -> str:
    done = subprocess.run([*command, *words], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          errors="replace", timeout=60, env=_environment())
    return done.stdout + done.stderr


def device(command: list[str], card: str) -> str | None:
    """What the program calls this card, such as Vulkan1. A name that no operation has ends it before the first case."""
    found = re.findall(r"^ggml_vulkan: (\d+) = (.+?) \| ", _told(command, "-o", "NO_SUCH_OPERATION"), re.MULTILINE)
    return next((f"Vulkan{number}" for number, name in found if name.startswith(card)), None)


def server_device(command: list[str], card: str) -> str | None:
    """The same for llama-server, which tells it by itself. Left alone it spreads a model over all chips it finds."""
    found = re.findall(r"^\s+(\w+): (.+) \(\d+ MiB", _told(command, "--list-devices"), re.MULTILINE)
    return next((name for name, told in found if told.startswith(card)), None)


def read(told: str) -> Result | None:
    """The program names an error only if it's beyond the limit. So if all cases pass, the worst one is at most 1 limit,
    and that's what is written down: 1 of 1. Nothing if the program didn't get to its end."""
    told = _COLOUR.sub("", told)
    ends = _PASSED.findall(told)
    if not ends or int(ends[-1][1]) == 0:
        return None
    passed, of = map(int, ends[-1])
    beyond = [(float(error), float(limit)) for error, limit in _ERROR.findall(told)]
    if "NaN at index" in told or any(error != error for error, _ in beyond):
        worst = (float("nan"), 1.0)
    elif beyond:
        worst = max(beyond, key=lambda pair: pair[0] / pair[1])
    else:       # infinities, numbers written into a neighbour's place, or two answers to one question
        worst = (1.0, 1.0) if passed == of else (float("inf"), 1.0)
    return Result(passed, of, len(set(re.findall(r"^\s+(\w+)\(.*: OK\s*$", told, re.MULTILINE))),
                  len(re.findall(r": not supported \[", told)), *worst)


def take(command: list[str], where: str, go_on: Callable[[], None], operations: str | None = None,
         folder: Path | None = None) -> Result | None:
    """The exam on one card. It ends at once if the run ends. `folder`: the libraries come from there."""
    words = ["-b", where, *(["-o", operations] if operations else [])]
    if re.search(r"^\s+-j <n>", _told(command, "--help"), re.MULTILINE):        # older ones do one case after another
        words += ["-j", "4"]
    with tempfile.TemporaryFile() as told:
        process = subprocess.Popen([*command, *words], stdin=subprocess.DEVNULL, stdout=told, stderr=subprocess.DEVNULL,
                                   env=_environment(folder))
        try:
            end = time.monotonic() + LONGEST_S
            while process.poll() is None and time.monotonic() < end:
                go_on()
                time.sleep(0.05)
        finally:
            reap(process)
        told.seek(0)
        return read(told.read().decode(errors="replace"))


# ---- The planted fault ----

def _modules(data: bytes) -> Iterator[list[tuple[int, int]]]:
    """Each SPIR-V program in a file, as the places and the kinds of its instructions."""
    mark, at = struct.pack("<I", SPIRV), -1
    while (at := data.find(mark, at + 1)) >= 0:
        found, place = [], at + HEAD
        while place + 4 <= len(data):
            word = struct.unpack_from("<I", data, place)[0]
            if word == SPIRV or word >> 16 == 0:
                break
            found.append((place, word & 0xFFFF))
            place += 4 * (word >> 16)
        yield found


def places_of_additions(data: bytes) -> list[int]:
    """Where the programs do their addition that do nothing but add two numbers and store one."""
    places = []
    for module in _modules(data):
        kinds = [kind for _, kind in module]
        if kinds.count(ADD) == kinds.count(STORE) == 1 and not set(OTHER_SUMS) & set(kinds):
            places.append(module[kinds.index(ADD)][0])
    return places


def _belongs(path: Path) -> bool:
    return path.is_file() and (path.stem == NAME or path.suffix in (".dll", ".dylib") or ".so" in path.suffixes)


def files_gb(program: Path) -> float:
    return sum(path.stat().st_size for path in program.parent.iterdir()
               if _belongs(path) and not path.is_symlink()) / 1e9


def spoil(program: Path, folder: Path) -> int:
    """Copies the program into `folder` and flips one bit in each shader that adds two numbers: 129, add, becomes 131,
    subtract. Returns how many that were. The person's own files stay as they are."""
    changed = 0
    for path in program.parent.iterdir():
        if not _belongs(path):
            continue
        copy = Path(shutil.copy2(path, folder / path.name, follow_symlinks=False))
        if copy.is_symlink():
            continue
        data = bytearray(path.read_bytes())
        if places := places_of_additions(data):
            for place in places:
                data[place] ^= ADD ^ SUBTRACT
            copy.chmod(0o700)
            copy.write_bytes(data)
            changed += len(places)
    return changed
