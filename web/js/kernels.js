// The loops that must run at full speed: as WebAssembly with SIMD where the browser has it, else in plain JavaScript.
// Both do the same sums and must give the same bits.
import { WASM } from "./generated.js";

const PAGE = 65536;

function bytes_of(text) {
  const raw = atob(text);
  return Uint8Array.from(raw, letter => letter.charCodeAt(0));
}

/** The number that belongs to one place of the memory. It depends on the place, so crossed addresses show too. */
export function pattern(place) {
  let x = Math.imul(place, 0x9e3779b1);
  x = Math.imul(x ^ (x >>> 15), 0x85ebca77);
  return (x ^ (x >>> 13)) >>> 0;
}

function ones(x) {
  x -= (x >>> 1) & 0x55555555;
  x = (x & 0x33333333) + ((x >>> 2) & 0x33333333);
  return Math.imul((x + (x >>> 4)) & 0x0f0f0f0f, 0x01010101) >>> 24;
}

/** Plain JavaScript. A Float32Array rounds each stored sum to 32 bits, as the processor's own unit does. */
export function plain_kernels() {
  let buffer = new ArrayBuffer(PAGE);
  return {
    path: "JavaScript",
    buffer: () => buffer,
    room(bytes) {
      if (buffer.byteLength < bytes) buffer = new ArrayBuffer(Math.ceil(bytes / PAGE) * PAGE);
    },
    gemm(a, b, c, n) {
      const f = new Float32Array(buffer);
      [a, b, c] = [a / 4, b / 4, c / 4];
      f.fill(0, c, c + n * n);
      for (let i = 0; i < n; i++) {
        for (let k = 0; k < n; k++) {
          const one = f[a + i * n + k];
          for (let j = 0; j < n; j++) f[c + i * n + j] += Math.fround(one * f[b + k * n + j]);
        }
      }
    },
    fill(at, bytes, seed, mask) {
      const words = new Uint32Array(buffer, at, bytes / 4);
      for (let i = 0; i < words.length; i++) words[i] = pattern(i + seed) ^ mask;
    },
    wrong_bits(at, bytes, seed, mask) {
      const words = new Uint32Array(buffer, at, bytes / 4);
      let wrong = 0;
      for (let i = 0; i < words.length; i++) {
        const differs = words[i] ^ pattern(i + seed) ^ mask;
        if (differs) wrong += ones(differs);
      }
      return wrong;
    },
    read(at, bytes) {
      const words = new Int32Array(buffer, at, bytes / 4);
      let sum = 0;
      for (let i = 0; i < words.length; i++) sum = (sum + words[i]) | 0;
      return sum;
    },
  };
}

export async function open_kernels() {
  let made;
  try {
    made = (await WebAssembly.instantiate(bytes_of(WASM))).instance.exports;
  } catch {
    return plain_kernels();     // no WebAssembly, no SIMD, or forbidden
  }
  return {
    path: "WASM SIMD",
    buffer: () => made.memory.buffer,
    room(bytes) {
      const more = Math.ceil((bytes - made.memory.buffer.byteLength) / PAGE);
      if (more > 0) made.memory.grow(more);
    },
    gemm: made.gemm,
    fill: made.fill,
    wrong_bits: (...what) => made.wrong_bits(...what) >>> 0,
    read: made.read,
  };
}
