// The browser check: first the planted faults, then six tests, then the verdict. It holds no page and no button, so
// that the page, the tests and anybody with an open console can start it.
import { match } from "./estimate.js";
import { MIB, NoCard, open_card, Product } from "./card.js";
import { Crew } from "./crew.js";
import { CATALOG, HELP, REGISTRY, VERSION } from "./generated.js";
import { exit_code, judge } from "./judge.js";
import { sha256 } from "./sha256.js";

export class Stopped extends Error {}

const HEAT_MS = 10000;          // two times: 10 s against 10 s
const SAMPLE_MS = 200;
const STALL_MS = 60;

const metric = (name, value, unit, extra = {}) => ({ name, value, unit, ...extra });
const round = (value, places) => Number(value.toFixed(places));
const median = values => [...values].sort((a, b) => a - b)[values.length >> 1];
const sleep = ms => new Promise(done => setTimeout(done, ms));

class NotChecked extends Error {
  constructor(code, why, metrics = []) {
    super(why);
    Object.assign(this, { code, metrics });
  }
}

export function machine_of_this_page() {
  const agent = navigator.userAgent, told = navigator.userAgentData?.platform;
  const os = told || (/android/i.test(agent) ? "Android" : /iphone|ipad/i.test(agent) ? "iOS"
    : /windows/i.test(agent) ? "Windows" : /mac/i.test(agent) ? "macOS" : /linux/i.test(agent) ? "Linux" : "unknown system");
  return { os, cores: navigator.hardwareConcurrency || 1, ram_gb: navigator.deviceMemory ?? null };
}

/** One run. `show(what, value)` tells the page what happens. `stop()` ends everything at the next possible moment. */
export class Check {
  constructor({ show = () => {}, earlier = null, plain = false, graphics = true, heat_ms = HEAT_MS } = {}) {
    Object.assign(this, { show, earlier, plain, graphics, heat_ms, stopped: false, hidden: false });
    this.lines = [];
    this.telemetry = [];
    this.seed = crypto.getRandomValues(new Uint32Array(1))[0] >>> 8;
    this.run_id = "10000000-1000-4000-8000-100000000000".replace(/[018]/g, digit =>
      (digit ^ crypto.getRandomValues(new Uint8Array(1))[0] & 15 >> digit / 4).toString(16));
    this.machine = machine_of_this_page();
    this.speeds = {};
  }

  // ---- Stop, stream ----

  stop() {
    this.stopped = true;
    this.crew?.end();
  }

  go_on() {
    if (this.stopped) throw new Stopped("stopped by you. Nothing was judged");
  }

  /** The page's own stream: one line for each beginning, end and speed, with no gap in the numbers. */
  write(kind, test_id, more = {}) {
    this.telemetry.push({
      v: 1, run_id: this.run_id, seq: this.telemetry.length, t_mono_ns: Math.round(performance.now() * 1e6),
      t_utc: new Date().toISOString(), kind, test_id, ...more,
    });
  }

  sample(test_id, device, speed, unit) {
    this.write("sample", test_id, {
      source: "browser", device, period_ms: SAMPLE_MS, fresh: true, values: {},
      missing: { temp_c: "NO_SENSOR", power_w: "NO_SENSOR", clock_mhz: "NO_SENSOR" }, detail: `${speed.toFixed(1)} ${unit}`,
    });
  }

  // ---- The run ----

  async run() {
    const begun = new Date(), hide = () => { if (document.hidden) this.hidden = true; };
    document.addEventListener("visibilitychange", hide);
    this.crew = new Crew(Math.max(1, Math.min(8, this.machine.cores - 1)), this.plain);
    try {
      this.path = (await this.crew.ask(0, "path")).path;
      this.show("path", this.path);
      try {
        if (!this.graphics) throw new NoCard("the graphics card was left out, as asked");
        this.card = await open_card();
      } catch (error) {
        if (!(error instanceof NoCard)) throw error;
        this.no_card = error.message;
      }
      this.show("card", this.card?.name ?? null);
      await this.prove();
      const tests = { "GPU-01": this.gpu_01, "CPU-02": this.cpu_02, "RAM-01": this.ram_01, "VRAM-04": this.vram_04,
        "AI-01": this.ai_01, "COOL-01": this.cool_01 };
      for (const [test_id, test] of Object.entries(tests)) await this.one(test_id, test);
      this.go_on();
      return this.finish(begun);
    } finally {
      document.removeEventListener("visibilitychange", hide);
      this.crew.end();
      this.card?.close();
    }
  }

  async one(test_id, test) {
    this.go_on();
    this.show("begin", test_id);
    this.write("begin", test_id);
    this.hidden = document.hidden;
    const start = performance.now(), frame = { test_id, phase: "real", mode: "RUN:LIMITED", adapter: "browser" };
    let real;
    try {
      const found = await test.call(this);
      this.go_on();
      if (this.hidden && found.timed) {
        throw new NotChecked("WATCHDOG_ABORT", "the page went to the background, and then its times mean nothing");
      }
      this.lines.push({ ...frame, phase: "plant", fault_class: this.test(test_id).plant.fault_class,
        metrics: found.plant, ...(found.reference ? { reference: found.reference } : {}), limited: found.limited });
      real = { metrics: found.real, coverage: found.coverage, limited: found.limited,
        ...(found.reference ? { reference: found.reference } : {}) };
    } catch (error) {
      this.go_on();
      if (error instanceof NotChecked) {
        real = { reason_code: error.code, metrics: error.metrics, coverage: error.message, limited: error.message };
      } else if (error instanceof RangeError) {     // the memory that was asked for isn't there
        real = { reason_code: "LOW_MEMORY", metrics: [], coverage: `not enough free memory: ${error.message}` };
      } else {
        real = { reason_code: "WATCHDOG_ABORT", metrics: [], coverage: String(error.message).slice(0, 200) };
      }
    }
    this.lines.push({ ...frame, ...real, fault_class: null, seconds: round((performance.now() - start) / 1000, 3) });
    this.write("end", test_id);
    this.show("end", this.result_of(test_id));
  }

  test = test_id => CATALOG.tests.find(test => test.id === test_id);

  need_card() {
    if (!this.card) throw new NotChecked("NO_ADAPTER", this.no_card);
    return this.card;
  }

  // ---- The detector ----

  /** Four planted faults, and each time the same check on clean data, which must stay silent. */
  async prove() {
    const add = (fault_class, ms, metrics) => {
      this.lines.push({ phase: "detector", test_id: "DETECTOR", fault_class, metrics, ms });
      this.show("fault", { class: fault_class, ms });
    };
    let start = performance.now();
    const n = 64, clean = await this.crew.ask(0, "products", { n, rounds: 1, seed: this.seed });
    const flipped = await this.crew.ask(0, "products", { n, rounds: 1, seed: this.seed, flip: true });
    add("BITFLIP", performance.now() - start, [metric("wrong_products", flipped.wrong ? 1 : 0, "count"),
      metric("clean_wrong_products", clean.wrong ? 1 : 0, "count")]);
    this.go_on();

    start = performance.now();
    const piece = async (held_up = 0) => {      // equal pieces of work, and the last one is held up for real
      const begun = performance.now();
      await this.crew.ask(0, "heat", { ms: 12 });
      if (held_up) await sleep(held_up);
      return performance.now() - begun;
    };
    // As in the app, each piece is compared with its neighbour. Another program that gets in the way for a moment
    // slows one pair, and the middle one of eight pairs doesn't notice.
    const before = [], after = [];
    for (let i = 0; i < 8; i++) {
      before.push(await piece());
      after.push(await piece());
    }
    const usual = median(before), slow = await piece(Math.max(STALL_MS, 4 * usual)) / usual;
    add("STALL", performance.now() - start, [metric("slowdown", round(slow, 2), "ratio"),
      metric("clean_slowdown", round(median(after.map((ms, i) => ms / before[i])), 2), "ratio")]);
    this.go_on();

    start = performance.now();
    const data = crypto.getRandomValues(new Uint8Array(65536)), whole = sha256(data), again = sha256(data);
    data[this.seed % data.length] ^= 1 << this.seed % 8;
    add("CORRUPT", performance.now() - start, [metric("sha256_equal", sha256(data) === whole, "bool"),
      metric("clean_sha256_equal", again === whole, "bool")]);
    this.go_on();

    start = performance.now();
    // Six values, each the middle one of three pieces of work that lie apart in time, for the same reason.
    const pieces = [];
    for (let i = 0; i < 18; i++) {
      const { done, ms } = await this.crew.ask(0, "heat", { ms: 12 });
      pieces.push(done / ms);
    }
    const speeds = [0, 1, 2, 3, 4, 5].map(i => median([pieces[i], pieces[i + 6], pieces[i + 12]]));
    const jump = values => Math.max(...values.map(value => 100 * Math.abs(value - median(values)) / median(values)));
    const wrong = speeds.map((value, i) => i === 3 ? value * 4 : value);
    add("READING", performance.now() - start, [metric("largest_jump_pct", round(jump(wrong), 1), "%"),
      metric("clean_largest_jump_pct", round(jump(speeds), 1), "%")]);
    this.show("proof", judge(this.lines).detector_proof);
  }

  // ---- The six tests ----

  /** GPU-01: products of whole numbers on the card. Every sum is exact, so a single wrong bit counts. */
  async gpu_01() {
    const card = this.need_card(), planted = await Product.on(card, this.seed + 1);
    await card.run([planted.multiply]);
    await planted.flip();
    const caught = await planted.is_wrong();
    planted.close();
    const start = performance.now();
    let wrong = 0, checked = 0;
    while (checked < 4 || (performance.now() - start < 1500 && checked < 40)) {
      this.go_on();
      const product = await Product.on(card, this.seed + 2 + checked);
      await card.run([product.multiply]);
      if (await product.is_wrong()) wrong++;
      checked++;
      product.close();
    }
    const told = (bad, of) => [metric("wrong_products", bad, "count"), metric("exact_wrong_products", bad, "count"),
      metric("bounded_wrong_products", null, "count"), metric("products_checked", of, "count")];
    return { plant: told(caught ? 1 : 0, 1), real: told(wrong, checked),
      coverage: `${checked} products of ${Product.N} x ${Product.N} whole numbers in FP32, each checked with 20 random sums`,
      limited: "WebGPU: only whole numbers, without the general FP32 products of the app" };
  }

  /** VRAM-04: copies inside the card. Read and written bytes both count, as in STREAM. */
  async vram_04() {
    const card = this.need_card(), small = (this.machine.ram_gb ?? 8) < 4;
    this.block_mib = small ? 64 : 256;
    this.part_mib = this.block_mib / 2;
    this.memory = await card.pair(this.block_mib, this.part_mib);
    const [source, target] = this.memory.buffers;
    const copy = mib => encoder => encoder.copyBufferToBuffer(source, 0, target, 0, mib * MIB);
    const gb_s = async (mib, rounds, stretch = 1) => {
      const times = await card.times_for([copy(mib)]);
      let best = 0;
      for (let i = 0; i < rounds; i++) {
        this.go_on();
        best = Math.max(best, 2 * mib * MIB * times / 1e6 / await card.run([copy(mib)], times * stretch));
      }
      return best;
    };
    // A card climbs to its full memory clock in steps of up to a second, so the first copies can be slower than it is.
    // The measurement begins when two seconds of copies have found nothing faster. A clock that stays low stays low.
    let settled = 0;
    for (const start = performance.now(), best = { at: start }; performance.now() - best.at < 2000
        && performance.now() - start < 10000;) {
      const now = await gb_s(this.block_mib, 1);
      if (now > settled * 1.02) best.at = performance.now();
      settled = Math.max(settled, now);
    }
    const sizes = [this.block_mib / 4, this.block_mib / 2, this.block_mib], speeds = [];
    for (const mib of sizes) speeds.push(await gb_s(mib, 4));
    speeds.push(Math.max(settled, speeds.pop()));
    const measured = speeds.at(-1);
    this.speeds.card = Math.max(...speeds);
    this.show("speed", { what: "card", gb_s: measured });
    const now = [metric("measured_gb_s", round(measured, 1), "GB/s")];
    const told = `copies inside the card: ${sizes.map((mib, i) => `${speeds[i].toFixed(0)} GB/s with ${mib} MiB`).join(", ")}`;
    if (!this.earlier?.card) {
      throw new NotChecked("NO_BASELINE", `${told}. The browser hides which card this is, so there is no rated speed to `
        + "compare with. Run the check again, and the second run is compared with this one", now);
    }
    const stalled = await gb_s(this.block_mib, 1, 2);
    const against = value => [metric("bandwidth_vs_baseline", round(value / this.earlier.card, 3), "ratio"),
      metric("measured_gb_s", round(value, 1), "GB/s"), metric("baseline_ref_gb_s", round(this.earlier.card, 1), "GB/s")];
    return { timed: true, reference: "baseline", plant: against(stalled), real: against(measured), coverage: told,
      limited: "no rated speed, because the browser hides which card this is. Compared with the run before" };
  }

  /** CPU-02: the same products on the processor, compared number by number with whole-number sums. */
  async cpu_02() {
    const how = (rounds, flip) => place => ({ n: 256, rounds, seed: this.seed + 100 * place + 10, flip });
    const planted = await this.crew.ask(0, "products", how(1, true)(0));
    const found = await this.crew.all("products", how(this.plain || this.path === "JavaScript" ? 2 : 8, false));
    const wrong = found.reduce((sum, one) => sum + one.wrong, 0), products = found.reduce((sum, one) => sum + one.products, 0);
    return { plant: [metric("mismatches", planted.wrong, "count")], real: [metric("mismatches", wrong, "count")],
      coverage: `${products} products of 256 x 256 whole numbers in FP32, on ${found.length} threads at once`,
      limited: `${this.path} in the browser, so not every unit of the processor is used` };
  }

  /** RAM-01: a slice of the memory, written completely and then read, and once more with every bit turned. */
  async ram_01() {
    const mib = (this.machine.ram_gb ?? 8) < 4 ? 64 : 256;
    const planted = await this.crew.ask(0, "memory", { bytes: 16 * MIB, seed: this.seed, flip: true });
    const { wrong, copy_ms } = await this.crew.ask(0, "memory", { bytes: mib * MIB, seed: this.seed + 1 });
    const mb_s = mib * MIB / 1e6 / (copy_ms / 1000);
    this.speeds.memory = mb_s / 1000;
    this.show("speed", { what: "memory", gb_s: mb_s / 1000 });
    const gb = round(mib * MIB / 1e9, 3);
    const has = this.machine.ram_gb;
    return { plant: [metric("mismatched_bits", planted.wrong, "count")],
      real: [metric("mismatched_bits", wrong, "count"), metric("gb_tested", gb, "GB"), metric("gb_fitted", has, "GB"),
        metric("mb_s", round(mb_s, 0), "MB/s")],
      coverage: `${mib} MiB written and compared twice${has ? `, of at least ${has} GB` : ""}. One core copied it at `
        + `${(mb_s / 1000).toFixed(0)} GB/s`,
      limited: "a page may only have a small slice of the memory" };
  }

  /** AI-01: two sizes of made-up weights give the fixed work and the speed, those forecast a larger one, and then the
      larger one is really read. Reading all weights once is what a model does for each word. */
  async ai_01() {
    let part, read;
    if (this.card && this.memory) {
      part = this.part_mib;
      const sums = await this.card.buffer(1024), pieces = [];
      for (const place of this.memory.parts) {
        pieces.push(await this.card.work("read", [place, sums], [part * MIB / 16 / 256 / 32]));
      }
      read = async (parts, stretch = 1) => {
        const use = pieces.slice(0, parts), times = await this.card.times_for(use, 70), took = [];
        for (let i = 0; i < 5; i++) { this.go_on(); took.push(await this.card.run(use, times * stretch) / times); }
        return Math.min(...took);
      };
    } else {
      part = (this.machine.ram_gb ?? 8) < 4 ? 16 : 64;
      read = async (parts, stretch = 1) => {
        const took = [];
        for (let i = 0; i < 4; i++) {
          this.go_on();
          const times = this.path === "JavaScript" ? 1 : 3;
          took.push((await this.crew.ask(0, "read", { bytes: parts * part * MIB, times: times * stretch })).ms / times);
        }
        return Math.min(...took);
      };
    }
    await read(1);
    const one = await read(1), two = await read(2), four = await read(4), held_up = await read(4, 2);
    const each = Math.max(two - one, two / 4), fixed = Math.max(0, one - each);
    const forecast = 1000 / (fixed + 4 * each), measured = 1000 / four, gb = 4 * part * MIB / 1e9;
    const roof = Math.max(part * MIB / 1e6 / each, gb * measured, this.card ? this.speeds.card ?? 0 : 0);
    const told = tok_s => [metric("forecast_ratio", round(tok_s / forecast, 3), "ratio"),
      metric("share_of_limit", round(tok_s * gb / roof, 3), "ratio"), metric("tok_s", round(tok_s, 1), "tok/s"),
      metric("forecast_tok_s", round(forecast, 1), "tok/s"), metric("limit_tok_s", round(roof / gb, 1), "tok/s")];
    return { timed: true, plant: told(1000 / held_up), real: told(measured),
      coverage: `${4 * part} MiB of made-up weights, read once for each word, forecast from ${part} and ${2 * part} MiB`,
      limited: "Estimate only. No language model ran here. Install KarOptimus for the full check with 71 tests" };
  }

  /** COOL-01: full work for two times 10 s. Does the machine still do as much at the end? */
  async cool_01() {
    const on_card = Boolean(this.card), device = on_card ? "gpu0" : "cpu", unit = "products/s";
    let burst;
    if (on_card) {
      this.product = await Product.on(this.card, this.seed + 7);
      const times = await this.card.times_for([this.product.multiply]);
      burst = async rest => {
        const start = performance.now();
        await this.card.run([this.product.multiply], times);
        if (rest) await sleep((performance.now() - start) * rest / (1 - rest));
        return [times, performance.now() - start];
      };
    } else {
      burst = async rest => {
        const start = performance.now();
        const found = await this.crew.all("heat", { ms: SAMPLE_MS, rest });
        return [found.reduce((sum, one) => sum + one.done, 0), performance.now() - start];
      };
    }
    const stretch = async (ms, rest = 0, told = null) => {
      const start = performance.now();
      let done = 0, some = 0, since = start;
      while (performance.now() - start < ms) {
        this.go_on();
        const [more] = await burst(rest);
        done += more; some += more;
        const now = performance.now();
        if (told && now - since >= SAMPLE_MS) {
          const speed = 1000 * some / (now - since);
          this.sample("COOL-01", device, speed, unit);
          told(speed, now - start);
          [some, since] = [0, now];
        }
      }
      return 1000 * done / (performance.now() - start);
    };
    const ratio = (cold, hot) => [metric("hot_speed_ratio", round(hot / cold, 3), "ratio"),
      metric("hot_speed", round(hot, 1), unit), metric("cold_speed", round(cold, 1), unit)];
    const plant = ratio(await stretch(600), await stretch(600, 0.35));
    this.show("heat", { ms: this.heat_ms, device: on_card ? "graphics card" : "processor", unit });
    const cold = await stretch(this.heat_ms, 0, (speed, at) => this.show("sample", { speed, at }));
    const hot = await stretch(this.heat_ms, 0, (speed, at) => this.show("sample", { speed, at: at + this.heat_ms }));
    const seconds = this.heat_ms / 1000;
    return { timed: true, plant, real: ratio(cold, hot),
      coverage: `${seconds} s against ${seconds} s of full work on the ${on_card ? "graphics card" : "processor"}`,
      limited: `${seconds} s against ${seconds} s. The app works for 15 min, and only that makes a machine really hot` };
  }

  // ---- The report ----

  result_of(test_id) {
    const judged = judge(this.lines).tests.find(test => test.id === test_id);
    const line = kind => this.lines.find(one => one.phase === kind && one.test_id === test_id);
    const real = line("real"), plant = line("plant");
    return {
      id: test_id, status: judged.status, ...(judged.reason_code ? { reason_code: judged.reason_code } : {}),
      ...(real.limited ? { limited: real.limited } : {}), blocks_ai: judged.blocks_ai, seconds: real.seconds,
      metrics: real.metrics, coverage: real.coverage,
      plant: plant ? { class: plant.fault_class, caught: judged.reason_code !== "PLANT_MISSED" } : null,
      adapter: "browser", code: judged.code,
    };
  }

  stream() {
    return this.telemetry.map(line => JSON.stringify(line) + "\n").join("");
  }

  finish(begun) {
    const judged = judge(this.lines), stream = this.stream(), faults = CATALOG.detector.map((fault, i) => ({
      class: fault.class, injected_into: fault.injected_into, simulated: fault.simulated,
      caught: judged.detector_proof[i].caught,
      ms_to_detect: round(this.lines.find(line => line.phase === "detector" && line.fault_class === fault.class).ms, 3),
    }));
    const first = judged.tests.find(test => test.id === judged.verdict.evidence[0]);
    const { os, cores, ram_gb } = this.machine;
    // A browser tells the size of the main memory up to a limit and nothing about the card. Both are "at least".
    const known_gb = this.card ? this.card.largest_buffer / 1e9 : ram_gb ?? 0;
    const gb_s = this.card ? this.speeds.card : this.speeds.memory;
    // Firefox and Safari tell nothing at all. Then the block that RAM-01 filled is what we know there is.
    const filled_gb = this.lines.flatMap(line => line.metrics ?? []).find(one => one.name === "gb_tested")?.value ?? 0.016;
    this.report = {
      schema_version: "1.0",
      run: { id: this.run_id, started_utc: begun.toISOString(), ended_utc: new Date().toISOString(), level: "WEB",
        front_end: "web", app_version: VERSION, registry_version: REGISTRY.version, registry_sha256: REGISTRY.sha256,
        exit_code: exit_code(judged) },
      machine: { id: this.run_id, os, ram_gb: ram_gb ?? filled_gb,
        cpu: `${cores} threads. The browser keeps the name${ram_gb ? "" : " and the size of the memory"} private`,
        gpus: this.card ? [{ name: this.card.name, vram_gb: null }] : [], drivers: {} },
      verdict: { ...judged.verdict, next_steps: first ? HELP[first.code].next.slice(0, 3) : [] },
      detector_proof: { verified: faults.every(fault => fault.caught), faults },
      tests: judged.tests.map(test => this.result_of(test.id)),
      match: gb_s && known_gb ? match(known_gb, gb_s, Boolean(this.card)) : null,
      telemetry: { file: "telemetry.jsonl", sha256: sha256(stream), lines: this.telemetry.length, loop_hz: 1000 / SAMPLE_MS },
      files: [],
    };
    return this.report;
  }
}
