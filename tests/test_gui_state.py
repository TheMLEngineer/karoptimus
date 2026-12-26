"""The window without a window: its state, its buttons and its jobs. Nothing in here draws anything."""

import ast
import asyncio
import json
import os
import subprocess
import sys
import time

import pytest
from conftest import ROOT

from app_flet.control import Busy, Control
from app_flet.jobs import CANCELLED, Job, Mailbox
from app_flet.state import LEVELS, State, Working
from karoptimus.engine.bundle import BundleError
from karoptimus.karo.worker import WorkerDied

# A stand-in for the command line. It says what the real one says, and ends when its input ends.
PRETEND = """
import json, shutil, sys, threading, time, os
def tell(**letter): print(json.dumps(letter), file=sys.stderr, flush=True)
def gone():
    sys.stdin.read()
    os._exit(130)
threading.Thread(target=gone, daemon=True).start()
tell(kind="say", text="Planting the four faults")
tell(kind="detector", caught=4, of=4)
tell(kind="test", test_id="GPU-01", name="Checked GEMM", place=3, of=14)
tell(kind="telemetry", devices={"gpu0": {"temp_c": 61.4, "power_w": 90, "clock_mhz": 1700, "throttle": ["THERMAL"]}})
print("a driver talks", file=sys.stderr, flush=True)
if "wait" in sys.argv[1]: time.sleep(60)
if "broken" in sys.argv[1]:
    print("karoptimus: ValueError: it broke", file=sys.stderr)
    sys.exit(4)
if "--bundle" in sys.argv: shutil.copyfile(sys.argv[1].split("=")[1], sys.argv[sys.argv.index("--bundle") + 1])
print(json.dumps({"pretend": True, "arguments": sys.argv[2:]}))
"""


def pretend(how: str) -> tuple[str, ...]:
    return sys.executable, "-c", PRETEND, how


@pytest.fixture
def demo(demo_bundle, tmp_path):
    path = tmp_path / "demo.zip"
    path.write_bytes(demo_bundle)
    return path


@pytest.fixture
def window(tmp_path, demo):
    made = Control(tmp_path / "runs", pretend(f"demo={demo}"), tmp_path / "models", free_card_gb=lambda: 12.0)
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

def test_a_run_shows_its_progress_and_ends_in_the_report(window):
    asyncio.run(window.run("l1"))
    state, seen = window.state, None
    assert state.screen == "live" and state.working.level == "l1"
    end = time.monotonic() + 30
    while state.working and time.monotonic() < end:
        window.deliver()
        if state.working and state.working.readings:
            seen = state.working
            assert seen.detector == (4, 4) and seen.part == "Graphics compute" and round(seen.share, 3) == 0.214
            assert ("Graphics card", "61 °C") in state.strip()
            assert ("Graphics card", "slowed down: thermal") in state.strip()
        time.sleep(0.001)
    assert state.screen == "report" and state.report["run"]["level"] == "L3_SOAK" and not state.message
    assert state.bundle.parent.name == "runs"


def test_only_one_thing_at_a_time(window):
    window._command = pretend("wait")
    asyncio.run(window.run("l1"))
    for second in (window.run("l3"), window.pulse(), window.ask("Hello?"), window.fetch_karo()):
        with pytest.raises(Busy):
            asyncio.run(second)


def test_cancel_ends_the_process_and_judges_nothing(window):
    window._command = pretend("wait")
    asyncio.run(window.run("l1", then_match=True))
    process = window._job._process
    window.cancel()
    window.cancel()         # twice does no harm
    assert window.state.working.cancelling
    until_done(window)
    assert process.poll() is not None and window.state.screen == "choose" and window.state.report is None
    assert "Nothing was judged" in window.state.message and window.state.then_match is False


def test_an_error_becomes_a_sentence(window):
    window._command = pretend("broken")
    asyncio.run(window.run("l1"))
    until_done(window)
    assert "it broke" in window.state.message and window.state.report is None and window.state.screen == "choose"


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

def test_the_table_has_three_filters(window, demo):
    window.open(demo)
    state = window.state
    assert len(state.tests()) == sum(state.counts().values()) == len(state.report["tests"]) > 60
    state.only_part = "Cooling"
    assert {test["id"].split("-")[0] for test in state.tests()} == {"COOL"}
    state.only_part, state.words = "all", " gemm "
    assert {test["id"] for test in state.tests()} == {"GPU-01", "GPU-02"}
    state.words, state.only_status = "", "NOT_CHECKED"
    assert {test["status"] for test in state.tests()} == {"NOT_CHECKED"}
    assert State().tests() == [] and State().strip() == []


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


# ---- Which AI, and trying it ----

def test_find_ai_leads_to_the_list(window, demo):
    with pytest.raises(ValueError):
        window.find_ai()
    window.open(demo)
    window.find_ai()
    assert window.state.screen == "match" and window.state.match.answer in ("yes", "no")
    listed = len(window.state.match.match["candidates"])
    window.state.research = True
    window.find_ai()
    assert len(window.state.match.match["candidates"]) > listed      # research models are off until asked for


def test_the_menu_leads_to_the_list_too(window, demo, tmp_path):
    window.show("match")
    assert window.state.screen == "match" and window.state.match is None and not window.state.message
    window.open(demo)
    window.show("match")
    assert window.state.match.match["candidates"]
    window.open(demo)
    window.state.own = tmp_path / "gone.gguf"
    window.show("match")
    assert window.state.match is None and "gone.gguf" in window.state.message


def test_the_back_key_of_a_phone(window):
    assert window.back()
    window.show("report")
    assert not window.back() and window.state.screen == "choose" and window.back()
    asyncio.run(window.run("l1"))
    assert not window.back() and window.state.screen == "live" and "is running" in window.state.message
    until_done(window)


def test_a_phone_opens_its_last_report_again(window, demo):
    window.open_latest()
    assert window.state.report is None
    window._folder.mkdir(parents=True, exist_ok=True)
    whole, broken = window._folder / "l1_1.zip", window._folder / "l1_2.zip"
    whole.write_bytes(demo.read_bytes())
    broken.write_bytes(demo.read_bytes()[:500])
    os.utime(whole, (1_000_000, 1_000_000))
    window.open_latest()
    assert window.state.bundle == whole and window.state.screen == "choose"


def test_the_quick_check_goes_on_to_the_ai(window):
    asyncio.run(window.run("l1", then_match=True))
    until_done(window)
    assert window.state.screen == "match" and window.state.match


def test_trying_a_model_uses_the_command_line(window, demo):
    window.open(demo)
    asyncio.run(window.set_up("qwen3-8b-q4_k_m", download=True))
    until_done(window)
    arguments = window.state.setup["arguments"]
    assert arguments[:5] == ["setup", "--report", str(demo), "--model", "qwen3-8b-q4_k_m"]
    assert arguments[5:] == ["--download", "--json", "--live"]


def test_pulse_keeps_the_screen_and_knows_the_parts(window):
    asyncio.run(window.pulse())
    window.state.screen = "karo"
    until_done(window)
    assert window.state.pulse["pretend"] and window.state.screen == "karo" and window.state.report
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


class Talk:
    """A session without a model."""
    made = []

    def __init__(self, opened, path, watch_me):
        self.arbiter, self.closed = Arbiter(), False
        Talk.made.append(self)

    def ask(self, question, say):
        if question == "die":
            raise WorkerDied("Karo's worker ended")
        self.arbiter.pid = 1
        for piece in ("All ", "fine."):
            say(piece)
        return type("Reply", (), {"text": "All fine.", "warning": lambda self: None})()

    def proof(self):
        return type("Proof", (), {"document": lambda self: {"status": "OK", "told": "0"}})()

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
    assert karo.facts()[0] == karo.state.report["verdict"]["line"]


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
    code = ("import time\nfrom karoptimus.cli import main\n"
            "main.set_up = lambda arguments: (arguments.lines.say('ready'), time.sleep(60))\nmain.entry()")
    with subprocess.Popen([sys.executable, "-c", code, "setup", "--report", "x", "--live"], stdin=subprocess.PIPE,
                          stderr=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        assert json.loads(process.stderr.readline()) == {"kind": "say", "text": "ready"}
        process.stdin.close()
        assert process.wait(20) == CANCELLED
        assert "Nothing was judged" in process.stderr.read()


# ---- The rules for the window's code ----

def test_only_the_drawing_files_know_flet():
    for file in (ROOT / "app_flet").glob("*.py"):
        names = {name.name.split(".")[0] for node in ast.walk(ast.parse(file.read_text(encoding="utf-8")))
                 if isinstance(node, ast.Import) for name in node.names}
        assert ("flet" in names) == (file.name in ("main.py", "look.py", "screens.py", "awake.py")), file.name


def test_no_old_flet_and_no_blocking():
    text = "\n".join(file.read_text(encoding="utf-8") for file in (ROOT / "app_flet").glob("*.py"))
    for old in ("ft.app(", "ElevatedButton", "InputBorder.NONE", "InputBorder.OUTLINE", "time.sleep(", "on_result"):
        assert old not in text, old
    assert "ft.run(main, before_main=configure_page, no_cdn=True)" in text
