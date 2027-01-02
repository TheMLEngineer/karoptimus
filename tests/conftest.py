"""Shared helpers. Everything a test writes stays inside the repository, in .pytest_tmp."""

import copy
import json
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from karoptimus.adapters.mock_replay import MACHINE, MockReplay, play  # noqa: E402
from karoptimus.engine import bundle, faults  # noqa: E402
from karoptimus.engine.recorder import Recorder  # noqa: E402
from karoptimus.registry import load as registry  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
RUN_ID = "0b0e7a52-6c1d-4d5e-9a57-3f0d2c9b1a11"
SLOT = "0000:01:00.0" if sys.platform != "win32" else "0000-01-00.0"     # Windows allows no colon in a name


@pytest.fixture(autouse=True)
def _stay_inside(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setenv("KAROPTIMUS_STATE", str(tmp_path / "state"))     # never this machine's own history or lease


@pytest.fixture
def catalog() -> dict:
    """A private copy, so a test may change it."""
    return copy.deepcopy(registry.installed())


@pytest.fixture(scope="session")
def demo_bundle(tmp_path_factory) -> bytes:
    """One made-up run of 67 tests, recorded and packed like the demo command does."""
    folder = tmp_path_factory.mktemp("run")
    catalog = registry.installed()
    with Recorder(folder, str(uuid.uuid4()), registry.metric_names(catalog)) as recorder:
        recorder.begin()
        faults.record(recorder, faults.plant_all())
        play(recorder, catalog, MockReplay(catalog), registry.ids_for_level(catalog, "L3_SOAK"))
        recorder.end()
    return bundle.build(folder, registry.installed_bytes(), MACHINE, "L3_SOAK")


def example(name: str) -> object:
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()] if name.endswith(".jsonl") else json.loads(text)


def as_metrics(values: dict) -> list[dict]:
    return [{"name": name, "value": value, "unit": "x"} for name, value in values.items()]


def real_line(test_id: str, values: dict, **fields) -> dict:
    return {"phase": "real", "test_id": test_id, "fault_class": None, "metrics": as_metrics(values),
            "seconds": 30, "coverage": "30 s", **fields}


def plant_line(test: dict, values: dict | None = None) -> dict:
    metrics = test["plant"]["metrics"] if values is None else as_metrics(values)
    return {"phase": "plant", "test_id": test["id"], "fault_class": test["plant"]["fault_class"], "metrics": metrics}


CAUGHT = {
    "BITFLIP": {"wrong_products": 1, "clean_wrong_products": 0},
    "STALL": {"slowdown": 12.0, "clean_slowdown": 1.0},
    "CORRUPT": {"sha256_equal": False, "clean_sha256_equal": True},
    "READING": {"largest_jump_c": 35.0, "clean_largest_jump_c": 1.5},
}


def detector_lines(**changes) -> list[dict]:
    """Four caught faults. A change such as BITFLIP={...} replaces the values of one of them."""
    return [{"phase": "detector", "test_id": None, "fault_class": name, "metrics": as_metrics(values)}
            for name, values in (CAUGHT | changes).items()]


def unverified_faults() -> list[faults.PlantedFault]:
    """Four planted faults, of which the detector sleeps through the first."""
    planted = faults.plant_all()
    planted[0].metrics[0]["value"] = 0
    return planted
