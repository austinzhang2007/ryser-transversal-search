import random

import pytest

from latin_generators import (
    affine_square,
    cyclic_square,
    random_reduced_latin,
    square_sha256,
)
from latin_verifier import validate_latin


@pytest.mark.parametrize("order", [1, 3, 5, 11])
def test_cyclic_constructor_is_reduced_latin(order: int) -> None:
    square = cyclic_square(order)
    assert validate_latin(square).is_latin
    assert square[0] == tuple(range(order))
    assert tuple(row[0] for row in square) == tuple(range(order))


def test_affine_constructor_checks_invertible_coefficients() -> None:
    square = affine_square(11, row_coefficient=3, col_coefficient=7)
    assert validate_latin(square).is_latin
    with pytest.raises(ValueError, match="coprime"):
        affine_square(9, row_coefficient=3, col_coefficient=1)


def test_random_completion_is_deterministic_for_seed_and_reduced() -> None:
    left = random_reduced_latin(7, random.Random(20260725))
    right = random_reduced_latin(7, random.Random(20260725))
    assert left == right
    assert validate_latin(left).is_latin
    assert left[0] == tuple(range(7))
    assert tuple(row[0] for row in left) == tuple(range(7))


def test_random_completion_handles_order11() -> None:
    square = random_reduced_latin(11, random.Random(110725))
    assert validate_latin(square).is_latin
    assert square[0] == tuple(range(11))
    assert tuple(row[0] for row in square) == tuple(range(11))


def test_random_completion_rejects_invalid_order() -> None:
    with pytest.raises(ValueError, match="positive"):
        random_reduced_latin(0, random.Random(1))


def test_square_hash_is_canonical_and_sensitive() -> None:
    square = cyclic_square(3)
    assert square_sha256(square) == square_sha256(tuple(tuple(row) for row in square))
    changed = ((0, 2, 1), (1, 0, 2), (2, 1, 0))
    assert square_sha256(changed) != square_sha256(square)

