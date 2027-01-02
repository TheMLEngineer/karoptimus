"""What a stranger could try, and what must never get into a public file. Bundles, downloads and machines without
half of their parts: each of them ends in one clear sentence and never in a traceback."""

import ast
import getpass
import io
import lzma
import re
import shutil
import socket
import stat
import struct
import subprocess
import sys
import time
import zipfile
from html import unescape
from pathlib import Path
from types import SimpleNamespace

import clean_room
import pytest
from conftest import ROOT
from test_bundle import raw_zip, unpack
from test_downloader import DATA, SUM, Server, get, left, plenty, server  # noqa: F401
from test_runner import Machine, count, statuses

from karoptimus.adapters import here
from karoptimus.adapters.base import Found, NotChecked
from karoptimus.adapters.shared import exam
from karoptimus.adapters.shared.probes import chat, circuits, drive, network, readings
from karoptimus.engine import bundle, runner
from karoptimus.engine.bundle import BundleError, replay
from karoptimus.engine.history import History
from karoptimus.karo import tts
from karoptimus.registry.load import ids_for_level, installed
from karoptimus.runtime import assets as downloader
from karoptimus.runtime.room import Room, enough_for
from karoptimus.shells.cli import main

CODE = sorted(path for folder in ("karoptimus", "tools", "packaging") if (ROOT / folder).is_dir()
              for path in (ROOT / folder).rglob("*.py") if "__pycache__" not in path.parts)


# ---- 1. A bundle is a stranger's file ----

@pytest.mark.parametrize("name", [
    "../evil.txt", "a/../../evil.txt", "/etc/passwd", "C:\\Windows\\evil.dll", "C:evil.txt", "\\\\server\\share\\evil",
    "..\\evil.txt", "report.json/", "report.json ", "./report.json", "REPORT.JSON", "report.json\u202e", "", "con"])
def test_no_name_leads_out_of_the_bundle(demo_bundle, tmp_path, monkeypatch, name):
    """Nothing is ever unpacked to the drive, and a name that isn't on the list is refused all the same."""
    monkeypatch.chdir(tmp_path)
    before = sorted(tmp_path.rglob("*"))
    with pytest.raises(BundleError):
        replay(raw_zip([*unpack(demo_bundle).items(), (name, b"x")]))
    assert sorted(tmp_path.rglob("*")) == before


def test_a_name_with_a_null_byte_is_refused(demo_bundle):
    """Python's reader cuts a name at the null byte. The bytes behind it still don't belong to the bundle."""
    entries = [("verdict.jsonXevil" if name == "verdict.json" else name, data)
               for name, data in unpack(demo_bundle).items()]
    spoiled = raw_zip(entries).replace(b"verdict.jsonXevil", b"verdict.json\0evil")
    with pytest.raises(BundleError):
        replay(spoiled)


def with_attribute(data: bytes, mode: int) -> bytes:
    """The same bundle, and its first entry claims to be something else than a file."""
    changed = bytearray(data)
    place = changed.index(b"PK\x01\x02") + 38
    changed[place:place + 4] = struct.pack("<I", mode << 16)
    return bytes(changed)


@pytest.mark.parametrize("mode", [stat.S_IFLNK | 0o777, stat.S_IFDIR | 0o755, stat.S_IFIFO | 0o644, 0o4755])
def test_a_link_or_another_strange_entry_is_refused(demo_bundle, mode):
    assert with_attribute(demo_bundle, 0o644) == demo_bundle
    with pytest.raises(BundleError, match="don't belong"):
        replay(with_attribute(demo_bundle, mode))


def test_the_same_name_twice_is_refused_whichever_comes_first(demo_bundle):
    entries = list(unpack(demo_bundle).items())
    for doubled in ([("verdict.json", b"{}"), *entries], [*entries, ("verdict.json", b"{}")]):
        with pytest.raises(BundleError, match="twice"):
            replay(raw_zip(doubled))


def test_a_bomb_is_refused_before_it_grows(demo_bundle):
    """300 MB of zeros packed into less than 1 MB. It's refused in a moment and never unpacked."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in unpack(demo_bundle).items():
            with archive.open(name, "w") as file:
                if name == "telemetry.jsonl":
                    for _ in range(300):
                        file.write(bytes(1_000_000))
                else:
                    file.write(data)
    assert len(buffer.getvalue()) < 2_000_000
    begun = time.perf_counter()
    with pytest.raises(BundleError, match="compressed"):
        replay(buffer.getvalue())
    assert time.perf_counter() - begun < 1


def test_text_that_is_nested_too_deep_is_one_sentence(demo_bundle):
    files = unpack(demo_bundle)
    for name in ("report.json", "verdict.json", "measurements.jsonl"):
        spoiled = files | {name: b"[" * 200_000}
        spoiled["manifest.json"] = bundle._manifest(spoiled, replay(demo_bundle).report["run"]["app_version"])
        with pytest.raises(BundleError):
            replay(bundle._pack(spoiled))


@pytest.mark.parametrize("words", [["replay"], ["report"], ["match", "--report"], ["karo", "--report"]])
def test_every_command_says_no_to_a_strange_file(tmp_path, capsys, words):
    for number, data in enumerate((b"", b"PK\x03\x04", b"%PDF-1.7", bytes(5000))):
        file = tmp_path / f"{number}.zip"
        file.write_bytes(data)
        assert main([*words, str(file)]) == 4
        told = capsys.readouterr()
        assert "Traceback" not in told.err + told.out and "BundleError" in told.err


# ---- 2. Programs, text that becomes code, and the network ----

def calls(tree: ast.AST):
    return [(ast.unparse(node.func), {word.arg: word.value for word in node.keywords}, node)
            for node in ast.walk(tree) if isinstance(node, ast.Call)]


def dangers(tree: ast.AST) -> list[str]:
    found = []
    for name, words, node in calls(tree):
        shell = words.get("shell")
        if shell is not None and not (isinstance(shell, ast.Constant) and shell.value is False):
            found.append(f"{node.lineno}: a shell")
        if name in ("eval", "exec", "compile", "__import__", "os.system", "os.popen", "subprocess.getoutput"):
            found.append(f"{node.lineno}: {name}")
        if name.startswith(("pickle.", "marshal.", "shelve.", "dill.", "joblib.")) or name.endswith(".extractall"):
            found.append(f"{node.lineno}: {name}")
        if name in ("yaml.unsafe_load", "yaml.full_load", "yaml.load_all") or name == "yaml.load" and not (
                isinstance(words.get("Loader"), ast.Name) and words["Loader"].id == "_Loader"):
            found.append(f"{node.lineno}: {name} without the safe loader")
        if name in ("subprocess.run", "subprocess.check_output", "subprocess.call", "httpx.get", "httpx.head",
                    "httpx.stream", "httpx.Client", "http.client.HTTPConnection", "socket.create_connection",
                    "urllib.request.urlopen") and "timeout" not in words:
            found.append(f"{node.lineno}: {name} without a time limit")
        if isinstance(words.get("verify"), ast.Constant) and words["verify"].value is False:
            found.append(f"{node.lineno}: a certificate that nobody checks")
    return found


# A build and a rehearsal by hand may take as long as they take, and somebody sits in front of them.
BY_HAND = {"build_flet_desktop.py", "check_android.py", "replay_all.py", "sabotage.py"}


def test_no_file_holds_a_dangerous_call():
    found = {}
    for file in CODE:
        told = dangers(ast.parse(file.read_text(encoding="utf-8")))
        if file.name in BY_HAND:
            told = [line for line in told if not line.endswith("without a time limit")]
        if told:
            found[file.relative_to(ROOT).as_posix()] = told
    assert found == {} and len(CODE) > 80


def test_the_audit_itself_notices_what_it_should():
    planted = """
subprocess.run('ls', shell=True, timeout=1)
subprocess.run(['ls'])
eval('1')
pickle.loads(data)
yaml.load(data)
yaml.load(data, Loader=yaml.UnsafeLoader)
httpx.get('https://a')
httpx.get('https://a', timeout=3, verify=False)
archive.extractall('.')
"""
    assert len(dangers(ast.parse(planted))) == 9
    assert dangers(ast.parse("yaml.load(data, Loader=_Loader)\nsubprocess.run(['ls'], timeout=5)")) == []


def test_the_loader_of_the_catalogs_is_the_safe_one():
    import yaml

    from karoptimus.registry.load import _Loader
    assert issubclass(_Loader, yaml.SafeLoader)
    with pytest.raises(yaml.YAMLError):
        yaml.load("!!python/object/apply:os.getcwd []", Loader=_Loader)


def test_every_program_that_runs_on_its_own_can_be_ended():
    """subprocess.Popen has no time limit of its own. Each file that uses it ends its program by itself."""
    using = {}
    for file in CODE:
        text = file.read_text(encoding="utf-8")
        if any(name == "subprocess.Popen" for name, _, _ in calls(ast.parse(text))):
            using[file.name] = ".kill()" in text or "reap(" in text      # which kills it, see adapters/process.py
    assert using and all(using.values()), using


def without_an_input(tree: ast.AST) -> list[int]:
    return [node.lineno for name, words, node in calls(tree)
            if name in ("subprocess.run", "subprocess.Popen") and not {"stdin", "input", None} & words.keys()]


def test_no_program_listens_to_what_is_meant_for_us():
    """A worker is told what to do through its input. A program that it starts would read along, and on Windows it
    would wait there forever."""
    found = {file.relative_to(ROOT).as_posix(): lines for file in CODE
             if file.relative_to(ROOT).parts[0] in ("karoptimus",)
             and (lines := without_an_input(ast.parse(file.read_text(encoding="utf-8"))))}
    assert found == {}
    assert without_an_input(ast.parse("subprocess.run(a)\nsubprocess.Popen(a, stdin=b)\nsubprocess.run(a, **c)")) == [1]


def test_a_ping_that_never_ends_is_ended():
    from karoptimus.adapters.shared.doors import ping_with
    begun = time.monotonic()
    assert ping_with([sys.executable, "-c", "import time; time.sleep(60)"], lambda: None, longest_s=0.3) == []
    assert time.monotonic() - begun < 10


@pytest.mark.parametrize("address, asked, fine", [
    ("https://huggingface.co/a", None, True), ("http://huggingface.co/a", None, False), ("ftp://a.org/a", None, False),
    ("file:///etc/passwd", None, False), ("http://127.0.0.1:80/a", None, True), ("http://localhost/a", None, True),
    ("http://localhost.evil.org/a", None, False), ("http://127.0.0.1@evil.org/a", None, False),
    ("https://cdn.org/a", "https://huggingface.co/a", True), ("http://cdn.org/a", "https://huggingface.co/a", False),
    ("http://127.0.0.1/admin", "https://huggingface.co/a", False), ("https://localhost/a", "https://a.org/a", False)])
def test_only_https_and_nobody_sends_us_home(address, asked, fine):
    if fine:
        assert downloader.check_address(address, asked) is None
        return
    with pytest.raises(downloader.Refused):
        downloader.check_address(address, asked)


def test_every_step_of_a_redirect_is_looked_at_before_it_is_made(server, tmp_path):  # noqa: F811
    server.head_status, server.head_headers = 302, {"Location": "http://example.org/other.gguf"}
    done = get(server, tmp_path)
    assert (done.status, done.received) == ("refused", 0) and "https" in done.detail and left(tmp_path) == []


@pytest.mark.parametrize("address, name", [
    ("https://a.org/x/model-q4.gguf", "model-q4.gguf"), ("https://a.org/model.gguf?download=true#x", "model.gguf"),
    ("https://a.org/", None), ("https://a.org/..", None), ("https://a.org/.hidden", None),
    ("https://a.org/a%2F..%2Fb", None), ("https://a.org/..\\evil", None), ("https://a.org/a b", None),
    ("https://a.org/" + "a" * 300, None)])
def test_an_address_gives_a_safe_file_name_or_none(address, name):
    if name:
        assert downloader.file_name(address) == name
        return
    with pytest.raises(ValueError):
        downloader.file_name(address)


# ---- 3. Machines without half of their parts ----

def test_without_a_graphics_card_the_memory_tests_take_over(tmp_path):
    """An L1 on a machine with an integrated chip only, or with none that anybody knows."""
    class Plain(Machine):
        def has_graphics(self):
            return False
    catalog = installed()
    wanted = ids_for_level(catalog, "L1_SMOKE", graphics=False)
    assert not {"GPU-01", "VRAM-01", "VRAM-02", "VRAM-04"} & set(wanted)
    assert {"RAM-01", "RAM-04", "RAM-05"} <= set(wanted)
    machine = Plain({test: NotChecked("NO_SENSOR", "made up") for test in wanted})
    done = runner.run(machine, "L1_SMOKE", history=History(tmp_path / "h.db")).replay
    assert done.difference is None and machine.asked and not {"VRAM-01", "GPU-01"} & set(machine.asked)
    assert done.report["run"]["exit_code"] == 0 and done.report["verdict"]["status"] == "NOT_CHECKED"


@pytest.fixture
def no_names(monkeypatch):
    """A network that answers nobody: every name stays unknown."""
    def unknown(*_, **__):
        raise socket.gaierror(-2, "Name or service not known")
    monkeypatch.setattr(socket, "getaddrinfo", unknown)


def test_without_a_network_every_test_has_its_reason(no_names, tmp_path):
    bench = SimpleNamespace(run=SimpleNamespace(offline=False, go_on=lambda: None))
    for ask in (lambda: readings.clock_skew_s(1), lambda: network.published_file(bench),
                lambda: network.download(bench, "https://example.org/a")):
        with pytest.raises(NotChecked) as told:
            ask()
        assert told.value.reason_code == "NO_LINK"


def test_without_a_network_a_download_waits_for_the_next_time(no_names, tmp_path, plenty):  # noqa: F811
    order = downloader.Order("https://example.org/model.gguf", len(DATA), SUM)
    done = downloader.fetch(order, tmp_path / "model.gguf", wait=lambda _: None)
    assert (done.status, done.path) == ("interrupted", None) and "goes on" in done.detail


@pytest.mark.parametrize("usable, read_only", [(0.5, False), (500, True)])
def test_no_room_is_known_at_once_and_nothing_is_written(monkeypatch, tmp_path, usable, read_only):
    monkeypatch.setattr(drive.models, "folder", lambda: tmp_path / "cache" / "models")
    reading = SimpleNamespace(drive_free_gb=usable, drive_total_gb=1000.0, drive_read_only=read_only)
    bench = SimpleNamespace(sensors=SimpleNamespace(room=lambda: reading), platform="linux", shorter=1.0,
                            run=SimpleNamespace(catalog=installed(), writes_allowed=True, seen={"SSD-01": {}}))
    begun = time.perf_counter()
    with pytest.raises(NotChecked) as told, drive.scratch_file(bench, 4):
        pass
    assert time.perf_counter() - begun < 0.1
    assert told.value.reason_code == "LOW_STORAGE" and list(tmp_path.iterdir()) == []


def test_a_model_is_not_begun_without_room(monkeypatch, tmp_path):
    from karoptimus.runtime import room
    for found, word in ((Room(3, 1000), "usable"), (Room(900, 1000, True), "read-only")):
        monkeypatch.setattr(room, "room", lambda _, found=found: found)
        assert word in enough_for(tmp_path, 2_000_000_000)


KILLED = """
import sys, time
from pathlib import Path
from karoptimus.adapters.here import storage
from karoptimus.adapters.shared.probes.drive import PIECE, aligned
file = storage.DirectFile(Path(sys.argv[1]) / "scratch.bin", new=True)
file.write(aligned(PIECE), 0)
print("written", flush=True)
time.sleep(60)
"""


def test_a_run_that_is_killed_leaves_no_file_behind(tmp_path):
    """The hard way, as the task manager does it: no line of ours runs afterwards."""
    with subprocess.Popen([sys.executable, "-c", KILLED, str(tmp_path)], stdout=subprocess.PIPE, text=True,
                          cwd=ROOT) as program:
        assert program.stdout.readline().strip() == "written"
        program.kill()
    end = time.monotonic() + 5
    while list(tmp_path.iterdir()) and time.monotonic() < end:
        time.sleep(0.05)
    assert list(tmp_path.iterdir()) == []


def test_missing_programs_are_a_reason_and_never_an_error(monkeypatch):
    """llama-server, test-backend-ops, piper and the others may all be missing. fio is never needed at all."""
    monkeypatch.setattr(shutil, "which", lambda name, *_, **__: None)
    bench = SimpleNamespace(run=SimpleNamespace(go_on=lambda: None), model=lambda: None, gpu=None,
                            card=lambda: None)
    for ask in (chat.four_people, circuits.engines_own_exam):
        with pytest.raises(NotChecked) as told:
            ask(bench)
        assert told.value.reason_code == "NO_ADAPTER" and "installed" in told.value.detail
    assert tts.speak("Hello", "auto").engine is None
    assert exam.NAME == "test-backend-ops"
    assert not any('"fio"' in file.read_text(encoding="utf-8") for file in CODE if "karoptimus" in file.parts)


def test_a_broken_test_costs_only_itself(tmp_path):
    good = Found(count("mismatches", 1), count("mismatches", 0))
    machine = Machine({"CPU-02": ZeroDivisionError("made up"), "CPU-03": good})
    done = runner.run(machine, "L2_PART", "Processor", only=["CPU-02", "CPU-03"], history=History(tmp_path / "h.db"))
    assert statuses(done.replay) == {"CPU-02": ("NOT_CHECKED", "NO_SENSOR"), "CPU-03": ("OK", None)}


# ---- 4. Nothing private in a public file ----

# Names that these files make up themselves, to test that such things are taken out.
MADE_UP = {"zaphod", "trillian", "someone", "name", "data", "you", "user"}
HOME = re.compile(r"(?:/home/|/Users/|[A-Za-z]:\\+Users\\+)([A-Za-z][\w.-]*)")
MAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
HARDWARE_ADDRESS = re.compile(r"\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", re.IGNORECASE)
ADDRESS = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
OUR_MAIL = {"privacy@karoptimus.com", "hello@karoptimus.com"}     # both approved for publishing
NOBODY = ("0.", "127.", "192.0.2.", "198.51.100.", "203.0.113.", "192.168.", "255.",
          "8.8.8.8", "8.8.2.2", "93.184.216.34")
SAMPLES = ("docs/sample_rtx4090_report.html", "web/sample-report.html")


def public_files() -> list[Path]:
    if (ROOT / ".git").exists():
        told = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, timeout=30, check=True).stdout
        return [ROOT / name for name in told.decode("utf-8").split("\0") if name and (ROOT / name).is_file()]
    folders = ("karoptimus", "tests", "tools", "spec")
    return [path for folder in folders for path in (ROOT / folder).rglob("*")
            if path.is_file() and "__pycache__" not in path.parts]


def texts():
    """Every public file as text, and what is inside of the bundles among them."""
    for path in public_files():
        name = path.relative_to(ROOT).as_posix()
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                yield from ((f"{name}/{inner}", archive.read(inner).decode("utf-8")) for inner in archive.namelist())
        elif path.suffix == ".xz":
            yield name, lzma.decompress(path.read_bytes()).decode("utf-8")
        elif path.suffix not in (".png", ".webp", ".ico", ".wasm", ".gz"):
            yield name, path.read_text(encoding="utf-8")


def private(name: str, text: str) -> list[str]:
    text = unescape(text) if name.endswith(".html") else text
    found = [f"home of {who}" for who in HOME.findall(text) if who.lower() not in MADE_UP]
    found += [f"address {mail}" for mail in MAIL.findall(text) if mail not in OUR_MAIL and not mail.endswith((
        "users.noreply.github.com", "example.org", "evil.org"))]
    if not name.startswith("tests/"):
        found += [f"hardware address {one}" for one in HARDWARE_ADDRESS.findall(text)]
    found += [f"network address {one}" for one in ADDRESS.findall(text) if not one.startswith(NOBODY)
              and all(int(part) < 256 for part in one.split(".")) and not name.endswith((".svg", ".js"))]
    return found


def test_no_public_file_tells_who_or_where_we_are():
    told = {name: found for name, text in texts() if (found := private(name, text))}
    assert told == {}


def test_neither_the_login_nor_the_name_of_this_computer_is_in_a_public_file():
    """Checked on each machine with its own names. The common ones of rented machines say nothing about anybody."""
    own = {word.lower() for word in (getpass.getuser(), socket.gethostname().split(".")[0])}
    own -= {"runner", "runneradmin", "root", "user", "admin", "ubuntu", "localhost", "test"}
    word = re.compile(rf"\b(?:{'|'.join(map(re.escape, sorted(own)))})\b", re.IGNORECASE) if own else None
    assert word is None or [name for name, text in texts() if word.search(text)] == []


def test_the_search_finds_what_is_planted():
    who, last = "ford", 142         # put together here, because this file is a public file too and gets looked through
    for planted in (f"see /home/{who}/model.gguf", rf"C:\Users\{who.title()}\a", f"/Users/{who}/x",
                    f"{who}@betelgeuse.com", f"seen at 81.2.69.{last}", "02:42:ac:11:00:02"):
        assert private("docs/a.md", planted), planted
    assert private("docs/a.md", "/home/you/a, 127.0.0.1 and privacy@karoptimus.com") == []


@pytest.mark.parametrize("name", SAMPLES)
def test_the_sample_report_names_no_program(name):
    """A program that holds memory stands in front of its size. In a public report it's always "a program"."""
    page = unescape((ROOT / name).read_text(encoding="utf-8")) if (ROOT / name).exists() else ""
    lists = re.findall(r"(?:also on the card: |most memory: )([^<]*)", page)
    assert bundle.scrub("; ".join(lists)) == "; ".join(lists)
    for told in lists:
        assert re.fullmatch(r"(a program \d+\.\d GB(, )?)+", told.strip()), told
    assert not re.search(r"\b(uvicorn|python\d?(\.exe)?) \d+\.\d GB", page)


def test_the_bundles_among_the_fixtures_name_nobody():
    for path in (ROOT / "tests" / "fixtures").glob("*.zip"):
        assert bundle.without_program_names(path.read_bytes()) == path.read_bytes()
        assert replay(path.read_bytes()).difference is None


def test_this_file_knows_its_system():
    assert here.NAME in here.SYSTEMS.values() and isinstance(Server, type)


# ---- A personal project: nothing is for sale, and nobody's workplace is named ----

def test_nothing_is_for_sale_and_no_workplace_is_named():
    read, found = clean_room.search(ROOT, tuple(place for place in clean_room.PLACES if (ROOT / place).exists()))
    assert read > 150 and found == []


@pytest.mark.parametrize("line", [
    "Pro version for $9.99", "only €5", "$12/month", "See our pricing", "Buy a commercial license", "Buy now",
    "Contact sales", "Enterprise plan", "Start your free trial", "pay with PayPal", "Subscribe now", "Sponsored link"])
def test_an_offer_would_be_noticed(tmp_path, line):
    (tmp_path / "page.html").write_text(f"<p>Fine</p>\n<p>{line}</p>\n", encoding="utf-8")
    read, found = clean_room.search(tmp_path)
    assert read == 1 and found and all(one.startswith("page.html:2: ") for one in found)


@pytest.mark.parametrize("line", ["PolyForm-Noncommercial-1.0.0", "a personal, non-commercial research project",
                                  "No account and no subscription", "${name} costs 3 ms", "replace(/x/, '$1')",
                                  "Commercial use is not granted."])
def test_the_opposite_of_an_offer_is_no_match(line):
    assert clean_room.selling(line) == [] and clean_room.named(line) == []


def test_a_name_on_the_list_would_be_noticed(tmp_path, monkeypatch):
    assert len(clean_room.NAMES) == 7 and all(re.fullmatch("[0-9a-f]{16}", value) for value in clean_room.NAMES)
    monkeypatch.setattr(clean_room, "NAMES", clean_room.NAMES | {clean_room._value("examplecorp")})
    (tmp_path / "notes.md").write_text("Built for ExampleCorp and nobody else\n", encoding="utf-8")
    assert clean_room.search(tmp_path) == (1, ["notes.md:1: ExampleCorp"])


def test_the_notice_and_the_licence_stand_in_the_readme():
    words = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert "personal, non-commercial research project built in spare time on personal hardware" in words
    assert "PolyForm-Noncommercial-1.0.0" in words
