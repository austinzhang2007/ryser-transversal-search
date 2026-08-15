from itertools import permutations
from pathlib import Path

import pytest

from latin_verifier import read_square
from transversal_counter import (
    CountResult,
    count_transversals,
    count_transversals_with_stats,
    enumerate_transversal_positions,
    iter_transversal_positions,
)


DATA = Path(__file__).parent / "data"


def cyclic_square(n: int) -> tuple[tuple[int, ...], ...]:
    return tuple(tuple((row + col) % n for col in range(n)) for row in range(n))


def _count_by_column_permutations(
    square: tuple[tuple[int, ...], ...],
) -> int:
    """Independent oracle: inspect every column permutation directly."""

    order = len(square)
    return sum(
        len({square[row][columns[row]] for row in range(order)}) == order
        for columns in permutations(range(order))
    )


def _positions_by_column_permutations(
    square: tuple[tuple[int, ...], ...],
) -> tuple[tuple[int, ...], ...]:
    """Independent oracle: return valid column permutations directly."""

    order = len(square)
    return tuple(
        columns
        for columns in permutations(range(order))
        if len({square[row][columns[row]] for row in range(order)}) == order
    )


@pytest.mark.parametrize("order", [1, 2, 3, 4, 5])
def test_dp_matches_independent_column_permutation_oracle(order: int) -> None:
    square = cyclic_square(order)
    assert count_transversals(square) == _count_by_column_permutations(square)


@pytest.mark.parametrize(
    ("order", "expected"),
    [(1, 1), (2, 0), (3, 3), (5, 15), (7, 133), (9, 2025), (11, 37851)],
)
def test_cyclic_group_table_counts(order: int, expected: int) -> None:
    assert count_transversals(cyclic_square(order)) == expected


def test_published_order9_minimum_has_68_transversals() -> None:
    square = read_square(DATA / "order9_min68.txt")
    assert count_transversals(square) == 68


def test_published_order11_record_has_778_transversals() -> None:
    square = read_square(DATA / "order11_wanless_778.txt")
    result = count_transversals_with_stats(square)
    assert isinstance(result, CountResult)
    assert result.order == 11
    assert result.count == 778
    assert result.states > 0
    assert result.transitions >= result.count


def test_counter_rejects_non_latin_square() -> None:
    with pytest.raises(ValueError, match="not Latin"):
        count_transversals(((0, 1), (0, 1)))


def test_position_iterator_rejects_non_latin_square() -> None:
    with pytest.raises(ValueError, match="not Latin"):
        tuple(iter_transversal_positions(((0, 1), (0, 1))))


def test_position_enumerator_rejects_non_latin_square() -> None:
    with pytest.raises(ValueError, match="not Latin"):
        enumerate_transversal_positions(((0, 1), (0, 1)))


@pytest.mark.parametrize("order", range(1, 7))
def test_enumerator_matches_independent_position_oracle(order: int) -> None:
    square = cyclic_square(order)
    expected = _positions_by_column_permutations(square)

    assert enumerate_transversal_positions(square) == expected
    assert tuple(iter_transversal_positions(square)) == expected


def test_enumerator_positions_are_unique_and_lexicographically_sorted() -> None:
    positions = enumerate_transversal_positions(cyclic_square(5))

    assert len(positions) == len(set(positions))
    assert positions == tuple(sorted(positions))


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("order9_min68.txt", 68),
        ("order11_wanless_778.txt", 778),
    ],
)
def test_enumerator_matches_fixture_count_and_aggregate_dp(
    filename: str,
    expected: int,
) -> None:
    square = read_square(DATA / filename)
    positions = enumerate_transversal_positions(square)

    assert len(positions) == expected
    assert len(positions) == count_transversals(square)
