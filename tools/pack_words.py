"""Packs the pronouncing dictionary of Carnegie Mellon University for `karoptimus/karo/g2p.py`.

    curl -LO https://raw.githubusercontent.com/cmusphinx/cmudict/74790861f652b15e4ac49015a90074ad62a27690/cmudict.dict
    python tools/pack_words.py cmudict.dict [--check]

The dictionary is under the BSD-2-Clause license, whose text stands in NOTICE. Its sounds become the signs of Kokoro.
"""

import argparse
import hashlib
import lzma
import re
import sys
from pathlib import Path

SOURCE = "81917843c7f44ce2b094ac63873c2c7a4cf802040792c455ba3ca406891c3d22"
OUT = Path(__file__).resolve().parent.parent / "karoptimus" / "karo" / "words_en.xz"
SIGNS = {"AA": "ɑ", "AE": "æ", "AO": "ɔ", "AW": "W", "AY": "I", "B": "b", "CH": "ʧ", "D": "d", "DH": "ð", "EH": "ɛ",
         "EY": "A", "F": "f", "G": "ɡ", "HH": "h", "IH": "ɪ", "IY": "i", "JH": "ʤ", "K": "k", "L": "l", "M": "m",
         "N": "n", "NG": "ŋ", "OW": "O", "OY": "Y", "P": "p", "R": "ɹ", "S": "s", "SH": "ʃ", "T": "t", "TH": "θ",
         "UH": "ʊ", "UW": "u", "V": "v", "W": "w", "Y": "j", "Z": "z", "ZH": "ʒ"}
WEIGHT = {"1": "ˈ", "2": "ˌ"}


def signs(sounds: list[str]) -> str:
    told = ""
    for sound in sounds:
        name, weight = sound.rstrip("012"), WEIGHT.get(sound[-1], "")
        told += weight + {"AH": "ʌ" if weight else "ə", "ER": "ɜɹ" if weight else "əɹ"}.get(name, SIGNS.get(name, ""))
    return told


def packed(source: bytes) -> bytes:
    if hashlib.sha256(source).hexdigest() != SOURCE:
        raise SystemExit("This isn't the version of the dictionary that is written down here")
    words = {}
    for line in source.decode("utf-8").splitlines():
        word, *sounds = line.split("#")[0].split() or [""]
        if re.fullmatch(r"[a-z][a-z'.-]*", word):           # one way to say each word, and no "(2)"
            words[word] = signs(sounds)
    text = "\n".join(f"{word}\t{told}" for word, told in sorted(words.items()))
    return lzma.compress(text.encode("utf-8"), format=lzma.FORMAT_XZ, preset=9 | lzma.PRESET_EXTREME)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dictionary", type=Path)
    parser.add_argument("--check", action="store_true", help="write nothing, say whether the file here is the same")
    asked = parser.parse_args()
    done = packed(asked.dictionary.read_bytes())
    if asked.check:
        sys.exit(0 if lzma.decompress(OUT.read_bytes()) == lzma.decompress(done) else "The packed file is another one")
    OUT.write_bytes(done)
    print(f"{OUT.name}: {len(done)} bytes")
