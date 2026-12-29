// The graphics card through WebGPU. Every piece of work is short, so that the picture on the screen doesn't freeze and
// no driver thinks the card hangs.
import { SHADERS } from "./generated.js";

export const MIB = 2 ** 20;
const AIM_MS = 90, MOST_MS = 200;       // how long the card may work for one submission
const SOFTWARE = /swiftshader|llvmpipe|basic render|software/i;

export class NoCard extends Error {}

export async function open_card() {
  if (!navigator.gpu) {
    throw new NoCard(isSecureContext ? "this browser has no WebGPU, or it's switched off"
      : "browsers offer WebGPU only on pages with https or on this computer itself");
  }
  let adapter = null;
  try {
    adapter = await navigator.gpu.requestAdapter({ powerPreference: "high-performance" });
  } catch { /* the same answer as none */ }
  if (!adapter) throw new NoCard("this browser has WebGPU, but offers no graphics card for it");
  const info = adapter.info ?? {};
  const name = [info.vendor, info.architecture, info.description].filter(Boolean).join(" ").trim();
  if (info.isFallbackAdapter || adapter.isFallbackAdapter || SOFTWARE.test(`${name} ${info.device}`)) {
    throw new NoCard("a program only imitates a graphics card here");
  }
  let device;
  try {
    device = await adapter.requestDevice();
  } catch {
    throw new NoCard("the browser refused to open the graphics card");
  }
  return new Card(device, name || "a card whose name the browser hides", adapter.limits.maxBufferSize);
}

export class Card {
  constructor(device, name, largest_buffer) {
    Object.assign(this, { device, name, largest_buffer, pipelines: new Map(), longest_ms: 0 });
    this.gone = device.lost.then(({ reason }) => {
      if (reason === "destroyed") return new Promise(() => {});
      throw new Error("the browser lost the graphics card in the middle of the check");
    });
    this.gone.catch(() => {});
  }

  /** Memory on the card. If there isn't enough, the answer is an error and not a wrong number later. */
  async buffer(size, usage = GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_SRC | GPUBufferUsage.COPY_DST) {
    this.device.pushErrorScope("out-of-memory");
    const buffer = this.device.createBuffer({ size, usage });
    if (await this.device.popErrorScope()) throw new RangeError("too little free memory on the card");
    return buffer;
  }

  async pipeline(name) {
    if (!this.pipelines.has(name)) {
      const module = this.device.createShaderModule({ code: SHADERS[name] });
      this.pipelines.set(name, await this.device.createComputePipelineAsync({
        layout: "auto", compute: { module, entryPoint: "main" },
      }));
    }
    return this.pipelines.get(name);
  }

  /** Everything that is needed to put one piece of work into a submission. A buffer may be a part of one, with offset
      and size. `number` goes to binding 0 if it's given. */
  async work(name, buffers, groups, number = null) {
    const pipeline = await this.pipeline(name);
    const all = [...buffers];
    if (number !== null) {
      const small = this.device.createBuffer({ size: 16, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
      this.device.queue.writeBuffer(small, 0, new Uint32Array([number, 0, 0, 0]));
      all.unshift(small);
    }
    const group = this.device.createBindGroup({
      layout: pipeline.getBindGroupLayout(0),
      entries: all.map((one, binding) => ({ binding, resource: one.buffer ? one : { buffer: one } })),
    });
    return encoder => {
      const pass = encoder.beginComputePass();
      pass.setPipeline(pipeline);
      pass.setBindGroup(0, group);
      pass.dispatchWorkgroups(...groups);
      pass.end();
    };
  }

  /** Submits the pieces `times` times and waits for the end. Gives milliseconds. */
  async run(pieces, times = 1) {
    const encoder = this.device.createCommandEncoder();
    for (let i = 0; i < times; i++) for (const piece of pieces) piece(encoder);
    const start = performance.now();
    this.device.queue.submit([encoder.finish()]);
    await Promise.race([this.device.queue.onSubmittedWorkDone(), this.gone]);
    const ms = performance.now() - start;
    this.longest_ms = Math.max(this.longest_ms, ms);
    return ms;
  }

  /** How often the pieces fit into one submission of a good length. It feels its way up, never down from too much. */
  async times_for(pieces, aim_ms = AIM_MS) {
    let times = 1, ms = await this.run(pieces, 1);
    ms = await this.run(pieces, 1);     // the first one also got everything ready
    while (ms < aim_ms / 3 && times < 4096) {
      times = Math.min(4096, times * Math.max(2, Math.min(8, Math.floor(aim_ms / 2 / Math.max(ms, 0.1)))));
      ms = await this.run(pieces, times);
    }
    return Math.max(1, Math.min(Math.floor(times * aim_ms / ms), Math.ceil(times * MOST_MS / ms)));
  }

  async read(buffer, size) {
    const out = this.device.createBuffer({ size, usage: GPUBufferUsage.MAP_READ | GPUBufferUsage.COPY_DST });
    const encoder = this.device.createCommandEncoder();
    encoder.copyBufferToBuffer(buffer, 0, out, 0, size);
    this.device.queue.submit([encoder.finish()]);
    await Promise.race([out.mapAsync(GPUMapMode.READ), this.gone]);
    const data = out.getMappedRange().slice(0);
    out.destroy();
    return data;
  }

  /** Two blocks of the same size, full of changing numbers, as `parts` of at most 128 MiB that a shader can read. */
  async pair(mib, part_mib) {
    const buffers = [await this.buffer(mib * MIB), await this.buffer(mib * MIB)], parts = [];
    for (const buffer of buffers) {
      for (let at = 0; at < mib; at += part_mib) parts.push({ buffer, offset: at * MIB, size: part_mib * MIB });
    }
    for (const [place, part] of parts.entries()) {
      await this.run([await this.work("fill", [part], [part.size / 16 / 256], place + 1)]);
    }
    return { buffers, parts };
  }

  close() {
    this.device.destroy();
  }
}

/** Two matrices of whole numbers on the card, the piece of work that multiplies them, and the check of the result. */
export class Product {
  static N = 512;

  static async on(card, seed) {
    const made = new Product(), n = Product.N, size = n * n * 4;
    let x = (seed * 2654435761) >>> 0 || 1;
    const next = () => { x ^= x << 13; x ^= x >>> 17; x ^= x << 5; return x; };
    made.a = Float32Array.from({ length: n * n }, () => (next() & 255) - 128);
    made.b = Float32Array.from({ length: n * n }, () => (next() & 255) - 128);
    made.random = next;
    made.card = card;
    made.buffers = [await card.buffer(size), await card.buffer(size), await card.buffer(size)];
    card.device.queue.writeBuffer(made.buffers[0], 0, made.a);
    card.device.queue.writeBuffer(made.buffers[1], 0, made.b);
    made.multiply = await card.work("product", made.buffers, [n / 8 / 4, n / 8], n);
    return made;
  }

  /** Flips the lowest bit of one number of the result, in the card's own memory. Never of a zero: that makes a number
      too small for any sum, and a check that misses it isn't broken. */
  async flip() {
    const n = Product.N;
    let word = 0, right = 0;
    while (!right) {
      word = (this.random() >>> 0) % (n * n);
      const row = word - word % n;
      for (let m = 0; m < n; m++) right += this.a[row + m] * this.b[m * n + word % n];
    }
    await this.card.run([await this.card.work("flip", [this.buffers[2]], [1], word)]);
  }

  /** Freivalds: if C is right, A x (B x r) equals C x r for every r. A wrong C survives 20 random r with a chance of
      at most 1 in a million. JavaScript counts in 64 bits, so these sums are exact. */
  async is_wrong(rounds = 20) {
    const c = new Float32Array(await this.card.read(this.buffers[2], Product.N ** 2 * 4));
    return freivalds(this.a, this.b, c, Product.N, rounds, this.random).some(rows => rows.length > 0);
  }

  close() {
    for (const buffer of this.buffers) buffer.destroy();
  }
}

/** For each random r, the rows whose sums don't agree. */
export function freivalds(a, b, c, n, rounds, random) {
  const times = (matrix, vector) => {
    const out = new Float64Array(n);
    for (let i = 0, at = 0; i < n; i++) {
      let sum = 0;
      for (let j = 0; j < n; j++, at++) sum += matrix[at] * vector[j];
      out[i] = sum;
    }
    return out;
  };
  return Array.from({ length: rounds }, () => {
    const r = Float64Array.from({ length: n }, () => (random() >>> 9) & 1);
    const right = times(a, times(b, r)), told = times(c, r);
    return [...told.keys()].filter(row => told[row] !== right[row]);
  });
}
