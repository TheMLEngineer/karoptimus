"""The core must run on a phone or a server without any desktop package. This proves it by blocking them."""

import subprocess
import sys

import pytest

BLOCKED = ("wgpu", "pynvml", "psutil", "httpx", "llama_cpp", "flet")

_BLOCKER = f"""
import sys
class Blocker:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in {BLOCKED!r}:
            raise ImportError(f"blocked for this test: {{name}}")
sys.meta_path.insert(0, Blocker())
"""


def run_blocked(code: str, folder) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", _BLOCKER + code], cwd=folder, capture_output=True, text=True,
                          encoding="utf-8", timeout=120)


def test_the_blocker_blocks(tmp_path):
    """Without this, a blocker that does nothing would make the tests below worthless."""
    for name in BLOCKED:
        assert "blocked for this test" in run_blocked(f"import {name}", tmp_path).stderr


def test_every_core_module_loads_without_the_desktop_packages(tmp_path):
    result = run_blocked("""
import importlib, pkgutil
import karoptimus.engine, karoptimus.registry, karoptimus.schemas, karoptimus.cli, karoptimus.adapters
for package in (karoptimus.engine, karoptimus.registry, karoptimus.schemas, karoptimus.cli, karoptimus.adapters):
    for module in pkgutil.iter_modules(package.__path__, package.__name__ + "."):
        importlib.import_module(module.name)
        print(module.name)
""", tmp_path)
    assert result.returncode == 0, result.stderr
    names = result.stdout.split()
    assert {"karoptimus.engine.judge", "karoptimus.engine.runner", "karoptimus.registry.load",
            "karoptimus.schemas.load", "karoptimus.cli.main", "karoptimus.adapters.linux"} <= set(names)


@pytest.mark.parametrize("commands", [
    [["verify-detector"]],
    [["demo", "--out", "demo.zip"], ["replay", "demo.zip"]],
    [["list"]],
], ids=["verify-detector", "demo and replay", "list"])
def test_the_commands_work_without_the_desktop_packages(commands, tmp_path):
    result = run_blocked(f"""
from karoptimus.cli.main import main
codes = [main(command) for command in {commands!r}]
print(codes)
""", tmp_path)
    assert result.stdout.strip().endswith(str([0] * len(commands))), result.stdout + result.stderr
