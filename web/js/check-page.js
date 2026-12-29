// The check on the page. One tap starts it, nothing is asked first. It counts four steps for people and
// ends with a verdict in plain words, the app for this system, and two ways to help. The drawer has everything for engineers.
import { Check, Stopped } from "./check.js";
import { calibrate, offer } from "./get.js";
import { el, fill, hardware_words, heat_words, math_words, models_table, plain_name, put, save, test_row, tile,
  verdict_box, verdict_words } from "./show.js";

const at = id => document.getElementById(id);
// The words of each step stand in the page, on the card that waits for the first tap.
const LINES = [...at("ready").querySelectorAll("li")];
const STEPS = [
  { id: "alarm", tests: [] },
  { id: "math", tests: ["GPU-01", "CPU-02", "RAM-01"] },
  { id: "speed", tests: ["VRAM-04", "AI-01"] },
  { id: "heat", tests: ["COOL-01"] },
].map((step, place) => ({ ...step, words: LINES[place].firstElementChild.textContent }));
const ORDER = STEPS.flatMap(step => step.tests);
const SHARE = { "GPU-01": 7, "CPU-02": 3, "RAM-01": 4, "VRAM-04": 7, "AI-01": 6, "COOL-01": 70 };
const FAULTS = {
  BITFLIP: ["One flipped bit", "in a product of two matrices"],
  STALL: ["A held-up step", "60 ms of standstill or more, after 16 equal pieces of work"],
  CORRUPT: ["One changed byte", "in 64 KB, found by its SHA-256"],
  READING: ["A false speed", "four times too high, in the page's own stream"],
};
// ?plain leaves WebAssembly out, ?nogpu the graphics card, ?short makes the heat test short. For tests of this page.
const asked = new URLSearchParams(location.search);
let check = null, earlier = null, curve = null, waiting = {}, ticking = 0, done = [];

const value = (test, name) => test?.metrics?.find(metric => metric.name === name)?.value;
const worst = tests => ["FAIL", "NOTE"].find(status => tests.some(test => test.status === status)) ?? "OK";

function show(part) {
  at("module").hidden = part === "idle";
  at("ready").hidden = part !== "idle";
  for (const id of ["live", "report"]) at(id).hidden = id !== part;
}

/** `kind`: waiting, running, or how it ended. A step that ended tells its result in two or three words. */
function step(id, kind, told = "") {
  const place = at(`step-${id}`), number = STEPS.findIndex(one => one.id === id) + 1;
  place.className = kind;
  place.querySelector(".got").textContent = told;
  if (kind === "running") at("now").textContent = `Step ${number} of ${STEPS.length}: ${STEPS[number - 1].words}`;
}

function begin() {
  done = [];
  at("progress").value = 0;
  at("faults").replaceChildren();
  at("rows").replaceChildren();
  for (const { id } of STEPS) step(id, "waiting");
  step("alarm", "running");
  at("curve").hidden = true;
  at("notice").hidden = true;
  show("live");
  at("check").scrollIntoView({ block: "start" });
  const began = performance.now(), tick = () => { at("clock").textContent = `${Math.floor((performance.now() - began) / 1000)} s`; };
  tick();
  ticking = setInterval(tick, 250);
  at("stop").focus({ preventScroll: true });
}

function draw_curve({ speed, at: ms }) {
  curve.points.push([ms, speed]);
  const most = Math.max(...curve.points.map(([, value]) => value)) * 1.12;
  const x = value => 8 + 704 * value / (2 * curve.ms), y = value => 146 - 130 * value / most;
  curve.line.setAttribute("points", curve.points.map(([when, value]) => `${x(when).toFixed(1)},${y(value).toFixed(1)}`).join(" "));
  at("curve-now").textContent = `${Math.round(speed).toLocaleString("en-US")} ${curve.unit} now.`;
}

/** What a finished step has found, from its tests. */
function found_by(id, tests) {
  const by = Object.fromEntries(tests.map(test => [test.id, test]));
  if (id === "math") {
    const errors = [["GPU-01", "wrong_products"], ["CPU-02", "mismatches"], ["RAM-01", "mismatched_bits"]]
      .map(([test_id, name]) => value(by[test_id], name)).filter(count => typeof count === "number");
    const sum = errors.reduce((all, count) => all + count, 0);
    return errors.length ? `${sum.toLocaleString("en-US")} error${sum === 1 ? "" : "s"}` : "not in this browser";
  }
  if (id === "speed") {
    const speed = value(by["VRAM-04"], "measured_gb_s") ?? value(done.find(test => test.id === "RAM-01"), "mb_s") / 1000;
    return speed ? `${speed >= 100 ? Math.round(speed) : speed.toFixed(1)} GB/s` : "measured";
  }
  const ratio = value(by["COOL-01"], "hot_speed_ratio");
  return ratio ? `${Math.min(100, Math.round(100 * ratio))}% of its speed when warm` : "not measured";
}

const on = {
  path: path => { at("machine").textContent = `Processor work ran as ${path}.`; },
  card: name => { at("machine").textContent += name ? ` Graphics card through WebGPU: ${name}.` : " No graphics card through WebGPU."; },
  fault: ({ class: name, ms }) => {
    const [title, where] = FAULTS[name];
    waiting[name] = el("span", { class: "status running" }, "planted");
    put(at("faults"), el("li", {}, waiting[name], el("span", {}, title, el("small", {}, `${where}, ${ms.toFixed(0)} ms`))));
    at("progress").value += 0.75;
  },
  proof: proof => {
    for (const { class: name, caught } of proof) waiting[name].replaceWith(el("span", { class: `status ${caught ? "OK" : "FAIL"}` },
      caught ? "caught" : "missed"));
    const real = proof.filter(fault => fault.class !== "READING"), caught = real.filter(fault => fault.caught).length;
    step("alarm", caught === real.length ? "OK" : "FAIL", `${caught} of ${real.length} caught`);
    at("proof-line").textContent = `${caught}/${real.length} browser detector checks ${caught === real.length ? "VERIFIED" : "NOT VERIFIED"}. `
      + "The fourth fault of the app is a false temperature. A browser has no sensor, so a false speed stands in for it.";
  },
  begin: test_id => {
    step(STEPS.find(one => one.tests.includes(test_id)).id, "running");
    at("now").textContent += ` (${plain_name(test_id)}, ${test_id})`;
  },
  end: test => {
    done.push(test);
    put(at("rows"), test_row(test));
    at("progress").value = 3 + ORDER.slice(0, ORDER.indexOf(test.id) + 1).reduce((sum, name) => sum + SHARE[name], 0);
    const { id, tests } = STEPS.find(one => one.tests.at(-1) === test.id) ?? {};
    if (id) {
      const of_step = done.filter(one => tests.includes(one.id));
      step(id, worst(of_step), found_by(id, of_step));
    }
  },
  heat: ({ ms, device, unit }) => {
    curve = { ms, unit, points: [], line: at("line") };
    curve.line.setAttribute("points", "");
    at("curve").hidden = false;
    at("curve-title").textContent = `Full work on the ${device}, the first ${ms / 1000} s against the next ${ms / 1000}.`;
  },
  sample: sample => {
    draw_curve(sample);
    at("progress").value = 30 + SHARE["COOL-01"] * Math.min(1, sample.at / (2 * curve.ms));
  },
};

function finish(report) {
  const text = JSON.stringify(report, null, 2) + "\n", stream = check.stream();
  const button = (id, words, action) => {
    const made = el("button", { class: "pill quiet", type: "button", id }, words);
    made.addEventListener("click", action);
    return made;
  };
  const { title, line, scope, status } = verdict_words(report), faults = report.detector_proof.faults.filter(fault => !fault.simulated);
  const caught = faults.filter(fault => fault.caught).length;
  fill(at("verdict"), el("span", { class: `seal ${status}`, "aria-hidden": "true" }), el("h2", {}, title),
    el("p", {}, line), el("p", { class: "fine" }, scope));
  fill(at("tiles"),
    tile("Alarm verified", `${caught} of ${faults.length}`, caught === faults.length
      ? "We broke things on purpose, and this check noticed every time. So its verdict counts."
      : "This check missed a fault that it had planted itself. So its verdict doesn't count."),
    tile("Math accuracy", ...math_words(report)), tile("Speed & heat", ...heat_words(report)),
    tile("Hardware seen", ...hardware_words(report)));
  fill(at("next"), el("p", { class: "bridge" }, "Browsers lock away temperature sensors, SSD health, battery wear, and exact "
    + "free graphics memory to protect your privacy. Ready for all 71 checks and Karo, your offline AI?"), offer(),
  // Asked only after something good happened, and never after a fault.
  ["OK", "NOTE"].includes(status) ? calibrate() : null);
  at("official").replaceChildren(verdict_box(report));
  at("models").replaceChildren(models_table(report));
  fill(at("files"), button("save", "Download web_report.json", () => save("web_report.json", text)),
    button("save-lines", "Download telemetry.jsonl", () => save("telemetry.jsonl", stream, "application/jsonl")));
  at("raw").textContent = text;
  show("report");
  at("report").focus({ preventScroll: true });
  at("check").scrollIntoView({ block: "start" });
  globalThis.karoptimus = { report, telemetry: stream, lines: check.lines, text };     // for tests and the curious
}

async function start() {
  if (ticking) return;
  begin();
  try {
    check = new Check({ show: (what, told) => on[what]?.(told), earlier, plain: asked.has("plain"),
      graphics: !asked.has("nogpu"), ...(asked.has("short") ? { heat_ms: 1000 } : {}) });
    const report = await check.run();
    if (check.speeds.card) earlier = { card: check.speeds.card };
    finish(report);
  } catch (error) {
    at("notice").textContent = error instanceof Stopped || check?.stopped ? "Stopped by you. Nothing was judged."
      : `The check broke off, and nothing was judged: ${error.message}.`;
    at("notice").hidden = false;
    show("idle");
    at("start").focus({ preventScroll: true });
    globalThis.karoptimus = { error: String(error.message) };
  } finally {
    clearInterval(ticking);
    ticking = 0;
  }
}

for (const { id, words } of STEPS) put(at("steps"), el("li", { id: `step-${id}`, class: "waiting" }, el("span", {}, words),
  " ", el("span", { class: "got" })));
at("stop").addEventListener("click", () => check?.stop());
for (const button of document.querySelectorAll("button.start")) {
  button.addEventListener("click", start);
  button.disabled = false;
}
