"""Switches a background check on, asks the system whether it knows it, lets it start once, and takes it away again.

    python tools/try_schedule.py

Only for the throw-away machines of CI. It changes the timers of the person who calls it, so it refuses everywhere else.
Exit 0 only if the system knew the timer, the check left its line in the log, and nothing of it is left. Whether the
check itself came to a verdict depends on how busy such a machine is, so that is only printed.
"""

import os
import subprocess
import sys
import time

from karoptimus.adapters import here
from karoptimus.engine import scheduler
from karoptimus.engine.scheduler import NAME, LaunchAgents, Settings

LONGEST_S = 240


def ask(*words: str) -> tuple[int, str]:
    done = subprocess.run(words, capture_output=True, text=True, errors="replace", timeout=60, shell=False, check=False)
    return done.returncode, (done.stdout + done.stderr).strip()


def questions() -> tuple[list[str], list[str]]:
    """How to ask the system for our timer, and how to start it now."""
    if here.NAME == "windows":
        return (["schtasks.exe", "/Query", "/TN", "KarOptimus\\pulse", "/V", "/FO", "LIST"],
                ["schtasks.exe", "/Run", "/TN", "KarOptimus\\pulse"])
    if here.NAME == "macos":
        name = f"gui/{os.getuid()}/{LaunchAgents.label('pulse')}"
        return ["launchctl", "print", name], ["launchctl", "kickstart", name]
    return (["systemctl", "--user", "is-enabled", f"{NAME}-pulse.timer"],
            ["systemctl", "--user", "start", "--no-block", f"{NAME}-pulse.service"])


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("This changes real timers, so it runs only on the machines of CI.")
        return 1
    known, start = questions()
    for when in ("startup", "4x-daily"):
        try:
            scheduler.apply(Settings(pulse=when, notify="silent"))
        except scheduler.Unsupported as error:
            print(f"{when}: {error}")
            assert here.NAME == "linux", "only a Linux without a session may have no timers"
            assert scheduler.saved().on == {} and not list(scheduler.Systemd().folder.glob(f"{NAME}*"))
            return 0
        code, told = ask(*known)
        print(f"{when}: {told[-1500:]}\n", flush=True)
        assert code == 0, "the system doesn't know the timer"
    until = time.monotonic() + LONGEST_S
    # "At startup" lets systemd begin one at once. A second start would only join it, so that one ends first.
    while here.NAME == "linux" and ask("systemctl", "--user", "is-active", f"{NAME}-pulse.service")[1] == "activating":
        time.sleep(0.5)
        assert time.monotonic() < until, "the first check doesn't end"
    print("started now:", *ask(*start))
    while not scheduler.log() and time.monotonic() < until:
        time.sleep(2)
    print("the log says:", scheduler.log(), flush=True)
    seen = bool(scheduler.log())
    while scheduler.running() and time.monotonic() < until:
        time.sleep(2)
    scheduler.apply(Settings())
    code, told = ask(*known)
    assert code != 0, f"the timer is still there: {told}"
    assert seen, "the timer started nothing"
    print("Switched off, and the system doesn't know it any more")
    return 0


if __name__ == "__main__":
    sys.exit(main())
