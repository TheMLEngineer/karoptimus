// One worker does the work for one core. It gets a job, does it, and answers with numbers. It knows no address and
// opens no connection.
import { open_kernels, plain_kernels } from "./kernels.js";

const kernels = (new URLSearchParams(location.search).has("plain") ? Promise.resolve(plain_kernels()) : open_kernels());
const HEAT_N = 128;

/** Whole numbers from -128 to 127, the same ones for the same seed. */
function numbers(into, seed) {
  let x = (seed * 2654435761) >>> 0 || 1;
  for (let i = 0; i < into.length; i++) {
    x ^= x << 13; x ^= x >>> 17; x ^= x << 5;
    into[i] = (x & 255) - 128;
  }
}

const jobs = {
  /** Products of whole numbers in 32-bit floats against the same products in whole numbers. */
  products(k, { n, rounds, seed, flip }) {
    const block = n * n * 4;
    k.room(3 * block);
    let wrong = 0, busy = 0;
    for (let round = 0; round < rounds; round++) {
      const a = new Float32Array(k.buffer(), 0, n * n), b = new Float32Array(k.buffer(), block, n * n);
      numbers(a, seed + 2 * round);
      numbers(b, seed + 2 * round + 1);
      const start = performance.now();
      k.gemm(0, block, 2 * block, n);
      busy += performance.now() - start;
      if (flip) new Uint32Array(k.buffer(), 2 * block, n * n)[(seed * 7919) % (n * n)] ^= 1;
      const c = new Float32Array(k.buffer(), 2 * block, n * n);
      const row = new Int32Array(n);
      for (let i = 0; i < n; i++) {
        row.fill(0);
        for (let m = 0; m < n; m++) {
          const one = a[i * n + m];
          for (let j = 0; j < n; j++) row[j] += Math.imul(one, b[m * n + j]);
        }
        for (let j = 0; j < n; j++) if (c[i * n + j] !== row[j]) wrong++;
      }
    }
    return { wrong, products: rounds, busy_ms: busy };
  },

  /** Writes everything, and only then reads it back. Then once more with every bit the other way round. */
  memory(k, { bytes, seed, flip }) {
    k.room(bytes);
    let wrong = 0;
    for (const mask of [0, 0xffffffff]) {
      k.fill(0, bytes, seed, mask);
      if (flip && !mask) new Uint32Array(k.buffer())[(seed * 7919) % (bytes / 4)] ^= 1 << seed % 32;
      wrong += k.wrong_bits(0, bytes, seed, mask);
    }
    const half = bytes / 2, all = new Uint8Array(k.buffer());
    const start = performance.now();
    all.copyWithin(half, 0, half);
    return { wrong, copy_ms: performance.now() - start };
  },

  /** Reads the first `bytes` completely, `times` times. */
  read(k, { bytes, times }) {
    k.room(bytes);
    const start = performance.now();
    let sum = 0;
    for (let i = 0; i < times; i++) sum ^= k.read(0, bytes);
    return { ms: performance.now() - start, sum };
  },

  /** Products without a break for `ms`. `rest` is the planted fault: this share of the time it does nothing. */
  heat(k, { ms, rest }) {
    k.room(3 * HEAT_N * HEAT_N * 4);
    const block = HEAT_N * HEAT_N * 4, all = new Float32Array(k.buffer(), 0, 2 * HEAT_N * HEAT_N);
    if (!all[1]) numbers(all, 1);
    const start = performance.now(), end = start + ms * (1 - (rest || 0));
    let done = 0;
    do { k.gemm(0, block, 2 * block, HEAT_N); done++; } while (performance.now() < end);
    while (performance.now() < start + ms);     // the rest of the time
    return { done, ms: performance.now() - start };
  },

  path: k => ({ path: k.path }),
};

onmessage = async ({ data: { number, job, how } }) => {
  try {
    postMessage({ number, answer: jobs[job](await kernels, how || {}) });
  } catch (error) {
    postMessage({ number, error: String(error && error.message || error).slice(0, 200) });
  }
};
