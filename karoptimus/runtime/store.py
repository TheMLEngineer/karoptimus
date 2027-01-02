"""Every report of this machine and of a fleet, in one SQLite file, so that a list of a thousand runs opens at once.

The bundles stay the truth, and this is only their index. One thread writes, one commit for each node, so five hundred
nodes that report at the same moment never lock each other out.
"""

import json
import queue
import sqlite3
import threading
from collections.abc import Iterable
from concurrent.futures import Future
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path

from karoptimus.contracts.types import Measurement

LOCAL, FLEET = "LOCAL", "FLEET"
_TABLES = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    scope_type TEXT NOT NULL CHECK(scope_type IN ('LOCAL', 'FLEET')),
    fleet_id TEXT,
    rack_id TEXT,
    node_id TEXT NOT NULL,
    hostname TEXT NOT NULL,
    ts_utc TEXT NOT NULL,
    verdict TEXT NOT NULL,
    bundle_path TEXT NOT NULL,
    summary_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS measurements (
    run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    test_id TEXT NOT NULL,
    subsystem TEXT NOT NULL,
    name TEXT NOT NULL,
    value REAL,
    unit TEXT NOT NULL,
    verdict TEXT NOT NULL,
    provenance TEXT NOT NULL,
    note_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_scope ON runs(scope_type, fleet_id, rack_id, ts_utc DESC);
CREATE INDEX IF NOT EXISTS idx_measurements_run ON measurements(run_id);
"""


@dataclass(frozen=True)
class Row:
    run_id: str
    scope_type: str
    fleet_id: str | None
    rack_id: str | None
    node_id: str
    hostname: str
    ts_utc: str
    verdict: str
    bundle_path: str
    summary_json: str


class Store:
    def __init__(self, path: Path, local_machine_id: str):
        self.path, self.local_machine_id = path, local_machine_id
        self._asked: queue.SimpleQueue = queue.SimpleQueue()
        self._lock, self._writer = threading.Lock(), None
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._open()) as file, file:
            file.executescript(_TABLES)

    def _open(self) -> sqlite3.Connection:
        file = sqlite3.connect(self.path, timeout=5)
        try:
            for wish in ("journal_mode=WAL", "synchronous=NORMAL", "busy_timeout=5000", "foreign_keys=ON"):
                file.execute(f"PRAGMA {wish}")
        except sqlite3.Error:
            file.close()
            raise
        return file

    # ---- Writing: from any thread, done by one ----

    def add(self, row: Row, measurements: Iterable[Measurement]) -> Future:
        """A run that is here already is replaced as a whole. The answer comes when it's on the drive."""
        done: Future = Future()
        with self._lock:
            if self._writer is None:
                self._asked = queue.SimpleQueue()       # its own, so the end of one writer never ends the next
                self._writer = threading.Thread(target=self._write, args=(self._asked,), name="store", daemon=True)
                self._writer.start()
            self._asked.put((row, list(measurements), done))
        return done

    def _write(self, orders: queue.SimpleQueue) -> None:
        file = None
        while (order := orders.get()) is not None:
            row, measurements, done = order
            # From here on nobody can take the order back. Who did so before still gets it written, but isn't told:
            # an answer to somebody who is gone would end this thread, and with it every later order.
            told = done.set_running_or_notify_cancel()
            try:
                file = file or self._open()
                with file:
                    file.execute("DELETE FROM runs WHERE run_id = ?", (row.run_id,))
                    file.execute(f"INSERT INTO runs VALUES ({', '.join('?' * 10)})", tuple(asdict(row).values()))
                    file.executemany("INSERT INTO measurements VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                        (row.run_id, one.test_id, one.subsystem, one.name, one.value, one.unit, one.verdict.value,
                         one.provenance.value, one.engineering_note and json.dumps(asdict(one.engineering_note)))
                        for one in measurements])
                if told:
                    done.set_result(None)
            except Exception as error:      # told to the one who asked. The next node still gets its turn
                if told:
                    done.set_exception(error)
        if file:
            file.close()

    def close(self) -> None:
        """Everything that was asked for is written first."""
        with self._lock:
            writer, self._writer = self._writer, None
            if writer:
                self._asked.put(None)
        if writer:
            writer.join(10)

    # ---- Reading ----

    def _ask(self, sql: str, *values: object) -> list[tuple]:
        with closing(self._open()) as file:
            return file.execute(sql, values).fetchall()

    def runs(self, scope: str = LOCAL, fleet_id: str | None = None, rack_id: str | None = None,
             node_id: str | None = None, most: int = 1000) -> list[Row]:
        """The newest first."""
        asked = {"scope_type": scope, "fleet_id": fleet_id, "rack_id": rack_id, "node_id": node_id}
        asked = {name: value for name, value in asked.items() if value is not None}
        return [Row(*found) for found in self._ask(
            f"SELECT * FROM runs WHERE {' AND '.join(f'{name} = ?' for name in asked)} "
            "ORDER BY ts_utc DESC, rowid DESC LIMIT ?", *asked.values(), most)]

    def numbers(self, run_id: str) -> list[dict]:
        """The measured values of one run, for the words of Karo."""
        names = ("test_id", "subsystem", "name", "value", "unit", "verdict", "provenance", "note_json")
        return [dict(zip(names, found, strict=True)) for found in self._ask(
            f"SELECT {', '.join(names)} FROM measurements WHERE run_id = ? ORDER BY rowid", run_id)]

    def fleets(self) -> list[str]:
        return [name for (name,) in self._ask(
            "SELECT DISTINCT fleet_id FROM runs WHERE scope_type = 'FLEET' ORDER BY fleet_id")]

    def fleet_count(self) -> int:
        return len(self.fleets())

    def is_local(self, report: dict) -> bool:
        """By the ID that this machine gave itself once. Two machines may have the same processor."""
        return report["machine"].get("id") == self.local_machine_id
