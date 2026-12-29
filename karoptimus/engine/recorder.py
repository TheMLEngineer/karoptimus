"""The flight recorder: one writer, no gaps, nothing private, nothing rewritten.

A run is a folder with three files. `telemetry.jsonl` and `measurements.jsonl` go into the bundle.
`recorder.sqlite3` holds the same lines and refuses UPDATE, DELETE and REPLACE.
"""

import getpass
import json
import os
import platform
import re
import socket
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path

from karoptimus.registry.load import TEST_ID
from karoptimus.schemas.load import SchemaError, check, read_lines, schema, write_json

TELEMETRY = "telemetry.jsonl"
MEASUREMENTS = "measurements.jsonl"
DATABASE = "recorder.sqlite3"
REMOVED = "[removed]"

# These fields hold only names from a fixed list in the schema, so there is nothing to clean.
_FIXED = {"kind", "event", "phase", "fault_class", "reason_code", "test_id", "missing", "throttle", "mode",
          "reference"}
_PATTERNS = [re.compile(pattern) for pattern in (
    r"(?i)\b[a-z]:[\\/][^\s\"']*",                          # C:\Users\name
    r"\\\\[^\s\"']+",                                       # \\server\share
    r"(?<![\w.])(?:~|/(?:[^\s/\"']+))/[^\s\"']*",           # /home/name/file, ~/file
    r"(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b",           # network card address
    r"(?i)\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b",  # UUID of a card or a drive
    r"(?i)\b(?:serial(?: ?(?:number|no\.?))?|s/n)\s*[:=#]?\s*\S+",
    # Looks like a serial number: 8 or more capital letters and digits. Hyphens don't count, or i9-14900HX would go.
    r"\b(?=[A-Z0-9-]*[0-9])(?=[A-Z0-9-]*[A-Z])(?=(?:-*[A-Z0-9]){8})[A-Z0-9][A-Z0-9-]*\b",
)]

_TABLES = """
CREATE TABLE telemetry (seq INTEGER PRIMARY KEY, line TEXT NOT NULL);
CREATE TABLE measurements (seq INTEGER PRIMARY KEY, line TEXT NOT NULL);
"""
_GUARD = """
CREATE TRIGGER {table}_no_update BEFORE UPDATE ON {table} BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER {table}_no_replace BEFORE INSERT ON {table}
WHEN EXISTS (SELECT 1 FROM {table} WHERE seq = NEW.seq) BEGIN SELECT RAISE(ABORT, 'append only'); END;
"""


def private_words() -> list[str]:
    """The words of this machine that must never reach the disk. A home folder ends with somebody's name, except on
    Android: there it's the app's own storage, which Flet calls `data` for everybody."""
    words = {os.environ.get(name, "") for name in ("USER", "LOGNAME", "USERNAME", "COMPUTERNAME", "HOSTNAME")}
    for ask in (getpass.getuser, socket.gethostname, platform.node, lambda: str(Path.home()),
                lambda: "" if str(Path.home()) == os.environ.get("FLET_APP_STORAGE_DATA") else Path.home().name):
        try:
            words.add(ask())
        except (OSError, KeyError, RuntimeError, ImportError):
            continue    # this system has no such name, so there is nothing to hide
    words |= {word.split(".")[0] for word in words if "/" not in word and "\\" not in word}
    return sorted((word for word in words if word), key=len, reverse=True)


class Filter:
    """Lets through only fields that the schema lists, and cleans the free text in them."""

    def __init__(self, metric_names: Iterable[str], private: Iterable[str] | None = None):
        self.metric_names = set(metric_names)
        words = private_words() if private is None else private
        self.words = [re.compile(rf"(?<![^\W_]){re.escape(word)}(?![^\W_])", re.IGNORECASE)
                      for word in words if word]

    def text(self, value: str) -> str:
        for pattern in (*self.words, *_PATTERNS):
            value = pattern.sub(REMOVED, value)
        return value

    def clean(self, value: object) -> object:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {key: self.clean(item) for key, item in value.items()}
        return [self.clean(item) for item in value] if isinstance(value, list) else value

    def line(self, name: str, line: dict) -> dict:
        allowed = schema(name)["properties"]
        kept = {key: value for key, value in line.items() if key in allowed}
        for key in ("values", "missing"):
            if isinstance(kept.get(key), dict) and name == "telemetry":
                sensors = allowed["values"]["properties"]
                kept[key] = {sensor: value for sensor, value in kept[key].items() if sensor in sensors}
        if name == "measurement":
            fields = schema(name)["$defs"]["metric"]["properties"]
            kept["metrics"] = [
                {key: value if key == "name" else self.clean(value) for key, value in metric.items() if key in fields}
                for metric in kept["metrics"] if metric.get("name") in self.metric_names]
        return {key: value if key in _FIXED or key == "metrics" else self.clean(value)
                for key, value in kept.items()}


def _to_disk(file) -> None:
    """Hands the bytes to the drive, not only to the system's cache."""
    file.flush()
    if sys.platform == "darwin":
        import fcntl
        try:
            fcntl.fcntl(file.fileno(), fcntl.F_FULLFSYNC)    # on a Mac, fsync alone may stop in the drive's cache
            return
        except OSError:
            pass    # not every file system on a Mac offers it; fsync below is the next best
    os.fsync(file.fileno())


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Recorder:
    """Every line gets its number, its time and its place on the disk under one lock."""

    def __init__(self, folder: Path, run_id: str, metric_names: Iterable[str], private: Iterable[str] | None = None,
                 clock: Callable[[], int] = time.monotonic_ns, utc: Callable[[], str] = utc_now):
        self.folder, self.run_id = Path(folder), run_id
        self.folder.mkdir(parents=True, exist_ok=True)
        self._filter = Filter(metric_names, private)
        self._clock, self._utc = clock, utc
        self._lock = threading.Lock()
        self._next = {"telemetry": 0, "measurement": 0}
        self._last_ns = 0
        # "x" refuses a folder that already holds a run: a recorder never writes over an old one.
        self._files = {"telemetry": open(self.folder / TELEMETRY, "x", encoding="utf-8", newline="\n"),
                       "measurement": open(self.folder / MEASUREMENTS, "x", encoding="utf-8", newline="\n")}
        self._db = sqlite3.connect(self.folder / DATABASE, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(_TABLES + _GUARD.format(table="telemetry") + _GUARD.format(table="measurements"))

    def begin(self, test_id: str | None = None) -> int:
        """Start of a run (no test ID) or of a test. On the disk before this returns."""
        return self._telemetry({"kind": "begin", "test_id": test_id}, safe=True)

    def end(self, test_id: str | None = None) -> int:
        """End of a run (no test ID) or of a test. On the disk before this returns."""
        return self._telemetry({"kind": "end", "test_id": test_id}, safe=True)

    def sample(self, test_id: str | None, **fields) -> int:
        return self._telemetry({**fields, "kind": "sample", "test_id": test_id})

    def event(self, event: str, test_id: str | None = None, detail: str = "", planted: bool = False) -> int:
        line = {"kind": "event", "test_id": test_id, "event": event, "detail": self._filter.text(detail)[:300]}
        return self._telemetry({**line, "planted": True} if planted else line, safe=True)

    def measure(self, phase: str, test_id: str | None, metrics: list[dict], fault_class: str | None = None,
                **fields) -> int:
        line = {**fields, "phase": phase, "test_id": test_id, "fault_class": fault_class, "metrics": metrics}
        return self._write("measurement", line, safe=True)

    def _telemetry(self, line: dict, safe: bool = False) -> int:
        if line["test_id"] is not None and not TEST_ID.fullmatch(line["test_id"]):
            raise SchemaError("not a test ID")
        return self._write("telemetry", line, safe)

    def _write(self, name: str, line: dict, safe: bool) -> int:
        line = self._filter.line(name, line)
        with self._lock:
            seq = self._next[name]
            self._last_ns = max(self._last_ns, self._clock())
            line |= {"v": 1, "run_id": self.run_id, "seq": seq, "t_mono_ns": self._last_ns}
            if name == "telemetry":
                line["t_utc"] = self._utc()
            check(name, line)
            text = write_json(line)
            if not self._db.in_transaction:
                self._db.execute("BEGIN")
            table = "telemetry" if name == "telemetry" else "measurements"
            self._db.execute(f"INSERT INTO {table} VALUES (?, ?)", (seq, text))
            self._files[name].write(text + "\n")
            self._files[name].flush()    # a killed process loses nothing that got this far
            if safe:
                self._db.execute("COMMIT")
                _to_disk(self._files[name])
            self._next[name] = seq + 1
        return seq

    def close(self) -> None:
        with self._lock:
            if self._db.in_transaction:
                self._db.execute("COMMIT")
            self._db.close()
            for file in self._files.values():
                _to_disk(file)
                file.close()

    def __enter__(self) -> "Recorder":
        return self

    def __exit__(self, *_) -> None:
        self.close()


def read_run(folder: Path) -> tuple[list[dict], list[dict]]:
    """Telemetry and measurement lines of a run, checked against their schemas."""
    telemetry, measurements = run_bytes(folder)
    return read_lines("telemetry", telemetry), read_lines("measurement", measurements)


def run_bytes(folder: Path) -> tuple[bytes, bytes]:
    """The two JSONL files as they are, minus a last line that a crash cut off."""
    telemetry, measurements = ((Path(folder) / name).read_bytes() for name in (TELEMETRY, MEASUREMENTS))
    return telemetry[:telemetry.rfind(b"\n") + 1], measurements[:measurements.rfind(b"\n") + 1]


def ended_utc(telemetry: list[dict]) -> str | None:
    """When the run ended. None means it never did, and that is a finding."""
    last = telemetry[-1] if telemetry else {}
    return last["t_utc"] if last.get("kind") == "end" and last["test_id"] is None else None


def database_lines(folder: Path, table: str) -> list[dict]:
    """The lines from SQLite, for comparing both copies."""
    if table not in ("telemetry", "measurements"):
        raise ValueError(f"no such table: {table}")
    db = sqlite3.connect(Path(folder) / DATABASE)
    try:
        return [json.loads(text) for (text,) in db.execute(f"SELECT line FROM {table} ORDER BY seq")]
    finally:
        db.close()
