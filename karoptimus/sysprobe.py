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
KINDS = {0x18: "DDR3", 0x1A: "DDR4", 0x1E: "LPDDR4", 0x22: "DDR5", 0x23: "LPDDR5"}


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
                found.append({"channel": re.sub(r"[-_ ]*DIMM.*$", "", slot, flags=re.IGNORECASE) or slot,
                              "type": KINDS.get(table[at + 0x12], "unknown"), "mt_s": speed, "bits": width})
        at = end + 2
    return found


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
        facts["memory"] = memory_modules(DMI.read_bytes())
        if RAPL.exists():
            before, start = int(RAPL.read_text()), time.monotonic()
            time.sleep(1)
            facts["processor_w"] = round((int(RAPL.read_text()) - before) / 1e6 / (time.monotonic() - start), 1)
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
