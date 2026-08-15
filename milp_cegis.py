#!/usr/bin/env python3
"""Sparse SciPy/HiGHS one-hot MILP master for transversal CEGIS.

HiGHS is used only to generate candidate reduced Latin squares.  In
particular, a HiGHS ``infeasible`` status is retained as a backend status and
is never promoted to a mathematical certificate.
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import random
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, Mapping, Sequence

import numpy as np
import scipy
from scipy import sparse
from scipy.optimize import Bounds, LinearConstraint, milp

from latin_generators import square_sha256
from latin_verifier import Square, format_square, require_latin, validate_latin
from provenance import build_provenance
from transversal_counter import count_transversals
from transversal_sat import solve_transversal, validate_witness


_INTEGRAL_TOLERANCE = 1.0e-6
_DEFAULT_OBJECTIVE_SEED = 2026072504


@dataclass(frozen=True)
class MilpModel:
    """A fully materialized sparse MILP and its variable layout."""

    order: int
    blockers: tuple[tuple[int, ...], ...]
    objective_seed: int
    objective_mode: Literal["random", "feasibility", "target"]
    target_square: Square | None
    objective: np.ndarray
    integrality: np.ndarray
    bounds: Bounds
    constraints: LinearConstraint
    x_variable_count: int
    variable_count: int

    def x_index(self, row: int, column: int, symbol: int) -> int:
        if not (
            0 <= row < self.order
            and 0 <= column < self.order
            and 0 <= symbol < self.order
        ):
            raise IndexError("x variable coordinate is outside the model")
        return (row * self.order + column) * self.order + symbol

    def missing_index(self, blocker: int, symbol: int) -> int:
        if not (
            0 <= blocker < len(self.blockers)
            and 0 <= symbol < self.order
        ):
            raise IndexError("missing variable coordinate is outside the model")
        return self.x_variable_count + blocker * self.order + symbol


@dataclass(frozen=True)
class MilpSolveResult:
    """One SciPy/HiGHS invocation and any independently checked candidate."""

    status: str
    square: Square | None
    objective_seed: int
    objective_value: float | None
    backend_status_code: int
    backend_message: str
    solver: dict
    is_mathematical_certificate: bool = False


@dataclass(frozen=True)
class MilpCegisResult:
    order: int
    objective_seed: int
    max_blockers: int
    completed_iterations: int
    status: str
    best_count: int | None
    best_square: Square | None
    initial_blockers: tuple[tuple[int, ...], ...]
    blockers: tuple[tuple[int, ...], ...]
    history: tuple[dict, ...]
    elapsed_seconds: float
    dependencies: dict[str, str]
    configuration: dict
    provenance: dict


def _validate_order(order: int) -> int:
    if type(order) is not int or order <= 0:
        raise ValueError("order must be a positive integer")
    return order


def _validate_objective_seed(objective_seed: int) -> int:
    if type(objective_seed) is not int:
        raise ValueError("objective_seed must be an integer")
    return objective_seed


def _validate_objective_mode(
    objective_mode: object,
) -> Literal["random", "feasibility", "target"]:
    if objective_mode == "random":
        return "random"
    if objective_mode == "feasibility":
        return "feasibility"
    if objective_mode == "target":
        return "target"
    raise ValueError(
        "objective_mode must be 'random', 'feasibility', or 'target'"
    )


def _validate_target_square(
    order: int,
    objective_mode: str,
    target_square: Sequence[Sequence[int]] | None,
) -> Square | None:
    if objective_mode != "target":
        if target_square is not None:
            raise ValueError(
                "target_square is only valid when objective_mode='target'"
            )
        return None
    if target_square is None:
        raise ValueError("target_square is required for target objective mode")
    try:
        target = require_latin(target_square)
    except ValueError as exc:
        raise ValueError("target_square must be a reduced Latin square") from exc
    expected = tuple(range(order))
    if (
        len(target) != order
        or target[0] != expected
        or tuple(row[0] for row in target) != expected
    ):
        raise ValueError("target_square must be a reduced Latin square")
    return target


def _validate_blocker(
    order: int,
    raw_blocker: Sequence[int],
) -> tuple[int, ...]:
    try:
        blocker = tuple(raw_blocker)
    except TypeError as exc:
        raise ValueError(
            f"position blocker must be a permutation of 0..{order - 1}"
        ) from exc
    if (
        len(blocker) != order
        or any(type(column) is not int for column in blocker)
        or sorted(blocker) != list(range(order))
    ):
        raise ValueError(
            f"position blocker must be a permutation of 0..{order - 1}"
        )
    return blocker


def _validate_blockers(
    order: int,
    blockers: Sequence[Sequence[int]],
) -> tuple[tuple[int, ...], ...]:
    try:
        raw_blockers = tuple(blockers)
    except TypeError as exc:
        raise ValueError("position blockers must be a sequence") from exc
    return tuple(_validate_blocker(order, blocker) for blocker in raw_blockers)


def _position_is_blocked(
    square: Sequence[Sequence[int]],
    blocker: Sequence[int],
) -> bool:
    order = len(square)
    normalized = _validate_blocker(order, blocker)
    symbols = {
        square[row][normalized[row]]
        for row in range(order)
    }
    return len(symbols) < order


def build_milp(
    order: int,
    blockers: Sequence[Sequence[int]],
    objective_seed: int,
    *,
    objective_mode: Literal["random", "feasibility", "target"] = "random",
    target_square: Sequence[Sequence[int]] | None = None,
) -> MilpModel:
    """Build a reduced Latin-square MILP with immutable position blockers."""

    order = _validate_order(order)
    objective_seed = _validate_objective_seed(objective_seed)
    objective_mode = _validate_objective_mode(objective_mode)
    target = _validate_target_square(order, objective_mode, target_square)
    normalized_blockers = _validate_blockers(order, blockers)

    x_variable_count = order**3
    variable_count = x_variable_count + len(normalized_blockers) * order

    def x_index(row: int, column: int, symbol: int) -> int:
        return (row * order + column) * order + symbol

    def missing_index(blocker: int, symbol: int) -> int:
        return x_variable_count + blocker * order + symbol

    if objective_mode == "random":
        # Python's Random provides a stable, explicit seed-to-objective mapping.
        objective_rng = random.Random(objective_seed)
        objective = np.fromiter(
            (
                objective_rng.randrange(1, 1_000_001)
                for _ in range(variable_count)
            ),
            dtype=np.float64,
            count=variable_count,
        )
    elif objective_mode == "feasibility":
        objective = np.zeros(variable_count, dtype=np.float64)
    else:
        assert target is not None
        objective = np.zeros(variable_count, dtype=np.float64)
        for row in range(order):
            for column in range(order):
                objective[x_index(row, column, target[row][column])] = -1.0
    integrality = np.zeros(variable_count, dtype=np.uint8)
    integrality[:x_variable_count] = 1

    lower_bounds = np.zeros(variable_count, dtype=np.float64)
    upper_bounds = np.ones(variable_count, dtype=np.float64)

    # Safe reduced normalization: first row and first column are 0..n-1.
    for column in range(order):
        for symbol in range(order):
            index = x_index(0, column, symbol)
            fixed = float(symbol == column)
            lower_bounds[index] = fixed
            upper_bounds[index] = fixed
    for row in range(order):
        for symbol in range(order):
            index = x_index(row, 0, symbol)
            fixed = float(symbol == row)
            lower_bounds[index] = fixed
            upper_bounds[index] = fixed

    matrix_rows: list[int] = []
    matrix_columns: list[int] = []
    matrix_values: list[float] = []
    constraint_lower: list[float] = []
    constraint_upper: list[float] = []

    def add_constraint(
        terms: Sequence[tuple[int, float]],
        lower: float,
        upper: float,
    ) -> None:
        constraint = len(constraint_lower)
        for variable, coefficient in terms:
            matrix_rows.append(constraint)
            matrix_columns.append(variable)
            matrix_values.append(coefficient)
        constraint_lower.append(lower)
        constraint_upper.append(upper)

    # Exactly one symbol per cell.
    for row in range(order):
        for column in range(order):
            add_constraint(
                tuple(
                    (x_index(row, column, symbol), 1.0)
                    for symbol in range(order)
                ),
                1.0,
                1.0,
            )

    # Each symbol appears exactly once in each row.
    for row in range(order):
        for symbol in range(order):
            add_constraint(
                tuple(
                    (x_index(row, column, symbol), 1.0)
                    for column in range(order)
                ),
                1.0,
                1.0,
            )

    # Each symbol appears exactly once in each column.
    for column in range(order):
        for symbol in range(order):
            add_constraint(
                tuple(
                    (x_index(row, column, symbol), 1.0)
                    for row in range(order)
                ),
                1.0,
                1.0,
            )

    # A blocker is satisfied when at least one symbol is missing from its
    # selected positions.  If missing[b,s] is 1, every selected x[...,s]
    # must be 0; if s occurs, its corresponding missing variable is forced 0.
    for blocker_index, blocker in enumerate(normalized_blockers):
        for symbol in range(order):
            missing = missing_index(blocker_index, symbol)
            for row, column in enumerate(blocker):
                add_constraint(
                    (
                        (missing, 1.0),
                        (x_index(row, column, symbol), 1.0),
                    ),
                    -np.inf,
                    1.0,
                )
        add_constraint(
            tuple(
                (missing_index(blocker_index, symbol), 1.0)
                for symbol in range(order)
            ),
            1.0,
            np.inf,
        )

    constraint_matrix = sparse.coo_matrix(
        (
            np.asarray(matrix_values, dtype=np.float64),
            (
                np.asarray(matrix_rows, dtype=np.int32),
                np.asarray(matrix_columns, dtype=np.int32),
            ),
        ),
        shape=(len(constraint_lower), variable_count),
        dtype=np.float64,
    ).tocsr()

    return MilpModel(
        order=order,
        blockers=normalized_blockers,
        objective_seed=objective_seed,
        objective_mode=objective_mode,
        target_square=target,
        objective=objective,
        integrality=integrality,
        bounds=Bounds(lower_bounds, upper_bounds),
        constraints=LinearConstraint(
            constraint_matrix,
            np.asarray(constraint_lower, dtype=np.float64),
            np.asarray(constraint_upper, dtype=np.float64),
        ),
        x_variable_count=x_variable_count,
        variable_count=variable_count,
    )


def _validated_positive_float(name: str, value: float | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a positive finite number")
    converted = float(value)
    if not math.isfinite(converted) or converted <= 0.0:
        raise ValueError(f"{name} must be a positive finite number")
    return converted


def _validated_node_limit(node_limit: int | None) -> int | None:
    if node_limit is None:
        return None
    if type(node_limit) is not int or node_limit <= 0:
        raise ValueError("node_limit must be a positive integer")
    return node_limit


def _validated_gap(mip_rel_gap: float | None) -> float | None:
    if mip_rel_gap is None:
        return None
    if isinstance(mip_rel_gap, bool) or not isinstance(
        mip_rel_gap, (int, float)
    ):
        raise ValueError("mip_rel_gap must be a nonnegative finite number")
    converted = float(mip_rel_gap)
    if not math.isfinite(converted) or converted < 0.0:
        raise ValueError("mip_rel_gap must be a nonnegative finite number")
    return converted


def _normalized_solver_options(
    solver_options: Mapping[str, object] | None,
) -> dict[str, object]:
    if solver_options is None:
        return {}
    try:
        raw_options = dict(solver_options)
    except (TypeError, ValueError) as exc:
        raise ValueError("solver_options must be a JSON object") from exc
    if any(type(key) is not str for key in raw_options):
        raise ValueError("solver_options must be a JSON object with string keys")
    try:
        serialized = json.dumps(
            raw_options,
            sort_keys=True,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("solver_options must be JSON serializable") from exc
    normalized = json.loads(serialized)
    if not isinstance(normalized, dict):
        raise ValueError("solver_options must be a JSON object")
    return normalized


def _solver_configuration(
    *,
    objective_mode: Literal["random", "feasibility", "target"],
    time_limit: float | None,
    node_limit: int | None,
    mip_rel_gap: float | None,
    solver_options: Mapping[str, object] | None,
) -> tuple[dict, dict[str, object]]:
    normalized_options = _normalized_solver_options(solver_options)
    effective_options = dict(normalized_options)
    if time_limit is not None:
        effective_options["time_limit"] = time_limit
    if node_limit is not None:
        effective_options["node_limit"] = node_limit
    if mip_rel_gap is not None:
        effective_options["mip_rel_gap"] = mip_rel_gap
    configuration = {
        "objective_mode": objective_mode,
        "time_limit": time_limit,
        "node_limit": node_limit,
        "mip_rel_gap": mip_rel_gap,
        "solver_options": normalized_options,
        "effective_solver_options": effective_options,
    }
    return configuration, effective_options


def _decode_square(model: MilpModel, values: Sequence[float]) -> Square:
    try:
        vector = np.asarray(values, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("HiGHS returned a malformed candidate vector") from exc
    if vector.shape != (model.variable_count,) or not np.all(np.isfinite(vector)):
        raise RuntimeError("HiGHS returned a malformed candidate vector")
    outside_bounds = np.flatnonzero(
        (vector < -_INTEGRAL_TOLERANCE)
        | (vector > 1.0 + _INTEGRAL_TOLERANCE)
    )
    if outside_bounds.size:
        invalid = int(outside_bounds[0])
        raise RuntimeError(
            "HiGHS candidate variable "
            f"{invalid} has value {vector[invalid]!r} outside [0, 1] "
            f"with tolerance {_INTEGRAL_TOLERANCE:g}"
        )
    x_vector = vector[: model.x_variable_count]
    distance_from_binary = np.minimum(
        np.abs(x_vector), np.abs(x_vector - 1.0)
    )
    fractional = np.flatnonzero(
        distance_from_binary > _INTEGRAL_TOLERANCE
    )
    if fractional.size:
        invalid = int(fractional[0])
        raise RuntimeError(
            "HiGHS candidate binary variable "
            f"{invalid} has value {vector[invalid]!r} outside tolerance "
            f"{_INTEGRAL_TOLERANCE:g}"
        )

    rows: list[tuple[int, ...]] = []
    for row in range(model.order):
        decoded_row: list[int] = []
        for column in range(model.order):
            start = model.x_index(row, column, 0)
            cell = vector[start : start + model.order]
            symbol = int(np.argmax(cell))
            if (
                cell[symbol] < 1.0 - _INTEGRAL_TOLERANCE
                or np.any(
                    np.delete(cell, symbol) > _INTEGRAL_TOLERANCE
                )
            ):
                raise RuntimeError(
                    "HiGHS candidate violates binary one-hot tolerance "
                    f"{_INTEGRAL_TOLERANCE:g} at ({row}, {column})"
                )
            decoded_row.append(symbol)
        rows.append(tuple(decoded_row))
    square = tuple(rows)

    validation = validate_latin(square)
    if not validation.is_latin:
        raise RuntimeError(
            "HiGHS candidate is not Latin after numerical decoding: "
            + "; ".join(validation.errors)
        )
    expected = tuple(range(model.order))
    if square[0] != expected or tuple(row[0] for row in square) != expected:
        raise RuntimeError("HiGHS candidate violates reduced normalization")
    if not all(
        _position_is_blocked(square, blocker)
        for blocker in model.blockers
    ):
        raise RuntimeError("HiGHS candidate violates a position blocker")
    return square


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    converted = float(value)
    return converted if math.isfinite(converted) else None


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    return int(value)


def _status_name(status_code: int) -> str:
    return {
        0: "OPTIMAL",
        1: "LIMIT_REACHED",
        2: "INFEASIBLE",
        3: "UNBOUNDED",
        4: "SOLVER_ERROR",
    }.get(status_code, "UNKNOWN_STATUS")


def solve_milp_master(
    order: int,
    blockers: Sequence[Sequence[int]] = (),
    objective_seed: int = _DEFAULT_OBJECTIVE_SEED,
    *,
    objective_mode: Literal["random", "feasibility", "target"] = "random",
    target_square: Sequence[Sequence[int]] | None = None,
    time_limit: float | None = None,
    node_limit: int | None = None,
    mip_rel_gap: float | None = None,
    solver_options: Mapping[str, object] | None = None,
) -> MilpSolveResult:
    """Solve one master model and validate any returned candidate.

    Input and blocker validation happens before :func:`scipy.optimize.milp` is
    called.  Status ``INFEASIBLE`` means only that the current HiGHS backend
    reported infeasibility for this floating-point MILP instance.
    """

    model = build_milp(
        order,
        blockers,
        objective_seed,
        objective_mode=objective_mode,
        target_square=target_square,
    )
    time_limit = _validated_positive_float("time_limit", time_limit)
    node_limit = _validated_node_limit(node_limit)
    mip_rel_gap = _validated_gap(mip_rel_gap)
    configuration, options = _solver_configuration(
        objective_mode=model.objective_mode,
        time_limit=time_limit,
        node_limit=node_limit,
        mip_rel_gap=mip_rel_gap,
        solver_options=solver_options,
    )

    raw_result = milp(
        c=model.objective,
        integrality=model.integrality,
        bounds=model.bounds,
        constraints=model.constraints,
        options=dict(options) if options else None,
    )
    status_code = int(raw_result.status)
    status = _status_name(status_code)
    raw_vector = getattr(raw_result, "x", None)
    square: Square | None = None
    incumbent_rejection: str | None = None
    if status_code in (0, 1) and raw_vector is not None:
        try:
            square = _decode_square(model, raw_vector)
        except RuntimeError as exc:
            if status_code == 0:
                raise
            incumbent_rejection = str(exc)
    if status_code == 0 and square is None:
        raise RuntimeError("HiGHS reported optimal without returning a solution")

    objective_value = _optional_float(getattr(raw_result, "fun", None))
    backend_message = str(getattr(raw_result, "message", ""))
    metadata = {
        "backend": "scipy.optimize.milp/HiGHS",
        "scipy_version": scipy.__version__,
        "status": status,
        "status_code": status_code,
        "message": backend_message,
        "success": bool(getattr(raw_result, "success", False)),
        "solution_available": square is not None,
        "objective_value": objective_value,
        "mip_node_count": _optional_int(
            getattr(raw_result, "mip_node_count", None)
        ),
        "mip_gap": _optional_float(getattr(raw_result, "mip_gap", None)),
        "mip_dual_bound": _optional_float(
            getattr(raw_result, "mip_dual_bound", None)
        ),
        "objective_mode": model.objective_mode,
        "target_square_sha256": (
            None
            if model.target_square is None
            else square_sha256(model.target_square)
        ),
        "integrality_tolerance_used_for_decode": _INTEGRAL_TOLERANCE,
        "configuration": configuration,
        "incumbent_rejection": incumbent_rejection,
        "carried_vector_ignored": (
            raw_vector is not None and status_code not in (0, 1)
        ),
        "backend_infeasible_status_only": status_code == 2,
    }
    return MilpSolveResult(
        status=status,
        square=square,
        objective_seed=model.objective_seed,
        objective_value=objective_value,
        backend_status_code=status_code,
        backend_message=backend_message,
        solver=metadata,
        is_mathematical_certificate=False,
    )


def _dependencies() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "highs_backend": "bundled with scipy.optimize.milp",
    }


def _default_provenance_command(
    *,
    order: int,
    max_blockers: int,
    objective_seed: int,
    objective_mode: Literal["random", "feasibility"],
) -> list[str]:
    return [
        sys.executable,
        str(Path(__file__).resolve()),
        "--order",
        str(order),
        "--max-blockers",
        str(max_blockers),
        "--objective-seed",
        str(objective_seed),
        "--objective-mode",
        objective_mode,
    ]


def run_milp_cegis(
    *,
    order: int = 11,
    max_blockers: int = 300,
    objective_seed: int = _DEFAULT_OBJECTIVE_SEED,
    objective_mode: Literal["random", "feasibility"] = "random",
    blockers: Sequence[Sequence[int]] = (),
    time_limit: float | None = None,
    node_limit: int | None = None,
    mip_rel_gap: float | None = None,
    solver_options: Mapping[str, object] | None = None,
    provenance_command: Sequence[str] | None = None,
) -> MilpCegisResult:
    """Run verified MILP CEGIS until a configured or backend stop condition."""

    order = _validate_order(order)
    objective_seed = _validate_objective_seed(objective_seed)
    objective_mode = _validate_objective_mode(objective_mode)
    if type(max_blockers) is not int or max_blockers <= 0:
        raise ValueError("max_blockers must be a positive integer")
    normalized_blockers = list(_validate_blockers(order, blockers))
    initial_blockers = tuple(normalized_blockers)
    if len(normalized_blockers) > max_blockers:
        raise ValueError("initial blockers exceed max_blockers")

    # Validate resource options before starting or building provenance.
    time_limit = _validated_positive_float("time_limit", time_limit)
    node_limit = _validated_node_limit(node_limit)
    mip_rel_gap = _validated_gap(mip_rel_gap)
    normalized_solver_options = _normalized_solver_options(solver_options)
    configuration = {
        "order": order,
        "max_blockers": max_blockers,
        "objective_seed": objective_seed,
        "objective_mode": objective_mode,
        "initial_blockers": [
            list(blocker) for blocker in initial_blockers
        ],
        "time_limit": time_limit,
        "node_limit": node_limit,
        "mip_rel_gap": mip_rel_gap,
        "solver_options": normalized_solver_options,
    }

    history: list[dict] = []
    best_square: Square | None = None
    best_count: int | None = None
    completed_iterations = 0
    status = "BLOCKER_LIMIT"
    started = time.perf_counter()

    while len(normalized_blockers) < max_blockers:
        current_seed = objective_seed + completed_iterations
        master = solve_milp_master(
            order,
            tuple(normalized_blockers),
            current_seed,
            objective_mode=objective_mode,
            time_limit=time_limit,
            node_limit=node_limit,
            mip_rel_gap=mip_rel_gap,
            solver_options=normalized_solver_options,
        )
        base_entry = {
            "iteration": completed_iterations + 1,
            "blockers_before": len(normalized_blockers),
            "objective_seed": current_seed,
            "solver": master.solver,
        }
        if master.square is None:
            history.append(base_entry)
            if master.status == "INFEASIBLE":
                status = "BACKEND_INFEASIBLE"
            elif master.status == "LIMIT_REACHED":
                status = "BACKEND_LIMIT_REACHED"
            else:
                status = "BACKEND_FAILURE"
            break

        square = master.square
        validation = validate_latin(square)
        if not validation.is_latin:
            raise AssertionError("MILP master candidate failed Latin validation")
        if not all(
            _position_is_blocked(square, blocker)
            for blocker in normalized_blockers
        ):
            raise AssertionError("MILP master candidate failed blocker validation")

        exact_count = count_transversals(square)
        sat_result = solve_transversal(square)
        completed_iterations += 1
        if best_count is None or exact_count < best_count:
            best_count = exact_count
            best_square = square

        entry = {
            **base_entry,
            "sha256": square_sha256(square),
            "exact_transversal_count": exact_count,
            "sat_status": sat_result.status,
            "sat_decisions": sat_result.decisions,
            "sat_propagations": sat_result.propagations,
            "sat_proof_clauses": sat_result.proof_clauses,
            "sat_proof_verified": sat_result.proof_verified,
        }
        if sat_result.status == "UNSAT":
            if exact_count != 0 or sat_result.columns is not None:
                raise AssertionError("exact DP and independent cell-SAT disagree")
            history.append(entry)
            status = "ZERO_TRANSVERSAL_CANDIDATE"
            break

        if (
            sat_result.status != "SAT"
            or sat_result.columns is None
            or exact_count <= 0
            or not validate_witness(square, sat_result.columns)
        ):
            raise AssertionError("exact DP and independent cell-SAT disagree")

        blocker = _validate_blocker(order, sat_result.columns)
        if blocker in normalized_blockers:
            raise AssertionError("cell-SAT returned an already blocked position")
        if _position_is_blocked(square, blocker):
            raise AssertionError("cell-SAT witness is not a transversal")
        normalized_blockers.append(blocker)
        entry["witness_columns"] = list(blocker)
        history.append(entry)
        if master.status == "LIMIT_REACHED":
            status = "BACKEND_LIMIT_REACHED"
            break

    elapsed = time.perf_counter() - started
    module_dir = Path(__file__).resolve().parent
    command = list(
        provenance_command
        if provenance_command is not None
        else _default_provenance_command(
            order=order,
            max_blockers=max_blockers,
            objective_seed=objective_seed,
            objective_mode=objective_mode,
        )
    )
    dependencies = _dependencies()
    provenance = build_provenance(
        command=command,
        source_files=[
            Path(__file__),
            module_dir / "latin_generators.py",
            module_dir / "latin_verifier.py",
            module_dir / "transversal_counter.py",
            module_dir / "transversal_sat.py",
            module_dir / "drat_rup_checker.py",
            module_dir / "provenance.py",
        ],
    )
    provenance["initial_blockers"] = configuration["initial_blockers"]
    provenance["objective_mode"] = objective_mode
    provenance["api_configuration"] = configuration
    provenance["dependencies"] = dependencies
    return MilpCegisResult(
        order=order,
        objective_seed=objective_seed,
        max_blockers=max_blockers,
        completed_iterations=completed_iterations,
        status=status,
        best_count=best_count,
        best_square=best_square,
        initial_blockers=initial_blockers,
        blockers=tuple(normalized_blockers),
        history=tuple(history),
        elapsed_seconds=elapsed,
        dependencies=dependencies,
        configuration=configuration,
        provenance=provenance,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--order", type=int, default=11)
    parser.add_argument("--max-blockers", type=int, default=300)
    parser.add_argument(
        "--objective-seed",
        type=int,
        default=_DEFAULT_OBJECTIVE_SEED,
    )
    parser.add_argument("--objective-mode", default="random")
    parser.add_argument("--time-limit", type=float)
    parser.add_argument("--node-limit", type=int)
    parser.add_argument("--mip-rel-gap", type=float)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--best-square", type=Path)
    return parser


def _validate_cli_targets(output: Path, best_square: Path | None) -> None:
    output_resolved = output.resolve()
    best_resolved = best_square.resolve() if best_square is not None else None
    if best_resolved is not None and output_resolved == best_resolved:
        raise ValueError("output and best-square targets must be different")
    for label, target in (
        ("output", output),
        ("best-square", best_square),
    ):
        if target is not None and target.exists():
            raise FileExistsError(f"{label} target already exists: {target}")


def main(argv: Sequence[str] | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(command_args)
    try:
        _validate_cli_targets(args.output, args.best_square)
        result = run_milp_cegis(
            order=args.order,
            max_blockers=args.max_blockers,
            objective_seed=args.objective_seed,
            objective_mode=args.objective_mode,
            time_limit=args.time_limit,
            node_limit=args.node_limit,
            mip_rel_gap=args.mip_rel_gap,
            provenance_command=[
                sys.executable,
                str(Path(__file__).resolve()),
                *command_args,
            ],
        )
        payload = asdict(result)
        payload["schema"] = "ryser-scipy-highs-milp-cegis-v1"
        payload["backend_infeasible_is_mathematical_certificate"] = False
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        if args.best_square is not None and result.best_square is not None:
            args.best_square.parent.mkdir(parents=True, exist_ok=True)
            with args.best_square.open("x", encoding="ascii") as stream:
                stream.write(format_square(result.best_square))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(
        json.dumps(
            {
                "status": result.status,
                "completed_iterations": result.completed_iterations,
                "blockers": len(result.blockers),
                "best_count": result.best_count,
                "best_sha256": (
                    square_sha256(result.best_square)
                    if result.best_square is not None
                    else None
                ),
                "elapsed_seconds": result.elapsed_seconds,
                "backend_infeasible_is_mathematical_certificate": False,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
