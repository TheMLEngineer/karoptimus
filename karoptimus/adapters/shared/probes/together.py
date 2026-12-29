"""Everything at once. Processor, card, main memory and drive check their own work at the same time."""

import random
import threading
import time
import zlib

import numpy as np

from karoptimus.adapters.base import Found, Measurement, metric
from karoptimus.adapters.here import system
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.crew import Crew, pause
from karoptimus.adapters.shared.engine import Answer
from karoptimus.adapters.shared.probes.ai import PROMPT
from karoptimus.adapters.shared.probes.drive import PIECE, aligned, scratch_file, write_random
from karoptimus.adapters.shared.probes.heat import settle
from karoptimus.adapters.shared.probes.host import Field, KnownSums, testable_gb

PARTS = ("Processor", "Graphics compute", "Memory", "SSD")


def all_parts(bench: Bench, seconds: float, flip_after: float | None = None) -> tuple[dict[str, int], float | None]:
    """Errors by part, and the second of the first one. The planted fault flips one bit of the main memory.

    The drive gets one file, written once. After that it's only read, so a long night doesn't wear it out.
    """
    wrong, first, stop, start = dict.fromkeys(PARTS, 0), [], threading.Event(), time.perf_counter()
    broken: list[BaseException] = []

    def count(part: str, bad: int) -> None:
        if bad:
            wrong[part] += bad
            first.append(time.perf_counter() - start)

    def worker(job) -> threading.Thread:
        def run() -> None:
            try:
                while not stop.is_set():
                    job()
            except BaseException as error:
                broken.append(error)
        return threading.Thread(target=run, daemon=True)
    sums, open_flip = KnownSums(), [flip_after] if flip_after is not None else []
    size = 32 * PIECE if seconds < 60 else 128 * PIECE
    with scratch_file(bench, size / 1e9) as file, Field(min(2.0, testable_gb(bench)[0])) as field, \
            bench.bursts() as bursts:
        checks, back, turn = write_random(bench, file, size), aligned(PIECE), [0]

        def memory() -> None:
            turn[0] += 1
            field.fill(turn[0], turn[0] % 2 == 1, lambda: None)
            if open_flip and time.perf_counter() - start >= open_flip[0]:
                open_flip.clear()
                field.flip()
            count("Memory", field.wrong_bits(turn[0], turn[0] % 2 == 1, lambda: None))

        def drive() -> None:
            for place, known in enumerate(checks):
                if stop.is_set():
                    return
                file.read(back, place * PIECE)
                count("SSD", zlib.crc32(back) != known)
        helpers = [worker(memory), worker(drive)]
        try:
            cores = list(system.cores())
            with Crew(cores[:-4] or cores[:1], lambda _: count("Processor", sums.answer() != sums.known)):
                for one in helpers:
                    one.start()
                while time.perf_counter() - start < seconds or open_flip:
                    count(bursts.part, bursts.one(1)[0])
                    if broken:
                        raise RuntimeError(f"a worker broke off: {broken[0]}") from broken[0]
        finally:
            stop.set()
            for one in helpers:
                if one.ident:
                    one.join(60)
    return wrong, min(first) if first else None


def named(wrong: dict[str, int]) -> list[dict]:
    bad = max(wrong, key=wrong.get)
    return [metric("part", bad, "text")] if wrong[bad] else []


@probe("MIX-01")
def all_together(bench: Bench) -> Found:
    def measured(wrong: dict[str, int], seconds: float) -> Measurement:
        return Measurement([metric("mismatches", sum(wrong.values()), "count"), *named(wrong)], seconds,
                           f"{bench.everything} together for {seconds / 60:.1f} min")
    planted, _ = all_parts(bench, 2, flip_after=0.5)
    if [part for part, count in planted.items() if count] != ["Memory"]:       # the right part, or not caught
        planted = dict.fromkeys(PARTS, 0)
    seconds = bench.lasting(900)
    return Found(measured(planted, 2), measured(all_parts(bench, seconds)[0], seconds))


@probe("MIX-05")
def night_shift(bench: Bench) -> Found:
    def measured(wrong: dict[str, int], at: float | None, seconds: float) -> Measurement:
        hours, errors = seconds / 3600, sum(wrong.values())
        told = "" if errors else f", so with 95% confidence fewer than {3 / hours:.2g} errors per hour"
        when = [metric("error_at_h", at / 3600, "h", 3)] if at is not None else []
        return Measurement([metric("errors", errors, "count"), *named(wrong), *when], seconds,
                           f"all parts together for {hours:.2f} h{told}")
    planted, at = all_parts(bench, 3, flip_after=random.uniform(0, 2))
    seconds = bench.lasting(8 * 3600)
    return Found(measured(planted, at, 3), measured(*all_parts(bench, seconds), seconds))


@probe("MIX-02")
def shared_use(bench: Bench) -> Found:
    engine, go_on, tokens = bench.engine(), bench.run.go_on, 512
    alone, sums = engine.write(PROMPT, tokens, go_on), np.random.default_rng(1).bytes(200_000)

    def beside(count: int, pauses: dict[int, float] | None = None) -> Answer:
        with Crew(system.cores(), lambda _: zlib.compress(sums)):
            return engine.write(PROMPT, count, go_on, pauses=pauses)

    def measured(answer: Answer) -> Measurement:
        return Measurement([metric("same_tokens", answer.tokens == alone.tokens[:len(answer.tokens)], "bool"),
                            metric("longest_pause_s", max(answer.gaps), "s", 3),
                            metric("tok_s", answer.tok_s, "tok/s", 1)], 3,
                           f"{len(answer.tokens)} tokens while all cores pack data")
    return Found(measured(beside(32, {11: 3.0})), measured(beside(tokens)))


@probe("MIX-03")
def back_down(bench: Bench) -> Found:
    """The same short check cold, right after full load, and once more after half a minute of rest.

    Wrong answers count in the hot check. The speed counts after the rest: it shows a brake that stays on.
    """
    settle(bench, bench.lasting(30), bench.lasting(300))
    sums, short_s = KnownSums(), bench.lasting(3)
    with bench.bursts() as bursts:
        def check(seconds: float, flip: bool = False) -> tuple[int, dict[str, float]]:
            wrong = dict.fromkeys(system.cores(), 0)

            def job(cpu: int) -> None:
                wrong[cpu] += sums.answer() != sums.known
            with Crew(wrong, job) as crew:
                crew.work_for(seconds, bench.run.go_on)
            start = time.perf_counter()
            bad, products = bursts.one(seconds, flip)
            return bad + sum(wrong.values()), {"processor": crew.total / seconds,
                                               bursts.short: products / (time.perf_counter() - start)}
        check(1)
        cold_wrong, cold = check(short_s)
        end = time.perf_counter() + bench.lasting(120)
        cores = list(system.cores())
        with Crew(cores[:-1] or cores, lambda _: sums.answer()):
            while time.perf_counter() < end:
                bursts.one(1)
        hot_wrong, _ = check(short_s)
        planted_wrong, _ = check(1, flip=True)
        pause(30 * min(1.0, bench.shorter * 5), bench.run.go_on)
        _, later = check(short_s)
    part = min(later, key=lambda name: later[name] / cold[name])

    def measured(wrong: int) -> Measurement:
        return Measurement([metric("mismatches", wrong, "count"),
                            metric("hot_speed_ratio", later[part] / cold[part], "ratio", 3),
                            metric("hot_speed", later[part], "rounds/s", 2),
                            metric("cold_speed", cold[part], "rounds/s", 2), metric("part", part, "text")], 2 * short_s,
                           f"processor and {bursts.short} checked cold, after {bench.lasting(120):g} s of load, "
                           "and after rest")
    return Found(measured(planted_wrong), measured(cold_wrong + hot_wrong))
