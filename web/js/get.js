// The place to get the app: one choice for each system, this one first, and buttons that copy. Without this script all
// systems stand below each other.
import { machine_of_this_page } from "./check.js";
import { copies, el, put, tabs } from "./show.js";

const panels = [...document.querySelectorAll(".panel[data-system]")];
const lines = root => root.querySelectorAll(".command").forEach(block => {
  const button = el("button", { type: "button" }, "Copy"), line = block.querySelector("pre");
  block.querySelector("button")?.remove();
  copies(button, line.textContent.trim(), line);
  put(block, button);
});

/** The download for this system once more, for the end of the check. A phone gets the way to the other systems. */
export function offer() {
  const { os } = machine_of_this_page(), here = panels.find(panel => panel.dataset.system === os)?.querySelector(".offer");
  const made = here ? here.cloneNode(true) : el("div", { class: "offer" },
    el("a", { class: "pill large", href: "#get" }, "Get KarOptimus for your computer"));
  lines(made);
  return made;
}

/** The two ways to help, once more at the end of a good check. Both are links: nothing is sent from here. */
export function calibrate() {
  const made = document.getElementById("calibrate").cloneNode(true);
  made.removeAttribute("id");
  return made;
}

const choose = tabs(document.getElementById("tabs"), panels, ({ dataset: { system, state } }) => [system, state && el("small", {}, state)]);
const { os } = machine_of_this_page();
choose(Math.max(0, panels.findIndex(panel => panel.dataset.system === os)));
lines(document);

// For somebody who stands in front of a seller's laptop: the address of this page, ready to be sent there.
const link = document.getElementById("copy-link");
copies(link, document.querySelector('link[rel="canonical"]').href);
link.hidden = false;
