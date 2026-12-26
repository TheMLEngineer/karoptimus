"""Step 18: disturbs this machine for real and records whether KarOptimus notices.

A planted fault changes a value inside a test. Here nothing inside is touched. Another program takes the memory, the
time of the card or a processor core, or the run is killed, and the tests have to find out by themselves.

It stops only programs that it has started itself, and always leaves room on the card for everybody else's.

    python tools/chaos.py out/chaos
"""

import argparse
import contextlib
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

from karoptimus.adapters.linux import system
from karoptimus.adapters.linux.bench import Linux
from karoptimus.adapters.shared import models
from karoptimus.adapters.shared.engine import Engine
from karoptimus.engine import runner
from karoptimus.engine.history import History

CALM = ["VRAM-01", "VRAM-04", "SYS-01", "AI-01", "CPU-05", "MIX-04"]
LEAVE_GB = 1.2      # free on the card while we hold the rest. Less than the model needs, but enough for others

HOLD = """
import sys, time
from karoptimus.adapters.shared.card import SLAB, Card
from karoptimus.adapters.shared.nvidia import Nvidia
card, nvidia, held = Card(), Nvidia(), []
scratch = card.buffer(SLAB)
while nvidia.memory_gb()[0] - SLAB / 1e9 > float(sys.argv[1]):
    held.append(card.buffer(SLAB))
    card.copy(scratch, held[-1], 1)
print("ready", flush=True)
time.sleep(600)
"""
LOAD = """
import time
from karoptimus.adapters.shared.card import SLAB, Card
card = Card()
a, b = card.buffer(SLAB), card.buffer(SLAB)
card.copy(a, b, 1)
print("ready", flush=True)
end = time.time() + 600
while time.time() < end:
    card.copy(a, b, 40)
"""
SPIN = """
import os, sys, time
os.sched_setaffinity(0, {int(sys.argv[1])})
print("ready", flush=True)
end = time.time() + 600
while time.time() < end:
    pass
"""
RUN = """
import sys
from pathlib import Path
from karoptimus.adapters.linux.bench import Linux
from karoptimus.engine import runner
from karoptimus.engine.history import History
say = lambda text: print("ready" if text.startswith("GPU-04") else "", flush=True)
runner.run(Linux(), "L2_PART", only=["GPU-04"], history=History(Path(sys.argv[1])), say=say)
"""


@contextlib.contextmanager
def another_program(code: str, *words: str):
    """Our own helper. It's ready when it says so, and it's gone afterwards."""
    with subprocess.Popen([sys.executable, "-c", code, *words], stdout=subprocess.PIPE, text=True) as helper:
        try:
            while (line := helper.stdout.readline()) != "ready\n":
                if not line:
                    raise RuntimeError("the helper ended too early")
            yield helper
        finally:
            helper.kill()


class Chaos:
    def __init__(self, folder: Path):
        self.folder, self.found = folder, []
        folder.mkdir(parents=True, exist_ok=True)
        self.history = folder / "pulse.db"

    def look(self, name: str, what: str, expect: dict[str, str], ids: list[str], layers: int | None = None,
             named: tuple[str, object] | None = None) -> None:
        """One real run. `expect` says which test must notice, and with which status. `named` is a value it gives."""
        machine = Linux()
        try:
            if layers is not None:
                machine._engine = Engine(models.cached(), layers=layers)
            done = runner.run(machine, "L2_PART", only=ids, history=History(self.history))
        finally:
            machine.close()
        (self.folder / f"{name}.zip").write_bytes(done.data)
        tests = {test["id"]: test for test in done.replay.report["tests"]}
        entry = {"case": name, "what": what, "expected": expect,
                 "as_expected": all(tests[test_id]["status"] == status for test_id, status in expect.items())
                 and (named is None or named in [(metric["name"], metric["value"]) for test in tests.values()
                                                 for metric in test["metrics"]]),
                 "ai_setup": done.replay.report["verdict"]["ai_setup"], "line": done.replay.report["verdict"]["line"],
                 "tests": {test_id: {"status": test["status"], "reason": test.get("reason_code"),
                                     **{metric["name"]: metric["value"] for metric in test["metrics"]}}
                           for test_id, test in tests.items()}}
        self.found.append(entry)
        print(f"{'RIGHT' if entry['as_expected'] else 'WRONG':8}{name:16}"
              + ", ".join(f"{test_id} {test['status']}" for test_id, test in tests.items()), flush=True)


def spill_curve(layers: int) -> list[dict]:
    """The same model with fewer and fewer layers on the card. The rest is worked out in the computer's memory."""
    curve = []
    for count in sorted({layers, layers * 4 // 5, layers // 2, layers // 4, 0}, reverse=True):
        engine = Engine(models.cached(), layers=count)
        try:
            engine.write("Tell me about the sea.", 16)
            speeds = sorted(engine.write("Tell me about the sea.", 96).tok_s for _ in range(3))
        finally:
            engine.close()
        curve.append({"layers_on_card": count, "layers": layers, "tok_s": round(speeds[1], 1)})
        print(f"        {count:2} of {layers} layers on the card: {speeds[1]:.0f} tokens/s", flush=True)
    return curve


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    chaos = Chaos(parser.parse_args().folder)
    layers = models.read_header(models.cached()).layers + 1     # the output counts as one

    fine = {test_id: "OK" for test_id in CALM if test_id != "MIX-04"}
    chaos.look("calm-before", "nothing is disturbed", fine, CALM)
    with another_program(HOLD, str(LEAVE_GB)):
        chaos.look("card-full", f"another program holds the card's memory, {LEAVE_GB} GB are left", {"VRAM-01": "NOTE"},
                   ["VRAM-01"])
    chaos.look("spill", "half of the model lies in the computer's memory although the card has room",
               {"SYS-01": "FAIL", "AI-01": "NOTE"}, ["VRAM-01", "VRAM-04", "SYS-01", "AI-01"], layers=layers // 2)
    with another_program(LOAD):
        chaos.look("card-busy", "another program copies on the card without a break", {"VRAM-04": "NOTE"},
                   ["VRAM-04", "AI-01"])
    core = list(system.cores())[5]     # of the ones that the tests use, one thread for each core
    with another_program(SPIN, str(core)):
        # A busy core isn't a weak one. The first version expected a NOTE here, and that was wrong: CPU-05 measures how
        # fast a core works, not how much of its time others take. So this case checks that nobody is accused.
        chaos.look("core-busy", f"another program keeps core {core} busy, and no core may be called weak",
                   {"CPU-05": "OK"}, ["CPU-05"])
    with another_program(RUN, str(chaos.history)) as victim:
        time.sleep(2)
        victim.send_signal(signal.SIGKILL)
        victim.wait()
    chaos.look("killed", "the run before was killed in the middle of GPU-04", {"MIX-04": "NOTE"}, ["MIX-04"],
               named=("running_test", "GPU-04"))
    chaos.look("calm-after", "nothing is disturbed any more", fine | {"MIX-04": "OK"}, CALM)

    curve, noticed = spill_curve(layers), sum(entry["as_expected"] for entry in chaos.found)
    (chaos.folder / "chaos.json").write_text(json.dumps({"cases": chaos.found, "spill_curve": curve}, indent=1),
                                             encoding="utf-8")
    print(f"{noticed} of {len(chaos.found)} cases came out as expected")
    return 0 if noticed == len(chaos.found) else 1


if __name__ == "__main__":
    sys.exit(main())
