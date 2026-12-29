"""What people want an AI for, and what a report says about each of these wishes. Pure, and it judges nothing.

The page, the window, the command line and Karo all take their words from here, so none of them promises more than
another one. A speed is only told where it follows from something that was measured on this machine.
"""

from collections.abc import Callable
from dataclasses import dataclass

from karoptimus.engine import matcher

FREEDOM = ("Your hardware passed. Run 100% free, private AI right here—no monthly fees, no cloud limits, no data "
           "leaving your machine.")
UNFILTERED = "Unfiltered · Local-Only"
UNFILTERED_TOLD = "No cloud refusals — runs 100% offline on your own hardware"
UNFILTERED_CARE = ("Other people have taken the refusals out of these models. They answer nearly everything, also what "
                   "is wrong or harmful, so what you do with an answer is up to you.")
COMPANION = "Measured Fit · Companion Engine"


@dataclass(frozen=True)
class Kind:
    key: str
    title: str
    what: str
    accents: tuple[str, ...]
    unit: str                   # in which its speed is counted
    first: str = ""             # what tells the speed, if another program runs it


KINDS = (
    Kind("chat", "Chat", "Ask, write, translate", ("#2997ff",), "tok/s"),
    Kind("code", "Coding", "Writes and explains programs", ("#30d158",), "tok/s"),
    Kind("reasoning", "Reasoning", "Thinks first, for hard questions", ("#bf5af2",), "tok/s"),
    Kind("vision", "Vision", "Sees photos and documents", ("#5ac8fa",), "tok/s"),
    Kind("image", "Image creation", "Draws what you describe", ("#ff9f0a", "#ff375f"), "sec / image",
         "told by your first picture"),
    Kind("audio", "Voice and music", "Speaks, listens, composes", ("#ffd60a",), "× real-time",
         "told by your first recording"),
    Kind("video", "Video creation", "Makes short clips", ("#ff453a",), "sec / 5s clip",
         "told by your first clip"),
    Kind("embed", "Search your files", "Finds texts by their meaning", ("#64d2ff",), "docs/s",
         "told by your first folder"),
)
BY_KEY = {kind.key: kind for kind in KINDS}
BEST_FOR = {"chat": "Best for everyday questions and writing", "code": "Best for writing and fixing programs",
            "reasoning": "Best for hard questions, step by step", "vision": "Best for asking about your photos",
            "image": "Best for pictures from a description", "audio": "Best for turning speech into text",
            "video": "Best for short clips from a description", "embed": "Best for finding texts by their meaning"}
UNFILTERED_KEY = "unfiltered"


@dataclass(frozen=True)
class Offer:
    """One kind, with the models of this report that fit, the best first."""
    kind: Kind
    models: tuple[dict, ...]


def offers(found: dict | None) -> list[Offer]:
    """All eight kinds, also those for which nothing fits. Nothing at all if the report is older than the kinds."""
    if not found or not any("kinds" in one for one in found["candidates"]):
        return []
    first = matcher.first_of_each_kind(found)
    return [Offer(kind, tuple(first.get(kind.key, ()))) for kind in KINDS]


def quick(one: dict) -> bool:
    """It fits, and nobody waits for it. Where no speed is known yet, nobody says that it's slow."""
    return one["fits"] and (one.get("forecast_tok_s") is None or one["forecast_tok_s"] > matcher.READING_TOK_S)


def of_kind(found: dict, key: str) -> list[dict]:
    """Every model of one kind that fits, not only one of a family. The models without refusals stay apart."""
    if BY_KEY[key].first:
        return [one for one in found.get("companions", ()) if one["kind"] == key and one["fits"]]
    first = [one for offer in offers(found) if offer.kind.key == key for one in offer.models]
    return first + [one for one in found["candidates"] if key in one.get("kinds", ()) and quick(one)
                    and one not in first and not one.get("unfiltered") and one.get("list") != "research"]


def unfiltered(found: dict) -> list[dict]:
    return [one for one in found["candidates"] if one.get("unfiltered") and quick(one)]


def three(found: dict | None, able: Callable[[dict], bool] = lambda one: True) -> list[tuple[str, dict]]:
    """Three different wishes, each with the best model that fits: talking, thinking or programming, and making
    something. `able` says no to a model that nothing here can run. Another kind fills an empty place."""
    first = {offer.kind.key: [one for one in offer.models if able(one)] for offer in offers(found)}
    picked: list[tuple[str, dict]] = []

    def take(*keys: str) -> None:
        for key in keys:
            for one in first.get(key, ()):
                if one["model"] not in [other["model"] for _, other in picked]:
                    picked.append((key, one))
                    return
    take("chat")
    take("code", "reasoning")
    take("image", "video", "audio", "vision")
    for key in ("vision", "audio", "reasoning", "chat"):
        if len(picked) < 3:
            take(key)
    return picked[:3]


def passed(report: dict) -> bool:
    """May anybody be told that the hardware passed? Only if nothing failed and an AI is allowed on it."""
    return (report["run"]["exit_code"] not in (2, 3) and report["verdict"]["status"] in ("OK", "NOTE")
            and report["verdict"]["ai_setup"] == "allowed")


def name(one: dict) -> str:
    return one.get("name") or one["model"]


def pace(one: dict) -> str:
    """The speed in the unit of its kind, or how it becomes known. Never a number that nobody measured here, unless
    it's told as the one of its makers."""
    if "engine" not in one:
        if one["forecast_tok_s"] is None:
            return "Speed is measured on first run"
        return f"about {one['forecast_tok_s']:.0f} tok/s"
    kind = BY_KEY[one["kind"]]
    return f"{kind.unit}, {kind.first}"


def makers_pace(one: dict) -> str:
    if "maker_speed" not in one:
        return ""
    value, on = one["maker_speed"]["value"], one["maker_speed"]["on"]
    told = {"video": f"{value:g} seconds for a 5-second clip", "audio": f"{value:g} × real-time",
            "image": f"{value:g} seconds for an image", "embed": f"{value:g} documents a second"}[one["kind"]]
    return f"Its makers measured {told} on a {on}"


def needs_gb(one: dict) -> float:
    """What it takes of the fast memory, without the gigabyte that stays free for everybody else."""
    return one["needs_gb"] if "engine" in one else one["weights_gb"] + one["kv_gb"] + one.get("eyes_gb", 0)


def nothing(offer: Offer, found: dict) -> str:
    """Why a kind has no model here."""
    these = [one for one in found.get("companions", ()) if one["kind"] == offer.kind.key] or [
        one for one in found["candidates"] if offer.kind.key in one.get("kinds", ())]
    if these and all(one.get("needs_a_card") for one in these):
        return "This needs a graphics card."
    if any(one["fits"] for one in these):
        return "What fits would write slower than you read."
    if not these:
        return "Nothing on the list."
    return (f"The smallest needs {min(map(needs_gb, these)) + matcher.SPARE_GB:.1f} GB free, and "
            f"{found['fast_memory_free_gb']:.1f} GB were.")


def steps(entry: dict) -> list[str]:
    """How somebody gets a companion going, from its entry in models_catalog.yaml."""
    size = sum(file["size_bytes"] for file in entry["files"]) / 1e9
    many = len(entry["files"])
    return [f"Get {entry['engine']}. It's another program, free, and KarOptimus doesn't bring it along.",
            f"Download {'its file' if many == 1 else f'its {many} files'}, {size:.1f} GB in all, from Hugging Face.",
            "Start it."]


def lines(found: dict | None) -> list[str]:
    """The same for a terminal: one line for each kind."""
    told = []
    for offer in offers(found):
        if not offer.models:
            told.append(f"  {offer.kind.title:17} –  {nothing(offer, found)}")
            continue
        best, *others = offer.models
        more = f"; also {', '.join(name(one) for one in others[:2])}" if others else ""
        by = f", in {best['engine']} (karoptimus guide {best['model']})" if "engine" in best else ""
        told.append(f"  {offer.kind.title:17} {name(best)}, {needs_gb(best):.1f} GB, {pace(best)}{by}{more}")
    return told


def unfiltered_lines(found: dict) -> list[str]:
    free = unfiltered(found)
    if not free:
        return [f"{UNFILTERED}: none of them fits."]
    return [f"{UNFILTERED}: {UNFILTERED_TOLD}. {UNFILTERED_CARE}",
            *(f"  {name(one):35} {needs_gb(one):.1f} GB, {pace(one)}  {one['model']}" for one in free)]
