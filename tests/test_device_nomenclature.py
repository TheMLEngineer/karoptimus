"""A phone is a phone, a tablet is a tablet, a laptop is a laptop, and a desktop PC is a desktop PC. Everywhere."""

import re
import struct
from pathlib import Path

import pytest
from fake_phone import FakePhone, connect

from karoptimus.adapters import here
from karoptimus.adapters.android import api
from karoptimus.adapters.android import system as on_android
from karoptimus.adapters.linux import system as on_linux
from karoptimus.adapters.macos import system as on_macos
from karoptimus.adapters.windows import system as on_windows
from karoptimus.engine import bundle, overview
from karoptimus.karo import chat, context, teacher
from karoptimus.registry.help import NOUNS, device_noun, for_device, form_factor, installed_help, installed_reasons
from karoptimus.registry.load import installed
from karoptimus.report import html
from karoptimus.schemas.load import check
from karoptimus.shells.app import state
from karoptimus.sysprobe import chassis

NEVER_ON_A_PHONE = re.compile(r"\b(laptops?|vents?|fans?|mainboard|firmware|drivers?|overclock\w*|undervolt\w*|browser|"
                              r"charger that came with|this drive|karoptimus run|performance profile)\b", re.IGNORECASE)
NEVER_ON_A_DESKTOP = re.compile(r"\b(laptops?|the lid|plug in the charger|original charger)\b", re.IGNORECASE)
HELP = installed_help() | installed_reasons()


def texts(entries: dict) -> list[str]:
    return [text for entry in entries.values() for text in (entry["means"], *entry["next"])]


# ---- What kind of device is it ----

@pytest.mark.parametrize("told, battery, kind", [
    ("10", False, "laptop"), ("31", False, "laptop"), ("3", True, "desktop"), ("35", False, "desktop"),
    (None, True, "laptop"), (None, False, "desktop"), ("words", True, "laptop")])
def test_linux_reads_the_case_and_then_the_battery(tmp_path, monkeypatch, told, battery, kind):
    monkeypatch.setattr(on_linux, "CHASSIS", tmp_path / "chassis_type")
    monkeypatch.setattr(on_linux, "SUPPLIES", tmp_path)
    if told:
        (tmp_path / "chassis_type").write_text(told + "\n")
    (tmp_path / "ADP0").mkdir()
    if battery:
        (tmp_path / "BAT1").mkdir()
    assert on_linux.form_factor() == kind


@pytest.mark.parametrize("case, battery, kind", [(10, 128, "laptop"), (3, 1, "desktop"), (None, 1, "laptop"),
                                                 (None, 128, "desktop"), (None, 255, "desktop")])
def test_windows_reads_the_case_and_then_the_battery(case, battery, kind):
    assert on_windows.read_form(case, battery) == kind


def test_the_case_stands_in_the_table_of_the_firmware():
    first = struct.pack("<BBH", 0, 5, 0) + b"\x01" + b"Maker\0\0"
    locked = struct.pack("<BBHBB", 3, 6, 1, 1, 0x80 | 10) + b"Maker\0\0"
    unknown = struct.pack("<BBHBB", 3, 6, 1, 1, 2) + b"Maker\0\0"
    assert chassis(first + locked) == 10 and chassis(first + unknown) is None
    assert chassis(first) is None and chassis(b"") is None and chassis(first + locked[:7]) is None


@pytest.mark.parametrize("model, battery, kind", [("MacBookPro18,3", False, "laptop"), ("Mac16,1", True, "laptop"),
                                                  ("Mac16,10", False, "desktop"), ("", False, "desktop")])
def test_a_new_macbook_is_known_by_its_battery(model, battery, kind):
    assert on_macos.read_form(model, battery) == kind


@pytest.mark.parametrize("width, kind", [(411, "phone"), (599, "phone"), (600, "tablet"), (800, "tablet")])
def test_android_measures_the_shorter_side(monkeypatch, width, kind):
    monkeypatch.setattr(api._Line, "java", connect(FakePhone(width_dp=width)))
    monkeypatch.setattr(api._Line, "asked", True)
    assert on_android.form_factor() == kind


def test_without_java_or_with_a_broken_one_it_is_a_phone(monkeypatch):
    monkeypatch.setattr(api._Line, "java", None)
    monkeypatch.setattr(api._Line, "asked", True)
    assert on_android.form_factor() == "phone"
    monkeypatch.setattr(api._Line, "java", object())
    assert on_android.form_factor() == "phone"


def test_this_device_has_a_name():
    assert here.form_factor() in NOUNS and here.device_noun() == state.DEVICE == NOUNS[here.form_factor()]
    assert [here.device_noun(kind) for kind in NOUNS] == ["phone", "tablet", "laptop", "desktop PC"]
    assert device_noun(None) == "computer"


# ---- The help ----

def test_nothing_of_a_laptop_is_told_to_a_phone():
    for kind in ("phone", "tablet"):
        assert [text for text in texts(for_device(HELP, kind)) if NEVER_ON_A_PHONE.search(text)] == []
    assert not [text for text in texts(for_device(HELP, "tablet")) if re.search(r"\bphone\b", text, re.IGNORECASE)]
    first = for_device(HELP, "tablet")["KO-COOL-03"]["next"][0]
    assert first == "Let your tablet cool for a minute or remove a thick case"


def test_nothing_of_a_laptop_is_told_to_a_desktop():
    assert [text for text in texts(for_device(HELP, "desktop")) if NEVER_ON_A_DESKTOP.search(text)] == []


def test_a_laptop_and_an_unknown_computer_get_the_plain_entry():
    for kind in ("laptop", None):
        told = for_device(HELP, kind)
        assert told == {code: {key: entry[key] for key in ("means", "next")} for code, entry in HELP.items()}
        assert for_device(told, kind) == told


def test_no_text_for_people_names_a_test_by_its_code():
    for kind in (*NOUNS, None):
        assert not [text for text in texts(for_device(HELP, kind)) if re.search(r"\b[A-Z]{2,5}-0\d\b", text)]


# ---- A whole report ----

def report_of(opened: bundle.Replay, kind: str | None) -> dict:
    """The made-up report as if every check of the catalog had a note, on this kind of device."""
    machine = {key: value for key, value in opened.report["machine"].items() if key != "form_factor"}
    if kind:
        machine["form_factor"] = kind
    if kind in ("phone", "tablet"):
        machine |= {"os": "Android 16, API 36, Example Phone 1", "cpu": "Example Chip 9", "gpus": []}
    codes = {test["id"]: test["help_code"] for test in installed()["tests"]}
    tests = [test | {"status": "NOTE", "code": codes[test["id"]]} for test in opened.report["tests"]]
    return opened.report | {"machine": machine, "tests": tests, "match": None}


@pytest.fixture(scope="module")
def opened(demo_bundle):
    return bundle.replay(demo_bundle)


def test_the_kind_is_optional_so_older_bundles_stay_valid(opened):
    old = opened.report | {"machine": {key: value for key, value in opened.report["machine"].items()
                                       if key != "form_factor"}}
    check("report", old)
    for kind in NOUNS:
        check("report", old | {"machine": old["machine"] | {"form_factor": kind}})
    with pytest.raises(ValueError):
        check("report", old | {"machine": old["machine"] | {"form_factor": "fridge"}})
    assert form_factor(old["machine"]) is None and form_factor({"os": "Android 16, API 36"}) == "phone"


@pytest.mark.parametrize("kind", ["phone", "tablet"])
def test_karo_and_the_page_know_that_they_are_on_a_phone(opened, kind):
    report = report_of(opened, kind)
    facts = chat.plain_facts(report, HELP, [])
    packet = context.packet(report, [], installed(), HELP, most=10**6)
    lessons = [teacher.text(teacher.teach(key, report, [], HELP)) for key in ("why", "apps", "quiz", "map", "analogy")]
    page = html.render(report, opened.telemetry, installed(), HELP).decode()
    page = re.sub(r"<style>.*?</style>", "", page, flags=re.DOTALL)
    advice = re.findall(r"<h3>What to do</h3> ?<ul>(.*?)</ul>", page)
    assert len(advice) == len(report["tests"])
    for told in (*facts, packet, *lessons, *advice):
        assert not re.search(r"\b(laptops?|vents?|mainboard|charger that came with|browser)\b", told, re.I), told
    assert f"This device is a {kind}." in packet


@pytest.mark.parametrize("kind, noun", [("laptop", "laptop"), ("desktop", "desktop PC"), (None, "computer")])
def test_karo_calls_a_computer_by_its_kind(opened, kind, noun):
    assert f"This device is a {noun}." in context.packet(report_of(opened, kind), [], installed(), HELP)


def test_the_rings_of_a_phone_speak_of_a_phone(opened):
    said = " ".join(ring.what for ring in overview.rings(report_of(opened, "phone")))
    assert not re.search("fans|drive|graphics", said, re.IGNORECASE)
    assert "Heat and fans" in [ring.what for ring in overview.rings(report_of(opened, "laptop"))]


# ---- The window ----

@pytest.mark.parametrize("kind", ["phone", "tablet"])
def test_the_window_of_a_phone_warns_like_a_phone(kind):
    told = " ".join(f"{level.told} {level.warning}" for level in state.levels(kind))
    assert not NEVER_ON_A_PHONE.search(told) and "loud" not in told and f"Is this {kind} all right" in told
    assert state.on_this(kind) == f"on this {kind}"


def test_the_window_of_a_computer_keeps_its_warnings():
    laptop, desktop = (" ".join(f"{level.told} {level.warning}" for level in state.levels(kind))
                       for kind in ("laptop", "desktop"))
    assert "keep the vents free" in laptop and "Is this laptop all right" in laptop
    assert not NEVER_ON_A_DESKTOP.search(desktop) and "Is this desktop PC all right" in desktop
    assert state.on_this("laptop") == state.on_this("desktop") == "on this drive"


def test_no_file_of_the_window_calls_every_device_a_laptop():
    folder = Path(state.__file__).parent
    for path in folder.glob("*.py"):
        words = re.findall(r"\"[^\"\n]*\blaptop\b[^\"\n]*\"", path.read_text(encoding="utf-8"))
        assert not [found for found in words if path.name != "state.py" and not found.startswith('""')], path.name
