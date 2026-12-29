"""Breaks the code in ten places, one at a time, and shows which test notices.

    python tools/sabotage.py            prints the table as Markdown
    python tools/sabotage.py --fits     only checks that all ten places still exist in the code

It works on a copy in .sabotage, so the real files are never touched. A test suite that stays green here
proves nothing, and then this script exits with 1.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPY = ROOT / ".sabotage"
PARTS = ("karoptimus", "app_flet", "assets", "docs", "packaging", "tests", "tools", "spec", "web", ".github",
         "main.py", "pyproject.toml", "LICENSE", "NOTICE", "README.md", "CONTRIBUTING.md")

# What is broken, where, the code before, the code after.
SABOTAGES = [
    ("The judge reads `>=` as `>`", "engine/judge.py", '">=": operator.ge', '">=": operator.gt'),
    ("The judge skips the plant check", "engine/judge.py",
     'if not is_caught(test["plant"].get("marks", marks), expected(test, chosen), plant):', "if False:"),
    ("A missing value counts as 0", "engine/judge.py",
     'metrics = {metric["name"]: metric["value"] for metric in line["metrics"]}',
     'metrics = {metric["name"]: metric["value"] or 0 for metric in line["metrics"]}'),
    ("An unverified detector no longer blocks the run", "engine/judge.py",
     "verified = all(fault", "verified = True or all(fault"),
    ("The recorder has no lock", "engine/recorder.py",
     "self._lock = threading.Lock()", "self._lock = __import__('contextlib').nullcontext()"),
    ("The recorder's filter lets user names through", "engine/recorder.py",
     "for pattern in (*self.words, *_PATTERNS):", "for pattern in _PATTERNS:"),
    ("The replay doesn't compare the SHA-256 values", "engine/bundle.py",
     'if manifest["files"].get(name) != sha256(files[name]):', "if False:"),
    ("The watchdog ignores silence", "engine/watchdog.py",
     "if self.reason is None and now - self._last_seen >= silence:", "if False:"),
    ("The matrix check forgets its 20 random lists", "engine/faults.py",
     "for _ in range(CHECKS):", "for _ in range(0):"),
    ("A limit in the catalog moves from 0.80 to 0.79", "registry/tests_catalog.yaml",
     '{metric: capacity_ratio, op: "<", value: 0.80}', '{metric: capacity_ratio, op: "<", value: 0.79}'),
]


def run_tests() -> tuple[int, list[str]]:
    """Runs the suite inside the copy. Returns the exit code and the names of the tests that went red."""
    environment = {**os.environ, "PYTHONPATH": str(COPY), "PYTHONDONTWRITEBYTECODE": "1"}
    where = subprocess.run([sys.executable, "-c", "import karoptimus; print(karoptimus.__file__)"], cwd=COPY,
                           env=environment, capture_output=True, text=True, check=True).stdout.strip()
    if not Path(where).is_relative_to(COPY):
        raise SystemExit(f"the tests would run against {where} and not against the copy")
    answer = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=no", "-rfE"], cwd=COPY, env=environment,
                            capture_output=True, text=True, encoding="utf-8")
    return answer.returncode, re.findall(r"^(?:FAILED|ERROR) (?:tests/)?(\S+)", answer.stdout, flags=re.M)


def fits() -> int:
    """No test of the suite may do this: it would go red with every sabotage, and then all of them look noticed."""
    lost = [number for number, (_, file, before, _) in enumerate(SABOTAGES, start=1)
            if (ROOT / "karoptimus" / file).read_text(encoding="utf-8").count(before) != 1]
    print(f"{len(SABOTAGES) - len(lost)} of {len(SABOTAGES)} fit the code" + (f", not {lost}" if lost else ""))
    return 1 if lost else 0


def main() -> int:
    if sys.argv[1:] == ["--fits"]:
        return fits()
    shutil.rmtree(COPY, ignore_errors=True)
    COPY.mkdir()
    for part in PARTS:
        source = ROOT / part
        if source.is_dir():
            shutil.copytree(source, COPY / part, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(source, COPY / part)
    try:
        code, red = run_tests()
        if code != 0:
            raise SystemExit(f"the tests are red before anything is broken: {red[:5]}")
        print("| # | What was broken | Tests that went red | One of them |\n| --- | --- | --- | --- |")
        unnoticed = 0
        for number, (what, file, before, after) in enumerate(SABOTAGES, start=1):
            path = COPY / "karoptimus" / file
            original = path.read_bytes()
            text = original.decode("utf-8")
            if text.count(before) != 1:
                raise SystemExit(f"sabotage {number} doesn't fit the code any more: {before}")
            path.write_bytes(text.replace(before, after).encode("utf-8"))
            code, red = run_tests()
            path.write_bytes(original)
            noticed = code == 1 and bool(red)
            unnoticed += not noticed
            print(f"| {number} | {what} | {len(red)} | {f'`{red[0]}`' if noticed else 'NOBODY NOTICED'} |", flush=True)
        print(f"\n{len(SABOTAGES) - unnoticed} of {len(SABOTAGES)} noticed")
        return 1 if unnoticed else 0
    finally:
        shutil.rmtree(COPY, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
