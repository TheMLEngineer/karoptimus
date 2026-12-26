"""One conversation about one report: which model answers, its worker, and the proof that nothing left.

The command line and the window both use this. The conversation itself stays here, so it survives when the worker
goes to make room, and the next question starts a new one.
"""

from collections.abc import Callable
from pathlib import Path

from karoptimus.adapters.here import system
from karoptimus.engine.bundle import Replay
from karoptimus.engine.gpu_lease import IDLE_S, GPULeaseArbiter
from karoptimus.karo import chat, context
from karoptimus.karo.egress import Proof
from karoptimus.karo.worker import CONTEXT, Worker, new_worker
from karoptimus.registry import load as registry
from karoptimus.registry.help import installed_help

LARGE, SMALL = "qwen3-4b-instruct-2507-q4_k_m", "qwen3-1.7b-q4_k_m"
TINY = "qwen2.5-0.5b-instruct-q4_k_m"       # reads poorly. Only for a phone that has no room for the small one
LARGE_FROM_GB, SMALL_FROM_GB = 6.0, 3.5
PHONE_CONTEXT = 6144        # the packet, four turns and an answer. A phone has no room to spare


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


class Session:
    def __init__(self, opened: Replay, model: Path, room: int | None = None, watch_me: bool = False,
                 idle_s: float = IDLE_S, start: Callable[[], Worker] | None = None):
        self._opened, self._model, self._room = opened, model, room or (CONTEXT if system.PROCESSES else PHONE_CONTEXT)
        self._new = start or (lambda: new_worker(watch_me))
        self.arbiter = GPULeaseArbiter(self._start, idle_s)
        self.facts = chat.plain_facts(opened.report, installed_help())
        self.packet_tokens = 0
        self.about: dict = {}
        self._worker: Worker | None = None
        self._ended: list[Proof] = []
        self._karo: chat.Karo | None = None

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

    def ask(self, question: str, say: Callable[[str], None] = lambda piece: None,
            go_on: Callable[[], None] = lambda: None) -> chat.Reply:
        with self.arbiter.use() as worker:
            if self._karo is None:
                catalog = registry.read_catalog(self._opened.catalog)
                packet = context.packet(self._opened.report, self._opened.telemetry, catalog, installed_help(),
                                        worker.count)
                self.packet_tokens = worker.count(packet)
                self._karo = chat.Karo(worker, packet, self.facts, go_on)
            self._karo.engine = worker
            reply = self._karo.ask(question, say)
            worker.refused()        # asked now, because a worker that is ended can't tell any more
            if worker.watcher:
                worker.watcher.check()
            return reply

    def proof(self) -> Proof:
        """The worst of all workers of this conversation. One leak is never forgotten."""
        found = [*self._ended, *([self._worker.watcher.proof()] if self._worker and self._worker.watcher else [])]
        if not found:
            return Proof("NOT_CHECKED", None, 0, 0, False, "nobody was asked yet, or nobody can look on this system")
        return min(found, key=lambda proof: ("FAIL", "NOT_CHECKED", "OK").index(proof.status))

    def close(self) -> None:
        self.arbiter.close()
