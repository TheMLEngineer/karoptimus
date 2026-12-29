"""The mathematics around the card, checked without a card."""

import numpy as np
import pytest

from karoptimus.adapters.linux.files import cpu_list
from karoptimus.adapters.shared.card import exact_matrices, freivalds


@pytest.mark.parametrize("n", [64, 2048])
def test_no_partial_sum_can_leave_the_exact_range(n):
    a, b = exact_matrices(n, 16_777_216, np.random.default_rng(1))
    assert n * int(abs(a).max()) * int(abs(b).max()) <= 16_777_216


def test_twenty_rounds_accept_the_right_product_and_refuse_one_wrong_value():
    rng = np.random.default_rng(2)
    a, b = exact_matrices(64, 16_777_216, rng)
    c = a @ b
    assert freivalds(a, b, c, 20, rng) == 0
    c[5, 9] += 1
    assert freivalds(a, b, c, 20, rng) > 0


@pytest.mark.parametrize("bit", [0, 1, 12, 22, 30])
def test_every_kind_of_flipped_bit_is_seen(bit):
    rng = np.random.default_rng(3)
    a, b = exact_matrices(64, 16_777_216, rng)
    c = (a @ b).astype(np.float32)
    c.view(np.uint32)[7, 3] ^= np.uint32(1 << bit)
    assert freivalds(a, b, c, 20, rng) > 0


@pytest.mark.parametrize("absurd", [1e19, -1e25, 3e38, np.inf, np.nan])
def test_an_absurd_number_is_wrong_and_breaks_nothing(absurd):
    """A virtual card on a Mac of GitHub has returned one. It has to be counted, and not to stop the test."""
    rng = np.random.default_rng(3)
    a, b = exact_matrices(64, 16_777_216, rng)
    c = (a @ b).astype(np.float32)
    c[7, 3] = absurd
    assert freivalds(a, b, c, 20, rng) == 20


def test_lists_of_processors():
    assert cpu_list("0-3,8") == [0, 1, 2, 3, 8]
    assert cpu_list("") == []
