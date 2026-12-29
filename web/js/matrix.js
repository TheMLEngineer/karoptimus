// The matrix on the first page: a real product, and a real bit that the visitor flips.
import { freivalds } from "./card.js";

const N = 8, ROUNDS = 20;
const cells = document.getElementById("cells"), answer = document.getElementById("answer");
const random = () => crypto.getRandomValues(new Uint32Array(1))[0];
const whole = () => Float32Array.from({ length: N * N }, () => (random() & 63) - 32);
let a, b, c;
do {        // no zero in the result: its last bit is a number with 44 zeros behind the point, and no sum can see that
  a = whole();
  b = whole();
  c = new Float32Array(N * N);
  for (let i = 0; i < N; i++) for (let k = 0; k < N; k++) for (let j = 0; j < N; j++) c[i * N + j] += a[i * N + k] * b[k * N + j];
} while (c.includes(0));
let flipped = null, at = 0;

function check() {
  const start = performance.now(), found = freivalds(a, b, c, N, ROUNDS, random), ms = performance.now() - start;
  const loud = found.filter(rows => rows.length), rows = new Set(found.flat());
  return { loud: loud.length, rows: [...rows], ms };
}

function say(kind, strong, text) {
  answer.className = `answer ${kind}`;
  const word = document.createElement("strong");
  word.textContent = strong;
  answer.replaceChildren(word, ` ${text}`);
}

function draw(result) {
  [...cells.children].forEach((cell, place) => {
    cell.textContent = Number.isInteger(c[place]) ? String(c[place]) : `${Math.trunc(c[place])}…`;
    cell.className = place === flipped ? "wrong" : result.rows.includes(Math.floor(place / N)) ? "suspect" : "";
    cell.tabIndex = place === at ? 0 : -1;
    cell.setAttribute("aria-label", `Row ${Math.floor(place / N) + 1}, column ${place % N + 1}: ${cell.textContent}`);
  });
}

function flip(place) {
  const words = new Uint32Array(c.buffer), old = flipped;
  if (old !== null) words[old] ^= 1;
  flipped = old === place ? null : place;
  const before = c[place];
  if (flipped !== null) words[place] ^= 1;
  at = place;
  const result = check();
  draw(result);
  if (flipped === null) {
    say("", "All rows add up again.", "You took the bit back. Flip another one.");
  } else if (result.loud) {
    say("caught", "Caught.", `${before} became ${Number(c[place].toPrecision(10))}, one bit in 32. ${result.loud} of ${ROUNDS} random sums don't agree, `
      + `and all of them point to row ${result.rows.map(row => row + 1).join(", ")}. No program would have told you.`);
  } else {
    say("", "Missed.", "That happens once in a million times with 20 random sums. Click again.");
  }
}

for (let place = 0; place < N * N; place++) {
  const cell = document.createElement("button");
  cell.type = "button";
  cell.addEventListener("click", () => flip(place));
  cells.append(" ", cell);
}
cells.addEventListener("keydown", event => {
  const step = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: N, ArrowUp: -N }[event.key];
  if (!step || at + step < 0 || at + step >= N * N) return;
  event.preventDefault();
  cells.children[at].tabIndex = -1;
  at += step;
  cells.children[at].tabIndex = 0;
  cells.children[at].focus();
});
draw(check());
