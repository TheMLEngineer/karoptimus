"""The replay gives the same bytes, and a damaged or strange bundle is refused."""

import gzip
import io
import json
import os
import random
import struct
import subprocess
import sys
import warnings
import zipfile
import zlib

import pytest
from conftest import ROOT, RUN_ID, detector_lines

from karoptimus.adapters.mock_replay import MACHINE
from karoptimus.engine import bundle
from karoptimus.engine.bundle import BundleError, canonical, replay
from karoptimus.engine.recorder import Recorder
from karoptimus.registry.load import installed, installed_bytes, metric_names, missing_raw_inputs
from karoptimus.shells.cli import main


def unpack(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def repack(files: dict[str, bytes], fix_hashes: bool = True) -> bytes:
    """What a forger with this program could do: change a file and write fresh hashes."""
    files = dict(files)
    if fix_hashes:
        report = json.loads(files["report.json"])
        files["manifest.json"] = bundle._manifest(files, report["run"]["app_version"])
    return bundle._pack(files)


def test_the_replay_is_identical(demo_bundle):
    result = replay(demo_bundle)
    assert result.difference is None
    assert canonical(result.verdict) == unpack(demo_bundle)["verdict.json"]
    assert result.verdict["verdict"]["line"].startswith("SYNTHETIC")
    assert result.report["run"]["ended_utc"] is not None


def test_made_up_lines_say_simulated_and_live_checks_say_planted(demo_bundle):
    files = unpack(demo_bundle)
    telemetry, measured = ([json.loads(line) for line in files[name].splitlines()]
                           for name in ("telemetry.jsonl", "measurements.jsonl"))
    for line in telemetry:
        if line["kind"] == "sample":
            assert line.get("simulated", False) != line.get("planted", False), line     # one of both, never both
    for line in measured:
        assert line.get("simulated", False) == (line["phase"] != "detector")    # the four faults are live checks


def test_every_ratio_can_be_calculated_again(demo_bundle):
    """From the recorder through the bundle into the report: the raw values arrive, and they lead to the ratio."""
    raw_inputs, calculated = installed()["raw_inputs"], set()
    files = unpack(demo_bundle)
    for line in map(json.loads, files["measurements.jsonl"].splitlines()):
        assert missing_raw_inputs(installed(), line) == []
    for test in json.loads(files["report.json"])["tests"]:
        values = {metric["name"]: metric["value"] for metric in test["metrics"]}
        for name in values.keys() & raw_inputs.keys():
            first, second = (values[raw] for raw in raw_inputs[name][:2])
            rule = {"headroom_gb": lambda a, b: a - b, "wrong_products": max}.get(name, lambda a, b: a / b)
            assert values[name] == pytest.approx(rule(first, second), abs=1e-4), name
            calculated.add(name)
    # The rest belongs to plants, to runs with less evidence, or
    # to SSD-06, which L3 leaves out.
    assert raw_inputs.keys() - calculated == {
        "kl_separation", "ratio_self", "bandwidth_vs_baseline", "read_vs_baseline",
        "p99_vs_baseline", "round_spread", "round_trend", "sustained_vs_peak"}


def test_less_evidence_survives_the_bundle(tmp_path):
    with Recorder(tmp_path, RUN_ID, metric_names(installed())) as recorder:
        recorder.begin()
        for line in detector_lines():
            recorder.measure("detector", None, line["metrics"], line["fault_class"], ms_to_detect=1)
        declared = {"mode": "RUN:LIMITED", "limited": "no admin rights", "coverage": "1 record"}
        for phase, healthy, fault in (("plant", False, "READING"), ("real", True, None)):
            metrics = [{"name": "health_ok", "value": healthy, "unit": "bool"}]
            recorder.measure(phase, "SSD-01", metrics, fault, **declared)
        recorder.end()
    result = replay(bundle.build(tmp_path, installed_bytes(), MACHINE, "L2_PART"))
    entry = result.report["tests"][0]
    assert result.difference is None
    assert (entry["status"], entry["limited"]) == ("OK", "no admin rights")


def test_ai_03_keeps_its_value_without_a_verdict(demo_bundle):
    entry = next(test for test in replay(demo_bundle).report["tests"] if test["id"] == "AI-03")
    assert (entry["status"], entry["reason_code"]) == ("NOT_CHECKED", "NO_BASELINE")
    assert entry["metrics"][0]["name"] == "kl_divergence" and entry["plant"]["caught"] is True


def test_the_verdict_is_in_canonical_form(demo_bundle):
    text = unpack(demo_bundle)["verdict.json"]
    document = json.loads(text)
    assert text == json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert set(document) == {"detector_proof", "tests", "verdict"}
    assert set(document["tests"][0]) == {"id", "status", "reason_code", "blocks_ai", "code"}
    assert canonical({"b": 0.1 + 0.2, "a": "°"}) == '{"a":"°","b":0.30000000000000004}'.encode()
    with pytest.raises(ValueError):
        canonical(float("nan"))


def test_the_zip_is_reproducible(demo_bundle):
    files = unpack(demo_bundle)
    assert bundle._pack(files) == demo_bundle
    with zipfile.ZipFile(io.BytesIO(demo_bundle)) as archive:
        assert archive.namelist() == sorted((*bundle.ALWAYS, *bundle.OPEN))
        assert {info.date_time for info in archive.infolist()} == {(1980, 1, 1, 0, 0, 0)}


def test_the_zip_writer_gives_the_same_bytes_on_every_system():
    """A fixed hash. It would change if a Python version or a system wrote the zip in another way."""
    files = {name: name.encode() for name in bundle.ALWAYS}
    assert bundle.sha256(bundle._pack(files)) == "9e80218a386d092f2897b3d6b91e8999ef499ccac808b96bce27a10588ccad90"
    assert bundle.sha256(bundle._pack(files, "0.1.0")) == (      # bundles of the first version stay readable
        "10edc8f772a255e8b7b0882dc6d6e9665cb0288037f8e07dce71b7f289c708bf")


@pytest.mark.parametrize("settings", [
    {"PYTHONHASHSEED": "1", "TZ": "Asia/Kolkata", "LC_ALL": "C"},
    {"PYTHONHASHSEED": "4242", "TZ": "America/St_Johns", "LC_ALL": "de_DE.UTF-8"},
])
def test_a_fresh_process_with_other_settings_reaches_the_same_bytes(demo_bundle, tmp_path, settings):
    path = tmp_path / "demo.zip"
    path.write_bytes(demo_bundle)
    answer = subprocess.run([sys.executable, "-m", "karoptimus.shells.cli", "replay", "--json", str(path)],
                            env={**os.environ, **settings}, cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert answer.returncode == 0, answer.stderr
    document = json.loads(answer.stdout)
    assert document["result"] == "IDENTICAL"
    assert document["verdict_sha256"] == bundle.sha256(unpack(demo_bundle)["verdict.json"])


def test_one_changed_byte_is_refused_wherever_it_is(demo_bundle):
    rng = random.Random(11)
    size = len(demo_bundle)
    places = {0, 10, 12, 30, size - 1, size - 5, size - 25} | {rng.randrange(size) for _ in range(150)}
    for place in places:
        damaged = bytearray(demo_bundle)
        damaged[place] ^= 1 << rng.randrange(8)
        with pytest.raises(BundleError):
            replay(bytes(damaged))


def test_a_changed_file_is_refused_by_its_hash(demo_bundle):
    """The zip around it is made anew, so that only the SHA-256 in the manifest can notice."""
    for name in bundle.ALWAYS[1:]:
        files = unpack(demo_bundle)
        files[name] = files[name][:-2] + b" " + files[name][-2:]
        with pytest.raises(BundleError, match=f"SHA-256 of {name}"):
            replay(repack(files, fix_hashes=False))


def test_added_bytes_are_refused(demo_bundle):
    for damaged in (b"x" + demo_bundle, demo_bundle + b"x", demo_bundle[:-1], b"", b"not a zip"):
        with pytest.raises(BundleError):
            replay(damaged)


def test_a_forged_verdict_or_report_shows_the_first_difference(demo_bundle):
    files = unpack(demo_bundle)
    files["verdict.json"] = files["verdict.json"].replace(b'"status":"NOTE"', b'"status":"OK"')
    assert "verdict.json.tests" in replay(repack(files)).difference
    files = unpack(demo_bundle)
    files["report.json"] = files["report.json"].replace(b'"suspect":"load"', b'"suspect":"driver"')
    assert replay(repack(files)).difference == (
        "report.json.verdict.suspect: the bundle says 'driver', the replay says 'load'")
    files = unpack(demo_bundle)
    files["verdict.json"] += b"\n"
    assert "verdict.json" in replay(repack(files)).difference


def test_a_changed_measurement_changes_the_verdict(demo_bundle):
    files = unpack(demo_bundle)
    old = b'{"name":"wrong_products","unit":"count","value":0}'
    assert files["measurements.jsonl"].count(old) == 1
    files["measurements.jsonl"] = files["measurements.jsonl"].replace(old, old.replace(b"0", b"3"))
    result = replay(repack(files))
    assert result.difference is not None
    assert result.verdict["verdict"]["status"] == "FAIL"


def test_the_catalog_inside_the_bundle_decides(demo_bundle):
    files = unpack(demo_bundle)
    old = b'{metric: hot_speed_ratio, op: "<", value: 0.80}'
    files["tests_catalog.yaml"] = files["tests_catalog.yaml"].replace(old, old.replace(b"0.80", b"0.99"), 1)
    result = replay(repack(files))
    assert {test["id"]: test["status"] for test in result.verdict["tests"]}["COOL-01"] == "NOTE"


def raw_zip(entries: list[tuple[str, bytes]], method: int = zipfile.ZIP_STORED) -> bytes:
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")     # zipfile itself warns about a name that comes twice
        with zipfile.ZipFile(buffer, "w", method) as archive:
            for name, content in entries:
                archive.writestr(name, content)
    return buffer.getvalue()


def test_strange_names_are_refused(demo_bundle, tmp_path):
    entries = list(unpack(demo_bundle).items())
    for name in ("../evil.txt", "/etc/evil", "sub/../verdict.json", "..\\evil", "notes.txt", "Report.json"):
        with pytest.raises(BundleError, match="unknown file name"):
            replay(raw_zip([*entries, (name, b"x")]))
    with pytest.raises(BundleError, match="twice"):
        replay(raw_zip([*entries, entries[-1]]))
    with pytest.raises(BundleError, match="missing"):
        replay(raw_zip(entries[:-1]))
    assert list(tmp_path.iterdir()) == []


def test_a_zip_bomb_is_refused_before_it_unpacks(demo_bundle, monkeypatch):
    entries = list(unpack(demo_bundle).items())
    with pytest.raises(BundleError, match="compressed"):
        replay(raw_zip(entries, zipfile.ZIP_DEFLATED))
    monkeypatch.setattr(bundle, "MAX_BYTES", len(demo_bundle) - 1)
    with pytest.raises(BundleError, match="200 MB"):
        replay(demo_bundle)


def test_more_than_200_mb_unpacked_is_refused(demo_bundle):
    """The sizes in the zip's directory are only claims, but a claim of 300 MB is enough to say no."""
    damaged = bytearray(demo_bundle)
    place = damaged.index(b"PK\x01\x02") + 24
    damaged[place:place + 4] = (300_000_000).to_bytes(4, "little")
    with pytest.raises(BundleError, match="200 MB"):
        replay(bytes(damaged))


@pytest.mark.parametrize("name, content", [
    ("manifest.json", b"[]"),
    ("manifest.json", b"{"),
    ("tests_catalog.yaml", b"!!python/object/apply:os.system ['true']"),
    ("tests_catalog.yaml", b"[" * 5000),
    ("measurements.jsonl", b'{"v": NaN}\n'),
    ("telemetry.jsonl", b""),
    ("report.json", b"{}"),
    ("verdict.json", b"\xff"),
])
def test_nonsense_inside_a_correct_zip_is_refused(demo_bundle, name, content):
    files = unpack(demo_bundle)
    version = json.loads(files["report.json"])["run"]["app_version"]
    files[name] = content
    if name != "manifest.json":
        files["manifest.json"] = bundle._manifest(files, version)
    with pytest.raises(BundleError):
        replay(bundle._pack(files))


def test_lines_of_two_runs_are_refused(demo_bundle):
    files = unpack(demo_bundle)
    first, rest = files["measurements.jsonl"].split(b"\n", 1)
    line = json.loads(first) | {"run_id": RUN_ID}
    files["measurements.jsonl"] = json.dumps(line).encode() + b"\n" + rest
    with pytest.raises(BundleError, match="more than one run"):
        replay(repack(files))


def record(folder, detector, end=True, machine=MACHINE):
    with Recorder(folder, RUN_ID, metric_names(installed())) as recorder:
        recorder.begin()
        for line in detector:
            recorder.measure("detector", None, line["metrics"], line["fault_class"], ms_to_detect=1)
        recorder.measure("real", "PWR-04", [], reason_code="NO_BATTERY")
        if end:
            recorder.end()
    return bundle.build(folder, installed_bytes(), machine, "L2_PART")


def test_a_run_without_its_end_is_a_finding(tmp_path):
    result = replay(record(tmp_path, detector_lines(), end=False))
    assert result.difference is None and result.report["run"]["ended_utc"] is None
    assert result.report["tests"][0]["applicable"] is False


def test_an_unverified_run_fits_the_schema_too(tmp_path):
    result = replay(record(tmp_path, detector_lines()[1:]))
    assert result.report["detector_proof"]["verified"] is False
    assert result.report["detector_proof"]["faults"][0]["ms_to_detect"] is None
    assert (result.report["run"]["exit_code"], result.report["verdict"]["ai_setup"]) == (2, "blocked")


def test_the_machine_description_is_cleaned(tmp_path, monkeypatch):
    monkeypatch.setenv("USER", "zaphod")
    data = record(tmp_path, detector_lines(), machine=MACHINE | {"cpu": "the CPU of zaphod, S/N: 12345"})
    assert b"zaphod" not in data and b"12345" not in data


# ---- Large logs ----

@pytest.fixture(scope="module")
def large_run() -> dict[str, bytes]:
    """The files of a run whose telemetry has more than 1,000,000 bytes. Written directly, because it's quicker."""
    line = {"v": 1, "run_id": RUN_ID, "t_mono_ns": 5, "t_utc": "2027-02-06T10:00:00.000Z", "test_id": None}
    sample = {"kind": "sample", "source": "x", "device": "gpu0", "period_ms": 1000, "fresh": True}
    lines = [line | {"kind": "begin"}, *(line | sample | {"values": {"temp_c": 40 + n % 50}} for n in range(5000)),
             line | {"kind": "end"}]
    text = "".join(json.dumps(line | {"seq": seq}) + "\n" for seq, line in enumerate(lines))
    measured = [{**line, "test_id": None, "metrics": line["metrics"], "ms_to_detect": 1} for line in detector_lines()]
    measured.append({"phase": "real", "test_id": "PWR-04", "fault_class": None, "metrics": [],
                     "reason_code": "NO_BATTERY"})
    head = {"v": 1, "run_id": RUN_ID, "t_mono_ns": 5}
    return {"telemetry.jsonl": text.encode(), "measurements.jsonl": "".join(
        json.dumps(head | line | {"seq": seq}) + "\n" for seq, line in enumerate(measured)).encode()}


def build_from(files: dict[str, bytes], folder, level: str = "L4_BURN_IN") -> bytes:
    for name, content in files.items():
        (folder / name).write_bytes(content)
    return bundle.build(folder, installed_bytes(), MACHINE, level)


def test_a_large_log_is_packed_and_replays_identically(large_run, tmp_path):
    data = build_from(large_run, tmp_path)
    files = unpack(data)
    assert list(files) == sorted(name if name != "telemetry.jsonl" else "telemetry.jsonl.gz"
                                 for name in (*bundle.ALWAYS, *bundle.OPEN))
    assert len(files["telemetry.jsonl.gz"]) < len(large_run["telemetry.jsonl"]) / 10
    assert gzip.decompress(files["telemetry.jsonl.gz"]) == large_run["telemetry.jsonl"]     # any gzip tool can read it
    result = replay(data)
    assert result.difference is None
    assert result.report["telemetry"] == {
        "file": "telemetry.jsonl.gz", "sha256": bundle.sha256(large_run["telemetry.jsonl"]), "lines": 5002,
        "loop_hz": 1}
    assert build_from(large_run, tmp_path) == data      # built twice, the same bytes


def test_packed_bytes_have_a_fixed_head():
    packed = bundle.gzip_bytes(b"karoptimus" * 1000)
    assert packed[:10].hex() == "1f8b08000000000000ff"      # deflate, no name, time 0, level 6, system unknown
    assert packed == bundle.gzip_bytes(b"karoptimus" * 1000)
    assert bundle.gunzip_bytes(packed, 10_000) == b"karoptimus" * 1000


def deflated(text: bytes, level: int) -> bytes:
    """The same text as another encoder would pack it: other bytes, equally valid."""
    packer = zlib.compressobj(level, zlib.DEFLATED, -zlib.MAX_WBITS)
    tail = struct.pack("<II", zlib.crc32(text), len(text))
    return bundle._GZIP_HEAD + packer.compress(text) + packer.flush() + tail


def test_another_encoder_gives_other_bytes_and_the_same_replay(large_run, tmp_path, monkeypatch):
    """Python 3.14 on Windows packs with zlib-ng, Linux and macOS with zlib. A stranger must be able to replay both."""
    built = {}
    for level in (6, 9):
        monkeypatch.setattr(bundle, "gzip_bytes", lambda text, level=level: deflated(text, level))
        built[level] = build_from(large_run, tmp_path)
    monkeypatch.setattr(bundle, "gzip_bytes", lambda text: pytest.fail("a replay never packs again"))
    assert unpack(built[6])["telemetry.jsonl.gz"] != unpack(built[9])["telemetry.jsonl.gz"]
    results = [replay(data) for data in built.values()]
    assert [result.difference for result in results] == [None, None]
    assert results[0].report == results[1].report and results[0].sha256 == results[1].sha256
    for data in built.values():
        start, size = data.index(bundle._GZIP_HEAD), len(data)
        for place in (start + 500, start + 5000, 6, size - 10, data.rindex(b"PK\x01\x02") + 8):
            damaged = bytearray(data)
            damaged[place] ^= 1
            path = tmp_path / "damaged.zip"
            path.write_bytes(damaged)
            assert main(["replay", str(path)]) == 4, place


def test_a_packed_log_with_another_text_is_noticed(large_run, tmp_path):
    files = unpack(build_from(large_run, tmp_path))
    files["telemetry.jsonl.gz"] = bundle.gzip_bytes(large_run["telemetry.jsonl"].replace(b"41", b"42", 1))
    assert "report.json.telemetry.sha256" in replay(repack(files)).difference


def test_bundles_of_the_first_version_replay_as_they_are(large_run, tmp_path, monkeypatch):
    with monkeypatch.context() as past:
        past.setattr(bundle, "__version__", "0.1.0")
        past.setattr(bundle, "_pack", lambda files, version="0.1.0", pack=bundle._pack: pack(files, version))
        old = build_from(large_run, tmp_path)
    files = unpack(old)
    result = replay(old)
    assert result.difference is None and list(files)[0] == "manifest.json"
    assert result.report["telemetry"]["sha256"] == bundle.sha256(files["telemetry.jsonl.gz"])


def test_the_threshold_is_exact(large_run, tmp_path, monkeypatch):
    size = len(large_run["telemetry.jsonl"])
    assert size > bundle.GZIP_FROM == 1_000_000
    monkeypatch.setattr(bundle, "GZIP_FROM", size)
    assert "telemetry.jsonl.gz" in unpack(build_from(large_run, tmp_path))
    monkeypatch.setattr(bundle, "GZIP_FROM", size + 1)
    plain = build_from(large_run, tmp_path)
    assert "telemetry.jsonl" in unpack(plain)
    monkeypatch.setattr(bundle, "GZIP_FROM", size)
    with pytest.raises(BundleError, match="only then"):
        replay(plain)       # large but not packed


def test_a_small_log_must_not_be_packed(demo_bundle):
    files = unpack(demo_bundle)
    files["telemetry.jsonl.gz"] = bundle.gzip_bytes(files.pop("telemetry.jsonl"))
    with pytest.raises(BundleError, match="only then"):
        replay(repack(files))


def test_every_other_way_to_pack_the_same_log_is_refused(large_run, tmp_path):
    """Even with fresh hashes: the text is the same, so only the rules for the gzip file can notice."""
    files = unpack(build_from(large_run, tmp_path))
    good, text = files["telemetry.jsonl.gz"], large_run["telemetry.jsonl"]
    strange = {
        "a time in the head": good[:4] + b"\x01" + good[5:],
        "another system": good[:9] + b"\x03" + good[10:],
        "a file name": gzip_with_name(text),
        "a second file behind it": good + bundle.gzip_bytes(b""),
        "bytes behind it": good + b"x",
        "a wrong checksum": good[:-8] + bytes([good[-8] ^ 1]) + good[-7:],
        "a wrong length": good[:-4] + struct.pack("<I", len(text) + 1),
        "cut off": good[:-9],
        "only a head": good[:10],
        "nothing": b"",
        "the plain text": text,
    }
    for what, packed in strange.items():
        with pytest.raises(BundleError):
            replay(repack(files | {"telemetry.jsonl.gz": packed}))
            pytest.fail(f"accepted: {what}")


def gzip_with_name(text: bytes) -> bytes:
    buffer = io.BytesIO()
    with gzip.GzipFile("telemetry.jsonl", "wb", mtime=0, fileobj=buffer) as file:
        file.write(text)
    return buffer.getvalue()


def test_a_changed_byte_in_a_packed_log_is_refused(large_run, tmp_path):
    data = build_from(large_run, tmp_path)
    start = data.index(b"\x1f\x8b\x08")
    size = len(unpack(data)["telemetry.jsonl.gz"])
    rng = random.Random(5)
    for place in [*range(start, start + 12), *(start + rng.randrange(size) for _ in range(30))]:
        damaged = bytearray(data)
        damaged[place] ^= 1 << rng.randrange(8)
        with pytest.raises(BundleError):
            replay(bytes(damaged))


def test_a_stranger_gets_less_room_than_an_own_run(demo_bundle, tmp_path, monkeypatch):
    """An own run of many hours may be larger than what anybody else may send."""
    path = tmp_path / "report.zip"
    path.write_bytes(demo_bundle)
    own = unpack(demo_bundle)["machine_id"].decode().strip()
    assert bundle.STRANGE_BYTES == 50_000_000
    assert bundle.opened(path, lambda: pytest.fail("a small one needs no ID")).difference is None
    monkeypatch.setattr(bundle, "STRANGE_BYTES", len(demo_bundle) - 1)
    with pytest.raises(BundleError, match="50 MB"):
        bundle.opened(path, lambda: "another machine")
    with pytest.raises(BundleError, match="50 MB"):
        bundle.opened(path, lambda: "")
    assert bundle.opened(path, lambda: own).difference is None
    path.write_bytes(b"PK" + bytes(len(demo_bundle)))
    with pytest.raises(BundleError, match="50 MB"):
        bundle.opened(path, lambda: "")


def test_a_gzip_bomb_is_stopped_at_the_limit():
    packer = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    bomb = bundle._GZIP_HEAD + packer.compress(bytes(50_000_000)) + packer.flush()
    assert len(bomb) < 100_000
    with pytest.raises(BundleError, match="200 MB"):
        bundle.gunzip_bytes(bomb, 1_000_000)


def test_a_run_too_large_to_replay_is_not_built(large_run, tmp_path, monkeypatch):
    monkeypatch.setattr(bundle, "MAX_BYTES", len(large_run["telemetry.jsonl"]) + 10)
    with pytest.raises(BundleError, match="200 MB"):
        build_from(large_run, tmp_path)


def test_both_forms_of_the_log_in_one_bundle_are_refused(large_run, tmp_path):
    files = unpack(build_from(large_run, tmp_path))
    with pytest.raises(BundleError, match="doubled"):
        replay(raw_zip([*files.items(), ("telemetry.jsonl", large_run["telemetry.jsonl"])]))
