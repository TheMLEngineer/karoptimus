// Reads the open format of the Open Compute Project, version 2: one JSON document on each line. It only shows what the
// file says. A blocked sensor has no value there, and it has none here either.
const OURS = "karoptimus", MOST_LINES = 100000;
const VERDICTS = { PASS: "OK", NOTE: "NOTE", FAIL: "FAIL", UNAVAILABLE: "NOT_CHECKED", UNKNOWN: "NOT_CHECKED" };

const known = verdict => Object.hasOwn(VERDICTS, verdict) ? VERDICTS[verdict] : null;

const NEVER = new Set(["__proto__", "constructor", "prototype"]);

/** JSON out of a stranger's file. Names that could change how every object of this page behaves are left out. */
export const plain_json = text => JSON.parse(text, (name, value) => NEVER.has(name) ? undefined : value);

/** One row for each measurement. Our own words come from the metadata; a file of another tool has the plain ones. */
export function read_ocptv(text) {
  const lines = text.split(/\r?\n/).filter(line => line.trim());
  if (lines.length < 3 || lines.length > MOST_LINES) throw new Error("it isn't a whole run in the OCP format");
  let parts;
  try {
    parts = lines.map(plain_json);
  } catch {
    throw new Error("one of its lines isn't JSON");
  }
  if (!parts.every((part, place) => part?.sequenceNumber === place)) throw new Error("a line is missing or in the wrong place");
  if (parts[0].schemaVersion?.major !== 2) throw new Error("it isn't version 2 of the OCP format");
  const start = parts.find(part => part.testRunArtifact?.testRunStart)?.testRunArtifact.testRunStart;
  if (!start || !parts.at(-1).testRunArtifact?.testRunEnd) throw new Error("the run has no beginning or no end");
  const names = new Map(), judged = new Map(), rows = [];
  for (const { testStepArtifact: step } of parts) {
    if (!step) continue;
    const id = String(step.testStepId ?? "");
    if (step.testStepStart) names.set(id, String(step.testStepStart.name ?? id));
    if (step.diagnosis) judged.set(id, known(step.diagnosis.type));
    const extra = step.measurement?.metadata?.[OURS] ?? (step.extension?.name === OURS ? step.extension.content : null);
    if (!step.measurement && !extra) continue;
    const value = extra ? extra.value : step.measurement.value;
    rows.push({ step: id, id: String(extra?.test_id ?? names.get(id) ?? id), name: String(extra?.name ?? step.measurement?.name ?? ""),
      value: ["number", "string", "boolean"].includes(typeof value) ? value : null, unit: String(extra?.unit ?? step.measurement?.unit ?? ""),
      verdict: known(extra?.verdict), note: String(extra?.engineering_note?.user_summary ?? ""),
      baseline: typeof extra?.baseline === "number" ? extra.baseline : null });
  }
  if (!rows.length) throw new Error("it holds no measurement");
  for (const row of rows) row.verdict ??= judged.get(row.step) ?? "NOT_CHECKED";
  return { machine: String(start.dutInfo?.dutInfoId ?? "unknown"), tool: `${start.name ?? "unknown"} ${start.version ?? ""}`.trim(), rows };
}
