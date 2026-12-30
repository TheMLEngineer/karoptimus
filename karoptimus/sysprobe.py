"""karoptimus-sysprobe: a small helper for the few facts that only root may read. It's optional.

It reads two things and prints them as JSON: the type and speed of the memory modules, and the power of the processor
during one second. It changes nothing, writes no file, opens no connection, and leaves out all serial numbers.
KarOptimus never starts it and never asks for a password. Whoever wants the facts runs it by hand:

    sudo karoptimus-sysprobe > ~/.local/state/karoptimus/sysprobe.json
"""

import json
import re
import struct
import sys
import time
from pathlib import Path

DMI, RAPL = Path("/sys/firmware/dmi/tables/DMI"), Path("/sys/class/powercap/intel-rapl:0/energy_uj")
WORD = re.compile(r"(?:Controller|Channel|Bank|CPU|Node|Slot|Socket|Module|MC|CH|P|DIMM)?[A-Z]?\d{0,2}", re.IGNORECASE)
ALLOWED = frozenset({DMI, RAPL})        # nothing else is ever opened, and these two only for reading
LAPTOPS = frozenset({8, 9, 10, 11, 14, 30, 31, 32})      # kinds of case in SMBIOS that people carry around
KINDS = {0x18: "DDR3", 0x1A: "DDR4", 0x1E: "LPDDR4", 0x22: "DDR5", 0x23: "LPDDR5"}


def read(path: Path) -> bytes:
    if path not in ALLOWED:
        raise PermissionError(f"{path} isn't on the list of this helper")
    with open(path, "rb") as file:
        return file.read()


def slot_name(words: str, place: int) -> str:
    """The channel in the board maker's words, if they are the usual ones. Some makers put a serial number or UUID
    into this field, and then only the place in the table is told."""
    channel = re.sub(r"[-_ ]*DIMM.*$", "", words, flags=re.IGNORECASE) or words
    pieces = re.split(r"[-_ ]+", channel)
    return channel if all(WORD.fullmatch(piece) for piece in pieces) else f"module {place}"


def memory_modules(table: bytes) -> list[dict]:
    """The filled slots of the SMBIOS table, structure type 17."""
    found, at = [], 0
    while at + 4 <= len(table):
        kind, length = table[at], table[at + 1]
        end = table.find(b"\0\0", at + length)
        if length < 4 or end < 0:
            break
        if kind == 17 and length >= 0x22:
            words = table[at + length:end].split(b"\0")
            size, = struct.unpack_from("<H", table, at + 0x0C)
            speed, = struct.unpack_from("<H", table, at + 0x20)
            width, = struct.unpack_from("<H", table, at + 0x0A)
            place = table[at + 0x10]
            slot = words[place - 1].decode("ascii", "replace") if 0 < place <= len(words) else ""
            if size not in (0, 0xFFFF) and speed not in (0, 0xFFFF):
                found.append({"channel": slot_name(slot, len(found)),
                              "type": KINDS.get(table[at + 0x12], "unknown"), "mt_s": speed, "bits": width})
        at = end + 2
    return found


def chassis(table: bytes) -> int | None:
    """The kind of case, structure type 3 of the same table. None: it isn't told, or the firmware says "unknown"."""
    at = 0
    while at + 4 <= len(table):
        kind, length = table[at], table[at + 1]
        end = table.find(b"\0\0", at + length)
        if length < 4 or end < 0:
            break
        if kind == 3 and length > 5:
            told = table[at + 5] & 0x7F        # the highest bit says whether it can be locked
            return told if told > 2 else None
        at = end + 2
    return None


def rated_gb_s(facts: dict | None) -> float | None:
    """Channels times transfers per second times bytes. Two modules on one channel share it."""
    modules = (facts or {}).get("memory") or []
    channels = {module["channel"]: module["mt_s"] * module["bits"] / 8 / 1000 for module in modules}
    return sum(channels.values()) or None


def stored(folder: Path) -> dict | None:
    """What the helper has told before, if somebody has run it."""
    try:
        facts = json.loads((folder / "sysprobe.json").read_text(encoding="utf-8"))
        return facts if isinstance(facts, dict) else None
    except (OSError, ValueError):
        return None


def main() -> int:
    facts: dict = {}
    try:
        facts["memory"] = memory_modules(read(DMI))
        if RAPL.exists():
            before, start = int(read(RAPL)), time.monotonic()
            time.sleep(1)
            facts["processor_w"] = round((int(read(RAPL)) - before) / 1e6 / (time.monotonic() - start), 1)
    except PermissionError:
        print("Only root may read these facts: sudo karoptimus-sysprobe", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"This machine doesn't have them: {error.strerror}", file=sys.stderr)
        return 2
    print(json.dumps(facts, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
