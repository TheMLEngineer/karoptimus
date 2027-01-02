"""Checks a finished .apk or .aab, with nothing but Python and Android's own `aapt2`.

    python tools/check_android.py KarOptimus.apk KarOptimus.aab --aapt2 /path/to/aapt2

- Every native library is made for memory pages of 16 KB: each part that is loaded says so in its ELF header. Google
  Play wants that from apps for Android 15 and later. Libraries inside zips inside the app count too.
- In an .apk, a library that isn't packed also has to begin at a multiple of 16 KB, because it is mapped from there.
- The permissions are exactly the ones on the list, and the numbers of the versions are right.

Exit code 1 says that something is wrong, and prints what.
"""

import argparse
import io
import re
import struct
import subprocess
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

PAGE = 16 * 1024
PACKAGE, LEAST_SDK, TARGET_SDK = "com.karoptimus.app", 26, 36
CHIPS = {"arm64-v8a": 183, "x86_64": 62}        # the number of the machine in the ELF header
PERMISSIONS = {f"android.permission.{name}" for name in (
    "INTERNET", "ACCESS_NETWORK_STATE", "FOREGROUND_SERVICE", "FOREGROUND_SERVICE_DATA_SYNC", "RECORD_AUDIO")}
OWN = f"{PACKAGE}.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"     # AndroidX makes it for the app itself. Nobody is asked


def elf_parts(data: bytes) -> tuple[int, list[int]]:
    """The machine that a 64-bit library is for, and how each part that is loaded is aligned."""
    if data[:4] != b"\x7fELF" or data[4] != 2:
        raise ValueError("no 64-bit ELF file")
    machine, = struct.unpack_from("<H", data, 18)
    table, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    parts = [struct.unpack_from("<I4xQQQQQQ", data, table + place * size) for place in range(count)]
    return machine, [part[6] for part in parts if part[0] == 1]       # 1: PT_LOAD


def begins_at(archive: bytes, entry: zipfile.ZipInfo) -> int:
    name, extra = struct.unpack_from("<HH", archive, entry.header_offset + 26)
    return entry.header_offset + 30 + name + extra


def libraries(archive: bytes, where: str = "", outer: bool = True) -> Iterator[tuple[str, bytes, int | None]]:
    """Name, bytes, and for libraries that are mapped straight from the file their place in it."""
    with zipfile.ZipFile(io.BytesIO(archive)) as opened:
        for entry in opened.infolist():
            with opened.open(entry) as file:
                begin = file.read(4)
            if begin == b"\x7fELF":
                mapped = outer and entry.compress_type == zipfile.ZIP_STORED
                yield where + entry.filename, opened.read(entry), begins_at(archive, entry) if mapped else None
            elif begin == b"PK\x03\x04":
                yield from libraries(opened.read(entry), f"{where}{entry.filename}!", False)


def check_libraries(archive: bytes, is_apk: bool) -> tuple[int, list[str]]:
    count, wrong, chips = 0, [], set()
    for name, data, place in libraries(archive):
        count += 1
        try:
            machine, aligned = elf_parts(data)
        except ValueError as error:
            wrong.append(f"{name}: {error}")
            continue
        chips.add(machine)
        if not aligned or any(step % PAGE for step in aligned) or min(aligned) < PAGE:
            wrong.append(f"{name}: its parts are aligned to {sorted(set(aligned))} bytes")
        if is_apk and place is not None and place % PAGE:
            wrong.append(f"{name}: begins at {place}, and that is no multiple of 16 KB")
    if chips != set(CHIPS.values()):
        wrong.append(f"libraries for the machines {sorted(chips)}, expected {sorted(CHIPS.values())}")
    return count, wrong


def check_manifest(told: str) -> list[str]:
    """`told` is what `aapt2 dump badging` says."""
    wrong = []
    for what, expected in ((r"package: name='([^']+)'", PACKAGE), (r"(?:minSdkVersion|sdkVersion):'(\d+)'",
                                                                  str(LEAST_SDK)),
                           (r"targetSdkVersion:'(\d+)'", str(TARGET_SDK))):
        found = re.search(what, told)
        if not found or found[1] != expected:
            wrong.append(f"{what.split(':')[0]}: {found[1] if found else 'nothing'}, expected {expected}")
    asked = set(re.findall(r"uses-permission(?:-sdk-\d+)?: name='([^']+)'", told)) - {OWN}
    wrong += [f"asks for {name}, which isn't on the list" for name in sorted(asked - PERMISSIONS)]
    return wrong + [f"doesn't ask for {name}" for name in sorted(PERMISSIONS - asked)]


def check_encryption(told: str) -> list[str]:
    """`told` is what `aapt2 dump xmltree` says. The setting has to be there in words, not only as what is usual."""
    return [] if re.search(r"usesCleartextTraffic\(0x[0-9a-f]+\)=false", told) else [
        "the manifest doesn't forbid connections without encryption (usesCleartextTraffic)"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--aapt2", help="Android's tool that reads the manifest of an .apk")
    asked, bad = parser.parse_args(), False
    for path in asked.files:
        data, is_apk = path.read_bytes(), path.suffix == ".apk"
        count, wrong = check_libraries(data, is_apk)
        if is_apk and asked.aapt2:
            for check, words in ((check_manifest, ["badging"]),
                                 (check_encryption, ["xmltree", "--file", "AndroidManifest.xml"])):
                wrong += check(subprocess.run([asked.aapt2, "dump", *words, str(path)], capture_output=True, text=True,
                                              encoding="utf-8", check=True, shell=False).stdout)
        print(f"{path.name}: {len(data) / 1e6:.1f} MB, {count} native libraries, "
              + (f"{len(wrong)} things are wrong" if wrong else "all made for pages of 16 KB"))
        print("".join(f"  {line}\n" for line in wrong), end="")
        bad = bad or bool(wrong)
    return int(bad)


if __name__ == "__main__":
    sys.exit(main())
