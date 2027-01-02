"""Replays every bundle in a folder and prints its verdict's SHA-256.

    python tools/replay_all.py bundles --expect linux windows macos

GitHub uses it on each system with the bundles of all systems. `--expect` names the files that must be there,
because a proof with a missing bundle isn't one. Exit 0 only if all of them are there and IDENTICAL.

`--tamper NAME` also changes that bundle, one bit at a time in every file it holds, and hands each copy to the command
`karoptimus replay`. Each must end with exit code 4. `--answers FILE` keeps the SHA-256 of all verdicts, and

    python tools/replay_all.py answers --agree 3

compares such files of three systems: they must name the same bundles with the same SHA-256.
"""

import argparse
import io
import json
import platform
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from karoptimus.engine import bundle

REFUSED = 4         # the exit code for a damaged bundle


def spots(data: bytes) -> dict[str, int]:
    """One place in the middle of each file in the bundle, and one in the list at the end of the zip."""
    found = {}
    with zipfile.ZipFile(io.BytesIO(data)) as pack:
        for entry in pack.infolist():
            head = entry.header_offset
            name, extra = (int.from_bytes(data[head + at:head + at + 2], "little") for at in (26, 28))
            found[entry.filename] = head + 30 + name + extra + entry.file_size // 2
        found["the zip's own list"] = pack.start_dir + 16
    return found


def tamper(data: bytes) -> list[str]:
    """What was not refused, after one changed bit each."""
    missed = []
    with tempfile.TemporaryDirectory() as folder:
        for name, place in spots(data).items():
            changed = bytearray(data)
            changed[place] ^= 1
            copy = Path(folder) / "changed.zip"
            copy.write_bytes(changed)
            code = subprocess.run([sys.executable, "-m", "karoptimus.shells.cli", "replay", str(copy)],
                                  capture_output=True, timeout=120).returncode
            print(f"  one bit changed in {name}, byte {place}: exit code {code}")
            if code != REFUSED:
                missed.append(name)
    return missed


def agree(folder: Path, systems: int) -> int:
    answers = [json.loads(file.read_text(encoding="utf-8")) for file in sorted(folder.rglob("*.json"))]
    same = len(answers) == systems and answers[0]["verdicts"] and \
        all(answer["verdicts"] == answers[0]["verdicts"] for answer in answers)
    for answer in answers:
        print(answer["on"], json.dumps(answer["verdicts"], indent=1))
    print("ALL AGREE" if same else f"{len(answers)} of {systems} answers, and they must be the same")
    return 0 if same else 1


def main(words: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--expect", nargs="*", default=[], help="names of bundles, without .zip")
    parser.add_argument("--tamper", nargs="*", default=[], metavar="NAME", help="change these, bit by bit")
    parser.add_argument("--answers", type=Path, help="the JSON file to write")
    parser.add_argument("--agree", type=int, metavar="N", help="compare the answers of N systems in this folder")
    asked = parser.parse_args(words)
    if asked.agree:
        return agree(asked.folder, asked.agree)
    files = {file.stem: file for file in sorted(asked.folder.rglob("*.zip"))}
    system = f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"
    print(f"on {system}")
    bad = [name for name in (*asked.expect, *asked.tamper) if name not in files]
    verdicts = {}
    for name in bad:
        print(f"{name}: no bundle")
    for name, file in files.items():
        try:
            found = bundle.replay(file.read_bytes())
        except bundle.BundleError as error:
            found, told = None, f"refused, {error}"
        else:
            told = found.difference or f"IDENTICAL {found.sha256}"
            verdicts[name] = found.sha256
        if found is None or found.difference:
            bad.append(name)
        print(f"{name}: {told}")
        if name in asked.tamper:
            bad += tamper(file.read_bytes())
    if asked.answers:
        asked.answers.write_text(json.dumps({"on": system, "verdicts": verdicts}), encoding="utf-8")
    return 1 if bad or not files else 0


if __name__ == "__main__":
    sys.exit(main())
