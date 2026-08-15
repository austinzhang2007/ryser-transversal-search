#!/usr/bin/env python3
"""Batched all-position MILP CEGIS with independent DP and cell-SAT checks.

SciPy/HiGHS is only a candidate generator.  In particular, backend
infeasibility and every resource or configured stop remain non-proof statuses.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence as SequenceABC
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import platform
import sys
import time
from typing import Mapping, Sequence

import numpy as np
import scipy

from latin_generators import square_sha256
from latin_verifier import Square, format_square, read_square, require_latin
from milp_cegis import solve_milp_master
from provenance import (
    build_provenance,
    preflight_new_outputs,
    write_text_exclusive,
)
from transversal_counter import (
    Position,
    count_transversals,
    enumerate_transversal_positions,
)
from transversal_sat import solve_transversal, validate_witness


@dataclass(frozen=True)
class BatchMilpCegisResult:
    """One fully checked batched CEGIS run."""

    order: int
    expected_initial_count: int
    initial_count: int
    initial_square_sha256: str
    batch_size: int | None
    max_blockers: int
    max_iterations: int
    selection_seed: int
    objective_seed: int
    completed_iterations: int
    status: str
    best_count: int | None
    best_square: Square | None
    initial_blockers: tuple[Position, ...]
    blockers: tuple[Position, ...]
    history: tuple[dict, ...]
    elapsed_seconds: float
    dependencies: dict[str, str]
    configuration: dict
    provenance: dict
    is_mathematical_certificate: bool = False
    backend_infeasible_is_mathematical_certificate: bool = False


def _positive_int(name: str, value: object) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _positive_float(name: str, value: object | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a positive finite number")
    converted = float(value)
    if not math.isfinite(converted) or converted <= 0.0:
        raise ValueError(f"{name} must be a positive finite number")
    return converted


def _nonnegative_gap(value: object | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("mip_rel_gap must be a nonnegative finite number")
    converted = float(value)
    if not math.isfinite(converted) or converted < 0.0:
        raise ValueError("mip_rel_gap must be a nonnegative finite number")
    return converted


def _normalized_solver_options(
    solver_options: Mapping[str, object] | None,
) -> dict[str, object]:
    if solver_options is None:
        return {}
    try:
        raw = dict(solver_options)
    except (TypeError, ValueError) as exc:
        raise ValueError("solver_options must be a JSON object") from exc
    if any(type(key) is not str for key in raw):
        raise ValueError("solver_options must have only string keys")
    try:
        serialized = json.dumps(raw, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("solver_options must be JSON serializable") from exc
    normalized = json.loads(serialized)
    if not isinstance(normalized, dict):
        raise ValueError("solver_options must be a JSON object")
    return normalized


def _require_non_string_sequence(name: str, value: object) -> None:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(
        value, SequenceABC
    ):
        raise ValueError(f"{name} must be a non-string sequence")


def _position(order: int, raw_position: Sequence[int]) -> Position:
    _require_non_string_sequence("position", raw_position)
    position = tuple(raw_position)
    if (
        len(position) != order
        or any(type(column) is not int for column in position)
        or sorted(position) != list(range(order))
    ):
        raise ValueError(f"position must be a permutation of 0..{order - 1}")
    return position


def stable_unique_positions(
    order: int,
    positions: Sequence[Sequence[int]],
) -> tuple[Position, ...]:
    """Validate and stably deduplicate concrete column positions."""

    order = _positive_int("order", order)
    _require_non_string_sequence("positions", positions)
    raw_positions = tuple(positions)
    result: list[Position] = []
    seen: set[Position] = set()
    for raw_position in raw_positions:
        normalized = _position(order, raw_position)
        if normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return tuple(result)


def select_position_batch(
    positions: Sequence[Sequence[int]],
    *,
    limit: int | None,
    seed: int,
) -> tuple[Position, ...]:
    """Return the canonical SHA-256-ranked prefix of unique positions."""

    seed = _positive_int("seed", seed)
    if limit is not None:
        limit = _positive_int("limit", limit)
    _require_non_string_sequence("positions", positions)
    raw_positions = tuple(positions)
    if not raw_positions:
        return ()
    _require_non_string_sequence("position", raw_positions[0])
    order = len(raw_positions[0])
    normalized = stable_unique_positions(order, raw_positions)

    def rank(position: Position) -> tuple[bytes, Position]:
        material = f"{seed}:" + ",".join(map(str, position))
        return hashlib.sha256(material.encode("utf-8")).digest(), position

    ranked = tuple(sorted(normalized, key=rank))
    return ranked if limit is None else ranked[:limit]


def _dependencies() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "highs_backend": "bundled with scipy.optimize.milp",
    }


def _sat_history(
    sat_result: object,
    columns: Position | None,
) -> dict:
    witness = list(columns) if columns is not None else None
    return {
        "sat_status": getattr(sat_result, "status"),
        "sat_witness": witness,
        "sat_witness_columns": witness,
        "sat_decisions": getattr(sat_result, "decisions"),
        "sat_propagations": getattr(sat_result, "propagations"),
        "sat_proof_clauses": getattr(sat_result, "proof_clauses"),
        "sat_proof_verified": getattr(sat_result, "proof_verified"),
        "sat_elapsed_seconds": getattr(sat_result, "elapsed_seconds"),
    }


def _backend_stop(status: str) -> str:
    if status == "INFEASIBLE":
        return "BACKEND_INFEASIBLE"
    if status == "LIMIT_REACHED":
        return "BACKEND_LIMIT_REACHED"
    return "BACKEND_FAILURE"


def run_batch_milp_cegis(
    *,
    initial_blocker_square: Sequence[Sequence[int]],
    expected_initial_count: int,
    batch_size: int | None,
    max_blockers: int,
    max_iterations: int,
    selection_seed: int,
    objective_seed: int,
    time_limit: float | None = None,
    node_limit: int | None = None,
    mip_rel_gap: float | None = None,
    solver_options: Mapping[str, object] | None = None,
    provenance_command: Sequence[str] | None = None,
    provenance_input_files: Sequence[str | Path] = (),
) -> BatchMilpCegisResult:
    """Run exact batched cut generation from all candidate transversals."""

    expected_initial_count = _positive_int(
        "expected_initial_count", expected_initial_count
    )
    if batch_size is not None:
        batch_size = _positive_int("batch_size", batch_size)
    max_blockers = _positive_int("max_blockers", max_blockers)
    max_iterations = _positive_int("max_iterations", max_iterations)
    selection_seed = _positive_int("selection_seed", selection_seed)
    objective_seed = _positive_int("objective_seed", objective_seed)
    time_limit = _positive_float("time_limit", time_limit)
    if node_limit is not None:
        node_limit = _positive_int("node_limit", node_limit)
    mip_rel_gap = _nonnegative_gap(mip_rel_gap)
    normalized_solver_options = _normalized_solver_options(solver_options)

    initial_square = require_latin(initial_blocker_square)
    order = len(initial_square)
    enumerated_initial = enumerate_transversal_positions(initial_square)
    initial_blockers = stable_unique_positions(order, enumerated_initial)
    if initial_blockers != enumerated_initial:
        raise AssertionError(
            "initial enumerator did not return stable unique positions"
        )
    if initial_blockers != tuple(sorted(initial_blockers)):
        raise AssertionError(
            "initial enumerator did not return lexicographic positions"
        )
    initial_dp_count = count_transversals(initial_square)
    if (
        len(initial_blockers) != expected_initial_count
        or initial_dp_count != expected_initial_count
    ):
        raise ValueError(
            "expected_initial_count disagrees with concrete enumeration "
            f"({len(initial_blockers)}) or independent aggregate DP "
            f"({initial_dp_count})"
        )
    if max_blockers < len(initial_blockers):
        raise ValueError(
            "max_blockers must be at least expected_initial_count"
        )

    initial_hash = square_sha256(initial_square)
    configuration = {
        "order": order,
        "expected_initial_count": expected_initial_count,
        "batch_size": batch_size,
        "max_blockers": max_blockers,
        "max_iterations": max_iterations,
        "selection_seed": selection_seed,
        "objective_seed": objective_seed,
        "objective_mode": "feasibility",
        "time_limit": time_limit,
        "node_limit": node_limit,
        "mip_rel_gap": mip_rel_gap,
        "solver_options": normalized_solver_options,
    }

    blockers = list(initial_blockers)
    blocker_set = set(initial_blockers)
    history: list[dict] = []
    best_square: Square | None = None
    best_count: int | None = None
    completed_iterations = 0
    status = "ITERATION_LIMIT"
    started = time.perf_counter()

    while True:
        if len(blockers) >= max_blockers:
            status = "BLOCKER_LIMIT"
            break
        if completed_iterations >= max_iterations:
            status = "ITERATION_LIMIT"
            break

        current_objective_seed = objective_seed + completed_iterations
        current_selection_seed = selection_seed + completed_iterations
        master = solve_milp_master(
            order,
            tuple(blockers),
            current_objective_seed,
            objective_mode="feasibility",
            time_limit=time_limit,
            node_limit=node_limit,
            mip_rel_gap=mip_rel_gap,
            solver_options=normalized_solver_options,
        )
        base_entry = {
            "iteration": completed_iterations + 1,
            "blockers_before": len(blockers),
            "objective_seed": current_objective_seed,
            "solver": master.solver,
        }
        if master.square is None:
            backend_stop = _backend_stop(master.status)
            history.append(
                {
                    **base_entry,
                    "blockers_after": len(blockers),
                    "selection_seed": current_selection_seed,
                    "candidate_sha256": None,
                    "exact_transversal_count": None,
                    "enumerated_transversal_count": None,
                    "old_blocker_overlap": None,
                    "fresh_blockers_discovered": 0,
                    "blockers_added": 0,
                    "blockers_deferred": 0,
                    "sat_status": None,
                    "sat_witness": None,
                    "sat_witness_columns": None,
                    "sat_decisions": None,
                    "sat_propagations": None,
                    "sat_proof_clauses": None,
                    "sat_proof_verified": None,
                    "sat_elapsed_seconds": None,
                    "stop_reason": backend_stop,
                }
            )
            status = backend_stop
            break

        try:
            square = require_latin(master.square)
        except ValueError as exc:
            raise AssertionError(
                "MILP master candidate failed Latin validation"
            ) from exc
        expected_axis = tuple(range(order))
        if (
            square[0] != expected_axis
            or tuple(row[0] for row in square) != expected_axis
        ):
            raise AssertionError(
                "MILP master candidate failed reduced validation"
            )

        exact_count = count_transversals(square)
        positions = enumerate_transversal_positions(square)
        normalized_positions = stable_unique_positions(order, positions)
        if normalized_positions != positions:
            raise AssertionError(
                "candidate enumerator did not return unique positions"
            )
        if len(positions) != exact_count:
            raise AssertionError(
                "aggregate DP and enumeration disagree: "
                f"DP={exact_count}, enumeration={len(positions)}"
            )

        sat_result = solve_transversal(square)
        normalized_sat_witness: Position | None = None
        if exact_count == 0:
            if sat_result.status != "UNSAT" or sat_result.columns is not None:
                raise AssertionError(
                    "zero aggregate DP and independent cell-SAT disagree"
                )
        else:
            if sat_result.status != "SAT" or sat_result.columns is None:
                raise AssertionError(
                    "positive aggregate DP and independent cell-SAT disagree"
                )
            try:
                normalized_sat_witness = _position(
                    order, sat_result.columns
                )
            except ValueError as exc:
                raise AssertionError(
                    "malformed cell-SAT witness violated position invariant"
                ) from exc
            if not validate_witness(square, normalized_sat_witness):
                raise AssertionError(
                    "positive aggregate DP and independent cell-SAT disagree"
                )
            if normalized_sat_witness not in normalized_positions:
                raise AssertionError(
                    "cell-SAT witness does not occur in concrete enumeration"
                )

        candidate_hash = square_sha256(square)
        if best_count is None or exact_count < best_count:
            best_count = exact_count
            best_square = square

        entry = {
            **base_entry,
            "selection_seed": current_selection_seed,
            "candidate_sha256": candidate_hash,
            "exact_transversal_count": exact_count,
            "enumerated_transversal_count": len(positions),
            **_sat_history(sat_result, normalized_sat_witness),
        }

        if exact_count == 0:
            entry.update(
                {
                    "old_blocker_overlap": 0,
                    "fresh_blockers_discovered": 0,
                    "blockers_added": 0,
                    "blockers_deferred": 0,
                    "blockers_after": len(blockers),
                    "stop_reason": "ZERO_TRANSVERSAL_CANDIDATE",
                }
            )
            history.append(entry)
            completed_iterations += 1
            status = "ZERO_TRANSVERSAL_CANDIDATE"
            break

        overlap = tuple(
            position
            for position in normalized_positions
            if position in blocker_set
        )
        entry["old_blocker_overlap"] = len(overlap)
        if overlap:
            raise AssertionError(
                "old blocker overlap invariant failed: "
                f"{len(overlap)} candidate transversals were already blocked"
            )

        remaining_budget = max_blockers - len(blockers)
        selection_limit = remaining_budget
        if batch_size is not None:
            selection_limit = min(selection_limit, batch_size)
        selected = select_position_batch(
            normalized_positions,
            limit=selection_limit,
            seed=current_selection_seed,
        )
        blockers.extend(selected)
        blocker_set.update(selected)
        entry.update(
            {
                "fresh_blockers_discovered": len(normalized_positions),
                "blockers_added": len(selected),
                "blockers_deferred": len(normalized_positions) - len(selected),
                "blockers_after": len(blockers),
            }
        )
        next_completed_iterations = completed_iterations + 1
        stop_reason: str | None = None
        if master.status == "LIMIT_REACHED":
            stop_reason = "BACKEND_LIMIT_REACHED"
        elif len(blockers) >= max_blockers:
            stop_reason = "BLOCKER_LIMIT"
        elif next_completed_iterations >= max_iterations:
            stop_reason = "ITERATION_LIMIT"
        entry["stop_reason"] = stop_reason
        history.append(entry)
        completed_iterations = next_completed_iterations

        # Stop priority after a validated incumbent is fixed by the brief.
        if stop_reason is not None:
            status = stop_reason
            break

    elapsed = time.perf_counter() - started
    module_dir = Path(__file__).resolve().parent
    command = (
        [] if provenance_command is None else list(provenance_command)
    )
    invocation = (
        "python-api"
        if provenance_command is None
        else "recorded-command"
    )
    dependencies = _dependencies()
    provenance = build_provenance(
        command=command,
        source_files=[
            Path(__file__),
            module_dir / "milp_cegis.py",
            module_dir / "latin_generators.py",
            module_dir / "latin_verifier.py",
            module_dir / "transversal_counter.py",
            module_dir / "transversal_sat.py",
            module_dir / "drat_rup_checker.py",
            module_dir / "provenance.py",
        ],
        input_files=provenance_input_files,
    )
    provenance["initial_square_sha256"] = initial_hash
    provenance["initial_count"] = initial_dp_count
    provenance["invocation"] = invocation
    provenance["api_configuration"] = configuration
    provenance["dependencies"] = dependencies

    return BatchMilpCegisResult(
        order=order,
        expected_initial_count=expected_initial_count,
        initial_count=initial_dp_count,
        initial_square_sha256=initial_hash,
        batch_size=batch_size,
        max_blockers=max_blockers,
        max_iterations=max_iterations,
        selection_seed=selection_seed,
        objective_seed=objective_seed,
        completed_iterations=completed_iterations,
        status=status,
        best_count=best_count,
        best_square=best_square,
        initial_blockers=initial_blockers,
        blockers=tuple(blockers),
        history=tuple(history),
        elapsed_seconds=elapsed,
        dependencies=dependencies,
        configuration=configuration,
        provenance=provenance,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--initial-blocker-square", type=Path, required=True)
    parser.add_argument("--expected-initial-count", type=int, required=True)
    parser.add_argument("--batch-size", type=int, required=True)
    parser.add_argument("--max-blockers", type=int, required=True)
    parser.add_argument("--max-iterations", type=int, required=True)
    parser.add_argument("--selection-seed", type=int, required=True)
    parser.add_argument("--objective-seed", type=int, required=True)
    parser.add_argument("--time-limit", type=float)
    parser.add_argument("--node-limit", type=int)
    parser.add_argument("--mip-rel-gap", type=float)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--best-square", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(command_args)
    try:
        preflight_new_outputs(
            input_paths=[args.initial_blocker_square],
            output_paths=[
                ("output", args.output),
                ("best-square", args.best_square),
            ],
        )
        initial_square = read_square(args.initial_blocker_square)
        result = run_batch_milp_cegis(
            initial_blocker_square=initial_square,
            expected_initial_count=args.expected_initial_count,
            batch_size=args.batch_size,
            max_blockers=args.max_blockers,
            max_iterations=args.max_iterations,
            selection_seed=args.selection_seed,
            objective_seed=args.objective_seed,
            time_limit=args.time_limit,
            node_limit=args.node_limit,
            mip_rel_gap=args.mip_rel_gap,
            provenance_command=[
                sys.executable,
                str(Path(__file__).resolve()),
                *command_args,
            ],
            provenance_input_files=[args.initial_blocker_square],
        )
        payload = asdict(result)
        payload["schema"] = "ryser-batched-all-position-milp-cegis-v1"
        payload["backend_infeasible_is_mathematical_certificate"] = False
        write_text_exclusive(
            args.output,
            json.dumps(
                payload,
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
            + "\n",
            encoding="utf-8",
        )
        if result.best_square is not None:
            write_text_exclusive(
                args.best_square,
                format_square(result.best_square),
                encoding="ascii",
            )
    except (AssertionError, OSError, RuntimeError, ValueError) as exc:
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
            allow_nan=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
