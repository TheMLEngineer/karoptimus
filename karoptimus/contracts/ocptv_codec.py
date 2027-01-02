"""Measurements as the JSONL of the Open Compute Project's Test and Validation output, version 2.0, and back.

The format: https://github.com/opencomputeproject/ocp-diag-core/tree/main/json_spec

The time comes from the caller, so the same input always gives the same bytes. The format has no measurement without a
value. A blocked sensor therefore becomes a diagnosis of the type UNKNOWN, and its note an `extension`.
"""

import json
from collections.abc import Iterable

from karoptimus.contracts.types import Measurement, Verdict

VERSION = {"major": 2, "minor": 0}
OURS = "karoptimus"
DIAGNOSIS = {Verdict.PASS: "PASS", Verdict.NOTE: "PASS", Verdict.FAIL: "FAIL", Verdict.UNAVAILABLE: "UNKNOWN"}
MAX_LINES, MAX_LINE = 100_000, 1_000_000


class OcptvError(ValueError):
    """A file that isn't a whole run in this format."""


def _step(number: int, one: Measurement) -> Iterable[dict]:
    where = {"testStepId": str(number)}
    details = {OURS: one.as_dict()}
    yield {"testStepStart": {"name": one.test_id}} | where
    if one.value is None:
        yield {"extension": {"name": OURS, "content": details[OURS]}} | where
    else:
        yield {"measurement": {"name": one.name, "value": one.value, "unit": one.unit, "metadata": details}} | where
    note = {"message": one.engineering_note.user_summary} if one.engineering_note else {}
    yield {"diagnosis": {"verdict": f"{one.test_id}-{one.verdict}", "type": DIAGNOSIS[one.verdict]} | note} | where
    yield {"testStepEnd": {"status": "SKIP" if one.value is None else "COMPLETE"}} | where


def write(measurements: list[Measurement], *, machine_id: str, version: str, command: str, timestamp: str,
          platform: Iterable[str] = ()) -> bytes:
    """`platform` holds words about the system, such as which sensors may be read."""
    judged = [one for one in measurements if one.verdict is not Verdict.UNAVAILABLE]
    end = {"status": "COMPLETE", "result": "FAIL" if any(one.verdict is Verdict.FAIL for one in judged) else "PASS"} \
        if judged else {"status": "SKIP", "result": "NOT_APPLICABLE"}
    artifacts = [{"schemaVersion": VERSION},
                 {"testRunArtifact": {"testRunStart": {
                     "name": OURS, "version": version, "commandLine": command, "parameters": {},
                     "dutInfo": {"dutInfoId": machine_id, "platformInfos": [{"info": word} for word in platform],
                                 "softwareInfos": [{"softwareInfoId": "0", "name": OURS, "version": version,
                                                    "softwareType": "APPLICATION"}]}}}}]
    for number, one in enumerate(measurements, 1):
        artifacts += [{"testStepArtifact": part} for part in _step(number, one)]
    artifacts.append({"testRunArtifact": {"testRunEnd": end}})
    lines = [json.dumps(one | {"sequenceNumber": number, "timestamp": timestamp}, ensure_ascii=False, sort_keys=True,
                        separators=(",", ":"), allow_nan=False) for number, one in enumerate(artifacts)]
    return ("\n".join(lines) + "\n").encode()


def _ours(part: dict) -> dict | None:
    if "measurement" in part:
        return (part["measurement"].get("metadata") or {}).get(OURS)
    extension = part.get("extension") or {}
    return extension.get("content") if extension.get("name") == OURS else None


def platform_of(data: bytes) -> list[str]:
    """The words about the system, from the second line."""
    try:
        start = json.loads(data.split(b"\n", 2)[1])["testRunArtifact"]["testRunStart"]
        return [str(one["info"]) for one in start["dutInfo"]["platformInfos"]]
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError) as error:
        raise OcptvError(f"no word about the system: {str(error)[:120]}") from None


def read(data: bytes) -> tuple[str, list[Measurement]]:
    """The ID of the machine and its measurements. A run that was cut off, or lost a line, is refused."""
    # Not `splitlines`: it also cuts at signs such as U+2028, which may stand inside a name.
    lines = data.decode("utf-8", "strict").removesuffix("\n").split("\n") if len(data) <= MAX_LINES * 1000 else []
    if not 3 <= len(lines) <= MAX_LINES or max(map(len, lines)) > MAX_LINE:
        raise OcptvError("too short, too long or empty")
    try:
        artifacts = [json.loads(line) for line in lines]
        if [one["sequenceNumber"] for one in artifacts] != list(range(len(artifacts))):
            raise OcptvError("a line is missing or in the wrong place")
        if artifacts[0]["schemaVersion"]["major"] != VERSION["major"]:
            raise OcptvError("another version of the format")
        machine = artifacts[1]["testRunArtifact"]["testRunStart"]["dutInfo"]["dutInfoId"]
        if "testRunEnd" not in artifacts[-1].get("testRunArtifact", {}):
            raise OcptvError("the run has no end")
        found = [_ours(one["testStepArtifact"]) for one in artifacts if "testStepArtifact" in one]
        return str(machine), [Measurement.from_dict(one) for one in found if one]
    except (KeyError, TypeError, AttributeError, IndexError, json.JSONDecodeError, RecursionError) as error:
        raise OcptvError(f"not a run in this format: {str(error)[:120]}") from None
    except ValueError as error:
        raise error if isinstance(error, OcptvError) else OcptvError(str(error)[:200]) from None
