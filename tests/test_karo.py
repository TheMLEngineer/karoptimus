"""Step 21: the packet, the proof that nothing leaves, speech, and the conversation."""

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from karoptimus.engine import bundle
from karoptimus.karo import chat, context, egress, tts
from karoptimus.karo.egress import NOWHERE, NotAllowed, Watcher, ZeroEgressViolationError, door_closed
from karoptimus.registry.help import installed_help, read_help
from karoptimus.registry.load import CatalogError, installed

LINUX = sys.platform.startswith("linux")


@pytest.fixture(scope="module")
def opened(demo_bundle):
    return bundle.replay(demo_bundle)


@pytest.fixture(scope="module")
def packet(opened):
    return context.packet(opened.report, opened.telemetry, installed(), installed_help())


# ---- Help ----

def test_every_code_has_plain_help():
    entries = installed_help()
    assert set(entries) == {test["help_code"] for test in installed()["tests"]} and len(entries) == 71
    for code, entry in entries.items():
        text = " ".join([entry["means"], *entry["next"]]).lower()
        assert not any(word in text for word in ("certified", "healthy", "sudo", "http")), code


@pytest.mark.parametrize("change", [lambda text: text.replace("  KO-CPU-01:", "  KO-CPU-99:"),
                                    lambda text: text.replace("means:", "says:", 1), lambda text: text[:-200],
                                    lambda text: text.replace('schema_version: "1.0"', 'schema_version: "9"')])
def test_broken_help_is_refused(change):
    text = Path(egress.__file__).parent.parent.joinpath("registry/help_codes.yaml").read_text(encoding="utf-8")
    assert change(text) != text
    with pytest.raises(CatalogError):
        read_help(change(text).encode(), {test["help_code"] for test in installed()["tests"]})


# ---- The packet ----

def test_the_packet_is_small_and_starts_with_the_verdict(packet, opened):
    assert context.rough_tokens(packet) <= context.MOST_TOKENS
    assert packet.splitlines()[1] == f"Verdict: {opened.report['verdict']['line']}"
    assert "NOTE VRAM-01" in packet and "Means:" in packet and "Do:" in packet


def test_too_much_is_cut_at_the_end(opened):
    parts = opened.report, opened.telemetry, installed(), installed_help()
    small = context.packet(*parts, most=300)
    assert context.rough_tokens(small) <= 300
    assert context.packet(*parts).startswith(small) and "Verdict:" in small
    assert context.packet(*parts, count=lambda text: 10**6).count("\n") == 0


def test_the_packet_is_the_same_every_time_and_changes_nothing(opened):
    before = bundle.canonical(opened.report)
    parts = opened.report, opened.telemetry, installed(), installed_help()
    assert context.packet(*parts) == context.packet(*parts) and bundle.canonical(opened.report) == before


def test_the_digest():
    def line(device, planted=False, **values):
        return {"kind": "sample", "device": device, "values": values, "planted": planted}
    found = context.digest([line("cpu", temp_c=60), line("cpu", temp_c=80), line("cpu", temp_c=70),
                            line("gpu0", power_w=150.0), line("cpu", planted=True, temp_c=999), {"kind": "event"}])
    assert found == ["cpu temp_c: usual 70 °C, highest 80 °C", "gpu0 power_w: usual 150 W, highest 150 W"]


@pytest.mark.parametrize("answer, known, strange", [
    ("It writes 494.5 tokens per second.", [494.5], []), ("About 480 tokens.", [], [480.0]),
    ("About 495 tokens, or 509 GB/s.", [495.0, 509.0], []), ("It writes 900 tokens.", [], [900.0]),
    ("1. First\n2. Second", [], []), ("The RTX 4090 has 17.2 GB.", [17.2, 4090.0], []),
    ("You asked about 77.", [77.0], [])])
def test_made_up_numbers_are_named(answer, known, strange):
    source = "tok_s 494.5 tok/s, 494.96, 509.3 GB/s, RTX 4090 with 17.2 GB"
    assert context.check_numbers(answer, source, "What about 77?") == (known, strange)


# ---- Nothing leaves ----

@pytest.mark.parametrize("attempt", [
    lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).connect(NOWHERE),
    lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", NOWHERE),
    lambda: socket.create_connection(NOWHERE, timeout=0.1), lambda: socket.getaddrinfo("example.org", 80),
    lambda: socket.gethostbyname("example.org"), lambda: urllib.request.urlopen("http://192.0.2.1/", timeout=0.1),
    lambda: urllib.request.urlopen("https://example.org/", timeout=0.1)])
@pytest.mark.filterwarnings("ignore::ResourceWarning", "ignore::pytest.PytestUnraisableExceptionWarning")
def test_every_way_out_is_refused_before_it_begins(attempt):
    with door_closed(), pytest.raises(ZeroEgressViolationError):
        attempt()


@pytest.mark.parametrize("attempt", [
    lambda: os.system("true"), lambda: subprocess.run([sys.executable, "-c", ""], check=False),
    lambda: open("written.txt", "w"), lambda: Path("written.txt").write_text("x"),
    lambda: os.open("written.txt", os.O_CREAT | os.O_WRONLY)])
def test_karo_starts_nothing_and_writes_nothing(attempt, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with door_closed(), pytest.raises(NotAllowed):
        attempt()
    assert list(tmp_path.iterdir()) == []


def test_loopback_and_reading_stay_allowed(tmp_path):
    (tmp_path / "x").write_text("x")
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        with door_closed():
            socket.create_connection(server.getsockname(), timeout=5).close()
            assert (tmp_path / "x").read_text() == "x"
            socket.getaddrinfo("127.0.0.1", 80)


def test_outside_of_the_block_everything_is_as_before(tmp_path):
    before = sys.dont_write_bytecode
    with door_closed():
        pass
    (tmp_path / "x").write_text("x")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
        try:
            free.connect(NOWHERE)       # sends no packet
        except OSError:
            pass                        # no network at all, but not refused by us
    assert not egress._State.closed and sys.dont_write_bytecode == before


def run_watcher(look):
    with door_closed(), Watcher(look, every_s=0.001) as watcher:
        while not watcher.looks and not watcher.error:
            pass
    return watcher


class Table:
    """The kernel's table, made up. It shows the planted socket, unless it's blind."""

    def __init__(self, blind=False, leak=()):
        self.blind, self.leak, self.asked = blind, leak, 0

    def __call__(self):
        self.asked += 1
        planted = {"planted"} if egress._State.planting and not self.blind else set()
        return planted | (set(self.leak) if self.asked > 2 else set())


@pytest.fixture
def a_way_out(monkeypatch):
    """The planted socket gets a partner on machines without any network too."""
    monkeypatch.setattr(egress, "planted_connection", _always_planted)


class _always_planted:
    def __enter__(self):
        egress._State.planting = True
        return True

    def __exit__(self, *_):
        egress._State.planting = False


def test_a_quiet_conversation_is_ok(a_way_out):
    proof = run_watcher(Table()).proof()
    assert (proof.status, proof.external_connections, proof.refused, proof.plants_caught) == ("OK", 0, 0, True)
    assert proof.looks >= 1 and proof.document()["test"] == "NIC-05"


def test_an_open_connection_is_a_fail(a_way_out):
    watcher = run_watcher(Table(leak=["7"]))
    assert (watcher.proof().status, watcher.proof().external_connections) == ("FAIL", 1)
    with pytest.raises(ZeroEgressViolationError):
        watcher.check()


def test_a_blind_watcher_proves_nothing(a_way_out):
    proof = run_watcher(Table(blind=True)).proof()
    assert (proof.status, proof.external_connections) == ("NOT_CHECKED", None)


def test_a_watcher_that_broke_off_proves_nothing(a_way_out):
    table = Table()

    def look():
        if table.asked == 2:
            raise OSError("no such file")
        return table()
    assert run_watcher(look).proof().status == "NOT_CHECKED"


def test_a_refused_attempt_is_a_fail_too(a_way_out):
    with door_closed(), Watcher(Table(), every_s=0.001) as watcher:
        while not watcher.looks:
            pass
        with pytest.raises(ZeroEgressViolationError):
            socket.getaddrinfo("example.org", 80)
    assert (watcher.proof().status, watcher.proof().refused) == ("FAIL", 1)


def test_the_kernels_own_table_shows_a_planted_socket():
    """The real thing on Linux. Elsewhere, and without any network, there's nothing to see and that is said."""
    if not LINUX:
        with pytest.raises(NotImplementedError), egress.watched():
            pass
        return
    before = egress.outside_now()
    with egress.planted_connection() as planted:
        assert len(egress.outside_now() - before) == (1 if planted else 0)
    with egress.watched() as watcher:
        pass
    assert watcher.plants_caught and watcher.proof().status == "OK"


def test_the_first_look_comes_before_the_first_word():
    """On a busy machine a short answer was over before the watcher had looked at all, and nothing was proven."""
    with door_closed(), Watcher(Table(), every_s=60) as watcher:
        assert watcher.looks == 1
    assert watcher.proof().status == "OK"


def test_a_connection_in_the_middle_of_a_conversation_is_seen():
    """The test before this one once opened its connection while the watcher looked on, and then expected an OK. The
    watcher was right to say FAIL, whenever it was quick enough."""
    if not LINUX:
        return
    with egress.watched() as watcher, egress.planted_connection() as planted:
        end = time.monotonic() + 10
        while planted and not watcher.seen and time.monotonic() < end:
            time.sleep(0.01)
    assert watcher.proof().status == ("FAIL" if planted else "OK")
    assert watcher.proof().external_connections == (1 if planted else 0)


def test_children_are_watched_too():
    if LINUX:
        with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as child:
            assert str(child.pid) in egress.children()
            child.communicate(b"\n")


# ---- Speech ----

class Programs:
    """Speech programs that are made up. They write a file, fail, or take too long."""

    def __init__(self, monkeypatch, here, fails=()):
        self.calls, self.fails = [], fails
        monkeypatch.setattr(tts.shutil, "which", lambda name: f"/bin/{name}" if name in here else None)
        monkeypatch.setattr(tts.subprocess, "run", self.run)

    def run(self, command, input=None, **more):
        assert more["shell"] is False and more["timeout"] == 15 and isinstance(command, list)
        self.calls.append((command, input))
        name = Path(command[0]).name
        if name in self.fails:
            raise subprocess.TimeoutExpired(command, 15)
        for before, word in zip(["", *command], command, strict=False):
            if before in ("-w", "--output_file") or word.startswith("--output-filename="):
                Path(word.removeprefix("--output-filename=")).write_bytes(bytes(100))
        return subprocess.CompletedProcess(command, 0)


def test_without_any_program_karo_is_silent(monkeypatch):
    programs = Programs(monkeypatch, here=())
    for engine in tts.CHOICES:
        assert tts.speak("Hello", engine).engine is None
    assert programs.calls == []


def test_auto_takes_the_first_one_that_works(monkeypatch, tmp_path):
    monkeypatch.setenv("KAROPTIMUS_PIPER_VOICE", "voice.onnx")
    here = ("piper", "spd-say", "espeak-ng", "aplay")
    programs = Programs(monkeypatch, here)
    assert tts.speak("Hello", "auto").engine == "piper-cli"
    assert [Path(command[0]).name for command, _ in programs.calls] == ["piper", "aplay"]
    programs = Programs(monkeypatch, here, fails=("piper",))
    assert tts.speak("Hello", "auto").engine == "spd-say"
    programs = Programs(monkeypatch, here, fails=("piper", "spd-say", "espeak-ng"))
    assert tts.speak("Hello", "auto").engine is None and len(programs.calls) == 3


def test_a_file_instead_of_sound(monkeypatch, tmp_path):
    out = tmp_path / "karo.wav"
    programs = Programs(monkeypatch, ("spd-say", "espeak-ng", "aplay"))
    assert tts.speak("Hello", "auto", out) == tts.Spoken("espeak-ng", "written to karo.wav")
    assert [Path(command[0]).name for command, _ in programs.calls] == ["espeak-ng"] and out.stat().st_size == 100


def test_sherpa_gets_its_voice_from_a_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("KAROPTIMUS_SHERPA_VOICE", str(tmp_path))
    programs = Programs(monkeypatch, ("sherpa-onnx-offline-tts",))
    assert tts.speak("Hello", "sherpa-cli", tmp_path / "x.wav").engine is None      # no voice in there
    (tmp_path / "voice.onnx").write_bytes(b"")
    assert tts.speak("Hello", "sherpa-cli", tmp_path / "x.wav").engine == "sherpa-cli"
    assert programs.calls[0][0][-1] == "Hello"


@pytest.mark.parametrize("text, line", [("--help", "help"), ("a\nb\x1b[31m c", "a b [31m c"), ("  ", ""),
                                        ("x" * 5000, "x" * tts.LONGEST), ("$(reboot); `id`", "$(reboot); `id`")])
def test_no_text_becomes_an_option_or_a_command(text, line, monkeypatch):
    assert tts.clean(text) == line
    programs = Programs(monkeypatch, ("spd-say",))
    tts.speak(text, "spd-say")
    assert programs.calls == ([(["/bin/spd-say", "--wait", "--", line], None)] if line else [])


def test_a_strange_engine_is_an_error():
    with pytest.raises(ValueError):
        tts.speak("Hello", "sh")


# ---- The conversation ----

FACTS = ["No FAIL, but one note.", "NOTE COOL-03: A chip slowed itself down. First step: more air."]


class Model:
    def __init__(self, *answers):
        self.answers, self.heard = list(answers), []

    def answer(self, messages, most, go_on, say):
        self.heard.append(messages)
        go_on()
        text = self.answers.pop(0)
        say(text)
        return (1,), text


def test_the_model_hears_the_packet_and_the_last_turns(packet):
    model = Model(*[f"answer {number}" for number in range(8)])
    karo = chat.Karo(model, packet, FACTS)
    for number in range(8):
        karo.ask(f"question {number}")
    last = model.heard[-1]
    assert last[0]["role"] == "system" and packet in last[0]["content"]
    assert len(last) == 1 + 2 * chat.MOST_TURNS + 1 and last[1]["content"] == "question 3"
    assert last[-1] == {"role": "user", "content": "question 7"}


def test_a_made_up_number_gets_a_warning(packet):
    heard = []
    reply = chat.Karo(Model("It has 123456 fans."), packet, FACTS).ask("How many?", heard.append)
    assert "123456" in reply.warning() and heard == ["It has 123456 fans."]
    assert chat.Karo(Model("All fine."), packet, FACTS).ask("So?").warning() is None
    with pytest.raises(ValueError):
        chat.Karo(Model(), packet, FACTS).ask("  ")


def test_a_finding_that_was_left_out_is_named(packet):
    model = Model("All fine.", "COOL-03 slowed down.", "It has 32 GB.")
    karo = chat.Karo(model, packet, FACTS)
    assert "leaves out COOL-03" in karo.ask("Summarize my hardware").warning()
    assert karo.ask("Explain any NOTE").not_mentioned == []
    assert FACTS[0] in model.heard[0][-1]["content"] and FACTS[1] in model.heard[0][-1]["content"]
    assert karo.ask("How much memory?").not_mentioned == [] and model.heard[2][-1]["content"] == "How much memory?"


def test_the_facts_need_no_model(opened):
    facts = chat.plain_facts(opened.report, installed_help())
    noted = [test["id"] for test in opened.report["tests"] if test["status"] in ("FAIL", "NOTE")]
    assert facts[0] == opened.report["verdict"]["line"] and len(facts) == 1 + len(noted)
    assert all(test_id in fact for test_id, fact in zip(noted, facts[1:], strict=True))


def test_no_speech_library_is_ever_imported():
    root = Path(egress.__file__).parent.parent
    for file in root.rglob("*.py"):
        for line in file.read_text(encoding="utf-8").splitlines():
            words = line.split()
            if words[:1] in (["import"], ["from"]):
                assert words[1].split(".")[0] not in ("piper", "phonemizer", "espeakng", "sherpa_onnx", "pyttsx3"), file
