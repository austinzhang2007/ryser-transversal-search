#!/usr/bin/env python3
"""Deterministic reduced-Latin SAT master with exact position blockers.

PicoSAT is used only as a candidate-generating backend.  In particular, an
``UNSAT`` or ``UNKNOWN`` backend result is never a mathematical certificate.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations
from math import isfinite
from time import perf_counter
from typing import Literal

import pycosat

from latin_verifier import Square, require_latin


Clause = tuple[int, ...]
Position = tuple[int, ...]
SatMasterStatus = Literal["SAT", "UNSAT", "UNKNOWN"]


def _require_order(order: object) -> int:
    if type(order) is not int or order <= 0:
        raise ValueError("order must be a positive integer")
    return order


def _is_non_string_sequence(value: object) -> bool:
    return isinstance(value, Sequence) and not isinstance(
        value,
        (str, bytes, bytearray),
    )


def _normalize_position(order: int, position: object) -> Position:
    if not _is_non_string_sequence(position):
        raise ValueError("position must be a non-string sequence")
    normalized = tuple(position)
    if (
        len(normalized) != order
        or any(type(column) is not int for column in normalized)
        or tuple(sorted(normalized)) != tuple(range(order))
    ):
        raise ValueError(
            f"position must be a permutation of 0..{order - 1} "
            "using exact integers"
        )
    return normalized


def _validate_clause(
    clause: object,
    *,
    num_variables: int,
    context: str,
) -> None:
    if type(clause) is not tuple or not clause:
        raise ValueError(f"{context} clause must be a nonempty tuple")
    for literal in clause:
        if (
            type(literal) is not int
            or literal == 0
            or abs(literal) > num_variables
        ):
            raise ValueError(
                f"{context} clause literals must be exact nonzero integers "
                f"in ±1..±{num_variables}"
            )


@dataclass(frozen=True)
class SatMasterCNF:
    """A complete deterministic master CNF and its blocker provenance."""

    order: int
    clauses: tuple[Clause, ...]
    num_variables: int
    base_variables: int
    base_clauses: int
    positions: tuple[Position, ...]

    def __post_init__(self) -> None:
        _validate_sat_master_cnf_state(self)

    @property
    def blocker_count(self) -> int:
        return len(self.positions)


@dataclass(frozen=True, slots=True)
class _SatMasterCNFSnapshot:
    order: int
    clauses: tuple[Clause, ...]
    num_variables: int
    base_variables: int
    base_clauses: int
    positions: tuple[Position, ...]

    @property
    def blocker_count(self) -> int:
        return len(self.positions)


@dataclass(frozen=True, slots=True)
class SatMasterSolveResult:
    """Checked candidate data plus explicitly non-certifying backend status."""

    status: SatMasterStatus
    square: Square | None
    elapsed_seconds: float
    num_variables: int
    num_clauses: int
    blocker_count: int
    backend: str
    backend_version: str
    is_mathematical_certificate: bool

    def __init_subclass__(cls, **kwargs: object) -> None:
        raise TypeError("SatMasterSolveResult cannot be subclassed")

    def __post_init__(self) -> None:
        if self.status not in {"SAT", "UNSAT", "UNKNOWN"}:
            raise ValueError("invalid SAT master status")
        if self.status == "SAT" and self.square is None:
            raise ValueError("SAT result must contain a decoded square")
        if self.status != "SAT" and self.square is not None:
            raise ValueError("non-SAT result cannot contain a square")
        if (
            type(self.elapsed_seconds) is not float
            or not isfinite(self.elapsed_seconds)
            or self.elapsed_seconds < 0.0
        ):
            raise ValueError("elapsed_seconds must be a finite nonnegative float")
        if self.status == "SAT":
            if not _is_non_string_sequence(self.square) or any(
                not _is_non_string_sequence(row)
                for row in self.square
            ):
                raise ValueError("SAT square must be a non-string row sequence")
            square = require_latin(self.square)
            expected = tuple(range(len(square)))
            if square[0] != expected or tuple(row[0] for row in square) != expected:
                raise ValueError("SAT square must be reduced")
            object.__setattr__(self, "square", square)
        for name, value in (
            ("num_variables", self.num_variables),
            ("num_clauses", self.num_clauses),
            ("blocker_count", self.blocker_count),
        ):
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a nonnegative exact integer")
        if type(self.backend) is not str or not self.backend:
            raise ValueError("backend must be a nonempty string")
        if type(self.backend_version) is not str or not self.backend_version:
            raise ValueError("backend_version must be a nonempty string")
        if self.is_mathematical_certificate is not False:
            raise ValueError(
                "PicoSAT master results are not mathematical certificates"
            )


def cell_variable(
    order: int,
    row: int,
    column: int,
    symbol: int,
) -> int:
    """Return the one-based variable for a cell-symbol triple."""

    order = _require_order(order)
    for name, coordinate in (
        ("row", row),
        ("column", column),
        ("symbol", symbol),
    ):
        if type(coordinate) is not int or not 0 <= coordinate < order:
            raise ValueError(
                f"{name} must be an exact integer in range 0..{order - 1}"
            )
    return 1 + (row * order + column) * order + symbol


def _exactly_one(variables: tuple[int, ...]) -> list[Clause]:
    return [
        variables,
        *[
            (-left, -right)
            for left, right in combinations(variables, 2)
        ],
    ]


def _deterministic_base_clauses(order: int) -> tuple[Clause, ...]:
    clauses: list[Clause] = []

    for row in range(order):
        for column in range(order):
            clauses.extend(
                _exactly_one(
                    tuple(
                        cell_variable(order, row, column, symbol)
                        for symbol in range(order)
                    )
                )
            )

    for row in range(order):
        for symbol in range(order):
            clauses.extend(
                _exactly_one(
                    tuple(
                        cell_variable(order, row, column, symbol)
                        for column in range(order)
                    )
                )
            )

    for column in range(order):
        for symbol in range(order):
            clauses.extend(
                _exactly_one(
                    tuple(
                        cell_variable(order, row, column, symbol)
                        for row in range(order)
                    )
                )
            )

    seen_reduction_units: set[Clause] = set()
    for unit in (
        *( (cell_variable(order, 0, column, column),) for column in range(order)),
        *( (cell_variable(order, row, 0, row),) for row in range(order)),
    ):
        if unit not in seen_reduction_units:
            seen_reduction_units.add(unit)
            clauses.append(unit)
    return tuple(clauses)


def build_latin_base_cnf(order: int) -> SatMasterCNF:
    """Build the deterministic reduced-Latin base encoding."""

    order = _require_order(order)
    base_variables = order**3
    clauses = _deterministic_base_clauses(order)
    return SatMasterCNF(
        order=order,
        clauses=clauses,
        num_variables=base_variables,
        base_variables=base_variables,
        base_clauses=len(clauses),
        positions=(),
    )


def _append_normalized_position_blocker(
    clauses: list[Clause],
    order: int,
    position: Position,
    next_variable: int,
) -> int:
    missing_variables = tuple(
        range(next_variable, next_variable + order)
    )
    for symbol, missing in enumerate(missing_variables):
        selected_symbol_variables = tuple(
            cell_variable(order, row, position[row], symbol)
            for row in range(order)
        )
        clauses.extend(
            (-missing, -selected)
            for selected in selected_symbol_variables
        )
        clauses.append((missing, *selected_symbol_variables))
    clauses.append(missing_variables)
    return next_variable + order


def append_position_blocker(
    clauses: list[Clause],
    order: int,
    position: Sequence[int],
    next_variable: int,
) -> int:
    """Append one exact missing-symbol blocker and return the next free id."""

    order = _require_order(order)
    if type(clauses) is not list:
        raise ValueError("clauses must be a mutable clause list")
    if (
        type(next_variable) is not int
        or next_variable <= order**3
    ):
        raise ValueError(
            "next_variable must be an exact integer above all base variables"
        )
    for clause in clauses:
        _validate_clause(
            clause,
            num_variables=next_variable - 1,
            context="existing",
        )
    expected_next_variable = 1 + max(
        order**3,
        *(abs(literal) for clause in clauses for literal in clause),
    )
    if next_variable != expected_next_variable:
        raise ValueError(
            "next_variable must be exactly one above every existing variable"
        )
    normalized = _normalize_position(order, position)
    return _append_normalized_position_blocker(
        clauses,
        order,
        normalized,
        next_variable,
    )


def build_sat_master_cnf(
    order: int,
    positions: Sequence[Sequence[int]],
) -> SatMasterCNF:
    """Build the complete master in stable supplied blocker order."""

    order = _require_order(order)
    if not _is_non_string_sequence(positions):
        raise ValueError("positions must be a non-string sequence")
    normalized_positions = tuple(
        _normalize_position(order, position)
        for position in positions
    )

    base = build_latin_base_cnf(order)
    clauses = list(base.clauses)
    next_variable = base.num_variables + 1
    for position in normalized_positions:
        next_variable = _append_normalized_position_blocker(
            clauses,
            order,
            position,
            next_variable,
        )

    return SatMasterCNF(
        order=order,
        clauses=tuple(clauses),
        num_variables=next_variable - 1,
        base_variables=base.base_variables,
        base_clauses=base.base_clauses,
        positions=normalized_positions,
    )


def _validate_sat_master_cnf_state(
    cnf: SatMasterCNF | _SatMasterCNFSnapshot,
) -> None:
    order = _require_order(cnf.order)
    if type(cnf.clauses) is not tuple:
        raise ValueError("clauses must be a tuple of Clause tuples")
    if type(cnf.positions) is not tuple:
        raise ValueError("positions must be a tuple")
    if (
        type(cnf.num_variables) is not int
        or type(cnf.base_variables) is not int
        or type(cnf.base_clauses) is not int
    ):
        raise ValueError("CNF counts must be exact integers")
    if cnf.base_variables != order**3:
        raise ValueError("base_variables must equal order**3")
    expected_base_clauses = _deterministic_base_clauses(order)
    if cnf.base_clauses != len(expected_base_clauses):
        raise ValueError(
            "base_clauses must equal the deterministic base clause count"
        )
    if cnf.num_variables != cnf.base_variables + order * len(cnf.positions):
        raise ValueError(
            "num_variables must equal base variables plus blocker auxiliaries"
        )
    normalized_positions = tuple(
        _normalize_position(order, position)
        for position in cnf.positions
    )
    if cnf.positions != normalized_positions:
        raise ValueError("positions must contain normalized tuples")
    expected_clause_count = len(expected_base_clauses) + len(
        normalized_positions
    ) * (order**2 + order + 1)
    if len(cnf.clauses) != expected_clause_count:
        raise ValueError("clause count does not match deterministic CNF")
    for clause in cnf.clauses:
        _validate_clause(
            clause,
            num_variables=cnf.num_variables,
            context="CNF",
        )
    expected_clauses = list(expected_base_clauses)
    next_variable = cnf.base_variables + 1
    for position in normalized_positions:
        next_variable = _append_normalized_position_blocker(
            expected_clauses,
            order,
            position,
            next_variable,
        )
    if cnf.clauses != tuple(expected_clauses):
        raise ValueError("clauses must equal the deterministic clause stream")


def _snapshot_sat_master_cnf(cnf: object) -> _SatMasterCNFSnapshot:
    if type(cnf) is not SatMasterCNF:
        raise ValueError("cnf must be an exact SatMasterCNF")
    snapshot = _SatMasterCNFSnapshot(
        order=cnf.order,
        clauses=cnf.clauses,
        num_variables=cnf.num_variables,
        base_variables=cnf.base_variables,
        base_clauses=cnf.base_clauses,
        positions=cnf.positions,
    )
    _validate_sat_master_cnf_state(snapshot)
    return snapshot


def decode_latin_model(
    cnf: SatMasterCNF,
    model: Sequence[int],
) -> Square:
    """Strictly decode and independently validate a PicoSAT model."""

    snapshot = _snapshot_sat_master_cnf(cnf)
    return _decode_latin_model_snapshot(snapshot, model)


def _decode_latin_model_snapshot(
    cnf: _SatMasterCNFSnapshot,
    model: Sequence[int],
) -> Square:
    if not _is_non_string_sequence(model):
        raise ValueError("model must be a non-string sequence")

    assignments: dict[int, bool] = {}
    for literal in model:
        if type(literal) is not int or literal == 0:
            raise ValueError("model literal must be an exact nonzero integer")
        variable = abs(literal)
        if variable > cnf.num_variables:
            raise ValueError(
                f"model variable {variable} is above num_variables "
                f"{cnf.num_variables}"
            )
        if variable in assignments:
            raise ValueError(f"duplicate assignment for variable {variable}")
        assignments[variable] = literal > 0

    missing_base = tuple(
        variable
        for variable in range(1, cnf.base_variables + 1)
        if variable not in assignments
    )
    if missing_base:
        raise ValueError(
            f"model is missing assignments for {len(missing_base)} base variables"
        )

    rows: list[tuple[int, ...]] = []
    for row in range(cnf.order):
        decoded_row: list[int] = []
        for column in range(cnf.order):
            positive_symbols = tuple(
                symbol
                for symbol in range(cnf.order)
                if assignments[
                    cell_variable(cnf.order, row, column, symbol)
                ]
            )
            if len(positive_symbols) != 1:
                raise ValueError(
                    f"cell ({row}, {column}) has "
                    f"{len(positive_symbols)} positive symbols"
                )
            decoded_row.append(positive_symbols[0])
        rows.append(tuple(decoded_row))

    square = require_latin(rows)
    expected = tuple(range(cnf.order))
    if square[0] != expected:
        raise ValueError("decoded Latin square is not reduced in its first row")
    if tuple(row[0] for row in square) != expected:
        raise ValueError(
            "decoded Latin square is not reduced in its first column"
        )

    for position in cnf.positions:
        selected_symbols = {
            square[row][position[row]]
            for row in range(cnf.order)
        }
        if len(selected_symbols) == cnf.order:
            raise ValueError(
                f"decoded square satisfies blocked position {position}"
            )
    return square


def solve_sat_master(
    cnf: SatMasterCNF,
    *,
    prop_limit: int | None = None,
) -> SatMasterSolveResult:
    """Run bounded PicoSAT and check any returned candidate independently."""

    snapshot = _snapshot_sat_master_cnf(cnf)
    if prop_limit is not None and (
        type(prop_limit) is not int or prop_limit <= 0
    ):
        raise ValueError("prop_limit must be a positive exact integer or None")

    start = perf_counter()
    raw = pycosat.solve(
        snapshot.clauses,
        vars=snapshot.num_variables,
        **({} if prop_limit is None else {"prop_limit": prop_limit}),
    )
    elapsed_seconds = float(perf_counter() - start)

    if type(raw) is list:
        status: SatMasterStatus = "SAT"
        square = _decode_latin_model_snapshot(snapshot, raw)
    elif raw == "UNSAT":
        status = "UNSAT"
        square = None
    elif raw == "UNKNOWN":
        status = "UNKNOWN"
        square = None
    else:
        raise RuntimeError(f"unexpected pycosat result: {raw!r}")

    return SatMasterSolveResult(
        status=status,
        square=square,
        elapsed_seconds=elapsed_seconds,
        num_variables=snapshot.num_variables,
        num_clauses=len(snapshot.clauses),
        blocker_count=snapshot.blocker_count,
        backend="pycosat/PicoSAT",
        backend_version=pycosat.__version__,
        is_mathematical_certificate=False,
    )
