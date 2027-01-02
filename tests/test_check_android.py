"""The checker of the Android files, with small made-up apps."""

import importlib.util
import io
import struct
import sys
import tomllib
import zipfile

import pytest
from conftest import ROOT

spec = importlib.util.spec_from_file_location("check_android", ROOT / "tools/check_android.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

BADGING = """package: name='com.karoptimus.app' versionCode='1' versionName='1.2.0' platformBuildVersionName='16'
minSdkVersion:'26'
targetSdkVersion:'36'
uses-permission: name='android.permission.INTERNET'
uses-permission: name='android.permission.ACCESS_NETWORK_STATE'
uses-permission: name='android.permission.FOREGROUND_SERVICE'
uses-permission: name='android.permission.FOREGROUND_SERVICE_DATA_SYNC'
uses-permission: name='android.permission.RECORD_AUDIO'
uses-permission: name='com.karoptimus.app.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION'
"""


def library(machine: int, step: int = 16384) -> bytes:
    """The head of a library with one part that is loaded and one that isn't."""
    head = b"\x7fELF\x02\x01\x01" + bytes(9)
    head += struct.pack("<HHIQQQIHHHHHH", 3, machine, 1, 0, 64, 0, 0, 64, 56, 2, 0, 0, 0)
    return head + b"".join(struct.pack("<IIQQQQQQ", kind, 5, 0, 0, 0, 0, 0, align) for kind, align in (
        (1, step), (4, 4)))


def app(files: dict[str, bytes], fitting: bool = True) -> bytes:
    """An .apk. Like Android's own tool it fills up the space before a library, so that it begins at 16 KB."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as opened:
        for name, content in files.items():
            entry = zipfile.ZipInfo(name)
            here = data.tell() + 30 + len(name)
            entry.extra = bytes(-here % 16384 + (0 if fitting else 4))
            opened.writestr(entry, content)
    return data.getvalue()


GOOD = {"lib/arm64-v8a/liba.so": library(183), "lib/x86_64/liba.so": library(62)}


def test_a_good_app():
    assert tool.check_libraries(app(GOOD), True) == (2, []) and tool.check_manifest(BADGING) == []


def test_a_library_for_small_pages_is_found_even_in_a_zip_in_the_app():
    inner = app({"numpy/core.so": library(183, 4096)})
    count, wrong = tool.check_libraries(app(GOOD | {"assets/packages.zip": inner}), True)
    assert count == 3 and len(wrong) == 1 and "assets/packages.zip!numpy/core.so" in wrong[0] and "4096" in wrong[0]


def test_a_library_at_the_wrong_place():
    count, wrong = tool.check_libraries(app(GOOD, fitting=False), True)
    assert len(wrong) == 2 and "multiple" in wrong[0]
    assert tool.check_libraries(app(GOOD, fitting=False), False)[1] == []       # Google makes the .apk of an .aab


def test_a_missing_chip_and_a_broken_library():
    assert "expected [62, 183]" in tool.check_libraries(app({"lib/x86_64/liba.so": library(62)}), True)[1][0]
    assert any("no 64-bit" in line for line in tool.check_libraries(app(GOOD | {"x.so": b"\x7fELF\x01" + bytes(60)}),
                                                                    True)[1])


@pytest.mark.parametrize("old, new, told", [
    ("'36'", "'35'", "targetSdkVersion"), ("'26'", "'24'", "24, expected 26"),
    ("com.karoptimus.app' v", "com.flet.app' v", "com.flet.app"),
    ("uses-permission: name='android.permission.INTERNET'\n", "", "doesn't ask for android.permission.INTERNET"),
    ("minSdk", "uses-permission: name='android.permission.CAMERA'\nminSdk", "asks for android.permission.CAMERA")])
def test_a_manifest_with_a_surprise(old, new, told):
    wrong = tool.check_manifest(BADGING.replace(old, new))
    assert len(wrong) == 1 and told in wrong[0]


def test_encryption_has_to_be_asked_for_in_words():
    line = "A: http://schemas.android.com/apk/res/android:usesCleartextTraffic(0x010104ec)="
    assert tool.check_encryption(f"{line}false\n") == []
    assert len(tool.check_encryption(f"{line}true\n")) == len(tool.check_encryption("")) == 1


def test_the_project_file_agrees_with_the_checker():
    flet = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["flet"]
    android = flet["android"]
    assert (flet["bundle_id"], android["min_sdk_version"], android["target_sdk_version"]) == (
        tool.PACKAGE, tool.LEAST_SDK, tool.TARGET_SDK)
    assert {name for name, wanted in android["permission"].items() if wanted} == tool.PERMISSIONS
    assert set(android["target_arch"]) == set(tool.CHIPS)
    assert android["manifest_application"] == {"allowBackup": "false", "usesCleartextTraffic": "false"}
    assert not any("screenOrientation" in key or "resizeable" in key for key in android["manifest_application"])


def test_the_exit_code(tmp_path, monkeypatch, capsys):
    for name, files, code in (("good.apk", GOOD, 0), ("bad.apk", GOOD | {"b.so": library(62, 4096)}, 1)):
        (tmp_path / name).write_bytes(app(files))
        monkeypatch.setattr(sys, "argv", ["check_android", str(tmp_path / name)])
        assert tool.main() == code
    assert "all made for pages of 16 KB" in capsys.readouterr().out


def test_the_key_of_the_app_and_its_password_stay_with_their_owner():
    """Java's and Android's own tools ask for the password. The script never takes it, and GitHub never gets the key."""
    script = (ROOT / "packaging/sign_android.sh").read_text(encoding="utf-8")
    for way in ("storepass", "keypass", "ks-pass", "key-pass", "read -", "PASSWORD", "curl", "gh ", "sudo "):
        assert way not in script, way
    assert "keytool -genkeypair" in script and "CN=KarOptimus" in script and 'mv -n -- "$half/key" "$key"' in script
    assert '$HOME/karoptimus-android-key.jks' in script and "~/karoptimus-android-key.jks" in \
        (ROOT / "docs/ANDROID_RELEASE.md").read_text(encoding="utf-8")
    flows = "".join(file.read_text(encoding="utf-8") for file in (ROOT / ".github/workflows").glob("*.yml"))
    assert ".jks" not in flows and "secrets." not in flows
