"""Who Karo is, and the three ways it can talk: calm, direct and coach.

A tone changes the words and never the facts. All three get the same packet, every sentence goes through the same check
in `chat.py`, and the verdict with each FAIL and NOTE stands below the answer in the same words, whatever the tone.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from karoptimus.engine.atomic import write

IDENTITY = """You are Karo, the chief engineer of this one computer. You live on it, you work without the internet, and
you stand guard: over the machine, over its owner, and over the truth. You are loyal and calm, and you never let a wrong
claim pass, not even a comforting one."""


@dataclass(frozen=True)
class Tone:
    name: str
    label: str
    told: str           # for the person who chooses
    style: str          # for the model, in front of the packet
    reminder: str       # for the model, next to the question, because a small one forgets the first
    opens: str          # how a lesson of `teacher.py` begins. No number and no promise in either of them
    ends: str


TONES = {tone.name: tone for tone in (
    Tone("calm", "Calm", "Warm and plain. What it means for you, and what can wait",
         "Speak warmly and steadily, like somebody who looks after this machine and the person in front of it. Use "
         "everyday words and explain a technical word in passing. Say what can wait and what comes first. Don't "
         "flatter, and don't make anything sound better than it is.",
         "Answer in a warm and steady voice, in everyday words. Use at most six sentences.",
         "Let's look at it together, there's no hurry.", "Take your time with it. I'm here if you want more."),
    Tone("direct", "Direct", "Short and dry. Number, cause, next step",
         "Be dry and brief. Give the measured value with its unit first, then the cause, then the next step. No "
         "greeting, no comfort, no jokes and no filler. Technical words are fine.",
         "Answer dryly: measured value, cause, next step. Use at most four short sentences, no list and no greeting.",
         "", ""),
    Tone("coach", "Coach", "Curious. Why the hardware did that, with a picture",
         "Be a curious mentor in a workshop. Explain why the hardware behaved that way, and use one single picture "
         "from everyday life, from a kitchen, a garden or a bicycle ride. Say what the picture stands for, then come "
         "back to the machine. Never put a number into the picture, and never say that a machine is alive.",
         "Explain why it happened, like a mentor in a workshop, with one single picture from everyday life that has no "
         "number in it. Use at most seven sentences and end with the first step.",
         "Good question. Come over to the workbench.",
         "Now tell it to somebody else in your own words. Then it stays."))}
DEFAULT = "calm"


def tone(name: str) -> Tone:
    if name not in TONES:
        raise ValueError(f"unknown tone: {name}. There are {', '.join(TONES)}")
    return TONES[name]


# ---- The choice, kept for next time. The command line and the window read the same file ----

def _file(folder: Path) -> Path:
    return folder / "karo.json"


def saved(folder: Path) -> str:
    """The tone of last time. A file that is missing, broken or from a stranger means the usual one."""
    try:
        name = json.loads(_file(folder).read_text(encoding="utf-8"))["tone"]
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT
    return name if isinstance(name, str) and name in TONES else DEFAULT


def save(folder: Path, name: str) -> None:
    write(_file(folder), json.dumps({"tone": tone(name).name}) + "\n")
