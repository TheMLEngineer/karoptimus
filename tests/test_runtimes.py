"""The engines for pictures and recordings: which one runs where, how it gets here, and that only one holds the card.

Nothing is fetched from the internet in here. The archives are small ones of our own, and the engine is a few lines of
Python that behave like the real programs. The real ones run in tests/test_this_machine.py and tools/gui_smoke.py.
"""

import hashlib
import io
import json
import os
import re
import sys
import tarfile
import time
import zipfile
from pathlib import Path

import pytest

from karoptimus.engine import gpu_lease
from karoptimus.engine.gpu_lease import GPULeaseArbiter, born, evict
from karoptimus.karo import voice
from karoptimus.karo.worker import Worker, WorkerDied, WorkerError
from karoptimus.registry.models import installed_companions, installed_models, license_page
from karoptimus.runtime import assets as downloader
from karoptimus.runtimes import dictation, manager, recipes, session
from karoptimus.runtimes.manager import BUILDS, EARS, SD, WHISPER, Build, NotHere
from karoptimus.runtimes.worker import EngineWorker

ENTRIES = {entry["id"]: entry for entry in [*installed_models(), *installed_companions()]}
SDXL, WHISPERS, WAN = (ENTRIES[name] for name in ("sdxl-base-1.0-q4_0", "whisper-large-v3-turbo-q5_0",
                                                  "wan2.1-t2v-1.3b"))
EYES = next(entry for entry in installed_models() if "eyes" in entry)
NOMIC = next(entry for entry in installed_companions() if entry["kind"] == "embed")

# What the two real programs print and write, in a few lines.
ENGINE = """
import json, socket, sys, time
from pathlib import Path
asked = dict(zip(sys.argv[1:], sys.argv[2:]))
if "--list-devices" in sys.argv:
    print("ggml_vulkan: 0 = Small Chip (driver) | uma: 1 | fp16: 1")
    print("ggml_vulkan: 1 = Large Card (driver) | uma: 0 | fp16: 1")
elif "-oj" in sys.argv:
    print("whisper_print_progress_callback: progress =  50%", file=sys.stderr)
    Path(asked["-of"] + ".json").write_text(json.dumps({"result": {"language": "en"}, "transcription": [
        {"offsets": {"from": 0, "to": 4000}, "text": " Hello"}, {"offsets": {"from": 4000, "to": 9000},
         "text": " world."}]}))
else:
    told = asked["-p"]
    for step in (1, 2):
        print(f"\\r  |=====>   | {step}/2 -   2.64it/s - ETA 00:35\\033[K", end="", flush=True)
    if "slow" in told: time.sleep(60)
    if "memory" in told: sys.exit("ggml_vulkan: Device memory allocation failed: ErrorOutOfDeviceMemory")
    if "leak" in told:
        out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); out.connect(("192.0.2.1", 9)); time.sleep(1)
    Path(asked["-o"]).write_bytes(b"picture")
"""
WORKER = """
import sys
from karoptimus.karo.worker import serve
from karoptimus.runtimes import manager, worker
class Calm:
    def __enter__(self): return self
    def __exit__(self, *_): pass
    def go_on(self): pass
class Child(worker.Child):
    def __init__(self, command): super().__init__([sys.executable, {engine!r}, *command[1:]])
worker.Child, manager.program = Child, lambda engine: __import__("pathlib").Path("engine")
serve(worker.EngineServer, Calm)
"""


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return tmp_path / "cache/karoptimus"


@pytest.fixture
def start(tmp_path):
    engine = tmp_path / "engine.py"
    engine.write_text(ENGINE)
    return lambda: EngineWorker((sys.executable, "-c", WORKER.replace("{engine!r}", repr(str(engine)))))


def nothing_held(pid: int) -> float:
    return 0.0


def zipped(files: dict[str, bytes], link: str | None = None) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as made:
        for name, data in files.items():
            made.writestr(name, data)
        if link:
            info = zipfile.ZipInfo(link)
            info.external_attr = 0o120777 << 16
            made.writestr(info, "/etc/passwd")
    return out.getvalue()


def tarred(files: dict[str, bytes], links: dict[str, str] | None = None) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as made:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            made.addfile(info, io.BytesIO(data))
        for name, leads_to in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type, info.linkname = tarfile.SYMTYPE, leads_to
            made.addfile(info)
    return out.getvalue()


GOOD = {"sd-cli": b"program", "libsd.so": b"library", "LICENSE": b"MIT", "sd-server": b"not wanted",
        "start-server.sh": b"not wanted"}


@pytest.fixture
def served(monkeypatch):
    """A release on a server of this machine. `served(archive)` makes it the pinned one."""
    from test_downloader import Server
    server = Server()

    def pin(archive: bytes, sha256: str | None = None) -> Build:
        server.data = archive
        build = Build(SD, "r1", server.url, len(archive), sha256 or hashlib.sha256(archive).hexdigest(), "sd-cli",
                      (0, 0))
        monkeypatch.setattr(manager, "build_for", lambda engine, *_: build if engine == SD else None)
        return build
    yield pin
    server.web.shutdown()
    server.web.server_close()


# ---- What runs where ----

EVERYTHING = {"chat", "code", "reasoning", "vision", "embed", "image", "video", "audio", "dictate", "speak"}


@pytest.mark.parametrize("system, arch, may", [
    ("linux", "x86_64", EVERYTHING), ("windows", "AMD64", EVERYTHING),
    ("macos", "arm64", {"chat", "code", "reasoning", "vision", "embed", "image", "video", "dictate", "speak"}),
    ("linux", "aarch64", {"chat", "code", "reasoning", "vision", "embed", "speak"}),
    ("android", "aarch64", {"chat", "code", "reasoning", "dictate", "speak"}),
    ("windows", "ARM64", set()), ("macos", "x86_64", set()), ("web", "wasm32", set())])
def test_a_get_only_where_an_engine_runs(system, arch, may):
    assert {kind for kind in [*manager.MODALITIES, "music"]
            if manager.runtime_supported(kind, system, arch)} == may


def test_an_older_system_gets_no_engine_that_would_not_start(monkeypatch):
    from karoptimus.adapters import here
    monkeypatch.setattr(here, "NAME", "linux")
    monkeypatch.setattr(manager.platform, "machine", lambda: "x86_64")
    for version, image, audio in (((2, 43), True, True), ((2, 35), False, True), ((2, 31), False, False),
                                  ((0, 0), False, False)):
        monkeypatch.setattr(manager, "system_version", lambda _, version=version: version)
        assert (manager.runs_here("image"), manager.runs_here("audio")) == (image, audio)


def test_only_models_with_an_engine_of_ours_can_be_opened():
    opened = {name for name, entry in ENTRIES.items() if manager.openable(entry, "linux", "x86_64")}
    assert {"sdxl-base-1.0-q4_0", "flux.1-schnell-q4_k_s", "wan2.1-t2v-1.3b", "whisper-large-v3-turbo-q5_0",
            "nomic-embed-text-v1.5-q8_0", EYES["id"]} <= opened
    assert not opened & {"kokoro-82m", "ace-step-v1-3.5b", "ltx-video-2b-v0.9.5"}
    assert manager.modality_of(EYES) == "vision" and manager.modality_of(SDXL) == "image"
    assert manager.modality_of(NOMIC) == "embed" and NOMIC["family"] in recipes.FINDERS


def test_no_model_comes_as_a_file_that_can_run_something():
    """`.pth`, `.pt` and `.ckpt` are pickles, and opening one may start any program."""
    for entry in [*ENTRIES.values(), *dictation.ENTRIES.values(), voice.ENTRY]:
        for part in manager.parts(entry):
            name = downloader.file_name(part.order.url)
            plain = name.startswith("ggml-") or "/voices/" in part.order.url      # whisper.cpp, and rows of numbers
            assert name.endswith((".gguf", ".safetensors", ".onnx")) or name.endswith(".bin") and plain, name
    for name in ("model.pth", "a.PT", "x.ckpt", "b.pkl", "pytorch_model.bin", "pytorch_model-00001-of-2.bin", "c.npz"):
        with pytest.raises(ValueError, match="could carry a program"):
            downloader.file_name(f"https://huggingface.co/a/b/resolve/c/{name}")


def test_each_license_can_be_read_before_the_download():
    entries = [*ENTRIES.values(), *dictation.ENTRIES.values(), voice.ENTRY]
    assert all(re.match(r"https://[\w./+-]+$", license_page(entry)) for entry in entries)
    assert license_page({"license": "Your own file"}) == ""


def test_every_release_is_pinned_to_one_file_of_its_makers():
    for (engine, _, _), build in BUILDS.items():
        assert re.fullmatch(r"[0-9a-f]{64}", build.sha256) and build.engine == engine and build.size > 1_000_000
        assert re.match(r"https://github\.com/(leejet/stable-diffusion\.cpp|ggml-org/whisper\.cpp)/releases/download/",
                        build.url)
        assert build.release in build.url
    files = {(build.sha256, build.url, build.size) for build in BUILDS.values()}
    assert len({sha256 for sha256, _, _ in files}) == len(files)
    # The microphone takes its library out of the same archive as the program for recordings. The Mac has no program.
    assert len(files) == len(BUILDS) - 2
    for system in ("linux", "windows"):
        assert BUILDS[WHISPER, system, "x86_64"].sha256 == BUILDS[EARS, system, "x86_64"].sha256


# ---- Onto this machine ----

def test_an_engine_is_fetched_checked_and_unpacked(served, cache):
    served(zipped(GOOD))
    assert not manager.installed(SD)
    seen = []
    done = manager.install(SD, say=lambda at, size: seen.append((at, size)))
    assert done.status == "ok" and done.path == cache / "runtimes/sd/sd-cli" and seen
    assert {path.name for path in (cache / "runtimes/sd").iterdir()} == {"sd-cli", "libsd.so", "LICENSE",
                                                                         manager.MANIFEST}
    assert manager.installed(SD) and manager.program(SD).read_bytes() == b"program"
    assert os.name != "posix" or os.access(manager.program(SD), os.X_OK)
    assert [path.name for path in (cache / "runtimes").iterdir()] == ["sd"]         # no archive stays


def test_a_tar_with_one_folder_and_links(served, cache):
    """Only the Linux release comes that way. Windows may forbid links, and its releases are archives without any."""
    if os.name != "posix":
        assert all(build.url.endswith(".zip") for (_, system, _), build in BUILDS.items() if system == "windows")
        return
    served(tarred({f"top/{name}": data for name, data in GOOD.items()}, {"top/libsd.so.1": "libsd.so"}))
    assert manager.install(SD).status == "ok"
    assert (cache / "runtimes/sd/libsd.so.1").readlink() == Path("libsd.so") and manager.program(SD)


def test_a_wrong_sum_leaves_nothing(served, cache):
    served(zipped(GOOD), "0" * 64)
    done = manager.install(SD)
    assert (done.status, done.help_code) == ("corrupt", "KO-NIC-01") and not manager.installed(SD)
    assert not list(cache.rglob("sd-cli"))


@pytest.mark.parametrize("archive", [
    zipped({"../sd-cli": b"x"}), zipped({"/sd-cli": b"x"}), zipped({"a/sd-cli": b"x", "b/lib.so": b"x"}),
    zipped({"a/b/sd-cli": b"x"}), zipped({"C:sd-cli": b"x"}), zipped(GOOD, link="lib.so"),
    zipped({"other": b"x"}), tarred({"sd-cli": b"x"}, {"lib.so": "/etc/passwd"}),
    tarred({"sd-cli": b"x"}, {"lib.so": "../../lib.so"}), b"no archive at all"])
def test_a_strange_archive_is_refused_and_nothing_is_written_outside(served, cache, archive, tmp_path):
    served(archive)
    cache.mkdir(parents=True)
    before = {path for path in tmp_path.rglob("*") if cache not in path.parents}
    assert manager.install(SD).status == "corrupt" and not manager.installed(SD)
    assert {path for path in tmp_path.rglob("*") if cache not in path.parents} == before
    assert not (cache / "runtimes/sd").exists()


def test_an_archive_that_swells_is_refused(served, monkeypatch):
    monkeypatch.setattr(manager, "MOST_UNPACKED", 10)
    served(zipped(GOOD))
    assert manager.install(SD).status == "corrupt"


@pytest.mark.parametrize("change", [
    lambda folder: (folder / "libsd.so").write_bytes(b"swapped"), lambda folder: (folder / "libsd.so").unlink(),
    lambda folder: (folder / "extra.so").write_bytes(b"planted")])
def test_a_file_that_changed_is_never_started(served, cache, change):
    served(zipped(GOOD))
    manager.install(SD)
    change(cache / "runtimes/sd")
    with pytest.raises(NotHere, match="changed"):
        manager.program(SD)


def test_a_new_release_replaces_the_old_one(served, cache):
    served(zipped(GOOD))
    manager.install(SD)
    served(zipped({"sd-cli": b"newer", "LICENSE": b"MIT"}))
    assert not manager.installed(SD)
    with pytest.raises(NotHere, match="isn't installed"):
        manager.program(SD)
    assert manager.install(SD).status == "ok" and manager.program(SD).read_bytes() == b"newer"
    assert not (cache / "runtimes/sd/libsd.so").exists()


# ---- One Get for everything ----

def test_one_get_brings_the_engine_and_every_file(served, cache, monkeypatch):
    archive = zipped(GOOD)
    build = served(archive)
    sum_ = hashlib.sha256(archive).hexdigest()
    entry = {"id": "two-halves", "kind": "image", "engine": "stable-diffusion.cpp", "family": "flux", "files": [
        {"url": build.url.replace("model.gguf", name), "size_bytes": len(archive), "sha256": sum_}
        for name in ("a.gguf", "b.gguf")]}
    assert manager.to_fetch(entry) == 3 * len(archive) and not manager.ready(entry)
    seen = []
    done = manager.get(entry, say=lambda at, size: seen.append((at, size)))
    assert done.status == "ok" and manager.ready(entry) and manager.to_fetch(entry) == 0
    assert seen == sorted(seen) and seen[-1] == (3 * len(archive), 3 * len(archive))
    assert manager.delete(entry, keep=frozenset({cache / "models/b.gguf"})) == len(archive)
    assert not (cache / "models/a.gguf").exists() and (cache / "models/b.gguf").exists()


def test_the_eyes_of_two_models_never_become_one():
    """Most makers call them mmproj-model-f16.gguf."""
    names = [part.target.name for entry in installed_models() if "eyes" in entry for part in manager.parts(entry)]
    assert len(set(names)) == len(names) and sum(EYES["id"] in name for name in names) == 1


def test_a_get_without_room_says_so_before_the_first_byte(monkeypatch):
    from karoptimus.runtime import room
    monkeypatch.setattr(room, "room", lambda folder: room.Room(3.0, 100.0))
    done = manager.get(WAN)
    assert done.status == "no_room" and "GB of room" in done.detail


# ---- How the engines are asked ----

def test_a_description_can_never_become_an_option():
    files = [Path("model.gguf")]
    asked = recipes.drawing("sdxl", files, "--backend cpu\n-o /etc/passwd", recipes.SHAPES[1], Path("out.png"), 7,
                            "Vulkan1", Path("p.png"))
    assert asked[asked.index("-p") + 1] == "backend cpu -o /etc/passwd" and asked.count("-o") == 1
    assert asked[asked.index("-W") + 1] == "1344" and asked[asked.index("--backend") + 1] == "vulkan1"
    with pytest.raises(ValueError, match="Describe"):
        recipes.drawing("sdxl", files, " -- \n", recipes.SHAPES[0], Path("out.png"), 7)


def test_a_small_card_or_none_changes_only_how_the_work_is_divided():
    files = [Path(name) for name in ("m", "v", "c", "t")]
    asked = [recipes.drawing("flux", files, "a fox", recipes.SHAPES[0], Path("out.png"), 7, *more) for more in (
        ("Vulkan1",), ("Vulkan1", None, None, True), (recipes.CPU,))]
    assert set(asked[1]) - set(asked[0]) == set(recipes.SMALL_CARD) and "--offload-to-cpu" not in asked[0]
    assert asked[2][asked[2].index("--backend") + 1] == "cpu"
    assert all(one[one.index("-s") + 1] == "7" and one[one.index("-W") + 1] == "1024" for one in asked)


def test_every_model_with_an_engine_has_a_recipe():
    for entry in installed_companions():
        if entry["engine"] == "stable-diffusion.cpp":
            recipe = recipes.RECIPES[entry["family"]]
            assert len(recipe.files) == len(entry["files"]) and len(recipe.sizes) == len(recipes.SHAPES)
            assert all(side % 16 == 0 for size in recipe.sizes for side in size)
            assert recipe.video == (entry["kind"] == "video")


def test_the_card_is_chosen_among_the_devices():
    two = ("ggml_vulkan: 0 = Intel(R) Graphics (Mesa) | uma: 1 | x\n"
           "ggml_vulkan: 1 = NVIDIA GeForce RTX 4090 Laptop GPU (NVIDIA) | uma: 0 | x")
    assert recipes.device_of(two, "NVIDIA GeForce RTX 4090 Laptop GPU") == recipes.device_of(two) == "Vulkan1"
    assert recipes.device_of(two.splitlines()[0]) == "Vulkan0"
    assert recipes.device_of("ggml_vulkan: 0 = llvmpipe (LLVM 20) (llvmpipe) | uma: 1 |") is None
    assert recipes.device_of("no devices") is None


@pytest.mark.parametrize("line, share, word", [
    ("  |=====>        |  2/20 -   2.64it/s - ETA 00:35", 0.18, "Step 2 of 20"),
    ("  |==>           |  1/20 -   3.55s/it - ETA 01:07", 0.14, "Step 1 of 20"),
    ("whisper_print_progress_callback: progress =  42%", 0.42, "Listening"),
    ("[I] sample completed in 10.40 s", 0.92, "Developing the picture")])
def test_the_progress_of_an_engine(line, share, word):
    assert recipes.progress(line) == (pytest.approx(share), word)


def test_loading_weights_is_no_step():
    assert recipes.progress("  |####   |  40/498 - 125.73MB/s") is None


# ---- The worker ----

def test_a_picture_comes_with_its_progress_and_proof(start, tmp_path):
    board = session.Studio(SDXL, tmp_path / "out", start=start)
    board.arbiter._held = nothing_held
    seen = []
    first = board.draw("A red fox, in the snow!", recipes.SHAPES[0], lambda share, word: seen.append(word))
    assert first.path.name == "a-red-fox-in-the-snow.png" and first.path.read_bytes() == b"picture"
    assert seen == ["Step 1 of 2", "Step 2 of 2"] and first.seconds > 0
    assert board.draw("A red fox, in the snow!", recipes.SHAPES[0]).path.name == "a-red-fox-in-the-snow-2.png"
    assert board.proof().status == "OK" and board.proof().external_connections == 0
    pid = board.arbiter.pid
    assert board.free() == 0.0 and board.arbiter.pid is None and born(pid) is None
    board.close()


def test_a_picture_that_fails_is_told_in_words(start, tmp_path):
    board = session.Studio(SDXL, tmp_path / "out", start=start)
    board.arbiter._held = nothing_held
    with pytest.raises(WorkerError, match="free graphics memory"):
        board.draw("too much memory", recipes.SHAPES[0])
    assert board.draw("a fox", recipes.SHAPES[0]).path.exists()         # the worker is still fine
    board.close()


def test_stop_ends_the_engine_and_keeps_the_worker(start, tmp_path):
    board = session.Studio(SDXL, tmp_path / "out", start=start)
    board.arbiter._held = nothing_held
    began = time.monotonic()
    with pytest.raises(WorkerError, match="Stopped"):
        board.draw("slow", recipes.SHAPES[0], lambda share, word: word == "Step 2 of 2" and board.stop())
    assert time.monotonic() - began < 20 and board.arbiter.pid
    board.close()


def test_the_engine_itself_is_watched(start, tmp_path):
    """The connection belongs to the engine, a program of others, and the watcher outside sees it anyway."""
    from karoptimus.karo.egress import ZeroEgressViolationError, planted_connection
    with planted_connection() as possible:
        pass
    if not possible:
        return          # without any network this machine can't even open such a socket
    board = session.Studio(SDXL, tmp_path / "out", start=start)
    board.arbiter._held = nothing_held
    with pytest.raises(ZeroEgressViolationError):
        board.draw("leak", recipes.SHAPES[0])
    board.close()
    assert board.proof().status == "FAIL"


def test_a_recording_becomes_text_and_leaves_no_file(start, tmp_path):
    (tmp_path / "talk.wav").write_bytes(b"RIFF")
    ear = session.Dictation(WHISPERS, tmp_path / "out", start=start)
    ear.arbiter._held = nothing_held
    found = ear.listen(tmp_path / "talk.wav")
    assert (found.text, found.lasts_s, found.language) == ("Hello world.", 9.0, "en")
    assert found.lines == [(0.0, "Hello"), (4.0, "world.")] and found.pace > 0
    assert not list((tmp_path / "out").iterdir()) and (tmp_path / "talk.wav").exists()
    ear.close()


# ---- Only one holds the card ----

def test_a_run_ends_the_worker_and_its_engine(start, tmp_path):
    """The engine is the worker's child. A test of the memory would be worthless if it stayed behind."""
    import threading
    board = session.Studio(SDXL, tmp_path / "out", start=start)
    board.arbiter._held = nothing_held
    said, ended = [], []

    def draw():
        try:
            board.draw("slow", recipes.SHAPES[0], lambda share, word: said.append(word))
        except (WorkerDied, WorkerError) as error:
            ended.append(error)
    drawing = threading.Thread(target=draw)
    drawing.start()
    until = time.monotonic() + 20
    while not said and time.monotonic() < until:
        time.sleep(0.05)
    kin = gpu_lease.family(board.arbiter.pid)
    assert len(kin) >= 2
    assert evict(held=nothing_held) is True
    drawing.join(20)
    assert ended and all(born(pid) != began for pid, began in kin.items())
    board.close()


# macOS answers when a program began only through another program. Nobody may start one once the door is closed.
ASKS_A_PROGRAM = """
import subprocess, sys
from karoptimus.runtimes import worker
worker.born = lambda pid: subprocess.run([sys.executable, "-c", "print('Tue Dec 29')"], capture_output=True, text=True,
                                         stdin=subprocess.DEVNULL, timeout=20).stdout.strip()
"""


def test_an_engine_starts_where_its_birth_has_to_be_asked_from_a_program(start, tmp_path):
    maker = start()
    command = maker._process.args
    maker.kill()
    maker = EngineWorker((*command[:2], ASKS_A_PROGRAM + command[2]))
    try:
        maker.load(SD)
        assert maker.draw(lambda text: None, family="sdxl", files=["model.gguf"], prompt="A red fox",
                          shape=recipes.SHAPES[0], out=str(tmp_path / "fox.png"), seed=1)["seconds"] > 0
        assert maker._kin and set(maker._kin.values()) == {"Tue Dec 29"}
    finally:
        maker.kill()


def test_who_comes_next_ends_the_one_before(start):
    """A chat, a picture and a recording never lie on the card together."""
    from test_worker import new_worker
    chat, board, ear = (GPULeaseArbiter(make, held=nothing_held) for make in (new_worker, start, start))
    holders = [chat, board, ear]
    for one in (chat, board, ear, chat):
        with one.use() as worker:
            assert isinstance(worker, Worker)
        assert [other.pid is not None for other in holders] == [other is one for other in holders]
        assert json.loads(gpu_lease.lease_path().read_text())["pid"] == one.pid
    chat.close()
    assert not gpu_lease.loaded()


def test_the_memory_of_a_worker_counts_its_engine_too(monkeypatch):
    monkeypatch.setattr(gpu_lease, "children", lambda pid: {pid + 1})
    lease = GPULeaseArbiter(lambda: None, held=lambda pid: 1.5)

    class Holder:
        pid, alive = 10, True
    lease._holder = Holder()
    assert lease.held_gb() == 3.0
    lease._holder = None


# ---- The conversation ----

@pytest.mark.parametrize("text, parts", [
    ("Hello", ("", "Hello")), ("<think>a b</think>\n\nHello", ("a b", "Hello")), ("<think>still", ("still", "")),
    ("<|channel>thought\na b<channel|>Hello", ("a b", "Hello")), ("<|channel>thought\nstill", ("still", "")),
    ("Use <think> as a tag", ("", "Use <think> as a tag"))])
def test_thoughts_stand_apart(text, parts):
    assert session.split_thoughts(text) == parts


def test_a_chat_remembers_and_drops_a_question_without_an_answer(cache):
    class Quick:
        pid, alive, watcher = os.getpid(), True, None
        asked: list = []

        def load(self, model, room, **more):
            return {"thinks": False} | more

        def chat(self, messages, most, say, wait_s, **more):
            self.asked.append(messages)
            if messages[-1]["content"] == "break":
                raise WorkerError("no")
            say("<think>hm</think>yes")
            return {"text": "<think>hm</think>yes", "tok_s": 50.0}

        def refused(self):
            return 0

        def stop(self):
            pass
        quit = kill = stop
    chat = session.Chat(EYES, start=Quick)
    chat.arbiter._held = nothing_held
    assert chat.ask("one", photos=("a.png",)).parts == ("hm", "yes") and chat.about["eyes"].endswith(".gguf")
    assert chat.about["patient"] and not chat.shared            # the person chose it, so a large one runs too
    with pytest.raises(WorkerError):
        chat.ask("break")
    chat.ask("two")
    told = Quick.asked[-1]
    assert [message["content"] for message in told[1:]] == ["one", "yes", "two"]        # without its thoughts
    assert told[1]["photos"] == ["a.png"] and [turn.text for turn in chat.turns][-2:] == ["two", "<think>hm</think>yes"]
    chat.new()
    assert chat.turns == []
    chat.close()


def test_the_right_workspace_for_each_model(tmp_path):
    kinds = {SDXL["id"]: session.Studio, WAN["id"]: session.Studio, WHISPERS["id"]: session.Dictation,
             EYES["id"]: session.Chat, NOMIC["id"]: session.Search}
    for name, kind in kinds.items():
        assert type(session.workspace(ENTRIES[name], tmp_path)) is kind
    assert session.workspace(WAN, tmp_path).video and not session.workspace(SDXL, tmp_path).video


def test_whisper_reads_only_what_it_can(monkeypatch):
    from karoptimus.runtimes import worker
    assert WHISPER in manager.NAMES and worker.hears("a.WAV") and worker.hears("a.mp3") and not worker.hears("a.txt")
    monkeypatch.setattr(worker.shutil, "which", lambda name: None)
    assert not worker.hears("a.m4a")
    monkeypatch.setattr(worker.shutil, "which", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    assert worker.hears("a.m4a")
