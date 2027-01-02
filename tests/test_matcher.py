"""Step 19: the header of a model file, the list of models, and the choice."""

import copy
import json
import struct

import pytest
from tiny_gguf import FACTS, TENSORS, gguf

from karoptimus.engine import bundle, matcher, roofline, spill
from karoptimus.engine.gguf_meta import Shape, WrongModel, read_header
from karoptimus.registry.load import CatalogError
from karoptimus.registry.models import (
    FLOORS,
    NEWER,
    installed_companions,
    installed_models,
    installed_models_bytes,
    read_companions,
    read_models,
    shape,
)
from karoptimus.runtime.assets import file_name
from karoptimus.schemas.load import check, schema
from karoptimus.shells import cli


def header(tmp_path, *arguments, **named):
    (tmp_path / "model.gguf").write_bytes(gguf(*arguments, **named))
    return read_header(tmp_path / "model.gguf")


# ---- The header ----

@pytest.mark.parametrize("version", [2, 3])
def test_the_shape_of_a_small_model(tmp_path, version):
    found = header(tmp_path, version=version)
    assert (found.version, found.architecture, found.layers, found.kv_heads, found.head_width) == (
        version, "llama", 2, 2.0, 16)
    assert found.bytes_per_token == 6400 + 6400 + 3200                      # not the table of words
    assert found.shape.kv_gb(100) == pytest.approx(2 * 2 * 100 * 2 * 16 * 2 / 1e9)
    assert found.cache_bytes(100) == 2 * 2 * 100 * 2 * 16 * 2


def test_a_model_may_name_the_width_of_its_heads(tmp_path):
    assert header(tmp_path, FACTS | {"llama.attention.key_length": 48}).head_width == 48


def test_the_table_of_words_counts_if_it_is_the_last_layer_too(tmp_path):
    tensors = {name: size for name, size in TENSORS.items() if name != "output.weight"}
    assert header(tmp_path, FACTS, tensors).bytes_per_token == 3200 + 6400 + 6400


def test_only_the_experts_that_are_asked_are_read(tmp_path):
    found = header(tmp_path, FACTS | {"llama.expert_count": 8, "llama.expert_used_count": 2},
                   TENSORS | {"blk.0.ffn_down_exps.weight": 8000})
    assert found.bytes_per_token == 16000 + 2000
    assert (found.shape.experts, found.shape.experts_used) == (8, 2)


def test_heads_for_each_layer_and_none_at_all(tmp_path):
    assert header(tmp_path, FACTS | {"llama.attention.head_count_kv": [2, 1]}).kv_heads == 1.5
    without = {name: value for name, value in FACTS.items() if "kv" not in name}
    assert header(tmp_path, without).kv_heads == 4


def test_long_word_lists_are_only_counted(tmp_path):
    found = header(tmp_path, FACTS | {"tokenizer.ggml.tokens": ["a", "b"], "tokenizer.ggml.token_type": [1] * 2000})
    assert (found.facts["tokenizer.ggml.tokens"], found.facts["tokenizer.ggml.token_type"]) == (2, 2000)


@pytest.mark.parametrize("damage", [
    b"", b"GGML" + bytes(40), b"GGUF" + struct.pack("<I", 1) + bytes(16), b"GGUF" + struct.pack("<IQQ", 3, 2**60, 1),
    b"GGUF" + struct.pack("<IQQ", 3, 1, 2**60), b"GGUF" + struct.pack("<IQQQ", 3, 0, 1, 2**62),
    gguf(claimed_facts=7), gguf()[:60], gguf()[:-20000]])
def test_a_damaged_header_is_one_clear_error(tmp_path, damage):
    (tmp_path / "bad.gguf").write_bytes(damage)
    with pytest.raises(WrongModel):
        read_header(tmp_path / "bad.gguf")


def test_a_header_that_ends_in_a_hole_is_noticed(tmp_path):
    """Zeros where names should be: a file whose download stopped, but that has its full length already."""
    (tmp_path / "hole.gguf").write_bytes(gguf(tensors={"token_embd.weight": 3200, "": 0}))
    with pytest.raises(WrongModel, match="without a name"):
        read_header(tmp_path / "hole.gguf")


def test_every_cut_through_the_header_is_noticed(tmp_path):
    whole, path = gguf(), tmp_path / "cut.gguf"
    for size in range(0, len(whole) - sum(TENSORS.values()), 7):
        path.write_bytes(whole[:size])
        with pytest.raises(WrongModel):
            read_header(path)


@pytest.mark.parametrize("missing", ["llama.block_count", "llama.embedding_length", "llama.context_length"])
def test_a_model_that_hides_its_size_gets_no_forecast(tmp_path, missing):
    with pytest.raises(WrongModel):
        _ = header(tmp_path, {name: value for name, value in FACTS.items() if name != missing}).shape


# ---- The list ----

def test_the_list_holds_the_sizes_that_were_ordered():
    sizes = {model["parameters_b"] for model in installed_models()}
    assert {0.5, 3, 7, 8, 14, 32} <= sizes
    assert {model["list"] for model in installed_models()} == {"best", "more", "research"}
    for model in installed_models():        # first choice only without any condition, and no business use is "research"
        assert model["list"] != "best" or model["license"] in ("Apache-2.0", "MIT"), model["id"]
        assert (model["license"] == "Qwen Research License") == (model["list"] == "research"), model["id"]


def test_the_reference_model_is_the_same_in_both_places():
    from karoptimus.adapters.shared import models
    mine = next(model for model in installed_models() if model["parameters_b"] == 0.5)
    assert (mine["url"], mine["sha256"], mine["size_bytes"]) == (models.URL, models.SHA256, models.SIZE)


def test_a_mixture_of_experts_reads_little_of_a_large_file():
    mixed = [model for model in installed_models() if "experts" in model]
    assert len(mixed) == 6 and all(model["read_gb"] < model["weights_gb"] / 5 for model in mixed)
    assert {(model["experts"], model["experts_used"]) for model in mixed} == {
        (128, 8), (64, 6), (256, 8), (512, 10), (16, 1)}


@pytest.mark.parametrize("old, new", [
    ("resolve/9217f5db79a29953eb74d5343926648285ec7e67", "resolve/main"), ("https://", "http://"),
    ('"size_bytes": 491400032', '"size_bytes": 491400'), ('"read_gb": 0.391859712', '"read_gb": 9'),
    ('"list": "more"', '"list": "new"'), ('"layers": 24', '"layers": 0'), ('"rank": 20,', '"rank": 10,'),
    ('"sha256": "74a4', '"sha256": "74'), ('"experts_used": 8', '"experts_used": 800'), ('"heads": 14, ', ""),
    ('"schema_version": "1.2"', '"schema_version": "2"'), ('"kinds": ["chat"]', '"kinds": ["dance"]'),
    ('"kinds": ["chat"]', '"kinds": []'), ('"family": "qwen", ', ""), ('"rank": 10,', '"rank": 10, "rank": 10,')])
def test_a_broken_list_is_refused(old, new):
    text = installed_models_bytes().decode()
    assert old in text
    with pytest.raises(CatalogError):
        read_models(text.replace(old, new, 1).encode())


def test_a_list_from_an_older_bundle_is_still_read():
    """Until version 1.2.5 the list was YAML, and a bundle keeps the list that its match was made from."""
    import yaml
    old = yaml.safe_dump(json.loads(installed_models_bytes()), sort_keys=False).encode()
    assert not old.startswith(b"{") and read_models(old) == installed_models()


# ---- The choice ----

def report(demo, free=12.0, gb_s=505.0, status="OK", ai="allowed", exit_code=0, failed=(), told="", flash=True):
    document = copy.deepcopy(demo)
    document["verdict"] |= {"ai_setup": ai, "status": status}
    document["run"]["exit_code"] = exit_code

    def values(**found):
        return [{"name": name, "value": value, "unit": "x"} for name, value in found.items()]
    for test in document["tests"]:
        test["status"] = "FAIL" if test["id"] in failed else test["status"]
        if test["id"] == "VRAM-01":
            test |= {"metrics": values(free_gb=free, headroom_gb=1), "coverage": told or "filled"}
        if test["id"] == "VRAM-04":
            test["metrics"] = values(measured_gb_s=gb_s)
        if test["id"] == "AI-01":
            test["metrics"] = values(t0_ms=1.02, eta_w=0.8, eta_kv=0.64, flash_attn=flash)
    return document


@pytest.fixture(scope="module")
def demo(demo_bundle):
    return bundle.replay(demo_bundle).report


def names(result, *lists):
    return [found["model"] for found in result.match["candidates"] if found.get("list") in lists]


def test_the_best_and_two_more_for_the_measured_laptop(demo):
    result = matcher.match(report(demo), installed_models())
    assert result.answer == "yes"
    assert names(result, "best") == ["gemma-4-12b-it-q4_0"]
    assert names(result, "more") == ["qwen3-14b-q4_k_m", "phi-4-q4_k_m"]
    # by hand: 1.02 + 7.204 / (0.8 x 505) + 2.819 / 4 / (0.64 x 505) = 21.03 ms
    assert result.match["candidates"][0]["forecast_tok_s"] == pytest.approx(47.5, abs=0.2)
    first = result.match["candidates"][0]
    assert result.match["eta"] == pytest.approx(first["forecast_tok_s"] / first["limit_tok_s"], abs=0.001)
    best = next(one for one in result.match["candidates"] if one["model"] == "qwen3-14b-q4_k_m")
    # by hand: 9.002 GB + 1.342 GB for 8,192 tokens + 1 GB. 1.02 + 8.558 / (0.8 x 505) + 0.336 / (0.64 x 505) = 23.24 ms
    assert best["kv_gb"] == pytest.approx(1.342) and best["forecast_tok_s"] == pytest.approx(43.0, abs=0.2)


def test_the_result_fits_into_the_report(demo):
    whole = report(demo)
    for arguments in ({}, {"include_research": True}, {"own": ("mine", shape(installed_models()[0]))}):
        whole["match"] = matcher.match(whole, installed_models(), **arguments).match
        check("report", whole)
    assert set(whole["match"]) - {"calibrated"} == set(schema("report")["properties"]["match"]["required"])
    assert whole["match"]["calibrated"] is True


@pytest.mark.parametrize("more, fits", [(0.0, True), (-0.001, False)])
def test_one_gigabyte_stays_free(demo, more, fits):
    model = shape(next(model for model in installed_models() if model["id"] == "qwen3-8b-q4_k_m"))
    needed = model.weights_gb + model.kv_gb(8192) + 1.0
    have = matcher.memory(report(demo, free=needed + more))
    assert matcher.candidate("x", model, have)["fits"] == fits


@pytest.mark.parametrize("speed, able", [(11.0, False), (11.1, True)])
def test_slower_than_reading_is_not_offered(speed, able):
    assert matcher.usable({"fits": True, "forecast_tok_s": speed}) == able
    assert not matcher.usable({"fits": False, "forecast_tok_s": 100})


def test_a_packed_chat_memory_makes_room(demo):
    model = shape(next(model for model in installed_models() if model["id"] == "qwen3-14b-q4_k_m"))
    have = matcher.memory(report(demo, free=11.0))
    sizes = [matcher.candidate("x", model, have, kind) for kind in ("F16", "Q8_0", "Q4_0")]
    assert [found["fits"] for found in sizes] == [False, True, True]
    assert [found["kv_gb"] for found in sizes] == [pytest.approx(1.342), pytest.approx(0.713), pytest.approx(0.377)]
    assert sizes[0]["forecast_tok_s"] < sizes[1]["forecast_tok_s"] < sizes[2]["forecast_tok_s"]


def test_a_short_chat_is_faster_than_a_long_one(demo):
    model, have = shape(installed_models()[-1]), matcher.memory(report(demo))
    speeds = [matcher.candidate("x", model, have, context=32768, chat_tokens=tokens)["forecast_tok_s"]
              for tokens in (100, 4000, 32000)]
    assert speeds == sorted(speeds, reverse=True) and speeds[0] > speeds[2]
    without = matcher.memory(report(demo, flash=False))
    assert matcher.candidate("x", model, without, chat_tokens=4000)["forecast_tok_s"] < speeds[1]


def test_research_models_only_when_asked(demo):
    assert not any("qwen2.5-3b" in found["model"] for found in
                   matcher.match(report(demo), installed_models()).match["candidates"])
    result = matcher.match(report(demo), installed_models(), include_research=True)
    assert names(result, "research") == ["qwen2.5-3b-instruct-q4_k_m"]
    assert "qwen2.5-3b-instruct-q4_k_m" not in names(result, "best", "more")


def test_your_own_model(demo, tmp_path):
    result = matcher.match(report(demo), installed_models(), own=("model.gguf", header(tmp_path).shape))
    assert result.match["candidates"][0]["model"] == "model.gguf" and result.match["candidates"][0]["fits"]
    assert any("Yours: model.gguf" in line for line in result.lines)
    huge = Shape(90.0, 89.0, 80, 64, 8, 128, 8192)
    result = matcher.match(report(demo), installed_models(), own=("huge.gguf", huge))
    assert any("huge.gguf needs" in line and "doesn't fit" in line for line in result.lines)


def test_no_and_why(demo):
    told = "1.6 GB really filled; also on the card: server 2.3 GB, notebook 2.0 GB, a b 0.4 GB"
    result = matcher.match(report(demo, free=0.9, told=told), installed_models())
    assert result.answer == "no" and not names(result, "best", "more")
    text = "\n".join(result.lines)
    assert "No, and why: the smallest model needs 1.6 GB with its chat and 1 GB to spare, and 0.9 GB are free." in text
    assert "server 2.3 GB, notebook 2.0 GB, a b 0.4 GB" in text and "4.7 GB" in text
    assert (result.reclaimable_gb, result.programs[0]) == (4.7, {"name": "server", "gb": 2.3})


def test_no_because_it_would_be_too_slow(demo):
    result = matcher.match(report(demo, gb_s=5.0), installed_models())
    assert result.answer == "no" and "people read 11" in "\n".join(result.lines)


def without_a_card(demo, free=20.0, gb_s=56.0, ai=None):
    """A phone, or a computer without a graphics chip. `ai` holds the values of AI-01, if a model ran there."""
    document = report(demo)
    for test in document["tests"]:
        if test["id"] in ("VRAM-01", "VRAM-04", "AI-01"):
            test["metrics"] = []
        if test["id"] == "RAM-05":
            test |= {"metrics": [{"name": "free_gb", "value": free, "unit": "GB"}],
                     "coverage": "most memory: firefox 3.1 GB"}
        if test["id"] == "RAM-04":
            test["metrics"] = [{"name": "measured_gb_s", "value": gb_s, "unit": "GB/s"}]
        if test["id"] == "AI-01" and ai:
            test["metrics"] = [{"name": name, "value": value, "unit": "x"} for name, value in ai.items()]
    return document


RAN = {"t0_ms": 54.0, "eta_w": 0.70, "eta_kv": 0.56, "flash_attn": True, "tok_s": 15.0}     # as on a small phone


def test_the_main_memory_counts_without_a_card(demo):
    document = without_a_card(demo)
    have = matcher.memory(document)
    assert (have.where, have.free_gb, have.machine.eta_w, have.calibrated) == ("main memory", 20.0, 0.70, False)
    assert have.programs == (("firefox", 3.1),)
    assert "nobody knows its speed" in matcher.match(document, installed_models()).lines[0]
    for test in document["tests"]:
        if test["id"] == "RAM-04":
            test["metrics"] = []
    with pytest.raises(matcher.CannotMatch):
        matcher.memory(document, measured_only=True)        # the report itself never holds an assumed number
    assert bundle._match(document, installed_models_bytes()) is None


def a_phone(demo, free: float | None = 5.15, gb_s: float | None = 25.0) -> dict:
    """A 16 GB phone in somebody's hand. None: the check couldn't measure it, for example with Battery Saver on."""
    document = without_a_card(demo, free=free or 1.0, gb_s=gb_s or 1.0)
    document["machine"] = document["machine"] | {"os": "Android 16", "gpus": [], "ram_gb": 16.0}
    for test in document["tests"]:
        if (test["id"] == "RAM-04" and gb_s is None) or (test["id"] == "RAM-05" and free is None):
            test |= {"metrics": [], "coverage": ""}
    return document


@pytest.mark.parametrize("free, gb_s", [(5.15, 25.0), (5.15, None), (None, None)])
def test_a_phone_always_gets_its_list(demo, free, gb_s):
    """Found on a real phone in version 1.2.4: without the speed of the memory, Discover stayed locked for ever."""
    found = matcher.match(a_phone(demo, free, gb_s), installed_models())
    fits = {one["model"] for one in found.match["candidates"] if matcher.usable(one)}
    assert found.answer == "yes" and {"qwen3-1.7b-q4_k_m", "qwen2.5-0.5b-instruct-q4_k_m"} <= fits
    assert {one["forecast_tok_s"] for one in found.match["candidates"]} == {None}
    text = "\n".join(found.lines)
    assert ("25 GB/s" in text) == (gb_s is not None), "a speed that nobody measured is never told"
    assert text.startswith("About") == (free is None)
    slow = [one for one in found.match["candidates"] if spill.slow(one, None, None) or not one["fits"]]
    assert slow and not fits & {one["model"] for one in slow}


def test_a_card_whose_speed_waits_for_the_charger_gets_its_list_too(demo):
    document = report(demo)
    for test in document["tests"]:
        if test["id"] in ("VRAM-04", "RAM-05", "RAM-04"):
            test["metrics"] = []
    have = matcher.memory(document)
    assert (have.where, have.free_gb, have.tells_speed) == ("graphics card", 12.0, False)
    assert names(matcher.match(document, installed_models()), "best") == names(
        matcher.match(report(demo), installed_models()), "best")


def test_no_speed_is_told_before_a_model_ran_on_a_processor(demo):
    """Found on December 26, 2026: a phone was promised 87 tokens/s and wrote about 15."""
    document = without_a_card(demo)
    found = matcher.match(document, installed_models(), own=("mine", shape(installed_models()[0])))
    assert found.answer == "yes" and found.match["calibrated"] is False
    assert {one["forecast_tok_s"] for one in found.match["candidates"]} == {None}
    assert all(one["limit_tok_s"] > 0 for one in found.match["candidates"]) and names(found, "best")
    text = "\n".join(found.lines)
    assert "Fits in memory — speed is measured on first run" in text and "about" not in text
    check("report", report(demo) | {"match": found.match})
    # the same models as before, only without a number
    old = matcher.match(document, installed_models(), always_a_number=True)
    assert "calibrated" not in old.match and all(one["forecast_tok_s"] > 0 for one in old.match["candidates"])
    assert names(old, "best", "more") == names(found, "best", "more")


def test_after_the_first_run_the_speed_is_told(demo):
    found = matcher.match(without_a_card(demo, ai=RAN), installed_models())
    assert found.match["calibrated"] is True and "about" in "\n".join(found.lines)
    assert 0 < min(one["forecast_tok_s"] for one in found.match["candidates"]) < 15


def test_a_card_gets_its_number_on_the_first_day(demo):
    document = report(demo)
    for test in document["tests"]:
        if test["id"] == "AI-01":
            test["metrics"] = []
    found = matcher.match(document, installed_models())
    assert found.match["calibrated"] is False and found.match["candidates"][0]["forecast_tok_s"] > 30
    assert "usual values" in found.lines[0]


def test_no_without_a_number(demo):
    slow = matcher.match(without_a_card(demo, gb_s=4.0), installed_models())
    assert slow.answer == "no" and "the memory allows" in "\n".join(slow.lines)
    unsure = matcher.match(without_a_card(demo, free=2.0, gb_s=5.5), installed_models())
    assert unsure.answer == "yes" and names(unsure, "best", "more") == ["qwen2.5-0.5b-instruct-q4_k_m"]
    assert matcher.match(without_a_card(demo, free=2.0, gb_s=5.5), installed_models(),
                         chosen_by_estimate=True).answer == "no"        # as registry 5 and 6 did


@pytest.mark.parametrize("version, told", [("3", True), ("4", True), ("5", False), ("6", False),
                                           ("7", False)])
def test_older_bundles_keep_their_numbers(demo, version, told):
    """Or a replay of them would find a difference that isn't theirs."""
    document = without_a_card(demo)
    document["run"] = document["run"] | {"registry_version": version}
    found = bundle._match(document, installed_models_bytes())
    assert (found["candidates"][0]["forecast_tok_s"] is not None) == told and ("calibrated" in found) != told


@pytest.mark.parametrize("failed, overrule, exit_code, answer", [
    (["GPU-01"], False, 1, "blocked"), (["GPU-01"], True, 1, "blocked"), (["NIC-01", "GPU-01"], True, 1, "blocked"),
    (["NIC-01"], False, 1, "blocked"), (["NIC-01"], True, 1, "yes"), (["SSD-02", "NIC-02", "NIC-05", "SYS-01"], True, 1,
                                                                     "yes"),
    ([], True, 0, "blocked"), ([], True, 3, "blocked"), (["NIC-01"], True, 3, "blocked")])
def test_what_blocks_and_what_can_be_overruled(demo, failed, overrule, exit_code, answer):
    document = report(demo, ai="blocked", failed=failed, exit_code=exit_code)
    result = matcher.match(document, installed_models(), overrule=overrule)
    assert result.answer == answer and (answer == "yes" or result.match is None)


def test_without_any_blocking_nothing_needs_to_be_overruled(demo):
    assert matcher.gate(report(demo, failed=["AI-01"])) is None


def test_the_numbers_never_depend_on_the_order_of_the_list(demo):
    document = report(demo)
    assert matcher.match(document, installed_models()).match == matcher.match(document, installed_models()[::-1]).match


def test_the_command_line(demo_bundle, tmp_path, capsys):
    path = tmp_path / "demo.zip"
    path.write_bytes(demo_bundle)
    code = cli.main(["match", "--report", str(path), "--json"])
    answer = json.loads(capsys.readouterr().out)
    assert code in (0, 1, 4) and ("answer" in answer or "error" in answer)
    (tmp_path / "own.gguf").write_bytes(gguf())
    path.write_bytes(demo_bundle[:-1])
    assert cli.main(["match", "--report", str(path), "--own", str(tmp_path / "own.gguf")]) == 4


def test_shares_in_the_report_stay_inside_the_schema():
    assert roofline.forecast(roofline.Machine(5000, 0, 1.2, 1.2), roofline.Load(1)).eta == 1.0


# ---- All kinds of AI, and the models without refusals ----

def test_the_top_three_come_from_three_families(demo):
    known = {model["id"]: model for model in installed_models()}
    for free in (4, 6, 8, 10, 12, 16, 24, 48):
        result = matcher.match(report(demo, free=float(free)), installed_models())
        picked = names(result, "best", "more")
        assert picked and len({known[name]["family"] for name in picked}) == len(picked) <= 3
        assert not any(known[name].get("unfiltered") for name in picked)


def old_list():
    """The list as the first bundles hold it: no families, no kinds, no companions, and only the models of then."""
    import yaml
    document = yaml.safe_load(installed_models_bytes())
    later = NEWER | FLOORS | {"unfiltered", "origin", "eyes"}
    models = [{key: value for key, value in model.items() if key not in later}
              for model in document["models"] if not model.get("unfiltered")
              and model["architecture"] not in ("qwen35", "qwen35moe", "qwen3next", "gemma4", "llama4")]
    return json.dumps({"schema_version": "1.0", "looked_up": "2026-12-26", "models": models}).encode()


def test_an_older_list_is_judged_as_before(demo):
    """Or no older bundle would replay."""
    assert read_companions(old_list()) == []
    found = bundle._match(report(demo), old_list())
    assert "companions" not in found
    assert set(found["candidates"][0]) == {"model", "sha256", "weights_gb", "kv_gb", "limit_tok_s", "forecast_tok_s",
                                           "fits", "list"}
    picked = [one["model"] for one in found["candidates"] if one.get("list")]
    assert picked == ["qwen3-14b-q4_k_m", "phi-4-reasoning-q4_k_m", "phi-4-q4_k_m"]         # no family counted then


def test_without_refusals_only_when_asked(demo):
    usual = matcher.match(report(demo), installed_models()).match["candidates"]
    assert not any(one.get("unfiltered") for one in usual)
    asked = matcher.match(report(demo), installed_models(), include_unfiltered=True)
    free = [one for one in asked.match["candidates"] if one.get("unfiltered")]
    assert {one["family"] for one in free} == {"qwen", "llama", "gemma", "deepseek", "mistral"} and len(free) == 11
    assert not any(one.get("list") for one in free)
    assert names(asked, "best", "more") == [one["model"] for one in usual if one.get("list")]
    check("report", report(demo) | {"match": asked.match})


def test_every_kind_has_an_answer_on_the_measured_laptop(demo):
    result = matcher.match(report(demo), installed_models(), companions=installed_companions())
    kinds = matcher.first_of_each_kind(result.match)
    assert set(kinds) == {"chat", "code", "reasoning", "vision", "image", "audio", "video", "embed"}
    assert {kind: found[0]["model"] for kind, found in kinds.items()} == {
        "chat": "gemma-4-12b-it-q4_0", "code": "qwen2.5-coder-14b-instruct-q4_k_m",
        "reasoning": "phi-4-reasoning-q4_k_m", "vision": "qwen2.5-vl-7b-instruct-q4_k_m",
        "image": "z-image-turbo-q4_0", "audio": "ace-step-v1-3.5b", "video": "wan2.1-t2v-14b-q4_k_m",
        "embed": "nomic-embed-text-v1.5-q8_0"}
    for found in kinds.values():
        assert len({one.get("family", one["model"]) for one in found}) == len(found)
    check("report", report(demo) | {"match": result.match})


def test_the_eyes_of_a_model_need_room_too(demo):
    gemma = next(model for model in installed_models() if model["id"] == "gemma-3-4b-it-q4_k_m")
    without = gemma["weights_gb"] + shape(gemma).kv_gb(8192) + 1.0
    eyes = gemma["eyes"]["size_bytes"] / 1e9
    for more, fits in ((eyes + 0.001, True), (eyes - 0.001, False)):
        found = matcher.match(report(demo, free=without + more), installed_models()).match["candidates"]
        assert next(one for one in found if one["model"] == gemma["id"])["fits"] == fits


def test_a_companion_is_compared_by_memory_and_never_gets_a_forecast(demo):
    for free, fits in ((9.19, True), (9.18, False)):
        found = matcher.match(report(demo, free=free), installed_models(), companions=installed_companions()).match
        wan = next(one for one in found["companions"] if one["model"] == "wan2.1-t2v-1.3b")
        assert wan["fits"] == fits and wan["maker_speed"] == {"value": 240, "on": "desktop RTX 4090"}
        assert not any("forecast" in key for one in found["companions"] for key in one)


def test_images_and_videos_need_a_graphics_card(demo):
    found = matcher.match(without_a_card(demo, free=60.0), installed_models(), companions=installed_companions()).match
    fits = {one["model"]: (one["fits"], one.get("needs_a_card", False)) for one in found["companions"]}
    assert fits["flux.1-schnell-q4_k_s"] == fits["wan2.1-t2v-1.3b"] == (False, True)
    assert fits["whisper-large-v3-turbo-q5_0"] == (True, False)


def test_companions_name_only_files_at_an_exact_commit():
    text = installed_models_bytes().decode()
    broken = [("resolve/82cd0d7b6322bd28cd4e830fe675ddb6180ce36c", "resolve/main"),
              ('"needs_gb": 3.94', '"needs_gb": 3.0'),
              ('"kind": "image"', '"kind": "smell"'), ("ace_step_transformer/", "../"),
              ('"guide": "https://', '"guide": "http://')]
    for old, new in broken:
        assert old in text
        with pytest.raises(CatalogError):
            read_companions(text.replace(old, new, 1).encode())


def test_no_two_files_get_the_same_name_in_the_folder():
    found = [file_name(model["url"]) for model in installed_models()]
    assert len(set(found)) == len(found)


@pytest.mark.parametrize("free, all_fit", [(64.0, True), (6.0, False), (1.0, False)])
def test_no_model_leaves_the_list_because_it_is_too_large(demo, free, all_fit):
    """The window shows them under "May run slowly on your machine", so the report has to name them, with their size."""
    models = installed_models()
    offered = {model["id"] for model in models if model["list"] != "research" and not model.get("unfiltered")}
    found = matcher.match(without_a_card(demo, free=free), models).match["candidates"]
    assert {one["model"] for one in found} == offered and all(one["weights_gb"] > 0 for one in found)
    assert all(one["fits"] for one in found) == all_fit
