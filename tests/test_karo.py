"""Step 21: the packet, the proof that nothing leaves, speech, and the conversation."""

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from karoptimus.engine import bundle, reference
from karoptimus.karo import chat, context, diagrams, egress, persona, teacher, tts
from karoptimus.karo.egress import NOWHERE, NotAllowed, Watcher, ZeroEgressViolationError, door_closed
from karoptimus.registry.help import installed_help, installed_reasons, read_help
from karoptimus.registry.load import CatalogError, installed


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


def test_a_reason_that_a_person_can_change_has_help_too():
    told = installed_reasons()
    assert set(told) == {"LOW_STORAGE"} and told["LOW_STORAGE"]["next"][0].startswith("Delete or move large files")
    assert not set(told) & set(installed_help())
    text = Path(egress.__file__).parent.parent.joinpath("registry/help_codes.yaml").read_text(encoding="utf-8")
    with pytest.raises(CatalogError, match="reason code"):
        read_help(text.replace("  LOW_STORAGE:", "  NO_ROOM:").encode(), set(installed_help()),
                  set(installed()["reason_codes"]))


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
    ("About 495 tokens, or 509 GB/s.", [495.0, 509.0], []), ("494 or 494.4", [494.0], [494.4]),
    ("It writes 900 tokens.", [], [900.0]),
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


def test_the_watchdog_may_ask_a_mac_about_heat_and_nothing_else():
    """Without these two questions no model could start on a Mac at all."""
    with door_closed():
        for words in (["/usr/bin/pmset", "-g", "therm"], ["/usr/sbin/ioreg", "-r", "-c", "IOGPU", "-d", "1", "-a"]):
            sys.audit("subprocess.Popen", words[0], words, None, None)      # what Python tells the lock on a Mac
        for words in (["/usr/bin/pmset", "sleepnow"], ["pmset", "-g"], ["/tmp/ioreg", "-r"], ["/usr/sbin/ioreg"]):
            with pytest.raises(NotAllowed):
                subprocess.run(words, check=False)
        with pytest.raises(NotAllowed):
            subprocess.run(["/usr/bin/pmset", "-g"], executable=sys.executable, check=False)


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
    """The real thing. Without any network there's nothing to see, and that is said."""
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
    with egress.watched() as watcher, egress.planted_connection() as planted:
        end = time.monotonic() + 10
        while planted and not watcher.seen and time.monotonic() < end:
            time.sleep(0.01)
    assert watcher.proof().status == ("FAIL" if planted else "OK")
    assert watcher.proof().external_connections == (1 if planted else 0)


def test_children_are_watched_too():
    with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as child:
        assert child.pid in egress.children()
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
    assert last[-1]["role"] == "user" and last[-1]["content"].endswith("\nquestion 7")


def test_a_made_up_number_never_reaches_the_reader(packet):
    heard = []
    reply = chat.Karo(Model("It has 123456 fans."), packet, FACTS).ask("How many?", heard.append)
    assert "123456" in reply.warning() and heard == [chat.NOTHING_LEFT] and reply.text == chat.NOTHING_LEFT
    assert reply.left_out == 1 and reply.numbers_not_in_report == [123456.0]
    assert chat.Karo(Model("All fine."), packet, FACTS).ask("So?").warning() is None
    with pytest.raises(ValueError):
        chat.Karo(Model(), packet, FACTS).ask("  ")


OPPOSITE = {"allowed": ("The machine is not safe to trust with AI unless the brake is released.", "It's unsafe.",
                        "You can't trust it.", "You shouldn’t really trust this.", "This is not a reliable machine."),
            "blocked": ("You can trust it with an AI.", "Yes, it's safe to run one.", "It is a trustworthy machine.",
                        "You can fully trust it.")}
RIGHT = {"allowed": ("By this report an AI may be set up on this machine.", "It doesn't affect safety.",
                     "The chip did not break, it slowed down."),
         "blocked": ("By this report no AI should be set up on this machine yet.", "You can not trust it yet.",
                     "You cannot trust it.", "It isn't safe to run one.")}


@pytest.mark.parametrize("setup", OPPOSITE)
def test_no_sentence_says_the_opposite_of_the_report(packet, setup):
    for text in OPPOSITE[setup]:
        reply = chat.Karo(Model(text), packet, FACTS, setup=setup).ask("How many fans?")
        assert reply.text == chat.NOTHING_LEFT and reply.against == 1, text
        assert reply.warning() == "Careful: one sentence was left out. The report says the opposite"
    for text in RIGHT[setup]:
        assert chat.Karo(Model(text), packet, FACTS, setup=setup).ask("How many fans?").text == text


def test_whoever_asks_about_trust_hears_what_the_report_says_about_it(packet):
    model = Model("COOL-03 slowed down.", "COOL-03 slowed down.")
    karo = chat.Karo(model, packet, FACTS, setup="allowed")
    karo.ask("Can I trust this machine with an AI?")
    karo.ask("Why was the fan loud?")
    asked = [messages[-1]["content"] for messages in model.heard]
    assert context.MAY_AN_AI["allowed"] in asked[0] and FACTS[0] in asked[0]
    assert FACTS[1].replace(" COOL-03", "") in asked[0] and "COOL-03" not in asked[0]     # its name is enough
    assert context.MAY_AN_AI["allowed"] not in asked[1]


def test_a_finding_that_was_left_out_is_named(packet):
    model = Model("All fine.", "COOL-03 slowed down.", "It has 32 GB.")
    karo = chat.Karo(model, packet, FACTS)
    assert "leaves out COOL-03" in karo.ask("Summarize my hardware").warning()
    assert karo.ask("Explain any NOTE").not_mentioned == []
    assert FACTS[0] in model.heard[0][-1]["content"]
    assert FACTS[1].replace(" COOL-03", "") in model.heard[0][-1]["content"]
    assert karo.ask("How much memory?").not_mentioned == []
    last = model.heard[2][-1]["content"]
    assert last.endswith("How much memory?") and "itself down" not in last


# ---- Three tones, one set of facts ----

SOURCE = "tok_s 494.5 tok/s, 100 °C, 3 °C below the limit, RTX 4090"


def sieved(*pieces, known=SOURCE, question=""):
    heard = []
    sieve = chat.Sieve(known, question, heard.append)
    for piece in pieces:
        sieve.piece(piece)
    sieve.close()
    assert "".join(heard) == sieve.passed
    return sieve


@pytest.mark.parametrize("text, passed", [
    ("It writes 494.5 tokens. It has 7 fans. All of it is told.", "It writes 494.5 tokens. All of it is told."),
    ("1. It reached 100 °C.\n2. It has 55 cores.\n3. Clean the vents.", "1. It reached 100 °C.\n3. Clean the vents."),
    ("Your machine is healthy. It stayed 3 °C below the limit.", "It stayed 3 °C below the limit."),
    ("It is data center ready! Really?", "Really?"), ("Is it Certified? No.", "No."),
    ("About 495 tokens per second, on the RTX 4090", "About 495 tokens per second, on the RTX 4090"), ("", "")])
@pytest.mark.parametrize("size", [1, 3, 1000])
def test_a_sentence_passes_only_with_numbers_of_the_report(text, passed, size):
    """However the model cuts its words into pieces."""
    assert sieved(*[text[at:at + size] for at in range(0, len(text), size)]).passed == passed


def test_a_sentence_is_said_as_soon_as_it_is_complete():
    heard = []
    sieve = chat.Sieve(SOURCE, "", heard.append)
    sieve.piece("It writes 494")
    sieve.piece(".5 tokens.")
    assert heard == []          # "494." could still have gone on
    sieve.piece(" And")
    assert heard == ["It writes 494.5 tokens."]


@pytest.mark.parametrize("name", persona.TONES)
@pytest.mark.parametrize("question", ["Summarize my hardware", "How much memory?"])
def test_every_tone_hears_the_same_facts_and_rules(packet, name, question):
    model = Model("COOL-03 slowed down. It has 987654 fans.")
    karo = chat.Karo(model, packet, FACTS, tone=name)
    reply = karo.ask(question)
    system, asked = model.heard[0][0]["content"], model.heard[0][-1]["content"]
    assert packet in system and persona.IDENTITY in system and "never call the computer good or\nhealthy" in system
    assert "Copy numbers exactly" in system and "say that\nyou don't know" in system
    tone = persona.TONES[name]
    assert tone.style in system and tone.reminder in asked
    others = [other for other in persona.TONES.values() if other != tone]
    assert not any(other.style in system or other.reminder in asked for other in others)
    assert reply.text == "COOL-03 slowed down." and reply.left_out == 1 and "987654" in reply.warning()


def test_the_tone_may_change_in_the_middle_of_a_conversation(packet):
    model = Model("one", "two")
    karo = chat.Karo(model, packet, FACTS)
    karo.ask("Hello?")
    karo.tone = "direct"
    karo.ask("And now?")
    systems = [heard[0]["content"] for heard in model.heard]
    assert persona.TONES["calm"].style in systems[0] and persona.TONES["direct"].style in systems[1]
    assert model.heard[1][1]["content"] == "Hello?"
    karo.tone = "shouting"
    with pytest.raises(ValueError, match="unknown tone"):
        karo.ask("Again?")


def test_no_tone_promises_more_than_a_report_can():
    texts = [persona.IDENTITY]
    for tone in persona.TONES.values():
        texts += [tone.told, tone.style, tone.reminder]
    assert list(persona.TONES) == ["calm", "direct", "coach"] and persona.DEFAULT == "calm"
    for text in texts:
        assert not chat._NEVER_SAID.search(text) and not context.numbers(text), text


def test_the_choice_is_kept_and_a_broken_file_is_the_usual_tone(tmp_path):
    folder = tmp_path / "new"
    assert persona.saved(folder) == "calm"
    for name in persona.TONES:
        persona.save(folder, name)
        assert persona.saved(folder) == name and [path.name for path in folder.iterdir()] == ["karo.json"]
    for broken in ("", "[]", "7", '{"tone": 7}', '{"tone": ["calm"]}', '{"tone": "loud"}', "\x00", '{"voice": 1}'):
        (folder / "karo.json").write_text(broken, encoding="utf-8")
        assert persona.saved(folder) == "calm", broken
    with pytest.raises(ValueError):
        persona.save(folder, "loud")


def test_the_facts_need_no_model(opened):
    facts = chat.plain_facts(opened.report, installed_help())
    noted = [test["id"] for test in opened.report["tests"] if test["status"] in ("FAIL", "NOTE")]
    assert facts[0] == reference.with_names(opened.report["verdict"]["line"]) and len(facts) == 1 + len(noted)
    assert all(test_id in fact for test_id, fact in zip(noted, facts[1:], strict=True))


def test_no_speech_library_is_ever_imported():
    root = Path(egress.__file__).parent.parent
    for file in root.rglob("*.py"):
        for line in file.read_text(encoding="utf-8").splitlines():
            words = line.split()
            if words[:1] in (["import"], ["from"]):
                assert words[1].split(".")[0] not in ("piper", "phonemizer", "espeakng", "sherpa_onnx", "pyttsx3"), file


# ---- Lessons: plain rules, no model ----

def teach(opened, key, tone="calm", **changes):
    return teacher.teach(key, opened.report | changes, opened.telemetry, installed_help(), tone)


@pytest.mark.parametrize("tone", tuple(persona.TONES))
@pytest.mark.parametrize("key", tuple(teacher.LESSONS))
def test_a_lesson_names_only_numbers_of_the_report(opened, key, tone):
    """The quiz has wrong answers on purpose, so of the quiz only the explanations count."""
    lesson = teach(opened, key, tone)
    told = "\n".join([lesson.text, *(f"{card.cause} {card.effect} {card.fix}" for card in lesson.cards),
                      *(question.because for question in lesson.questions)])
    report = opened.report
    known = "\n".join([context.packet(report, opened.telemetry, installed(), installed_help(), most=10 ** 6),
                       repr(report), reading_marks(opened)])
    now = teacher.room(report)
    sums = f" {now.back_gb} {now.free_gb + now.back_gb:.1f} {matcher_words()}" if now else ""
    _, strange = context.check_numbers(told, known + sums + " 1 11 3 100")
    assert not strange, told


def reading_marks(opened):
    """The ranges that are usual here, as the report page shows them."""
    machine = reference.of_report(opened.report)
    return " ".join(line for test in opened.report["tests"] for line in reference.of_test(machine, test).values())


def matcher_words():
    from karoptimus.engine import matcher
    return f"{matcher.SPARE_GB} {matcher.READING_TOK_S}"


def test_a_tone_changes_no_fact_of_a_lesson(opened):
    for key in teacher.LESSONS:
        lessons = [teach(opened, key, tone) for tone in persona.TONES]
        assert len({lesson.text for lesson in lessons}) == 3
        assert len({(lesson.stations, lesson.cards, lesson.questions) for lesson in lessons}) == 1
        plain = teach(opened, key, "direct").text       # this tone adds nothing, so its words stand in the others
        assert all(plain in lesson.text for lesson in lessons)


def test_a_lesson_sends_nothing(opened, monkeypatch):
    def no_socket(*_, **__):
        raise AssertionError("a lesson opened a connection")
    monkeypatch.setattr(socket, "socket", no_socket)
    monkeypatch.setattr(subprocess, "Popen", no_socket)
    for key in teacher.LESSONS:
        assert teacher.text(teach(opened, key))


def test_a_button_is_known_by_its_words():
    assert teacher.which("Draw my map") == teacher.which("Draw my system map") == "map"
    assert teacher.which(" what if i close apps ") == "apps"
    assert teacher.which("Why did this happen?") == "why" and teacher.which("Can I trust it?") is None


def finding(opened, test_id, status):
    tests = [test | ({"status": status} if test["id"] == test_id else {}) for test in opened.report["tests"]]
    return teach(opened, "why", "direct", tests=tests,
                 verdict=opened.report["verdict"] | {"status": status, "line": "SYNTHETIC: changed"})


@pytest.mark.parametrize("status", ["NOTE", "FAIL"])
def test_each_finding_gets_cause_effect_and_fix(opened, status):
    entry = installed_help()["KO-VRAM-01"]
    cards = {card.title: card for card in finding(opened, "VRAM-01", status).cards}
    card = cards["Free graphics memory check"]
    assert card.status == status and card.effect == entry["means"] and card.cause
    assert card.fix.lower().startswith(entry["next"][0].lower()[:20])


def test_a_report_without_findings_says_why_it_scored_well(opened):
    tests = [test for test in opened.report["tests"] if test["status"] == "OK"]
    lesson = teach(opened, "why", tests=tests)
    assert [card.status for card in lesson.cards] == ["OK"] and str(len(tests)) in lesson.cards[0].cause
    lesson = teach(opened, "why", tests=[])
    assert not lesson.cards and "no verdict" in lesson.text


def test_closing_apps_gives_back_exactly_what_the_report_names(opened):
    tests = [test | ({"coverage": "1.6 GB really filled; also on the card: a program 2.3 GB, a program 2.0 GB"}
                     if test["id"] == "VRAM-01" else {}) for test in opened.report["tests"]]
    known = {metric["name"]: metric["value"] for test in tests if test["id"] == "VRAM-01" for metric in test["metrics"]}
    free = known["free_gb"]

    def model(name, weights, fits):
        return {"model": name, "weights_gb": weights, "kv_gb": 1.0, "limit_tok_s": 90.0, "forecast_tok_s": 50.0,
                "fits": fits}
    match = {"fast_memory_free_gb": free, "bandwidth_gb_s": 500, "eta": 0.8, "candidates": [
        model("small", 1.0, True), model("opens-up", free + 4.3 - 2.0, False), model("too-large", free + 2.4, False)]}
    report = opened.report | {"tests": tests, "match": match}
    now = teacher.room(report)
    assert now.back_gb == 4.3 and now.more == ("opens-up",)
    lesson = teacher.teach("apps", report, opened.telemetry, installed_help())
    assert "up to 4.3 GB" in lesson.text and f"{free + 4.3:.1f} GB would be free" in lesson.text
    assert "opens-up" in lesson.text and "too-large" not in lesson.text
    nothing = teacher.teach("apps", opened.report | {"tests": []}, [], installed_help())
    assert "didn't measure the free memory" in nothing.text


def test_the_quiz_has_three_questions_with_one_right_answer(opened):
    for changes in ({}, {"tests": []}, {"match": None}):
        questions = teach(opened, "quiz", **changes).questions
        assert len(questions) == 3
        for question in questions:
            assert len(set(question.answers)) == 3 and 0 <= question.right < 3 and question.because
    first = teach(opened, "quiz").questions[0]
    peak = reference.peaks_c(opened.telemetry)["cpu"]
    assert first.answers[first.right] == f"{peak:.0f} °C"
    assert teach(opened, "quiz") == teach(opened, "quiz")


def test_an_unknown_lesson_is_refused(opened):
    with pytest.raises(ValueError, match="unknown lesson"):
        teach(opened, "poem")


def test_karo_knows_the_map_too(opened, packet):
    assert diagrams.label(diagrams.stations(opened.report, opened.telemetry)) in packet


def test_a_lesson_on_the_command_line_needs_no_model(demo_bundle, tmp_path, capsys, monkeypatch):
    from karoptimus.cli import main as cli
    monkeypatch.setenv("KAROPTIMUS_STATE", str(tmp_path))
    path = tmp_path / "demo.zip"
    path.write_bytes(demo_bundle)
    assert cli.main(["karo", "--report", str(path), "--teach", "map"]) == 0
    told = capsys.readouterr().out
    assert "▼" in told and "Graphics card" in told and "From the report: " in told
    assert cli.main(["karo", "--report", str(path), "--prompt", "What if I close apps?"]) == 0
    assert "GB were free" in capsys.readouterr().out
