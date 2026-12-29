"""The core must run on a machine that has none of the desktop graphics packages, such as a phone."""

import ast
import os
import subprocess
import sys
import tomllib

from conftest import ROOT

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
    return subprocess.run([sys.executable, "-c", BLOCK + code], capture_output=True, text=True, timeout=60, cwd=folder,
                          env=os.environ | {"PYTHONPATH": str(ROOT)})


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
import karoptimus.adapters.shared.card as card, karoptimus.adapters.shared.nvidia as nvidia
for make, error in ((card.Card, card.NoCard), (nvidia.Nvidia, nvidia.NoNvidia)):
    try:
        make()
    except error as told:
        print("no:", told)
""", tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout.count("isn't installed") == 2


def test_the_window_without_flet_says_what_to_install(tmp_path):
    """The wheel holds the window too, but Flet is an extra. So its command must answer without it."""
    done = run("""
from app_flet.main import entry
""", tmp_path)
    assert done.returncode == 1 and "karoptimus[gui]" in done.stderr and "Traceback" not in done.stderr


def test_one_wheel_holds_both_and_only_the_window_needs_flet():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["tool"]["uv"]["build-backend"]["module-name"] == ["karoptimus", "app_flet"]
    assert project["project"]["scripts"]["karoptimus-gui"] == "app_flet.main:entry"
    wanting = {name for name, lines in project["project"]["optional-dependencies"].items()
               if any(line.startswith("flet") for line in lines)}
    assert wanting == {"gui"} and not any(line.startswith("flet") for line in project["project"]["dependencies"])


def knows_the_window(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        names = [name.name for name in node.names] if isinstance(node, ast.Import) else \
            [node.module or ""] if isinstance(node, ast.ImportFrom) else []
        if {"flet", "flet_desktop", "app_flet"} & {name.split(".")[0] for name in names}:
            return True
    return False


def test_the_core_never_knows_about_the_window():
    """The window uses the core. The other way round, a phone or a server would need a window too."""
    files = list((ROOT / "karoptimus").rglob("*.py"))
    assert len(files) > 50
    assert [file.name for file in files if knows_the_window(ast.parse(file.read_text(encoding="utf-8")))] == []
    assert knows_the_window(ast.parse("def f():\n    from flet import Page"))
