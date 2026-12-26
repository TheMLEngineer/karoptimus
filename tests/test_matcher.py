"""Step 19: the header of a model file, the list of models, and the choice."""

import copy
import json
import struct

import pytest
from tiny_gguf import FACTS, TENSORS, gguf

from karoptimus.cli import main as cli
from karoptimus.engine import bundle, matcher, roofline
from karoptimus.engine.gguf_meta import Shape, WrongModel, read_header
from karoptimus.registry.load import CatalogError
from karoptimus.registry.models import installed_models, installed_models_bytes, read_models, shape
from karoptimus.schemas.load import check, schema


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
    for model in installed_models():
        assert (model["license"] == "Apache-2.0") == (model["list"] != "research"), model["id"]


def test_the_reference_model_is_the_same_in_both_places():
    from karoptimus.adapters.shared import models
    mine = next(model for model in installed_models() if model["parameters_b"] == 0.5)
    assert (mine["url"], mine["sha256"], mine["size_bytes"]) == (models.URL, models.SHA256, models.SIZE)


def test_a_mixture_of_experts_reads_little_of_a_large_file():
    mixed = next(model for model in installed_models() if "experts" in model)
    assert mixed["weights_gb"] > 18 and mixed["read_gb"] < 2 and shape(mixed).experts_used == 8


@pytest.mark.parametrize("old, new", [
    ("resolve/9217f5db79a29953eb74d5343926648285ec7e67", "resolve/main"), ("https://", "http://"),
    ("size_bytes: 491400032", "size_bytes: 491400"), ("read_gb: 0.391859712", "read_gb: 9"),
    ("list: more", "list: new"),
    ("layers: 24", "layers: 0"), ("  rank: 2\n", "  rank: 1\n"), ("sha256: 74a4", "sha256: 74"),
    ("experts_used: 8", "experts_used: 800"), ("  heads: 14\n", ""), ('schema_version: "1.0"', 'schema_version: "2"')])
def test_a_broken_list_is_refused(old, new):
    text = installed_models_bytes().decode()
    assert old in text
    with pytest.raises(CatalogError):
        read_models(text.replace(old, new, 1).encode())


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
    assert names(result, "best") == ["qwen3-14b-q4_k_m"]
    assert names(result, "more") == ["qwen3-8b-q4_k_m", "qwen2.5-7b-instruct-q4_k_m"]
    best = result.match["candidates"][0]
    # by hand: 9.002 GB + 1.342 GB for 8,192 tokens + 1 GB. 1.02 + 8.558 / (0.8 x 505) + 0.336 / (0.64 x 505) = 23.24 ms
    assert best["kv_gb"] == pytest.approx(1.342) and best["forecast_tok_s"] == pytest.approx(43.0, abs=0.2)
    assert result.match["eta"] == pytest.approx(best["forecast_tok_s"] / best["limit_tok_s"], abs=0.001)


def test_the_result_fits_into_the_report(demo):
    whole = report(demo)
    for arguments in ({}, {"include_research": True}, {"own": ("mine", shape(installed_models()[0]))}):
        whole["match"] = matcher.match(whole, installed_models(), **arguments).match
        check("report", whole)
    assert set(whole["match"]) == set(schema("report")["properties"]["match"]["required"])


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


def test_the_main_memory_counts_without_a_card(demo):
    document = report(demo)
    for test in document["tests"]:
        if test["id"] in ("VRAM-01", "VRAM-04", "AI-01"):
            test["metrics"] = []
        if test["id"] == "RAM-05":
            test |= {"metrics": [{"name": "free_gb", "value": 20.0}], "coverage": "most memory: firefox 3.1 GB"}
        if test["id"] == "RAM-04":
            test["metrics"] = [{"name": "measured_gb_s", "value": 56.0}]
    have = matcher.memory(document)
    assert (have.where, have.free_gb, have.machine.eta_w, have.calibrated) == ("main memory", 20.0, 0.70, False)
    assert have.programs == (("firefox", 3.1),)
    assert "usual values" in matcher.match(document, installed_models()).lines[0]
    for test in document["tests"]:
        if test["id"] == "RAM-04":
            test["metrics"] = []
    with pytest.raises(matcher.CannotMatch):
        matcher.memory(document)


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
