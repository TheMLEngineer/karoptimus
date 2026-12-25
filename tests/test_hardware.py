"""Real hardware: pytest -m hardware. Nothing in here runs on GitHub."""

import numpy as np
import pytest

pytestmark = pytest.mark.hardware


@pytest.fixture(scope="module")
def card():
    from karoptimus.adapters.linux.card import Card
    made = Card()
    yield made
    made.close()


def test_the_card_multiplies_exactly_and_one_flipped_bit_is_seen(card):
    from karoptimus.adapters.linux.card import LONGEST_S, Product, exact_matrices, freivalds
    rng = np.random.default_rng(3)
    a, b = exact_matrices(1024, 16_777_216, rng)
    job = Product(card, a, b)
    job.run()
    assert np.array_equal(job.result().astype(np.int64), a @ b)
    card.flip_bit(job.c, 1024 * 7 + 3, 22)
    assert freivalds(a, b, job.result(), 20, rng) > 0
    job.close()
    assert card.longest_s < LONGEST_S


def test_every_nvidia_value_is_there_or_has_a_reason():
    from karoptimus.adapters.linux.nvidia import Nvidia
    nvidia = Nvidia()
    values, missing = nvidia.look()
    nvidia.close()
    assert not set(values) & set(missing)
    assert set(missing.values()) <= {"NO_SENSOR", "PRIVILEGE"}
    assert 0 < values["temp_c"] < 110
