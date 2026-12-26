"""Replays every bundle in a folder and prints its verdict's SHA-256.

    python tools/replay_all.py bundles --expect linux windows macos

GitHub uses it on each system with the bundles of all systems. `--expect` names the files that must be there,
because a proof with a missing bundle isn't one. Exit 0 only if all of them are there and IDENTICAL.
"""

import argparse
import platform
import sys
from pathlib import Path

from karoptimus.engine import bundle


def main(words: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--expect", nargs="*", default=[], help="names of bundles, without .zip")
    asked = parser.parse_args(words)
    files = {file.stem: file for file in sorted(asked.folder.rglob("*.zip"))}
    print(f"on {platform.system()} {platform.machine()}, Python {platform.python_version()}")
    bad = [name for name in asked.expect if name not in files]
    for name in bad:
        print(f"{name}: no bundle")
    for name, file in files.items():
        try:
            found = bundle.replay(file.read_bytes())
        except bundle.BundleError as error:
            found, told = None, f"refused, {error}"
        else:
            told = found.difference or f"IDENTICAL {found.sha256}"
        if found is None or found.difference:
            bad.append(name)
        print(f"{name}: {told}")
    return 1 if bad or not files else 0


if __name__ == "__main__":
    sys.exit(main())
