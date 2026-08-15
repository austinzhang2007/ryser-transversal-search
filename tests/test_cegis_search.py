import random

from cegis_search import (
    CegisResult,
    blocks_position_transversal,
    constrained_reduced_latin,
    run_cegis,
)
from latin_generators import cyclic_square
from latin_verifier import validate_latin
from transversal_counter import count_transversals


def test_exact_master_respects_position_blocker() -> None:
    order = 5
    identity_diagonal = tuple(range(order))
    assert not blocks_position_transversal(
        cyclic_square(order), identity_diagonal
    )
    square = constrained_reduced_latin(
        order,
        [identity_diagonal],
        random.Random(20260725),
    )
    assert validate_latin(square).is_latin
    assert square[0] == tuple(range(order))
    assert tuple(row[0] for row in square) == tuple(range(order))
    assert blocks_position_transversal(square, identity_diagonal)


def test_cegis_accumulates_genuine_blockers() -> None:
    result = run_cegis(order=5, iterations=4, seed=505)
    assert isinstance(result, CegisResult)
    assert result.status == "ITERATION_LIMIT"
    assert result.completed_iterations == 4
    assert len(result.blockers) == 4
    assert result.best_count == count_transversals(result.best_square)
    assert all(item["transversals"] > 0 for item in result.history)


def test_cegis_detects_even_order_two_no_transversal() -> None:
    result = run_cegis(order=2, iterations=2, seed=2)
    assert result.status == "NO_TRANSVERSAL_FOUND"
    assert result.completed_iterations == 1
    assert result.best_count == 0
    assert count_transversals(result.best_square) == 0

