"""Step 13: does this machine let us measure what the plan needs? Run it by hand, it isn't a test.

    python tools/spike.py
"""

import json
import os
import statistics
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

from karoptimus.adapters.linux import system
from karoptimus.adapters.linux.files import text, why_missing
from karoptimus.adapters.shared import clock
from karoptimus.adapters.shared.card import Card, Product, exact_matrices, freivalds
from karoptimus.adapters.shared.nvidia import Nvidia

EXACT = 16_777_216


def watch(nvidia: Nvidia, found: list, stop: threading.Event) -> None:
    """Ten looks a second, on a fixed beat."""
    start = time.monotonic()
    while not stop.wait(max(0.0, start + 0.1 * len(found) - time.monotonic())):
        asked = time.monotonic()
        found.append((asked - start, *nvidia.look(), time.monotonic() - asked))


def graphics() -> dict:
    nvidia, card, rng = Nvidia(), Card(), np.random.default_rng(13)
    found, stop = [], threading.Event()
    watcher = threading.Thread(target=watch, args=(nvidia, found, stop))
    watcher.start()
    told = {"adapter": card.name, "half_floats": card.has_half_floats, "heat_limits": vars(nvidia.heat_limits())}
    try:
        for n in (2048, 4096):
            a, b = exact_matrices(n, EXACT, rng)
            job, card.longest_s = Product(card, a, b), 0.0
            job.run()
            seconds = statistics.median(job.run() for _ in range(5))
            wrong = freivalds(a, b, job.result(), 20, rng)
            card.flip_bit(job.c, n * 7 + 3, 22)
            planted = freivalds(a, b, job.result(), 20, rng)
            told[f"gemm_{n}"] = {"ms": round(seconds * 1000, 1), "longest_dispatch_ms": round(card.longest_s * 1000, 1),
                                 "failed_rounds": wrong, "failed_rounds_with_one_flipped_bit": planted}
            job.close()
        told["copy_gb_s"] = round(card.copy_gb_s(), 1)
    finally:
        stop.set()
        watcher.join()
        card.close()
    told["looks"], told["slowest_look_ms"] = len(found), round(max(look[3] for look in found) * 1000, 1)
    told["longest_gap_ms"] = round(max(b[0] - a[0] for a, b in zip(found, found[1:], strict=False)) * 1000, 1)
    told["busiest_look"], told["missing"] = max(found, key=lambda look: look[1].get("power_w", 0))[1:3]
    nvidia.close()
    return told


def processor() -> dict:
    kinds, lengths = system.cores(), (256, 1024)
    alone = {kind: clock.pace([next(cpu for cpu in kinds if kinds[cpu] == kind)], lengths, 1)
             for kind in set(kinds.values())}
    together = clock.pace(list(kinds), lengths, 3)
    told = {}
    for kind, one in alone.items():
        single = next(iter(one.values()))
        same = [together[cpu] for cpu in kinds if kinds[cpu] == kind]
        told[kind] = {"cores": len(same), "one_core_ns": round(single.ns_per_step, 3), "one_core_ghz": single.told_ghz,
                      "all_cores_ns": round(statistics.median(pace.ns_per_step for pace in same), 3),
                      "ratio": round(single.ns_per_step / statistics.median(pace.ns_per_step for pace in same), 3)}
    return told


def without_root() -> dict:
    """Which files and services answer an ordinary user."""
    told = {}
    for name, pattern in {
        "processor heat": "class/hwmon/hwmon*/temp1_input", "fans": "class/hwmon/hwmon*/fan1_input",
        "clock": "devices/system/cpu/cpu0/cpufreq/scaling_cur_freq", "battery": "class/power_supply/BAT*/status",
        "mains": "class/power_supply/A*/online", "link width": "bus/pci/devices/*/current_link_width",
        "link speed": "bus/pci/devices/*/current_link_speed", "link errors": "bus/pci/devices/*/aer_dev_correctable",
        "processor power": "class/powercap/intel-rapl:0/energy_uj",
        "memory errors": "devices/system/edac/mc/mc*/ce_count",
        "memory modules": "firmware/dmi/tables/DMI",
    }.items():
        files = list(Path("/sys").glob(pattern))
        told[name] = f"reads, {len(files)} files" if any(text(file) for file in files) else (
            why_missing(files[0]) if files else "NO_SENSOR")
    for name, path in {"processor registers": "/dev/cpu/0/msr", "drive itself": "/dev/nvme0"}.items():
        told[name] = "reads" if os.access(path, os.R_OK) else why_missing(Path(path))
    asks = {"kernel log": ["journalctl", "-k", "-n", "1", "-q", "--no-pager"],
            "drive health (UDisks2)": ["busctl", "--system", "--json=short", "call", "org.freedesktop.UDisks2",
                                       "/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager",
                                       "GetManagedObjects"]}
    for name, command in asks.items():
        answer = subprocess.run(command, capture_output=True, text=True, timeout=20)
        words = answer.stdout if name == "kernel log" else "SmartCriticalWarning" in answer.stdout
        told[name] = "reads" if answer.returncode == 0 and words else "NO_SENSOR"
    return told


if __name__ == "__main__":
    print(json.dumps({"graphics": graphics(), "processor": processor(), "without root": without_root()}, indent=2))
