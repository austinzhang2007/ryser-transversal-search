#!/usr/bin/env python3
"""Targeted one-step MILP search that kills every target transversal.

The master maximizes cell agreement with a reduced target Latin square.  The
seed controls the HiGHS search path without perturbing that primary objective.
Every transversal position of the target is
installed as a hard blocker before solving.  Any returned candidate is then
checked by exact DP, concrete enumeration, and the independent cell-SAT
solver.  HiGHS status is never treated as a mathematical certificate.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Sequence

from latin_generators import square_sha256
from latin_verifier import (
    Square,
    format_square,
    read_square,
    require_latin,
)
from milp_cegis import MilpSolveResult, solve_milp_master
from provenance import build_provenance, preflight_new_outputs, write_text_exclusive
from transversal_counter import (
    count_transversals,
    enumerate_transversal_positions,
)
from transversal_sat import solve_transversal, validate_witness


@dataclass(frozen=True)
class TargetedMilpResult:
    objective_seed: int
    target_square: Square
    target_count: int
    blocker_count: int
    backend_status: str
    candidate_square: Square | None
    agreement: int | None
    changed_cells: tuple[tuple[int, int], ...]
    exact_count: int | None
    enumerated_count: int | None
    old_blocker_overlap: int | None
    sat_status: str | None
    sat_witness: tuple[int, ...] | None
    solver: dict
    is_mathematical_certificate: bool = False


def _require_reduced(square: Sequence[Sequence[int]]) -> Square:
    latin = require_latin(square)
    expected = tuple(range(len(latin)))
    if latin[0] != expected or tuple(row[0] for row in latin) != expected:
        raise ValueError("target square must be reduced")
    return latin


def run_targeted_milp_step(
    target_square: Sequence[Sequence[int]],
    *,
    objective_seed: int,
    time_limit: float | None = None,
    node_limit: int | None = None,
    mip_rel_gap: float | None = None,
    solver_options: Mapping[str, object] | None = None,
) -> TargetedMilpResult:
    """Find and independently audit a nearby candidate blocking the target."""

    target = _require_reduced(target_square)
    target_count = count_transversals(target)
    blockers = enumerate_transversal_positions(target)
    if len(blockers) != target_count:
        raise AssertionError("target DP and concrete enumeration disagree")

    effective_solver_options = dict(solver_options or {})
    effective_solver_options.setdefault("random_seed", objective_seed)
    master: MilpSolveResult = solve_milp_master(
        len(target),
        blockers,
        objective_seed,
        objective_mode="target",
        target_square=target,
        time_limit=time_limit,
        node_limit=node_limit,
        mip_rel_gap=mip_rel_gap,
        solver_options=effective_solver_options,
    )
    if master.square is None:
        return TargetedMilpResult(
            objective_seed=objective_seed,
            target_square=target,
            target_count=target_count,
            blocker_count=len(blockers),
            backend_status=master.status,
            candidate_square=None,
            agreement=None,
            changed_cells=(),
            exact_count=None,
            enumerated_count=None,
            old_blocker_overlap=None,
            sat_status=None,
            sat_witness=None,
            solver=master.solver,
        )

    candidate = require_latin(master.square)
    changed_cells = tuple(
        (row, column)
        for row in range(len(target))
        for column in range(len(target))
        if target[row][column] != candidate[row][column]
    )
    candidate_count = count_transversals(candidate)
    candidate_positions = enumerate_transversal_positions(candidate)
    if len(candidate_positions) != candidate_count:
        raise AssertionError("candidate DP and concrete enumeration disagree")
    blocker_set = set(blockers)
    overlap = sum(position in blocker_set for position in candidate_positions)
    if overlap:
        raise AssertionError("targeted candidate violates an installed blocker")

    sat = solve_transversal(candidate)
    if candidate_count == 0:
        if sat.status != "UNSAT" or sat.columns is not None:
            raise AssertionError("zero DP count and cell-SAT disagree")
    else:
        if (
            sat.status != "SAT"
            or sat.columns is None
            or not validate_witness(candidate, sat.columns)
            or sat.columns not in candidate_positions
        ):
            raise AssertionError("positive DP count and cell-SAT disagree")

    return TargetedMilpResult(
        objective_seed=objective_seed,
        target_square=target,
        target_count=target_count,
        blocker_count=len(blockers),
        backend_status=master.status,
        candidate_square=candidate,
        agreement=len(target) ** 2 - len(changed_cells),
        changed_cells=changed_cells,
        exact_count=candidate_count,
        enumerated_count=len(candidate_positions),
        old_blocker_overlap=overlap,
        sat_status=sat.status,
        sat_witness=sat.columns,
        solver=master.solver,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--objective-seed", type=int, required=True)
    parser.add_argument("--time-limit", type=float)
    parser.add_argument("--node-limit", type=int)
    parser.add_argument("--mip-rel-gap", type=float)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candidate-square", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(command_args)
    try:
        preflight_new_outputs(
            input_paths=[args.target],
            output_paths=[
                ("output JSON", args.output),
                ("candidate square", args.candidate_square),
            ],
        )
        target = read_square(args.target)
        result = run_targeted_milp_step(
            target,
            objective_seed=args.objective_seed,
            time_limit=args.time_limit,
            node_limit=args.node_limit,
            mip_rel_gap=args.mip_rel_gap,
        )
        payload = asdict(result)
        payload.update(
            {
                "schema": "ryser-targeted-milp-step-v1",
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "target_path": str(args.target),
                "target_sha256": square_sha256(target),
            }
        )
        module_dir = Path(__file__).resolve().parent
        payload["provenance"] = build_provenance(
            command=[sys.executable, str(Path(__file__).resolve()), *command_args],
            source_files=[
                Path(__file__),
                module_dir / "milp_cegis.py",
                module_dir / "latin_verifier.py",
                module_dir / "transversal_counter.py",
                module_dir / "transversal_sat.py",
                module_dir / "provenance.py",
            ],
            input_files=[args.target],
        )
        write_text_exclusive(
            args.output,
            json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        if result.candidate_square is not None:
            write_text_exclusive(
                args.candidate_square,
                format_square(result.candidate_square),
                encoding="ascii",
            )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    summary = {
        "backend_status": result.backend_status,
        "agreement": result.agreement,
        "exact_count": result.exact_count,
        "target_count": result.target_count,
    }
    print(json.dumps(summary, sort_keys=True))
    return 0 if result.candidate_square is not None else 3


if __name__ == "__main__":
    raise SystemExit(main())
