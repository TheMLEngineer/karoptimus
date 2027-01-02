"""Who may import whom. The layers go one way only: contracts and specs, probe, runtime, shells."""

import ast
import sys

import pytest
from conftest import ROOT

HARDWARE = {"pynvml", "wgpu", "jnius", "numpy"}         # optional libraries that talk to a chip or a system
LAYERS = {"contracts": {"contracts"}, "specs": {"specs"}, "probe": {"probe", "contracts", "specs"},
          "runtime": {"runtime", "probe", "contracts", "specs"}}


def imports(source: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {name.name for name in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert not node.level, "relative imports hide where they go"
            found |= {f"{node.module}.{name.name}" for name in node.names} if node.module == "karoptimus" \
                else {node.module or ""}
    return found


def trespasses(layer: str, source: str) -> set[str]:
    allowed = HARDWARE if layer == "probe" else {"httpx", "numpy", "onnxruntime"} if layer == "runtime" else set()
    return {name for name in imports(source)
            if (name.split(".")[1] not in LAYERS[layer] if name.startswith("karoptimus.")
                else name.split(".")[0] not in sys.stdlib_module_names | allowed)}


@pytest.mark.parametrize("layer", [name for name in LAYERS if (ROOT / "karoptimus" / name).is_dir()])
def test_a_layer_only_imports_what_lies_below_it(layer):
    files = list((ROOT / "karoptimus" / layer).rglob("*.py"))
    assert files
    for path in files:
        assert trespasses(layer, path.read_text(encoding="utf-8")) == set(), path


@pytest.mark.parametrize("layer, line", [
    ("contracts", "import yaml"), ("contracts", "from karoptimus.probe import physics"), ("probe", "import flet"),
    ("probe", "from karoptimus import engine"), ("runtime", "import flet"), ("specs", "import httpx")])
def test_the_firewall_notices(layer, line):
    assert trespasses(layer, line)


def test_only_the_window_knows_flet():
    for path in (ROOT / "karoptimus").rglob("*.py"):
        if "shells" not in path.parts:
            assert not any(name.split(".")[0] == "flet" for name in imports(path.read_text(encoding="utf-8"))), path


def test_no_code_holds_a_list_of_graphics_cards():
    """A number for a card stands in specs/hardware_profiles.json with its source, or comes from the card."""
    for path in (ROOT / "karoptimus").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Dict):
                keys = [key.value for key in node.keys if isinstance(key, ast.Constant) and isinstance(key.value, str)]
                assert not any("RTX" in key or "Radeon" in key for key in keys), path


def test_there_is_one_of_each_list():
    assert not [path.name for path in (ROOT / "karoptimus/registry").glob("*.yaml")
                if path.stem in ("hardware_profiles", "models_catalog")]
