// Draws a report. Every word goes in as text and never as HTML, because a report may come from a stranger's file.
import { speed } from "./estimate.js";
import { HELP, NAMES, PROCESSORS, REASONS, ROOFLINE } from "./generated.js";

/** Puts parts into a place, with a space between two of them. A box around a text says nothing to somebody who hears the
 * page or copies it: without the space, "Android" and "In Closed Testing" become one word. */
export function put(place, ...parts) {
  for (const part of parts.filter(part => part !== null && part !== undefined && part !== "")) {
    const last = place.lastChild, apart = /\s$/.test(last?.data ?? "") || /^\s/.test(typeof part === "string" ? part : "");
    if (last && !apart) place.append(" ");
    place.append(part);
  }
  return place;
}

export const fill = (place, ...parts) => { place.replaceChildren(); return put(place, ...parts); };

/** el("p", {class: "soft"}, "text", child, ...) */
export function el(name, attributes = {}, ...children) {
  const made = document.createElement(name);
  for (const [key, value] of Object.entries(attributes)) made.setAttribute(key, value);
  return put(made, ...children);
}

const WORDS = { OK: "OK", NOTE: "Note", FAIL: "Fail", NOT_CHECKED: "Not checked" };
export const status = value => el("span", { class: `status ${value in WORDS ? value : "NOT_CHECKED"}` }, WORDS[value] ?? "Not checked");

export const plain_name = test_id => Object.hasOwn(NAMES, test_id) ? NAMES[test_id] : test_id;

const number = value => typeof value !== "number" ? String(value) : Math.abs(value) >= 100
  ? Math.round(value).toLocaleString("en-US") : String(Number(value.toPrecision(3)));

/** A speed that was measured and has no earlier run behind it. Nothing is missing there. */
const first_run = test => test.reason_code === "NO_BASELINE"
  && (test.metrics ?? []).some(metric => metric.name === "measured_gb_s");

/** The one or two numbers that matter, in words. */
export function headline(test) {
  const has = Object.fromEntries((test.metrics ?? []).map(metric => [metric.name, metric.value]));
  if (first_run(test)) return `Measured ${number(has.measured_gb_s)} GB/s · Run again to compare`;
  switch (test.id) {
    case "GPU-01": return "wrong_products" in has ? `${number(has.wrong_products)} wrong of ${number(has.products_checked)}` : "";
    case "VRAM-04": return "measured_gb_s" in has ? `${number(has.measured_gb_s)} GB/s` : "";
    case "CPU-02": return "mismatches" in has ? `${number(has.mismatches)} wrong numbers` : "";
    case "RAM-01": return "mismatched_bits" in has ? `${number(has.mismatched_bits)} wrong bits` : "";
    case "AI-01": return "forecast_ratio" in has ? `${number(100 * has.forecast_ratio)}% of the forecast` : "";
    case "COOL-01": return "hot_speed_ratio" in has ? `${number(100 * has.hot_speed_ratio)}% of the first seconds` : "";
    default: return (test.metrics ?? []).slice(0, 2).map(metric => `${metric.name} ${number(metric.value)}`).join(", ");
  }
}

export function test_row(test) {
  const first = first_run(test);
  const why = test.status === "NOT_CHECKED" && test.reason_code && !first
    ? `${test.reason_code}: ${REASONS[test.reason_code] ?? "unknown reason"}. ` : "";
  const help = ["NOTE", "FAIL"].includes(test.status) && HELP[test.code] ? `${HELP[test.code].means} ` : "";
  return el("tr", {},
    el("td", {}, plain_name(test.id), el("small", {}, el("code", { class: "test-id" }, test.id))),
    el("td", {}, first ? el("span", { class: "status NOT_CHECKED" }, "Measured") : status(test.status)),
    el("td", {}, headline(test), el("small", {}, why + help + (test.coverage ?? "").replace(/^[a-z]/, letter => letter.toUpperCase()))));
}

/** The verdict of a report in words, the same as banner() in karoptimus/engine/reference.py: a headline with the names
 * of the tests, and one calm sentence where a chip only met its heat limit. */
export function banner(report) {
  const { line, status: verdict } = report.verdict, of = Object.fromEntries(report.tests.map(test => [test.id, test]));
  if ([2, 3].includes(report.run?.exit_code)) return [line, ""];
  if (verdict === "NOT_CHECKED") return ["This run can't tell. No verdict is better than a wrong one.", ""];
  const judged = report.tests.filter(test => test.status !== "NOT_CHECKED").length;
  const found = report.tests.filter(test => test.status === verdict).map(test => test.id);
  const brake = of["COOL-03"]?.metrics?.find(metric => metric.name === "hw_brake")?.value;
  const calm = verdict === "NOTE" && of["COOL-03"]?.status === "NOTE" && brake === false && of["CPU-04"]?.status === "OK";
  const checks = judged === 1 ? "check" : "checks", first = plain_name(found[0] ?? ""), what = verdict === "FAIL" ? "failed" : "with a note";
  const told = verdict === "OK" ? (judged > 1 ? `All ${judged} checks OK` : "1 check OK")
    : calm && found.length === 1 ? `All ${judged} checks healthy — 1 normal note: ${first}`
    : `${found.length} of ${judged} ${checks} ${what}${found.length === 1 ? "" : ", first"}: ${first}`;
  const plain = (report.machine?.cpu ?? "").replace(/\((?:R|TM|C)\)|[®™]/g, "").replace(/\s+/g, " ").trim();
  const kind = PROCESSORS.find(([match]) => new RegExp(match).test(plain))?.[1] === "laptop" ? "laptop " : "";
  const sentence = (of["COOL-03"]?.coverage ?? "").includes("slowed down 0 times")
    ? "Your graphics card briefly reached a built-in limit under peak load, which is what it's for."
    : `Your processor briefly hit its built-in ${kind}heat limit under peak load while still running at full speed.`;
  return [(line.startsWith("SYNTHETIC: ") ? "SYNTHETIC: " : "") + told, calm ? `Nothing is broken. ${sentence}` : ""];
}

/** The sentence of the app itself, with its next steps. */
export function verdict_box(report) {
  const next = report.verdict.next_steps ?? [], [title, calm] = banner(report);
  const faults = report.detector_proof.faults, real = faults.filter(fault => !fault.simulated);
  return el("div", { class: "official" },
    el("p", { class: "verdict" }, status(report.verdict.status), " ", title),
    calm ? el("p", {}, calm) : null,
    title === report.verdict.line ? null : el("p", { class: "fine" }, report.verdict.line),
    el("p", { class: "fine" }, report.detector_proof.verified
      ? `Detector: ${real.filter(fault => fault.caught).length} of ${real.length} real planted faults caught, and the simulated one too.`
      : "The detector missed a planted fault. Nothing here may be trusted."),
    next.length ? el("ul", {}, ...next.map(step => el("li", {}, step))) : null);
}

export function tests_table(report) {
  return el("div", { class: "scroll" }, el("table", { class: "tests stack" },
    el("thead", {}, el("tr", {}, ...["Test", "Verdict", "Result"].map(head => el("th", { scope: "col" }, head)))),
    el("tbody", {}, ...report.tests.map(test_row))));
}

// ---- A run in the open format ----

/** How many of each verdict. It judges nothing: that is what the file says. */
export function run_box({ machine, tool, rows }) {
  const worst = ["FAIL", "NOTE", "OK"].find(one => rows.some(row => row.verdict === one)) ?? "NOT_CHECKED";
  const counts = Object.keys(WORDS).map(one => [one, rows.filter(row => row.verdict === one).length]).filter(([, count]) => count);
  return el("div", { class: "official" },
    el("p", { class: "verdict" }, status(worst), " ", counts.map(([one, count]) => `${count} ${WORDS[one]}`).join(", ")),
    el("p", { class: "fine" }, `Machine ${machine}, written by ${tool}. This shows what the file says and judges nothing again.`));
}

export function measurements_table({ rows }) {
  const told = (value, unit) => value === null ? "" : unit === "bool" ? (Number(value) ? "yes" : "no")
    : unit === "ratio" && typeof value === "number" ? `${number(100 * value)}%` : `${number(value)}${unit && unit !== "count" ? ` ${unit}` : ""}`;
  return el("div", { class: "scroll" }, el("table", { class: "tests stack" },
    el("thead", {}, el("tr", {}, ...["Test", "Verdict", "Result"].map(head => el("th", { scope: "col" }, head)))),
    el("tbody", {}, ...rows.map(row => el("tr", {},
      el("td", {}, row.name, el("small", {}, el("code", { class: "test-id" }, row.id))),
      el("td", {}, status(row.verdict)),
      el("td", {}, told(row.value, row.unit), el("small", {},
        row.note + (row.baseline === null ? "" : ` Compared with ${told(row.baseline, row.unit)}.`))))))));
}

// ---- The verdict in everyday words ----

const PARTS = { "GPU-01": "graphics card", "CPU-02": "processor", "RAM-01": "memory" };
const and = words => words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
const value_of = (report, test_id, name) =>
  report.tests.find(test => test.id === test_id)?.metrics?.find(metric => metric.name === name)?.value;

const parts_of = report => Object.keys(PARTS).filter(test_id => report.tests.some(test => test.id === test_id
  && ["OK", "FAIL"].includes(test.status))).map(test_id => PARTS[test_id]);

/** One headline, one sentence about speed, and how much was looked at. An OK never says more than that. */
export function verdict_words(report) {
  const of = Object.fromEntries(report.tests.map(test => [test.id, test.status]));
  const right = Object.keys(PARTS).filter(test_id => of[test_id] === "OK").map(test_id => PARTS[test_id]);
  const wrong = Object.keys(PARTS).filter(test_id => of[test_id] === "FAIL").map(test_id => PARTS[test_id]);
  const seconds = report.tests.reduce((sum, test) => sum + (test.seconds ?? 0), 0);
  const parts = [value_of(report, "GPU-01", "products_checked"), report.tests.find(test => test.id === "CPU-02")?.coverage?.match(/^\d+/)?.[0],
    value_of(report, "RAM-01", "gb_tested")];
  const looked = and([parts[0] && `${parts[0]} large products on the graphics card`, parts[1] && `${parts[1]}${parts[0] ? "" : " large products"} on the processor`,
    parts[2] && `${number(1000 * parts[2])} MB of memory`].filter(Boolean));
  const scope = `Checked for ${Math.round(seconds)} seconds: ${looked || "very little"}. The verdict covers exactly that.`;
  if (!report.detector_proof.verified) {
    return { status: "FAIL", title: "The alarm missed a planted fault.", line: "So nothing it says about this device counts. Close other programs and run it again.", scope };
  }
  if (wrong.length) {
    return { status: "FAIL", title: `Your ${and(wrong)} gave wrong results.`, line: "Run the check again. If it comes back, don't trust this device with an AI or with anything important, and have it repaired.", scope };
  }
  if (!right.length) return { status: "NOT_CHECKED", title: "There is more to see than this browser shows.", line: "The app reaches the hardware directly.", scope };
  const slow = [["COOL-01", "it eased off during 20 seconds of full work"], ["VRAM-04", "its graphics memory was slower than in the run before"],
    ["AI-01", "it stayed below its forecast speed, so another program may be using it"]]
    .filter(([test_id]) => ["NOTE", "FAIL"].includes(of[test_id])).map(([, words]) => words);
  const parts_right = and(right), all = right.length === Object.keys(PARTS).length;
  const errors = all ? `${parts_right[0].toUpperCase()}${parts_right.slice(1)} made not a single error` : "Not a single error";
  return { status: slow.length ? "NOTE" : "OK", scope,
    title: all ? "Your machine's math is spotless ✓" : `Your ${parts_right} got every sum right ✓`,
    line: slow.length ? `${errors}. One thing to know: ${and(slow)}.` : of["COOL-01"] === "OK"
      ? `${errors}, and the speed held during 20 seconds of full work. Well done, machine.` : `${errors}. Every planted fault was caught before that.` };
}

export function tile(name, big, words) {
  return el("div", {}, el("h3", {}, name), el("strong", {}, big), el("p", {}, words));
}

export function math_words(report) {
  const counts = [["GPU-01", "wrong_products"], ["CPU-02", "mismatches"], ["RAM-01", "mismatched_bits"]]
    .map(([test_id, name]) => value_of(report, test_id, name)).filter(count => typeof count === "number");
  const errors = counts.reduce((sum, count) => sum + count, 0), parts = parts_of(report);
  if (!counts.length) return ["Not yet", "This browser opened neither the graphics card nor enough memory. The app reaches both."];
  return [`${errors.toLocaleString("en-US")} error${errors === 1 ? "" : "s"}`, errors
    ? `Every result was checked, on the ${and(parts)}, and some were wrong.`
    : `Every result was checked, on the ${and(parts)}. None was off, not even by one bit.`];
}

/** Speed in words that mean something: does it stay fast, and how would an AI feel on it? */
export function heat_words(report) {
  const heat = report.tests.find(test => test.id === "COOL-01"), ratio = value_of(report, "COOL-01", "hot_speed_ratio");
  const best = report.match?.candidates.find(one => one.fits && one.forecast_tok_s !== null);
  const size = best?.model.match(/(\d+(?:\.\d+)?b)(?![a-z])/i)?.[1].toUpperCase();
  const pace = best && best.forecast_tok_s / ROOFLINE.reading_tok_s;
  const feel = best && size ? ` A private AI with ${size} parameters would write ${pace >= 3 ? "far faster than you read"
    : pace >= 1 ? "faster than you read" : "slower than you read"}, by estimate about ${Math.round(best.forecast_tok_s)} tokens a second.` : "";
  if (typeof ratio !== "number") return ["Not measured", `The page has to stay in front for this part.${feel}`];
  const share = Math.min(100, Math.round(100 * ratio));
  return heat.status === "OK" ? ["Steady", `After 20 seconds of full work it still ran at ${share}% of its first speed.${feel}`]
    : ["Eases off", `In 20 seconds of full work it went down to ${share}% of its first speed. More air under the machine often helps.${feel}`];
}

const MAKERS = { nvidia: "NVIDIA", amd: "AMD", intel: "Intel", apple: "Apple", qualcomm: "Qualcomm", arm: "Arm",
  "img-tec": "Imagination", samsung: "Samsung" };

/** What this browser told about the machine. What it keeps to itself isn't a fault of anybody, so nothing is said. */
export function hardware_words(report) {
  const { os, cpu, ram_gb, gpus } = report.machine, threads = parseInt(cpu, 10);
  const [first, ...rest] = (gpus[0]?.name ?? "").split(" "), maker = MAKERS[first.toLowerCase()];
  const kind = maker && rest.length ? ` (${rest.join(" ")})` : "";
  const memory = /size of the memory/.test(cpu) ? null : `at least ${number(ram_gb)} GB of memory`;
  return [gpus.length ? `${maker ?? "Graphics"} + ${threads} threads` : `${threads} threads`, `${and([gpus.length
    ? `${maker ? `${maker} graphics${kind}` : "A graphics card"} through WebGPU` : null, `${threads} processor threads`, memory]
    .filter(Boolean))}, on ${os}.`];
}

export function models_table(report) {
  if (!report.match) return el("p", { class: "fine" }, "The app reads your free memory to the megabyte and then names the models that fit.");
  return el("div", {}, el("p", { class: "fine" }, report.machine.gpus.length
    ? `An estimate from the ${number(report.match.bandwidth_gb_s)} GB/s measured above. No language model ran in this page.`
    : "What fits is an estimate. How fast it would write is unknown until a model has really run on this processor."),
  el("div", { class: "scroll" }, el("table", { class: "stack" },
    el("thead", {}, el("tr", {}, ...["Model", "Needs", "Speed"].map(head => el("th", { scope: "col" }, head)))),
    el("tbody", {}, ...report.match.candidates.map(one => el("tr", {}, el("td", {}, one.model),
      el("td", { class: "number" }, `${(one.weights_gb + one.kv_gb).toFixed(1)} GB with its chat`), el("td", {}, speed(one))))))));
}

// ---- One of several ----

/** A row of buttons over their panels: a press, the arrow keys, Home and End. Without a script all panels stand below
 * each other with their headings. `told` gives what stands on the button of a panel. Returns the way to choose one. */
export function tabs(row, panels, told) {
  const choose = (place, focus = false) => {
    panels.forEach((panel, at) => { panel.hidden = at !== place; });
    [...row.children].forEach((tab, at) => {
      tab.setAttribute("aria-selected", String(at === place));
      tab.tabIndex = at === place ? 0 : -1;
    });
    const tab = row.children[place];
    if (focus) tab.focus({ preventScroll: true });
    // A row that is wider than a phone slides, so that the chosen button and its neighbours can be seen.
    row.scrollTo({ left: tab.offsetLeft - (row.clientWidth - tab.offsetWidth) / 2 });
  };
  panels.forEach((panel, place) => {
    const tab = el("button", { type: "button", role: "tab", id: `tab-${panel.id}`, "aria-controls": panel.id }, ...told(panel));
    tab.addEventListener("click", () => choose(place));
    put(row, tab);
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", tab.id);
  });
  row.addEventListener("keydown", event => {
    const now = [...row.children].indexOf(document.activeElement), last = panels.length - 1;
    const next = { ArrowRight: now === last ? 0 : now + 1, ArrowLeft: now === 0 ? last : now - 1, Home: 0, End: last }[event.key];
    if (next === undefined || now < 0) return;
    event.preventDefault();
    choose(next, true);
  });
  row.hidden = false;
  return choose;
}

// ---- Copy, files ----

/** Older browsers, and pages without https, have no clipboard for scripts. The old command still works there. */
async function copied(text, line) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const shown = line ?? document.body.appendChild(el("span", { class: "hush" }, text));
    if (line?.closest("details")) line.closest("details").open = true;
    getSelection().selectAllChildren(shown);
    let done = false;
    try { done = document.execCommand("copy"); } catch { /* then it stays selected */ }
    if (!line) shown.remove();
    return done;
  }
}

/** The button copies the text and says so for a moment. Where nothing can be copied, the `line` that shows the text is
 * selected. Without such a line, the button itself shows the text. */
export function copies(button, text, line) {
  const words = button.textContent;
  button.setAttribute("aria-live", "polite");
  button.addEventListener("click", async () => {
    const done = await copied(text, line);
    button.textContent = done ? "Copied ✓" : line ? "Selected" : text;
    if (done || line) setTimeout(() => { button.textContent = words; }, 1800);
  });
}

export function save(name, text, type = "application/json") {
  const address = URL.createObjectURL(new Blob([text], { type })), link = el("a", { href: address, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(address), 10000);
}
