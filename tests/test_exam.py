"""GPU-05 without a graphics card: what the engine's own exam prints, and the bit that is flipped in a copy of it."""

import math
import os
import shutil
import struct
import sys
import textwrap
import threading
import time
from types import SimpleNamespace

import pytest

from karoptimus.adapters.base import NotChecked
from karoptimus.adapters.shared import exam
from karoptimus.adapters.shared.probes import circuits
from karoptimus.engine.judge import judge_test
from karoptimus.registry.load import installed

CARD = "NVIDIA GeForce RTX 4090 Laptop GPU"
OK, BAD = "\x1b[1;32mOK\x1b[0m", "\x1b[1;31mFAIL\x1b[0m"
GOOD = f"""Backend 2/3: Vulkan1
  Device description: {CARD}
  ADD(type=f32,ne=[10,5,4,3]): {OK}
  ADD(type=f16,ne=[10,5,4,3]): {OK}
  MUL_MAT(type_a=q4_0,m=16): {OK}
  MUL_MAT(type_a=bf16,m=16): not supported [Vulkan1]
  3/3 tests passed
"""


def with_errors(*lines: str) -> str:
    return "".join(f"{line} {BAD}\n" for line in lines) + f"  SUB(type=f32): {OK}\n  1/{len(lines) + 1} tests passed\n"


def spirv(*kinds: int) -> bytes:
    """A small program of this language: a head, and instructions of two words each."""
    return struct.pack("<5I", exam.SPIRV, 0x10300, 0, 9, 0) + b"".join(struct.pack("<2I", 2 << 16 | kind, 7)
                                                                       for kind in kinds) + bytes(4)


# ---- What it prints ----

def test_a_passed_exam_is_at_most_one():
    found = exam.read(GOOD)
    assert (found.passed, found.of, found.kinds, found.unsupported, found.over_limit) == (3, 3, 2, 1, 1.0)


def test_the_worst_operation_counts():
    found = exam.read(with_errors("[MUL_MAT] ERR = 0.000900000 > 0.000500000   MUL_MAT(m=16):",
                                  "[ADD] ERR = 0.000000400 > 0.000000100   ADD(ne=[1]):"))
    assert (found.error, found.limit) == (4e-7, 1e-7) and found.over_limit == pytest.approx(4)
    assert (found.passed, found.of) == (1, 3)


@pytest.mark.parametrize("line, value", [
    ("[EXP] NaN at index 3 (Vulkan1=nan CPU=1.0)   EXP(ne=[1]):", "NaN"),
    ("[EXP] ERR = nan > 0.0000001   EXP():", "NaN"),
    ("[EXP] inf mismatch: Vulkan1=inf CPU=1.0   EXP(ne=[1]):", math.inf),
    ("sentinel mismatch: sent_1   ADD(ne=[1]):", math.inf),
    ("[ADD] not deterministic   ADD(ne=[1]):", math.inf)])
def test_what_is_no_number_is_never_inside_the_limit(line, value):
    got = exam.read(with_errors(line)).over_limit
    assert math.isnan(got) if value == "NaN" else got == value


@pytest.mark.parametrize("told", ["", "Backend 2/3: Vulkan1\n  ADD(ne=[1]): OK\n", "0/0 tests passed"])
def test_a_broken_off_exam_is_no_result(told):
    assert exam.read(told) is None


# ---- The program ----

@pytest.fixture
def program(tmp_path):
    """Stands in for the real one: the same words, and slow if asked for everything."""
    script = tmp_path / "exam.py"
    script.write_text(textwrap.dedent(f"""
        import os, sys, time
        words = sys.argv[1:]
        if "--help" in words:
            print("Options:\\n  -o <op|regex,..>   names\\n  -j <n>    run tests using <n> parallel worker threads")
        elif "NO_SUCH_OPERATION" in words:
            print("ggml_vulkan: Found 2 Vulkan devices:", file=sys.stderr)
            print("ggml_vulkan: 0 = Intel(R) Graphics (RPL-S) (Mesa) | uma: 1", file=sys.stderr)
            print("ggml_vulkan: 1 = {CARD} (NVIDIA) | uma: 0", file=sys.stderr)
        elif "--list-devices" in words:
            print("Available devices:\\n  Vulkan0: Intel(R) Graphics (RPL-S) (23391 MiB, 16129 MiB free)")
            print("  Vulkan1: {CARD} (16376 MiB, 11754 MiB free)")
        else:
            assert words[:2] == ["-b", "Vulkan1"] and words[-2:] == ["-j", "4"]
            assert "GGML_VK_VISIBLE_DEVICES" not in os.environ
            time.sleep(0 if "-o" in words else 60)
            print("  ADD(type=f32): OK\\n  1/1 tests passed")
    """), encoding="utf-8")
    return [sys.executable, str(script)]


def test_the_card_is_found_by_its_name_and_not_by_its_place(program, monkeypatch):
    monkeypatch.setenv("GGML_VK_VISIBLE_DEVICES", "0")
    assert exam.device(program, CARD) == exam.server_device(program, CARD) == "Vulkan1"
    assert exam.device(program, "Another card") is exam.server_device(program, "Another card") is None
    assert exam.take(program, "Vulkan1", lambda: None, "ADD").passed == 1


def test_a_cancelled_exam_ends_at_once(program):
    class Enough(Exception):
        pass
    begun, looks = time.monotonic(), []

    def go_on():
        looks.append(1)
        if len(looks) > 3:
            raise Enough
    with pytest.raises(Enough):
        exam.take(program, "Vulkan1", go_on)
    assert time.monotonic() - begun < 20 and threading.active_count() < 20


# ---- The flipped bit ----

ADDS, ALSO_ADDS = spirv(59, 61, 61, exam.ADD, exam.STORE), spirv(61, exam.ADD, exam.STORE, 253)
OTHERS = (spirv(exam.SUBTRACT, exam.STORE), spirv(exam.ADD, 133, exam.STORE), spirv(exam.ADD, exam.ADD, exam.STORE),
          spirv(exam.ADD, exam.STORE, exam.STORE), spirv(exam.CALL, exam.ADD, exam.STORE))


def test_only_shaders_that_add_two_numbers_are_touched():
    data = b"head" + ADDS + b"".join(OTHERS) + ALSO_ADDS + b"rest"
    places = exam.places_of_additions(data)
    assert len(places) == 2 and all(data[place] == exam.ADD for place in places)
    assert exam.places_of_additions(b"no shader in here") == exam.places_of_additions(b"".join(OTHERS)) == []


def test_the_copy_is_spoiled_and_the_program_stays(tmp_path):
    own, copy = tmp_path / "own", tmp_path / "copy"
    own.mkdir(), copy.mkdir()
    (own / exam.NAME).write_bytes(b"program")
    (own / "libggml-vulkan.so.1").write_bytes(ADDS + ALSO_ADDS)
    (own / "ggml.dll").write_bytes(b"nothing to add")
    (own / "model.gguf").write_bytes(b"not needed")
    if os.name == "posix":
        (own / "libggml-vulkan.so").symlink_to("libggml-vulkan.so.1")
    before = {path.name: path.read_bytes() for path in own.iterdir()}
    assert exam.spoil(own / exam.NAME, copy) == 2
    assert {path.name: path.read_bytes() for path in own.iterdir()} == before
    assert not (copy / "model.gguf").exists() and (copy / exam.NAME).read_bytes() == b"program"
    new, old = (copy / "libggml-vulkan.so.1").read_bytes(), before["libggml-vulkan.so.1"]
    different = [(one ^ other).bit_count() for one, other in zip(new, old, strict=True) if one != other]
    assert different == [1, 1]          # one bit for each shader


# ---- The test ----

@pytest.fixture
def bench(monkeypatch, tmp_path):
    """A computer with the program and a card. `taken` holds what the exam brings back, first with the fault."""
    made = SimpleNamespace(card=lambda: SimpleNamespace(name=CARD), taken=[],
                           run=SimpleNamespace(go_on=lambda: None, writes_allowed=True))
    monkeypatch.setattr(shutil, "which", lambda name: str(tmp_path / name))
    monkeypatch.setattr(exam, "device", lambda command, card: "Vulkan1" if card == CARD else None)
    monkeypatch.setattr(exam, "files_gb", lambda program: 0.07)
    monkeypatch.setattr(circuits, "check_room", lambda bench, gb: 100.0)
    monkeypatch.setattr(exam, "spoil", lambda program, folder: 15)
    monkeypatch.setattr(exam, "take", lambda *asked: made.taken.pop(0))
    return made


SPOILED = exam.Result(52, 173, 1, 6, 3.7, 1e-7)


def judged(found, confirmed):
    test = next(test for test in installed()["tests"] if test["id"] == "GPU-05")
    return judge_test(test, confirmed, *({"metrics": one.metrics, **one.fields()} for one in (found.plant, found.real)),
                      False)


def test_the_verdict_of_a_whole_exam(bench):
    bench.taken = [SPOILED, exam.Result(23275, 23275, 152, 4740, 1.0, 1.0)]
    found = circuits.engines_own_exam(bench)
    assert judged(found, 0) == ("OK", None) and "23,275 of 23,275" in found.real.coverage
    assert "at most 1" in found.real.coverage and found.plant.metrics[0]["value"] == 37_000_000


def test_an_error_beyond_the_limit_is_a_note_until_ten_machines(bench):
    bench.taken = [SPOILED, exam.Result(99, 100, 9, 0, 2e-7, 1e-7)]
    found = circuits.engines_own_exam(bench)
    assert judged(found, 0) == ("NOTE", None) and judged(found, 10) == ("FAIL", None)


def test_an_exam_that_misses_the_flipped_bit_proves_nothing(bench):
    bench.taken = [exam.Result(173, 173, 1, 6, 1.0, 1.0)] * 2
    assert judged(circuits.engines_own_exam(bench), 0) == ("NOT_CHECKED", "PLANT_MISSED")


@pytest.mark.parametrize("change, reason, words", [
    (lambda bench, patch: patch.setattr(shutil, "which", lambda name: None), "NO_ADAPTER", "isn't installed"),
    (lambda bench, patch: patch.setattr(exam, "device", lambda *_: None), "NO_ADAPTER", "doesn't know this card"),
    (lambda bench, patch: patch.setattr(exam, "spoil", lambda *_: 0), "NO_ADAPTER", "no fault can be planted"),
    (lambda bench, patch: setattr(bench.run, "writes_allowed", False), "WEAR", "damage"),
    (lambda bench, patch: setattr(bench, "taken", [SPOILED, None]), "NO_ADAPTER", "broke off")])
def test_without_a_proof_there_is_a_reason(bench, monkeypatch, change, reason, words):
    bench.taken = [SPOILED, SPOILED]
    change(bench, monkeypatch)
    with pytest.raises(NotChecked) as told:
        circuits.engines_own_exam(bench)
    assert told.value.reason_code == reason and words in told.value.detail
