"""What a person copies after an error: enough to find it, and nothing about them."""

import json
import sys
from types import SimpleNamespace

import pytest
from conftest import ROOT

from karoptimus.engine import diagnostics
from karoptimus.engine.recorder import private_words


def caught(text):
    try:
        raise KeyError(text)
    except KeyError as error:
        return error


@pytest.mark.parametrize("secret", [
    "/home/you/Documents/tax.pdf", "/Users/you/x", r"C:\Users\you\x.txt", r"\\server\share\x", "~/diary.txt",
    "you@example.org", "192.168.1.77", "fe80::1c2b:3aff:fe4d:5e6f", "00:1a:2b:3c:4d:5e", "https://example.org/a?key=1",
    "GPU-6c1f0f5e-1111-2222-3333-444455556666", "S/N: AB12CD34EF", "S6P1NS0T123456X",
    "d41d8cd98f00b204e9800998ecf8427e"])
def test_nothing_private_gets_through(secret):
    told = diagnostics.details(caught(f"can't open {secret} now"))
    assert secret not in told and "[removed]" in told
    assert "KeyError" in told and "can't open" in told


def test_the_names_of_this_machine_are_gone():
    words = [word for word in private_words() if len(word) > 3]
    told = diagnostics.details(caught(" ; ".join(words))).split("Error:")[1]
    assert not any(word.lower() in told.lower() for word in words)


def test_it_says_where_but_only_in_our_own_code():
    try:
        json.loads("{")
    except ValueError as error:
        told = diagnostics.details(error)
    assert "JSONDecodeError" in told and "json/decoder" not in told and str(ROOT) not in told
    try:
        diagnostics.missing_graphics({})
    except KeyError as error:
        told = diagnostics.details(error)
    assert "karoptimus/engine/diagnostics.py:" in told and "missing_graphics" in told and str(ROOT) not in told


def test_a_long_error_is_cut_after_it_was_cleaned():
    told = diagnostics.details("x " * 145 + "/home/you/secret")
    assert "/home" not in told and len(told) < 600


@pytest.mark.parametrize("system, line", [("Ubuntu 26.04", "ubuntu-drivers devices"), ("macOS 15", "softwareupdate"),
                                          ("Windows 11", "ms-settings:windowsupdate")])
def test_a_missing_driver_gets_one_line_to_copy(system, line, monkeypatch):
    monkeypatch.setattr(diagnostics, "_waits_for_restart", lambda: False)
    nothing = {"machine": {"gpus": [], "os": system}, "tests": [{"reason_code": "NO_GPU"}]}
    told, fix = diagnostics.missing_graphics(nothing, package=True)
    assert line in fix and "\n" not in fix and "sudo" not in told + fix
    assert diagnostics.missing_graphics(nothing, package=False)[1].startswith("uv tool install ")
    assert diagnostics.missing_graphics({"machine": {"gpus": [{}], "os": system}, "tests": []}) is None


def test_a_driver_that_was_updated_under_a_running_system_only_needs_a_restart(monkeypatch):
    """Seen on a real machine on January 2, 2027. The advice was to install a driver that was already there.
    NVIDIA's library is played here, because GitHub's machines have none."""
    class NVMLError(Exception):
        value = property(lambda self: self.args[0])

    def mismatch():
        raise NVMLError(18)

    def nothing():
        raise NVMLError(9)
    nvml = SimpleNamespace(NVMLError=NVMLError, NVML_ERROR_LIB_RM_VERSION_MISMATCH=18, nvmlInit=mismatch)
    monkeypatch.setitem(sys.modules, "pynvml", nvml)
    report = {"machine": {"gpus": [], "os": "Ubuntu 26.04"}, "tests": []}
    told, line = diagnostics.missing_graphics(report, package=True)
    assert "start the machine again" in told and line == "systemctl reboot"
    nvml.nvmlInit = nothing
    assert diagnostics.missing_graphics(report, package=True)[1] == "ubuntu-drivers devices"


def test_a_run_without_the_extras_says_how_to_get_them(monkeypatch):
    monkeypatch.setattr(diagnostics, "_is_here", lambda package: False)
    report = {"machine": {"gpus": [], "os": "Ubuntu 26.04"}, "tests": []}
    told = diagnostics.hints(report)
    assert sum("uv tool install" in line for line in told) <= 2 and "graphics card" in told[0]
    report["machine"]["gpus"] = [{}]
    assert "AI engine" in diagnostics.hints(report)[0]
    monkeypatch.setattr(diagnostics, "_is_here", lambda package: True)
    assert diagnostics.hints(report) == []

    class NoEngine(RuntimeError):
        pass
    assert diagnostics.fix(NoEngine("x")) is None and diagnostics.fix(ValueError("x")) is None
    monkeypatch.setattr(diagnostics, "_is_here", lambda package: False)
    assert diagnostics.fix(NoEngine("x")) == diagnostics.install_line()


def test_every_address_of_the_help_belongs_to_a_file_here():
    for address in (diagnostics.REPORT_BUG, diagnostics.SHARE_HARDWARE):
        assert (ROOT / ".github/ISSUE_TEMPLATE" / address.split("template=")[1]).is_file()
    assert (ROOT / "web/privacy.html").is_file()
