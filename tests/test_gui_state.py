"""The window without a window: its state, its buttons and its jobs. Nothing in here draws anything."""

import ast
import asyncio
import json
import os
import re
import subprocess
import sys
import time
import uuid
from functools import partial
from types import SimpleNamespace

import flet as ft
import pytest
from conftest import ROOT

from karoptimus.contracts.types import Mode
from karoptimus.engine import gpu_lease, reference, spill
from karoptimus.engine.bundle import BundleError, replay
from karoptimus.karo import voice
from karoptimus.karo.worker import WorkerDied
from karoptimus.runtime.cancel import CancellationToken
from karoptimus.shells.app import settings, space, theme
from karoptimus.shells.app.control import Busy, Control
from karoptimus.shells.app.jobs import CANCELLED, Job, Mailbox
from karoptimus.shells.app.library import Getting, Library
from karoptimus.shells.app.main import App
from karoptimus.shells.app.state import LEVELS, MODELS, THREAD, State, Working

# A stand-in for the command line. It says what the real one says, and ends when its input ends. With "until" it goes on
# only when that file is there, so a test can look at a run that isn't over yet, on a slow machine too.
PRETEND = """
import json, shutil, sys, threading, time, os
how = dict(word.partition("=")[::2] for word in sys.argv[1].split("|"))
def tell(**letter): print(json.dumps(letter), file=sys.stderr, flush=True)
def gone():
    sys.stdin.read()
    os._exit(130)
threading.Thread(target=gone, daemon=True).start()
tell(kind="say", text="Planting the four faults")
tell(kind="detector", caught=4, of=4)
tell(kind="machine", facts={"cpu": "Pretend", "cpu_max_c": 100, "gpu": None, "gpu_max_c": None})
tell(kind="test", test_id="GPU-01", name="Graphics math accuracy (silent error check)", place=3, of=14)
tell(kind="telemetry", devices={"gpu0": {"temp_c": 61.4, "power_w": 90, "clock_mhz": 1700, "throttle": ["THERMAL"]}},
     expected={"gpu0": {"temp_c": "ideal ≤ 82 °C"}})
tell(kind="measured", test_id="AI-01", values={"tok_s": 500.0, "forecast_tok_s": 480.0}, expected={})
print("a driver talks", file=sys.stderr, flush=True)
if "wait" in sys.argv[1]: time.sleep(60)
if "broken" in sys.argv[1]:
    print("karoptimus: ValueError: it broke", file=sys.stderr)
    sys.exit(4)
while "until" in how and not os.path.exists(how["until"]): time.sleep(0.005)
if "--bundle" in sys.argv: shutil.copyfile(how["demo"], sys.argv[sys.argv.index("--bundle") + 1])
print(json.dumps({"pretend": True, "arguments": sys.argv[2:]}))
"""


def pretend(how: str) -> tuple[str, ...]:
    return sys.executable, "-c", PRETEND, how


@pytest.fixture
def demo(demo_bundle, tmp_path):
    path = tmp_path / "demo.zip"
    path.write_bytes(demo_bundle)
    return path


def window_of(tmp_path, demo, **more) -> Control:
    """On the machine of the demo report, with an engine for everything."""
    return Control(tmp_path / "runs", pretend(f"demo={demo}"), tmp_path / "models", free_card_gb=lambda: 12.0,
                   machine_id=replay(demo.read_bytes()).report["machine"]["id"],
                   library=partial(Library, runs=lambda modality: True),
                   look_at_ram=lambda gb_s: spill.RamLook(16.0, 64.0), **more)


@pytest.fixture
def window(tmp_path, demo):
    made = window_of(tmp_path, demo)
    yield made
    made.close()


def until_done(window: Control) -> None:
    end = time.monotonic() + 30
    while window.state.working and time.monotonic() < end:
        window.deliver()
        time.sleep(0.01)
    assert window.state.working is None


# ---- The mailbox ----

def test_the_mailbox_never_grows_and_never_loses_a_result():
    mail = Mailbox(most=10)
    for number in range(1000):
        mail.put({"kind": "telemetry", "job": 1, "devices": {"gpu0": {"temp_c": number}}})
        mail.put({"kind": "say", "job": 1, "text": str(number)})
        mail.put({"kind": "piece", "text": "a"})
    mail.put({"kind": "done", "job": 1})
    letters = mail.take()
    assert len(letters) <= 10 and letters[-1]["kind"] == "done" and len(mail) == 0
    assert next(letter for letter in letters if letter["kind"] == "piece")["text"]


def test_a_newer_reading_replaces_the_older_one():
    mail = Mailbox()
    mail.put({"kind": "telemetry", "job": 1, "devices": {"gpu0": {"temp_c": 50}}})
    mail.put({"kind": "telemetry", "job": 1, "devices": {"gpu0": {"temp_c": 60}}})
    mail.put({"kind": "piece", "text": "Hel"})
    mail.put({"kind": "piece", "text": "lo"})
    assert mail.take() == [{"kind": "telemetry", "job": 1, "devices": {"gpu0": {"temp_c": 60}}},
                           {"kind": "piece", "text": "Hello"}]


# ---- A run ----

def test_a_run_shows_its_progress_and_ends_in_the_report(window, demo, tmp_path):
    window._command = pretend(f"demo={demo}|until={tmp_path / 'seen'}")
    asyncio.run(window.run("l1"))
    state, seen = window.state, None
    assert (state.space, state.view) == ("health", "live") and state.working.level == "l1"
    assert state.working.step == "Getting ready…" and window.library.paused
    end = time.monotonic() + 30
    while state.working and time.monotonic() < end:
        window.deliver()
        if state.working and state.working.measured:
            seen = state.working
            assert seen.detector == (4, 4) and round(seen.share, 3) == 0.214
            assert seen.step == "Checking the graphics chip…"
            assert [zone.actual_text for zone in seen.zones()] == ["61 °C", "500 tok/s"]
            assert seen.test == "Graphics math accuracy (silent error check)"
            (tmp_path / "seen").touch()
        time.sleep(0.001)
    assert seen and state.view == "result" and state.report["run"]["level"] == "L3_SOAK" and not state.message
    assert state.bundle.parent.name == "runs" and state.is_mine and not window.library.paused


def test_only_one_thing_at_a_time(window):
    window._command = pretend("wait")
    asyncio.run(window.run("l1"))
    for second in (window.run("l3"), window.pulse(), window.ask("Hello?")):
        with pytest.raises((Busy, ValueError)):      # Karo has no report yet, which it says first
            asyncio.run(second)
    assert "health check is running" in window._taken()


def test_cancel_ends_the_process_and_judges_nothing(window):
    window._command = pretend("wait")
    asyncio.run(window.run("l1", then_studio=True))
    process = window._job._process
    window.cancel()
    window.cancel()         # twice does no harm
    assert window.state.working.cancelling
    until_done(window)
    assert process.poll() is not None and window.state.view == "idle" and window.state.report is None
    assert "Nothing was judged" in window.state.message and window.state.then_studio is False


def test_an_error_becomes_a_sentence(window):
    window._command = pretend("broken")
    asyncio.run(window.run("l1"))
    until_done(window)
    assert "it broke" in window.state.message and window.state.report is None and window.state.view == "idle"
    assert "ValueError" not in window.state.message and "ValueError" in window.state.trouble


def test_what_a_test_asks_of_the_person_stays_until_the_next_test(window):
    working = window.state.working = Working("run", "Power", number=3)

    def news(kind: str, **more) -> str:
        window.mail.put({"kind": kind, "job": 3, **more})
        window.deliver()
        return working.asked
    assert not news("say", text="Planting the four faults") and not news("say", text="PWR-05   Plug pulled (by hand)")
    assert not news("test", test_id="PWR-05", name="Plug pulled (by hand)", place=0, of=2)
    assert news("say", text="Please pull the plug within 60 s") == "Please pull the plug within 60 s"
    assert news("telemetry", devices={}) and news("say", text="PWR-02   Charger keeps up")
    assert not news("test", test_id="PWR-02", name="Charger keeps up", place=1, of=2)


def test_news_of_an_older_job_are_ignored(window):
    window.state.working = Working("run", "Quick check", number=7)
    window.mail.put({"kind": "test", "job": 6, "test_id": "GPU-01", "name": "x", "place": 1, "of": 2})
    window.mail.put({"kind": "done", "job": 6, "code": 0, "result": {}, "error": ""})
    window.mail.put({"kind": "something new", "job": 7})
    assert window.deliver() and window.state.working.of == 0
    window.state.working = None


def test_closing_the_window_ends_the_run(tmp_path):
    window = Control(tmp_path, pretend("wait"), tmp_path)
    asyncio.run(window.run("l1"))
    process = window._job._process
    window.close()
    assert process.poll() is not None


def test_the_levels_are_those_of_the_catalog(catalog):
    assert {level.name for level in LEVELS} == set(catalog["levels"]) - {"PULSE"}
    assert [bool(level.warning) for level in LEVELS] == [False, False, True, True]


# ---- The report ----

def test_the_table_has_a_search_and_a_filter(window, demo):
    window.open(demo)
    state = window.state
    assert len(state.tests()) == sum(state.counts().values()) == len(state.report["tests"]) > 60
    state.words = "cooling"
    assert "COOL" in {test["id"].split("-")[0] for test in state.tests()}
    state.words = " gemm "
    assert {test["id"] for test in state.tests()} == {"GPU-01", "GPU-02"}
    state.words, state.only_status = "", "NOT_CHECKED"
    assert {test["status"] for test in state.tests()} == {"NOT_CHECKED"}
    assert State().tests() == [] and State().rings() == [] and State().cards() == []


def test_a_changed_bundle_is_not_shown(window, demo, tmp_path):
    data = bytearray(demo.read_bytes())
    data[len(data) // 2] ^= 1
    (tmp_path / "bad.zip").write_bytes(data)
    with pytest.raises(BundleError):
        window.open(tmp_path / "bad.zip")
    assert window.state.report is None


def test_export_and_page(window, demo, tmp_path):
    window.open(demo)
    assert window.export(tmp_path / "mine").read_bytes() == demo.read_bytes()
    page = window.page()
    assert page.name == "demo.html" and b"SYNTHETIC" in page.read_bytes()


def test_a_note_comes_with_its_next_steps(window, demo):
    window.open(demo)
    noted = next(test for test in window.state.report["tests"] if test["status"] == "OK")
    assert window.next_steps() is None or window.next_steps()[0].startswith("KO-")
    noted["status"] = "NOTE"
    code, told = window.next_steps()
    assert code.startswith("KO-") and told["next"]


# ---- Which AI ----

def test_a_whole_check_of_this_machine_says_which_ai_fits(window, demo):
    window.find_ai()
    assert window.found is None and window.library.three(window.found) == []
    window.open(demo)
    assert window.state.is_mine and window.found["candidates"]
    assert {one["kind"] for one in window.found["companions"]} == {"image", "audio", "video", "embed"}


def test_the_report_of_a_friend_says_nothing_about_this_machine(window, demo):
    window.store.local_machine_id = str(uuid.uuid4())
    window.open(demo)
    assert window.state.report and not window.state.is_mine and window.found is None


def test_the_models_without_refusals_are_off_until_asked_for_and_then_stay(window, demo):
    def shown():
        return [one["model"] for one in window.found["candidates"] if one.get("unfiltered")]
    window.open(demo)
    assert not window.state.unfiltered and not shown()
    window.set_unfiltered(True)
    assert len(shown()) == 11 and window._unfiltered.read_text().startswith("Models without refusals are shown.")
    window.set_unfiltered(False)
    assert not shown() and not window._unfiltered.exists()


def test_the_three_spaces(window, demo):
    window.show("studio")
    assert window.state.space == "studio" and window.found is None and not window.state.message
    window.open(demo)
    window.show_mine()
    assert (window.state.space, window.state.view) == ("health", "result")
    window.show("karo")
    window.show("health")
    assert window.state.view == "result"        # the report is still there
    window.show("health")
    assert window.state.view == "idle"          # tapped again, it leads to the button
    with pytest.raises(ValueError):
        window.show("match")


def test_the_back_key_of_a_phone(window):
    assert window.back()
    window.show("studio")
    window.state.studio = MODELS
    assert not window.back() and window.state.studio == THREAD
    assert not window.back() and window.state.space == "health" and window.back()
    asyncio.run(window.run("l1"))
    assert not window.back() and window.state.view == "live" and "is running" in window.state.message
    until_done(window)


def test_the_last_report_is_there_again(window, demo):
    asyncio.run(window.open_latest())
    assert window.state.report is None
    window._folder.mkdir(parents=True, exist_ok=True)
    whole, broken = window._folder / "l1_1.zip", window._folder / "l1_2.zip"
    whole.write_bytes(demo.read_bytes())
    broken.write_bytes(demo.read_bytes()[:500])
    os.utime(whole, (1_000_000, 1_000_000))
    asyncio.run(window.open_latest())
    assert window.state.bundle == whole and window.state.view == "idle" and window.state.mine


def test_the_quick_check_goes_on_to_the_ai(window):
    asyncio.run(window.run("l1", then_studio=True))
    until_done(window)
    assert window.state.space == "studio" and window.found


def test_pulse_keeps_the_screen_and_knows_the_parts(window):
    asyncio.run(window.pulse())
    window.state.space = "karo"
    until_done(window)
    assert window.state.pulse["pretend"] and window.state.space == "karo" and window.state.report
    before = window.state.opened
    asyncio.run(window.pulse())
    until_done(window)
    assert window.state.opened is before        # an open report stays open
    assert window.part_named("COOL") == "Cooling" and window.part_named("VRAM") == "Graphics memory"


# ---- Karo ----

class Arbiter:
    def __init__(self):
        self.pid, self.unloaded = None, 0

    def held_gb(self):
        return 4.1 if self.pid else 0.0

    def unload(self):
        self.pid, self.unloaded = None, self.unloaded + 1
        return 0.0

    terminate = unload


class Talk:
    """A session without a model."""
    made = []

    def __init__(self, opened, path, watch_me):
        self.arbiter, self.closed, self.tone, self.tones = Arbiter(), False, "", []
        Talk.made.append(self)

    def bind(self, question):
        return type("Bound", (), {"fact_pill": "Processor peak: 97 °C"})()

    def ask(self, question, say):
        if question == "die":
            raise WorkerDied("Karo's worker ended")
        self.arbiter.pid = 1
        self.tones.append(self.tone)
        for piece in ("All ", "fine."):
            say(piece)
        return type("Reply", (), {"text": "All fine.", "warning": lambda self: None})()

    def proof(self):
        return type("Proof", (), {"document": lambda self: {"status": "OK", "told": "0"}})()

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


@pytest.fixture
def karo(window, demo, monkeypatch, tmp_path):
    Talk.made = []
    window._new_session = Talk
    monkeypatch.setattr(window, "is_here", lambda name: tmp_path / name)
    window.open(demo)
    return window


def test_karo_answers_and_shows_the_proof(karo):
    assert karo.state.karo_gb == 0.0 and Talk.made == []        # nothing is loaded before the first question
    asyncio.run(karo.ask("  "))
    assert karo.state.chat == []
    asyncio.run(karo.ask("How is it?"))
    assert [(line.who, line.text) for line in karo.state.chat] == [("you", "How is it?"), ("karo", "All fine.")]
    assert karo.state.egress["status"] == "OK" and karo.state.karo_gb == 4.1 and not karo.state.asking
    assert karo.facts()[0] == reference.with_names(karo.state.report["verdict"]["line"])


def test_with_little_memory_karo_answers_from_the_facts_and_offers_no_model(karo, monkeypatch):
    monkeypatch.setattr(karo, "is_here", lambda name: None)
    karo._ram_gb = 3.8
    assert karo.facts_only and karo.known_karo_model()[0] not in karo.missing()
    asyncio.run(karo.ask("How is it?"))
    assert karo.state.chat[-1].text == "All fine." and Talk.made[0].ram_gb == 3.8 and Talk.made[0].store is karo.store


@pytest.mark.parametrize("kept", ["calm", "direct", "coach", "loud"])
def test_karo_has_one_voice_whatever_an_older_version_kept(karo, kept):
    """Version 1.2.4 had three to choose from. Its file must not bring back a voice that's gone, nor stop the window."""
    (karo._folder.parent / "karo.json").write_text(f'{{"tone": "{kept}"}}', encoding="utf-8")
    again = Control(folder=karo._folder)
    assert again.state.tone == "alfred" and not hasattr(again, "set_tone")
    asyncio.run(karo.ask("How is it?"))
    assert Talk.made[0].tones == ["alfred"] and not karo.state.speaking


def test_the_button_frees_the_card(karo):
    asyncio.run(karo.ask("How is it?"))
    asyncio.run(karo.unload())
    assert karo.state.karo_gb == 0.0 and Talk.made[0].arbiter.unloaded == 1


def test_an_idle_karo_that_went_by_itself_is_noticed(karo):
    asyncio.run(karo.ask("How is it?"))
    Talk.made[0].arbiter.pid = None
    karo.look_at_karo()
    assert karo.state.karo_gb == 0.0


def test_a_run_ends_karo_first(karo):
    asyncio.run(karo.ask("How is it?"))
    asyncio.run(karo.run("l1"))
    assert Talk.made[0].arbiter.unloaded == 1
    until_done(karo)
    assert Talk.made[0].closed      # another report, another conversation


def test_a_dead_worker_becomes_a_line(karo):
    asyncio.run(karo.ask("die"))
    assert karo.state.chat[-1].who == "note" and not karo.state.asking


def test_without_the_model_karo_says_so(window, demo):
    window.open(demo)
    asyncio.run(window.ask("How is it?"))
    assert "isn't here yet" in window.state.chat[-1].text
    assert window.known_karo_model()[0].startswith("qwen3-4b")


# ---- The real command line behind it ----

def test_the_live_lines_of_the_command_line(tmp_path):
    """`--live` with a command that needs no card. The end of the input stops it."""
    letters = []
    job = Job(["setup", "--report", str(tmp_path / "none.zip")], letters.append)
    job.wait(30)
    assert letters[-1]["kind"] == "done" and letters[-1]["code"] == 4
    assert letters[-1]["result"] == {"error": letters[-1]["result"]["error"]}


def test_the_end_of_the_input_is_a_ctrl_c(tmp_path):
    code = ("import time\nfrom karoptimus.shells import cli as main\n"
            "main.set_up = lambda arguments: (arguments.lines.say('ready'), time.sleep(60))\nmain.entry()")
    with subprocess.Popen([sys.executable, "-c", code, "setup", "--report", "x", "--live"], stdin=subprocess.PIPE,
                          stderr=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        assert json.loads(process.stderr.readline()) == {"kind": "say", "text": "ready"}
        process.stdin.close()
        assert process.wait(20) == CANCELLED
        assert "Nothing was judged" in process.stderr.read()


def test_a_lesson_needs_no_model_and_starts_nothing(window, demo):
    with pytest.raises(ValueError):
        window.teach("map")
    window.open(demo)
    asyncio.run(window.ask("draw my system map"))       # the words of a button, typed by hand
    you, karo = window.state.chat
    assert you.text == "Draw my map" and karo.lesson.stations and not window.state.asking
    assert window._talk is None


# ---- The first day ----

def test_a_new_person_is_welcomed_once(window, demo):
    assert window.state.first_time and not window.state.message and window.state.report is None
    window.open(demo)
    assert not window.state.first_time


def test_the_background_checks_are_off_and_stay_as_chosen(tmp_path):
    asked = []

    class Timers:
        def add(self, job, when):
            asked.append((job, when))

        def remove(self, job):
            asked.append((job, None))
    window = Control(tmp_path / "runs", timers=Timers)
    assert window.state.schedule.on == {} and not window.what_is_due()
    asyncio.run(window.set_schedule(pulse="2x-daily"))
    asyncio.run(window.set_schedule(notify="every", battery_ok=True))
    assert asked[0] == ("pulse", "2x-daily") and window.state.schedule.battery_ok and not window.state.scheduling
    assert window.what_is_due().startswith("Due now, as you asked: Pulse")
    assert Control(tmp_path / "runs", timers=Timers).state.schedule == window.state.schedule
    asyncio.run(window.set_schedule(pulse="off"))
    assert asked[-1] == ("pulse", None) and window.state.schedule.on == {}
    window.close()


def test_a_system_that_refuses_a_timer_leaves_the_window_usable(tmp_path):
    from karoptimus.engine import scheduler

    class Timers:
        def add(self, job, when):
            raise scheduler.Unsupported("no timers here")

        def remove(self, job):
            return False
    window = Control(tmp_path / "runs", timers=Timers)
    with pytest.raises(RuntimeError, match="no timers here"):
        asyncio.run(window.set_schedule(quick="weekly"))
    assert window.state.schedule.on == {} and not window.state.scheduling
    window.close()


# ---- The rules for the window's code ----

def test_only_the_drawing_files_know_flet():
    for file in (ROOT / "karoptimus/shells/app").glob("*.py"):
        names = {name.name.split(".")[0] for node in ast.walk(ast.parse(file.read_text(encoding="utf-8")))
                 if isinstance(node, ast.Import) for name in node.names}
        assert ("flet" in names) == (file.name in ("main.py", "theme.py", "space.py", "health.py", "studio.py",
                                                   "karo_view.py", "settings.py", "lessons.py", "awake.py",
                                                   "calibration.py", "microphone.py", "status.py",
                                                   "models_view.py", "fleet_view.py")), file.name


def test_no_old_flet_and_no_blocking():
    text = "\n".join(file.read_text(encoding="utf-8") for file in (ROOT / "karoptimus/shells/app").glob("*.py"))
    for old in ("ft.app(", "ElevatedButton", "InputBorder.NONE", "InputBorder.OUTLINE", "time.sleep(", "on_result"):
        assert old not in text, old
    assert "ft.run(main, before_main=configure_page, no_cdn=True)" in text


# ---- Words for people who don't know the tests ----

def test_an_exported_report_names_no_program(window, demo_bundle, tmp_path, monkeypatch):
    """The switch is on from the beginning. The copy replays, and only the names are gone."""
    from test_runner import Machine

    from karoptimus.adapters.base import Found, Measurement, metric
    from karoptimus.engine import bundle, runner
    from karoptimus.engine.history import History

    def room(free: float, told: str) -> Measurement:
        return Measurement([metric("headroom_gb", free - 2, "GB"), metric("free_gb", free, "GB"),
                            metric("needed_gb", 2.0, "GB"), metric("filled_gb", 2.0, "GB")], 1, told, simulated=True)
    told = "2.0 GB really filled; also on the card: a, secret 9.9 game 2.3 GB, other-app 0.4 GB"
    machine = Machine({"VRAM-01": Found(room(1.0, "planted"), room(9.0, told))})
    done = runner.run(machine, "L2_PART", "Graphics memory", only=["VRAM-01"], history=History(tmp_path / "h.db"),
                      page=True)
    path = tmp_path / "named.zip"
    path.write_bytes(done.data)
    window.open(path)
    shared = window.export(tmp_path / "shared").read_bytes()
    assert b"secret" in done.data and b"secret" not in shared and b"other-app" not in shared
    again = bundle.replay(shared)
    assert again.difference is None and again.sha256 == done.replay.sha256
    assert again.report["tests"][0]["coverage"].endswith("on the card: a program 2.3 GB, a program 0.4 GB")
    assert b"other-app" not in window.page_to_share() and b"other-app" in window.page().read_bytes()
    window.state.hide_programs = False
    assert window.export(tmp_path / "whole").read_bytes() == done.data


def test_each_note_gets_its_own_advice(window, demo):
    window.open(demo)
    state, tests = window.state, window.state.report["tests"]
    for test in tests:
        test["status"] = "OK" if test["status"] == "NOTE" else test["status"]
    state.report["verdict"]["status"] = "OK"
    assert window.to_do() == [] and state.headline()[0].startswith("Example: your ") and "healthy and ready for" in \
        state.headline()[0]
    first, second = [test for test in tests if test["status"] == "OK"][:2]
    first["status"] = state.report["verdict"]["status"] = "NOTE"
    assert "works, with 1 thing worth a look." in state.headline()[0]
    second["status"] = "FAIL"
    state.report["verdict"]["status"] = "FAIL"
    assert [test["id"] for test, _ in window.to_do()] == [second["id"], first["id"]]
    assert all(told["next"] and test["name"] for test, told in window.to_do())
    assert "1 hardware issue needs attention before running AI." in state.headline()[0]
    state.report["verdict"]["status"] = "NOT_CHECKED"
    assert "can't tell" in state.headline()[0]


CODE = re.compile(r"\b(KO-)?[A-Z]{3,5}-\d\d\b")


def words_of(control) -> list[str]:
    """Every text of a control and of what it holds, in the order of the screen."""
    found = [getattr(control, "value", None)] if isinstance(control, ft.Text) else []
    for name in ("title", "subtitle", "leading", "content", "controls", "actions"):
        inside = getattr(control, name, None)
        for one in inside if isinstance(inside, list) else [inside]:
            if isinstance(one, ft.Control):
                found += words_of(one)
            elif isinstance(one, str):
                found.append(one)
    return [one for one in found if one]


def test_the_first_words_of_a_result_hold_no_code(window, demo):
    window.open(demo)
    before = json.dumps(window.state.report["verdict"], sort_keys=True)
    headline, behind = window.state.headline()
    assert not CODE.search(headline + behind) and "note" not in headline and "FAIL" not in headline
    assert behind.endswith(" · 4/4 self-tests verified") and "none failed" in behind
    assert json.dumps(window.state.report["verdict"], sort_keys=True) == before


def test_a_finding_shows_what_was_measured_and_the_whole_proof_below(window, demo):
    window.open(demo)
    app = SimpleNamespace(control=window, close_sheet=lambda *_: None)
    test, told = window.to_do()[0]
    sheet = settings.advice(app, test, told)
    rows = sheet.content.content.controls
    folded = [one for one in rows if isinstance(one, ft.ExpansionTile)]
    assert len(folded) == 1 and folded[0].title.value == "Engineering Breakdown"
    assert folded[0].subtitle.value == "Raw telemetry, thresholds & fault-proof trace"
    above = "\n".join(text for one in rows if one is not folded[0] for text in words_of(one))
    assert "Measured in this check" in above and "GB free on the card" in above and "Expected: " in above
    assert not CODE.search(above) and told["means"] in above
    below = "\n".join(words_of(folded[0]))
    assert all(metric["name"] in below and str(metric["value"]) in below for metric in test["metrics"])
    for wanted in (f"{test['id']} · {test['part']}", "RUN:FULL", "caught before this verdict", "4/4 planted faults",
                   test["coverage"], window.state.report["verdict"]["line"], "karoptimus replay"):
        assert wanted in below, wanted


def test_the_line_for_the_missing_engine_is_the_one_of_the_install_page():
    from karoptimus.shells.app.control import install_line
    page = (ROOT / "docs" / "INSTALL.md").read_text(encoding="utf-8")
    for system in ("linux", "windows", "macos"):
        line = install_line(system).replace(" --force", "")
        start, _, address = line.partition(" @ ")
        assert start in page and address.startswith("https://github.com/TheMLEngineer/karoptimus/releases/download/v")


def test_the_window_is_dark_until_somebody_wants_it_light(window, demo, tmp_path):
    assert window.state.light is False
    window.set_light(True)
    again = window_of(tmp_path, demo)
    try:
        assert again.state.light is True and again.state.offline is False       # each switch has a file of its own
        again.set_light(False)
        assert not (tmp_path / "light").exists()
    finally:
        again.close()


# ---- The first setup, the badge and the memory ----

class Line:
    """A connection that somebody pays for, or not. Every fetch is only written down."""

    def __init__(self, window, monkeypatch, costs=False):
        self.costs, self.asked, self.window = costs, [], window
        window._metered = lambda: self.costs
        monkeypatch.setattr(window.library, "get", lambda name, metered_ok=False: self.asked.append((name, metered_ok)))
        monkeypatch.setattr("karoptimus.shells.app.control.enough_for", lambda folder, size: self.no_room)
        self.no_room = None


@pytest.fixture
def line(window, monkeypatch):
    return Line(window, monkeypatch)


def test_the_first_setup_fetches_karos_parts_without_a_question(window, line):
    wanted = window.missing()
    assert window.known_karo_model()[0] in wanted and voice.NAME in wanted
    window.set_up()
    assert line.asked == [(name, False) for name in wanted] and not window.state.setup_waits


def test_the_first_setup_waits_on_mobile_data_until_somebody_says_yes(window, line):
    line.costs = True
    window.set_up()
    assert not line.asked and window.state.setup_waits
    window.set_up(metered_ok=True)
    assert line.asked and all(agreed for _, agreed in line.asked) and not window.state.setup_waits


@pytest.mark.parametrize("why", ["offline", "no room"])
def test_the_first_setup_does_nothing_offline_or_without_room(window, line, why):
    window.state.offline, line.no_room = why == "offline", "too little room" if why == "no room" else None
    window.set_up()
    assert not line.asked and not window.state.setup_waits and not window.state.message


def test_what_somebody_cancelled_never_comes_back_by_itself(window, line):
    window.cancel_get(voice.NAME)
    assert voice.NAME not in window.missing()
    window.set_up()
    assert voice.NAME not in [name for name, _ in line.asked]
    window.get(voice.NAME)                      # until the person asks for it
    assert voice.NAME in window.missing()


def test_the_badge_says_setup_first_and_zero_bytes_afterwards(window):
    badge = space.Shield()
    window._kit = {"mind": 900, "voice": 100}
    mind, ear = Getting("mind", "Mind", at=450, size=900), Getting("voice", "Voice")
    window.library.queue[:] = [mind, ear]
    badge.show(window.fetching(), None, "Karo")
    assert badge.words.value == "Setting up your experience… 45%" and badge.words.color == theme.ACCENT
    window.library.queue[:] = [ear]             # the first one is here, so the number never goes back
    badge.show(window.fetching(), None, "Karo")
    assert badge.words.value == "Setting up your experience… 90%"
    window.library.queue.clear()
    badge.show(window.fetching(), None, "Karo")
    assert badge.words.value == "0 bytes sent online" and badge.words.color == theme.GOOD
    window.library.queue[:] = [Getting("other", "Other", at=1, size=4)]     # a model that somebody wanted
    badge.show(window.fetching(), None, "Karo")
    assert badge.words.value == "Downloading… 25%"
    window.library.queue.clear()
    badge.show(None, {"status": "FAIL", "told": "1"}, "Karo")
    assert "NIC-05" in badge.words.value and badge.words.color == theme.BAD


def test_good_news_goes_by_itself_and_only_trouble_stays(window):
    name = window.known_karo_model()[0]
    window.mail.put({"kind": "got", "name": name, "status": "ok", "detail": ""})
    window.mail.put({"kind": "got", "name": voice.NAME, "status": "ok", "detail": ""})
    window.deliver()
    assert len(window.state.toasts) == 2 and window.state.toasts[1] == "Karo's voice is ready."
    assert window.state.message == ""
    window.mail.put({"kind": "got", "name": name, "status": "corrupt", "detail": ""})
    window.deliver()
    assert "damaged" in window.state.message and len(window.state.toasts) == 2
    assert name not in window.missing()         # a file that arrives damaged isn't fetched every minute


def app_of(window) -> tuple[App, list]:
    app, began = App.__new__(App), []
    app.control, app.page = window, SimpleNamespace(run_task=lambda action, *more: began.append(action))
    app.run = lambda action, *more: began.append(action)
    app.sync = lambda: None
    return app, began


@pytest.mark.parametrize("gone", [ft.AppLifecycleState.HIDE, ft.AppLifecycleState.PAUSE, ft.AppLifecycleState.DETACH])
def test_leaving_the_app_frees_karo_and_the_studio(karo, gone):
    app, began = app_of(karo)
    asyncio.run(karo.ask("Is it fine?"))
    tab = SimpleNamespace(name="chat", busy=False, loaded=True, held_gb=3.0, stopped=False,
                          room=SimpleNamespace(arbiter=Arbiter(), close=lambda: None))
    tab.room.arbiter.pid, tab.room.free = 7, tab.room.arbiter.unload
    karo.desk.tabs.append(tab)
    app.leave(SimpleNamespace(state=gone))
    assert began == [karo.put_away]
    asyncio.run(began[0]())
    assert karo.state.karo_gb == 0.0 and Talk.made[0].arbiter.pid is None and tab.room.arbiter.pid is None


def test_a_phone_ends_an_answer_that_is_being_written(karo):
    stopped = []
    token = karo.session.enter(Mode.AI, "Karo", CancellationToken(lambda: (stopped.append(True), karo.session.leave(
        token))))
    asyncio.run(karo.put_away())
    assert stopped and karo.session.mode is Mode.IDLE and "memory given back" in karo.debug_trace()


def test_the_window_begins_without_one_byte_from_the_network(window, line, monkeypatch):
    app, began = app_of(window)
    app.sets_up, app.page = True, SimpleNamespace(run_task=lambda task, *more: began.append(task))
    monkeypatch.setattr(window.talk, "look", lambda: None)
    asyncio.run(app.begin())
    assert not line.asked and not began
    app.go("karo")                              # the first tap on Karo is the yes
    assert began == [app.set_up]
    asyncio.run(app.set_up())
    assert line.asked


def test_the_engineering_proof_counts_the_memory_of_the_ais(karo):
    assert "right now: 0 MB." in karo.idle_told() and "120 quiet seconds" in karo.idle_told()
    asyncio.run(karo.ask("Is it fine?"))
    assert "right now: 4.1 GB." in karo.idle_told()
    asyncio.run(karo.put_away())
    assert "right now: 0 MB." in karo.idle_told()


def test_going_from_karo_to_health_frees_him_unless_he_is_talking(karo):
    app, began = app_of(karo)
    karo.state.space, karo.state.asking = "karo", True
    app.go("health")
    assert not began
    karo.state.space, karo.state.asking = "karo", False
    app.go("studio")
    assert not began
    karo.state.space = "karo"
    app.go("health")
    assert began == [karo.unload]


def test_no_button_asks_a_person_to_free_memory():
    for file in (ROOT / "karoptimus/shells/app").glob("*.py"):
        assert not re.search(r"Free (GPU |\{.*\})?Memory", file.read_text(encoding="utf-8")), file.name
    assert gpu_lease.IDLE_S == 120.0
