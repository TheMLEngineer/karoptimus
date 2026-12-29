"""Filling the card's memory with a pattern that names every address, and counting the bits that came back wrong."""

import numpy as np

from karoptimus.adapters.shared.card import SLAB, WINDOW, Card, View

_PATTERN = """
struct Job { base: u32, seed: u32, invert: u32, }
@group(0) @binding(0) var<uniform> job: Job;
@group(0) @binding(1) var<storage, read_write> cells: array<vec4<u32>>;
fn expected(index: u32) -> vec4<u32> {
    var x = (vec4<u32>(0u, 1u, 2u, 3u) + index * 4u + job.base) ^ vec4<u32>(job.seed);
    x = (x ^ (x >> vec4<u32>(16u))) * 0x45d9f3bu;       // a different word at every address
    x = (x ^ (x >> vec4<u32>(16u))) * 0x45d9f3bu;
    return (x ^ (x >> vec4<u32>(16u))) ^ vec4<u32>(job.invert);
}
"""
_FILL = _PATTERN + """
@compute @workgroup_size(256)
fn main(@builtin(global_invocation_id) at: vec3<u32>) { cells[at.x] = expected(at.x); }
"""
_CHECK = _PATTERN + """
@group(0) @binding(2) var<storage, read_write> wrong: atomic<u32>;
@compute @workgroup_size(256)
fn main(@builtin(global_invocation_id) at: vec3<u32>) {
    let bits = countOneBits(cells[at.x] ^ expected(at.x));
    let sum = bits.x + bits.y + bits.z + bits.w;
    if (sum > 0u) { atomicAdd(&wrong, sum); }
}
"""
GROUPS = WINDOW // 16 // 256


class Cells:
    """Slabs of 256 MiB, seen through windows of 128 MiB. All are filled before the first one is checked."""

    def __init__(self, card: Card, gb: float):
        self.card, self.slabs, self.counter = card, [], card.buffer(4)
        try:
            for _ in range(max(1, int(gb * 1e9) // SLAB)):
                self.slabs.append(card.buffer(SLAB))
        except BaseException:       # a card that says no halfway must get the first half back
            self.close()
            raise
        self.gb = len(self.slabs) * SLAB / 1e9

    def _windows(self):
        for place, slab in enumerate(self.slabs):
            for half in range(SLAB // WINDOW):
                yield View(slab, half * WINDOW, WINDOW), (place * 2 + half) * (WINDOW // 4)

    def fill(self, seed: int, invert: bool, go_on) -> float:
        seconds = 0.0
        for view, base in self._windows():
            go_on()
            seconds += self.card.run(_FILL, [view], [base, seed, 0xFFFFFFFF * invert], (GROUPS,))
        return seconds

    def wrong_bits(self, seed: int, invert: bool, go_on) -> int:
        self.card.device.queue.write_buffer(self.counter, 0, np.zeros(1, np.uint32))
        for view, base in self._windows():
            go_on()
            self.card.run(_CHECK, [view, View(self.counter)], [base, seed, 0xFFFFFFFF * invert], (GROUPS,))
        return int(self.card.read(self.counter, np.uint32)[0])

    def flip(self) -> None:
        self.card.flip_bit(self.slabs[len(self.slabs) // 2], 12_345_678, 17)

    def close(self) -> None:
        for buffer in (*self.slabs, self.counter):
            buffer.destroy()
