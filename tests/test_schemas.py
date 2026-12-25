"""The schemas are the ones from the spec, the examples pass, and wrong documents are refused."""

import copy

import extract_spec
import pytest
from conftest import example

from karoptimus.registry.load import installed, missing_raw_inputs
from karoptimus.schemas.load import SchemaError, check, read_json, read_lines


def test_the_schemas_and_examples_are_exactly_those_of_the_spec():
    files = extract_spec.wanted_files()
    assert len(files) == 6
    for path, text in files.items():
        assert path.read_bytes() == text.encode("utf-8"), f"{path.name} differs from the spec"


def test_the_examples_from_the_spec_pass():
    check("report", example("report.example.json"))
    for line in example("telemetry.example.jsonl"):
        check("telemetry", line)
    for line in example("measurements.example.jsonl"):
        check("measurement", line)


def test_the_examples_hold_the_raw_values_behind_their_ratios():
    for line in example("measurements.example.jsonl"):
        assert missing_raw_inputs(installed(), line) == []
    for test in example("report.example.json")["tests"]:
        assert missing_raw_inputs(installed(), test | {"phase": "real"}) == []


def change(document, path: str, value):
    """Sets one value, or removes the key when the value is `...`."""
    document = copy.deepcopy(document)
    *way, last = [int(step) if step.isdigit() else step for step in path.split("/")]
    place = document
    for step in way:
        place = place[step]
    if value is ...:
        del place[last]
    else:
        place[last] = value
    return document


def unverified(report: dict, **verdict) -> dict:
    """A correct report of a run whose detector missed one fault, plus the given mistakes."""
    report = change(report, "detector_proof/faults/0/caught", False)
    report["detector_proof"]["verified"] = False
    report["run"]["exit_code"] = 2
    report["verdict"] |= {"status": "NOT_CHECKED", "ai_setup": "blocked"} | verdict
    return report


def test_a_correct_unverified_report_passes():
    check("report", unverified(example("report.example.json")))


@pytest.mark.parametrize("mistake", [
    {"status": "OK"}, {"status": "NOTE"}, {"ai_setup": "allowed"},
])
def test_unverified_detector_allows_neither_a_status_nor_the_ai_setup(mistake):
    with pytest.raises(SchemaError):
        check("report", unverified(example("report.example.json"), **mistake))


@pytest.mark.parametrize("path, value", [
    ("run/id", "not-a-uuid"),
    ("run/started_utc", "yesterday"),
    ("run/started_utc", "2027-02-30T10:00:00Z"),
    ("run/exit_code", 5),
    ("run/registry_sha256", "abc"),
    ("machine/ram_gb", 0),
    ("machine/host_name", "my-laptop"),
    ("verdict/line", "x" * 121),
    ("verdict/status", "CERTIFIED"),
    ("verdict/suspect", "ghost"),
    ("detector_proof/verified", False),                 # four caught, but called unverified
    ("detector_proof/faults/0/caught", False),          # one missed, but called verified
    ("detector_proof/faults/3/simulated", False),       # a simulated fault sold as a real one
    ("detector_proof/faults/0/simulated", True),
    ("detector_proof/faults/0/class", "STALL"),         # a class twice, another one missing
    ("tests/0/id", "GPU-09"),
    ("tests/0/coverage", ...),                          # an OK that doesn't say how much
    ("tests/0/plant", None),                            # an OK without a plant
    ("tests/0/plant/caught", False),                    # a missed plant with an OK
    ("tests/1/code", ...),                              # a NOTE without its help code
    ("tests/1/metrics", []),                            # a NOTE without a value
    ("tests/2/reason_code", ...),                       # NOT_CHECKED without a reason
    ("tests/2/reason_code", "BAD_LUCK"),
    ("telemetry/loop_hz", 11),
    ("tests", []),
])
def test_a_wrong_report_is_refused(path, value):
    with pytest.raises(SchemaError):
        check("report", change(example("report.example.json"), path, value))


def test_a_blocking_fail_forbids_the_ai_setup():
    report = change(example("report.example.json"), "tests/0/status", "FAIL")
    report["tests"][0]["code"] = "KO-GPU-01"
    with pytest.raises(SchemaError):
        check("report", report)
    check("report", change(report, "verdict/ai_setup", "blocked"))


@pytest.mark.parametrize("line, path, value", [
    (1, "values/mem_temp_c", "hot"),
    (1, "values/mem_clock_mhz", "fast"),
    (1, "values/swap_in_mb_s", "a lot"),
    (1, "values/swap_in_mb_s", -1),
    (1, "values/user_name", "somebody"),
    (1, "values/util_pct", 101),
    (1, "values/throttle", ["MAGIC"]),
    (1, "missing/ecc_corrected", "BAD_LUCK"),
    (1, "period_ms", ...),
    (1, "simulated", 1),
    (0, "t_utc", "10:00"),
    (0, "kind", "note"),
    (2, "event", ...),
    (2, "detail", "x" * 301),
])
def test_a_wrong_telemetry_line_is_refused(line, path, value):
    with pytest.raises(SchemaError):
        check("telemetry", change(example("telemetry.example.jsonl")[line], path, value))


@pytest.mark.parametrize("line, path, value", [
    (0, "test_id", "GPU-01"),               # the detector belongs to no test
    (0, "fault_class", None),
    (1, "metrics", []),                     # a plant that measured nothing
    (1, "test_id", None),
    (2, "fault_class", "BITFLIP"),          # a real line with a fault in it
    (2, "coverage", ...),
    (2, "metrics", []),                     # no value and no reason either
    (2, "metrics/0/value", [1]),
    (2, "metrics/0/unit", ...),
    (3, "reason_code", "BAD_LUCK"),
    (2, "simulated", "yes"),
    (2, "mode", "RUN:LIMITED"),             # without a word about what was missing
    (2, "mode", "SOMEHOW"),
    (2, "limited", ""),
    (2, "limited", "  "),
    (2, "reference", "baseline"),           # compared with the best day, but not declared as limited
])
def test_a_wrong_measurement_line_is_refused(line, path, value):
    with pytest.raises(SchemaError):
        check("measurement", change(example("measurements.example.jsonl")[line], path, value))


def test_the_new_optional_fields_pass():
    line = example("measurements.example.jsonl")[2]
    limited = {"mode": "RUN:LIMITED", "limited": "no admin rights"}
    for extra in ({"mode": "RUN"}, {"simulated": True}, limited, limited | {"reference": "first_day"}):
        check("measurement", line | extra)
    check("telemetry", example("telemetry.example.jsonl")[1] | {"simulated": True})


@pytest.mark.parametrize("text", ['{"a": NaN}', '{"a": Infinity}', '[-Infinity]', '{"a": 1e999}', '{"a": 1, "a": 2}',
                                  '{"a": ', "[" * 200_000, b"\xff\xfe"])
def test_loose_json_is_refused(text):
    with pytest.raises(SchemaError):
        read_json(text)


def test_a_lost_or_cut_line_is_noticed():
    lines = (extract_spec.FIXTURES / "telemetry.example.jsonl").read_bytes().splitlines(keepends=True)
    assert len(read_lines("telemetry", b"".join(lines))) == 3
    with pytest.raises(SchemaError, match="lost"):
        read_lines("telemetry", lines[0] + lines[2])
    with pytest.raises(SchemaError, match="cut off"):
        read_lines("telemetry", b"".join(lines)[:-10])
