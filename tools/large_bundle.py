"""Makes a bundle whose telemetry is larger than 1 MB, so that it's packed with gzip. All values are made up.

    python tools/large_bundle.py gzip_bundle.zip

A quick check on a real machine stays below that size, so without this file no other system would ever unpack a gzip
from another zlib. The numbers come from a fixed seed and a clock of its own: the same Python and zlib give the same
file each time. The four faults of the detector really run, but their times are replaced by fixed ones.
"""

import argparse
import dataclasses
import itertools
import random
import sys
import tempfile
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from karoptimus.adapters import mock_replay
from karoptimus.engine import bundle, faults
from karoptimus.engine.recorder import Recorder
from karoptimus.registry import load as registry

RUN = "00000000-0000-4000-8000-000000000028"
SAMPLES = 4000


def sample(number: int, dice: random.Random) -> dict:
    return {"source": mock_replay.LABEL, "device": ("cpu", "gpu0")[number % 2], "period_ms": 100, "fresh": True,
            "simulated": True, "values": {"temp_c": round(dice.uniform(45, 85), 1),
                                          "power_w": round(dice.uniform(20, 170), 2),
                                          "clock_mhz": dice.randrange(800, 5600), "util_pct": dice.randrange(101)}}


def steady(fault: faults.PlantedFault) -> faults.PlantedFault:
    """The same fault with round times instead of the measured ones."""
    fixed = {"slowdown": 50.0, "clean_slowdown": 1.0}
    metrics = [metric | {"value": fixed.get(metric["name"], metric["value"])} for metric in fault.metrics]
    return dataclasses.replace(fault, metrics=metrics, ms_to_detect=1.0)


def make(samples: int = SAMPLES) -> bytes:
    catalog, dice, ticks = registry.installed(), random.Random(28), itertools.count(1)
    begun = datetime(2026, 12, 26, 12, tzinfo=UTC)

    def utc() -> str:
        when = begun + timedelta(milliseconds=100 * next(ticks))
        return when.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    clock = itertools.count(100_000_000, 100_000_000)
    with tempfile.TemporaryDirectory(prefix="karoptimus-") as folder:
        with Recorder(Path(folder), RUN, registry.metric_names(catalog), private=(), clock=lambda: next(clock),
                      utc=utc) as recorder:
            recorder.begin()
            faults.record(recorder, [steady(fault) for fault in faults.plant_all()])
            for number in range(samples):
                recorder.sample(None, **sample(number, dice))
            mock_replay.play(recorder, catalog, mock_replay.MockReplay(catalog),
                             registry.ids_for_level(catalog, "L1_SMOKE"))
            recorder.end()
        return bundle.build(Path(folder), registry.installed_bytes(), mock_replay.MACHINE, "L1_SMOKE")


def main(words: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    asked = parser.parse_args(words)
    data = make()
    asked.out.write_bytes(data)
    with zipfile.ZipFile(asked.out) as pack:
        packed = pack.read(bundle.TELEMETRY_GZ)      # a KeyError here means that nothing was packed
    text = bundle.gunzip_bytes(packed, bundle.MAX_BYTES)
    print(f"{asked.out.name}: {len(text)} bytes of telemetry, {len(packed)} packed with gzip, "
          f"verdict {bundle.replay(data).sha256}")
    return 0 if len(text) > bundle.GZIP_FROM else 1


if __name__ == "__main__":
    sys.exit(main())
