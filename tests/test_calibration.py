"""The card that asks for a report by hand and for a star: where it may stand, what it hands over, and that it goes."""

import asyncio
import json
import os
import subprocess
import zipfile
from pathlib import Path

import pytest
from conftest import ROOT
from test_gui_state import demo, window, window_of  # noqa: F401

from karoptimus.adapters import here
from karoptimus.adapters.shared import reveal
from karoptimus.engine import bundle, diagnostics
from karoptimus.shells.app import asking, main
from karoptimus.shells.app.main import App


def went_well(window, demo) -> None:  # noqa: F811
    """The demo has made-up values and planted troubles. This is how it looks to the window after a good real run."""
    window.open(demo)
    for test in window.state.mine.report["tests"]:
        test.update(adapter="linux", status="OK")


class Tab:
    name = "qwen3-14b-q4_k_m"

    def __init__(self, tok_s: float | None):
        self.room = type("Room", (), {"turns": [type("Turn", (), {"tok_s": tok_s})()]})


def test_it_asks_after_a_good_run_of_this_machine_and_never_again_once_closed(window, tmp_path, demo):  # noqa: F811
    assert window.state.asks and not window.may_ask             # nothing has gone well yet
    went_well(window, demo)
    assert window.may_ask and window.state.is_mine
    window.stop_asking(now=True)
    assert not window.may_ask
    again = window_of(tmp_path, demo)
    went_well(again, demo)
    assert not again.may_ask, "a new start of the window asks again"
    again.close()


def test_the_card_stays_for_today_after_a_star(window, tmp_path, demo):  # noqa: F811
    """Somebody who gave a star may still want to share. Tomorrow nobody asks."""
    went_well(window, demo)
    window.stop_asking()
    assert window.may_ask and not window_of(tmp_path, demo).state.asks


@pytest.mark.parametrize("change", [{"status": "FAIL"}, {"adapter": "SYNTHETIC"}])
def test_no_praise_after_a_fail_and_none_for_made_up_values(window, demo, change):  # noqa: F811
    went_well(window, demo)
    window.state.mine.report["tests"][3].update(change)
    assert not window.may_ask


def test_a_report_of_a_friend_asks_for_nothing(tmp_path, demo):  # noqa: F811
    other = window_of(tmp_path, demo)
    other.store.local_machine_id = "another machine"
    other.open(demo)
    assert not other.may_ask and not other.state.is_mine
    other.close()


@pytest.mark.parametrize("tok_s, told", [(None, ""), (4.2, ""), (10.9, ""), (48.0, Tab.name)])
def test_only_the_first_quick_answer_counts(window, tmp_path, tok_s, told, demo):  # noqa: F811
    window.answered(Tab(tok_s))
    assert window.state.first_answer == told
    window.state.first_answer = ""
    window.answered(Tab(55.0))
    assert window.state.first_answer == ("" if told else Tab.name), "the second quick answer"


def test_the_handed_over_file_replays_and_names_nobody(window, tmp_path, monkeypatch, demo):  # noqa: F811
    went_well(window, demo)
    window.state.hide_programs = False                          # the switch for exports doesn't count here
    seen = []
    whole = bundle.without_program_names
    monkeypatch.setattr(bundle, "without_program_names", lambda data: seen.append(1) or whole(data))
    (tmp_path / "Downloads").mkdir()
    file = window.hand_over(asking.FILE, tmp_path / "Downloads")
    assert seen and file == tmp_path / "Downloads" / asking.FILE
    assert bundle.replay(file.read_bytes()).difference is None
    with zipfile.ZipFile(file) as opened:
        words = b"\n".join(opened.read(name) for name in opened.namelist()).decode("utf-8")
    assert not [name for name in (str(Path.home()), "/home/", "\\Users\\", os.uname().nodename if hasattr(os, "uname")
                                  else "no name") if name in words]
    assert window.hand_over(asking.FILE, None).parent.name == "to_share"
    assert window.hand_over(asking.FILE, tmp_path / "missing").parent.name == "to_share"


def test_the_words_promise_only_what_is_true():
    """Nothing is sent. The test of the handed over file shows that it names nobody."""
    assert "No names, paths, or serial numbers" in asking.RECEIPT and "Nothing sent automatically" in asking.RECEIPT
    assert asking.WHY == "Building the world's first open hardware-trust standard."
    assert asking.GROW == "Help grow the verified device library" and asking.BY_HAND == "Share Report"
    assert diagnostics.SHARE_HARDWARE == f"{diagnostics.REPOSITORY}/issues/new?template=hardware_report.md"
    source = "".join((ROOT / f"karoptimus/shells/app/{name}.py").read_text(encoding="utf-8")
                     for name in ("asking", "calibration"))
    assert not [word for word in ("urllib", "requests", "http.client", "socket") if word in source]
    assert not [word for word in ("donate", "tip jar", "sponsor", "buy") if word in source.lower()]


def test_the_app_counts_no_machines():
    for file in [*(ROOT / "karoptimus/shells/app").glob("*.py"), *(ROOT / "karoptimus/engine").glob("*.py")]:
        text = file.read_text(encoding="utf-8")
        assert "machines calibrated" not in text and "1 of 10" not in text and "By Hand)" not in text, file.name


def shared(window, demo, downloads, monkeypatch, phone=None, saves=True):  # noqa: F811
    """One tap on Share Report. Gives back what happened, in its order."""
    went_well(window, demo)
    app, did = App.__new__(App), []

    async def note(*what):
        did.append(what[0])
        return saves

    async def folder():
        return downloads
    app.control, app.downloads, app.browse, app.save = window, folder, note, note
    app.reveal = lambda file, system: did.append(file)
    monkeypatch.setattr(main, "ON_PHONE", phone is not None)
    monkeypatch.setattr(here, "share_sheet", lambda: lambda name, data, title: did.append(title) or phone)
    asyncio.run(app.share_by_hand())
    return did


def test_a_computer_saves_shows_the_folder_and_opens_the_page(window, demo, tmp_path, monkeypatch):  # noqa: F811
    did = shared(window, demo, tmp_path, monkeypatch)
    assert did == [tmp_path / asking.FILE, diagnostics.SHARE_HARDWARE]
    assert window.state.toasts == ["Saved in Downloads · Ready to attach"] and asking.FILE in window.state.shared


def test_a_phone_opens_its_own_share_sheet(window, demo, tmp_path, monkeypatch):  # noqa: F811
    assert shared(window, demo, tmp_path, monkeypatch, phone=True) == ["Share hardware report"]
    assert "Downloads/KarOptimus" in window.state.shared and window.state.toasts


@pytest.mark.parametrize("saves", [True, False])
def test_an_older_phone_asks_for_a_place_instead(window, demo, tmp_path, monkeypatch, saves):  # noqa: F811
    assert shared(window, demo, tmp_path, monkeypatch, phone=False, saves=saves) == ["Share hardware report",
                                                                                    asking.FILE]
    assert bool(window.state.toasts) is saves and bool(window.state.shared) is saves


def test_the_address_of_the_page_holds_nothing_about_the_machine():
    """Opening a page tells its server the whole address. So the chip isn't filled in for the person."""
    assert json.dumps(diagnostics.SHARE_HARDWARE).count("=") == 1


# ---- The file window ----

REPORT = Path(Path.cwd().anchor, "tmp", "a b", "report, new.zip")      # a whole path on each system


def test_the_ways_to_show_a_file():
    assert reveal.ways(REPORT, "macos") == [("open", "-R", str(REPORT))]
    first, second = reveal.ways(REPORT, "linux")
    assert first[-2].startswith("array:string:file:///") and first[-2].endswith("/tmp/a%20b/report%2C%20new.zip")
    assert second == ("xdg-open", str(REPORT.parent))
    assert reveal.ways(REPORT, "android") == []


def test_the_folder_opens_if_no_file_service_answers(monkeypatch):
    asked = []

    def run(line, **more):
        asked.append(line[0])
        assert more["shell"] is False and more["timeout"] == reveal.WAIT_S
        if line[0] == "dbus-send":
            raise FileNotFoundError
        return subprocess.CompletedProcess(line, 0)
    monkeypatch.setattr(subprocess, "run", run)
    assert reveal.show(REPORT, "linux") and asked == ["dbus-send", "xdg-open"]


def test_a_file_window_that_never_answers_is_no_trouble(monkeypatch):
    def run(line, **more):
        raise subprocess.TimeoutExpired(line, more["timeout"])
    monkeypatch.setattr(subprocess, "run", run)
    assert not reveal.show(REPORT, "linux") and not reveal.show(REPORT, "android")
