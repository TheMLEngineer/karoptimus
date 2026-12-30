"""The loudspeaker on macOS, through `afplay`, which every Mac has."""

import shutil
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path

from karoptimus.adapters.process import for_others, reap
from karoptimus.adapters.shared.speaker import GoOn, by_files


def there() -> bool:
    return shutil.which("afplay") is not None


def play(pieces: Iterable[bytes], rate: int, go_on: GoOn) -> bool:
    if not (program := shutil.which("afplay")):
        return False
    now: list[subprocess.Popen] = []

    def begin(file: Path) -> Callable[[], bool]:
        now.append(subprocess.Popen([program, str(file)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, env=for_others(), shell=False))
        return lambda: now[-1].poll() is None

    def silence() -> None:
        while now:
            reap(now.pop())
    return by_files(pieces, rate, go_on, begin, silence)
