"""Step 23: the page for people, and the commands."""

import json
import re
import sys
from html.parser import HTMLParser

import pytest

from karoptimus.engine import bundle
from karoptimus.registry.help import installed_help
from karoptimus.registry.load import installed, installed_bytes
from karoptimus.registry.models import installed_models_bytes
from karoptimus.report import html
from tests.test_bundle import repack, unpack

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
    return sys.modules["karoptimus.cli.main"]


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
        assert test["id"] in words and test["name"] in words
    assert sum(tag == "svg" for tag, _ in page.elements) >= 2
    for entry in full[0]["files"]:
        if entry["path"] != "report.html":
            assert entry["sha256"] in words


def test_a_note_comes_with_its_help(full):
    words = " ".join(Page(draw(full)).words)
    for test in full[0]["tests"]:
        if test["status"] in ("FAIL", "NOTE"):
            assert installed_help()[test["code"]]["next"][0] in words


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
    assert names == ["tests_catalog.yaml", "models_catalog.yaml", "measurements.jsonl", "verdict.json"]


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
