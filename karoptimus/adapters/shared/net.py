"""A small net that learns on the card. Two layers, whole batches, every step in the same order.

Each step runs eight pieces of work. The card adds up in FP32. With 16-bit numbers all stored values and all products
are FP16, as in usual mixed-precision training, and the error is scaled up so that small gradients don't vanish.
"""

import numpy as np

from karoptimus.adapters.shared.card import Card, View

_HEAD = """
ENABLE
struct Job { rows: u32, inner: u32, columns: u32, a_row: u32, a_inner: u32, b_inner: u32, b_column: u32, curve: u32,
             scale: f32, }
@group(0) @binding(0) var<uniform> job: Job;
"""
_MULTIPLY = _HEAD + """
@group(0) @binding(1) var<storage, read> a: array<TYPE>;
@group(0) @binding(2) var<storage, read> b: array<TYPE>;
@group(0) @binding(3) var<storage, read_write> c: array<TYPE>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) at: vec3<u32>) {
    var sum = 0.0;
    for (var k = 0u; k < job.inner; k++) {
        sum += f32(a[at.y * job.a_row + k * job.a_inner] * b[k * job.b_inner + at.x * job.b_column]);
    }
    if (job.curve == 1u) { sum = max(sum, 0.0); }
    c[at.y * job.columns + at.x] = TYPE(sum * job.scale);
}
"""
_ERROR = _HEAD + """
@group(0) @binding(1) var<storage, read> y: array<TYPE>;
@group(0) @binding(2) var<storage, read> wanted: array<TYPE>;
@group(0) @binding(3) var<storage, read_write> e: array<TYPE>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) at: vec3<u32>) {
    let i = at.y * job.columns + at.x;
    e[i] = TYPE(f32(y[i] - wanted[i]) * job.scale);
}
"""
_MASK = _HEAD + """
@group(0) @binding(1) var<storage, read> h: array<TYPE>;
@group(0) @binding(2) var<storage, read_write> d: array<TYPE>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) at: vec3<u32>) {
    let i = at.y * job.columns + at.x;
    if (h[i] <= TYPE(0.0)) { d[i] = TYPE(0.0); }
}
"""
_LEARN = _HEAD + """
@group(0) @binding(1) var<storage, read> g: array<TYPE>;
@group(0) @binding(2) var<storage, read_write> w: array<TYPE>;
@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) at: vec3<u32>) {
    let i = at.y * job.columns + at.x;
    w[i] = TYPE(f32(w[i]) - job.scale * f32(g[i]));
}
"""


class Net:
    def __init__(self, card: Card, batch: int = 256, width: int = 256, hidden: int = 512, out: int = 64,
                 kind: type = np.float32, scale: float = 1.0, seed: int = 7, weights: np.ndarray | None = None):
        self.card, self.kind, self.scale = card, kind, scale
        self.batch, self.width, self.hidden, self.out = batch, width, hidden, out
        rng = np.random.default_rng(seed)
        if weights is None:
            weights = np.concatenate([rng.normal(0, width ** -0.5, width * hidden),
                                      rng.normal(0, hidden ** -0.5, hidden * out)]).astype(kind)
        cut, size = width * hidden, np.dtype(kind).itemsize
        self.w1, self.w2 = card.buffer(cut * size, weights[:cut]), card.buffer(hidden * out * size, weights[cut:])
        self.g1, self.g2 = card.buffer(cut * size), card.buffer(hidden * out * size)
        self.work = self.room()

    def room(self) -> dict[str, object]:
        """The memory that one batch needs on its way through the net."""
        size = np.dtype(self.kind).itemsize * self.batch
        return {name: self.card.buffer(size * width) for name, width in
                (("x", self.width), ("t", self.out), ("h", self.hidden), ("y", self.out), ("e", self.out),
                 ("d", self.hidden))}

    @property
    def batch_bytes(self) -> int:
        return np.dtype(self.kind).itemsize * self.batch * (self.width + 3 * self.out + 2 * self.hidden)

    def data(self, seed: int) -> tuple[np.ndarray, np.ndarray]:
        """Inputs, and what a hidden rule makes of them. The same seed gives the same batch."""
        x = np.random.default_rng(seed).normal(0, 1, (self.batch, self.width)).astype(self.kind)
        return x, np.tanh(x[:, :self.out] + 0.5 * x[:, 1:self.out + 1]).astype(self.kind)

    def feed(self, x: np.ndarray, t: np.ndarray, work: dict | None = None) -> None:
        work = work or self.work
        self.card.device.queue.write_buffer(work["x"], 0, np.ascontiguousarray(x))
        self.card.device.queue.write_buffer(work["t"], 0, np.ascontiguousarray(t))

    def _go(self, code: str, buffers: list, rows: int, inner: int, columns: int, steps: tuple[int, ...] = (0,) * 4,
            curve: int = 0, scale: float = 1.0) -> float:
        half = self.kind is np.float16
        code = code.replace("ENABLE", "enable f16;" if half else "").replace("TYPE", "f16" if half else "f32")
        numbers = [rows, inner, columns, *steps, curve, int(np.float32(scale).view(np.uint32))]
        return self.card.run(code, [View(buffer) for buffer in buffers], numbers, (columns // 8, rows // 8))

    def forward(self, work: dict | None = None) -> float:
        w = work or self.work
        batch, width, hidden, out = self.batch, self.width, self.hidden, self.out
        return (self._go(_MULTIPLY, [w["x"], self.w1, w["h"]], batch, width, hidden, (width, 1, hidden, 1), curve=1)
                + self._go(_MULTIPLY, [w["h"], self.w2, w["y"]], batch, hidden, out, (hidden, 1, out, 1)))

    def backward(self, work: dict | None = None) -> float:
        w = work or self.work
        batch, width, hidden, out = self.batch, self.width, self.hidden, self.out
        return (self._go(_ERROR, [w["y"], w["t"], w["e"]], batch, 0, out, scale=self.scale / batch)
                + self._go(_MULTIPLY, [w["h"], w["e"], self.g2], hidden, batch, out, (1, hidden, out, 1))
                + self._go(_MULTIPLY, [w["e"], self.w2, w["d"]], batch, out, hidden, (out, 1, 1, out))
                + self._go(_MASK, [w["h"], w["d"]], batch, 0, hidden)
                + self._go(_MULTIPLY, [w["x"], w["d"], self.g1], width, batch, hidden, (1, width, hidden, 1)))

    def learn(self, rate: float = 0.01) -> float:
        return (self._go(_LEARN, [self.g1, self.w1], self.width, 0, self.hidden, scale=rate / self.scale)
                + self._go(_LEARN, [self.g2, self.w2], self.hidden, 0, self.out, scale=rate / self.scale))

    def step(self) -> float:
        return self.forward() + self.backward() + self.learn()

    def weights(self) -> np.ndarray:
        return np.concatenate([self.card.read(buffer, self.kind) for buffer in (self.w1, self.w2)])

    def gradients(self) -> np.ndarray:
        return np.concatenate([self.card.read(buffer, self.kind) for buffer in (self.g1, self.g2)])

    def close(self) -> None:
        for buffer in (self.w1, self.w2, self.g1, self.g2, *self.work.values()):
            buffer.destroy()


def gradients_on_the_processor(net: Net, weights: np.ndarray, x: np.ndarray, t: np.ndarray) -> np.ndarray:
    """The same step in NumPy with FP32, without a scale."""
    x, t, weights = (part.astype(np.float32) for part in (x, t, weights))
    cut = net.width * net.hidden
    w1, w2 = weights[:cut].reshape(net.width, net.hidden), weights[cut:].reshape(net.hidden, net.out)
    h = np.maximum(x @ w1, 0)
    e = (h @ w2 - t) / net.batch
    return np.concatenate([(x.T @ ((e @ w2.T) * (h > 0))).ravel(), (h.T @ e).ravel()])
