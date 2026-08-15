from __future__ import annotations

from itertools import combinations, permutations, product
from time import perf_counter
from typing import Sequence

import pycosat
import pytest

import sat_master
from sat_master import (
    Clause,
    Position,
    SatMasterCNF,
    SatMasterSolveResult,
    append_position_blocker,
    build_latin_base_cnf,
    build_sat_master_cnf,
    cell_variable,
    decode_latin_model,
    solve_sat_master,
)


Square = tuple[tuple[int, ...], ...]


def cyclic_square(order: int) -> Square:
    return tuple(
        tuple((row + column) % order for column in range(order))
        for row in range(order)
    )


def reduced_latin_oracle(order: int) -> set[Square]:
    first_row = tuple(range(order))
    row_choices = tuple(
        tuple(row)
        for row in permutations(range(order))
    )
    choices_by_first = {
        first: tuple(row for row in row_choices if row[0] == first)
        for first in range(order)
    }
    squares: set[Square] = set()
    remaining_choices = (
        choices_by_first[row] for row in range(1, order)
    )
    for remaining_rows in product(*remaining_choices):
        square = (first_row, *remaining_rows)
        if all(
            len({square[row][column] for row in range(order)}) == order
            for column in range(order)
        ):
            squares.add(square)
    return squares


def fixed_square_clauses(order: int, square: Square) -> tuple[Clause, ...]:
    return tuple(
        (cell_variable(order, row, column, square[row][column]),)
        for row in range(order)
        for column in range(order)
    )


def complete_model_for_square(
    cnf: SatMasterCNF,
    square: Square,
    *,
    auxiliary_values: Sequence[bool] | None = None,
) -> tuple[int, ...]:
    positive = {
        cell_variable(cnf.order, row, column, square[row][column])
        for row in range(cnf.order)
        for column in range(cnf.order)
    }
    model = [
        variable if variable in positive else -variable
        for variable in range(1, cnf.base_variables + 1)
    ]
    if auxiliary_values is not None:
        model.extend(
            variable if value else -variable
            for variable, value in zip(
                range(cnf.base_variables + 1, cnf.num_variables + 1),
                auxiliary_values,
                strict=True,
            )
        )
    return tuple(model)


def is_transversal(square: Square, position: Position) -> bool:
    return len(
        {square[row][position[row]] for row in range(len(square))}
    ) == len(square)


def test_public_api_and_aliases_are_available() -> None:
    assert Clause == tuple[int, ...]
    assert Position == tuple[int, ...]
    assert SatMasterCNF.__module__ == "sat_master"
    assert SatMasterSolveResult.__module__ == "sat_master"


@pytest.mark.parametrize("order", range(1, 6))
def test_cell_variable_is_a_bijection(order: int) -> None:
    variables = {
        cell_variable(order, row, column, symbol)
        for row in range(order)
        for column in range(order)
        for symbol in range(order)
    }
    assert variables == set(range(1, order**3 + 1))


@pytest.mark.parametrize("order", [True, False, 0, -1, 1.0, "3", None])
def test_cell_variable_rejects_invalid_order(order: object) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        cell_variable(order, 0, 0, 0)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("row", "column", "symbol"),
    [
        (True, 0, 0),
        (0, False, 0),
        (0, 0, True),
        (1.0, 0, 0),
        (0, "0", 0),
        (0, 0, None),
        (-1, 0, 0),
        (0, -1, 0),
        (0, 0, -1),
        (3, 0, 0),
        (0, 3, 0),
        (0, 0, 3),
    ],
)
def test_cell_variable_rejects_invalid_coordinates(
    row: object,
    column: object,
    symbol: object,
) -> None:
    with pytest.raises(ValueError, match="integer.*range|range.*integer"):
        cell_variable(3, row, column, symbol)  # type: ignore[arg-type]


def test_base_cnf_has_exact_deterministic_family_order() -> None:
    order = 3
    expected: list[Clause] = []

    def exactly_one(variables: tuple[int, ...]) -> list[Clause]:
        return [
            variables,
            *[
                (-left, -right)
                for left, right in combinations(variables, 2)
            ],
        ]

    for row in range(order):
        for column in range(order):
            expected.extend(
                exactly_one(
                    tuple(
                        cell_variable(order, row, column, symbol)
                        for symbol in range(order)
                    )
                )
            )
    for row in range(order):
        for symbol in range(order):
            expected.extend(
                exactly_one(
                    tuple(
                        cell_variable(order, row, column, symbol)
                        for column in range(order)
                    )
                )
            )
    for column in range(order):
        for symbol in range(order):
            expected.extend(
                exactly_one(
                    tuple(
                        cell_variable(order, row, column, symbol)
                        for row in range(order)
                    )
                )
            )
    reduction_units = [
        *((
            cell_variable(order, 0, column, column),
        ) for column in range(order)),
        *((
            cell_variable(order, row, 0, row),
        ) for row in range(order)),
    ]
    seen_reduction_units: set[Clause] = set()
    for clause in reduction_units:
        if clause not in seen_reduction_units:
            seen_reduction_units.add(clause)
            expected.append(clause)

    cnf = build_latin_base_cnf(order)
    assert cnf.clauses == tuple(expected)
    assert cnf.order == order
    assert cnf.num_variables == order**3
    assert cnf.base_variables == order**3
    assert cnf.base_clauses == len(expected)
    assert cnf.positions == ()
    assert cnf.blocker_count == 0


@pytest.mark.parametrize("order", range(1, 6))
def test_base_clause_count_includes_stable_unique_reduction_units(
    order: int,
) -> None:
    expected = (
        3 * order**2 * (1 + order * (order - 1) // 2)
        + 2 * order
        - 1
    )
    cnf = build_latin_base_cnf(order)
    assert cnf.base_clauses == expected
    assert len(cnf.clauses) == expected


def test_order_11_base_cnf_has_reviewed_exact_size() -> None:
    cnf = build_latin_base_cnf(11)
    assert cnf.base_variables == 1331
    assert cnf.num_variables == 1331
    assert cnf.base_clauses == 20349
    assert len(cnf.clauses) == 20349


@pytest.mark.parametrize("order", [True, 0, -1, 2.0, "2", None])
def test_base_builder_rejects_invalid_order(order: object) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        build_latin_base_cnf(order)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "position",
    [
        (0, 1),
        (0, 1, 1),
        (0, 1, 3),
        (0, True, 2),
        (0, 1.0, 2),
        "012",
        {0, 1, 2},
        iter((0, 1, 2)),
    ],
)
def test_append_blocker_rejects_malformed_position(position: object) -> None:
    clauses = list(build_latin_base_cnf(3).clauses)
    with pytest.raises(ValueError, match="non-string sequence|permutation"):
        append_position_blocker(
            clauses,
            3,
            position,  # type: ignore[arg-type]
            28,
        )


@pytest.mark.parametrize("next_variable", [True, 0, -1, 27, 29, 28.0, "28"])
def test_append_blocker_rejects_invalid_next_variable(
    next_variable: object,
) -> None:
    clauses = list(build_latin_base_cnf(3).clauses)
    with pytest.raises(ValueError, match="next_variable"):
        append_position_blocker(
            clauses,
            3,
            (0, 1, 2),
            next_variable,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "clauses",
    [
        (),
        "clauses",
        [()],
        [(0,)],
        [(True,)],
        [(1.0,)],
    ],
)
def test_append_blocker_requires_valid_mutable_clause_list(
    clauses: object,
) -> None:
    with pytest.raises(ValueError, match="clause"):
        append_position_blocker(
            clauses,  # type: ignore[arg-type]
            2,
            (0, 1),
            9,
        )


def test_order_11_blocker_has_reviewed_exact_size_and_literal_count() -> None:
    cnf = build_latin_base_cnf(11)
    clauses = list(cnf.clauses)
    before_clause_count = len(clauses)
    next_variable = append_position_blocker(
        clauses,
        11,
        tuple(range(11)),
        cnf.num_variables + 1,
    )
    added = clauses[before_clause_count:]

    assert next_variable == cnf.num_variables + 12
    assert len(added) == 133
    assert sum(map(len, added)) == 385
    assert added[-1] == tuple(range(cnf.num_variables + 1, next_variable))


@pytest.mark.parametrize("order", range(2, 6))
def test_blocker_matches_transversal_and_missing_symbol_semantics(
    order: int,
) -> None:
    square = cyclic_square(order)
    fixed = fixed_square_clauses(order, square)

    for position in permutations(range(order)):
        cnf = build_sat_master_cnf(order, (position,))
        raw = pycosat.solve(
            (*cnf.clauses, *fixed),
            vars=cnf.num_variables,
        )
        transversal = is_transversal(square, position)
        assert (raw == "UNSAT") is transversal
        if raw == "UNSAT":
            continue

        assert isinstance(raw, list)
        positive = {literal for literal in raw if literal > 0}
        selected = {
            square[row][position[row]]
            for row in range(order)
        }
        for symbol in range(order):
            missing_variable = cnf.base_variables + 1 + symbol
            assert (missing_variable in positive) is (symbol not in selected)


@pytest.mark.parametrize(
    "positions",
    [
        "positions",
        {(0, 1, 2)},
        {(0, 1, 2): "position"},
        iter(((0, 1, 2),)),
    ],
)
def test_master_builder_requires_outer_non_string_sequence(
    positions: object,
) -> None:
    with pytest.raises(ValueError, match="non-string sequence"):
        build_sat_master_cnf(3, positions)  # type: ignore[arg-type]


def test_master_builder_preserves_normalized_blocker_order() -> None:
    cnf = build_sat_master_cnf(3, [[2, 0, 1], (0, 1, 2)])
    assert cnf.positions == ((2, 0, 1), (0, 1, 2))
    assert cnf.blocker_count == 2
    assert cnf.num_variables == 27 + 2 * 3
    assert len(cnf.clauses) == cnf.base_clauses + 2 * (3**2 + 3 + 1)


def reconstruct_cnf(
    cnf: SatMasterCNF,
    **changes: object,
) -> SatMasterCNF:
    fields: dict[str, object] = {
        "order": cnf.order,
        "clauses": cnf.clauses,
        "num_variables": cnf.num_variables,
        "base_variables": cnf.base_variables,
        "base_clauses": cnf.base_clauses,
        "positions": cnf.positions,
    }
    fields.update(changes)
    return SatMasterCNF(**fields)  # type: ignore[arg-type]


@pytest.mark.parametrize("mutation", ["missing", "extra", "contradictory"])
def test_cnf_rejects_forged_base_clause_stream(mutation: str) -> None:
    cnf = build_latin_base_cnf(1)
    if mutation == "missing":
        forged = cnf.clauses[:-1]
    elif mutation == "extra":
        forged = (*cnf.clauses, (1,))
    else:
        forged = (*cnf.clauses[:-1], (-1,))

    with pytest.raises(
        ValueError,
        match="clause count|deterministic clause stream",
    ):
        reconstruct_cnf(cnf, clauses=forged)


def test_cnf_rejects_forged_reordered_clause_stream() -> None:
    cnf = build_latin_base_cnf(2)
    forged = (cnf.clauses[1], cnf.clauses[0], *cnf.clauses[2:])
    with pytest.raises(ValueError, match="deterministic clause stream"):
        reconstruct_cnf(cnf, clauses=forged)


def test_cnf_rejects_clauses_for_a_different_position() -> None:
    cnf = build_sat_master_cnf(2, ((0, 1),))
    with pytest.raises(ValueError, match="deterministic clause stream"):
        reconstruct_cnf(cnf, positions=((1, 0),))


def test_cnf_rejects_incorrect_base_clause_count() -> None:
    cnf = build_latin_base_cnf(2)
    with pytest.raises(ValueError, match="base_clauses"):
        reconstruct_cnf(cnf, base_clauses=cnf.base_clauses - 1)


def test_cnf_rejects_small_contradictory_forgery_that_could_fake_unsat() -> None:
    with pytest.raises(ValueError, match="clause count|deterministic clause stream"):
        SatMasterCNF(
            order=1,
            clauses=((1,), (-1,)),
            num_variables=1,
            base_variables=1,
            base_clauses=2,
            positions=(),
        )


def test_solve_revalidates_a_mutated_cnf_before_calling_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cnf = build_latin_base_cnf(1)
    cnf.__dict__["clauses"] = ((1,), (-1,))
    calls: list[object] = []

    def fake_solve(*args: object, **kwargs: object) -> str:
        calls.append((args, kwargs))
        return "UNSAT"

    monkeypatch.setattr(sat_master.pycosat, "solve", fake_solve)
    with pytest.raises(
        ValueError,
        match="clause count|deterministic clause stream",
    ):
        solve_sat_master(cnf)
    assert calls == []


def test_solve_rejects_a_constructor_bypassing_cnf_subclass_before_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ForgedSatMasterCNF(SatMasterCNF):
        def __post_init__(self) -> None:
            pass

    cnf = ForgedSatMasterCNF(
        order=1,
        clauses=((1,), (-1,)),
        num_variables=1,
        base_variables=1,
        base_clauses=2,
        positions=(),
    )
    calls: list[object] = []

    def fake_solve(*args: object, **kwargs: object) -> str:
        calls.append((args, kwargs))
        return "UNSAT"

    monkeypatch.setattr(sat_master.pycosat, "solve", fake_solve)
    with pytest.raises(ValueError, match="exact SatMasterCNF"):
        solve_sat_master(cnf)
    assert calls == []


def test_decode_rejects_a_sat_master_cnf_subclass() -> None:
    class ForgedSatMasterCNF(SatMasterCNF):
        def __post_init__(self) -> None:
            pass

    cnf = ForgedSatMasterCNF(
        order=1,
        clauses=((1,), (-1,)),
        num_variables=1,
        base_variables=1,
        base_clauses=2,
        positions=(),
    )
    with pytest.raises(ValueError, match="exact SatMasterCNF"):
        decode_latin_model(cnf, (1,))


@pytest.mark.parametrize(
    ("order", "expected_count"),
    [(1, 1), (2, 1), (3, 1), (4, 4)],
)
def test_all_base_models_equal_independent_reduced_latin_oracle(
    order: int,
    expected_count: int,
) -> None:
    cnf = build_latin_base_cnf(order)
    actual = {
        decode_latin_model(cnf, model)
        for model in pycosat.itersolve(
            cnf.clauses,
            vars=cnf.num_variables,
        )
    }
    expected = reduced_latin_oracle(order)
    assert len(expected) == expected_count
    assert actual == expected


def test_decode_accepts_a_complete_valid_model() -> None:
    cnf = build_latin_base_cnf(3)
    square = cyclic_square(3)
    model = complete_model_for_square(cnf, square)
    assert decode_latin_model(cnf, model) == square
    assert decode_latin_model(cnf, list(model)) == square


@pytest.mark.parametrize(
    "model",
    [
        "model",
        b"model",
        iter((1,)),
        (),
        (0,),
        (True,),
        (1.0,),
    ],
)
def test_decode_rejects_malformed_model_sequences(model: object) -> None:
    cnf = build_latin_base_cnf(1)
    with pytest.raises(ValueError, match="model|literal|assignment"):
        decode_latin_model(cnf, model)  # type: ignore[arg-type]


def test_decode_rejects_duplicate_contradictory_and_out_of_range_variables() -> None:
    cnf = build_latin_base_cnf(1)
    for model in ((1, 1), (1, -1), (2,)):
        with pytest.raises(ValueError, match="duplicate|above|range"):
            decode_latin_model(cnf, model)


def test_decode_rejects_missing_base_assignment_even_when_aux_is_present() -> None:
    cnf = build_sat_master_cnf(2, ((0, 1),))
    square = cyclic_square(2)
    full = complete_model_for_square(
        cnf,
        square,
        auxiliary_values=(False, False),
    )
    missing_base = tuple(literal for literal in full if abs(literal) != 8)
    with pytest.raises(ValueError, match="missing.*base"):
        decode_latin_model(cnf, missing_base)


def test_decode_independently_rejects_non_latin_or_non_reduced_assignments() -> None:
    cnf = build_latin_base_cnf(3)
    non_latin = (
        (0, 1, 2),
        (1, 2, 0),
        (1, 2, 0),
    )
    non_reduced = (
        (1, 2, 0),
        (2, 0, 1),
        (0, 1, 2),
    )
    for square in (non_latin, non_reduced):
        model = complete_model_for_square(cnf, square)
        with pytest.raises(ValueError, match="Latin|reduced"):
            decode_latin_model(cnf, model)


def test_decode_independently_rejects_a_satisfied_blocked_position() -> None:
    square = cyclic_square(3)
    position = (0, 1, 2)
    assert is_transversal(square, position)
    cnf = build_sat_master_cnf(3, (position,))
    model = complete_model_for_square(
        cnf,
        square,
        auxiliary_values=(False, False, False),
    )
    with pytest.raises(ValueError, match="blocked position"):
        decode_latin_model(cnf, model)


def test_solve_calls_pycosat_with_explicit_vars_and_optional_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cnf = build_latin_base_cnf(1)
    calls: list[tuple[object, object, dict[str, object]]] = []

    def fake_solve(
        clauses: object,
        *,
        vars: object,
        **kwargs: object,
    ) -> list[int]:
        calls.append((clauses, vars, kwargs))
        return [1]

    monkeypatch.setattr(sat_master.pycosat, "solve", fake_solve)

    unlimited = solve_sat_master(cnf)
    bounded = solve_sat_master(cnf, prop_limit=17)

    assert calls == [
        (cnf.clauses, cnf.num_variables, {}),
        (cnf.clauses, cnf.num_variables, {"prop_limit": 17}),
    ]
    for result in (unlimited, bounded):
        assert result.status == "SAT"
        assert result.square == ((0,),)
        assert result.elapsed_seconds >= 0.0
        assert result.num_variables == cnf.num_variables
        assert result.num_clauses == len(cnf.clauses)
        assert result.blocker_count == 0
        assert result.backend == "pycosat/PicoSAT"
        assert result.backend_version == pycosat.__version__
        assert result.is_mathematical_certificate is False


def test_solve_snapshots_validated_cnf_metadata_before_backend_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cnf = build_latin_base_cnf(1)
    validated_clauses = cnf.clauses

    def fake_solve(
        clauses: object,
        *,
        vars: object,
        **kwargs: object,
    ) -> str:
        assert clauses is validated_clauses
        assert vars == 1
        cnf.__dict__["clauses"] = ((1,),)
        cnf.__dict__["num_variables"] = 99
        cnf.__dict__["positions"] = ((0,),)
        return "UNSAT"

    monkeypatch.setattr(sat_master.pycosat, "solve", fake_solve)
    result = solve_sat_master(cnf)

    assert result.num_variables == 1
    assert result.num_clauses == 4
    assert result.blocker_count == 0


def test_solve_cannot_bypass_original_blocker_by_swapping_live_cnf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    square = cyclic_square(3)
    original_position = (0, 1, 2)
    replacement_position = (0, 2, 1)
    assert is_transversal(square, original_position)
    assert not is_transversal(square, replacement_position)
    cnf = build_sat_master_cnf(3, (original_position,))
    replacement = build_sat_master_cnf(3, (replacement_position,))
    original_clauses = cnf.clauses
    forged_model = list(
        complete_model_for_square(
            cnf,
            square,
            auxiliary_values=(False, False, False),
        )
    )

    def fake_solve(
        clauses: object,
        *,
        vars: object,
        **kwargs: object,
    ) -> list[int]:
        assert clauses is original_clauses
        assert vars == cnf.num_variables
        for name in (
            "order",
            "clauses",
            "num_variables",
            "base_variables",
            "base_clauses",
            "positions",
        ):
            cnf.__dict__[name] = getattr(replacement, name)
        return forged_model

    monkeypatch.setattr(sat_master.pycosat, "solve", fake_solve)
    with pytest.raises(ValueError, match="blocked position"):
        solve_sat_master(cnf)


def test_solve_keeps_valid_sat_result_when_live_cnf_gains_a_blocker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    square = cyclic_square(3)
    original_position = (0, 2, 1)
    replacement_position = (0, 1, 2)
    assert not is_transversal(square, original_position)
    assert is_transversal(square, replacement_position)
    cnf = build_sat_master_cnf(3, (original_position,))
    replacement = build_sat_master_cnf(3, (replacement_position,))
    original_clauses = cnf.clauses
    valid_model = list(
        complete_model_for_square(
            cnf,
            square,
            auxiliary_values=(False, True, True),
        )
    )

    def fake_solve(
        clauses: object,
        *,
        vars: object,
        **kwargs: object,
    ) -> list[int]:
        assert clauses is original_clauses
        assert vars == cnf.num_variables
        for name in (
            "order",
            "clauses",
            "num_variables",
            "base_variables",
            "base_clauses",
            "positions",
        ):
            cnf.__dict__[name] = getattr(replacement, name)
        return valid_model

    monkeypatch.setattr(sat_master.pycosat, "solve", fake_solve)
    result = solve_sat_master(cnf)

    assert result.status == "SAT"
    assert result.square == square
    assert result.blocker_count == 1


@pytest.mark.parametrize("prop_limit", [True, False, 0, -1, 1.0, "1"])
def test_solve_rejects_invalid_propagation_limit(prop_limit: object) -> None:
    with pytest.raises(ValueError, match="prop_limit"):
        solve_sat_master(
            build_latin_base_cnf(1),
            prop_limit=prop_limit,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("raw_status", ["UNSAT", "UNKNOWN"])
def test_solve_maps_non_sat_backend_status_without_claiming_proof(
    monkeypatch: pytest.MonkeyPatch,
    raw_status: str,
) -> None:
    cnf = build_latin_base_cnf(1)
    monkeypatch.setattr(
        sat_master.pycosat,
        "solve",
        lambda *args, **kwargs: raw_status,
    )
    result = solve_sat_master(cnf)
    assert result.status == raw_status
    assert result.square is None
    assert result.is_mathematical_certificate is False


def test_solve_does_not_reinterpret_a_malformed_sat_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cnf = build_latin_base_cnf(1)
    monkeypatch.setattr(sat_master.pycosat, "solve", lambda *args, **kwargs: [True])
    with pytest.raises(ValueError, match="literal"):
        solve_sat_master(cnf)


def test_solve_rejects_unexpected_backend_return(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cnf = build_latin_base_cnf(1)
    monkeypatch.setattr(
        sat_master.pycosat,
        "solve",
        lambda *args, **kwargs: "BROKEN",
    )
    with pytest.raises(RuntimeError, match="unexpected"):
        solve_sat_master(cnf)


@pytest.mark.parametrize(
    "elapsed_seconds",
    [float("nan"), float("inf"), float("-inf")],
)
def test_solve_result_rejects_non_finite_elapsed_time(
    elapsed_seconds: float,
) -> None:
    with pytest.raises(ValueError, match="finite"):
        SatMasterSolveResult(
            status="UNSAT",
            square=None,
            elapsed_seconds=elapsed_seconds,
            num_variables=1,
            num_clauses=4,
            blocker_count=0,
            backend="synthetic",
            backend_version="1",
            is_mathematical_certificate=False,
        )


def test_sat_solve_result_rejects_an_unchecked_non_latin_square() -> None:
    with pytest.raises(ValueError, match="Latin"):
        SatMasterSolveResult(
            status="SAT",
            square=((0, 0), (1, 1)),
            elapsed_seconds=0.0,
            num_variables=8,
            num_clauses=1,
            blocker_count=0,
            backend="synthetic",
            backend_version="1",
            is_mathematical_certificate=False,
        )


def test_sat_solve_result_rejects_a_latin_square_that_is_not_reduced() -> None:
    with pytest.raises(ValueError, match="reduced"):
        SatMasterSolveResult(
            status="SAT",
            square=((1, 0), (0, 1)),
            elapsed_seconds=0.0,
            num_variables=8,
            num_clauses=1,
            blocker_count=0,
            backend="synthetic",
            backend_version="1",
            is_mathematical_certificate=False,
        )


def test_sat_solve_result_snapshots_square_as_immutable_tuples() -> None:
    source = [[0]]
    result = SatMasterSolveResult(
        status="SAT",
        square=source,  # type: ignore[arg-type]
        elapsed_seconds=0.0,
        num_variables=1,
        num_clauses=4,
        blocker_count=0,
        backend="synthetic",
        backend_version="1",
        is_mathematical_certificate=False,
    )

    assert result.square == ((0,),)
    source[0][0] = 1
    assert result.square == ((0,),)


@pytest.mark.parametrize(
    ("field", "forgery"),
    [
        ("elapsed_seconds", float("nan")),
        ("is_mathematical_certificate", True),
        ("square", [[1]]),
    ],
)
def test_sat_solve_result_has_no_dict_tampering_path(
    field: str,
    forgery: object,
) -> None:
    result = SatMasterSolveResult(
        status="SAT",
        square=((0,),),
        elapsed_seconds=0.0,
        num_variables=1,
        num_clauses=4,
        blocker_count=0,
        backend="synthetic",
        backend_version="1",
        is_mathematical_certificate=False,
    )

    with pytest.raises(AttributeError):
        result.__dict__[field] = forgery
    assert result.elapsed_seconds == 0.0
    assert result.is_mathematical_certificate is False
    assert result.square == ((0,),)


def test_sat_solve_result_cannot_be_subclassed_to_skip_validation() -> None:
    with pytest.raises(TypeError, match="cannot be subclassed"):
        class ForgedSatMasterSolveResult(SatMasterSolveResult):
            def __post_init__(self) -> None:
                pass

        ForgedSatMasterSolveResult(
            status="UNSAT",
            square=None,
            elapsed_seconds=float("nan"),
            num_variables=1,
            num_clauses=4,
            blocker_count=0,
            backend="synthetic",
            backend_version="1",
            is_mathematical_certificate=True,
        )


def test_real_closed_order_3_master_is_backend_unsat_not_a_proof() -> None:
    square = cyclic_square(3)
    transversals = tuple(
        position
        for position in permutations(range(3))
        if is_transversal(square, position)
    )
    cnf = build_sat_master_cnf(3, transversals)
    start = perf_counter()
    result = solve_sat_master(cnf)
    assert perf_counter() - start < 5.0
    assert result.status == "UNSAT"
    assert result.square is None
    assert result.is_mathematical_certificate is False
