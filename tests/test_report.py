"""Step 23: the page for people, and the commands."""

import json
import re
import sys
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest

from karoptimus.engine import bundle, glance, matcher
from karoptimus.registry.help import installed_help, installed_reasons
from karoptimus.registry.load import installed, installed_bytes
from karoptimus.registry.models import installed_companions, installed_models, installed_models_bytes
from karoptimus.report import html, visuals
from tests.test_bundle import repack, unpack
from tests.test_matcher import report as small_report

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))
import audit_live_site  # noqa: E402

VOID = {"meta", "br"}


class Page(HTMLParser):
    """Reads a page like a browser: which elements, which attributes, and is each one closed again?"""

    def __init__(self, data):
        super().__init__(convert_charrefs=True)
        self.elements, self.open, self.words = [], [], []
        self.feed(data.decode("utf-8"))
        self.close()

    def handle_starttag(self, tag, attributes):
        self.elements.append((tag, dict(attributes)))
        if tag not in VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag, attributes):
        self.elements.append((tag, dict(attributes)))

    def handle_endtag(self, tag):
        assert self.open.pop() == tag

    def handle_data(self, data):
        self.words.append(data)


@pytest.fixture(scope="module")
def cli():
    return sys.modules["karoptimus.shells.cli"]


@pytest.fixture(scope="module")
def made(tmp_path_factory, cli):
    out = tmp_path_factory.mktemp("page") / "demo.zip"
    assert cli.main(["demo", "--html", "--out", str(out)]) == 0
    return out.read_bytes()


@pytest.fixture(scope="module")
def full(made):
    """The demo report with everything a page can show."""
    opened = bundle.replay(made)
    report = dict(opened.report)
    report["match"] = bundle._match(report, installed_models_bytes()) or {
        "fast_memory_free_gb": 12.3, "bandwidth_gb_s": 505.0, "eta": 0.7, "candidates": [
            {"model": name, "weights_gb": gb, "kv_gb": 1.0, "limit_tok_s": 505 / gb, "forecast_tok_s": 380 / gb,
             "fits": gb < 11, "list": kind} for name, gb, kind in (("a", 9.0, "best"), ("b", 4.0, "more"),
                                                                    ("c", 20.0, "more"))]}
    report["pulse_diff"] = [{"what": "tok_s", "best_day": 500.0, "now": 400.0, "z": -4.0},
                            {"what": "gpu", "best_day": None, "now": "595", "z": None}]
    return report, opened.telemetry


def draw(full, **change):
    report, telemetry = full
    return html.render(report | change, telemetry, installed(), installed_help())


def test_the_page_has_all_its_parts(full):
    page = Page(draw(full))
    words = " ".join(" ".join(page.words).split())
    assert page.open == [] and full[0]["verdict"]["line"] in words and "4 of 4 caught" in words
    for heading in ("Detector proof", "Against the best day", "Which AI fits", "All 71 tests in 13 parts", "Telemetry",
                    "SHA-256 of what"):
        assert heading in words
    for test in installed()["tests"]:
        assert test["id"] in words and test["human_name"] in words and test["plain_what"] in words
    assert sum(tag == "svg" for tag, _ in page.elements) >= 2
    for entry in full[0]["files"]:
        if entry["path"] != "report.html":
            assert entry["sha256"] in words


def test_a_note_comes_with_its_help(full):
    words = " ".join(Page(draw(full)).words)
    for test in full[0]["tests"]:
        if test["status"] in ("FAIL", "NOTE"):
            assert installed_help()[test["code"]]["next"][0] in words


def plain(page: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", page)).split())


def test_the_top_has_nothing_to_read_and_the_proof_is_one_tap_away(full):
    page = draw(full).decode()
    top, proof = page.split("<h2>Engineering proof</h2>")
    top = top[top.index("<header>"):]
    assert "<table" not in top and [top.index(part) for part in (
        "<header>", 'class="rings', "<h2>At a glance</h2>", "<h2>System Map</h2>")] == sorted(
        top.index(part) for part in ("<header>", 'class="rings', "<h2>At a glance</h2>", "<h2>System Map</h2>"))
    seen = re.sub(r"<details.*?</details>|<svg.*?</svg>", " ", top, flags=re.DOTALL)
    assert max(len(line.split()) for line in re.findall(r"<p[^>]*>(.*?)</p>", seen, re.DOTALL)) < 45
    for name in ("Detector proof", "Telemetry", "All 71 tests in 13 parts", "SHA-256 of what this page was made from"):
        assert f"<summary><b>{name}</b>" in proof
    assert not re.search(r"<details open><summary><b>(Detector|Telemetry|All 71)", proof)


def test_each_finding_is_one_line_with_what_to_do_and_the_worst_comes_first(full):
    tests = [test | {"status": {0: "NOTE", 1: "FAIL"}.get(place, "OK")} for place, test in enumerate(full[0]["tests"])]
    page = draw(full, tests=tests).decode()
    lines = re.findall(r"<details>.*?</details>", page.split("</header>")[0], re.DOTALL)
    assert len(lines) == 2 and "Needs attention" in lines[0] and "Worth knowing" in lines[1]
    names = {test["id"]: test for test in installed()["tests"]}
    for line, done in zip(lines, (tests[1], tests[0]), strict=True):
        steps = installed_help()[names[done["id"]]["help_code"]]["next"]
        assert names[done["id"]]["human_name"] in plain(line) and all(" ".join(step.split()) in plain(line)
                                                                      for step in steps)
    assert "<details>" not in draw(full, tests=[test | {"status": "OK"} for test in tests]).decode(
        ).split("</header>")[0]


def test_the_cards_are_those_of_the_window(full):
    page = draw(full).decode()
    cards = glance.of_report(*full)
    assert cards and page.count('class="card glance"') == len(cards)
    for one in cards:
        assert visuals.bar(one, visuals.PAGE) in page and one.verdict_pill in plain(page)
        assert f"{one.actual_text}" in plain(page) and one.expected_text in plain(page)


@pytest.mark.parametrize("system, chip, pictures, sound", [
    ("Ubuntu 26.04 LTS, Linux 7.0", "Intel(R) Core(TM) i9", True, True), ("Windows 11", "AMD Ryzen 9", True, True),
    ("macOS 15.6", "Apple M3", True, False), ("Android 16", "Tensor G4", False, False),
    ("Debian 13, Linux 6.12", "Cortex-A76", False, False)])
def test_get_is_only_promised_where_the_app_can_keep_it(full, demo_bundle, system, chip, pictures, sound):
    found = matcher.match(small_report(bundle.replay(demo_bundle).report, free=12.0), installed_models(),
                          companions=installed_companions()).match
    page = draw(full, match=found, machine=full[0]["machine"] | {"os": system, "cpu": chip}).decode()
    told = plain(page[page.index("<h2>Ready for this machine</h2>"):page.index("<h2>System Map</h2>")])
    assert told.count("Get in KarOptimus app") == page.count('class="card fit"') >= 3
    assert ("Best for pictures" in told, "Best for turning speech" in told) == (pictures, sound)
    assert "ComfyUI" not in told and "Python" not in told


def test_without_a_speed_there_is_a_table_and_no_chart(full):
    found = full[0]["match"]
    silent = found | {"calibrated": False, "candidates": [one | {"forecast_tok_s": None} for one in
                                                          found["candidates"]]}
    drawn, before = Page(draw(full, match=silent)), Page(draw(full))
    words = " ".join(" ".join(drawn.words).split())
    assert "Which AI fits" in words and "Fits in memory — speed is measured on first run" in words
    assert "Forecast, tokens/s" not in words
    assert sum(tag == "svg" for tag, _ in drawn.elements) == sum(tag == "svg" for tag, _ in before.elements) - 1


def test_a_full_drive_comes_with_its_help_too(full):
    tests = [test | ({"status": "NOT_CHECKED", "reason_code": "LOW_STORAGE", "metrics": []} if test["id"] == "SSD-03"
                     else {}) for test in full[0]["tests"]]
    data = html.render(full[0] | {"tests": tests}, full[1], installed(), installed_help() | installed_reasons())
    words = " ".join(" ".join(Page(data).words).split())
    assert "too little free storage for a fair or safe run" in words and "Delete or move large files" in words


def test_the_page_loads_nothing(full):
    data = draw(full)
    page = Page(data)
    assert not re.search(rb"https?:|//|url\(|@import", data)
    assert not {"script", "link", "img", "iframe", "a", "form", "object"} & {tag for tag, _ in page.elements}
    assert not any(name.startswith("on") or name in ("src", "href") for _, more in page.elements for name in more)
    rule = next(more["content"] for tag, more in page.elements if more.get("http-equiv") == "Content-Security-Policy")
    assert rule == ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src 'none'; "
                    "script-src 'none';")
    assert data.index(b"Content-Security-Policy") < data.index(b"<style>")


def test_no_text_of_a_run_becomes_part_of_the_page(full):
    machine = full[0]["machine"] | {"cpu": '<script>alert(1)</script>" onload="x', "os": "http://192.0.2.1/x"}
    data = draw(full, machine=machine)
    assert b"<script" not in data and b"http://" not in data and html.is_safe(data)
    assert "<script>alert(1)</script>" in "".join(Page(data).words)


@pytest.mark.parametrize("change", [
    (b"</main>", b"<script>1</script></main>"), (b"</main>", b'<img src="data:x"></main>'),
    (b"</main>", b'<p onclick="x">x</p></main>'), (b"</main>", b"<p>http://192.0.2.1</p></main>"),
    (b"default-src 'none'", b"default-src *    "), (b"</style>", b"a{background:url(x)}</style>")])
def test_a_page_with_more_in_it_is_not_safe(full, change):
    data = draw(full)
    assert html.is_safe(data) and change[0] in data and not html.is_safe(data.replace(*change, 1))


def test_no_two_words_run_together(full):
    """Whoever hears the page, searches it or copies it gets the text without the boxes around it."""
    tests = [test | {"status": status} for test, status in zip(full[0]["tests"], ["FAIL", "NOTE"] * 40, strict=False)]
    page = audit_live_site.Page(draw(full, tests=tests).decode("utf-8"))
    assert not page.mashed and "Processor" in page.text
    assert audit_live_site.Page("<dt>Memory</dt><dd>32 GB</dd>").mashed == ["Memory|32 GB"]


def test_the_same_report_always_gives_the_same_page(full):
    assert draw(full) == draw(full)


def test_the_bundle_carries_the_page_and_replays(made):
    opened = bundle.replay(made)
    assert opened.difference is None and opened.page == unpack(made)["report.html"]
    entry = next(entry for entry in opened.report["files"] if entry["path"] == "report.html")
    assert entry["sha256"] == bundle.sha256(opened.page)


def test_one_byte_of_the_page_is_enough(made, tmp_path, cli, capsys):
    at = made.index(b"Detector proof")
    (tmp_path / "bad.zip").write_bytes(made[:at] + b"d" + made[at + 1:])
    assert cli.main(["replay", str(tmp_path / "bad.zip")]) == 4
    assert "damaged" in capsys.readouterr().err


def forged(made, change):
    """Somebody changes the page and mends every hash."""
    files = unpack(made)
    files["report.html"] = files["report.html"].replace(*change, 1)
    report = json.loads(files["report.json"])
    for entry in report["files"]:
        if entry["path"] == "report.html":
            entry["sha256"] = bundle.sha256(files["report.html"])
    files["report.json"] = (json.dumps(report, indent=1, ensure_ascii=False) + "\n").encode()
    return repack(files)


def test_a_page_with_other_words_is_different_even_with_mended_hashes(made):
    assert "report.html" in bundle.replay(forged(made, (b"4 of 4 caught", b"5 of 5 caught"))).difference


def test_a_page_that_starts_something_is_refused(made):
    with pytest.raises(bundle.BundleError, match="Don't open it"):
        bundle.replay(forged(made, (b"</main>", b"<script>1</script></main>")))


def test_the_match_is_made_again_by_the_replay(made, tmp_path):
    files = unpack(made)
    telemetry, lines = files.get("telemetry.jsonl"), files["measurements.jsonl"]
    (tmp_path / "telemetry.jsonl").write_bytes(telemetry)
    (tmp_path / "measurements.jsonl").write_bytes(lines)
    machine = json.loads(files["report.json"])["machine"]
    data = bundle.build(tmp_path, installed_bytes(), machine, "L3_SOAK", models=installed_models_bytes())
    assert bundle.replay(data).difference is None and "match" in bundle.replay(data).report
    names = [entry["path"] for entry in bundle.replay(data).report["files"]]
    assert names == ["measurements.jsonl", "models_catalog.yaml", "tests_catalog.yaml", "verdict.json"]


# ---- The commands ----

def test_the_page_can_be_written_out_of_any_bundle(demo_bundle, made, tmp_path, cli, capsys):
    for name, data, inside in (("old.zip", demo_bundle, False), ("new.zip", made, True)):
        (tmp_path / name).write_bytes(data)
        out = tmp_path / f"{name}.html"
        assert cli.main(["report", str(tmp_path / name), "--out", str(out), "--json"]) == 0
        told = json.loads(capsys.readouterr().out)
        assert html.is_safe(out.read_bytes()) and told["from_bundle"] is inside
        assert told["sha256"] == bundle.sha256(out.read_bytes())
        assert cli.main(["report", str(tmp_path / name), "--out", str(out)]) == 4       # never over another file
        assert cli.main(["report", str(tmp_path / name), "--out", str(out), "--force", "--strict"]) == 1
        capsys.readouterr()


def test_the_helper_is_only_named_and_never_started(cli, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KAROPTIMUS_STATE", str(tmp_path))
    assert cli.main(["sysprobe", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "PRIVILEGE", "facts": None}
    assert cli.main(["sysprobe"]) == 0 and "sudo karoptimus-sysprobe" in capsys.readouterr().out
    facts = {"memory": [{"channel": "A", "type": "DDR5", "mt_s": 5600, "bits": 64}], "processor_w": 31.0}
    (tmp_path / "sysprobe.json").write_text(json.dumps(facts), encoding="utf-8")
    assert cli.main(["sysprobe"]) == 0 and "DDR5, 5600 MT/s" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["run", "verify-detector", "match", "setup", "karo", "pulse", "report", "replay",
                                  "list", "demo", "sysprobe"])
def test_every_command_answers_in_json_and_a_wrong_word_is_4(cli, name, capsys):
    with pytest.raises(SystemExit) as ended:
        cli.main([name, "--help"])
    assert ended.value.code == 0 and "--json" in capsys.readouterr().out
    with pytest.raises(SystemExit) as ended:
        cli.main([name, "--no-such-word"])
    assert ended.value.code == 4
    capsys.readouterr()


@pytest.mark.parametrize("words", [["match", "--report"], ["setup", "--report"], ["karo", "--report"], ["report"],
                                   ["replay"]])
def test_a_damaged_bundle_is_4_everywhere(cli, words, made, tmp_path, capsys):
    (tmp_path / "bad.zip").write_bytes(made[:-50])
    assert cli.main([words[0], "--json", *words[1:], str(tmp_path / "bad.zip")]) == 4
    assert "error" in json.loads(capsys.readouterr().out)
