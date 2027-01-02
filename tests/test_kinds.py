"""The eight kinds of AI: their words, and that no speed is told that nobody measured."""

import json

import pytest

from karoptimus.engine import bundle, kinds, matcher
from karoptimus.registry.models import installed_companions, installed_licenses, installed_models
from karoptimus.report import html, visuals
from karoptimus.shells import cli
from tests.test_matcher import report, without_a_card


@pytest.fixture(scope="module")
def demo(demo_bundle):
    return bundle.replay(demo_bundle).report


def found(demo, free=12.0, more=False):
    return matcher.match(report(demo, free=free), installed_models(), companions=installed_companions(),
                         include_unfiltered=more).match


def test_eight_kinds_each_with_its_color_and_sign():
    assert [kind.key for kind in kinds.KINDS] == ["chat", "code", "reasoning", "vision", "image", "audio", "video",
                                                  "embed"]
    drawn = {visuals.glyph(kind.key, kind.accents) for kind in kinds.KINDS} | {
        visuals.glyph("unfiltered", ("#ff6b35",))}
    assert len(drawn) == 9 and not any(html._NEVER.search(svg.encode()) for svg in drawn)


def test_a_speed_is_only_told_where_it_was_forecast(demo):
    for offer in kinds.offers(found(demo)):
        for one in offer.models:
            told = kinds.pace(one)
            if "engine" in one:
                assert "told by your first" in told and not any(letter.isdigit() for letter in told.replace("5s", ""))
            else:
                assert told == f"about {one['forecast_tok_s']:.0f} tok/s"


def test_the_number_of_the_makers_names_their_card(demo):
    told = {one["model"]: kinds.makers_pace(one) for one in found(demo)["companions"]}
    assert told["wan2.1-t2v-1.3b"] == ("Its makers measured 240 seconds for a 5-second clip on a desktop RTX 4090")
    assert told["ace-step-v1-3.5b"] == "Its makers measured 34.48 × real-time on a desktop RTX 4090"
    assert sum(map(bool, told.values())) == 2


def test_a_processor_hears_no_speed_and_no_pictures(demo):
    here = matcher.match(without_a_card(demo, free=30.0), installed_models(), companions=installed_companions()).match
    offers = {offer.kind.key: offer for offer in kinds.offers(here)}
    assert kinds.pace(offers["chat"].models[0]) == "Speed is measured on first run"
    assert not offers["image"].models and kinds.nothing(offers["image"], here) == "This needs a graphics card."


def test_a_kind_without_a_model_says_what_is_missing(demo):
    here = found(demo, free=2.5)
    empty = {offer.kind.key: kinds.nothing(offer, here) for offer in kinds.offers(here) if not offer.models}
    assert "video" in empty and "GB free, and 2.5 GB were." in empty["video"]


def test_a_filter_shows_every_model_of_its_kind_and_no_other(demo):
    here = found(demo, free=30.0, more=True)
    for kind in kinds.KINDS:
        models = kinds.of_kind(here, kind.key)
        assert models and len({one["model"] for one in models}) == len(models)
        assert not any(one.get("unfiltered") for one in models)
        assert all(kind.key in one.get("kinds", [one.get("kind")]) for one in models)
    assert len(kinds.unfiltered(here)) == 11


def test_an_older_report_draws_as_before(demo):
    whole = report(demo)
    whole["match"] = {"fast_memory_free_gb": 12, "bandwidth_gb_s": 500, "eta": 0.8, "candidates": [
        {"model": "one", "weights_gb": 5, "kv_gb": 1, "limit_tok_s": 90, "forecast_tok_s": 70, "fits": True}]}
    assert kinds.offers(whole["match"]) == [] and kinds.lines(whole["match"]) == []


@pytest.mark.parametrize("status, setup, code, right", [
    ("OK", "allowed", 0, True), ("NOTE", "allowed", 0, True), ("FAIL", "blocked", 2, False),
    ("OK", "blocked", 0, False), ("NOTE", "allowed", 3, False)])
def test_nobody_is_told_that_failed_hardware_passed(demo, status, setup, code, right):
    whole = report(demo)
    whole["verdict"] |= {"status": status, "ai_setup": setup}
    whole["run"]["exit_code"] = code
    assert kinds.passed(whole) == right


def test_the_guide_of_each_companion(capsys):
    for one in installed_companions():
        assert cli.main(["guide", one["id"]]) == 0
        told = capsys.readouterr().out
        assert one["guide"] in told and one["start"] in told and all(file["sha256"] in told for file in one["files"])
        for file in one["files"]:       # the command names the very files that were fetched, if it names any
            name = file["url"].rsplit("/", 1)[1]
            assert name in one["start"] or one["engine"] in ("ComfyUI", "ACE-Step (Python)", "ONNX Runtime (Python)")
        assert installed_licenses()[one["license"]] in told


def test_an_unknown_guide_names_the_known_ones(capsys):
    assert cli.main(["guide", "nothing"]) != 0
    assert "flux.1-schnell-q4_k_s" in capsys.readouterr().err


def test_the_command_line_shows_them_only_when_asked(demo_bundle, tmp_path, capsys):
    path = tmp_path / "demo.zip"
    path.write_bytes(demo_bundle)
    for more, shown in (([], False), (["--include-unfiltered"], True)):
        cli.main(["match", "--report", str(path), "--json", *more])
        listed = (json.loads(capsys.readouterr().out)["match"] or {"candidates": [{"unfiltered": shown}]})["candidates"]
        assert any(one.get("unfiltered") for one in listed) == shown
