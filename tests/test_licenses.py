"""KarOptimus is source-available under PolyForm Noncommercial 1.0.0, and says so everywhere in the same words.
Nothing under the GPL is imported or needed. Such programs may be started if the person installed them, always without a
shell."""

import ast
import hashlib
import importlib.metadata as metadata
import re
import sys
import tomllib

import pytest
from conftest import ROOT

NEVER = {"piper", "piper_tts", "piper_phonemize", "phonemizer", "espeakng", "espeak_ng", "espeak", "pyttsx3",
         "sherpa_onnx", "pySMART", "smartmontools", "WinRing0", "LibreHardwareMonitor", "clr"}
OURS = {"numpy", "jsonschema", "yaml", "wgpu", "pynvml", "httpx", "llama_cpp", "onnxruntime", "karoptimus"}
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


LICENSE = "PolyForm-Noncommercial-1.0.0"
NOTICE_LINE = "Required Notice: Copyright (c) 2026 Karthikeyan Muthu (https://karoptimus.com)"
# The text as polyformproject.org publishes it, to the last byte.
OFFICIAL = "ffcca38841adb694b6f380647e15f17c446a4d1656fed51a1e2041d064c94cc8"
# What people read about KarOptimus. Licenses of models and of packages by others are named there too, and stay.
SHOWN = ["README.md", "CONTRIBUTING.md", "docs/*.md", "docs/*.html", "web/*.html", "web/js/*.js",
         "karoptimus/shells/app/*.py", "spec/*.svg", ".github/**/*.md"]


def trees():
    for file in sorted((ROOT / "karoptimus").rglob("*.py")):
        yield file, ast.parse(file.read_text(encoding="utf-8"))


def imported(tree: ast.AST) -> set[str]:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {name.name.split(".")[0] for name in node.names}
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module.split(".")[0])
    return names


def shells(tree: ast.AST) -> list[int]:
    """Lines that hand a command to a shell."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            shell = any(word.arg == "shell" and not (isinstance(word.value, ast.Constant) and word.value.value is False)
                        for word in node.keywords)
            named = ast.unparse(node.func) in ("os.system", "os.popen", "subprocess.getoutput",
                                               "subprocess.getstatusoutput")
            if shell or named:
                found.append(node.lineno)
    return found


def copyleft(told: str) -> bool:
    """The GPL and its relatives, and the share-alike licenses of Creative Commons."""
    return bool(re.search(r"\b[AL]?GPL|GNU (Affero |Lesser |Library )?General Public|\bCC[- ]BY(-NC)?-SA|Share-?Alike",
                          told))


def test_only_known_packages_are_imported():
    for file, tree in trees():
        window = {"flet", "flet_notifications"} if "shells/app" in file.as_posix() else set()
        strange = imported(tree) - set(sys.stdlib_module_names) - OURS - window
        assert not strange, f"{file.name} imports {strange}"
        assert not imported(tree) & NEVER, file.name


def test_no_command_goes_through_a_shell():
    assert {file.name: lines for file, tree in trees() if (lines := shells(tree))} == {}


def test_a_planted_import_and_a_planted_shell_are_noticed():
    tree = ast.parse("def f():\n    from piper import voice\n    subprocess.run('ls', shell=True)\n    os.system('ls')")
    assert imported(tree) & NEVER == {"piper"} and shells(tree) == [3, 4]
    assert copyleft("GPL-3.0-or-later") and copyleft("LGPLv2+") and not copyleft("Apache-2.0 AND MIT")
    assert copyleft("CC-BY-SA-4.0") and not copyleft("CC-BY-4.0")


# ---- Our own license ----

def test_the_license_is_the_official_text_with_our_notice():
    first, blank, text = (ROOT / "LICENSE").read_bytes().decode("utf-8").split("\n", 2)
    assert (first, blank) == (NOTICE_LINE, "")
    assert hashlib.sha256(text.encode()).hexdigest() == OFFICIAL


def test_the_package_and_the_notice_name_the_same_license():
    assert PROJECT["license"] == LICENSE and PROJECT["license-files"] == ["LICENSE", "NOTICE"]
    settings = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["flet"]
    assert settings["copyright"].endswith(LICENSE)
    told = " ".join((ROOT / "NOTICE").read_text(encoding="utf-8").split())
    assert ("KarOptimus is licensed under PolyForm Noncommercial License 1.0.0 (source-available, free for personal, "
            "educational, and non-commercial use; all commercial rights reserved by Karthikeyan Muthu).") in told


def test_the_notice_names_every_package_we_need():
    told = (ROOT / "NOTICE").read_text(encoding="utf-8").lower()
    ours = {name for name in needed() if name not in ("pytest", "ruff")}
    assert not {name for name in ours if name not in told} and "certifi" in told and "flutter" in told


CLAIM = re.compile(r"open[- ]?source|apache", re.IGNORECASE)
TRADE = re.compile(r"\bpricing\b|(?<!git )\bcheckout\b|\bbuy\b(?! nothing)|\bcommercial licen[cs]e\b|\bpurchase\b",
                   re.IGNORECASE)


def wrong_claims(text: str) -> list[str]:
    """Sentences that call KarOptimus open source or Apache-2.0."""
    return [part.strip() for part in re.split(r"(?<=[.!?])\s|\n|<", text)
            if CLAIM.search(part) and "open-source llama.cpp" not in part]


def test_nobody_calls_it_open_source_and_nobody_sells_it():
    files = [file for pattern in SHOWN for file in ROOT.glob(pattern) if file.name != "generated.js"]
    assert len(files) > 25
    # A card in a report names the licence of the model on it, next to its size, and the table of the models that aren't
    # for text has a cell with nothing else in it. That says nothing about KarOptimus.
    of_a_model = re.compile(r"(<p class=\"soft small\">[\d.]+ of [\d.]+ GB free memory) · [^<]+(?=</p>)"
                            r"|(<td>)Apache-2\.0(?=</td>)")
    for file in files:
        text = file.read_text(encoding="utf-8")
        assert not wrong_claims(of_a_model.sub(r"\1\2", text)), file.name
        assert not TRADE.findall(text), file.name
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Source-Available · Free for Personal Use" in readme and "Commercial use is not granted." in readme
    assert "Contributor License Agreement" in (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")


def test_a_planted_claim_is_noticed():
    assert wrong_claims("It runs. KarOptimus is open source!") == ["KarOptimus is open source!"]
    assert wrong_claims("<li>Apache-2.0</li>") == ["li>Apache-2.0"] and TRADE.search("Buy a commercial license")
    assert not wrong_claims("Every line of code is open to inspect, and it runs on open-source llama.cpp.")


# ---- The packages of others ----

def needed() -> list[str]:
    groups = [PROJECT["dependencies"], *PROJECT["optional-dependencies"].values()]
    return sorted({re.match(r"[\w.-]+", line)[0].lower() for group in groups for line in group})


@pytest.mark.parametrize("name", needed())
def test_nothing_that_we_need_is_under_the_gpl(name):
    """With everything that the package itself needs, as far as it's installed here."""
    assert name.replace("-", "_") not in {word.lower() for word in NEVER}
    seen, ask = set(), [name]
    while ask:
        one = ask.pop()
        if one in seen:
            continue
        seen.add(one)
        try:
            about = metadata.metadata(one)
        except metadata.PackageNotFoundError:
            continue
        said = [about.get("License-Expression") or "", (about.get("License") or "").split("\n")[0],
                *(line for line in about.get_all("Classifier") or [] if line.startswith("License"))]
        assert not copyleft(" ".join(said)), f"{one}: {said}"
        ask += [re.match(r"[\w.-]+", line)[0].lower() for line in metadata.requires(one) or []
                if "extra ==" not in line]
