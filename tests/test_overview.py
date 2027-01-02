"""The report at one glance: a word, four rings, and each number on its usual range. None of it judges anything."""

import copy
import importlib
import re
from dataclasses import replace
from html import unescape

import pytest

from karoptimus.engine import bundle, glance, overview, reference
from karoptimus.engine.overview import Ring
from karoptimus.registry.help import installed_help, installed_reasons
from karoptimus.registry.load import installed
from karoptimus.report import html, visuals
from tests.test_reference import LAPTOP, STRANGER


def report(*tests, status="OK", code=0, machine=LAPTOP):
    """A small report. Each test is its id, its verdict and its metrics."""
    listed = [{"id": name, "status": verdict, "metrics": [{"name": key, "value": value, "unit": ""}
                                                         for key, value in metrics.items()]}
              for name, verdict, metrics in tests]
    return {"verdict": {"status": status, "line": "a line", "ai_setup": "allowed"}, "run": {"exit_code": code},
            "machine": machine, "tests": listed}


def heat(verdict="NOTE", emergency=False):
    return ("COOL-03", verdict, {"hw_brake": emergency})


def sample(device, degrees, **more):
    return {"kind": "sample", "device": device, "values": {"temp_c": degrees}, **more}


FULL_SPEED = ("CPU-04", "OK", {})


# ---- The word ----

@pytest.mark.parametrize("given, word, looks", [
    (report(FULL_SPEED), "HEALTHY", "OK"),
    (report(FULL_SPEED, heat(), status="NOTE"), "HEALTHY", "OK"),
    (report(FULL_SPEED, heat(emergency=True), status="NOTE"), "WORTH A LOOK", "NOTE"),
    (report(heat(), status="NOTE"), "WORTH A LOOK", "NOTE"),                    # nobody measured the full speed
    (report(FULL_SPEED, heat(), ("SSD-01", "NOTE", {}), status="NOTE"), "WORTH A LOOK", "NOTE"),
    (report(FULL_SPEED, heat(), ("RAM-01", "FAIL", {}), status="FAIL"), "NEEDS ATTENTION", "FAIL"),
    (report(status="NOT_CHECKED"), "NO VERDICT", "NOT_CHECKED"),
    (report(FULL_SPEED, code=2), "NO VERDICT", "NOT_CHECKED"),
    (report(FULL_SPEED, code=3), "NO VERDICT", "NOT_CHECKED")])
def test_only_a_clean_run_or_the_usual_heat_is_called_healthy(given, word, looks):
    before = copy.deepcopy(given)
    assert overview.word(given) == (word, looks)
    assert given == before                      # the strict verdict isn't touched


def test_made_up_values_never_look_like_a_healthy_machine():
    given = report(FULL_SPEED)
    given["verdict"]["line"] = reference.SYNTHETIC + "all well"
    assert overview.word(given)[0] == "MADE-UP VALUES"


# ---- The rings ----

def test_every_part_of_the_catalog_belongs_to_one_group():
    letters = {test["id"].split("-")[0] for test in installed()["tests"]}
    grouped = [part for group in (*overview.RINGS, *overview.OTHERS) for part in group[-1]]
    assert sorted(grouped) == sorted(letters)


def test_rings_count_verdicts_and_show_the_worst():
    cpu, gpu, memory, storage, cooling, power = overview.rings(report(
        FULL_SPEED, ("GPU-01", "FAIL", {}), ("PCIE-01", "NOTE", {}), ("GPU-02", "OK", {}), ("RAM-01", "OK", {}),
        ("VRAM-01", "OK", {}), heat(), ("SSD-01", "NOT_CHECKED", {}), status="NOTE"))
    assert (cpu.counts, cpu.told) == ((1, 0, 0), "1 check OK")
    assert (gpu.counts, gpu.status, gpu.told) == ((1, 1, 1), "FAIL", "1 failed, 1 note, 1 OK")
    assert (memory.status, memory.told) == ("OK", "All 2 checks OK")
    assert (cooling.status, cooling.told) == ("NOTE", "1 normal note")          # amber stays amber
    assert (storage.judged, storage.status, storage.told) == (0, "NOT_CHECKED", "Unavailable")
    assert (power.judged, power.blocked, power.told) == (0, False, "Not in this run")
    assert overview.shown([storage, power]) == [storage]


def test_groups_without_a_ring_are_named_if_they_were_judged():
    found = overview.others(report(("SYS-01", "OK", {}), ("NIC-01", "NOT_CHECKED", {})))
    assert [(one.name, one.told) for one in found] == [("System", "1 check OK")]


def test_a_ring_has_the_colours_of_its_verdicts():
    ink = visuals.DARK
    whole = visuals.ring(Ring("Memory", "", (3, 0, 0)), ink)
    assert whole.count(ink["good"]) == 1 and "3/3" in whole.replace("&#47;", "/")
    mixed = visuals.ring(Ring("Compute", "", (2, 1, 1)), ink)
    assert all(ink[name] in mixed for name in ("good", "warning", "critical"))
    empty = visuals.ring(Ring("Storage", "", (0, 0, 0)), ink)
    assert not any(ink[name] in empty for name in ("good", "warning", "critical")) and "–" in empty
    silent = visuals.ring(Ring("Storage", "", (0, 0, 0), blocked=True), ink)
    assert not any(ink[name] in silent for name in ("good", "warning", "critical"))
    assert "Unavailable" in silent and silent.count(ink["soft"]) == 2 and empty.count(ink["soft"]) == 1


# ---- The ranges ----

def numbers(machine=LAPTOP):
    return report(("VRAM-04", "OK", {"measured_gb_s": 517.2, "rated_gb_s": 576.0}), ("AI-01", "OK", {"tok_s": 498.8}),
                  machine=machine)


HEAT = [sample("cpu", 100), sample("gpu0", 75), sample("ssd0", 48.9), sample("gpu0", 99, planted=True)]


def test_each_number_lies_on_its_bar():
    found = {one.key: one for one in glance.of_report(numbers(), HEAT)}
    assert list(found) == ["cpu_temp", "gpu_temp", "vram_speed", "ai_speed", "ssd_temp"]
    card = found["gpu_temp"]                    # and not the 99 degrees that were planted to test the detector
    assert card.actual_text == "75 °C" and card.ideal_pos[0] < card.actual_pos < card.ideal_pos[1]
    assert found["cpu_temp"].actual_pos > found["cpu_temp"].ideal_pos[1] and found["cpu_temp"].tone == "warn"
    for one in found.values():
        drawn = visuals.bar(one, visuals.DARK)
        assert visuals.DARK["good"] in drawn and one.actual_text in unescape(drawn)


def test_an_unknown_chip_gets_no_invented_range():
    for one in glance.of_report(numbers(STRANGER), HEAT):
        if one.key in ("cpu_temp", "gpu_temp"):
            assert one.ideal_pos is None and visuals.DARK["good"] not in visuals.bar(one, visuals.DARK)


def test_what_was_not_measured_is_not_drawn():
    assert glance.of_report(report(FULL_SPEED), []) == []


@pytest.mark.parametrize("at", [-1000, 0, 20, 75, 5000])
def test_the_dot_never_leaves_the_drawing(at):
    drawn = visuals.bar(glance.temperature(LAPTOP, "gpu0", at), visuals.DARK)
    assert all(9 <= float(x) <= 291 for x in re.findall(r'cx="([\d.]+)"', drawn))
    assert all(0 <= float(share) <= 300 for share in re.findall(r'width="([\d.]+)" height="6"', drawn))


# ---- On the page ----

def test_the_page_opens_with_word_and_rings_and_is_always_the_same(tmp_path):
    out = tmp_path / "demo.zip"
    assert importlib.import_module("karoptimus.shells.cli").main(["demo", "--html", "--out", str(out)]) == 0
    opened = bundle.replay(out.read_bytes())
    given = opened.report, opened.telemetry, installed(), installed_help() | installed_reasons()
    page = html.render(*given)
    assert page == html.render(*given)
    top = page.decode().split("</header>")[0]
    assert top.count('class="ring"') == 6 and "MADE-UP VALUES" in top and "HEALTHY" not in top
    assert opened.report["verdict"]["status"].replace("_", " ") in top      # the strict word stays on the page


def test_drawings_hold_nothing_that_a_page_may_not_hold():
    names = [Ring('<a href="x">', "", (1, 1, 0)), Ring("http://x", "", (0, 0, 0))]
    drawn = "".join([*(visuals.ring(one, visuals.PAGE) for one in names),
                     visuals.bar(replace(glance.ram_speed(80), label="javascript:x", actual_text="@import",
                                         expected_text="url(x)"), visuals.PAGE)])
    assert not re.search(r"//|url\(|@import|javascript:|<a |href=", drawn)
