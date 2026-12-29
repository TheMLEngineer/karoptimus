"""Files of the person, cut into passages, and which passage comes closest to a question. Pure, except for reading."""

import html
import os
import re
from dataclasses import dataclass
from operator import mul
from pathlib import Path

ENDINGS = (".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini", ".log",
           ".html", ".htm", ".xml", ".tex", ".srt", ".py", ".js", ".ts", ".java", ".c", ".h", ".cpp", ".cs", ".go",
           ".rs", ".sh", ".sql")
LARGEST = 2_000_000             # bytes of one file
MOST_FILES, MOST_PASSAGES = 500, 4000
_TAGS = re.compile(r"(?is)<(script|style|svg)\b.*?</\1\s*>|<!--.*?-->|<[^>]*>")
LONG, OVERLAP = 900, 120        # letters of a passage, and how much of the one before it repeats


@dataclass(frozen=True)
class Passage:
    file: Path
    text: str


@dataclass(frozen=True)
class Hit:
    file: Path
    text: str
    close: float                # 1.0: the same meaning


def readable(path: Path) -> bool:
    return path.suffix.lower() in ENDINGS and path.is_file() and not path.is_symlink()


def files_in(chosen: list[Path]) -> list[Path]:
    """Files as they were chosen, and the readable ones of a folder. Hidden folders and links are left out."""
    found: dict[Path, None] = {}
    for one in chosen:
        if one.is_dir():
            for folder, inner, names in os.walk(one, followlinks=False):
                inner[:] = sorted(name for name in inner if not name.startswith((".", "node_modules", "__pycache__")))
                found |= {path: None for name in sorted(names) if not name.startswith(".")
                          and readable(path := Path(folder) / name)}
                if len(found) >= MOST_FILES:
                    break
        elif readable(one):
            found[one] = None
    return list(found)[:MOST_FILES]


def read(path: Path) -> str | None:
    """None: too large, or no text."""
    try:
        if path.stat().st_size > LARGEST:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data:
        return None
    text = data.decode("utf-8", errors="replace")
    if path.suffix.lower() not in (".html", ".htm"):
        return text
    return re.sub(r"[ \t]+", " ", html.unescape(_TAGS.sub(" ", text)))


def cut(text: str) -> list[str]:
    """Passages that end where a paragraph, a line or a word ends."""
    text, found, begin = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+(?=\n)|\r", "", text)).strip(), [], 0
    while begin < len(text):
        end = min(len(text), begin + LONG)
        if end < len(text):
            piece = text[begin:end]
            end = begin + next((at + len(mark) for mark in ("\n\n", "\n", ". ", " ")
                                if (at := piece.rfind(mark)) > LONG // 2), LONG)
        if passage := text[begin:end].strip():
            found.append(passage)
        if end >= len(text):
            break
        after = text.find(" ", end - OVERLAP, end)
        begin = after + 1 if after > begin else end
    return found


def closest(question: list[float], places: list[list[float]], passages: list[Passage], most: int = 6) -> list[Hit]:
    """The best passages, and of one file at most two."""
    ranked = sorted(((sum(map(mul, question, place)), number) for number, place in enumerate(places)), reverse=True)
    hits: list[Hit] = []
    for close, number in ranked:
        one = passages[number]
        if sum(hit.file == one.file for hit in hits) < 2:
            hits.append(Hit(one.file, one.text, close))
        if len(hits) == most:
            break
    return hits
