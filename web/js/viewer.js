// Opens reports from the visitor's own disk, chosen or dropped. The files are read by this page and go nowhere.
import { plain_json, read_ocptv } from "./ocptv.js";
import { el, fill, measurements_table, run_box, tests_table, verdict_box } from "./show.js";

const MOST_FILES = 200;
const place = document.getElementById("own"), zone = document.getElementById("drop");

function parts_of(name, text) {
  if (/\.jsonl$/i.test(name)) {
    const run = read_ocptv(text);
    return [run_box(run), measurements_table(run)];
  }
  const report = plain_json(text);
  if (report?.schema_version !== "1.0" || !Array.isArray(report.tests) || !report.verdict || !report.detector_proof?.faults) {
    throw new Error("it isn't a report of KarOptimus");
  }
  return [verdict_box(report), el("p", { class: "soft" }, `${report.machine?.os ?? "Unknown system"}, version `
    + `${report.run?.app_version ?? "unknown"}. This shows what the file says. Only karoptimus replay judges it again.`), tests_table(report)];
}

async function shown(file) {
  try {
    if (/\.zip$/i.test(file.name)) throw new Error("it's a whole bundle. Unpack it first and choose ocptv.jsonl or report.json in it");
    if (file.size > 20e6) throw new Error("it's larger than 20 MB");
    return parts_of(file.name, await file.text());
  } catch (error) {
    return [el("p", {}, `This file can't be shown: ${error.message}. Choose web_report.json from the check, or ocptv.jsonl or `
      + "report.json out of a bundle.")];
  }
}

async function open(files) {
  const chosen = [...files].slice(0, MOST_FILES);
  if (!chosen.length) return;
  if (chosen.length === 1) return fill(place, ...await shown(chosen[0]));
  const boxes = [];
  for (const file of chosen) boxes.push(el("details", {}, el("summary", {}, file.name), ...await shown(file)));
  fill(place, el("p", { class: "soft" }, `${boxes.length} files`), ...boxes);
}

document.getElementById("file").addEventListener("change", ({ target }) => open(target.files));
for (const name of ["dragenter", "dragover"]) {
  zone.addEventListener(name, event => { event.preventDefault(); zone.classList.add("over"); });
}
zone.addEventListener("dragleave", ({ relatedTarget }) => { if (!zone.contains(relatedTarget)) zone.classList.remove("over"); });
zone.addEventListener("drop", event => {
  event.preventDefault();       // or the browser would open the file in place of this page
  zone.classList.remove("over");
  open(event.dataTransfer.files);
});
