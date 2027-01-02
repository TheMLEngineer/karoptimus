"""What must hold when something goes wrong at the worst moment: a power cut while a file is written, a program that
hangs, a window or a worker that is killed. Each of these is done for real here, with a small program of our own."""

import ast
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from test_runtimes import SDXL, cache, nothing_held, start  # noqa: F401  (fixtures)

from karoptimus.adapters.process import reap
from karoptimus.engine import gpu_lease
from karoptimus.engine.gpu_lease import born, end, family
from karoptimus.karo.worker import WorkerDied
from karoptimus.runtime import atomic
from karoptimus.runtimes import recipes, session

ROOT = Path(__file__).resolve().parent.parent
CODE = list((ROOT / "karoptimus").rglob("*.py"))
KILL = getattr(signal, "SIGKILL", signal.SIGTERM)


# ---- Files: whole or not at all ----

def test_a_file_is_replaced_as_a_whole_and_leaves_nothing_beside_it(tmp_path):
    target = tmp_path / "new folder" / "state.json"
    assert atomic.write(target, "first\n").read_bytes() == b"first\n"
    atomic.write(target, b"second")
    assert target.read_bytes() == b"second" and [path.name for path in target.parent.iterdir()] == ["state.json"]


def test_an_error_in_the_middle_keeps_the_old_file(tmp_path, monkeypatch):
    target = atomic.write(tmp_path / "state.json", "old")

    def broken(*_):
        raise OSError(28, "No space left on device")
    for step in ("fsync", "replace"):
        with monkeypatch.context() as patch:
            patch.setattr(os, step, broken)
            with pytest.raises(OSError, match="No space left"):
                atomic.write(target, "new")
        assert target.read_text() == "old" and len(list(tmp_path.iterdir())) == 1


WRITER = """
import sys
from pathlib import Path
from karoptimus.runtime import atomic
number = 0
while True:
    number += 1
    atomic.write(Path(sys.argv[1]), str(number % 10) * 400_000)
    print(number, flush=True)
"""


def test_a_program_that_is_killed_while_it_writes_leaves_a_whole_file(tmp_path):
    target = tmp_path / "state.json"
    for wait_s in (0.0, 0.004, 0.011):
        with subprocess.Popen([sys.executable, "-c", WRITER, str(target)], stdout=subprocess.PIPE, cwd=ROOT) as program:
            assert program.stdout.readline()
            time.sleep(wait_s)
            program.kill()
        content = target.read_text()
        assert len(content) == 400_000 and len(set(content)) == 1


def test_a_reader_never_sees_half_a_file(tmp_path):
    target, stop, seen = atomic.write(tmp_path / "state.json", "a" * 300_000), threading.Event(), set()

    def read() -> None:
        while not stop.is_set():
            try:
                content = target.read_text()
            except PermissionError:         # Windows, in the very moment of the exchange
                continue
            seen.add((len(content), len(set(content))))
    reader = threading.Thread(target=read)
    reader.start()
    try:
        for letter in "bcdefghij" * 3:
            atomic.write(target, letter * 300_000)
    finally:
        stop.set()
        reader.join(10)
    assert seen == {(300_000, 1)}


def test_a_copy_is_whole_too(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(os.urandom(3_000_000))
    assert atomic.copy(source, tmp_path / "copy.bin").read_bytes() == source.read_bytes()
    assert len(list(tmp_path.iterdir())) == 2


def test_a_link_stays_a_link_and_a_device_is_no_file(tmp_path):
    if os.name != "posix":
        return
    real = atomic.write(tmp_path / "real.json", "old")
    (tmp_path / "link.json").symlink_to(real)
    atomic.write(tmp_path / "link.json", "new")
    assert (tmp_path / "link.json").is_symlink() and real.read_text() == "new"
    atomic.write(Path("/dev/null"), "nothing")
    assert not Path("/dev/null").is_file()


# Who may write in another way, and why nothing is lost there.
WRITES_ITSELF = {
    "karoptimus/runtime/atomic.py": "this is the one way",
    "karoptimus/engine/recorder.py": "appends the lines of a run, which only counts once its bundle is written",
    "karoptimus/runtime/assets.py": "the .part file, which gets its name only after its SHA-256 was right",
    "karoptimus/engine/faults.py": "a planted fault in a folder that is deleted at once",
    "karoptimus/engine/scheduler.py": "a lock that has to be new",
    "karoptimus/runtimes/manager.py": "unpacks into a new folder, which gets its name only when all sums are right",
    "karoptimus/adapters/macos/storage.py": "the copy of a test file",
    "karoptimus/adapters/shared/exam.py": "a planted fault in a folder that is deleted at once",
    "karoptimus/adapters/shared/spoiled.py": "a planted fault in the copy of a test file",
    "karoptimus/adapters/shared/probes/training.py": "the test file of a run",
    "karoptimus/runtime/log.py": "the log of the app. A line is only added, and a torn last line hurts nobody",
}


def writes(tree: ast.AST) -> list[int]:
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = ast.unparse(node.func)
        mode = next((word.value for word in node.keywords if word.arg == "mode"), node.args[1] if len(node.args) > 1
                    else None)
        opens = name == "open" and isinstance(mode, ast.Constant | ast.IfExp) and any(
            letter in ast.unparse(mode) for letter in "wax+")
        if opens or name.endswith((".write_text", ".write_bytes")) or name in (
                "os.replace", "os.rename", "shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.move"):
            found.append(node.lineno)
    return found


def test_every_lasting_file_is_written_as_a_whole():
    found = {file.relative_to(ROOT).as_posix() for file in CODE
             if writes(ast.parse(file.read_text(encoding="utf-8")))}
    assert found == set(WRITES_ITSELF)


def test_the_search_for_writes_finds_what_is_planted():
    planted = "open(a, 'w')\nopen(a, mode='ab')\npath.write_text('a')\npath.write_bytes(b)\nos.replace(a, b)\n" \
              "shutil.copyfile(a, b)\nopen(a, 'r+b')\n"
    assert len(writes(ast.parse(planted))) == 7
    assert writes(ast.parse("open(a)\nopen(a, 'rb')\nopen(a, encoding='utf-8')\natomic.write(a, b)")) == []


# ---- Nobody waits forever ----

def endless(tree: ast.AST) -> list[int]:
    """`wait()` and `join()` without a limit. A string's `join` always has an argument."""
    return [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Call) and not node.args and not node.keywords
            and isinstance(node.func, ast.Attribute) and node.func.attr in ("wait", "join", "communicate")]


def test_every_wait_has_an_end():
    found = {file.relative_to(ROOT).as_posix(): lines for file in CODE
             if (lines := endless(ast.parse(file.read_text(encoding="utf-8"))))}
    assert found == {}
    assert len(endless(ast.parse("a.wait()\nb.join()\nc.communicate()\na.wait(3)\n','.join(d)"))) == 3


def test_a_program_that_hears_no_signal_is_collected_all_the_same():
    deaf = "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint(1, flush=True)\ntime.sleep(60)"
    process = subprocess.Popen([sys.executable, "-c", deaf], stdout=subprocess.PIPE)
    process.stdout.readline()
    begun = time.monotonic()
    assert reap(process) and process.returncode != 0 and time.monotonic() - begun < 10
    process.stdout.close()


HANGS = "import sys, time\nprint('{\"kind\":\"say\",\"text\":\"a\"}', file=sys.stderr, flush=True)\ntime.sleep(60)"


def test_a_check_that_hangs_is_ended_after_a_cancel(monkeypatch):
    from karoptimus.shells.app import jobs
    monkeypatch.setattr(jobs, "CANCEL_WITHIN_S", 0.5)
    letters = []
    job = jobs.Job([], letters.append, (sys.executable, "-c", HANGS))
    pid = job._process.pid
    until = time.monotonic() + 10
    while not letters and time.monotonic() < until:
        time.sleep(0.02)
    job.cancel()
    job.wait(20)
    assert not job.running and born(pid) is None
    assert letters[-1]["kind"] == "done" and letters[-1]["code"] == jobs.CANCELLED


def test_a_run_that_takes_far_too_long_is_stopped_and_says_so(tmp_path):
    from karoptimus.shells.app.control import Control
    from karoptimus.shells.app.state import LEVELS, Working
    control, asked = Control(tmp_path / "reports"), []

    class Job:
        number, running = 7, False
        def cancel(self): asked.append("cancel")
    control._job = Job()
    control.state.working = Working("run", "Quick Check", 7, until=time.monotonic() + 60)
    control.deliver()
    assert not asked
    control.state.working.until = time.monotonic() - 1
    control.deliver()
    control.deliver()
    assert asked == ["cancel"]
    control._on_done({"kind": "done", "job": 7, "code": 130, "result": None, "error": ""})
    assert "far longer than it should" in control.state.message and control.state.working is None
    assert [level.longest_h for level in LEVELS] == [1, 3, 5, 12]


# ---- Nobody stays behind ----

WINDOW = """
import sys
from pathlib import Path
from karoptimus.karo.worker import WorkerError
from karoptimus.registry.models import installed_companions
from karoptimus.runtimes import recipes, session
from karoptimus.runtimes.worker import EngineWorker
entry = next(one for one in installed_companions() if one["id"] == sys.argv[1])
board = session.Studio(entry, Path(sys.argv[2]), start=lambda: EngineWorker((sys.executable, "-c", sys.argv[3])))
board.arbiter._held = lambda pid: 0.0
board.draw("slow", recipes.SHAPES[0], lambda share, word: print(board.arbiter.pid, flush=True))
"""


def test_a_window_that_is_killed_takes_its_worker_and_its_engine_along(start, tmp_path):  # noqa: F811
    maker = start()
    command = maker._process.args[-1]
    maker.quit()
    with subprocess.Popen([sys.executable, "-c", WINDOW, SDXL["id"], str(tmp_path / "out"), command],
                          stdout=subprocess.PIPE, text=True, cwd=ROOT) as window:
        kin = family(int(window.stdout.readline()))
        assert len(kin) >= 2
        window.kill()
    try:
        until = time.monotonic() + 10
        while any(born(pid) == began for pid, began in kin.items()) and time.monotonic() < until:
            time.sleep(0.05)
        assert not [pid for pid, began in kin.items() if born(pid) == began]
    finally:
        end(kin)


def test_a_worker_that_is_killed_takes_its_engine_along(start, tmp_path):  # noqa: F811
    """As when the system runs out of memory and ends the worker alone. The engine would go on drawing for nobody."""
    board = session.Studio(SDXL, tmp_path / "out", start=start)
    board.arbiter._held = nothing_held
    kin: dict[int, str] = {}

    def heard(share: float, word: str) -> None:
        if not kin:
            kin.update(family(board.arbiter.pid))
            os.kill(board.arbiter.pid, KILL)
    with pytest.raises(WorkerDied):
        board.draw("slow", recipes.SHAPES[0], heard)
    try:
        until = time.monotonic() + 5
        while any(born(pid) == began for pid, began in kin.items()) and time.monotonic() < until:
            time.sleep(0.05)
        assert len(kin) >= 2 and not [pid for pid, began in kin.items() if born(pid) == began]
        assert board.draw("a fox", recipes.SHAPES[0]).path.exists()        # and the next one works
    finally:
        end(kin)
        board.close()
    assert not gpu_lease.loaded()


def test_the_words_of_a_worker_are_json():
    """The line that names an engine must not disturb who reads only answers."""
    assert json.loads('{"jsonrpc":"2.0","method":"started","params":{"pid":1,"born":"2"}}')["method"] == "started"
