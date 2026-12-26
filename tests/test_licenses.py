"""Apache-2.0 stays Apache-2.0: nothing under the GPL is imported or needed. Such programs may be started if the
person installed them, always without a shell."""

import ast
import importlib.metadata as metadata
import re
import sys
import tomllib

import pytest
from conftest import ROOT

NEVER = {"piper", "piper_tts", "piper_phonemize", "phonemizer", "espeakng", "espeak_ng", "espeak", "pyttsx3",
         "sherpa_onnx", "pySMART", "smartmontools", "WinRing0", "LibreHardwareMonitor", "clr"}
OURS = {"numpy", "jsonschema", "yaml", "wgpu", "pynvml", "httpx", "llama_cpp", "karoptimus"}
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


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
    return bool(re.search(r"\b[AL]?GPL|GNU (Affero |Lesser |Library )?General Public", told))


def test_only_known_packages_are_imported():
    for file, tree in trees():
        strange = imported(tree) - set(sys.stdlib_module_names) - OURS
        assert not strange, f"{file.name} imports {strange}"
        assert not imported(tree) & NEVER, file.name


def test_no_command_goes_through_a_shell():
    assert {file.name: lines for file, tree in trees() if (lines := shells(tree))} == {}


def test_a_planted_import_and_a_planted_shell_are_noticed():
    tree = ast.parse("def f():\n    from piper import voice\n    subprocess.run('ls', shell=True)\n    os.system('ls')")
    assert imported(tree) & NEVER == {"piper"} and shells(tree) == [3, 4]
    assert copyleft("GPL-3.0-or-later") and copyleft("LGPLv2+") and not copyleft("Apache-2.0 AND MIT")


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
