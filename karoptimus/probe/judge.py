"""From measurements to one verdict, and from many machines to the one that differs. Pure: no clock, no files.

The strict marks of the 71 tests stand in tests_catalog.yaml and are judged by engine/judge.py. This part starts where
they end, with measurements that already have their verdict, so a run says the same on every system.
"""

import hashlib
import json
import statistics
from collections import Counter
from dataclasses import replace

from karoptimus.contracts import ocptv_codec
from karoptimus.contracts.types import EngineeringNote, Measurement, Verdict, is_healthy
from karoptimus.probe.physics import PEERS

LEAST_PEERS, SIGMAS, SHORTFALL = 3, 2.0, 0.15
FAR_BELOW = 0.30            # so far below its peers is no spread any more
LESS_IS_BETTER = ("°C", "ms", "us", "ns", "W", "count", "s", "C/W", "nats")
# Numbers that read the other way round than their unit says: an error or a slowdown as a ratio, the degrees that are
# left until a limit, and how many of four answers were whole.
OTHER_WAY = {("AI-04", "ratio"), ("AI-07", "count"), ("COOL-03", "°C"), ("COOL-04", "ratio"), ("COOL-05", "°C"),
             ("CPU-05", "ratio"), ("GPU-03", "ratio"), ("GPU-05", "ratio"), ("RAM-05", "MB/s"), ("SSD-06", "ratio"),
             ("TRAIN-04", "ratio"), ("TRAIN-05", "ratio"), ("VRAM-05", "ratio")}
# A difference or a scatter has no share that means something: 12 °C left instead of 18 °C isn't a third worse.
NO_SHARE = {"AI-04", "COOL-02", "COOL-03", "COOL-05", "PWR-02", "SSD-06", "VRAM-01"}
WORST = (Verdict.FAIL, Verdict.NOTE, Verdict.PASS)


def summary(machine_id: str, measurements: list[Measurement]) -> dict:
    counts = Counter(one.verdict for one in measurements)
    judged = [verdict for verdict in WORST if counts[verdict]]
    return {"machine_id": machine_id, "verdict": judged[0] if judged else Verdict.UNAVAILABLE,
            "is_healthy": is_healthy(measurements), "counts": {verdict: counts[verdict] for verdict in Verdict},
            "failed": sorted({one.test_id for one in measurements if one.verdict is Verdict.FAIL}),
            "noted": sorted({one.test_id for one in measurements
                             if one.verdict is Verdict.NOTE and not one.benign_laptop_turbo}),
            "unavailable": sorted({one.test_id for one in measurements if one.verdict is Verdict.UNAVAILABLE})}


def as_bytes(told: dict) -> bytes:
    return json.dumps(told, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def evaluate(ocptv_jsonl: bytes) -> bytes:
    """The bytes of summary.json. The same run gives the same bytes on every system."""
    return as_bytes(summary(*ocptv_codec.read(ocptv_jsonl)))


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def less_is_better(test_id: str, unit: str) -> bool:
    return (unit in LESS_IS_BETTER) != ((test_id, unit) in OTHER_WAY)


def outliers(nodes: dict[str, list[Measurement]]) -> dict[str, list[Measurement]]:
    """Compares each number with the same one of the other machines of its kind. The caller only puts machines with the
    same parts together. With fewer than three nobody knows which one is the odd one, and nothing changes.

    Two signs count: more than two standard deviations on the bad side, or more than 15% short of the middle one. With
    few machines the first one is hard to reach, because a single odd one widens the spread itself. A shortfall of less
    than 2% is never a sign, however even the others are. Where the middle is 0, such as for errors, the marks of the
    check itself have already judged every number above it."""
    if len(nodes) < LEAST_PEERS:
        return nodes
    seen: dict[tuple[str, str, str], list[float]] = {}
    for found in nodes.values():
        for one in found:
            if one.value is not None:
                seen.setdefault((one.test_id, one.name, one.unit), []).append(one.value)

    def compared(one: Measurement) -> Measurement:
        values = seen.get((one.test_id, one.name, one.unit), [])
        if one.value is None or one.unit in ("bool", "text") or len(values) < LEAST_PEERS:
            return one
        middle, spread = statistics.median(values), statistics.pstdev(values)
        less, share = less_is_better(one.test_id, one.unit), one.test_id not in NO_SHARE
        bad_side = one.value - middle if less else middle - one.value
        short = bad_side / abs(middle) if middle else 0.0
        one = one if one.baseline is not None else replace(one, baseline=middle, baseline_source=PEERS)
        odd = bad_side > 0 and ((spread > 0 and bad_side > SIGMAS * spread and short > 0.02)
                                or share and short > SHORTFALL)
        if not odd or one.verdict is Verdict.FAIL:
            return one
        worse = Verdict.FAIL if short > FAR_BELOW and share and not less else Verdict.NOTE
        note = one.engineering_note or EngineeringNote(
            f"The middle of its peers is {middle:g} {one.unit}.",
            f"{len(values)} machines with the same parts, standard deviation {spread:.3g}. A note from {SIGMAS:g} of "
            f"them or {SHORTFALL:.0%} on, a FAIL from {FAR_BELOW:.0%}",
            "The numbers of the other machines")
        return replace(one, verdict=worse, baseline=middle, baseline_source=PEERS, benign_laptop_turbo=False,
                       engineering_note=note)
    return {name: [compared(one) for one in found] for name, found in nodes.items()}
