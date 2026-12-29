// The judge of the app, engine/judge.py, for the browser. Same marks, same order, same words. tests/test_web.py lets
// both judge the same lines and compares.
import { CATALOG } from "./generated.js";

const HOLDS = {
  "==": (a, b) => a === b, "!=": (a, b) => a !== b, "<": (a, b) => a < b, "<=": (a, b) => a <= b,
  ">": (a, b) => a > b, ">=": (a, b) => a >= b,
};
const RANK = { NOT_CHECKED: 0, OK: 1, NOTE: 2, FAIL: 3 };
const LIMITED_SETS = { none: "limited_marks", baseline: "baseline_marks", first_day: "first_day_marks" };

const kind = value => ({ number: "number", boolean: "bool", string: "text" })[typeof value] ?? null;
const usable = (value, wanted) => !(typeof value === "number" && !Number.isFinite(value)) && kind(value) !== null
  && kind(value) === kind(wanted);

function holds(mark, metrics) {
  const value = metrics[mark.metric];
  return kind(value) !== null && kind(value) === kind(mark.value) && value === value && HOLDS[mark.op](value, mark.value);
}

export function judge_line(marks, line) {
  const metrics = Object.fromEntries(line.metrics.map(metric => [metric.name, metric.value]));
  for (const status of ["FAIL", "NOTE"]) {
    if (marks.some(mark => mark.status === status && mark.all.every(one => holds(one, metrics)))) return [status, null];
  }
  const needed = marks.flatMap(mark => mark.all);
  return needed.every(one => usable(metrics[one.metric], one.value)) ? ["OK", null] : ["NOT_CHECKED", "NO_SENSOR"];
}

function set_for(test, line) {
  const name = LIMITED_SETS[line.reference ?? "none"];
  return line.mode === "RUN:LIMITED" && (line.limited || "").trim() && name in test ? name : "marks";
}

export const is_caught = (marks, expect, line) => Boolean(line) && RANK[judge_line(marks, line)[0]] >= RANK[expect];

function judge_test(test, plant, real) {
  if (!real) return ["NOT_CHECKED", "NO_SENSOR"];
  if (real.reason_code) return ["NOT_CHECKED", real.reason_code];
  const marks = test[set_for(test, real)];
  if (!is_caught(marks, test.plant.expect, plant)) return ["NOT_CHECKED", "PLANT_MISSED"];
  let [status, reason] = judge_line(marks, real);
  if (judge_line(test.marks.filter(mark => mark.status === "FAIL"), real)[0] === "FAIL") [status, reason] = ["FAIL", null];
  if (test.needs_machines > 0 && status === "FAIL") status = "NOTE";
  return [status, reason];
}

/** As Python writes a number without decimals: a tie goes to the even neighbour. */
function whole(value) {
  const down = Math.floor(value), rest = value - down;
  return String(rest > 0.5 || (rest === 0.5 && down % 2) ? down + 1 : down);
}

function top_line(status, verified, judged, evidence, reals) {
  const name = !verified ? "detector_missed" : status === "NOT_CHECKED" ? "nothing" : status;
  const seconds = judged.reduce((sum, result) => sum + (reals.get(result.id).seconds || 0), 0);
  const words = {
    "{count}": evidence.length, "{have}": evidence.length === 1 ? "has" : "have", "{judged}": judged.length,
    "{tests}": judged.length === 1 ? "test" : "tests", "{were}": judged.length === 1 ? "was" : "were",
    "{seconds}": whole(seconds), "{id}": evidence[0] ?? "",
  };
  return Object.entries(words).reduce((line, [word, value]) => line.replaceAll(word, String(value)), CATALOG.lines[name]);
}

/** Lines of measurements go in, the verdict comes out. No clock, no question about the browser. */
export function judge(lines) {
  const detector = new Map(), plants = new Map(), reals = new Map();
  for (const line of lines) {
    if (line.phase === "detector") detector.set(line.fault_class, line);
    else (line.phase === "plant" ? plants : reals).set(line.test_id, line);
  }
  const proof = CATALOG.detector.map(fault => ({
    class: fault.class, caught: is_caught(fault.marks, fault.expect, detector.get(fault.class)),
  }));
  const tests = CATALOG.tests.filter(test => plants.has(test.id) || reals.has(test.id)).map(test => {
    const [status, reason_code] = judge_test(test, plants.get(test.id), reals.get(test.id));
    return { id: test.id, status, reason_code, blocks_ai: test.blocks_ai, code: test.help_code };
  });
  const verified = proof.every(fault => fault.caught);
  const judged = tests.filter(result => result.status !== "NOT_CHECKED");
  const worst = judged.reduce((most, result) => RANK[result.status] > RANK[most] ? result.status : most, "NOT_CHECKED");
  const status = verified ? worst : "NOT_CHECKED";
  const suspects = Object.fromEntries(CATALOG.tests.map(test => [test.id, test.suspect]));
  const evidence = judged.filter(result => result.status === status && status !== "OK").map(result => result.id);
  const suspect = evidence.length ? suspects[evidence[0]] : null;
  const fatal = judged.some(result => result.status === "FAIL" && result.blocks_ai);
  return {
    detector_proof: proof, tests,
    verdict: {
      line: top_line(status, verified, judged, evidence, reals), status,
      ai_setup: verified && judged.length > 0 && !fatal ? "allowed" : "blocked",
      suspect, evidence: evidence.filter(name => suspects[name] === suspect),
    },
  };
}

export function exit_code(judged) {
  if (!judged.detector_proof.every(fault => fault.caught)) return 2;
  return judged.tests.some(result => result.status === "FAIL") ? 1 : 0;
}
