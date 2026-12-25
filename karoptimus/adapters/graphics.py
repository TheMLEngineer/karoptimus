"""Work for the graphics card through wgpu: checked matrix products, memory patterns, copies.

wgpu speaks Vulkan here, and D3D12 and Metal elsewhere. It's imported only when a card is really used, so the core
runs without it. Every buffer has 256 MiB at most and is bound in windows of 128 MiB. Every piece of work is meant
to stay under 250 ms, because a longer one can make the system reset the card.
"""

import time
from collections.abc import Callable

import numpy as np

MIB = 1024 * 1024
WORDS_PER_CALL = 16         # each shader call handles 16 words, or a window would need too many work groups
GROUP = 256

_PRODUCT = """
struct Job { n: u32, first_row: u32, rows: u32, unused: u32 }
@group(0) @binding(0) var<storage, read> a: array<TYPE>;
@group(0) @binding(1) var<storage, read> b_turned: array<TYPE>;
@group(0) @binding(2) var<storage, read_write> c: array<TYPE>;
@group(0) @binding(3) var<uniform> job: Job;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) id: vec3u) {
    if (id.x >= job.n || id.y >= job.rows) { return; }
    let row = id.y + job.first_row;
    var sum = TYPE(0);
    for (var k = 0u; k < job.n; k++) { sum += a[row * job.n + k] * b_turned[id.x * job.n + k]; }
    c[row * job.n + id.x] = sum;
}
"""

_FLIP = """
@group(0) @binding(0) var<storage, read_write> data: array<u32>;
@group(0) @binding(1) var<uniform> job: vec4u;
@compute @workgroup_size(1)
fn main() { data[job.x] = data[job.x] ^ (1u << job.y); }
"""

# The pattern depends on the place, so that a crossed address line shows a value that belongs somewhere else.
_PATTERN = """
struct Job { first_word: u32, seed: u32, invert: u32, slot: u32 }
fn pattern(place: u32, job: Job) -> u32 {
    var x = (place + job.first_word) ^ job.seed;
    x = (x ^ (x >> 16u)) * 0x45d9f3bu;
    x = (x ^ (x >> 16u)) * 0x45d9f3bu;
    return (x ^ (x >> 16u)) ^ job.invert;
}
"""
_FILL = _PATTERN + """
@group(0) @binding(0) var<storage, read_write> data: array<u32>;
@group(0) @binding(1) var<uniform> job: Job;
@compute @workgroup_size(256)
fn main(@builtin(global_invocation_id) id: vec3u) {
    for (var k = 0u; k < 16u; k++) { let at = id.x * 16u + k; data[at] = pattern(at, job); }
}
"""
_COMPARE = _PATTERN + """
@group(0) @binding(0) var<storage, read> data: array<u32>;
@group(0) @binding(1) var<uniform> job: Job;
@group(0) @binding(2) var<storage, read_write> wrong_bits: array<atomic<u32>>;
@compute @workgroup_size(256)
fn main(@builtin(global_invocation_id) id: vec3u) {
    var wrong = 0u;
    for (var k = 0u; k < 16u; k++) { let at = id.x * 16u + k; wrong += countOneBits(data[at] ^ pattern(at, job)); }
    if (wrong > 0u) { atomicAdd(&wrong_bits[job.slot], wrong); }
}
"""


class NoCard(RuntimeError):
    """No graphics card that this module can use."""


class Card:
    """One graphics card, opened for compute work."""

    def __init__(self, name_part: str = ""):
        import wgpu
        self._wgpu = wgpu
        found = [adapter for adapter in wgpu.gpu.enumerate_adapters_sync()
                 if adapter.info["adapter_type"] == "DiscreteGPU" and adapter.info["backend_type"] != "OpenGL"
                 and name_part.lower() in adapter.info["device"].lower()]
        if not found:
            raise NoCard("no dedicated graphics card")
        self.name = found[0].info["device"]
        self.driver = found[0].info["description"]
        self.backend = found[0].info["backend_type"]
        self.device = found[0].request_device_sync(required_limits={
            "max-buffer-size": 256 * MIB, "max-storage-buffer-binding-size": 128 * MIB})
        self.longest_dispatch_ms = 0.0
        self._pipelines: dict[str, object] = {}
        self._buffers: list = []

    # ---- Small helpers ----

    def buffer(self, size: int, data: np.ndarray | None = None):
        usage = self._wgpu.BufferUsage
        made = self.device.create_buffer(size=size, usage=usage.STORAGE | usage.COPY_SRC | usage.COPY_DST)
        self._buffers.append(made)
        if data is not None:
            self.device.queue.write_buffer(made, 0, data)
        return made

    def free(self, *buffers) -> None:
        """Gives the memory back now and not at some later time."""
        for buffer in buffers:
            buffer.destroy()
            self._buffers.remove(buffer)

    def close(self) -> None:
        self.free(*list(self._buffers))
        self.device.destroy()

    def read(self, buffer, kind: type) -> np.ndarray:
        return np.frombuffer(self.device.queue.read_buffer(buffer), dtype=kind).copy()

    def _wait(self) -> None:
        self.device.queue.on_submitted_work_done_sync()

    def _dispatch(self, code: str, bindings: list, job: list[int], groups: tuple[int, int]) -> float:
        """Runs one shader and waits for it. Returns the seconds from handing it over to its end."""
        if code not in self._pipelines:
            module = self.device.create_shader_module(code=code)
            self._pipelines[code] = self.device.create_compute_pipeline(
                layout="auto", compute={"module": module, "entry_point": "main"})
        pipeline = self._pipelines[code]
        numbers = self.device.create_buffer_with_data(data=np.array(job, dtype=np.uint32),
                                                      usage=self._wgpu.BufferUsage.UNIFORM)
        entries = [{"binding": place, "resource": resource} for place, resource in bindings]
        taken = {place for place, _ in bindings}
        free_place = next(place for place in range(len(taken) + 1) if place not in taken)
        entries.append({"binding": free_place, "resource": {"buffer": numbers, "offset": 0, "size": 16}})
        group = self.device.create_bind_group(layout=pipeline.get_bind_group_layout(0), entries=entries)
        encoder = self.device.create_command_encoder()
        one = encoder.begin_compute_pass()
        one.set_pipeline(pipeline)
        one.set_bind_group(0, group)
        one.dispatch_workgroups(*groups)
        one.end()
        start = time.perf_counter()
        self.device.queue.submit([encoder.finish()])
        self._wait()
        seconds = time.perf_counter() - start
        numbers.destroy()
        self.longest_dispatch_ms = max(self.longest_dispatch_ms, seconds * 1000)
        return seconds

    @staticmethod
    def _whole(buffer) -> dict:
        return {"buffer": buffer, "offset": 0, "size": buffer.size}

    # ---- Matrix products ----

    def job(self, a: np.ndarray, b: np.ndarray) -> "Product":
        return Product(self, a, b)

    def product(self, a: np.ndarray, b: np.ndarray, aim_ms: float = 100, keep: bool = False):
        """C = A·B on the card. With `keep`, C stays there and its buffer is returned."""
        job = self.job(a, b)
        job.run(aim_ms)
        if keep:
            self.free(*job.sources)
            return job.c
        result = job.result()
        job.free()
        return result

    def flip(self, buffer, word: int, bit: int) -> None:
        """Flips one bit in the card's own memory."""
        near = {"buffer": buffer, "offset": word // 64 * 256, "size": 256}      # a binding starts every 256 bytes
        self._dispatch(_FLIP, [(0, near)], [word % 64, bit, 0, 0], (1, 1))

    # ---- Memory ----

    def windows(self, slabs: list, window: int) -> list[tuple]:
        return [(slab, offset, min(window, slab.size - offset)) for slab in slabs
                for offset in range(0, slab.size, window)]

    def _over(self, code: str, window: tuple, first_word: int, seed: int, invert: int, slot: int, more: list) -> float:
        slab, offset, size = window
        calls = size // 4 // WORDS_PER_CALL
        part = {"buffer": slab, "offset": offset, "size": size}
        return self._dispatch(code, [(0, part), *more], [first_word, seed, invert, slot], (calls // GROUP, 1))

    def fill(self, slabs: list, window: int, seed: int, invert: bool, stop: Callable[[], bool]) -> None:
        for number, part in enumerate(self.windows(slabs, window)):
            if stop():
                return
            self._over(_FILL, part, number * (window // 4), seed, 0xFFFFFFFF * invert, 0, [])

    def wrong_bits(self, slabs: list, window: int, seed: int, invert: bool, stop: Callable[[], bool]) -> list[int]:
        """Reads every word on the card and counts the bits that differ, one number per window."""
        parts = self.windows(slabs, window)
        counts = self.buffer(len(parts) * 4, np.zeros(len(parts), dtype=np.uint32))
        for number, part in enumerate(parts):
            if stop():
                break
            self._over(_COMPARE, part, number * (window // 4), seed, 0xFFFFFFFF * invert, number,
                       [(2, self._whole(counts))])
        result = self.read(counts, np.uint32)
        self.free(counts)
        return [int(count) for count in result]

    def copy_seconds(self, source, target, times: int) -> float:
        """Copies one buffer to the other, several times in one go, inside the card."""
        encoder = self.device.create_command_encoder()
        for _ in range(times):
            encoder.copy_buffer_to_buffer(source, 0, target, 0, source.size)
        work = encoder.finish()
        start = time.perf_counter()
        self.device.queue.submit([work])
        self._wait()
        seconds = time.perf_counter() - start
        self.longest_dispatch_ms = max(self.longest_dispatch_ms, seconds * 1000)
        return seconds


class Product:
    """One matrix product that can be repeated without moving anything. FP32 matrices use the FP32 units, int32
    matrices the whole-number units. The rows are handed over in pieces that take about aim_ms each."""

    def __init__(self, card: Card, a: np.ndarray, b: np.ndarray):
        self.card, self.n = card, a.shape[0]
        self.kind, name = (np.float32, "f32") if a.dtype == np.float32 else (np.int32, "i32")
        self._code = _PRODUCT.replace("TYPE", name)
        self.sources = [card.buffer(self.n ** 2 * 4, np.ascontiguousarray(matrix)) for matrix in (a, b.T)]
        self.c = card.buffer(self.n ** 2 * 4)
        self._rows = 64

    def run(self, aim_ms: float = 100) -> float:
        """Returns the seconds of work."""
        bindings = [(place, self.card._whole(buffer)) for place, buffer in enumerate((*self.sources, self.c))]
        n, row, total = self.n, 0, 0.0
        while row < n:
            rows = min(self._rows, n - row)
            seconds = self.card._dispatch(self._code, bindings, [n, row, rows, 0], ((n + 7) // 8, (rows + 7) // 8))
            row, total = row + rows, total + seconds
            self._rows = max(8, min(self._rows * 4, int(aim_ms / 1000 / (seconds / rows)) // 8 * 8))   # never jump
        return total

    def result(self) -> np.ndarray:
        return self.card.read(self.c, self.kind).reshape(self.n, self.n)

    def free(self) -> None:
        self.card.free(*self.sources, self.c)
