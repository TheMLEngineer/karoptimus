"""The bundle: a run in one reproducible zip. And the replay, which judges it again and compares bytes.

A bundle is a stranger's file. It is read in memory, never unpacked to the disk, and refused at the first doubt.
"""

import hashlib
import io
import re
import struct
import uuid
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from karoptimus import __version__
from karoptimus.contracts.ocptv_codec import platform_of
from karoptimus.engine import matcher, measured, pulse
from karoptimus.engine.judge import exit_code, judge
from karoptimus.engine.recorder import MEASUREMENTS, TELEMETRY, Filter, ended_utc, run_bytes
from karoptimus.probe import judge as verdicts
from karoptimus.registry.help import installed_help, installed_reasons
from karoptimus.registry.load import CatalogError, loop_hz_for, metric_names, read_catalog
from karoptimus.registry.models import read_companions, read_models
from karoptimus.report import html
from karoptimus.schemas.load import SchemaError, check, read_json, read_lines, write_json

SCHEMA_VERSION = "1.0"
CATALOG = "tests_catalog.yaml"
MANIFEST, REPORT, VERDICT = "manifest.json", "report.json", "verdict.json"
TELEMETRY_GZ = TELEMETRY + ".gz"
BEFORE = "before.json"        # what Pulse knew about the days before. Only its bundles have it
MODELS = "models_catalog.yaml"  # the list that the match was made from
PAGE = "report.html"
# Since version 2.0.0, for readers of the open format. They come from the report, so the report doesn't name them.
OCPTV, SUMMARY, MACHINE_ID, SUMS = "ocptv.jsonl", "summary.json", "machine_id", "sha256.txt"
OPEN = (OCPTV, SUMMARY, MACHINE_ID, SUMS)
ORDER = (MANIFEST, CATALOG, MODELS, BEFORE, MEASUREMENTS, TELEMETRY, REPORT, PAGE, VERDICT, *OPEN)
OPTIONAL = {MODELS, BEFORE, PAGE, *OPEN}
ALWAYS = tuple(name for name in ORDER if name not in OPTIONAL)
# Bundles of these versions keep their own form: the files in another order, and the hash of the packed log in the
# report. From 0.3.0 on the names are sorted, and the report holds the hash of the log's text.
FIRST_FORM = ("0.1.0",)
# Catalogs of these versions forecast a speed for every machine, also for one that no model ever ran on.
ALWAYS_A_NUMBER = ("1", "2", "3", "4")
# These offered nothing if their silent estimate was low. Since registry 7 the measured limit has the last word.
CHOSEN_BY_ESTIMATE = ("5", "6")
MAX_BYTES = 200_000_000
STRANGE_BYTES = 50_000_000  # for a report from elsewhere. Only an own run of many hours gets larger
GZIP_FROM = 1_000_000    # from this many bytes on, the telemetry is packed with gzip, and never below
_GZIP_HEAD = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff"    # no name, no time, no system: always these ten bytes
# The lines about memory end with the programs that hold it: "also on the card: some-game 2.3 GB, a-browser 0.4 GB".
_NAMED = re.compile(r"(also on the card: |most memory: )(.*)", re.S)
_SIZE = re.compile(r"(\d+\.\d) GB(?=, |$)")
_ZIP_ERRORS = (zipfile.BadZipFile, struct.error, RuntimeError, NotImplementedError, EOFError, OSError, ValueError)


class BundleError(ValueError):
    """A damaged or strange bundle. Nothing in it is believed."""


@dataclass
class Replay:
    difference: str | None      # None: identical
    verdict: dict
    report: dict                # as stored in the bundle
    sha256: str                 # of the verdict that the replay reached
    catalog: bytes
    telemetry: list[dict] = field(default_factory=list)
    page: bytes | None = None   # report.html, if the bundle has one


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(document: object) -> bytes:
    """UTF-8, sorted keys, no spaces, floats as Python's repr. The same verdict always gives the same bytes."""
    return write_json(document).encode("utf-8")


def gzip_bytes(data: bytes) -> bytes:
    """Gzip with a fixed head and level 6.

    Another zlib may pack the same text into other bytes. Python 3.14 on Windows does, with zlib-ng. So a replay
    never packs again. It takes the packed bytes as they are. The manifest holds their SHA-256, and the report that
    of the text.
    """
    packer = zlib.compressobj(6, zlib.DEFLATED, -zlib.MAX_WBITS)
    tail = struct.pack("<II", zlib.crc32(data), len(data) & 0xFFFFFFFF)
    return _GZIP_HEAD + packer.compress(data) + packer.flush() + tail


def gunzip_bytes(data: bytes, limit: int) -> bytes:
    """Unpacks at most `limit` bytes, and refuses every gzip file that gzip_bytes wouldn't write."""
    if data[:len(_GZIP_HEAD)] != _GZIP_HEAD:
        raise BundleError("the packed telemetry has a strange gzip head")
    unpacker = zlib.decompressobj(-zlib.MAX_WBITS)
    try:
        text = unpacker.decompress(data[len(_GZIP_HEAD):], limit + 1)
    except zlib.error as error:
        raise BundleError(f"damaged gzip: {error}") from None
    if len(text) > limit:
        raise _too_large(limit)
    if not unpacker.eof or unpacker.unused_data != struct.pack("<II", zlib.crc32(text), len(text) & 0xFFFFFFFF):
        raise BundleError("the packed telemetry is cut off, damaged, or followed by other bytes")
    return text


def _too_large(limit: int) -> BundleError:
    return BundleError(f"more than {50 if limit == STRANGE_BYTES else 200} MB unpacked")


def _telemetry(files: dict[str, bytes], most: int | None = None) -> bytes:
    """The telemetry as text. Small runs keep it readable, large ones pack it, and nothing in between is allowed."""
    if TELEMETRY in files:
        text = files[TELEMETRY]
    else:
        text = gunzip_bytes(files[TELEMETRY_GZ], most or MAX_BYTES)
    if (len(text) >= GZIP_FROM) != (TELEMETRY_GZ in files):
        raise BundleError(f"telemetry is packed from {GZIP_FROM} bytes on, and only then")
    if len(text) + sum(len(data) for name, data in files.items() if name != TELEMETRY) > (most or MAX_BYTES):
        raise _too_large(most or MAX_BYTES)
    return text


def _order(names, version: str) -> tuple[str, ...]:
    wanted = [TELEMETRY_GZ if name == TELEMETRY and TELEMETRY_GZ in names else name for name in ORDER
              if name not in OPTIONAL or name in names]
    return tuple(wanted if version in FIRST_FORM else sorted(wanted))


def _pack(files: dict[str, bytes], version: str = __version__) -> bytes:
    """Fixed order, fixed dates, no compression: the same files always give the same zip."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for name in _order(files, version):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system, info.external_attr = 3, 0o644 << 16
            archive.writestr(info, files[name])
    return buffer.getvalue()


def _manifest(files: dict[str, bytes], app_version: str) -> bytes:
    hashes = {name: sha256(files[name]) for name in _order(files, app_version) if name != MANIFEST}
    return canonical({"schema_version": SCHEMA_VERSION, "app_version": app_version, "files": hashes})


def _report(files: dict[str, bytes], catalog: dict, lines: list, telemetry: list, verdict: dict, given: dict) -> dict:
    """The full report. `given` holds what neither the lines nor the judge can know."""
    if not telemetry:
        raise BundleError("the telemetry is empty, so nobody knows when the run started")
    reals = {line["test_id"]: line for line in lines if line["phase"] == "real"}
    detector = {line["fault_class"]: line for line in lines if line["phase"] == "detector"}
    tests = {test["id"]: test for test in catalog["tests"]}
    caught = {fault["class"]: fault["caught"] for fault in verdict["detector_proof"]}
    log = TELEMETRY_GZ if TELEMETRY_GZ in files else TELEMETRY
    text = files[log] if given["app_version"] in FIRST_FORM else _telemetry(files)
    report = {
        "schema_version": SCHEMA_VERSION,
        "run": {"id": telemetry[0]["run_id"], "started_utc": telemetry[0]["t_utc"], "ended_utc": ended_utc(telemetry),
                "level": given["level"], "front_end": given["front_end"], "app_version": given["app_version"],
                "registry_version": catalog["registry_version"], "registry_sha256": sha256(files[CATALOG]),
                "exit_code": exit_code(verdict, lines, _events(telemetry), given["strict"])},
        "machine": given["machine"],
        "verdict": verdict["verdict"],
        "detector_proof": {"verified": all(caught.values()), "faults": [
            {"class": fault["class"], "injected_into": fault["injected_into"], "simulated": fault["simulated"],
             "caught": caught[fault["class"]],
             "ms_to_detect": detector.get(fault["class"], {}).get("ms_to_detect") if caught[fault["class"]] else None}
            for fault in catalog["detector"]]},
        "tests": [_report_test(result, tests[result["id"]], reals.get(result["id"], {}), telemetry,
                               catalog["reason_codes"]) for result in verdict["tests"]],
        "telemetry": {"file": log, "sha256": sha256(text), "lines": len(telemetry),
                      "loop_hz": given["loop_hz"]},
        "files": [{"path": name, "sha256": sha256(files[name])} for name in _order(files, given["app_version"])
                  if name not in (MANIFEST, REPORT, TELEMETRY, TELEMETRY_GZ, *OPEN)],
    }
    if BEFORE in files:
        report["pulse_diff"] = pulse.compare(pulse.check(read_json(files[BEFORE])), report["tests"])
    if MODELS in files:
        report["match"] = _match(report, files[MODELS])
    return report


def _match(report: dict, models: bytes) -> dict | None:
    try:
        return matcher.match(report, read_models(models), companions=read_companions(models),
                             always_a_number=report["run"]["registry_version"] in ALWAYS_A_NUMBER, measured_only=True,
                             chosen_by_estimate=report["run"]["registry_version"] in CHOSEN_BY_ESTIMATE).match
    except matcher.CannotMatch:
        return None


def _page(report: dict, telemetry: list, catalog: dict) -> bytes:
    """Drawn from the report without the page itself, because no page can hold its own hash."""
    others = [entry for entry in report["files"] if entry["path"] != PAGE]
    return html.render({**report, "files": others}, telemetry, catalog,
                       installed_help() | installed_reasons())


def _report_test(result: dict, test: dict, real: dict, telemetry: list, reason_codes: dict) -> dict:
    reason = result["reason_code"]
    judged = bool(real) and "reason_code" not in real      # a plant was judged only if there was a real value
    entry = {"id": result["id"], "status": result["status"], "blocks_ai": result["blocks_ai"], "code": result["code"],
             "seconds": real.get("seconds", 0), "metrics": real.get("metrics", []),
             "plant": {"class": test["plant"]["fault_class"], "caught": reason != "PLANT_MISSED"} if judged else None}
    if reason:
        entry |= {"reason_code": reason, "applicable": reason_codes.get(reason, {}).get("part_exists", True)}
    entry |= {name: real[name] for name in ("coverage", "adapter", "limited") if name in real}
    numbers = [line["seq"] for line in telemetry if line["test_id"] == result["id"]]
    return entry | ({"telemetry_seq": [numbers[0], numbers[-1]]} if numbers else {})


def _events(telemetry: list[dict]) -> list[dict]:
    return [line for line in telemetry if line["kind"] == "event"]


def _without_private_words(machine: dict, catalog: dict) -> dict:
    """The filter also takes away every UUID, because cards and drives carry them. The random one that this program
    made for itself (version 4) is the only one that stays, and only as the machine's ID."""
    cleaned = Filter(metric_names(catalog)).clean(machine)
    try:
        own = uuid.UUID(machine["id"]).version == 4
    except ValueError:
        own = False
    return cleaned | {"id": machine["id"]} if own else cleaned


def build(folder: Path, catalog_bytes: bytes, machine: dict, level: str, front_end: str = "cli",
          loop_hz: float | None = None, strict: bool = False, before: dict | None = None,
          models: bytes | None = None, page: bool = False, abilities: dict[str, str] | None = None) -> bytes:
    """Judges a recorded run and packs everything a stranger needs to judge it again. `abilities` says what this program
    was allowed to read, see probe/capabilities.py."""
    catalog = read_catalog(catalog_bytes)
    telemetry_bytes, measurement_bytes = run_bytes(folder)
    telemetry, lines = read_lines("telemetry", telemetry_bytes), read_lines("measurement", measurement_bytes)
    verdict = judge(catalog, lines, _events(telemetry))
    files = {CATALOG: catalog_bytes, MEASUREMENTS: measurement_bytes, VERDICT: canonical(verdict)}
    if models is not None:
        files[MODELS] = models
    if before is not None:
        files[BEFORE] = canonical(pulse.check(before))
    if len(telemetry_bytes) < GZIP_FROM:
        files[TELEMETRY] = telemetry_bytes
    else:
        files[TELEMETRY_GZ] = gzip_bytes(telemetry_bytes)
    _telemetry(files)    # a bundle that nobody could replay is refused here and not at the stranger's
    given = {"machine": _without_private_words(machine, catalog), "level": level, "front_end": front_end,
             "app_version": __version__,
             "loop_hz": loop_hz_for(catalog, level) if loop_hz is None else loop_hz, "strict": strict}
    report = _report(files, catalog, lines, telemetry, verdict, given)
    if page:
        files[PAGE] = _page(report, telemetry, catalog)
        report = _report(files, catalog, lines, telemetry, verdict, given)
    check("report", report)
    files[REPORT] = canonical(report) + b"\n"
    files |= _open_format(files, report, catalog, tuple(f"{name}: {word}" for name, word in (abilities or {}).items()))
    files[MANIFEST] = _manifest(files, __version__)
    return _pack(files)


def _open_format(files: dict[str, bytes], report: dict, catalog: dict, platform: tuple[str, ...]) -> dict[str, bytes]:
    lines = measured.as_ocptv(report, catalog, platform)
    made = {OCPTV: lines, SUMMARY: verdicts.evaluate(lines), MACHINE_ID: report["machine"]["id"].encode() + b"\n"}
    told = {name: data for name, data in (files | made).items() if name not in (MANIFEST, SUMS)}
    return made | {SUMS: "".join(f"{sha256(told[name])}  {name}\n" for name in sorted(told)).encode()}


def _unpack(data: bytes, most: int | None = None) -> dict[str, bytes]:
    """Reads the zip in memory. Everything unusual is refused before its content is touched."""
    most = most or MAX_BYTES
    if len(data) > most:
        raise _too_large(most)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            names = [entry.filename for entry in entries]
            strange = [name for name in names if name not in (*ORDER, TELEMETRY_GZ)]
            if strange:
                raise BundleError(f"unknown file name in the bundle: {strange[0][:80]!r}")
            if len(set(names)) != len(names):
                raise BundleError("the same file name twice in the bundle")
            wanted = set(_order(names, __version__))
            if set(names) != wanted:
                raise BundleError(f"missing or doubled in the bundle: {', '.join(sorted(wanted ^ set(names)))}")
            if any(entry.compress_type != zipfile.ZIP_STORED for entry in entries):
                raise BundleError("compressed content, but a bundle is never compressed")
            if sum(entry.file_size for entry in entries) > most:
                raise _too_large(most)
            return {entry.filename: archive.read(entry) for entry in entries}
    except BundleError:
        raise
    except _ZIP_ERRORS as error:
        raise BundleError(f"damaged zip: {str(error)[:200]}") from None


def _check_hashes(data: bytes, files: dict[str, bytes]) -> None:
    """Every hash first. Then the zip itself, so that not one byte is left that nobody looked at."""
    manifest = read_json(files[MANIFEST])
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        raise BundleError("the manifest has no list of files")
    for name in files.keys() - {MANIFEST}:
        if manifest["files"].get(name) != sha256(files[name]):
            raise BundleError(f"SHA-256 of {name} doesn't match the manifest")
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise BundleError("unknown schema version")
    if files[MANIFEST] != _manifest(files, manifest.get("app_version")):
        raise BundleError("the manifest isn't in its canonical form")
    if _pack(files, manifest.get("app_version")) != data:
        raise BundleError("the zip holds bytes that don't belong to its files")


def _whose(data: bytes) -> str:
    """The random ID of the machine that made it. Reports from before version 2.0.0 have none."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if archive.getinfo(MACHINE_ID).file_size < 200:
                return archive.read(MACHINE_ID).decode().strip()
    except (KeyError, UnicodeDecodeError, *_ZIP_ERRORS):
        pass
    return ""


def opened(path: Path, own_id: Callable[[], str]) -> Replay:
    """A report that somebody has chosen. One from a stranger may be a trap that fills the memory, so it gets less room
    than an own run. `own_id` is only asked about a large one."""
    if path.stat().st_size > MAX_BYTES:
        raise _too_large(MAX_BYTES)
    data = path.read_bytes()
    try:
        return replay(data, STRANGE_BYTES)
    except BundleError as error:
        if str(error) != str(_too_large(STRANGE_BYTES)) or not (maker := _whose(data)) or maker != own_id():
            raise
    return replay(data)


def replay(data: bytes, most: int | None = None) -> Replay:
    """Checks every hash, judges the measurements again with the bundle's own catalog, and compares."""
    files = _unpack(data, most)
    try:
        _check_hashes(data, files)
        catalog = read_catalog(files[CATALOG])
        lines, telemetry = read_lines("measurement", files[MEASUREMENTS]), read_lines("telemetry",
                                                                                            _telemetry(files, most))
        if len({line["run_id"] for line in [*lines, *telemetry]}) != 1:
            raise BundleError("the lines belong to more than one run")
        report, stored = read_json(files[REPORT]), read_json(files[VERDICT])
        check("report", report)
        verdict = judge(catalog, lines, _events(telemetry))
        strict = report["run"]["exit_code"] == exit_code(verdict, lines, _events(telemetry), strict=True)
        given = {**report["run"], "machine": report["machine"], "loop_hz": report["telemetry"]["loop_hz"],
                 "strict": strict}
        rebuilt = _report(files, catalog, lines, telemetry, verdict, given)
        if read_json(files[MANIFEST])["app_version"] != report["run"]["app_version"]:
            raise BundleError("manifest and report name different versions")
        if PAGE in files and not html.is_safe(files[PAGE]):
            raise BundleError("report.html would load or start something. Don't open it")
        # Another version may draw another page. Then its hash has to do, and the check above.
        redrawn = PAGE in files and report["run"]["app_version"] == __version__
        page = _page(report, telemetry, catalog) if redrawn else None
        opened = {}
        if set(OPEN) & set(files):
            if missing := set(OPEN) - set(files):
                raise BundleError(f"missing in the bundle: {', '.join(sorted(missing))}")
            # A later version may word its lines otherwise. The verdict in them is worked out again in any case.
            opened = (_open_format(files, report, catalog, tuple(platform_of(files[OCPTV])))
                      if report["run"]["app_version"] == __version__ else {SUMMARY: verdicts.evaluate(files[OCPTV])})
    except BundleError:
        raise
    except (SchemaError, CatalogError, ValueError) as error:
        raise BundleError(str(error)[:500]) from None
    judged = canonical(verdict)
    difference = None
    if judged != files[VERDICT]:
        difference = first_difference(stored, verdict, VERDICT) or f"{VERDICT}: not in canonical form"
    difference = difference or first_difference(report, rebuilt, REPORT)
    if page is not None and page != files[PAGE]:
        difference = difference or f"{PAGE}: this report draws another page"
    for name, made in opened.items():
        if files[name] != made:
            difference = difference or f"{name}: the replay gives another"
    return Replay(difference, verdict, report, sha256(judged), files[CATALOG], telemetry, files.get(PAGE))


def scrub(told: str) -> str:
    """Only the sizes are taken over and never a name, so that none slips through, whatever is in it."""
    return _NAMED.sub(lambda found: found[1] + ", ".join(f"a program {size} GB" for size in _SIZE.findall(found[2])),
                      told)


def without_program_names(data: bytes) -> bytes:
    """The same bundle for somebody else: "a program" stands in place of each name, because which programs run on a
    computer is nobody's business. Every value, verdict and reading stays. The copy is replayed like any other."""
    opened = replay(data)
    if opened.difference is not None:
        raise BundleError(f"this bundle doesn't replay: {opened.difference}")
    files = _unpack(data)
    lines = read_lines("measurement", files[MEASUREMENTS])
    named = [line for line in lines if scrub(line.get("coverage") or "") != (line.get("coverage") or "")]
    if not named:
        return data
    for line in named:
        line["coverage"] = scrub(line["coverage"])
    files[MEASUREMENTS] = b"".join(canonical(line) + b"\n" for line in lines)
    catalog, events = read_catalog(opened.catalog), _events(opened.telemetry)
    version = opened.report["run"]["app_version"]
    verdict = judge(catalog, lines, events)
    files[VERDICT] = canonical(verdict)
    given = {**opened.report["run"], "machine": opened.report["machine"],
             "loop_hz": opened.report["telemetry"]["loop_hz"],
             "strict": opened.report["run"]["exit_code"] == exit_code(verdict, lines, events, strict=True)}
    report = _report(files, catalog, lines, opened.telemetry, verdict, given)
    if PAGE in files:
        files[PAGE] = _page(report, opened.telemetry, catalog)
        report = _report(files, catalog, lines, opened.telemetry, verdict, given)
    check("report", report)
    files[REPORT] = canonical(report) + b"\n"
    if OCPTV in files:
        files |= _open_format(files, report, catalog, tuple(platform_of(files[OCPTV])))
    files[MANIFEST] = _manifest(files, version)
    copy = _pack(files, version)
    if difference := replay(copy).difference:
        raise BundleError(f"the copy doesn't replay: {difference}")
    return copy


def first_difference(stored: object, again: object, where: str) -> str | None:
    """Where two documents part, in words: the path, the value in the bundle, and the value of the replay."""
    if isinstance(stored, dict) and isinstance(again, dict):
        for key in sorted(stored.keys() | again.keys()):
            if key not in stored or key not in again:
                return f"{where}.{key}: only in the {'bundle' if key in stored else 'replay'}"
            found = first_difference(stored[key], again[key], f"{where}.{key}")
            if found:
                return found
        return None
    if isinstance(stored, list) and isinstance(again, list):
        for number, (left, right) in enumerate(zip(stored, again, strict=False)):
            found = first_difference(left, right, f"{where}[{number}]")
            if found:
                return found
        return None if len(stored) == len(again) else f"{where}: {len(stored)} entries, the replay has {len(again)}"
    if type(stored) is type(again) and stored == again:
        return None
    return f"{where}: the bundle says {stored!r:.80}, the replay says {again!r:.80}"
