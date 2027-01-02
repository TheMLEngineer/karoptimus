"""summary.json is worked out from the OCPTV lines alone, and it's the same everywhere."""

import json

from conftest import ROOT

from karoptimus.contracts import ocptv_codec
from karoptimus.contracts.types import Verdict
from karoptimus.engine import bundle, measured
from karoptimus.probe import judge

REAL = (ROOT / "tests/fixtures/rtx4090_pulse.zip").read_bytes()


def test_the_same_run_gives_the_same_bytes():
    """The number is written down here on purpose: Linux, Windows, macOS and Android all have to reach it."""
    report = bundle.replay(REAL).report
    lines = measured.as_ocptv(report)
    assert lines == measured.as_ocptv(report) and judge.evaluate(lines) == measured.summary(report)
    assert judge.sha256(judge.evaluate(lines)) == \
        "8db437a3c8e6c0028588ab63de98023ac76e4b7b545a192b54f5a5502bee6f1c"


def test_the_summary_agrees_with_the_strict_report(demo_bundle):
    for data in (REAL, demo_bundle):
        report = bundle.replay(data).report
        told = json.loads(measured.summary(report))
        worst = {"OK": "PASS", "NOTE": "NOTE", "FAIL": "FAIL", "NOT_CHECKED": "UNAVAILABLE"}
        assert told["verdict"] == worst[report["verdict"]["status"]]
        assert told["machine_id"] == report["machine"]["id"]
        _, found = ocptv_codec.read(measured.as_ocptv(report))
        judged = {test["id"] for test in report["tests"] if test.get("applicable", True)}
        assert {one.test_id for one in found} == judged
        assert all(one.engineering_note for one in found if one.verdict is Verdict.UNAVAILABLE)


def test_a_number_says_what_it_counts(demo_bundle):
    """3 °C left until the limit once stood there as the result of the heat check, for Karo and for everybody else."""
    found = {one.test_id: one for one in measured.of_report(bundle.replay(demo_bundle).report)}
    heat, sums = found["COOL-03"], found["GPU-01"]
    assert heat.name.endswith(", room to the limit") and heat.unit == "°C" and sums.name.endswith(", wrong products")
    assert found["VRAM-04"].name == "Graphics memory speed"     # that one says it already


def test_a_bundle_carries_the_open_format_and_checks_it(demo_bundle):
    from test_bundle import repack, unpack
    files = unpack(demo_bundle)
    assert set(bundle.OPEN) <= set(files) and files["summary.json"] == judge.evaluate(files["ocptv.jsonl"])
    for line in files["sha256.txt"].decode().splitlines():
        told, name = line.split("  ")
        assert bundle.sha256(files[name]) == told
    assert set(bundle.OPEN) & {entry["path"] for entry in json.loads(files["report.json"])["files"]} == set()
    changed = repack(files | {"summary.json": files["summary.json"].replace(b"false", b"true")})
    assert "summary.json" in bundle.replay(changed).difference


def test_what_could_be_read_stands_in_the_open_format():
    lines = ocptv_codec.write([], machine_id="m", version="2.0.0", command="", timestamp="", platform=["admin: no"])
    assert ocptv_codec.platform_of(lines) == ["admin: no"]
