"""The few text files that an app may read. A locked one looks like a missing one, because here both mean the same."""

from pathlib import Path


def text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def number(path: Path, divide_by: float = 1) -> float | None:
    try:
        return float(text(path) or "") / divide_by
    except ValueError:
        return None


def words(path: Path) -> dict[str, str]:
    """Lines such as "MemTotal:  7812345 kB", as a table."""
    pairs = (line.split(":", 1) for line in (text(path) or "").splitlines() if ":" in line)
    return {name.strip(): told.strip() for name, told in pairs}


def kilobytes(table: dict[str, str], name: str) -> int | None:
    told = table.get(name, "").split()
    return int(told[0]) * 1024 if told and told[0].isdigit() else None
