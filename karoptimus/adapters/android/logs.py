"""Android tells an app nothing about failing hardware. It tells only how the app itself has ended so far."""

import time

from karoptimus.adapters.android import api
from karoptimus.adapters.base import NotChecked

# One made-up line for the test that looks back. It goes through the same counting as the real ones.
PLANTED_OLD = "native crash"
PLANTED_NEW = "ended by the signal for bus error"
HIDDEN = "Android shows no app the log of the system"


def is_hard(line: str) -> bool:
    return line in api.CRASHES.values() or line.startswith("ended by the signal")


def count_errors(lines: list[str]) -> tuple[int, int]:
    """Corrected and uncorrected ones. Nobody corrects a crash."""
    return 0, sum(map(is_hard, lines))


def name_xids(_: list[str]) -> list[dict]:
    """NVIDIA's numbers stand in the log of Linux only."""
    return []


def new_lines(since_epoch: float) -> list[str]:
    raise NotChecked("SANDBOX", HIDDEN)


def crashes(days: int) -> tuple[list[str], int, float]:
    """The crashes of this app, how many of its ends Android remembers from this time, and when the last one was."""
    if (told := api.crashes(time.time() - days * 86400)) is None:
        raise NotChecked("NO_SENSOR", "this Android doesn't tell an app how it ended")
    return told


def old_lines(days: int) -> list[str]:
    return crashes(days)[0]


def card_lines() -> str:
    return "nothing, because no graphics chip is used here"


def lost_cards(since_epoch: float) -> int:
    return 0


def hard_resets(days: int) -> tuple[int, int]:
    raise NotChecked("SANDBOX", "Android doesn't tell an app why the phone was started again")
