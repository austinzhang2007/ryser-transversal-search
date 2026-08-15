from pathlib import Path

import pytest

from latin_generators import cyclic_square
from latin_trade_search import (
    SearchResult,
    anneal,
    apply_trade,
    enumerate_cycle_trades,
    enumerate_hybrid_trades,
    enumerate_symbol_cycle_trades,
    parastrophe_orbit_key,
    symbol_component_cycles,
)
from latin_verifier import normalize_reduced, read_square, validate_latin
from transversal_counter import count_transversals


DATA = Path(__file__).parent / "data"


def test_all_enumerated_cycle_trades_preserve_latin_property_and_are_reversible() -> None:
    square = read_square(DATA / "order9_min68.txt")
    trades = enumerate_cycle_trades(square)
    assert trades
    assert any(len(trade.positions) == 2 for trade in trades)
    assert any(len(trade.positions) > 2 for trade in trades)
    for trade in trades:
        moved = apply_trade(square, trade)
        assert validate_latin(moved).is_latin
        assert apply_trade(moved, trade) == square


def test_row_and_column_trades_are_both_available() -> None:
    trades = enumerate_cycle_trades(read_square(DATA / "order9_min68.txt"))
    assert {trade.orientation for trade in trades} == {"row", "column"}


def test_composite_unions_of_relative_cycles_are_enumerated() -> None:
    # Rows at distance 3 in Z_6 have three disjoint 2-cycles.  A union of
    # two cycles is a proper 4-cell two-row bitrade.
    trades = enumerate_cycle_trades(cyclic_square(6))
    assert any(len(trade.positions) == 4 for trade in trades)


def test_annealing_is_reproducible_and_exactly_scores_records() -> None:
    square = read_square(DATA / "order11_wanless_778.txt")
    left = anneal(
        square,
        seed=1234,
        steps=20,
        initial_temperature=20.0,
        cooling=0.99,
        tabu_tenure=8,
        candidates_per_step=3,
    )
    right = anneal(
        square,
        seed=1234,
        steps=20,
        initial_temperature=20.0,
        cooling=0.99,
        tabu_tenure=8,
        candidates_per_step=3,
    )
    assert isinstance(left, SearchResult)
    assert left.best_square == right.best_square
    assert left.best_count == right.best_count
    assert validate_latin(left.best_square).is_latin
    assert left.best_count == count_transversals(left.best_square)
    assert left.best_count <= left.starting_count


def test_trade_enumerator_rejects_non_latin_input() -> None:
    with pytest.raises(ValueError, match="not Latin"):
        enumerate_cycle_trades(((0, 1), (0, 1)))


def test_no_proper_cycle_trade_terminates_cleanly() -> None:
    square = cyclic_square(5)
    result = anneal(square, seed=1, steps=10)
    assert result.termination_reason == "no_proper_cycle_trades"
    assert result.best_square == square
    assert result.best_count == 15


def test_symbol_components_partition_rows_deterministically() -> None:
    square = cyclic_square(6)
    assert symbol_component_cycles(square, 0, 3) == (
        (0, 3),
        (1, 4),
        (2, 5),
    )


def test_symbol_cycle_trades_preserve_latin_property_and_are_reversible() -> None:
    square = read_square(DATA / "order9_min68.txt")
    trades = enumerate_symbol_cycle_trades(square)
    assert trades
    assert {trade.orientation for trade in trades} == {"symbol"}
    for trade in trades:
        moved = apply_trade(square, trade)
        assert validate_latin(moved).is_latin
        assert apply_trade(moved, trade) == square


def test_symbol_cycle_enumerator_keeps_one_safe_complement_representative() -> None:
    trades = [
        trade
        for trade in enumerate_symbol_cycle_trades(cyclic_square(6))
        if (trade.first, trade.second) == (0, 3)
    ]
    assert [trade.positions for trade in trades] == [
        (0, 1, 3, 4),
        (0, 2, 3, 5),
        (0, 3),
    ]


def test_wanless_778_has_91_unique_normalized_symbol_cycle_neighbors() -> None:
    square = read_square(DATA / "order11_wanless_778.txt")
    neighbors = {
        normalize_reduced(apply_trade(square, trade))
        for trade in enumerate_symbol_cycle_trades(square)
    }
    assert len(neighbors) == 91


def test_hybrid_enumerator_contains_both_line_and_symbol_families() -> None:
    square = read_square(DATA / "order9_min68.txt")
    trades = enumerate_hybrid_trades(square)
    assert {trade.orientation for trade in trades} == {
        "row",
        "column",
        "symbol",
    }


def test_parastrophe_orbit_key_identifies_transpose_without_false_hash_shortcut() -> None:
    square = read_square(DATA / "order11_wanless_778.txt")
    transpose = tuple(zip(*square))
    assert transpose != square
    assert parastrophe_orbit_key(square) == parastrophe_orbit_key(transpose)


def test_hybrid_annealing_is_reproducible_and_exactly_scores_records() -> None:
    square = read_square(DATA / "order11_wanless_778.txt")
    left = anneal(
        square,
        seed=20260804,
        steps=3,
        candidates_per_step=2,
        move_family="hybrid",
        deduplicate_parastrophes=True,
    )
    right = anneal(
        square,
        seed=20260804,
        steps=3,
        candidates_per_step=2,
        move_family="hybrid",
        deduplicate_parastrophes=True,
    )
    assert left.best_square == right.best_square
    assert left.final_square == right.final_square
    assert left.evaluated_moves > 0
    assert left.best_count == count_transversals(left.best_square)


def test_annealing_rejects_unknown_move_family() -> None:
    with pytest.raises(ValueError, match="move_family"):
        anneal(cyclic_square(3), seed=1, steps=0, move_family="unknown")
