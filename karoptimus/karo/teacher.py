"""Karo's lessons: five things that people want to know, made by plain rules from their own report.

No language model takes part. So a lesson is there at once, also before any download, it holds no number that isn't in
the report, and nothing leaves the machine. A tone changes how a lesson begins and ends, never what it says.
"""

from dataclasses import dataclass

from karoptimus.engine import kinds, matcher, overview, reference
from karoptimus.karo import diagrams, persona
from karoptimus.registry.load import human_name

LESSONS = {"map": "Draw my map", "analogy": "Explain simply", "why": "Why did this happen?",
           "apps": "What if I close apps?", "quiz": "2-min quiz"}
ALSO = {"draw my system map": "map", "explain with an analogy": "analogy", "2-minute pc quiz": "quiz"}  # older words
MOST_CARDS = 3


@dataclass(frozen=True)
class Card:
    """Three steps for one finding: what was seen, what it does to you, what to do."""
    title: str
    status: str
    cause: str
    effect: str
    fix: str


@dataclass(frozen=True)
class Question:
    text: str
    answers: tuple[str, ...]
    right: int
    because: str        # told after any answer, with the numbers of the report


@dataclass(frozen=True)
class Lesson:
    key: str
    title: str
    text: str
    stations: tuple[diagrams.Station, ...] = ()
    cards: tuple[Card, ...] = ()
    questions: tuple[Question, ...] = ()


def which(question: str) -> str | None:
    """The lesson that somebody asks for with the words of its button."""
    asked = question.strip().rstrip("?!. ").lower()
    return next((key for key, label in LESSONS.items() if asked == label.rstrip("?").lower()), ALSO.get(asked))


def teach(key: str, report: dict, telemetry: list[dict], help_codes: dict, tone: str = persona.DEFAULT,
          found: dict | None = None) -> Lesson:
    """`found`: a newer answer to "which AI fits" than the one inside the report, if there is one."""
    if key not in LESSONS:
        raise ValueError(f"unknown lesson: {key}. There are {', '.join(LESSONS)}")
    voice, whole = persona.tone(tone), report if found is None else report | {"match": found}
    lesson = {"map": _map, "analogy": _analogy, "why": _why, "apps": _apps, "quiz": _quiz}[key](
        whole, telemetry, help_codes)
    ends = "" if lesson.cards or lesson.questions else voice.ends       # those stand below the text
    told = "\n\n".join(part for part in (voice.opens, lesson.text, ends) if part)
    return Lesson(key, LESSONS[key], told, lesson.stations, lesson.cards, lesson.questions)


def _values(report: dict, test_id: str) -> dict:
    return {metric["name"]: metric["value"] for test in report["tests"] if test["id"] == test_id
            for metric in test["metrics"]}


# ---- The map ----

_ROLES = {
    "power": "Everything begins at the plug", "cpu": "The processor reads your question and hands out the work",
    "ram": "The system memory is where a model waits", "pcie": "The link carries the model over to the graphics card",
    "gpu0": "The graphics card reads the whole model again for each word",
    "ai": "At the end stands the AI and writes"}


def _map(report: dict, telemetry: list[dict], _: dict) -> Lesson:
    stations = diagrams.stations(report, telemetry)
    lines = [f"{_ROLES[one.key]}{': ' if one.lines else ''}{', '.join(one.lines)}. "
             + {"OK": "No fault was found there.", "NOT_CHECKED": "It wasn't tested in this run."}.get(
                 one.status, f"{one.said[0].upper()}{one.said[1:]}.")
             + (f" That's from: {one.why}." if one.why else "") for one in stations]
    return Lesson("map", "", "\n".join(f"{number}. {line}" for number, line in enumerate(lines, 1)), stations)


# ---- The picture from everyday life ----

def _analogy(report: dict, telemetry: list[dict], _: dict) -> Lesson:
    card, speed, ram = (_values(report, name) for name in ("VRAM-01", "VRAM-04", "RAM-05"))
    machine, peaks = reference.of_report(report), reference.peaks_c(telemetry)
    parts = ["Think of a small restaurant kitchen. The AI model is a huge cookbook, and for each word of an answer the "
             "cook has to leaf through all of it."]
    gpus = report["machine"]["gpus"]
    if gpus and "free_gb" in card:
        parts.append(f"The worktop next to the stove is the memory of your graphics card. It has room for "
                     f"{gpus[0]['vram_gb']:g} GB, and {card['free_gb']:g} GB of it were free. Only a cookbook that "
                     "fits onto the worktop is quick to read.")
    elif "free_gb" in ram:
        parts.append(f"The worktop is your system memory. {ram['free_gb']:g} GB of it were free, and the cookbook has "
                     "to fit there.")
    if "measured_gb_s" in speed:
        parts.append(f"The cook leafs through {speed['measured_gb_s']:g} GB each second. That sets how fast the words "
                     "come, much more than how clever the cook is.")
    best = next((one for one in (report.get("match") or {}).get("candidates", []) if one.get("list") == "best"), None)
    if best and best["forecast_tok_s"] is not None and report["verdict"]["ai_setup"] == "allowed":
        parts.append(f"With the cookbook {kinds.name(best)}, which takes {best['weights_gb']:.1f} GB, that makes about "
                     f"{best['forecast_tok_s']:.0f} small pieces of words a second. People read about "
                     f"{matcher.READING_TOK_S:.0f}.")
    device = next((device for device in ("cpu", "gpu0") if device in peaks), None)
    if device:
        limit = reference.limit_c(machine, device)
        near = limit is not None and peaks[device] >= limit - 3
        parts.append(f"And a busy kitchen gets warm: your {'processor' if device == 'cpu' else 'graphics card'} "
                     f"reached {peaks[device]:.0f} °C" + (f", and its limit is {limit:.0f} °C" if limit else "") + (
                         ". At its limit it opens a window and works a bit slower for a moment. That's how it protects "
                         "itself." if near else ". There was still room to its limit." if limit else "."))
    return Lesson("analogy", "", "\n\n".join(parts))


# ---- Cause, effect, fix ----

def _why(report: dict, telemetry: list[dict], help_codes: dict) -> Lesson:
    found = [test for status in ("FAIL", "NOTE") for test in report["tests"] if test["status"] == status]
    if not found:
        return _why_well(report)
    machine, calm = reference.of_report(report), reference.banner(report)[1]
    cards = []
    for test in found[:MOST_CARDS]:
        entry = help_codes.get(test["code"], {"means": "The report has no words for this one.", "next": [
            "Run the same check once more"]})
        usual = reference.of_test(machine, test)
        seen = "; ".join(reference.value(metric) + (f" ({usual[metric['name']]})" if metric["name"] in usual else "")
                         for metric in test["metrics"][:2]) or "The test saw it, without a number."
        effect, fix = entry["means"], entry["next"][0]
        if calm and test["id"] == "COOL-03":
            seen = "; ".join(f"{name}: {value}" for name, value, _ in reference.highlights(report, telemetry)
                             if name.startswith(("Processor", "Graphics card,"))) or seen
            effect = calm
            fix = f"Nothing has to be fixed. If you like: {fix.removeprefix('For a NOTE: ')}"
        fix = fix.removeprefix(f"For a {test['status']}: ")
        fix = fix[:1].upper() + fix[1:]
        cards.append(Card(human_name(test["id"]), test["status"], seen, effect, fix.rstrip(".") + "."))
    many = len(found)
    text = ("One check has something to say. Here is why, what it does, and what to do." if many == 1 else
            f"{many} checks have something to say. Here is why, what it does, and what to do.")
    if many > MOST_CARDS:
        text += f" These are the first {MOST_CARDS}, the worst ones."
    return Lesson("why", "", text, cards=tuple(cards))


def _why_well(report: dict) -> Lesson:
    judged = [test for test in report["tests"] if test["status"] == "OK"]
    if not judged:
        return Lesson("why", "", "This run reached no verdict, so there is nothing to explain. Run a check first.")
    caught = report["detector_proof"]["verified"]
    return Lesson("why", "", "No check has a note, and none failed. This is why the report says so.", cards=(Card(
        "Why it scored well", "OK",
        f"{len(judged)} checks compared what your parts did with what they should do, and each one was inside its "
        "marks.", "Before the first check, four faults were planted on purpose and all four were caught. So the "
        "detector was awake." if caught else "The proof with the planted faults isn't complete, so be careful with "
        "this result.",
        "Nothing to do. Check again after a change of hardware, a new driver or a fall."),))


# ---- What closing programs would give back ----

@dataclass(frozen=True)
class Room:
    """What is free, what programs hold, and which models would fit if they were closed."""
    where: str
    free_gb: float
    programs: tuple[tuple[str, float], ...]
    more: tuple[str, ...]

    @property
    def back_gb(self) -> float:
        return round(sum(gb for _, gb in self.programs), 1)


def room(report: dict) -> Room | None:
    """None: the report measured no free memory."""
    try:
        have = matcher.memory(report)
    except matcher.CannotMatch:
        return None
    then = have.free_gb + sum(gb for _, gb in have.programs)
    found = report.get("match") or {"candidates": []}
    more = [kinds.name(one) for one in [*found["candidates"], *found.get("companions", ())]
            if not one["fits"] and not one.get("needs_a_card") and not one.get("unfiltered")
            and one.get("list") != "research" and kinds.needs_gb(one) + matcher.SPARE_GB <= then
            and kinds.quick(one | {"fits": True})]
    return Room(have.where, have.free_gb, have.programs, tuple(more))


def _apps(report: dict, _: list[dict], __: dict) -> Lesson:
    now = room(report)
    if now is None:
        return Lesson("apps", "", "This report didn't measure the free memory. The Quick Health Check does.")
    test = "VRAM-01" if now.where == "graphics card" else "RAM-05"
    lines = [f"{now.free_gb:g} GB were free in the {now.where}. That's from: {human_name(test)}."]
    if not now.programs:
        lines.append("The report names no program that holds a large part of it, so closing apps wouldn't bring much.")
        return Lesson("apps", "", "\n\n".join(lines))
    lines.append("These programs held memory:\n" + "\n".join(f"•  {name}: {gb:g} GB" for name, gb in now.programs))
    lines.append(f"Closing all of them gives back up to {now.back_gb:g} GB, so about "
                 f"{now.free_gb + now.back_gb:.1f} GB would be free.")
    if now.more:
        lines.append(f"Then these would fit too: {', '.join(now.more[:4])}.")
    elif not (report.get("match") or {}).get("candidates"):
        lines.append("This report holds no list of models, so it can't say which ones would fit then.")
    else:
        lines.append("No larger model of the list would fit because of that. You don't need to close anything for the "
                     "ones that fit already.")
    lines.append("Save your work before you close anything, and leave alone what you don't know.")
    return Lesson("apps", "", "\n\n".join(lines))


# ---- The quiz ----

def _mixed(place: int, right: str, *wrong: str) -> tuple[tuple[str, ...], int]:
    """The right answer stands somewhere else each time, but always at the same place for the same report."""
    at = (place + len(right)) % (len(wrong) + 1)
    return (*wrong[:at], right, *wrong[at:]), at


def _quiz(report: dict, telemetry: list[dict], _: dict) -> Lesson:
    peaks = reference.peaks_c(telemetry)
    questions: list[Question] = []

    def ask(text: str, because: str, right: str, *wrong: str) -> None:
        answers, at = _mixed(len(questions), right, *wrong)
        questions.append(Question(text, answers, at, because))
    if "cpu" in peaks:
        peak = peaks["cpu"]
        usual = next((usual for name, _, usual in reference.highlights(report, telemetry)
                      if name.startswith("Processor")), "")
        ask("How warm did your processor get in this check?", f"The hottest moment was {peak:.0f} °C. {usual}".strip(),
            f"{peak:.0f} °C", f"{peak - 35:.0f} °C", f"{peak + 40:.0f} °C")
    now = room(report)
    if now:
        ask(f"How much memory was free for an AI in the {now.where}?",
            f"{now.free_gb:g} GB were free. A model and its chat have to fit in there, with 1 GB to spare.",
            f"{now.free_gb:.1f} GB", f"{now.free_gb / 3:.1f} GB", f"{now.free_gb * 2.5:.1f} GB")
        ask("What sets how fast a local AI writes?",
            f"For each piece of a word the whole model is read once, and your {now.where} was read at "
            f"{matcher.memory(report).machine.gb_s:.0f} GB/s.",
            "How fast its memory is read", "The speed of your internet", "The size of the drive")
    if overview.only_the_usual_heat(report):
        ask("Your report has one note about heat. What does it mean?", reference.banner(report)[1],
            "A chip protected itself, as it should", "A chip is broken", "A program is spying on you")
    counts = {status: sum(test["status"] == status for test in report["tests"]) for status in ("OK", "NOTE", "FAIL")}
    judged = sum(counts.values())
    if judged and len(questions) < 3:
        ask("How many of your checks failed?",
            f"{counts['FAIL']} of {judged} checks failed, {counts['NOTE']} had a note and {counts['OK']} were OK.",
            f"{counts['FAIL']} of {judged}", f"{counts['FAIL'] + 2} of {judged + 2}", "Nobody can know that")
    if len(questions) < 3:
        ask("Why are faults planted before each check?",
            "A detector that has caught four planted faults is awake. Without that, an OK would mean nothing.",
            "To prove that the detector is awake", "To make the machine faster", "To test your patience")
    if len(questions) < 3:
        ask("Who gets to see this report?", "It stays on this machine. Only you can share it, by hand.",
            "Only you, until you share it", "Everybody", "The maker of your computer")
    if len(questions) > 3:      # the note is the one that worries people, so it stays
        questions = [questions[0], questions[1], questions[-1]]
        questions = [Question(one.text, *_turned(one, place), one.because) for place, one in enumerate(questions)]
    return Lesson("quiz", "", "Three questions about your own machine. All answers stand in your report.",
                  questions=tuple(questions[:3]))


def _turned(one: Question, place: int) -> tuple[tuple[str, ...], int]:
    wrong = [answer for number, answer in enumerate(one.answers) if number != one.right]
    return _mixed(place, one.answers[one.right], *wrong)


# ---- For a terminal ----

def text(lesson: Lesson, answers: bool = True) -> str:
    parts = [lesson.title, ""]
    if lesson.stations:
        parts += [diagrams.text(lesson.stations), ""]
    parts.append(lesson.text)
    for card in lesson.cards:
        parts += ["", f"{diagrams.SIGNS[card.status]} {card.title}", f"  Cause   {card.cause}", "    ↓",
                  f"  Effect  {card.effect}", "    ↓", f"  Fix     {card.fix}"]
    for number, question in enumerate(lesson.questions, 1):
        parts += ["", f"{number}. {question.text}",
                  *(f"   {letter}) {answer}" for letter, answer in zip("abc", question.answers, strict=False))]
        if answers:
            parts.append(f"   Answer: {'abc'[question.right]}. {question.because}")
    return "\n".join(parts)
