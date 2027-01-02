"""One log for everything the app does, and nothing in it that a stranger may not read.

`session.jsonl` holds the newest lines, `session.old.jsonl` the ones before, together never more than 10 MB. It stays
on this machine. A person may copy the last lines, look at them, and decide.
"""

import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

MOST_BYTES, LAST = 10 * 1024 * 1024, 50


class Log:
    def __init__(self, path: Path, clean: Callable[[str], str], most: int = MOST_BYTES):
        """`clean` is the filter of the flight recorder. No word reaches the drive without it."""
        self.path, self._clean, self._half, self._lock = path, clean, most // 2, threading.Lock()
        self._before = path.with_name(f"{path.stem}.old{path.suffix}")

    def write(self, event: str, **more: object) -> None:
        """Never raises: a full drive must not stop the work that is told about."""
        words = {name: value if isinstance(value, bool | int | float | None) else self._clean(str(value))[:500]
                 for name, value in more.items()}
        at = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        line = (json.dumps({"at": at, "event": self._clean(event), **words}, ensure_ascii=False) + "\n").encode()
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if self.path.exists() and self.path.stat().st_size + len(line) > self._half:
                    self.path.replace(self._before)
                with open(self.path, "ab") as file:
                    file.write(line)
        except OSError:
            pass

    def last(self, count: int = LAST) -> str:
        """The debug trace that a person may copy."""
        lines: list[str] = []
        with self._lock:
            for path in (self._before, self.path):
                try:
                    lines += filter(None, path.read_text(encoding="utf-8", errors="replace").split("\n"))
                except OSError:
                    continue
        return "\n".join(lines[-count:])
