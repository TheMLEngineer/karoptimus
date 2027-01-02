"""What this machine did before: one small SQLite file, kept on this machine and never part of a bundle.

Rows are only added, never changed and never deleted, and SQLite itself refuses both. Every row is on the drive before
the program goes on (write-ahead log, synchronous=FULL), so a machine that switches off keeps all rows before.
Only clean runs count as a reference: the detector was verified, the watchdog didn't stop, nothing failed.
"""

import json
import os
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from karoptimus.engine.baseline import baseline_ref
from karoptimus.engine.roofline import SECOND_MODEL_GB, Load
from karoptimus.runtime import atomic

LOOK_BACK = 1000        # runs that are read. Older ones stay in the file
PULSE = "PULSE"
DATABASE = "karoptimus.db"     # shared with runtime/store.py, which keeps the reports in tables of its own
BEFORE_2 = "pulse.db"          # where versions 1.x kept the same rows
_TABLES = """
CREATE TABLE IF NOT EXISTS machine (id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS history (seq INTEGER PRIMARY KEY, started_utc TEXT NOT NULL, level TEXT NOT NULL,
                                 clean INTEGER NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS starts (seq INTEGER PRIMARY KEY, boot TEXT NOT NULL, clean INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS claims (boot TEXT PRIMARY KEY);
""" + "".join(f"CREATE TRIGGER IF NOT EXISTS {table}_{verb.lower()} BEFORE {verb} ON {table} "
              f"BEGIN SELECT RAISE(ABORT, 'rows are only added'); END;\n"
              for table in ("machine", "history", "starts", "claims") for verb in ("UPDATE", "DELETE"))


def default_path() -> Path:
    if folder := os.environ.get("KAROPTIMUS_STATE"):
        return Path(folder) / DATABASE
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "karoptimus" / DATABASE


class History:
    def __init__(self, path: Path | None = None):
        self.path = path or default_path()
        self.runs: list[dict] = []
        self.starts: dict[str, bool] = {}
        try:
            self.machine_id = self._read()
        except sqlite3.DatabaseError as error:
            if isinstance(error, sqlite3.OperationalError):
                raise       # locked, or no room. That's no reason to put the file aside
            self._put_aside()
            self.machine_id = self._read()
        self.before = self._mark()      # how the run before this one ended
        self.before_at = self._mark_path().stat().st_mtime if self.before else 0.0     # and when its last test began

    # ---- The file ----

    def _open(self) -> closing:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        file = sqlite3.connect(self.path, timeout=10)
        try:
            file.execute("PRAGMA journal_mode=WAL")
            file.execute("PRAGMA synchronous=FULL")
        except sqlite3.DatabaseError:
            file.close()
            raise
        return closing(file)

    def _read(self) -> str:
        with self._open() as file:
            file.executescript(_TABLES)
            with file:
                file.execute("BEGIN IMMEDIATE")     # two programs that start together must not both be the first
                if not file.execute("SELECT 1 FROM machine").fetchone():
                    self._begin(file)
            (machine_id,) = file.execute("SELECT id FROM machine").fetchone()
            rows = file.execute("SELECT started_utc, level, clean, data FROM history ORDER BY seq DESC LIMIT ?",
                                (LOOK_BACK,)).fetchall()
            for started_utc, level, clean, data in reversed(rows):
                self.runs.append({"started_utc": started_utc, "level": level, "clean": bool(clean), **json.loads(data)})
            for boot, clean in file.execute("SELECT boot, clean FROM starts ORDER BY seq"):
                self.starts[boot] = bool(clean) and self.starts.get(boot, True)
        return machine_id

    def _begin(self, file: sqlite3.Connection) -> None:
        """The first row. What earlier versions kept is taken over, and their file stays as it is."""
        before = self.path.with_name(BEFORE_2)
        if before != self.path and before.is_file() and self._take_over(file, before):
            return
        try:
            old = json.loads(self.path.with_name("history.json").read_text(encoding="utf-8"))
            machine_id = str(old["machine_id"])
            runs = [(str(run["started_utc"]), str(run.get("level", "")), int(bool(run["clean"])),
                     json.dumps({"values": dict(run["values"]), "versions": dict(run["versions"]), "facts": {}}))
                    for run in old["runs"]]
            starts = [(str(boot), int(bool(clean))) for boot, clean in dict(old.get("starts", {})).items()]
        except (OSError, ValueError, KeyError, TypeError):
            machine_id, runs, starts = str(uuid.uuid4()), [], []
        file.execute("INSERT INTO machine VALUES (?)", (machine_id,))
        file.executemany("INSERT INTO history (started_utc, level, clean, data) VALUES (?, ?, ?, ?)", runs)
        file.executemany("INSERT INTO starts (boot, clean) VALUES (?, ?)", starts)

    @staticmethod
    def _take_over(file: sqlite3.Connection, before: Path) -> bool:
        """The rows of versions 1.x, with the ID of this machine. It must stay the same, or no report would be ours."""
        try:
            with closing(sqlite3.connect(f"{before.resolve().as_uri()}?mode=ro", uri=True, timeout=10)) as old:
                machine_id = old.execute("SELECT id FROM machine").fetchone()
                runs = old.execute("SELECT started_utc, level, clean, data FROM runs ORDER BY seq").fetchall()
                starts = old.execute("SELECT boot, clean FROM starts ORDER BY seq").fetchall()
                claims = old.execute("SELECT boot FROM claims").fetchall()
        except sqlite3.DatabaseError:
            return False
        if not machine_id:
            return False
        file.execute("INSERT INTO machine VALUES (?)", machine_id)
        file.executemany("INSERT INTO history (started_utc, level, clean, data) VALUES (?, ?, ?, ?)", runs)
        file.executemany("INSERT INTO starts (boot, clean) VALUES (?, ?)", starts)
        file.executemany("INSERT INTO claims VALUES (?)", claims)
        return True

    def _put_aside(self) -> None:
        """A file that is no database any more. It's kept under another name, in case somebody can still read it."""
        self.runs, self.starts = [], {}
        number = next(number for number in range(1, 10_000)
                      if not self.path.with_name(f"{self.path.name}.broken-{number}").exists())
        for ending in ("", "-wal", "-shm"):
            part = self.path.with_name(self.path.name + ending)
            if part.exists():
                part.replace(self.path.with_name(f"{self.path.name}.broken-{number}{ending}"))

    # ---- Did the last run come to its end? ----

    def _mark_path(self) -> Path:
        return self.path.with_name("last-run.json")

    def _mark(self) -> dict | None:
        try:
            mark = json.loads(self._mark_path().read_text(encoding="utf-8"))
            return {"ended": bool(mark["ended"]), "running_test": str(mark["running_test"])}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def mark(self, running_test: str, ended: bool = False) -> None:
        """On the drive before a test begins, so that a frozen machine still tells which test it was."""
        atomic.write(self._mark_path(), json.dumps({"ended": ended, "running_test": running_test}))

    # ---- How often did the machine start well? ----

    def start(self, boot: str, clean: bool) -> None:
        """One start counts once. If any run after it found a fault, it wasn't clean."""
        together = clean and self.starts.get(boot, True)
        if self.starts.get(boot) == together:
            return
        with self._open() as file, file:
            file.execute("INSERT INTO starts (boot, clean) VALUES (?, ?)", (boot, int(clean)))
        self.starts[boot] = together

    def claim(self, boot: str) -> bool:
        """True for the first one that asks after a start. Two entries for the autostart then make one Pulse."""
        try:
            with self._open() as file, file:
                file.execute("INSERT INTO claims VALUES (?)", (boot,))
            return True
        except sqlite3.IntegrityError:
            return False

    def claimed(self, boot: str) -> bool:
        """Only looks."""
        with self._open() as file:
            return file.execute("SELECT 1 FROM claims WHERE boot = ?", (boot,)).fetchone() is not None

    # ---- Runs ----

    def _clean(self) -> list[dict]:
        return [run for run in self.runs if run["clean"]]

    def _full(self) -> list[dict]:
        """Without Pulse, whose short tests are compared only with each other."""
        return [run for run in self._clean() if run["level"] != PULSE]

    def reference(self, name: str, higher_is_better: bool = True) -> float | None:
        return baseline_ref([run["values"][name] for run in self._full() if name in run["values"]], higher_is_better)

    def lowest(self, name: str) -> float | None:
        """For values with a floor, such as a fan at rest."""
        return min((run["values"][name] for run in self._full() if name in run["values"]), default=None)

    def other_speed(self, weights_gb: float) -> tuple[Load, float] | None:
        """What a model of the other class did here: at least 2 GB of weights for a small one, and the other way
        round. Of several the one furthest away, with the middle of its last three measurements."""
        points = [run["facts"]["speed"] for run in self._clean() if run["facts"].get("speed")]
        small = weights_gb < SECOND_MODEL_GB
        points = [point for point in points if (point["weights_gb"] >= SECOND_MODEL_GB) == small]
        if not points:
            return None
        chosen = (max if small else min)(points, key=lambda point: point["weights_gb"])["weights_gb"]
        last = [point for point in points if point["weights_gb"] == chosen][-3:]
        middle = sorted(last, key=lambda point: point["tok_s"])[len(last) // 2]
        return Load(middle["weights_gb"], middle["kv_gb"], middle["scores_gb"]), middle["tok_s"]

    def last_versions(self) -> dict[str, str] | None:
        return next((run["versions"] for run in reversed(self._clean()) if run.get("versions")), None)

    def add(self, started_utc: str, clean: bool, values: dict[str, float], versions: dict[str, str],
            level: str = "", facts: dict | None = None) -> None:
        data = {"values": values, "versions": versions, "facts": facts or {}}
        with self._open() as file, file:
            file.execute("INSERT INTO history (started_utc, level, clean, data) VALUES (?, ?, ?, ?)",
                         (started_utc, level, int(clean), json.dumps(data)))
        self.runs.append({"started_utc": started_utc, "level": level, "clean": clean, **data})
