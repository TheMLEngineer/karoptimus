"""One conversation about one report: which model answers, its worker, and the proof that nothing left.

The command line and the window both use this. The conversation itself stays here, so it survives when the worker
goes to make room, and the next question starts a new one.
"""

import dataclasses
import json
from collections.abc import Callable
from pathlib import Path

from karoptimus.adapters.here import system
from karoptimus.engine import measured, overview
from karoptimus.engine.bundle import Replay
from karoptimus.engine.gpu_lease import IDLE_S, GPULeaseArbiter
from karoptimus.karo import chat, context, persona
from karoptimus.karo.egress import Proof, worst
from karoptimus.karo.worker import CONTEXT, Worker, new_worker
from karoptimus.registry import load as registry
from karoptimus.registry.help import device_noun, form_factor, installed_help
from karoptimus.registry.models import installed_models
from karoptimus.runtime import karo as ground
from karoptimus.runtime.cancel import CancellationToken
from karoptimus.runtime.store import LOCAL, Row, Store

LARGE, SMALL = "qwen3-4b-instruct-2507-q4_k_m", "qwen3-1.7b-q4_k_m"
TINY = "qwen2.5-0.5b-instruct-q4_k_m"       # reads poorly. Only for a phone that has no room for the small one
LARGE_FROM_GB, SMALL_FROM_GB = 6.0, 3.5
PHONE_CONTEXT = 6144        # the packet, four turns and an answer. A phone has no room to spare
PHONE_TOKENS = ground.PHONE_TOKENS     # a phone reads slowly, and somebody waits for the first word meanwhile


def total_ram_gb() -> float | None:
    """Of this machine, all in all. None: the system doesn't say."""
    from karoptimus.adapters import here
    found = here.sensors().memory_gb()
    return found[1] if found else None


def default_model(free_card_gb: float | None, free_phone_gb: float | None = None) -> str:
    """`free_card_gb` is None without a graphics card. Then the processor answers, and only a small model is quick.
    `free_phone_gb` is the free memory of a phone, and None on everything else."""
    if free_phone_gb is not None:
        return SMALL if free_phone_gb >= SMALL_FROM_GB else TINY
    return LARGE if free_card_gb is not None and free_card_gb >= LARGE_FROM_GB else SMALL


def choose(free_card_gb: float | None, is_here: Callable[[str], Path | None],
           free_phone_gb: float | None = None) -> tuple[str, Path | None]:
    """The model for this machine and its file. If only the smaller one is here, that one answers. Never a larger
    one, and on a computer never the reference model of the tests, because that one reads too poorly."""
    wanted = default_model(free_card_gb, free_phone_gb)
    path = is_here(wanted)
    if path is None and wanted == LARGE and (smaller := is_here(SMALL)):
        return SMALL, smaller
    return wanted, path


def vram_est_mb(model: Path) -> int | None:
    """What the ledger counts for this file. None for a file that isn't on our list: then only one model lies there."""
    name = "/" + Path(model).name
    return next((entry["vram_est_mb"] for entry in installed_models() if entry["url"].endswith(name)), None)


class OneReport:
    """The open report as the newest one of this machine, also if it's an older one. Fleets come from the store."""

    def __init__(self, opened: Replay, told: dict, store: Store | None):
        report = opened.report
        self._found, self._store = measured.of_report(report), store
        self._row = Row(report["run"]["id"], LOCAL, None, None, "me", "this machine", report["run"]["started_utc"],
                        report["verdict"]["status"], "", json.dumps(json.loads(measured.summary(report)) | {
                            "karo": told}))

    def runs(self, scope: str = LOCAL, *place: str | None) -> list[Row]:
        return [self._row] if scope == LOCAL else self._store.runs(scope, *place) if self._store else []

    def numbers(self, run_id: str) -> list[dict]:
        if run_id != self._row.run_id:
            return self._store.numbers(run_id)
        return [{"test_id": one.test_id, "subsystem": one.subsystem, "name": one.name, "value": one.value,
                 "unit": one.unit, "verdict": one.verdict.value, "provenance": one.provenance.value,
                 "note_json": one.engineering_note and json.dumps(dataclasses.asdict(one.engineering_note))}
                for one in self._found]

    def fleets(self) -> list[str]:
        return self._store.fleets() if self._store else []


class Session:
    def __init__(self, opened: Replay, model: Path | None, room: int | None = None, watch_me: bool = False,
                 idle_s: float = IDLE_S, start: Callable[[], Worker] | None = None, tone: str = persona.DEFAULT):
        self._opened, self._model, self._room = opened, model, room or (CONTEXT if system.PROCESSES else PHONE_CONTEXT)
        self._new = start or (lambda: new_worker(watch_me))
        self.arbiter = GPULeaseArbiter(self._start, idle_s, vram_est_mb=vram_est_mb(model) if model else None)
        self.facts = chat.plain_facts(opened.report, installed_help(), opened.telemetry)
        self.tone = tone        # may change between two questions
        self.store: Store | None = None         # with the machines of a fleet. Without it there's only this report
        self.scope = LOCAL                      # what the window shows: LOCAL, FLEET, or "fleet/rack/node"
        self.ram_gb: float | None = None        # of the machine that Karo runs on, all in all
        self._told: dict | None = None
        self._counted = False
        self.packet_tokens = 0
        self.about: dict = {}
        self._worker: Worker | None = None
        self._ended: list[Proof] = []
        self._karo: chat.Karo | None = None

    @property
    def facts_only(self) -> bool:
        """Too little memory for any model beside the system. Then the facts themselves are the answer."""
        return self.ram_gb is not None and self.ram_gb < ground.LEAST_RAM_GB

    def _start(self) -> Worker:
        if self._worker and self._worker.watcher:
            self._ended.append(self._worker.watcher.proof())
        worker = self._new()
        try:
            self.about = worker.load(self._model, self._room)
        except BaseException:
            worker.kill()
            raise
        self._worker = worker
        return worker

    def _kept(self, worker: Worker | None) -> dict:
        """What the database would hold about the open report. Counted once, so the model reads the same bytes again."""
        if self._told is None or (worker is not None and not self._counted):
            catalog, report = registry.read_catalog(self._opened.catalog), self._opened.report
            self._told = context.for_store(
                report, self._opened.telemetry, catalog, installed_help(), self.facts,
                worker.count if worker else context.rough_tokens,
                context.MOST_TOKENS if system.PROCESSES else PHONE_TOKENS)
            self._counted = worker is not None
        return self._told

    def bind(self, question: str, worker: Worker | None = None) -> ground.BoundContext:
        """What Karo may know for this question. It costs no model and no waiting."""
        rows = OneReport(self._opened, self._kept(worker), self.store)
        return dataclasses.replace(ground.bind_facts(
            rows, question, self.scope, context.MOST_TOKENS if system.PROCESSES else PHONE_TOKENS,
            worker.count if worker else context.rough_tokens), ram_gb=self.ram_gb)

    def ask(self, question: str, say: Callable[[str], None] = lambda piece: None,
            go_on: Callable[[], None] = lambda: None) -> chat.Reply:
        if not question.strip():
            raise ValueError("ask something")
        if self.facts_only:
            bound = self.bind(question)
            ground.stream_answer(bound, question, self, CancellationToken(), say)
            return chat.Reply(bound.summary, *context.check_numbers(bound.summary, bound.summary), [])
        with self.arbiter.use() as worker:
            bound = self.bind(question, worker)
            if self._karo is None:
                report = self._opened.report
                self.packet_tokens = worker.count(bound.context)
                self._karo = chat.Karo(worker, bound.context, self.facts, go_on,
                                       setup=report["verdict"]["ai_setup"], headline=overview.headline(report)[0],
                                       device=device_noun(form_factor(report["machine"])), bound=bound)
            self._karo.engine, self._karo.tone = worker, self.tone
            reply = ground.stream_answer(bound, question, self._karo, CancellationToken(), say)
            worker.refused()        # asked now, because a worker that is ended can't tell any more
            if worker.watcher:
                worker.watcher.check()
            return reply

    def stop(self) -> None:
        """Ends the answer that is being written. From any thread."""
        if self._worker:
            self._worker.stop()

    def proof(self) -> Proof:
        return worst([*self._ended,
                      *([self._worker.watcher.proof()] if self._worker and self._worker.watcher else [])])

    def close(self) -> None:
        self.arbiter.close()
