"""Karo's map: the stations, their colours, and the three ways it is drawn."""

import xml.etree.ElementTree

import pytest

from karoptimus.engine import bundle
from karoptimus.karo import diagrams
from karoptimus.report import html, visuals


@pytest.fixture(scope="module")
def opened(demo_bundle):
    return bundle.replay(demo_bundle)


def found(opened, **changes):
    return diagrams.stations(opened.report | changes, opened.telemetry)


def with_status(opened, test_id, status):
    return [test | ({"status": status} if test["id"] == test_id else {}) for test in opened.report["tests"]]


def test_the_way_from_the_plug_to_an_answer(opened):
    assert [one.key for one in found(opened)] == ["power", "cpu", "ram", "pcie", "gpu0", "ai"]
    without = found(opened, machine=opened.report["machine"] | {"gpus": []})
    assert [one.key for one in without] == ["power", "cpu", "ram", "ai"]


@pytest.mark.parametrize("test_id, key", [("PWR-01", "power"), ("CPU-01", "cpu"), ("RAM-01", "ram"),
                                          ("PCIE-01", "pcie"), ("VRAM-02", "gpu0"), ("GPU-01", "gpu0"),
                                          ("AI-02", "ai")])
def test_a_station_has_the_color_of_its_worst_test(opened, test_id, key):
    if not any(test["id"] == test_id for test in opened.report["tests"]):
        pytest.fail(f"{test_id} isn't in the demo any more")
    before = {one.key: one.status for one in found(opened)}
    after = {one.key: one for one in found(opened, tests=with_status(opened, test_id, "FAIL"))}
    assert after[key].status == "FAIL" and after[key].why
    assert {name: one.status for name, one in after.items() if name != key} == {
        name: status for name, status in before.items() if name != key}
    for tall in (False, True):
        drawn = diagrams.svg(tuple(after.values()), visuals.DARK, tall)
        assert visuals.DARK["critical"] in drawn
        assert visuals.DARK["critical"] not in diagrams.svg(found(opened), visuals.DARK, tall)


def test_the_processor_of_a_phone_is_never_an_empty_box(opened):
    """Android tells an app no degrees of the chip. In version 1.2.4 this box had no words at all."""
    beats = [{"kind": "sample", "device": "cpu", "values": {"thermal_headroom": 0.5}}]
    phone = {"id": "x", "os": "Android 16", "cpu": "Example Chip 9", "ram_gb": 16.0, "gpus": [], "drivers": {},
             "form_factor": "phone"}
    cool = [test for test in opened.report["tests"] if test["id"] != "COOL-03"] + [
        {"id": "COOL-03", "status": "OK", "metrics": [{"name": "any_brake", "value": False, "unit": "bool"}]}]
    for machine, tests, line in ((phone | {"cores": 8}, cool, "8 cores · Cool"), (phone, cool, "Cool"),
                                 (phone | {"cores": 8}, [], "8 cores"), (phone, [], "Example Chip 9")):
        report = opened.report | {"machine": machine, "tests": tests}
        station = next(one for one in diagrams.stations(report, beats) if one.key == "cpu")
        assert station.lines == (line,)


def test_no_line_runs_over_the_border(opened):
    long = "Example Processor With A Very Long Name That No Box Could Ever Hold 9000"
    station = diagrams.Station("cpu", "Processor", (long,), "OK")
    for tall, wide in ((False, 200), (True, 300)):
        text = next(one.text for one in xml.etree.ElementTree.fromstring(
            diagrams.svg((station,), visuals.DARK, tall)).iter() if (one.text or "").startswith("Example"))
        assert text.endswith("…") and len(text) * 6.4 <= wide - 28


def test_what_was_not_tested_is_grey_and_says_so(opened):
    stations = found(opened, tests=[])
    assert {one.status for one in stations} == {"NOT_CHECKED"}
    assert visuals.DARK["good"] not in diagrams.svg(stations, visuals.DARK)
    assert diagrams.text(stations).count("not in this run") == 6


def test_the_drawings_are_whole_and_load_nothing(opened):
    for tall in (False, True):
        for ink in (visuals.PAGE, visuals.DARK, visuals.LIGHT):
            drawn = diagrams.svg(found(opened), ink, tall)
            assert drawn == diagrams.svg(found(opened), ink, tall)
            assert not html._NEVER.search(drawn.encode())
            root = xml.etree.ElementTree.fromstring(drawn)
            assert len(root.findall("rect")) == 6
            wide, high = map(float, root.get("viewBox").split()[2:])
            for box in root.findall("rect"):
                assert float(box.get("x")) + float(box.get("width")) <= wide
                assert float(box.get("y")) + float(box.get("height")) <= high


def test_nothing_of_a_run_gets_into_the_drawing_as_code(opened):
    match = {"fast_memory_free_gb": 1, "bandwidth_gb_s": 1, "eta": 0.5, "candidates": [
        {"model": "<script>alert(1)</script>", "weights_gb": 1, "kv_gb": 1, "limit_tok_s": 9, "forecast_tok_s": 8,
         "fits": True, "list": "best"}]}
    stations = found(opened, match=match, verdict=opened.report["verdict"] | {"ai_setup": "allowed"})
    assert "<script" in stations[-1].lines[0] and "<script" not in diagrams.svg(stations, visuals.PAGE)


def test_the_text_for_a_terminal_is_straight(opened):
    lines = [line for line in diagrams.text(found(opened)).splitlines() if "▼" not in line]
    assert len({len(line) for line in lines}) == 1


def test_the_page_shows_the_map_below_the_ai_and_above_the_proof(opened):
    from karoptimus.registry.help import installed_help, installed_reasons
    from karoptimus.registry.load import read_catalog
    page = html.render(opened.report, opened.telemetry, read_catalog(opened.catalog),
                       installed_help() | installed_reasons()).decode()
    assert html.is_safe(page.encode())
    assert page.index('class="rings') < page.index('class="map"') < page.index("Detector proof")
