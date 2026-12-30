"""Which AI fits this machine? Answered from the machine's own report, without a download and without a guess about
the hardware: the free memory, the memory speed and the fixed work per token were all measured.

A model fits if its file, the memory of the whole chat and 1 GB for everybody else go into the fast memory that is
really free. It's offered if its forecast is also faster than people read.
"""

import re
from dataclasses import dataclass, field

from karoptimus.engine import roofline
from karoptimus.engine.gguf_meta import Shape

SPARE_GB = 1.0
READING_TOK_S = 11.0
CONTEXT = 8192              # tokens that get room
CHAT_TOKENS = 2048          # tokens that are really there while the forecast is made
UNMEASURED_GB_S = 25.0      # stands where a check couldn't measure the memory. It never becomes a number for people
COMPACT_GB = 3.0            # without a measured speed, a file up to this size is what a phone is recommended
FREE_SHARE = 0.3            # of all memory, where not even the free part was measured. Phones leave about a third
USUAL_T0_MS = 2.0           # without a measurement. Larger than on the one laptop measured, so never too good
# Faults that a downloaded, checked model in memory doesn't meet. Everything else may give wrong answers.
MAY_BE_OVERRULED = frozenset({"SSD-02", "NIC-01", "NIC-02", "NIC-05", "SYS-01"})
SPEED_LATER = "Fits in memory — speed is measured on first run"
KINDS = {"f16": "F16", "q8_0": "Q8_0", "q4_0": "Q4_0"}
_PROGRAM = re.compile(r"([\w.+-][\w .+-]{0,40}?) (\d+(?:\.\d+)?) GB")


class CannotMatch(RuntimeError):
    """The report doesn't say enough for a forecast."""


@dataclass(frozen=True)
class Memory:
    """The fast memory of a machine, as its report tells it."""
    where: str                              # "graphics card" or "main memory"
    free_gb: float
    machine: roofline.Machine
    flash_attn: bool
    calibrated: bool
    programs: tuple[tuple[str, float], ...]
    speed_known: bool = True                # False: the check couldn't measure it, for example with Battery Saver on
    free_known: bool = True                 # False: a cautious share of all memory

    @property
    def tells_speed(self) -> bool:
        """The usual values came close on graphics cards. On processors they don't: a phone may calculate much slower
        than it reads its memory. So there nobody hears a number before a model has really run."""
        return self.speed_known and (self.calibrated or self.where != "main memory")


@dataclass
class Match:
    answer: str                             # yes, no or blocked
    lines: list[str]
    match: dict | None = None               # as in report.schema.json
    reclaimable_gb: float = 0.0
    programs: list[dict] = field(default_factory=list)


def _values(report: dict, test_id: str) -> dict:
    test = next((test for test in report["tests"] if test["id"] == test_id), None)
    return {metric["name"]: metric["value"] for metric in test["metrics"]} if test else {}


def _programs(report: dict, test_id: str, before: str) -> tuple[tuple[str, float], ...]:
    """Names and sizes from the sentence that the test wrote. Only names of programs are in there, never paths."""
    said = next((test.get("coverage", "") for test in report["tests"] if test["id"] == test_id), "")
    _, found, listed = said.partition(before)
    pairs = [(name.strip(), float(gb)) for name, gb in _PROGRAM.findall(listed)] if found else []
    return tuple(sorted(pairs, key=lambda pair: (-pair[1], pair[0])))


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and value > 0


def _measured_free(report: dict) -> tuple[str, float, bool]:
    """Where the free memory is, how much, and whether that was measured."""
    for test_id, where in (("VRAM-01", "graphics card"), ("RAM-05", "main memory")):
        if _is_number(_values(report, test_id).get("free_gb")):
            return where, _values(report, test_id)["free_gb"], True
    if report["machine"].get("gpus"):       # the memory of a card says nothing about the main memory, nor the reverse
        raise CannotMatch("the report doesn't say how much memory of the card is free. Run level l1 or l3 first")
    if not _is_number(total := report["machine"].get("ram_gb")):
        raise CannotMatch("the report doesn't say how much memory this machine has. Run level l1 or l3 first")
    full = any(test["id"] == "RAM-05" and test.get("reason_code") == "LOW_MEMORY" for test in report["tests"])
    return "main memory", SPARE_GB if full else round(FREE_SHARE * total, 1), False


def memory(report: dict, measured_only: bool = False) -> Memory:
    """The card if it was measured, else the main memory. If only the speed is missing, the free memory still says
    what fits, and nobody hears a speed. `measured_only`: then there's no answer at all, as in the report itself."""
    card, card_speed = _values(report, "VRAM-01"), _values(report, "VRAM-04")
    if "free_gb" in card and _is_number(card_speed.get("measured_gb_s")):
        where, free, gb_s = "graphics card", card["free_gb"], card_speed["measured_gb_s"]
        programs = _programs(report, "VRAM-01", "also on the card: ")
    else:
        ram, speed = _values(report, "RAM-05"), _values(report, "RAM-04")
        if "free_gb" not in ram or not _is_number(speed.get("measured_gb_s")):
            if measured_only:
                raise CannotMatch("the report holds neither free memory nor memory speed. Run level l1 or l3 first")
            where, free, known = _measured_free(report)
            on_card = where == "graphics card"
            return Memory(where, float(free), roofline.Machine(
                UNMEASURED_GB_S, USUAL_T0_MS, roofline.GPU_ETA_W if on_card else roofline.CPU_ETA_W,
                roofline.KV_SHARE * (roofline.GPU_ETA_W if on_card else roofline.CPU_ETA_W)), True, False,
                _programs(report, *(("VRAM-01", "also on the card: ") if on_card else ("RAM-05", "most memory: "))),
                speed_known=False, free_known=known)
        where, free, gb_s = "main memory", ram["free_gb"], speed["measured_gb_s"]
        programs = _programs(report, "RAM-05", "most memory: ")
    ai = _values(report, "AI-01")
    on_card, flash = where == "graphics card", bool(ai.get("flash_attn", True))
    eta_w = roofline.GPU_ETA_W if on_card else roofline.CPU_ETA_W
    calibrated = _is_number(ai.get("eta_w")) and _is_number(ai.get("eta_kv")) and "t0_ms" in ai
    machine = roofline.Machine(gb_s, ai["t0_ms"], ai["eta_w"], ai["eta_kv"]) if calibrated else roofline.Machine(
        gb_s, USUAL_T0_MS, eta_w, roofline.KV_SHARE * eta_w if flash else roofline.KV_WITHOUT_FLASH)
    return Memory(where, float(free), machine, flash, calibrated, programs)


def gate(report: dict, overrule: bool = False) -> str | None:
    """Why this machine gets no AI, or None. Only faults that can't touch the answers may be overruled, and only if
    the person asks for it. A stopped run or one without a verdict can't."""
    if report["verdict"]["ai_setup"] != "blocked":
        return None
    failed = [test["id"] for test in report["tests"] if test["status"] == "FAIL"]
    serious = [name for name in failed if name not in MAY_BE_OVERRULED]
    if not failed:
        return "the run was stopped or reached no verdict, so nobody knows if this machine calculates correctly"
    if serious or report["run"]["exit_code"] == 3:
        return f"{', '.join(serious or failed)} failed, and that can't be overruled"
    return None if overrule else f"{', '.join(failed)} failed. This can be overruled with --overrule"


def candidate(name: str, shape: Shape, have: Memory, kind: str = "F16", context: int = CONTEXT,
              chat_tokens: int = CHAT_TOKENS, eyes_gb: float = 0.0) -> dict:
    room = min(context, shape.context_length)
    kv_gb = shape.kv_gb(room, kind)
    plan = roofline.forecast(have.machine, shape.load(min(chat_tokens, room), have.flash_attn, kind))
    return {"model": name, "weights_gb": round(shape.weights_gb, 3), "kv_gb": round(kv_gb, 3),
            "limit_tok_s": round(plan.limit_tok_s, 1), "forecast_tok_s": round(plan.forecast_tok_s, 1),
            "fits": shape.weights_gb + kv_gb + eyes_gb + SPARE_GB <= have.free_gb,
            **({} if have.speed_known else {"compact": have.where != "main memory" or shape.weights_gb <= COMPACT_GB})}


def usable(found: dict) -> bool:
    """It fits, and nothing says that it's slower than people read. Without a forecast, the speed of the memory still
    sets a limit. Where nobody measured even that, the size of the file decides."""
    if not found["fits"]:
        return False
    if found["forecast_tok_s"] is not None:
        return found["forecast_tok_s"] > READING_TOK_S
    return found["compact"] if "compact" in found else found["limit_tok_s"] > READING_TOK_S


def _of_the_list(model: dict) -> dict:
    """What a newer list says about a model besides its size. An older list says nothing, and then neither do we."""
    if "kinds" not in model:
        return {}
    return {key: model[key] for key in ("name", "family", "kinds", "license")} | (
        {"unfiltered": True} if model.get("unfiltered") else {}) | (
        {"eyes_gb": round(model["eyes"]["size_bytes"] / 1e9, 3)} if "eyes" in model else {})


def companion(one: dict, have: Memory) -> dict:
    """A model that another program runs. Only the memory is measured here, so nobody hears a speed: drawing depends
    on how fast a chip calculates, and not on its memory. What the makers measured on their card is told as theirs."""
    needs_a_card = one["kind"] in ("image", "video") and have.where == "main memory"
    return {"model": one["id"], "name": one["name"], "kind": one["kind"], "engine": one["engine"],
            "license": one["license"], "needs_gb": one["needs_gb"],
            "fits": one["needs_gb"] + SPARE_GB <= have.free_gb and not needs_a_card,
            **({"needs_a_card": True} if needs_a_card else {}),
            **({"maker_speed": {key: one["maker_speed"][key] for key in ("value", "on")}} if "maker_speed" in one
               else {})}


def choose(models: list[dict], found: dict[str, dict]) -> list[str]:
    """The best one, then at most two more. A model from the list `best` goes first if any of them is usable. The
    three are for talking, and each comes from another family if the list names families."""
    able = sorted((model for model in models if model["list"] != "research" and not model.get("unfiltered")
                   and usable(found[model["id"]])), key=lambda model: -model["rank"])
    able = [model for model in able if "chat" in model.get("kinds", ("chat",))] or able
    if not able:
        return []
    picked = [next((model for model in able if model["list"] == "best"), able[0])]
    for model in able:
        if model is not picked[0] and model.get("family", model["id"]) not in [
                one.get("family", one["id"]) for one in picked]:
            picked.append(model)
    return [model["id"] for model in picked[:3]]


def first_of_each_kind(found: dict) -> dict[str, list[dict]]:
    """For each kind the candidates that fit and write faster than people read, at most one of a family. Those that are
    made for it come first, then the larger ones. An older report names no kinds, so it gives nothing."""
    kinds: dict[str, list[dict]] = {}
    ordered = [(name, one) for place in range(4) for one in found["candidates"]
               for name in one.get("kinds", ())[place:place + 1]]
    for kind, one in ordered:
        quick = one["forecast_tok_s"] is None or one["forecast_tok_s"] > READING_TOK_S
        if not one["fits"] or not quick or one.get("list") == "research" or one.get("unfiltered"):
            continue
        if one["family"] not in [other["family"] for other in kinds.setdefault(kind, [])]:
            kinds[kind].append(one)
    for one in found.get("companions", ()):
        if one["fits"]:
            kinds.setdefault(one["kind"], []).append(one)
    return kinds


def match(report: dict, models: list[dict], own: tuple[str, Shape] | None = None, kind: str = "F16",
          context: int = CONTEXT, chat_tokens: int = CHAT_TOKENS, include_research: bool = False,
          overrule: bool = False, always_a_number: bool = False, include_unfiltered: bool = False,
          companions: list[dict] | None = None, measured_only: bool = False,
          chosen_by_estimate: bool = False) -> Match:
    """`models` as from registry.models. `own` is a file of the person, by name and shape. A machine that no model ran
    on may get no speed at all. `always_a_number` and `chosen_by_estimate` repeat what older versions did, for the
    replay of their bundles."""
    from karoptimus.registry.models import shape
    if context < 256 or chat_tokens < 1:
        raise ValueError("a chat needs room for at least 256 tokens")
    if blocked := gate(report, overrule):
        return Match("blocked", [f"No AI is offered: {blocked}."])
    have = memory(report, measured_only)
    shown = [model for model in models if (include_research or model["list"] != "research")
             and (include_unfiltered or not model.get("unfiltered"))]
    found = {model["id"]: candidate(model["id"], shape(model), have, kind, context, chat_tokens,
                                    model.get("eyes", {}).get("size_bytes", 0) / 1e9)
             | {"sha256": model["sha256"]} | _of_the_list(model) for model in shown}
    silent = not (have.tells_speed or always_a_number)
    estimates = {name: one["forecast_tok_s"] for name, one in found.items()}
    chosen = choose(shown, found) if have.speed_known else []
    if silent:              # the estimate has done its work: it chose. It isn't told
        for one in found.values():
            one["forecast_tok_s"] = None
        if not chosen and not chosen_by_estimate:       # then what may be fast enough is offered, and tried
            chosen = choose(shown, found)
    for name, place in zip(chosen, ("best", "more", "more"), strict=False):
        found[name]["list"] = place
    for model in shown:
        if model["list"] == "research":
            found[model["id"]]["list"] = "research"
    others = sorted((model for model in shown if model["id"] not in chosen), key=lambda model: -model["rank"])
    rest = [found[model["id"]] for model in others]
    candidates = [*[found[name] for name in chosen], *rest]
    if own:
        candidates.insert(0, candidate(own[0], own[1], have, kind, context, chat_tokens) | {"list": "own"})
    basis = candidates[0]
    guess = basis["forecast_tok_s"] or estimates.get(basis["model"], 0)
    eta = min(1.0, max(0.01, guess / basis["limit_tok_s"])) if basis["limit_tok_s"] else 0.01
    answer = "yes" if chosen or (own and usable(basis)) else "no"
    if silent and own:
        basis["forecast_tok_s"] = None
    result = Match(answer, [], {
        "fast_memory_free_gb": round(have.free_gb, 2), "bandwidth_gb_s": round(have.machine.gb_s, 1),
        "eta": round(eta, 3), **({} if have.speed_known else {"speed_known": False, "free_known": have.free_known}),
        **({} if always_a_number else {"calibrated": have.calibrated}), "candidates": candidates,
        **({"companions": [companion(one, have) for one in sorted(
            companions, key=lambda one: (one["kind"], -one["rank"]))]} if companions else {})},
        round(sum(gb for _, gb in have.programs), 1), [{"name": name, "gb": gb} for name, gb in have.programs])
    result.lines = _words(result, have, own is not None)
    return result


def speed(found: dict) -> str:
    """The speed of one candidate in words, for every place that shows it."""
    if found["forecast_tok_s"] is None:
        return SPEED_LATER if found["fits"] else "Too large for the free memory"
    return f"about {found['forecast_tok_s']:.0f} tokens/s"


def _words(result: Match, have: Memory, own: bool) -> list[str]:
    candidates = result.match["candidates"]
    silent = any(found["forecast_tok_s"] is None for found in candidates)
    room = f"{'' if have.free_known else 'About '}{have.free_gb:.1f} GB free in the {have.where}"
    lines = [f"{room}. Its speed wasn't measured in this check, so nobody knows how fast an AI writes here"
             if not have.speed_known else f"{room}, read at {have.machine.gb_s:.0f} GB/s"
             + ("" if have.calibrated else ". No AI ran on this machine yet, so "
                + ("nobody knows its speed" if silent else "the forecast rests on usual values"))]
    if own:
        mine = candidates[0]
        needs = mine["weights_gb"] + mine["kv_gb"] + SPARE_GB
        lines.append(f"Yours: {mine['model']} needs {needs:.1f} GB and "
                     + (f"fits, {speed(mine)}" if mine["fits"] and not silent else
                        "fits. Its speed is measured on first run" if mine["fits"] else "doesn't fit"))
    chosen = [found for found in candidates if found.get("list") in ("best", "more")]
    for found in chosen:
        lines.append(f"{'Best' if found['list'] == 'best' else 'Also'}: {found['model']}, "
                     f"{found['weights_gb'] + found['kv_gb']:.1f} GB with its chat"
                     + (f". {speed(found)}" if silent else f", {speed(found)}"))
    if not chosen:
        lines.append(f"No, and why: {_why_not(candidates, have)}")
        if have.programs:
            named = ", ".join(f"{name} {gb:.1f} GB" for name, gb in have.programs[:3])
            lines.append(f"These programs hold memory: {named}. Closing them gives back up to "
                         f"{result.reclaimable_gb:.1f} GB.")
    return lines


def _why_not(candidates: list[dict], have: Memory) -> str:
    listed = [found for found in candidates if found.get("list") not in ("own", "research")]
    if any(found["fits"] and found["forecast_tok_s"] is None for found in listed):
        if not have.speed_known:
            return "what fits is large, so it may run slowly here."
        most = max(found["limit_tok_s"] for found in listed if found["fits"])
        return f"the memory allows {most:.0f} tokens/s at most for what fits, and people read {READING_TOK_S:.0f}."
    if any(found["fits"] for found in listed):
        quickest = max(found["forecast_tok_s"] for found in listed if found["fits"])
        return f"what fits would write only {quickest:.0f} tokens/s, and people read {READING_TOK_S:.0f}."
    if not listed:
        return "the list holds no model with an open licence."
    smallest = min(found["weights_gb"] + found["kv_gb"] + SPARE_GB for found in listed)
    return (f"the smallest model needs {smallest:.1f} GB with its chat and 1 GB to spare, and "
            f"{max(have.free_gb, 0):.1f} GB are free.")
