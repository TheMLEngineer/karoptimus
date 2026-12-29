// Opens a report from the visitor's own disk. The file is read by this page and goes nowhere.
import { el, fill, tests_table, verdict_box } from "./show.js";

const place = document.getElementById("own");

document.getElementById("file").addEventListener("change", async ({ target }) => {
  const [file] = target.files;
  if (!file) return;
  try {
    if (file.size > 20e6) throw new Error("it's larger than 20 MB");
    const report = JSON.parse(await file.text());
    if (report?.schema_version !== "1.0" || !Array.isArray(report.tests) || !report.verdict || !report.detector_proof?.faults) {
      throw new Error("it isn't a report of KarOptimus");
    }
    fill(place, verdict_box(report), el("p", { class: "soft" }, `${report.machine?.os ?? "Unknown system"}, version `
      + `${report.run?.app_version ?? "unknown"}. This shows what the file says. Only karoptimus replay judges it again.`), tests_table(report));
  } catch (error) {
    fill(place, el("p", {}, `This file can't be shown: ${error.message}. Choose web_report.json from the check, or `
      + "report.json out of a bundle."));
  }
});
