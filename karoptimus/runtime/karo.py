"""What Karo may know and say: the rows of one report, or of several, and no number that doesn't stand in them.

Everything comes from the database. What a person types is a question and never a source, so a wrong number in it is
corrected and not repeated. A sentence with a number that belongs to a unit or a part passes only if exactly this unit
was measured with this value, on the machine that the sentence is about.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from karoptimus.contracts.types import NOT_COMPARED
from karoptimus.runtime.cancel import CancellationToken
from karoptimus.runtime.store import FLEET, LOCAL, Row

COMPARE = "COMPARE"
PHONE_TOKENS, LEAST_RAM_GB, MOST_NODES = 350, 5.0, 40
RULE = ("If the user states a number that differs from the bound report, politely correct them with the exact measured "
        "value. Never call an UNAVAILABLE sensor healthy.")
USUAL = " usual"        # behind a unit: a limit or a usual range, which nobody measured

# ---- Numbers that belong to something ----

_A_SECOND = r"(?:/s|ps\b|\sper\ssec| प्रति सेकंड)"
# The first that fits counts, so the longer ones stand before the shorter ones.
_UNITS = (("F", r"(?:[°º]|degrees?)?\s?(?:F\b|Fahrenheit)"), ("C", r"[°º]\s?C\b|℃|[°º]|C\b|degrees?\b|Celsius|डिग्री"),
          ("Gbit/s", r"(?-i:Gb)(?:ps|/s|it)|gigabits?"),
          ("GB/s", rf"(?:GB|gigabytes?|गीगाबाइट){_A_SECOND}"), ("MB/s", rf"(?:MB|megabytes?|मेगाबाइट){_A_SECOND}"),
          ("TiB", r"TiB\b|tebibytes?"), ("GiB", r"GiB\b|gibibytes?"), ("MiB", r"MiB\b|mebibytes?"),
          ("TB", r"TB\b|terabytes?|टेराबाइट"), ("GB", r"GB\b|gigabytes?|गीगाबाइट"), ("MB", r"MB\b|megabytes?|मेगाबाइट"),
          ("%", r"%|percent\b|प्रतिशत"), ("MHz", r"MHz\b|megahertz|मेगाहर्ट्ज़"), ("GHz", r"GHz\b|gigahertz|गीगाहर्ट्ज़"),
          ("Wh", r"Wh\b|watt[\s-]?hours?"), ("kW", r"kW\b|kilowatts?"), ("W", r"W\b|watts?\b|वॉट|वाट"),
          ("tok/s", r"tok/s|t/s|tokens?\b|टोकन"), ("ms", r"ms\b|milliseconds?|मिलीसेकंड"), ("RPM", r"RPM\b"),
          ("count", r"(?:nodes?|times|lanes?|fans?|cores?|threads?|errors?|years?|volts?)\b|बार|x\b"))
_SAME = {"TB": ("GB", 1000), "MB": ("GB", 0.001), "MB/s": ("GB/s", 0.001), "GHz": ("MHz", 1000), "°C": ("C", 1),
         "TiB": ("GB", 1099.511627776), "GiB": ("GB", 1.073741824), "MiB": ("GB", 0.001048576), "kW": ("W", 1000),
         "F": ("C", 5 / 9), "rpm": ("RPM", 1),
         "ratio": ("%", 100), "pct": ("%", 1), "state": ("count", 1)}
_NUMBER = re.compile(r"(?<![\w.])(?<![A-Za-z]-)\d+(?:,\d{3})*(?:\.\d+)?")
_UNIT = re.compile(r"[\s*_`-]{0,4}(?:" + "|".join(f"({pattern})" for _, pattern in _UNITS) + ")", re.IGNORECASE)
_RANGE = re.compile(r"\s?(?:-|–|to|and|से)\s?(\d+(?:\.\d+)?)", re.IGNORECASE)
_PART = r"(?:CPUs?|GPUs?|limit|peak|temp(?:erature)?|speed)"
_BEFORE = re.compile(rf"(?:\b{_PART}\b\W{{0,3}}(?:(?:of|is|was|at|to)\s)?|\b(?:Gen|Xid)\s?|"
                     r"\b(?:reached|hits?|touched|moment (?:of|was)|(?:peaked|got|climbed|rose|went)(?: up)? "
                     r"(?:at|to))\s(?:(?:about|around|almost|nearly)\s)?\W{0,2})$", re.IGNORECASE)
_AFTER = re.compile(rf"\s?{_PART}\b", re.IGNORECASE)
_LIST = re.compile(r"(?m)^\s*\d+[.)]\s")
_CLAUSE = re.compile(r"[;:!?।()\n—]|,\s|\.\s|\b(?:but|while|whereas|and|जबकि|लेकिन)\b", re.IGNORECASE)
_LIMIT = re.compile(r"\b(limit|usual|normal|range|rated|typical|expected|forecast|max(imum)?|below|under|up to|above|"
                    r"needs?|aam|seema)|सीमा|सामान्य|आम", re.IGNORECASE)
_REACHED = re.compile(r"\b(reach(ed|es)?|hits?|peaked|climbed|rose|touched|got (up )?to|went (up )?to|pahunch\w*)\b|"
                      r"पहुँच|पहुंच", re.IGNORECASE)
_NOT_QUITE = re.compile(r"\b(not|never|without|below|under|short of|close to|near|nearly|almost|nahi)\b|n['’]t\b|नहीं",
                        re.IGNORECASE)
_WELL = re.compile(r"\b(healthy|fine|normal|perfect|good|safe|cool|ok(ay)?|theek|thik)\b|ठीक|स्वस्थ|सामान्य",
                   re.IGNORECASE)
_NO = re.compile(r"\b(not|never|no|cannot|can't|unavailable|unknown|nahi)\b|n['’]t\b|नहीं", re.IGNORECASE)


ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen").split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORTH = {word: at for at, word in enumerate(ONES)} | {word: 10 * at for at, word in enumerate(TENS, 2)}
_SPELLED = re.compile(r"\b({0})(?:(?:[\s-]|\sand\s)({0}))*\b".format("|".join([*_WORTH, "hundred", "thousand"])),
                      re.IGNORECASE)


def value_of(text: str) -> float:
    return float(text.replace(",", ""))


def _in_digits(text: str) -> str:
    """"A hundred and five degrees" -> "a 105 degrees". Only in front of a unit that somebody measures, so "two steps"
    and "one core" stay words."""
    def digits(found: re.Match) -> str:
        if _unit_at(text, found.end()) in (None, "count"):
            return found[0]
        whole = part = 0
        for word in re.findall(r"[a-z]+", found[0].lower()):
            if word == "thousand":
                whole, part = whole + (part or 1) * 1000, 0
            elif word == "hundred":
                part = (part or 1) * 100
            else:
                part += _WORTH.get(word, 0)
        return str(whole + part)
    return _SPELLED.sub(digits, text)


def _plain(unit: str, value: float) -> tuple[str, float]:
    same, times = _SAME.get(unit, (unit, 1))
    return same, (value - 32 * (unit == "F")) * times


def _unit_at(text: str, at: int) -> str | None:
    found = _UNIT.match(text, at)
    return _UNITS[found.lastindex - 1][0] if found else None


def bound_numbers(text: str) -> list[tuple[float, str, int, int]]:
    """Value, unit, place and decimals of each number that belongs to a unit or a part, and of each decimal number.
    The unit is "" if none stands there. The numbers of a list and "two steps" belong to nothing."""
    text, found = _LIST.sub(lambda one: " " * len(one[0]), text), []
    for one in _NUMBER.finditer(text):
        unit = _unit_at(text, one.end())
        if unit is None and (more := _RANGE.match(text, one.end())):
            unit = _unit_at(text, more.end())
        if unit is None and not ("." in one[0] or _BEFORE.search(text[:one.start()]) or _AFTER.match(text, one.end())):
            continue
        found.append((value_of(one[0]), unit or "", one.start(), len(one[0].partition(".")[2])))
    return found


def numbers_in(text: str, usual: bool = False) -> dict[str, set[float]]:
    """Every number of a text that is true, by its unit. Those without a unit stand under ""."""
    known: dict[str, set[float]] = {"": {value_of(one[0]) for one in _NUMBER.finditer(text)}}
    for value, unit, _, _ in bound_numbers(text):
        same, value = _plain(unit, value)
        known.setdefault(same + USUAL * (usual and bool(same)), set()).add(value)
    return known


def merged(*known: dict[str, set[float]]) -> dict[str, set[float]]:
    return {unit: set().union(*(one.get(unit, set()) for one in known)) for one in known for unit in one}


# ---- What was bound ----

@dataclass(frozen=True)
class Part:
    """One machine or one fleet, with the words that people call it by. A machine of a fleet has no text of its own."""
    label: str
    called: re.Pattern
    context: str
    allowed: dict[str, set[float]]


@dataclass(frozen=True)
class BoundContext:
    scope: str
    run_ids: tuple[str, ...]
    fact_pill: str                      # shown at once, before any model has read a word
    summary: str                        # the whole answer where no model has room
    parts: tuple[Part, ...]
    healthy: bool = False               # something was measured, nothing failed, and each note is the harmless one
    unavailable: tuple[str, ...] = ()   # words for what no sensor told
    ram_gb: float | None = None

    @property
    def context(self) -> str:
        return "\n\n".join(part.context for part in self.parts if part.context)

    @property
    def allowed_numbers(self) -> dict[str, set[float]]:
        return merged(*(part.allowed for part in self.parts))


class Rows(Protocol):
    def runs(self, scope: str, fleet_id: str | None = None, rack_id: str | None = None,
             node_id: str | None = None) -> list[Row]: ...
    def numbers(self, run_id: str) -> list[dict]: ...
    def fleets(self) -> list[str]: ...


_MINE = re.compile(r"\b(this|my|mera|meri|local) (\w+ )?(laptop|phone|tablet|pc|computer|machine|desktop|device|one)\b|"
                   r"\blocal\b", re.IGNORECASE)
_THEIRS = re.compile(r"\b(fleet|servers?|racks?|nodes?|cluster)\b", re.IGNORECASE)
_AGAINST = re.compile(r"\b(compare[ds]?|comparison|versus|vs|than|difference|faster|slower|better|worse)\b",
                      re.IGNORECASE)


def _latest(rows: list[Row]) -> list[Row]:
    """The newest run of each node. The newest come first."""
    return list({row.node_id: row for row in reversed(rows)}.values())[::-1]


def _called(*words: str) -> re.Pattern:
    return re.compile("|".join(rf"(?<![\w-]){re.escape(word)}(?![\w-])" for word in words), re.IGNORECASE)


def classify(store: Rows, question: str, active: str = LOCAL) -> tuple[str, str]:
    """The kind of scope and the place in the fleet, "fleet/rack/node". `active` is what the window shows."""
    place = "" if active in (LOCAL, FLEET) else active
    if not (fleets := store.fleets()):
        return LOCAL, ""
    place = place or fleets[0]
    known = {word.lower(): "/".join((row.fleet_id or "", row.rack_id or "", *([row.node_id] if whole else [])))
             for whole in (False, True) for row in _latest(store.runs(FLEET))
             for word in ((row.node_id, row.hostname) if whole else (row.rack_id or "",)) if word}
    found = {known[word] for word in known if _called(word).search(question)}
    named = found.pop() if len(found) == 1 else fleets[0] if found else None        # two of them: the whole fleet
    mine, theirs = bool(_MINE.search(question)), bool(named or _THEIRS.search(question))
    if mine and theirs or (_AGAINST.search(question) and theirs and active == LOCAL):
        return COMPARE, named or place
    if theirs or (active != LOCAL and not mine):
        return FLEET, named or place
    return LOCAL, ""


def _shown(one: dict) -> str:
    if one["value"] is None:
        note = json.loads(one["note_json"] or "{}")
        word = "not compared yet" if note.get("technical_reason", "").startswith(NOT_COMPARED) else "UNAVAILABLE"
        return f"{one['name']}: {word}. {note.get('user_summary', '')}".strip()
    if one["unit"] == "bool":
        return f"{one['name']}: {one['verdict']}"
    unit = {"C": " °C", "°C": " °C", "%": "%", "pct": "%", "ratio": "", "count": ""}.get(one["unit"], f" {one['unit']}")
    return f"{one['name']}: {one['value']:g}{unit} ({one['verdict']})"


def _measured(rows: list[dict]) -> dict[str, set[float]]:
    known: dict[str, set[float]] = {"": set()}
    for one in rows:
        if one["value"] is not None:
            unit, value = _plain(one["unit"], one["value"])
            known.setdefault(unit, set()).add(value)
            known[""].add(one["value"])
    return known


def _cut(lines: list[str], most: int, count: Callable[[str], int]) -> str:
    lines = list(lines)
    while len(lines) > 1 and count("\n".join(lines)) > most:
        lines.pop()
    return "\n".join(lines)


def _bind_mine(store: Rows, question: str, most: int, count: Callable[[str], int]) -> BoundContext | None:
    if not (rows := store.runs(LOCAL)[:1]):
        return None
    row, found = rows[0], store.numbers(rows[0].run_id)
    told = json.loads(row.summary_json)
    karo = told.get("karo", {})
    device, headline = karo.get("device", "device"), karo.get("headline") or f"This check says {row.verdict}."
    blocked = [one for one in found if one["value"] is None]
    order = {"FAIL": 0, "UNAVAILABLE": 1, "NOTE": 2, "PASS": 3}
    facts, usual = karo.get("facts", []), karo.get("usual", [])
    lines = [headline, *facts, *usual, *map(_shown, sorted(found, key=lambda one: order[one["verdict"]]))]
    whole = karo.get("packet") if most > PHONE_TOKENS else None
    text = whole + "".join(f"\n{_shown(one)}" for one in blocked) if whole else _cut(lines, most - 12, count)
    seen = merged(_measured(found), {name: set(values) for name, values in karo.get("numbers", {}).items()})
    words = set(re.findall(r"[a-z]{4,}", question.lower())) - {"what", "this", "that", "with", "your", "have", "does"}
    asked = [line for line in [*usual, *map(_shown, found)] if words & set(re.findall(r"[a-z]{4,}", line.lower()))]
    summary = " ".join([headline, *(asked[:3] or facts[:2])])
    called = rf"\b(your|this|my|local) (\w+ )?({re.escape(device)}|machine|one)\b|\blocal\b"
    part = Part("LOCAL_MACHINE", re.compile(called, re.IGNORECASE), f"[SCOPE: LOCAL_MACHINE]\n{text}", seen)
    heat = ("temperature", "thermal", "heat", "cooling", "तापमान") if any(
        one["subsystem"] == "cooling" for one in blocked) else ()
    return BoundContext(LOCAL, (row.run_id,), headline, summary, (part,), bool(told.get("is_healthy")),
                        tuple({one["name"].lower() for one in blocked} | set(heat)), karo.get("ram_gb"))


def _bind_theirs(store: Rows, place: str, most: int, count: Callable[[str], int]) -> BoundContext | None:
    fleet, rack, node = (*place.split("/"), "", "")[:3]
    rows = _latest(store.runs(FLEET, fleet, rack or None, node or None))
    if not rows:
        return None
    found = {row.node_id: store.numbers(row.run_id) for row in rows[:MOST_NODES if len(rows) > 1 else 1]}
    odd = {node_id: [one for one in told if one["verdict"] in ("FAIL", "NOTE")] for node_id, told in found.items()}
    worse = [row for row in rows if row.verdict != "PASS"]      # also one that nobody reached
    label = "/".join(filter(None, (fleet, rack))) if not node else rows[0].hostname
    pill = (f"{label}: {rows[0].verdict}" if len(rows) == 1 else
            f"{label}: {len(rows)} nodes, {len(worse)} with something to look at")
    lines = [pill, *(f"{row.hostname} ({row.rack_id}): {row.verdict}. "
                     + "; ".join(map(_shown, odd.get(row.node_id, [])[:4])) for row in worse if len(rows) > 1)]
    lines += [f"{row.hostname}: " + "; ".join(_shown(one) for one in found[row.node_id][:12])
              for row in rows if row.node_id in found and (len(rows) == 1 or row not in worse)]
    known = merged(*map(_measured, found.values()), numbers_in(pill))
    known["count"] = known.get("count", set()) | {float(len(rows)), float(len(worse))}
    blocked = {one["name"].lower() for told in found.values() for one in told if one["value"] is None}
    return BoundContext(FLEET, tuple(row.run_id for row in rows), pill, " ".join(lines[:4]), (
        Part(label, _called(fleet, "fleet", "server", "servers", "node", "nodes"),
             f"[SCOPE: FLEET {label}]\n{_cut(lines, most - 12, count)}", known),
        *(Part(row.hostname, _called(row.hostname, row.node_id), "", _measured(found[row.node_id]))
          for row in rows if row.node_id in found)),
        not worse, tuple(blocked))


def bind_facts(store: Rows, question: str, active_scope: str = LOCAL, most_tokens: int = PHONE_TOKENS,
               count: Callable[[str], int] = lambda text: len(text.encode()) // 2) -> BoundContext:
    """Reads the database and nothing else, so it's done before anybody notices."""
    kind, place = classify(store, question, active_scope)
    half = most_tokens // 2 if kind == COMPARE else most_tokens
    mine = _bind_mine(store, question, half, count) if kind != FLEET else None
    theirs = _bind_theirs(store, place, half, count) if kind != LOCAL else None
    if mine and theirs:
        return replace(mine, scope=COMPARE, run_ids=mine.run_ids + theirs.run_ids, parts=mine.parts + theirs.parts,
                       fact_pill=f"{mine.fact_pill} {theirs.fact_pill}", summary=f"{mine.summary} {theirs.summary}",
                       healthy=mine.healthy and theirs.healthy, unavailable=mine.unavailable + theirs.unavailable)
    if found := mine or theirs:
        return found
    raise LookupError("There's no report for this yet. Run a check first.")


# ---- What may be said ----

def _stands(value: float, unit: str, places: int, clause: str, sentence: str, allowed: dict[str, set[float]]) -> bool:
    same, exact = _plain(unit, value)
    near = 0.5 * 10 ** -places * _SAME.get(unit, (unit, 1))[1] + 1e-9     # both ways: people round 494.5 to 495

    def among(name: str) -> bool:
        return any(abs(other - exact) <= near for other in allowed.get(name, ()))
    if among(same) or (same in ("count", "") and any(among(name) for name in ("", "count"))):
        return True
    if not among(same + USUAL):         # without a unit any measured value will do
        return not unit and any(among(name) for name in allowed if not name.endswith(USUAL))
    if _REACHED.search(clause):
        return bool(_LIMIT.search(clause) and _NOT_QUITE.search(clause))
    return bool(_LIMIT.search(sentence))


def verify_numbers(sentence: str, bound: BoundContext) -> list[float]:
    """The numbers of a sentence that nobody measured so. An empty list: it may be said."""
    sentence = _in_digits(sentence)
    strange, ends = [], [0, *(one.end() for one in _CLAUSE.finditer(sentence)), len(sentence)]
    about = bound.parts
    for begin, end in zip(ends, ends[1:], strict=False):
        clause = sentence[begin:end]
        named = [part for part in bound.parts if part.called.search(clause)]
        about = [part for part in named if not part.context] or named or about      # rather the node than its fleet
        allowed = merged(*(part.allowed for part in about))
        for value, unit, at, places in bound_numbers(sentence):
            if begin <= at < end and not _stands(value, unit, places, clause, sentence, allowed):
                strange.append(value)
    return strange


def praises_the_unknown(sentence: str, bound: BoundContext) -> bool:
    """Does it call something healthy that no sensor told?"""
    return any(word in sentence.lower() for word in bound.unavailable) and bool(_WELL.search(sentence)) \
        and not _NO.search(sentence)


class Speaker(Protocol):
    def speak(self, bound: BoundContext, question: str, say: Callable[[str], None]) -> object: ...


def stream_answer(bound: BoundContext, question: str, router: Speaker, cancel_token: CancellationToken,
                  say: Callable[[str], None]) -> object | None:
    """None: there's no room for a model here, and the facts themselves were the answer. The model gets the report in
    front of the question, always the same bytes for the same run, so it reads them only once."""
    cancel_token.check()
    if bound.ram_gb is not None and bound.ram_gb < LEAST_RAM_GB:
        say(bound.summary)
        return None
    return router.speak(bound, question, say)
