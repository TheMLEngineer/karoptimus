"""The K in the dock of a Linux desktop: what the window writes, what install.sh writes, and what uninstall.sh leaves.

Everything happens in folders of the test. The two scripts really run on Linux, with a made-up app and a home of its
own. tools/try_desktop.py does the same with the finished app.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from karoptimus.engine import desktop_entry
from karoptimus.engine.desktop_entry import APP_ID, MARK, SIZES, entry, installed_place, program_of, register, wanted

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "packaging/linux"
LINUX = sys.platform.startswith("linux")
FINISHED = {"FLET_DART_BRIDGE_PORT": "1"}


@pytest.fixture(autouse=True)
def no_refresh(monkeypatch):
    """The two helpers of the desktop would only see folders of the test, but nobody has to wait for them."""
    asked = []
    monkeypatch.setattr(desktop_entry.subprocess, "run", lambda command, **more: asked.append((command, more)))
    return asked


def app(folder: Path) -> Path:
    """A finished app without its insides."""
    for size in SIZES:
        icon = folder / f"share/icons/hicolor/{size}x{size}/apps/{APP_ID}.png"
        icon.parent.mkdir(parents=True)
        icon.write_bytes(desktop_entry.PNG + str(size).encode())
    drawn = folder / f"share/icons/hicolor/scalable/apps/{APP_ID}.svg"
    drawn.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "assets/k_mark.svg", drawn)
    (folder / "site-packages").mkdir()
    program = folder / "karoptimus"
    program.write_text("#!/bin/sh\necho the window\n")
    program.chmod(0o755)
    for script in ("install.sh", "uninstall.sh"):
        shutil.copyfile(SCRIPTS / script, folder / script)
        (folder / script).chmod(0o755)
    return program


def test_the_first_start_puts_the_k_where_the_desktop_looks(tmp_path):
    program, data = app(tmp_path / "Down loads" / "karoptimus-linux-x64"), tmp_path / "data"
    new = register(program, data, tmp_path)
    names = {path.relative_to(data).as_posix() for path in new}
    assert names == {f"applications/{APP_ID}.desktop", f"icons/hicolor/scalable/apps/{APP_ID}.svg",
                     *(f"icons/hicolor/{size}x{size}/apps/{APP_ID}.png" for size in SIZES)}
    lines = (data / f"applications/{APP_ID}.desktop").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "[Desktop Entry]"
    once, twice = (str(program).replace("\\", "\\" * times) for times in (2, 4))     # a test on Windows has them
    assert {f'Exec="{twice}" %U', f"TryExec={once}", f"Icon={APP_ID}", f"StartupWMClass={APP_ID}",
            "Name=KarOptimus", "Type=Application", MARK} <= set(lines)
    assert "NoDisplay" not in "".join(lines)        # it belongs into the app grid too
    assert (data / f"icons/hicolor/scalable/apps/{APP_ID}.svg").read_bytes() == (
        ROOT / "assets/k_mark.svg").read_bytes()


def test_the_second_start_changes_nothing(tmp_path, no_refresh):
    program, data = app(tmp_path / "app"), tmp_path / "data"
    assert register(program, data, tmp_path) and register(program, data, tmp_path) == []
    assert len([command for command, _ in no_refresh if "update-desktop-database" in command[0]]) <= 1


def test_an_old_icon_and_the_entry_of_an_older_version_are_replaced(tmp_path):
    """The blue check mark of the first versions, and the hidden entry that Flet writes while a window is open."""
    program, data = app(tmp_path / "app"), tmp_path / "data"
    old = data / f"icons/hicolor/256x256/apps/{APP_ID}.png"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"a blue check mark")
    place = data / f"applications/{APP_ID}.desktop"
    place.parent.mkdir(parents=True)
    place.write_text("[Desktop Entry]\nExec=\"/gone\" %U\nIcon=/run/icon.png\nNoDisplay=true\nX-Flet-Generated=true\n")
    register(program, data, tmp_path)
    assert old.read_bytes().startswith(desktop_entry.PNG)
    told = place.read_text()
    assert "X-Flet-Generated" not in told and "NoDisplay" not in told and f"Icon={APP_ID}" in told


def test_an_app_that_moved_is_found_again(tmp_path):
    data = tmp_path / "data"
    register(app(tmp_path / "one"), data, tmp_path)
    register(moved := app(tmp_path / "two"), data, tmp_path)
    assert program_of((data / f"applications/{APP_ID}.desktop").read_text()) == moved


def test_a_copy_that_is_only_tried_out_leaves_the_installed_one_in_the_dock(tmp_path):
    home, data = tmp_path / "home", tmp_path / "data"
    installed, tried = app(installed_place(home)), app(tmp_path / "Downloads/app")
    place = data / f"applications/{APP_ID}.desktop"
    register(installed, data, home)
    register(tried, data, home)
    assert program_of(place.read_text()) == installed
    if os.name == "posix":
        installed.unlink()          # and once it's gone the other one takes over
        register(tried, data, home)
        assert program_of(place.read_text()) == tried


def test_a_link_that_somebody_made_stays(tmp_path):
    if os.name != "posix":
        return
    program, data = app(tmp_path / "app"), tmp_path / "data"
    (kept := tmp_path / "kept.desktop").write_text("mine")
    (data / "applications").mkdir(parents=True)
    (data / f"applications/{APP_ID}.desktop").symlink_to(kept)
    register(program, data, tmp_path)
    assert kept.read_text() == "mine"


def test_a_picture_that_is_none_is_refused(tmp_path):
    program, data = app(tmp_path / "app"), tmp_path / "data"
    (program.parent / f"share/icons/hicolor/48x48/apps/{APP_ID}.png").write_bytes(b"<html>")
    with pytest.raises(ValueError, match="no picture"):
        register(program, data, tmp_path)
    assert not (data / f"applications/{APP_ID}.desktop").exists()


@pytest.mark.parametrize("name", ["100%", "two\nlines", "a\ttab"])
def test_a_path_that_no_entry_can_name_is_refused(name):
    with pytest.raises(ValueError, match="can't stand"):
        entry(Path("/opt") / name / "karoptimus")


@pytest.mark.parametrize("variables, system, right", [
    (FINISHED | {"WAYLAND_DISPLAY": "wayland-0"}, "linux", True), (FINISHED | {"DISPLAY": ":0"}, "linux", True),
    (FINISHED, "linux", False), ({"DISPLAY": ":0"}, "linux", False), (FINISHED | {"DISPLAY": ":0"}, "darwin", False),
    (FINISHED | {"DISPLAY": ":0"}, "win32", False),
    *((FINISHED | {"DISPLAY": ":0", name: "1"}, "linux", False)
      for name in ("PYTEST_CURRENT_TEST", "FLATPAK_ID", "SNAP", "APPIMAGE"))])
def test_only_the_finished_app_with_a_screen_registers_itself(variables, system, right):
    assert wanted(variables, system) is right


def test_no_test_ever_touches_the_real_desktop():
    assert not wanted(dict(os.environ) | FINISHED, "linux")


def test_the_folder_follows_the_rules_of_the_desktop(tmp_path):
    assert desktop_entry.data_home({"XDG_DATA_HOME": "/somewhere"}) == Path("/somewhere")
    for none in ({}, {"XDG_DATA_HOME": ""}, {"XDG_DATA_HOME": "relative"}):     # a relative one doesn't count
        assert desktop_entry.data_home(none) == Path.home() / ".local/share"


def test_the_helpers_of_the_desktop_can_neither_hang_nor_ask_nor_be_missed(tmp_path, monkeypatch):
    asked = []

    def slow(command, **more):
        asked.append((command, more))
        raise subprocess.TimeoutExpired(command, more["timeout"])
    monkeypatch.setattr(desktop_entry.subprocess, "run", slow)
    monkeypatch.setattr(desktop_entry.shutil, "which", lambda name: f"/usr/bin/{name}")
    (tmp_path / "icons/hicolor").mkdir(parents=True)
    desktop_entry.refresh(tmp_path)
    assert [Path(command[0]).name for command, _ in asked] == ["update-desktop-database"]
    (tmp_path / "icons/hicolor/icon-theme.cache").write_bytes(b"")
    desktop_entry.refresh(tmp_path)
    assert [Path(command[0]).name for command, _ in asked[1:]] == ["update-desktop-database", "gtk-update-icon-cache"]
    assert all(more["shell"] is False and more["timeout"] <= 15 and more["stdin"] == subprocess.DEVNULL
               for _, more in asked)
    monkeypatch.setattr(desktop_entry.shutil, "which", lambda name: None)
    desktop_entry.refresh(tmp_path / "not there")


def test_a_window_opens_even_if_the_dock_says_no(monkeypatch, capsys):
    def broken():
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(desktop_entry, "wanted", lambda: True)
    monkeypatch.setattr(desktop_entry, "register", broken)
    desktop_entry.show_our_sign()
    assert "the dock may show another icon" in capsys.readouterr().err


# ---- The two scripts, for real ----

def script(path: Path, home: Path, *words: str, **more: str) -> subprocess.CompletedProcess:
    return REAL_RUN(["/bin/sh", str(path), *words], env={"PATH": os.environ["PATH"], "HOME": str(home)} | more,
                    capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)


REAL_RUN = subprocess.run
ODD = ["home", "a home", "ä'ö & co", 'say "hi" $HOME `x`', "back\\slash"]


def everything_in(folder: Path) -> set[str]:
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file() or path.is_symlink()}


@pytest.mark.parametrize("name", ODD if LINUX else ["home"])
def test_install_and_uninstall_leave_nothing_behind(tmp_path, name):
    if not LINUX:
        return
    home, unpacked = tmp_path / name, tmp_path / "unpacked"
    home.mkdir()
    app(unpacked)
    before = everything_in(home)
    done = script(unpacked / "install.sh", home)
    assert done.returncode == 0, done.stderr
    program, data = installed_place(home) / "karoptimus", home / ".local/share"
    place = data / f"applications/{APP_ID}.desktop"
    assert place.read_text(encoding="utf-8") == entry(program)          # to the letter what the window writes
    assert program_of(place.read_text(encoding="utf-8")) == program
    assert register(program, data, home) == []                          # so its first start has nothing to do
    command = home / ".local/bin/karoptimus"
    assert REAL_RUN([str(command)], capture_output=True, text=True, timeout=10).stdout == "the window\n"
    assert script(unpacked / "install.sh", home).returncode == 0        # an update, over the old one
    assert script(installed_place(home) / "install.sh", home).returncode == 0
    (data / APP_ID / "data").mkdir(parents=True)                        # as the frame of the window does
    assert not list((home / ".local/opt").glob("karoptimus.*"))
    done = script(installed_place(home) / "uninstall.sh", home)
    assert done.returncode == 0 and "removed" in done.stdout, done.stderr
    assert everything_in(home) - {".local/share/applications/mimeinfo.cache"} == before
    assert not [path for path in home.rglob("*") if "karoptimus" in path.name]


def test_the_reports_and_models_stay_unless_somebody_wants_them_gone(tmp_path):
    if not LINUX:
        return
    app(tmp_path / "unpacked")
    kept = [tmp_path / ".local/state/karoptimus/pulse.db", tmp_path / ".cache/karoptimus/models/a.gguf"]
    for path in kept:
        path.parent.mkdir(parents=True)
        path.write_text("mine")
    script(tmp_path / "unpacked/install.sh", tmp_path)
    done = script(installed_place(tmp_path) / "uninstall.sh", tmp_path)
    assert all(path.exists() for path in kept) and done.stdout.count("Still here:") == 2
    done = script(tmp_path / "unpacked/uninstall.sh", tmp_path, "--everything")
    assert not any(path.parent.exists() for path in kept[:1]) and not (tmp_path / ".cache/karoptimus").exists()
    assert done.stdout.count("Deleted:") == 2
    assert script(tmp_path / "unpacked/uninstall.sh", tmp_path, "--all").returncode == 1


def test_what_belongs_to_others_stays(tmp_path):
    """A `karoptimus` from uv, an entry of another copy, a folder of the same name, timers of another copy."""
    if not LINUX:
        return
    app(tmp_path / "unpacked")
    command = tmp_path / ".local/bin/karoptimus"
    command.parent.mkdir(parents=True)
    command.write_text("from uv")
    timers = tmp_path / ".config/systemd/user"
    timers.mkdir(parents=True)
    (tmp_path / "bin").mkdir()          # a systemctl that only remembers what it was asked
    (asked := tmp_path / "bin/systemctl").write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/asked"\n')
    asked.chmod(0o755)
    path = {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"}
    for job, where in (("pulse", installed_place(tmp_path)), ("quick", Path("/opt/other"))):
        (timers / f"karoptimus-schedule-{job}.service").write_text(
            f'# written by karoptimus schedule\nExecStart="{where}/karoptimus" "-P"\n')
        (timers / f"karoptimus-schedule-{job}.timer").write_text("# written by karoptimus schedule\n")
    done = script(tmp_path / "unpacked/install.sh", tmp_path, **path)
    assert done.returncode == 0 and "stays as it is" in done.stdout and command.read_text() == "from uv"
    other = app(tmp_path / "other")
    (place := tmp_path / f".local/share/applications/{APP_ID}.desktop").write_text(entry(other))
    assert script(installed_place(tmp_path) / "uninstall.sh", tmp_path, **path).returncode == 0
    assert program_of(place.read_text()) == other and command.read_text() == "from uv"
    assert (tmp_path / f".local/share/icons/hicolor/48x48/apps/{APP_ID}.png").exists()
    assert {one.name for one in timers.iterdir()} == {"karoptimus-schedule-quick.service",
                                                      "karoptimus-schedule-quick.timer"}
    assert "disable --now karoptimus-schedule-pulse.timer" in (tmp_path / "asked").read_text()
    assert "quick" not in (tmp_path / "asked").read_text()
    strange = installed_place(tmp_path)
    strange.mkdir(parents=True)
    (strange / "diary.txt").write_text("mine")
    for name in ("install.sh", "uninstall.sh"):
        done = script(tmp_path / "unpacked" / name, tmp_path, **path)
        assert done.returncode == 1 and "isn't from KarOptimus" in done.stderr
    assert (strange / "diary.txt").read_text() == "mine"


def test_an_open_app_is_never_replaced_or_removed(tmp_path):
    if not LINUX:
        return
    app(tmp_path / "unpacked")
    assert script(tmp_path / "unpacked/install.sh", tmp_path).returncode == 0
    program = installed_place(tmp_path) / "karoptimus"
    program.unlink()
    shutil.copy2(os.path.realpath("/bin/sh"), program)
    with subprocess.Popen([str(program), "-c", "read line"], stdin=subprocess.PIPE) as window:
        try:
            for path in (tmp_path / "unpacked/install.sh", installed_place(tmp_path) / "uninstall.sh"):
                done = script(path, tmp_path)
                assert done.returncode == 1 and "Close it first" in done.stderr
        finally:
            window.kill()
    assert script(installed_place(tmp_path) / "uninstall.sh", tmp_path).returncode == 0


def test_a_script_without_its_app_changes_nothing(tmp_path):
    if not LINUX:
        return
    (tmp_path / "home").mkdir()
    done = script(SCRIPTS / "install.sh", tmp_path / "home")
    assert done.returncode == 1 and "Unpack the whole archive" in done.stderr
    assert everything_in(tmp_path / "home") == set()


def test_the_scripts_ask_for_no_rights_and_fetch_nothing():
    for name in ("install.sh", "uninstall.sh"):
        text = (SCRIPTS / name).read_text(encoding="utf-8")
        assert text.startswith("#!/bin/sh\n") and "\r" not in text and "\nset -eu\n" in text
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for word in ("sudo", "curl", "wget", "eval ", "pkexec", "/usr/", "/etc/", "http"):
            assert word not in code, (name, word)
        assert 'id -u' in code      # and nobody runs them as root by accident
