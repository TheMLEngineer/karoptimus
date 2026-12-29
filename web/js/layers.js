// Five layers of a machine, one at a time. The cards stand in the page, so a tap only shows others and asks nobody.
import { tabs } from "./show.js";

const panels = [...document.querySelectorAll("#layers .layer")];
tabs(document.getElementById("layer-tabs"), panels, ({ dataset: { name } }) => [name])(0);
for (const panel of panels) panel.querySelector("h3").className = "hush";        // the button says it already
