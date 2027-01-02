"""What Linux shows to a normal user in /sys: temperatures, the links of the cards, the drives, corrected errors."""

from pathlib import Path

SYS = Path("/sys")


def _word(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def _number(path: Path) -> float | None:
    try:
        return float((_word(path) or "").split()[0])
    except (IndexError, ValueError):
        return None


def temperatures_c(root: Path = SYS) -> dict[str, float]:
    found = {}
    for zone in sorted((root / "class/thermal").glob("thermal_zone*")):
        degrees = _number(zone / "temp")
        if degrees is not None and degrees > 0:         # 0 is what a sensor says that isn't there
            found[f"{_word(zone / 'type') or 'zone'}:{zone.name}"] = degrees / 1000
    return found


def links(root: Path = SYS) -> dict[str, dict[str, float]]:
    """For each graphics card: the generation and the lanes of its link, now and at most, as sysfs tells them. A card
    for 16 lanes in a slot with 8 can have 8, so the most is what both ends can do."""
    speeds, found = {2.5: 1, 5: 2, 8: 3, 16: 4, 32: 5, 64: 6}, {}
    for device in sorted((root / "bus/pci/devices").glob("*")):
        if not (_word(device / "class") or "").startswith("0x03"):
            continue
        told = {name: _number(device / name) for name in ("current_link_width", "max_link_width",
                                                          "current_link_speed", "max_link_speed")}
        if None not in told.values():
            slot = device.resolve().parent
            lanes, speed = (min(told[name], _number(slot / name) or told[name])
                            for name in ("max_link_width", "max_link_speed"))
            found[device.name] = {"lanes_now": told["current_link_width"], "lanes_max": lanes,
                                  "gen_now": speeds.get(told["current_link_speed"]), "gen_max": speeds.get(speed)}
    return found


def drives(root: Path = SYS) -> dict[str, bool]:
    """Each NVMe drive, and whether this user may ask it for its health record."""
    import os
    return {drive.name: os.access(f"/dev/{drive.name}", os.R_OK) for drive in sorted((root / "class/nvme").glob("*"))}


def memory_errors(root: Path = SYS) -> dict[str, dict[str, int]]:
    """What the memory controllers have counted. Empty without ECC memory or without its driver."""
    found = {}
    for controller in sorted((root / "devices/system/edac/mc").glob("mc[0-9]*")):
        told = [_number(controller / name) for name in ("ce_count", "ue_count")]
        if None not in told:
            found[controller.name] = {"corrected": int(told[0]), "uncorrected": int(told[1])}
    return found


def link_errors(root: Path = SYS) -> dict[str, dict[str, int]]:
    """PCIe Advanced Error Reporting: what each device has counted since the start."""
    found = {}
    for device in sorted((root / "bus/pci/devices").glob("*")):
        counts = {}
        for kind in ("correctable", "nonfatal", "fatal"):
            for line in (_word(device / f"aer_dev_{kind}") or "").splitlines():
                name, _, count = line.rpartition(" ")
                if name.startswith("TOTAL") and count.isdigit():
                    counts[kind] = int(count)
        if counts:
            found[device.name] = counts
    return found
