"""One shape for a measurement, and the same run in the format of the Open Compute Project."""

import json

import pytest

from karoptimus import specs
from karoptimus.contracts import ocptv_codec as ocptv
from karoptimus.contracts.types import EngineeringNote, Measurement, Provenance, Verdict, is_healthy
from karoptimus.probe import physics

NOTE = EngineeringNote("Android doesn't share this temperature.", "SELinux blocks /sys/class/thermal.", "120 s of load")
FAST = Measurement("VRAM-04", "gpu", "Memory speed", 518.2, "GB/s", Verdict.PASS, Provenance.EMPIRICAL_SOAK, "wgpu",
                   576.1, "silicon_register")
BLOCKED = Measurement("COOL-03", "cooling", "Heat", None, "°C", Verdict.UNAVAILABLE, Provenance.UNAVAILABLE, "android",
                      engineering_note=NOTE)
WARM = Measurement("COOL-01", "cooling", "Heat", 97, "°C", Verdict.NOTE, Provenance.SILICON_REGISTER, "sysfs")
RUN = {"machine_id": "6f0f0a52-0000-4000-8000-000000000001", "version": "2.0.0", "command": "karo check",
       "timestamp": "2026-12-31T00:00:00Z"}


def like(one, **changes):
    return Measurement.from_dict(one.as_dict() | changes)


@pytest.mark.parametrize("one, changes", [
    (BLOCKED, {"value": 0.0}), (BLOCKED, {"verdict": "PASS"}), (BLOCKED, {"engineering_note": None}),
    (BLOCKED, {"provenance": "OEM_UNTRUSTED", "value": 0}), (FAST, {"value": None}), (FAST, {"value": float("nan")}),
    (FAST, {"value": True}), (FAST, {"verdict": "UNAVAILABLE"}), (FAST, {"subsystem": "engine"}),
    (FAST, {"benign_laptop_turbo": True})])
def test_a_blocked_sensor_can_never_look_like_a_value(one, changes):
    with pytest.raises(ValueError):
        like(one, **changes)


def test_a_note_says_something_to_both_readers():
    with pytest.raises(ValueError):
        EngineeringNote("Not available.", " ", "")


def test_healthy_means_that_something_was_measured_and_no_note_is_open():
    harmless = like(WARM, benign_laptop_turbo=True)
    assert is_healthy([FAST]) and is_healthy([FAST, harmless, BLOCKED])
    assert not is_healthy([FAST, WARM]) and not is_healthy([BLOCKED]) and not is_healthy([])
    assert not is_healthy([FAST, like(FAST, verdict="FAIL")])


def test_a_run_survives_the_way_there_and_back():
    data = ocptv.write([FAST, BLOCKED, WARM], **RUN)
    assert ocptv.read(data) == (RUN["machine_id"], [FAST, BLOCKED, WARM])
    assert ocptv.write([FAST, BLOCKED, WARM], **RUN) == data and data.isascii() is False


@pytest.mark.parametrize("sign", ["\u2028", "\u2029", "\x85", "\x0c", "\r\n"])
def test_a_strange_sign_in_a_name_doesnt_cut_a_line(sign):
    """Python's `splitlines` knows eleven ends of a line, the format knows one. Names come from the firmware."""
    odd = like(FAST, name=f"Memory{sign}speed")
    data = ocptv.write([odd, BLOCKED], **RUN)
    assert ocptv.read(data)[1] == [odd, BLOCKED] == ocptv.read(data.replace(b"\n", b"\r\n"))[1]


def test_the_lines_follow_the_format():
    lines = [json.loads(line) for line in ocptv.write([FAST, BLOCKED], **RUN).decode().splitlines()]
    assert lines[0]["schemaVersion"] == {"major": 2, "minor": 0}
    assert [line["sequenceNumber"] for line in lines] == list(range(len(lines)))
    for line in lines:
        assert len({"schemaVersion", "testRunArtifact", "testStepArtifact"} & set(line)) == 1 and line["timestamp"]
    start = lines[1]["testRunArtifact"]["testRunStart"]
    assert {"name", "version", "commandLine", "parameters", "dutInfo"} <= set(start) and start["dutInfo"]["dutInfoId"]
    steps = [line["testStepArtifact"] for line in lines if "testStepArtifact" in line]
    assert all(len(set(step) - {"testStepId"}) == 1 for step in steps)
    assert [step["diagnosis"]["type"] for step in steps if "diagnosis" in step] == ["PASS", "UNKNOWN"]
    assert sum("measurement" in step for step in steps) == 1        # the blocked sensor gives none
    assert lines[-1]["testRunArtifact"]["testRunEnd"] == {"status": "COMPLETE", "result": "PASS"}


@pytest.mark.parametrize("found, end", [([FAST, like(FAST, verdict="FAIL")], ("COMPLETE", "FAIL")),
                                        ([BLOCKED], ("SKIP", "NOT_APPLICABLE"))])
def test_the_end_of_a_run(found, end):
    last = json.loads(ocptv.write(found, **RUN).decode().splitlines()[-1])["testRunArtifact"]["testRunEnd"]
    assert (last["status"], last["result"]) == end


def test_a_broken_file_is_refused():
    lines = ocptv.write([FAST, BLOCKED], **RUN).splitlines(keepends=True)
    faked = b"".join(lines).replace(b'"value":null', b'"value":0')
    for data in (b"", b"{}\n" * 5, b"\n".join([b"["] * 5), b"".join(lines[:-1]), b"".join(lines[:3] + lines[4:]),
                 b"".join(lines).replace(b'"major":2', b'"major":1'), faked, b"\xff" * 9):
        with pytest.raises(ValueError):
            ocptv.read(data)


@pytest.mark.parametrize("data", [b'{"a": 1, "a": 2}', b'{"a": NaN}', b"{", b"\xff"])
def test_the_specs_are_read_strictly(data):
    with pytest.raises(ValueError):
        specs.read(data)


@pytest.mark.parametrize("clock, bits, rated", [        # what NVML says for a card, and what its maker's page says
    (9001, 256, 576), (10501, 384, 1008), (9751, 384, 936.2), (2619, 5120, 3352), (14001, 512, 1792)])
def test_the_speed_of_the_memory_comes_from_its_clock_and_its_width(clock, bits, rated):
    assert physics.memory_gb_s(clock, bits) == pytest.approx(rated, rel=0.002)


def test_the_card_is_asked_first_then_the_specs_then_nobody():
    class Card:
        def memory_bus(self):
            return 9001, 256

    class Silent:
        def memory_bus(self):
            return None
    assert physics.rated_memory(Card(), 500)[0] == 576.1
    assert physics.rated_memory(Silent(), 500)[0] == physics.rated_memory(None, 500)[0] == 500
    assert physics.rated_memory(None, None) == (None, "")
