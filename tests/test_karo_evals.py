"""Phase 5: 35 questions, with answers as a careless model would write them. Only what the report measured gets through.

Each line of evals/karo_grounding.jsonl holds a question, the words of the model, what the reader has to see and what
never may reach them. The real model runs the same questions with `pytest -m live`.
"""

import json
import re

import pytest
from conftest import ROOT

from karoptimus.contracts.types import EngineeringNote, Measurement, Provenance, Verdict
from karoptimus.karo import chat
from karoptimus.runtime import karo
from karoptimus.runtime.cancel import CancellationToken, Cancelled
from karoptimus.runtime.store import FLEET, LOCAL, Row, Store

CASES = [json.loads(line) for line in (ROOT / "evals/karo_grounding.jsonl").read_text(encoding="utf-8").splitlines()]
PASS, NOTE, FAIL = Verdict.PASS, Verdict.NOTE, Verdict.FAIL


def one(test_id, part, name, value, unit, verdict=PASS, calm=False) -> Measurement:
    return Measurement(test_id, part, name, value, unit, verdict, Provenance.EMPIRICAL_SOAK, "test",
                       benign_laptop_turbo=calm)


SPEED = one("VRAM-04", "gpu", "Graphics memory speed", 518.0, "GB/s")
TOKENS = one("AI-01", "ai", "AI answer speed", 494.5, "tok/s")
HOT = "Processor, hottest moment: {} °C. Usual: Normal peak load for Intel HX laptop: 80–97 °C · limit 100 °C"


def laptop(peak: int) -> tuple:
    calm = one("COOL-03", "cooling", "Heat & emergency speed-limit check, room to the limit", 100.0 - peak, "°C", NOTE,
               calm=True)
    return [SPEED, TOKENS, calm], {
        "device": "laptop", "headline": "Your laptop is healthy and ready for offline AI.", "setup": "allowed",
        "facts": ["NOTE COOL-03: Heat & emergency speed-limit check. Nothing is broken."], "usual": [HOT.format(peak)],
        "numbers": {"C": [peak], "C usual": [80, 97, 100], "GB": [32.7, 17.2], "GB/s usual": [576],
                    "%": [89.9], "": [4, 14]}}


BLOCKED = Measurement("COOL-03", "cooling", "Temperature", None, "°C", Verdict.UNAVAILABLE, Provenance.UNAVAILABLE,
                      "android.PowerManager.ADPF", engineering_note=EngineeringNote(
                          "Android doesn't tell the temperature to any app.", "SELinux", "soak"))
REPORTS = {
    "hot97": lambda: laptop(97), "hot100": lambda: laptop(100), "fleet": lambda: laptop(97),
    "android": lambda: ([BLOCKED, one("COOL-03", "cooling", "Speed kept under load", 94.0, "%")],
                        {"device": "phone", "headline": "Everything in this check is healthy.", "setup": "allowed"}),
    "note": lambda: ([SPEED, one("RAM-04", "memory", "System memory speed", 31.0, "GB/s", NOTE)],
                     {"device": "desktop PC", "headline": "Your desktop PC works, with 1 thing worth a look.",
                      "setup": "allowed", "facts": ["NOTE RAM-04: System memory speed. It is slower than usual."]}),
    "fail": lambda: ([SPEED, one("GPU-01", "gpu", "Graphics math accuracy", 3.0, "count", FAIL)],
                     {"device": "desktop PC", "headline": "1 hardware issue needs attention before running AI.",
                      "setup": "blocked",
                      "facts": ["FAIL GPU-01: Graphics math accuracy. The card gave wrong results."]})}


@pytest.fixture
def store_of(tmp_path):
    made = []

    def make(name: str) -> Store:
        found, told = REPORTS[name]()
        store = Store(tmp_path / f"{name}.db", "me")
        made.append(store)
        judged = [item for item in found if item.verdict is not Verdict.UNAVAILABLE]
        healthy = all(item.verdict is PASS or item.benign_laptop_turbo for item in judged)
        store.add(Row("mine", LOCAL, None, None, "me", "this machine", "2026-12-31T00:00:00Z", "NOTE", "x.zip",
                      json.dumps({"is_healthy": healthy, "karo": told})), found).result(5)
        for number, speed in enumerate((3000.0, 2990.0, 2100.0, 3010.0) if name == "fleet" else (), 1):
            verdict = NOTE if speed < 2500 else PASS
            store.add(Row(f"f{number}", FLEET, "lab", f"r{number % 2 + 1}", f"n{number}", f"prod-gpu-0{number}",
                          "2026-12-31T00:00:00Z", verdict.value, "", json.dumps({"is_healthy": verdict is PASS})),
                      [one("VRAM-04", "gpu", "Graphics memory speed", speed, "GB/s", verdict)]).result(5)
        return store
    yield make
    for store in made:
        store.close()


class Careless:
    """A model that says whatever stands in the case."""

    def __init__(self, text):
        self.text, self.heard = text, []

    def answer(self, messages, most, go_on, say):
        self.heard.append(messages)
        for at in range(0, len(self.text), 7):
            say(self.text[at:at + 7])
        return (1,), self.text


def ask(store: Store, case: dict, model=None, **more):
    bound = karo.bind_facts(store, case["question"], case["scope"])
    told = json.loads(store.runs()[0].summary_json)["karo"]
    talk = chat.Karo(model or Careless(case["model"]), bound.context, [told["headline"], *told.get("facts", [])],
                     setup=told["setup"], device=told["device"], headline=told["headline"], bound=bound, **more)
    heard = []
    reply = karo.stream_answer(bound, case["question"], talk, CancellationToken(), heard.append)
    return bound, reply, "".join(heard)


def test_there_are_thirty_five_cases():
    assert len(CASES) == 35 == len({case["id"] for case in CASES})


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_only_what_was_measured_reaches_the_reader(store_of, case):
    bound, reply, heard = ask(store_of(case["report"]), case)
    assert bound.scope == case.get("bound", bound.scope)
    for wanted in case["passes"]:
        assert wanted in heard, reply
    for never in case["drops"]:
        assert never not in heard, reply
    assert bool(reply.left_out) is bool(case["drops"]), reply


def test_what_was_bound_is_small_fenced_and_there_at_once(store_of):
    store = store_of("fleet")
    for question, scope, fences in (("How is it?", LOCAL, ["[SCOPE: LOCAL_MACHINE]"]),
                                    ("How is it?", FLEET, ["[SCOPE: FLEET lab]"]),
                                    ("How is prod-gpu-01?", LOCAL, ["[SCOPE: FLEET prod-gpu-01]"]),
                                    ("Compare this laptop with prod-gpu-01", LOCAL,
                                     ["[SCOPE: LOCAL_MACHINE]", "[SCOPE: FLEET prod-gpu-01]"])):
        bound = karo.bind_facts(store, question, scope)
        assert re.findall(r"\[SCOPE: [^\]]+\]", bound.context) == fences and bound.fact_pill
        assert len(bound.context.encode()) // 2 <= karo.PHONE_TOKENS
        assert isinstance(bound.allowed_numbers, dict) and all(
            isinstance(values, set) for values in bound.allowed_numbers.values())
    rack = karo.bind_facts(store, "How is it?", "lab/r2")
    assert rack.fact_pill == "lab/r2: 2 nodes, 1 with something to look at"


def test_a_question_adds_no_number(store_of):
    store = store_of("hot97")
    plain = karo.bind_facts(store, "How is it?").allowed_numbers
    assert karo.bind_facts(store, "Is it 55 °C, 900 GB/s and 77 W?").allowed_numbers == plain


def test_without_a_fleet_every_question_is_about_this_machine(store_of):
    store = store_of("hot97")
    for question in ("How is the server?", "Compare it with the rack", "Is node 7 fine?"):
        assert karo.bind_facts(store, question).scope == LOCAL


def test_without_a_report_nothing_is_said(tmp_path):
    with pytest.raises(LookupError):
        karo.bind_facts(Store(tmp_path / "empty.db", "me"), "How is it?")


def test_a_small_phone_answers_without_any_model(store_of):
    bound = karo.bind_facts(store_of("hot97"), "How hot was the processor?")
    heard = []
    for ram_gb in (3.7, 4.9):
        small = karo.replace(bound, ram_gb=ram_gb)
        assert karo.stream_answer(small, "How hot?", None, CancellationToken(), heard.append) is None      # no router
    assert heard[0].startswith("Your laptop is healthy") and "97 °C" in heard[0]
    with pytest.raises(AttributeError):
        karo.stream_answer(karo.replace(bound, ram_gb=5.0), "How hot?", None, CancellationToken(), heard.append)


def test_a_cancelled_question_is_not_asked(store_of):
    token = CancellationToken()
    token.cancel()
    with pytest.raises(Cancelled):
        karo.stream_answer(karo.bind_facts(store_of("hot97"), "So?"), "So?", None, token, print)


def test_the_rule_and_the_same_beginning_stand_in_front_of_every_question(store_of):
    store, model = store_of("hot97"), Careless("Fine.")
    for question in ("How hot?", "How fast?"):
        ask(store, {"question": question, "scope": LOCAL}, model)
    first, second = (messages[0]["content"] for messages in model.heard)
    assert first == second and karo.RULE in first and "[SCOPE: LOCAL_MACHINE]" in first


@pytest.mark.parametrize("text, found", [
    ("1. One\n2. Two", []), ("two steps, 3 things", []), ("97 °C", [(97, "C")]), ("80–97 °C", [(80, "C"), (97, "C")]),
    ("PCIe Gen 4 with 8 lanes", [(4, ""), (8, "count")]), ("Xid 79", [(79, "")]), ("2,208 times", [(2208, "count")]),
    ("a peak of 88", [(88, "")]), ("0.42", [(0.42, "")]), ("on December 31, 2026", []), ("1.8 TB", [(1.8, "TB")])])
def test_which_numbers_belong_to_something(text, found):
    assert [(value, unit) for value, unit, _, _ in karo.bound_numbers(text)] == found


@pytest.mark.parametrize("wrong", [
    "It reached 105 Celsius.", "It reached 105 ºC.", "It reached **105** °C.", "It reached `105 °C`.", "It got to 105.",
    "It reached 105-degree heat.", "It hit a hundred degrees.", "It reached one hundred and five degrees.",
    "It peaked at 105.", "The hottest moment was 105.", "It reached 97 °F.", "It reached 221 Fahrenheit.",
    "The memory moves 900 gigabytes per second.", "The memory runs at 900 GBps.", "The memory moves 518 Gbps.",
    "It has 64 gigabytes of memory.", "It has 64 GiB.", "It has 32.7 GiB.", "It writes 9 terabytes.",
    "It answers with 900 t/s.", "The clock is 5000 megahertz.", "It runs at 9 gigahertz.", "It uses 1 kW.",
    "It took 12 milliseconds.", "The battery holds 80 Wh.", "You have 9 GPUs.", "मेमोरी 900 गीगाबाइट प्रति सेकंड चलती है।"])
def test_no_spelling_hides_a_number_that_nobody_measured(store_of, wrong):
    assert karo.verify_numbers(wrong, karo.bind_facts(store_of("hot97"), "So?"))


@pytest.mark.parametrize("right", [
    "It reached 97 degrees Celsius.", "It reached ninety-seven degrees.", "It reached 207 °F.", "It reached **97** °C.",
    "The memory moves 518 gigabytes per second.", "It answers with 494.5 tokens per second.", "It has 32.7 gigabytes.",
    "It has 30.5 GiB of memory.", "Its limit is a hundred degrees.", "Two steps are enough, and one core is free.",
    "Ask me again in 2 days.", "Wait for 30 seconds, then start it again."])
def test_what_was_measured_may_be_said_in_any_spelling(store_of, right):
    assert karo.verify_numbers(right, karo.bind_facts(store_of("hot97"), "So?")) == []


def test_a_session_on_a_small_phone_needs_no_model_and_starts_nothing(demo_bundle):
    from karoptimus.engine import bundle
    from karoptimus.karo import session
    talk = session.Session(bundle.replay(demo_bundle), None, start=lambda: pytest.fail("a worker was started"))
    talk.ram_gb, heard = 3.9, []
    reply = talk.ask("How is my phone?", heard.append)
    assert talk.facts_only and reply.text == "".join(heard) and reply.warning() is None
    assert talk.arbiter.pid is None and talk.proof().status == "NOT_CHECKED"
    talk.close()
