"""Computing on the graphics card through WebGPU, in small steps.

Three rules keep the desktop alive: a buffer is at most 256 MiB, a shader sees at most 128 MiB of it at once, and
one piece of work ends after about 100 ms and never takes longer than 250 ms.
"""

import time
from dataclasses import dataclass

import numpy as np

from karoptimus.adapters.here import system

MIB = 1024 ** 2
SLAB, WINDOW = 256 * MIB, 128 * MIB
AIM_S, LONGEST_S = 0.100, 0.250


class NoCard(RuntimeError):
    """No graphics card that this program can work with, or no wgpu."""


@dataclass(frozen=True)
class View:
    """The part of a buffer that a shader gets to see."""
    buffer: object
    offset: int = 0
    size: int | None = None


class Card:
    def __init__(self, half_floats: bool = False):
        try:
            import wgpu
        except ImportError as error:
            raise NoCard("wgpu isn't installed") from error
        self.wgpu = wgpu
        adapters = wgpu.gpu.enumerate_adapters_sync()
        kinds = [(adapter.info["adapter_type"], adapter.info["backend_type"]) for adapter in adapters]
        found = [adapters[kinds.index(kind)] for kind in system.CARDS if kind in kinds]
        if not found:
            raise NoCard("no graphics card that speaks " + " or ".join(sorted({kind[1] for kind in system.CARDS})))
        self.adapter = found[0]
        self.name = found[0].info["device"]
        self.has_half_floats = "shader-f16" in found[0].features
        wanted = ["shader-f16"] if half_floats and self.has_half_floats else []
        self.device = found[0].request_device_sync(required_features=wanted)
        self.longest_s = 0.0        # the longest piece of work so far
        self._pipelines: dict[str, object] = {}

    # ---- Memory ----

    def buffer(self, size: int, data: np.ndarray | None = None) -> object:
        if size > SLAB:
            raise ValueError(f"a buffer of {size // MIB} MiB is larger than {SLAB // MIB} MiB")
        usage = self.wgpu.BufferUsage
        made = self.device.create_buffer(size=size, usage=usage.STORAGE | usage.COPY_SRC | usage.COPY_DST)
        if data is not None:
            self.device.queue.write_buffer(made, 0, np.ascontiguousarray(data))
        return made

    def read(self, buffer: object, kind: type, offset: int = 0, size: int | None = None) -> np.ndarray:
        return np.frombuffer(self.device.queue.read_buffer(buffer, offset, size), dtype=kind)

    def flip_bit(self, buffer: object, word: int, bit: int) -> None:
        """The planted fault: one bit in the card's own memory."""
        old = self.read(buffer, np.uint32, word * 4, 4)
        self.device.queue.write_buffer(buffer, word * 4, old ^ np.uint32(1 << bit))

    # ---- Work ----

    def _wait(self, encoder: object) -> float:
        start = time.perf_counter()
        self.device.queue.submit([encoder.finish()])
        self.device.queue.on_submitted_work_done_sync()
        seconds = time.perf_counter() - start
        self.longest_s = max(self.longest_s, seconds)
        return seconds

    def run(self, shader: str, views: list[View], numbers: list[int], groups: tuple[int, ...]) -> float:
        """One piece of work. The shader finds `numbers` in a uniform at binding 0, the views from 1 on."""
        pipeline = self._pipelines.get(shader)
        if pipeline is None:
            module = self.device.create_shader_module(code=shader)
            pipeline = self._pipelines[shader] = self.device.create_compute_pipeline(
                layout="auto", compute={"module": module, "entry_point": "main"})
        padded = np.array([*numbers, *[0] * (-len(numbers) % 4)], dtype=np.uint32)
        uniform = self.device.create_buffer_with_data(data=padded, usage=self.wgpu.BufferUsage.UNIFORM)
        entries = [{"binding": 0, "resource": {"buffer": uniform, "offset": 0, "size": padded.nbytes}}]
        for place, view in enumerate(views, start=1):
            size = view.size or view.buffer.size - view.offset
            if size > WINDOW:
                raise ValueError(f"a window of {size // MIB} MiB is larger than {WINDOW // MIB} MiB")
            entries.append({"binding": place, "resource": {"buffer": view.buffer, "offset": view.offset, "size": size}})
        encoder = self.device.create_command_encoder()
        work = encoder.begin_compute_pass()
        work.set_pipeline(pipeline)
        work.set_bind_group(0, self.device.create_bind_group(layout=pipeline.get_bind_group_layout(0), entries=entries))
        work.dispatch_workgroups(*groups)
        work.end()
        seconds = self._wait(encoder)
        uniform.destroy()
        return seconds

    def copy(self, source: object, target: object, times: int) -> float:
        encoder = self.device.create_command_encoder()
        for _ in range(times):
            encoder.copy_buffer_to_buffer(source, 0, target, 0, source.size)
        return self._wait(encoder)

    def copy_gb_s(self, rounds: int = 10, stretch: int = 1) -> float:
        """Copies inside the card's memory. As in STREAM, bytes read and bytes written both count.

        `stretch` is the planted fault: each round really copies that many times, and only one counts."""
        source, target = self.buffer(SLAB), self.buffer(SLAB)
        try:
            self.copy(source, target, 1)
            times = max(1, int(AIM_S / stretch / self.copy(source, target, 4) * 4))
            return max(2 * SLAB * times / self.copy(source, target, times * stretch) for _ in range(rounds)) / 1e9
        finally:
            source.destroy()
            target.destroy()

    def close(self) -> None:
        self.device.destroy()


_PRODUCT = """
struct Job { n: u32, first_row: u32, }
@group(0) @binding(0) var<uniform> job: Job;
@group(0) @binding(1) var<storage, read> a: array<f32>;
@group(0) @binding(2) var<storage, read> b_turned: array<f32>;
@group(0) @binding(3) var<storage, read_write> c: array<f32>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) at: vec3<u32>) {
    let row = (job.first_row + at.y) * job.n;
    let column = at.x * job.n;
    var sum = 0.0;
    for (var k = 0u; k < job.n; k++) { sum += a[row + k] * b_turned[column + k]; }
    c[row + at.x] = sum;
}
"""


class Product:
    """C = A times B, repeatable without moving anything. Rows are handed over in pieces of about 100 ms.

    With `kind` np.float32 the FP32 units do the work, with np.int32 the whole-number units.
    """

    def __init__(self, card: Card, a: np.ndarray, b: np.ndarray, kind: type = np.float32):
        self.card, self.n, self.kind = card, len(a), kind
        self._code = _PRODUCT if kind is np.float32 else _PRODUCT.replace("f32", "i32").replace("0.0", "0")
        if self.n % 8:
            raise ValueError("the size must be a multiple of 8")
        self.a, self.b = (card.buffer(self.n ** 2 * 4, matrix.astype(kind)) for matrix in (a, b.T))
        self.c = card.buffer(self.n ** 2 * 4)
        self._rows = 8

    def run(self) -> float:
        row, total = 0, 0.0
        while row < self.n:
            rows = min(self._rows, self.n - row)
            seconds = self.card.run(self._code, [View(self.a), View(self.b), View(self.c)], [self.n, row],
                                    (self.n // 8, rows // 8))
            row, total = row + rows, total + seconds
            fitting = int(AIM_S * rows / seconds) // 8 * 8
            self._rows = max(8, min(fitting, self._rows * 4))       # grows step by step, so that no piece is a shock
        return total

    def result(self) -> np.ndarray:
        return self.card.read(self.c, self.kind).reshape(self.n, self.n)

    def close(self) -> None:
        for buffer in (self.a, self.b, self.c):
            buffer.destroy()


def exact_matrices(n: int, most: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Whole numbers so small that no partial sum leaves the range in which FP32 is exact."""
    limit = int((most // n) ** 0.5)
    return tuple(rng.integers(-limit, limit + 1, size=(n, n)) for _ in range(2))


def freivalds(a: np.ndarray, b: np.ndarray, c: np.ndarray, rounds: int, rng: np.random.Generator) -> int:
    """How many of the random checks A(Bx) = Cx fail. A wrong C slips through one round in at most half the cases.

    The right C holds only whole numbers. A fraction is wrong by itself, and rounding it away would hide a flipped bit.
    A number beyond 2^53 is wrong too: no right one comes near it, and it may not even fit into 64 bits.
    """
    if not np.isfinite(c).all() or (c != np.rint(c)).any() or (np.abs(c.astype(np.float64)) > 2.0 ** 53).any():
        return rounds
    x = rng.integers(0, 2, size=(len(a), rounds))
    return int(np.any(a @ (b @ x) != c.astype(np.int64) @ x, axis=0).sum())
