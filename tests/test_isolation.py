"""The core must run on a machine that has none of the desktop graphics packages, such as a phone."""

import subprocess
import sys

BLOCK = """
import sys
HEAVY = {"wgpu", "pynvml", "llama_cpp", "flet", "httpx"}
class Refuse:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in HEAVY:
            raise ImportError(name + " is blocked")
sys.meta_path.insert(0, Refuse())
import karoptimus.engine, karoptimus.registry, karoptimus.schemas
from karoptimus.cli.main import main
"""


def run(code, folder):
    return subprocess.run([sys.executable, "-c", BLOCK + code], capture_output=True, text=True, timeout=60, cwd=folder)


def test_the_detector_and_the_replay_run_without_graphics_packages(tmp_path):
    done = run("""
codes = [main(["verify-detector"]), main(["demo", "--out", "demo.zip"]), main(["replay", "demo.zip"])]
assert not HEAVY & {name.split(".")[0] for name in sys.modules}, "a heavy package was loaded"
print("codes", codes)
""", tmp_path)
    assert done.returncode == 0, done.stderr
    assert "IDENTICAL" in done.stdout and "codes [0, 0, 0]" in done.stdout


def test_the_linux_modules_load_without_graphics_packages(tmp_path):
    done = run("""
import karoptimus.adapters.linux.card as card, karoptimus.adapters.linux.nvidia as nvidia
for make, error in ((card.Card, card.NoCard), (nvidia.Nvidia, nvidia.NoNvidia)):
    try:
        make()
    except error as told:
        print("no:", told)
""", tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout.count("isn't installed") == 2
