// Karo's three voices to try. The answers stand in the page, so a tap only shows another one and asks nobody.
const tones = document.getElementById("karo-tones"), answers = document.querySelectorAll("#karo-said [data-tone]");

tones.addEventListener("click", ({ target }) => {
  const chosen = target.closest("button")?.dataset.tone;
  if (!chosen) return;
  for (const button of tones.children) button.setAttribute("aria-pressed", String(button.dataset.tone === chosen));
  for (const answer of answers) answer.classList.toggle("now", answer.dataset.tone === chosen);
});
tones.hidden = false;
