"""The index of all reports: this machine by its own ID, a fleet by its racks, and one writer for everybody."""

import json
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from karoptimus.contracts.types import EngineeringNote, Measurement, Provenance, Verdict
from karoptimus.engine.history import History
from karoptimus.runtime.store import FLEET, LOCAL, Row, Store

BLOCKED = Measurement("COOL-03", "cooling", "Temperature of the processor", None, "°C", Verdict.UNAVAILABLE,
                      Provenance.UNAVAILABLE, "android_adpf",
                      engineering_note=EngineeringNote("The sensor is blocked.", "SELinux", "soak"))
SPEED = Measurement("VRAM-04", "gpu", "Speed of the card's memory", 518.0, "GB/s", Verdict.PASS,
                    Provenance.EMPIRICAL_SOAK, "nvml", 576.0, "silicon_register")


def row(run_id="r1", scope=LOCAL, node="me", at="2026-12-31T00:00:00Z", fleet=None, rack=None) -> Row:
    return Row(run_id, scope, fleet, rack, node, node, at, "OK", "x.zip", "{}")


@pytest.fixture
def store(tmp_path):
    made = Store(tmp_path / "karoptimus.db", str(uuid.uuid4()))
    yield made
    made.close()


def test_a_report_is_ours_by_its_id_and_never_by_its_processor(store):
    ours = {"machine": {"id": store.local_machine_id, "cpu": "Same"}}
    assert store.is_local(ours)
    assert not store.is_local({"machine": {"id": str(uuid.uuid4()), "cpu": "Same"}})
    assert not store.is_local({"machine": {"cpu": "Same"}})


def test_a_run_and_its_numbers_come_back(store):
    store.add(row(), [BLOCKED, SPEED]).result(5)
    blocked, speed = store.numbers("r1")
    assert blocked["value"] is None and json.loads(blocked["note_json"])["technical_reason"] == "SELinux"
    assert (speed["value"], speed["provenance"]) == (518.0, "EMPIRICAL_SOAK")
    store.add(row(at="2026-12-31T01:00:00Z"), [SPEED]).result(5)        # opened again: replaced, not doubled
    assert len(store.runs()) == 1 and len(store.numbers("r1")) == 1


def test_the_scopes_never_mix(store):
    asked = [store.add(row("mine"), []), store.add(row("a", FLEET, "a1", fleet="lab", rack="r1"), []),
             store.add(row("b", FLEET, "b1", "2026-12-31T02:00:00Z", fleet="lab", rack="r2"), [])]
    for one in asked:
        one.result(5)
    assert [one.run_id for one in store.runs()] == ["mine"]
    assert [one.run_id for one in store.runs(FLEET, "lab")] == ["b", "a"]
    assert [one.run_id for one in store.runs(FLEET, "lab", "r1")] == ["a"]
    assert store.fleet_count() == 1 and store.fleets() == ["lab"] and store.runs(FLEET, "other") == []


def test_five_hundred_nodes_report_at_once_and_nobody_is_locked_out(store):
    def report(number):
        return store.add(row(f"run {number}", FLEET, f"n{number}", fleet="lab", rack=f"r{number % 10}"),
                         [SPEED] * 20).result(60)
    with ThreadPoolExecutor(64) as crew:
        list(crew.map(report, range(500)))
    assert len(store.runs(FLEET, "lab")) == 500 and len(store.numbers("run 499")) == 20


def test_the_file_is_set_up_as_promised_and_a_wrong_scope_is_refused(store):
    with closing(store._open()) as file:
        told = [file.execute(f"PRAGMA {name}").fetchone()[0] for name in ("journal_mode", "synchronous",
                                                                          "busy_timeout")]
    assert told == ["wal", 1, 5000]
    with pytest.raises(sqlite3.IntegrityError):
        store.add(row(scope="CLOUD"), []).result(5)
    store.add(row("after"), []).result(5)       # the writer lives on
    assert store.runs()[0].run_id == "after"


def test_the_history_and_the_reports_share_one_file(tmp_path):
    history = History(tmp_path / "karoptimus.db")
    store = Store(tmp_path / "karoptimus.db", history.machine_id)
    store.add(row(), [SPEED]).result(5)
    history.add("2026-12-31T00:00:00Z", True, {"x": 1.0}, {}, "L1_SMOKE")
    store.close()
    again = History(tmp_path / "karoptimus.db")
    assert again.machine_id == store.local_machine_id and len(again.runs) == 1


def test_the_rows_and_the_id_of_version_1_are_taken_over(tmp_path):
    with closing(sqlite3.connect(tmp_path / "pulse.db")) as old, old:
        old.executescript("""CREATE TABLE machine (id TEXT NOT NULL);
            CREATE TABLE runs (seq INTEGER PRIMARY KEY, started_utc TEXT, level TEXT, clean INTEGER, data TEXT);
            CREATE TABLE starts (seq INTEGER PRIMARY KEY, boot TEXT, clean INTEGER);
            CREATE TABLE claims (boot TEXT PRIMARY KEY);
            INSERT INTO machine VALUES ('the same');
            INSERT INTO starts (boot, clean) VALUES ('monday', 1);
            INSERT INTO claims VALUES ('monday');""")
        old.execute("INSERT INTO runs (started_utc, level, clean, data) VALUES ('t', 'L1_SMOKE', 1, ?)",
                    (json.dumps({"values": {"x": 2.0}, "versions": {}, "facts": {}}),))
    before = (tmp_path / "pulse.db").read_bytes()
    history = History(tmp_path / "karoptimus.db")
    assert history.machine_id == "the same" and history.runs[0]["values"] == {"x": 2.0}
    assert history.starts == {"monday": True} and history.claimed("monday")
    assert (tmp_path / "pulse.db").read_bytes() == before


def test_an_order_that_was_taken_back_does_not_end_the_writer(store):
    """A stopped fleet takes its orders back. The next one must still be written."""
    held = [store.add(row(f"run-{number}"), [SPEED]) for number in range(300)]
    assert any([one.cancel() for one in held])
    assert store.add(row("after"), [SPEED]).result(20) is None
    assert len(store.runs()) == 301


def test_who_writes_after_the_end_gets_a_new_writer(store):
    """The window may close the store while a fleet still reports. Nothing is lost, and nobody waits for ever."""
    told = []
    for number in range(20):
        told.append(store.add(row(f"run-{number}"), [SPEED]))
        store.close()
    assert all(one.result(5) is None for one in told) and len(store.runs()) == 20
