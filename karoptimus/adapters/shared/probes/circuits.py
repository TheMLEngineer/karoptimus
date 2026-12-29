"""Tests of single circuits of the card: 16-bit numbers, curves, load steps, and answers that never come."""

import shutil
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from karoptimus.adapters.base import Found, Measurement, NotChecked, metric
from karoptimus.adapters.here import logs, system
from karoptimus.adapters.shared import exam
from karoptimus.adapters.shared.bench import Bench, probe
from karoptimus.adapters.shared.card import Card, Product, View, exact_matrices
from karoptimus.adapters.shared.crew import Crew, pause
from karoptimus.adapters.shared.probes.drive import check_room
from karoptimus.adapters.shared.probes.host import KnownSums

EXACT = 16_777_216

_HALF_PRODUCT = """
enable f16;
struct Job { inner: u32, columns: u32, }
@group(0) @binding(0) var<uniform> job: Job;
@group(0) @binding(1) var<storage, read> a: array<f16>;
@group(0) @binding(2) var<storage, read> b_turned: array<f16>;
@group(0) @binding(3) var<storage, read_write> c: array<f16>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) at: vec3<u32>) {
    var sum = 0.0h;
    for (var k = 0u; k < job.inner; k++) { sum += a[at.y * job.inner + k] * b_turned[at.x * job.inner + k]; }
    c[at.y * job.columns + at.x] = sum;
}
"""


def half_floats(bench: Bench) -> Card:
    card = bench.card()
    if not card.has_half_floats:
        raise NotChecked("NO_ADAPTER", "this card or its driver doesn't offer 16-bit numbers")
    return card


@probe("GPU-02")
def half_product(bench: Bench) -> Found:
    """Whole numbers up to 2,048 are exact in FP16. 256 products of small numbers never leave that range."""
    card, inner, size = half_floats(bench), 256, 2048
    limit = int((2048 / inner) ** 0.5)
    rng, seconds = np.random.default_rng(), bench.lasting(10)

    def check(for_s: float, plant: bool) -> Measurement:
        wrong = products = 0
        start = time.perf_counter()
        while products == 0 or time.perf_counter() - start < for_s:
            bench.run.go_on()
            a, b = (rng.integers(-limit, limit + 1, size=shape) for shape in ((size, inner), (inner, size)))
            buffers = [card.buffer(size * inner * 2, a.astype(np.float16)),
                       card.buffer(size * inner * 2, b.T.astype(np.float16)), card.buffer(size * size * 2)]
            card.run(_HALF_PRODUCT, [View(buffer) for buffer in buffers], [inner, size], (size // 8, size // 8))
            if plant:       # bit 9 is the highest bit of the mantissa of the first number in this word
                card.flip_bit(buffers[2], 5000, 9)
            got = card.read(buffers[2], np.float16).reshape(size, size)
            known = a.astype(np.float32) @ b.astype(np.float32)
            wrong, products = wrong + int((got != known).sum()), products + 1
            for buffer in buffers:
                buffer.destroy()
        took = time.perf_counter() - start
        return Measurement([metric("mismatches", wrong, "count")], round(took, 1),
                           f"{products} products of {size} by {inner} by {size} in FP16 in {took:.0f} s")
    return Found(check(0, True), check(seconds, False))


_CURVE = """
ENABLE
struct Job { count: u32, }
@group(0) @binding(0) var<uniform> job: Job;
@group(0) @binding(1) var<storage, read> x: array<TYPE>;
@group(0) @binding(2) var<storage, read_write> y: array<TYPE>;
@compute @workgroup_size(256)
fn main(@builtin(global_invocation_id) at: vec3<u32>) { if (at.x < job.count) { y[at.x] = CURVE(x[at.x]); } }
"""


def ulp_error(got: np.ndarray, exact: np.ndarray, kind: type) -> np.ndarray:
    """The distance in units of the last place. NaN stays NaN. WGSL may turn numbers below the normal range into 0."""
    info = np.finfo(kind)
    unit = np.exp2(np.floor(np.log2(np.maximum(exact, float(info.tiny)))) - info.nmant)
    error = np.abs(got.astype(np.float64) - exact) / unit
    return np.where((exact < float(info.tiny)) & (got == 0), 0.0, error)


@probe("GPU-03")
def curves(bench: Bench) -> Found:
    card, p = bench.card(), bench.run.params("GPU-03")
    kinds = [np.float32] + ([np.float16] if card.has_half_floats else [])
    count = 1 << 18
    rng = np.random.default_rng()
    cases = []
    for kind in kinds:
        ulp = p["exp_ulp_f32"] if kind is np.float32 else p["exp_ulp_f16"]
        x = rng.uniform(p["exp_x_min"], p["exp_x_max"], count).astype(kind)
        cases.append((kind, "exp", x, np.exp(x.astype(np.float64)), ulp + p["exp_ulp_per_abs_x"] * np.abs(x)))
        low, high = np.log(p["inverse_sqrt_x_min"]), np.log(p["inverse_sqrt_x_max"])
        x = np.exp(rng.uniform(low, high, count)).astype(kind)
        cases.append((kind, "inverseSqrt", x, 1 / np.sqrt(x.astype(np.float64)),
                      np.full(count, p["inverse_sqrt_ulp"], dtype=np.float64)))

    def worst(plant: bool) -> Measurement:
        found = []
        for kind, curve, x, exact, limit in cases:
            bench.run.go_on()
            source, target = card.buffer(x.nbytes, x), card.buffer(x.nbytes)
            code = _CURVE.replace("ENABLE", "enable f16;" if kind is np.float16 else "")
            code = code.replace("TYPE", "f16" if kind is np.float16 else "f32").replace("CURVE", curve)
            card.run(code, [View(source), View(target)], [count], (count // 256,))
            if plant and not found:
                card.flip_bit(target, 777, 12)      # 4,096 units of the last place
            errors = ulp_error(card.read(target, kind), exact, kind)
            shares = errors / limit
            at = int(np.argmax(np.where(np.isnan(shares), np.inf, shares)))
            found.append((shares[at], errors[at], limit[at], f"{curve} {kind.__name__}"))
            source.destroy()
            target.destroy()
        share, error, limit, name = max(found, key=lambda one: np.inf if np.isnan(one[0]) else one[0])
        return Measurement([metric("ulp_error_over_limit", float(share), "ratio", 3),
                            metric("ulp_error", float(error), "ulp", 3), metric("ulp_limit", float(limit), "ulp", 3),
                            metric("worst_curve", name, "text")], 1,
                           f"{count} points for each of {len(cases)} curves, card against FP64 on the processor")
    return Found(worst(True), worst(False))


class Bursts:
    """Exact products in short bursts, compared value by value. Used wherever load jumps up and down."""
    part, short = "Graphics compute", "card"        # its names in the report

    def __init__(self, bench: Bench, n: int = 1024):
        self.bench, self.card = bench, bench.card()
        a, b = exact_matrices(n, EXACT, np.random.default_rng())
        # Exact in FP64 too, and much faster there: whole-number products would hold up the telemetry for a second
        self.known, self.job = a.astype(np.float64) @ b.astype(np.float64), Product(self.card, a, b)

    def one(self, seconds: float, flip: bool = False) -> tuple[int, int]:
        """Wrong values and products of one burst. Only the last product is compared: reading is a rest for the card."""
        start, products = time.perf_counter(), 0
        while products == 0 or time.perf_counter() - start < seconds:
            self.bench.run.go_on()
            self.job.run()
            products += 1
        if flip:
            self.card.flip_bit(self.job.c, 4242, 3)
        return int((self.job.result() != self.known).sum()), products

    def __enter__(self) -> "Bursts":
        return self

    def __exit__(self, *_: object) -> None:
        self.job.close()


def lost_cards(bench: Bench) -> int:
    """How often the system has reported a hard error of the card since the start of this run."""
    return logs.lost_cards(bench.started_epoch)


@probe("GPU-04")
def pulses(bench: Bench) -> Found:
    cycles = max(3, round(bench.lasting(60) / 2))
    with Bursts(bench) as bursts:
        def measured(wrong: int, products: int, count: int) -> Measurement:
            return Measurement([metric("mismatches", wrong, "count"),
                                metric("device_lost", lost_cards(bench), "count")], 2 * count,
                               f"{count} times 1 s of work and 1 s of rest, {products} products")
        plant = measured(*bursts.one(0.2, flip=True), 1)
        wrong = products = 0
        for _ in range(cycles):
            bad, done = bursts.one(1)
            wrong, products = wrong + bad, products + done
            pause(1, bench.run.go_on)
        return Found(plant, measured(wrong, products, cycles))


@probe("GPU-05")
def engines_own_exam(bench: Bench) -> Found:
    """Every operation of the engine, on the card and on the processor. The planted fault comes first: a copy of the
    program whose shaders subtract where they should add."""
    if (path := shutil.which(exam.NAME)) is None:
        raise NotChecked("NO_ADAPTER", f"llama.cpp's {exam.NAME} isn't installed, and llama-cpp-python lacks it")
    program, go_on = Path(path).resolve(), bench.run.go_on
    where = exam.device([str(program)], bench.card().name)
    if where is None:
        raise NotChecked("NO_ADAPTER", f"{exam.NAME} doesn't know this card. Only its build for Vulkan can be checked")
    if not bench.run.writes_allowed:
        raise NotChecked("WEAR", "SSD-01 found damage, so no spoiled copy of the program is written")
    check_room(bench, exam.files_gb(program))
    with tempfile.TemporaryDirectory(prefix="karoptimus-exam-") as name:
        folder = Path(name)
        flipped = exam.spoil(program, folder)
        if not flipped:
            raise NotChecked("NO_ADAPTER", f"no fault can be planted in this {exam.NAME}: it holds no known shader")
        start = time.monotonic()
        spoiled = exam.take([str(folder / program.name)], where, go_on, "ADD", folder)
        planted_s = time.monotonic() - start
    start = time.monotonic()
    result = exam.take([str(program)], where, go_on)

    def measured(got: exam.Result | None, seconds: float, coverage: str) -> Measurement:
        if got is None:
            raise NotChecked("NO_ADAPTER", f"{exam.NAME} broke off before its result")
        cases = f"{got.passed:,} of {got.of:,} cases inside the engine's own limits"
        unit = "limits" if got.limit == 1 else "nmse"
        return Measurement([metric("error_over_limit", got.over_limit, "ratio", 3),
                            metric("normalized_error", got.error, unit), metric("error_limit", got.limit, unit)],
                           round(seconds, 1), f"{cases}, {coverage}")
    return Found(measured(spoiled, planted_s, f"only additions, with one bit flipped in {flipped} shaders that add"),
                 measured(result, time.monotonic() - start,
                          f"{result.kinds if result else 0} kinds of work. The program names an error only beyond the "
                          "limit, so 1 means at most 1"))


@probe("PWR-03")
def load_jumps(bench: Bench) -> Found:
    """Processor and card start and stop together. That's the hardest moment for the power supply."""
    cycles, sums = max(3, round(bench.lasting(60) / 2)), KnownSums()
    boot = bench.boot_id()

    def jump(bursts: Bursts, seconds: float, flip: bool) -> int:
        wrong = dict.fromkeys(list(system.cores())[:-1], 0)

        def job(cpu: int) -> None:
            wrong[cpu] += sums.answer() != sums.known
        with Crew(wrong, job):
            bad, _ = bursts.one(seconds, flip)
        return bad + sum(wrong.values())

    def measured(wrong: int, count: int) -> Measurement:
        resets = int(bench.boot_id() != boot)
        return Measurement([metric("mismatches", wrong, "count"), metric("resets", resets, "count")], 2 * count,
                           f"processor and card switched on and off together {count} times")
    with Bursts(bench) as bursts:
        plant = measured(jump(bursts, 0.3, True), 1)
        wrong = 0
        for _ in range(cycles):
            wrong += jump(bursts, 1, False)
            pause(1, bench.run.go_on)
        return Found(plant, measured(wrong, cycles))


@probe("PWR-05")
def plug_pulled(bench: Bench) -> Found:
    """Somebody has to pull the plug. Without a hand there is no verdict."""
    if bench.sensors.battery is None:
        raise NotChecked("NO_BATTERY")
    if not bench.sensors.on_mains():
        raise NotChecked("ON_BATTERY", "the test starts on mains")
    wait_s, watch_s = bench.lasting(60), bench.lasting(20)
    bench.run.say(f"Please pull the plug within {wait_s:.0f} s, and put it back when the test ends")
    with bench.bursts() as bursts:
        planted, _ = bursts.one(0.2, flip=True)
        wrong, before, after, start, pulled = 0, [], [], time.perf_counter(), None
        while pulled is None or time.perf_counter() - pulled < watch_s:
            if pulled is None and time.perf_counter() - start > wait_s:
                raise NotChecked("UNATTENDED", "nobody pulled the plug")
            begin = time.perf_counter()
            bad, products = bursts.one(0.5)
            wrong += bad
            (before if pulled is None else after).append(products / (time.perf_counter() - begin))
            if pulled is None and bench.sensors.on_mains() is False:
                pulled = time.perf_counter()

        def measured(count: int) -> Measurement:
            return Measurement([metric("mismatches", count, "count"), metric("resets", 0, "count"),
                                metric("speed_after_ratio", np.median(after) / np.median(before), "ratio", 3)],
                               round(time.perf_counter() - start, 1), "checked products while the plug was pulled")
        return Found(measured(planted), measured(wrong))


# ---- Answers that never come ----

def answers_in_time(work, limit_s: float) -> bool:
    """Runs the work beside us and waits only so long. A card that hangs would otherwise hang us too."""
    done = threading.Event()

    def run() -> None:
        work()
        done.set()
    threading.Thread(target=run, daemon=True).start()
    return done.wait(limit_s)


@probe("SYS-04")
def driver_restarts(bench: Bench) -> Found:
    card, limit_s, never = bench.card(), 2.0, threading.Event()
    buffer = card.buffer(4096)

    def ask() -> None:
        card.read(buffer, np.uint32)

    def withheld() -> None:
        ask()
        never.wait(limit_s * 2)     # the answer is there, but nobody hands it over

    def measured(work, times: int) -> Measurement:
        late = 0
        for _ in range(times):
            bench.run.go_on()
            late += not answers_in_time(work, limit_s)
        return Measurement([metric("device_lost", late + lost_cards(bench), "count")], 1,
                           f"{times} questions with {limit_s:g} s to answer, and {logs.card_lines()}")
    try:
        plant = measured(withheld, 1)
        never.set()
        return Found(plant, measured(ask, 20))
    finally:
        never.set()
        buffer.destroy()
