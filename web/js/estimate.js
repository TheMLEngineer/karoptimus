// Which language model would fit, and how fast it could write. The same sum as in the app (engine/roofline.py), with
// the usual shares instead of measured ones, because no language model runs in this page.
import { MODELS, ROOFLINE as USUAL } from "./generated.js";

const round = (value, places) => Number(value.toFixed(places));
const kv_gb = (model, tokens) => 2 * model.layers * tokens * model.kv_heads * model.head_width * USUAL.kv_bytes / 1e9;

function candidate(model, memory_gb, gb_s, on_card) {
  const room = Math.min(USUAL.context, model.context_length);
  const chat = kv_gb(model, room), read = kv_gb(model, Math.min(USUAL.chat_tokens, room));
  const eta_w = USUAL.gpu_eta_w, eta_kv = USUAL.kv_share * eta_w;
  const ms = USUAL.usual_t0_ms + 1000 * (model.read_gb / (eta_w * gb_s) + read / (eta_kv * gb_s));
  return {
    model: model.id, weights_gb: round(model.weights_gb, 3), kv_gb: round(chat, 3),
    limit_tok_s: round(gb_s / (model.read_gb + read), 1), forecast_tok_s: on_card ? round(1000 / ms, 1) : null,
    fits: model.weights_gb + chat + USUAL.spare_gb <= memory_gb,
  };
}

/** `on_card`: the speed is the one of a graphics card. A processor gets no forecast before a model really ran on it. */
export function match(memory_gb, gb_s, on_card) {
  const candidates = MODELS.map(model => ({ rank: model.rank, ...candidate(model, memory_gb, gb_s, on_card) }))
    .sort((one, two) => two.rank - one.rank).map(({ rank, ...rest }) => rest);
  const basis = candidates[0];
  return {
    fast_memory_free_gb: round(memory_gb, 2), bandwidth_gb_s: round(gb_s, 1),
    eta: on_card ? round(basis.forecast_tok_s / basis.limit_tok_s, 3) : USUAL.cpu_eta_w, calibrated: false, candidates,
  };
}

export function speed(found) {
  if (!found.fits) return "The app checks whether it fits";
  return found.forecast_tok_s === null ? USUAL.speed_later : `about ${found.forecast_tok_s.toFixed(0)} tokens/s`;
}
