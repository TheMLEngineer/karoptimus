"""Phase 6: where things stand. Nothing of a page lies over the sidebar, the lights stay inside the page, the line about
what runs is on every page, and a person with one machine sees no word about fleets."""

import asyncio
import json
from types import SimpleNamespace

import flet as ft
import pytest
from test_gui_state import Talk, demo, window  # noqa: F401
from test_phone_window import app, resize  # noqa: F401

from karoptimus.contracts.types import EngineeringNote, Measurement, Provenance, Verdict
from karoptimus.runtime.store import FLEET, LOCAL, Row
from karoptimus.shells.app import status, theme
from karoptimus.shells.app.health import engineering_note
from karoptimus.shells.app.library import Getting
from karoptimus.shells.app.main import configure_page
from karoptimus.shells.app.state import Line, State, Working


def inside(control):
    if isinstance(control, list | tuple):
        for one in control:
            yield from inside(one)
    elif isinstance(control, ft.Control):
        yield control
        for field in ("content", "controls", "title", "subtitle"):
            yield from inside(getattr(control, field, None))


def words(control) -> str:
    return "\n".join(one.value for one in inside(control) if isinstance(one, ft.Text) and one.value)


# ---- The layout ----

@pytest.mark.parametrize("width, side", [(320, False), (360, False), (719, False), (720, True), (768, True),
                                         (900, True), (1280, True), (1920, True)])
def test_the_places_stand_at_the_side_from_720_points_on(app, width, side):  # noqa: F811
    resize(app, width, 900)
    assert app.side.visible is side and app.bottom.visible is not side
    if side:
        assert app.side.width == 210 == theme.RAIL


def test_every_page_is_clipped_beside_the_sidebar(app):  # noqa: F811
    resize(app, 1200, 800)
    row = app.canvas.parent if app.canvas.parent else None
    assert app.canvas.clip_behavior == ft.ClipBehavior.HARD_EDGE and app.canvas.expand
    assert list(inside(app.canvas)).count(app.side) == 0 and app.room in list(inside(app.canvas))
    assert row is None or row.controls[0] is app.side
    layers = app.canvas.content.controls
    assert layers == [app.ambient, app.room]                    # the light lies behind the page


def test_no_control_stands_outside_of_its_page(app):  # noqa: F811
    for face in app.faces.values():
        for one in [*inside(face.root), *inside(app.canvas)]:
            for side in ("left", "right", "top", "bottom"):
                assert (getattr(one, side, None) or 0) >= 0, (type(one).__name__, side)


def test_the_two_lights_shine_from_the_right_and_take_no_tap(app):  # noqa: F811
    held = [one.alignment for one in app.ambient.controls]
    assert held == [ft.Alignment.TOP_RIGHT, ft.Alignment.BOTTOM_RIGHT]
    assert all(one.ignore_interactions for one in (*app.ambient.controls, *app.glows))
    app.control.show("health")
    app.sync()
    calm = app.glows[0].opacity
    app.control.show("karo")
    app.control.state.speaking = True
    app.sync()
    assert calm < app.glows[0].opacity <= 0.22


def test_tooltips_are_dark_in_both_looks():
    page = SimpleNamespace(window=SimpleNamespace())
    configure_page(page)
    for one in (page.theme, page.dark_theme):
        assert one.tooltip_theme.decoration.bgcolor == "#1c212b"
        assert one.tooltip_theme.text_style.color == "#ffffff"


# ---- What runs ----

def test_nothing_runs_and_nothing_is_said(app):  # noqa: F811
    app.sync()
    assert not app.pill.visible and not app.scope.visible and not app.top.visible


@pytest.mark.parametrize("space", ["health", "studio", "karo"])
def test_a_download_is_told_on_every_page_and_can_be_paused(app, space):  # noqa: F811
    library = app.control.library
    library.queue[:] = [Getting("a", "Gemma", at=43, size=100), Getting("b", "Other")]
    app.control.show(space)
    app.sync()
    assert app.pill.visible and (app.pill.words.value, app.pill.share.value) == (
        "Downloading: Gemma and 1 more", "43%")
    asyncio.run(app.pill._pause())
    app.sync()
    assert library.paused and app.pill.words.value.startswith("Paused: Gemma") and app.pill.pause.tooltip == "Go on"
    asyncio.run(app.pill._pause())
    assert not library.paused
    asyncio.run(app.pill._stop())
    assert library.queue[0].cancelled and not library.queue[1].cancelled
    library.queue.clear()


def test_a_pause_by_hand_outlives_a_check(app):  # noqa: F811
    library = app.control.library
    library.hold(True)
    library.pause()             # a check begins and ends
    library.go_on()
    assert library.paused
    library.hold(False)
    assert not library.paused
    library.pause()
    library.hold(True)
    library.hold(False)         # tapped twice while the check still runs
    assert library.paused
    library.go_on()
    assert not library.paused


def test_a_check_and_an_answer_can_be_stopped_from_every_page(app, monkeypatch):  # noqa: F811
    ended, state = [], app.control.state
    monkeypatch.setattr(app.control, "cancel", lambda: ended.append("check"))
    monkeypatch.setattr(app.control, "stop_karo", lambda: ended.append("karo"))
    app.control.show("studio")
    state.working = Working("run", "Quick Check", place=2, of=8, test_id="GPU-01")
    app.sync()
    assert (app.pill.words.value, app.pill.share.value) == ("Checking the graphics chip…", "25%")
    assert not app.pill.pause.visible
    asyncio.run(app.pill._stop())
    state.working, state.asking = None, True
    app.sync()
    assert app.pill.words.value == "Karo is answering"
    asyncio.run(app.pill._stop())
    state.asking = False
    assert ended == ["check", "karo"] and status.news(app.control) is None


# ---- One machine or many ----

def test_a_fleet_brings_the_switch_and_nothing_else_does(app):  # noqa: F811
    control = app.control
    assert control.store.fleet_count() == 0 and control.state.scopes == []
    for node, rack in (("n1", "r1"), ("n2", "r2")):
        control.store.add(Row(node, FLEET, "lab", rack, node, node, "2026-12-31T00:00:00Z", "PASS", "", json.dumps(
            {"is_healthy": True})), []).result(5)
    control.show("health")
    app.sync()
    assert app.scope.visible and app.scope.word.value == "This Machine"
    assert [one.content for one in app.scope.items] == ["This Machine", "Fleet lab", "lab · r1", "lab · r2"]
    control.set_scope("lab/r2")
    app.sync()
    assert app.scope.word.value == "lab · r2" and [one.checked for one in app.scope.items] == [False] * 3 + [True]
    with pytest.raises(ValueError):
        control.set_scope("other")
    control.state.scope = "gone"
    control.look_for_fleets()
    assert control.state.scope == LOCAL


# ---- What a system keeps for itself ----

def test_a_blocked_sensor_has_a_calm_sentence_and_the_reason_one_tap_away():
    one = Measurement("COOL-03", "cooling", "Temperature", None, "°C", Verdict.UNAVAILABLE, Provenance.UNAVAILABLE,
                      "android.PowerManager.ADPF", engineering_note=EngineeringNote(
                          "Android keeps the degrees for itself.", "SELinux denies sysfs", "60s soak"))
    drawn = engineering_note(one)
    folded = next(part for part in inside(drawn) if isinstance(part, ft.ExpansionTile))
    assert not folded.expanded and "Engineering Note" in words(folded)
    outside = words([part for part in drawn.content.controls if part is not folded])
    assert "Unavailable" in outside and "Android keeps the degrees" in outside and "SELinux" not in outside
    for told in ("SELinux denies sysfs", "android.PowerManager.ADPF", "60s soak"):
        assert told in words(folded)


def test_without_a_report_nothing_is_blocked():
    assert State().blocked() == []


# ---- Karo's field ----

def test_mic_then_send_and_send_becomes_stop(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr("karoptimus.shells.app.karo_view.engine_is_here", lambda: True)
    monkeypatch.setattr(app.control, "known_karo_model", lambda: ("x", "x"))
    app.control.show("karo")
    face = app.faces["karo"]
    row = next(one for one in inside(face.foot) if isinstance(one, ft.Row) and face.words in one.controls)
    assert row.controls == [face.attach, face.words, face.mic.line, face.mic.face, face.send, face.halt]
    app.sync()
    assert face.send.visible and face.send.disabled and not face.halt.visible
    face.words.value = "How is it?"
    app.sync()
    assert not face.send.disabled
    app.control.state.asking = True
    app.sync()
    assert face.halt.visible and not face.send.visible
    app.control.state.asking = False


def test_the_fact_is_there_before_the_first_word(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app.control, "_new_session", Talk)
    monkeypatch.setattr(app.control, "karo_model", lambda: ("x", "x"))
    seen = []

    async def look():
        seen.append(app.control.state.chat[-1])
    monkeypatch.setattr(app.control.desk, "free_all", look)
    asyncio.run(app.control.ask("How hot was it?"))
    assert seen[0].pill == "Processor peak: 97 °C" == app.control.state.chat[-1].pill
    face, state = app.faces["karo"], app.control.state
    state.asking = True
    state.chat[-1] = line = Line("karo", "", pill="Processor peak: 97 °C")
    assert "Processor peak" in words(face._line(line)) and "Reading your report…" in words(face._line(line))
    line.text = "It was"
    assert "Writing…" in words(face._line(line))
    state.asking = False
    assert "Writing…" not in words(face._line(line))


@pytest.mark.parametrize("width, row", [(320, 2), (390, 3), (768, 3), (1200, 6)])
def test_the_names_of_the_rings_have_room(app, width, row):  # noqa: F811
    resize(app, width, 900)
    app.faces["result"].sync()
    assert {one.col for one in app.faces["result"].rings.controls} == {12 // row}
