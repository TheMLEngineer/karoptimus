"""Step 20: the four gates and the steps down, with models that are made up."""

import pytest

from karoptimus.engine import roofline, setup
from karoptimus.engine.setup import Choice, DoesNotFit, Said, makes_sense, order, set_up
from karoptimus.registry.models import installed_models

MACHINE = roofline.Machine(500, 0, 1.0, 1.0)        # reads 5 GB in 10 ms: 100 tokens per second
GOOD = Said((1, 2, 3), '{"sum": 42}')


class Trial:
    closed = 0
    thinks = False

    def __init__(self, layers=(25, 25), said=(GOOD, GOOD, GOOD), tok_s=100.0, read_gb=5.0):
        self.layers, self.said, self.tok_s, self.read_gb, self.flash_attn = layers, iter(said), tok_s, read_gb, True

    def placement(self):
        return *self.layers, "a card"

    def say(self, _):
        return next(self.said)

    def speed(self):
        return self.tok_s, roofline.Load(self.read_gb)

    def close(self):
        Trial.closed += 1


def run(*trials):
    Trial.closed = 0

    def load(trial):
        if trial is None:
            raise DoesNotFit("6 GB needed, 2 GB free")
        return trial
    done = set_up([Choice(f"model {number}", lambda trial=trial: load(trial)) for number, trial in enumerate(trials)],
                  MACHINE)
    assert Trial.closed == sum(trial is not None for trial in trials[:len(done.tried)])     # nothing stays loaded
    return done


def test_the_first_model_passes():
    done = run(Trial(), Trial())
    assert (done.outcome, done.model, done.help_code, len(done.tried)) == ("ready", "model 0", None, 1)
    assert [gate.test_id for gate in done.tried[0].gates] == ["SYS-01", "AI-02", "AI-01", "READING"]
    assert done.document()["steps_down"] == 0 and done.lines()[-1] == "model 0 is ready."


@pytest.mark.parametrize("first, gate", [
    (lambda: Trial(layers=(24, 25)), 1), (lambda: Trial(layers=(0, 0)), 1), (lambda: None, 1),
    (lambda: Trial(tok_s=79.9), 3), (lambda: Trial(tok_s=11.0, read_gb=50.0), 4)])
def test_too_large_or_too_slow_means_one_step_down(first, gate):
    done = run(first(), Trial())
    assert (done.outcome, done.model, done.document()["steps_down"]) == ("ready", "model 1", 1)
    assert done.tried[0].failed.number == gate


def test_two_steps_down_and_no_more():
    done = run(Trial(tok_s=1), None, Trial())
    assert (done.outcome, done.model, done.document()["steps_down"]) == ("ready", "model 2", 2)
    done = run(Trial(tok_s=1), Trial(tok_s=1), Trial(tok_s=1), Trial())
    assert (done.outcome, done.model, done.help_code, len(done.tried)) == ("none", None, "KO-AI-01", 3)
    assert run(None).help_code == "KO-SYS-01" and set_up([], MACHINE).outcome == "none"


@pytest.mark.parametrize("said", [
    (GOOD, GOOD, Said((1, 2, 4), GOOD.text)), (Said((), ""),) * 3, (Said((1,), '{"sum": 43}'),) * 3,
    (Said((1,), "the the the the"),) * 3])
def test_wrong_answers_end_it_at_once(said):
    done = run(Trial(said=said), Trial())
    assert (done.outcome, done.model, done.help_code, len(done.tried)) == ("aborted", None, "KO-AI-02", 1)
    assert "can't be trusted" in done.lines()[-1]


@pytest.mark.parametrize("tok_s, read_gb, ready", [(80.0, 5.0, True), (79.99, 5.0, False), (11.01, 45.0, True),
                                                   (11.0, 45.0, False)])
def test_the_marks_of_the_speed(tok_s, read_gb, ready):
    assert (run(Trial(tok_s=tok_s, read_gb=read_gb)).outcome == "ready") == ready


PHONE = roofline.Machine(57.0, 2.0, 0.70, 0.56)         # what the emulator measured. The usual values forecast 87


def first(trial, first_run=True):
    return set_up([Choice("small", lambda: trial), Choice("smaller", Trial)], PHONE, first_run=first_run)


def test_the_first_run_on_a_phone_measures_and_forecasts_nothing():
    load = roofline.Load(0.39)
    trial = Trial(tok_s=15.0, read_gb=0.39)
    assert roofline.forecast(PHONE, load).forecast_tok_s > 80
    done = first(trial).tried[0]
    assert done.failed is None and (done.tok_s, done.forecast_tok_s) == (15.0, None)
    assert "first speed known here" in done.gates[2].told
    now = roofline.calibrate(15.0, PHONE.gb_s, load, on_card=False)
    assert done.t0_ms == pytest.approx(now.t0_ms, abs=0.001) and done.t0_ms > 50
    # the next time this machine has a forecast, and then the usual rule counts
    for tok_s, passed in ((15.0, True), (12.1, True), (11.9, False)):
        again = set_up([Choice("small", lambda speed=tok_s: Trial(tok_s=speed, read_gb=0.39))], now).tried[0]
        assert again.forecast_tok_s == 15.0 and (again.failed is None) == passed


def test_without_the_first_run_rule_the_same_phone_fails():
    done = first(Trial(tok_s=15.0, read_gb=0.39), first_run=False)
    assert done.tried[0].failed.number == 3 and done.tried[0].t0_ms is None


@pytest.mark.parametrize("trial, gate", [
    (lambda: Trial(layers=(24, 25), tok_s=15.0, read_gb=0.39), 1),
    (lambda: Trial(said=(GOOD, GOOD, Said((9,), GOOD.text)), tok_s=15.0, read_gb=0.39), 2),
    (lambda: Trial(tok_s=11.0, read_gb=0.39), 4)])
def test_the_first_run_forgives_nothing_else(trial, gate):
    done = first(trial())
    assert done.tried[0].failed.number == gate and (done.outcome == "aborted") == (gate == 2)


def test_a_crash_in_the_middle_still_closes_the_model():
    trial = Trial()
    trial.speed = lambda: 1 / 0
    Trial.closed = 0
    with pytest.raises(ZeroDivisionError):
        set_up([Choice("x", lambda: trial)], MACHINE)
    assert Trial.closed == 1


@pytest.mark.parametrize("text, fine", [
    ('{"sum": 42}', True), ('```json\n{"sum": 42}\n```', True), ('{"sum": 42.0}', True), ('{"sum": "42"}', False),
    ('{"sum": 41}', False), ("42", False), ("", False), ('{"sum": tru', False), ('{"sum": true}', False),
    ('<think>{"sum": 42} or not?</think>{"sum": 7}', False), ('<think>hm</think> {"sum": 42}', True)])
def test_what_makes_sense(text, fine):
    assert makes_sense(text) == fine


def test_a_step_down_never_goes_up():
    names = {"qwen3-8b-q4_k_m": "best", "qwen3-30b-a3b-q4_k_m": "more", "qwen2.5-7b-instruct-q4_k_m": "more"}
    found = order(installed_models(), [{"model": name, "list": place} for name, place in names.items()])
    assert [model["id"] for model in found] == ["qwen3-8b-q4_k_m", "qwen2.5-7b-instruct-q4_k_m"]
    assert order(installed_models(), []) == []


def test_only_a_whole_file_is_there(tmp_path):
    model = {"url": "https://x/y/tiny.gguf", "size_bytes": 3}
    assert setup.is_there(tmp_path, model) is None
    (tmp_path / "tiny.gguf").write_bytes(b"ab")
    assert setup.is_there(tmp_path, model) is None
    (tmp_path / "tiny.gguf").write_bytes(b"abc")
    assert setup.is_there(tmp_path, model) == tmp_path / "tiny.gguf"


# ---- Models that are made for thinking ----

def thinker(*said):
    trial = Trial(said=said)
    trial.thinks = True
    return trial


def test_a_thought_whose_beginning_stands_in_the_question_doesnt_count():
    assert makes_sense('17 plus 25, {"sum": 41}? No.</think>{"sum": 42}')
    assert not makes_sense('{"sum": 42}, surely.</think>{"sum": 41}')


def test_a_model_that_never_stopped_thinking_isnt_called_wrong():
    lost = Said((1, 2), "Let me see. 17 plus 25")
    done = run(thinker(lost, lost, lost), Trial())
    assert (done.outcome, done.model) == ("ready", "model 1")
    assert done.tried[0].failed.unknown and "still thinking" in done.tried[0].failed.told


def test_thoughts_that_differ_end_it_like_every_other_answer():
    done = run(thinker(Said((1,), "a"), Said((2,), "b"), Said((1,), "a")), Trial())
    assert done.outcome == "aborted"
    wrong = Said((1,), 'So.</think>{"sum": 41}')
    assert run(thinker(wrong, wrong, wrong), Trial()).outcome == "aborted"
