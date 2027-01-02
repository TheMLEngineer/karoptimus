"""The finished apps: how one starts its own Python, what lies in an archive, and what it is built from."""

import importlib.util
import json
import os
import re
import subprocess
import sys
import tarfile
import tomllib
import zipfile

import pytest
from conftest import ROOT

import karoptimus
from karoptimus.adapters.process import for_others, packaged, python
from karoptimus.karo import worker
from karoptimus.shells.app import jobs, proof

found = importlib.util.spec_from_file_location("build_flet_desktop", ROOT / "packaging" / "build_flet_desktop.py")
builder = importlib.util.module_from_spec(found)
found.loader.exec_module(builder)


def test_an_installed_package_starts_its_modules_with_the_python_beside_it():
    assert not packaged({}) and packaged({"FLET_DART_BRIDGE_PORT": "1"})
    assert python("karoptimus.shells.cli") == (sys.executable, "-m", "karoptimus.shells.cli") == jobs.COMMAND
    assert worker.COMMAND == (sys.executable, "-m", "karoptimus.karo.worker")


def test_the_line_for_a_finished_app_begins_as_its_window_program_wants_it_and_works():
    """The window program only stays shut if the words after -c begin like this."""
    line = python("karoptimus.shells.cli", inside=True)
    assert line[0] == sys.executable and line[-2].startswith("from multiprocessing.") and line[-3] == "-c"
    done = subprocess.run([*line, "--version"], capture_output=True, text=True, timeout=60, cwd=ROOT)
    assert done.returncode == 0 and done.stdout.split()[-1] == karoptimus.__version__, done.stderr
    # the words of a command arrive as they are, and a helper process of its own can start from it
    done = subprocess.run([*line, "verify-detector"], capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert done.returncode == 0 and "4 of 4 = VERIFIED" in done.stdout, done.stderr


def test_a_foreign_program_never_gets_the_python_of_the_app():
    ours = {"PYTHONHOME": "/app", "PYTHONPATH": "/app/site-packages", "PATH": "/usr/bin"}
    assert for_others(ours) == ours         # set by the person, so it stays
    assert for_others(ours | {"FLET_DART_BRIDGE_PORT": "1"}) == {"PATH": "/usr/bin", "FLET_DART_BRIDGE_PORT": "1"}


def test_main_opens_no_window_when_a_helper_process_loads_it():
    assert 'if __name__ == "__main__":' in (ROOT / "main.py").read_text(encoding="utf-8")


def test_the_proof_tells_every_answer_and_every_error(tmp_path, monkeypatch):
    monkeypatch.setattr(proof, "STEPS", (("--version",), ("replay", "nothing.zip")))
    monkeypatch.setattr(proof, "engine", lambda: {"version": "1"})
    monkeypatch.setattr(proof, "graphics", lambda: {"version": "1"})
    monkeypatch.setattr(proof, "studio", lambda _: {})
    monkeypatch.setattr(proof, "chat", lambda: {"said": "Paris"})
    proof.write(tmp_path / "a.json")
    told = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert told["version"] == karoptimus.__version__ and told["packaged"] is False
    # The last one is the command that a timer would start. Without a choice it has nothing to do.
    assert [step["exit"] == 0 for step in told["steps"]] == [True, False, True] and told["steps"][1]["said"]
    assert told["speech"]["error"].startswith("FileNotFoundError")      # nobody laid a recording beside the file

    def broken(_):
        raise OSError("no room")
    monkeypatch.setattr(proof, "answers", broken)
    proof.write(tmp_path / "b.json")
    assert json.loads((tmp_path / "b.json").read_text(encoding="utf-8")) == {"error": "OSError: no room"}


@pytest.fixture
def built(tmp_path):
    """What `flet build` leaves behind, in small."""
    folder = tmp_path / "linux"
    libraries = folder / "site-packages" / "llama_cpp" / "lib"
    libraries.mkdir(parents=True)
    (folder / "karoptimus").write_bytes(b"program")
    for name in ("libllama.so", "libllama.so.1", "libllama.so.1.0.0"):
        (libraries / name).write_bytes(b"the same")
    (folder / "site-packages" / "lib64").mkdir()
    (folder / "site-packages" / "lib64" / "libllama.so").write_bytes(b"the same")
    (libraries / "libggml.so").write_bytes(b"older")
    (libraries / "libggml.so.1").write_bytes(b"newer")
    return folder


def test_an_archive_holds_one_folder_with_the_app_and_its_licenses(built, tmp_path):
    archive = builder.pack("windows", built, tmp_path / "out")
    names = set(zipfile.ZipFile(archive).namelist())
    assert archive.name == "karoptimus-windows-x64.zip" and {name.split("/")[0] for name in names} == {archive.stem}
    assert not any("lib64" in name for name in names)
    assert {f"{archive.stem}/{name}" for name in ("LICENSE.txt", "NOTICE.txt", "karoptimus")} <= names
    if os.name == "posix":      # links belong to the Linux archive, and that one is only ever made on Linux
        archive = builder.pack("linux", built, tmp_path / "out")
        with tarfile.open(archive) as packed:
            inside = {entry.name.split("/", 1)[-1]: entry for entry in packed}
        assert {(entry.uid, entry.gid, entry.uname, entry.gname) for entry in inside.values()} == {(0, 0, "", "")}
        libraries = "site-packages/llama_cpp/lib/"
        assert inside[libraries + "libllama.so"].linkname == inside[libraries + "libllama.so.1"].linkname
        assert inside[libraries + "libllama.so"].linkname == "libllama.so.1.0.0"
        assert not inside[libraries + "libggml.so"].issym()      # not the same file, so it stays
        assert "LICENSE.txt" in inside


def test_a_build_takes_ready_packages_only_and_no_foreign_server_for_the_window():
    for target in builder.ARCHIVES:
        command, words = builder.command(target), builder.environment(target)
        assert "--no-cdn" in command and target in command and words["PIP_ONLY_BINARY"] == ":all:"
        assert ("--no-rich-output" in command) == (target == "windows")
        assert words["PIP_EXTRA_INDEX_URL"].endswith("metal" if target == "macos" else "vulkan")


def test_the_apps_hold_what_the_extras_name():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras, flet = project["project"]["optional-dependencies"], project["tool"]["flet"]
    for system in builder.ARCHIVES:
        wanted = {line.split(";")[0].strip() for name in (system, "gui", "ai") for line in extras[name]}
        names = {re.split(r"[<>=\[]", line)[0] for line in wanted}
        inside = {re.split(r"[<>=\[]", line)[0] for line in flet[system]["dependencies"]}
        assert inside == names, system
        assert flet[system]["cleanup"]["packages"] is False, "wgpu needs its header file"
    assert flet["macos"]["target_arch"] == ["arm64"]
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    build = (ROOT / ".github/workflows/desktop.yml").read_text(encoding="utf-8")
    assert all(name in release and name in build for name in builder.ARCHIVES.values())
    assert ".apk" not in release, "GitHub has no key for it, and an app with a throw-away key goes to nobody"
