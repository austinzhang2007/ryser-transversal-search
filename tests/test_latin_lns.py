import random
from pathlib import Path

import pytest

from latin_generators import cyclic_square, square_sha256
from latin_lns import (
    LineSetMove,
    TransversalPrefixCache,
    _NodeBudget,
    _transpose,
    apply_line_set_move,
    candidate_features,
    generate_line_set_completions,
)
from latin_trade_search import apply_trade, enumerate_cycle_trades
from latin_verifier import normalize_reduced, read_square, validate_latin
from transversal_counter import count_transversals


DATA = Path(__file__).parent / "data"


def _completed_squares(orientation: str) -> list[tuple[tuple[int, ...], ...]]:
    square = cyclic_square(5)
    moves = generate_line_set_completions(
        square,
        orientation,
        (0, 1, 2),
        random.Random(7),
        limit=4,
        max_nodes=50_000,
    )
    return [apply_line_set_move(square, move) for move in moves]


@pytest.mark.parametrize("orientation", ["row", "column"])
def test_three_line_completions_are_distinct_latin_squares(
    orientation: str,
) -> None:
    squares = _completed_squares(orientation)

    assert squares
    assert all(validate_latin(square).is_latin for square in squares)
    assert len({square_sha256(normalize_reduced(square)) for square in squares}) == len(
        squares
    )
    assert all(square != cyclic_square(5) for square in squares)


@pytest.mark.parametrize(
    ("orientation", "lines", "message"),
    [
        ("diagonal", (0, 1, 2), "orientation"),
        ("row", (0, 0, 1), "unique"),
        ("column", (0, 1, 5), "range"),
    ],
)
def test_generate_rejects_invalid_line_selection(
    orientation: str, lines: tuple[int, ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        generate_line_set_completions(
            cyclic_square(5), orientation, lines, random.Random(1), 1, 1_000
        )


@pytest.mark.parametrize("limit", [0, -1])
def test_generate_rejects_nonpositive_limit(limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        generate_line_set_completions(
            cyclic_square(5), "row", (0, 1, 2), random.Random(1), limit, 1_000
        )


def test_generation_is_deterministic_for_a_seed() -> None:
    square = cyclic_square(5)
    left = generate_line_set_completions(
        square, "row", (0, 1, 2), random.Random(17), 4, 50_000
    )
    right = generate_line_set_completions(
        square, "row", (0, 1, 2), random.Random(17), 4, 50_000
    )

    assert left == right


def test_node_budget_does_not_expand_a_node_after_reaching_its_limit() -> None:
    budget = _NodeBudget(1)

    assert budget.try_expand()
    assert not budget.try_expand()
    assert budget.expanded_nodes == 1


@pytest.mark.parametrize(
    "replacement",
    [
        ((0, 0, 2, 3, 4), (1, 2, 3, 4, 0)),
        ((5, 1, 2, 3, 4), (1, 2, 3, 4, 0)),
    ],
)
def test_apply_rejects_forged_non_latin_replacement(
    replacement: tuple[tuple[int, ...], ...],
) -> None:
    move = LineSetMove("row", (0, 1), 0, replacement)

    with pytest.raises(ValueError, match="Latin"):
        apply_line_set_move(cyclic_square(5), move)


@pytest.mark.parametrize(
    ("square", "lines"),
    [
        (cyclic_square(5), (0, 1, 2)),
        (read_square(DATA / "order9_min68.txt"), (0, 1, 2)),
    ],
)
def test_prefix_cache_matches_full_counter_for_row_replacements(
    square: tuple[tuple[int, ...], ...], lines: tuple[int, ...]
) -> None:
    moves = generate_line_set_completions(
        square, "row", lines, random.Random(7), limit=2, max_nodes=200_000
    )
    candidates = [apply_line_set_move(square, move) for move in moves]
    cache = TransversalPrefixCache.from_square(square, lines)

    assert candidates
    assert [cache.count(candidate) for candidate in candidates] == [
        count_transversals(candidate) for candidate in candidates
    ]


def test_prefix_cache_rejects_candidate_that_changes_a_fixed_row() -> None:
    square = cyclic_square(5)
    move = generate_line_set_completions(
        square, "row", (0, 1, 2), random.Random(7), limit=1, max_nodes=50_000
    )[0]
    candidate = apply_line_set_move(square, move)
    cache = TransversalPrefixCache.from_square(square, (0, 1))

    with pytest.raises(ValueError, match="fixed row"):
        cache.count(candidate)


def test_prefix_cache_with_no_changed_rows_scores_its_original_square() -> None:
    square = cyclic_square(5)
    cache = TransversalPrefixCache.from_square(square, ())

    assert cache.count(square) == count_transversals(square)


@pytest.mark.parametrize("changed_rows", [(0, 0), (5,), (True,)])
def test_prefix_cache_rejects_invalid_changed_rows(
    changed_rows: tuple[int, ...]
) -> None:
    with pytest.raises(ValueError, match="changed rows"):
        TransversalPrefixCache.from_square(cyclic_square(5), changed_rows)


def test_prefix_cache_rejects_candidate_with_a_different_order() -> None:
    cache = TransversalPrefixCache.from_square(cyclic_square(5), (0, 1))

    with pytest.raises(ValueError, match="order"):
        cache.count(cyclic_square(3))


def test_prefix_cache_reports_each_changed_fixed_row() -> None:
    square = cyclic_square(5)
    move = generate_line_set_completions(
        square, "row", (1, 2, 3), random.Random(7), limit=1, max_nodes=50_000
    )[0]
    candidate = apply_line_set_move(square, move)
    cache = TransversalPrefixCache.from_square(square, (0, 1))

    with pytest.raises(ValueError, match="fixed row 2"):
        cache.count(candidate)


def test_prefix_cache_checks_fixed_rows_beyond_the_first_rejection() -> None:
    square = cyclic_square(5)
    move = generate_line_set_completions(
        square, "row", (2, 3, 4), random.Random(7), limit=1, max_nodes=50_000
    )[0]
    candidate = apply_line_set_move(square, move)
    cache = TransversalPrefixCache.from_square(square, (0, 1, 2))

    with pytest.raises(ValueError, match="fixed row 3"):
        cache.count(candidate)


def test_prefix_cache_normalizes_reversed_changed_rows() -> None:
    square = cyclic_square(5)
    move = generate_line_set_completions(
        square, "row", (0, 1, 2), random.Random(7), limit=1, max_nodes=50_000
    )[0]
    candidate = apply_line_set_move(square, move)
    cache = TransversalPrefixCache.from_square(square, (2, 1, 0))

    assert cache.changed_rows == (0, 1, 2)
    assert cache.count(candidate) == count_transversals(candidate)


def test_candidate_features_are_deterministic_and_numeric_proxies() -> None:
    current = cyclic_square(5)
    move = generate_line_set_completions(
        current, "row", (0, 1, 2), random.Random(7), limit=1, max_nodes=50_000
    )[0]
    candidate = apply_line_set_move(current, move)

    first = candidate_features(current, candidate, "row", move.lines)
    second = candidate_features(current, candidate, "row", move.lines)

    assert first == second
    assert all(isinstance(value, (int, float)) for value in first.values())
    assert first["line_count"] == 3
    assert first["orientation"] == 0
    assert first["hamming_distance"] > 0
    assert set(first) == {
        "line_count",
        "orientation",
        "hamming_distance",
        "intercalate_count",
        "pair_cycle_count",
        "max_pair_cycle_count",
        "partial_transversals_4",
        "partial_transversals_6",
    }


def test_candidate_features_match_known_cyclic_order_five_values() -> None:
    square = cyclic_square(5)

    features = candidate_features(square, square, "row", (0, 1, 2))

    assert features["intercalate_count"] == 0
    assert features["pair_cycle_count"] == 3
    assert features["max_pair_cycle_count"] == 1
    assert features["partial_transversals_4"] == 15
    assert features["partial_transversals_6"] == 15


def test_candidate_features_column_move_matches_transposed_row_semantics() -> None:
    current = cyclic_square(5)
    move = generate_line_set_completions(
        current, "column", (0, 1, 2), random.Random(7), limit=1, max_nodes=50_000
    )[0]
    candidate = apply_line_set_move(current, move)

    column_features = candidate_features(current, candidate, "column", move.lines)
    transposed_row_features = candidate_features(
        _transpose(current), _transpose(candidate), "row", move.lines
    )

    assert column_features == {**transposed_row_features, "orientation": 1}
    assert column_features["intercalate_count"] == 4
    assert column_features["pair_cycle_count"] == 5
    assert column_features["max_pair_cycle_count"] == 2
    assert column_features["partial_transversals_4"] == 17
    assert column_features["partial_transversals_6"] == 3


def test_candidate_features_bound_partial_depths_by_the_square_order() -> None:
    square = cyclic_square(3)

    features = candidate_features(square, square, "row", (0, 1, 2))

    assert features["partial_transversals_4"] == 3
    assert features["partial_transversals_6"] == 3


@pytest.mark.parametrize("orientation", ["row", "column"])
def test_two_line_lns_equals_anchor_preserving_cycle_trade_moves(
    orientation: str,
) -> None:
    square = cyclic_square(6)
    lines = (0, 3)
    completions = generate_line_set_completions(
        square,
        orientation,
        lines,
        random.Random(19),
        limit=100,
        max_nodes=1_000_000,
    )
    lns_squares = {
        apply_line_set_move(square, move) for move in completions
    }
    cycle_squares = {
        apply_trade(square, trade)
        for trade in enumerate_cycle_trades(square)
        if trade.orientation == orientation
        and (trade.first, trade.second) == lines
        and 0 not in trade.positions
    }

    assert lns_squares
    assert lns_squares == cycle_squares
