#!/usr/bin/env python3
"""Exact-backtracking master plus independent SAT checker CEGIS prototype."""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from latin_generators import square_sha256
from latin_verifier import Square, format_square, validate_latin
from provenance import (
    build_provenance,
    preflight_new_outputs,
    write_text_exclusive,
)
from transversal_counter import count_transversals
from transversal_sat import encode_transversal_cnf, solve_transversal


class MasterUnsatisfiable(RuntimeError):
    """The exact master exhausted every completion under its blockers."""


class MasterNodeLimit(RuntimeError):
    """The master hit its explicit resource limit before proving exhaustion."""


@dataclass(frozen=True)
class CegisResult:
    order: int
    seed: int
    requested_iterations: int
    completed_iterations: int
    status: str
    best_count: int | None
    best_square: Square | None
    blockers: tuple[tuple[int, ...], ...]
    history: tuple[dict, ...]
    elapsed_seconds: float


def _validate_blocker(order: int, columns: Sequence[int]) -> tuple[int, ...]:
    blocker = tuple(columns)
    if len(blocker) != order or sorted(blocker) != list(range(order)):
        raise ValueError(
            f"position blocker must be a permutation of 0..{order - 1}"
        )
    return blocker


def blocks_position_transversal(
    square: Sequence[Sequence[int]],
    columns: Sequence[int],
) -> bool:
    order = len(square)
    blocker = _validate_blocker(order, columns)
    symbols = [square[row][blocker[row]] for row in range(order)]
    return len(set(symbols)) < order


def constrained_reduced_latin(
    order: int,
    blockers: Sequence[Sequence[int]],
    rng: random.Random,
    *,
    max_nodes: int = 5_000_000,
) -> Square:
    """Find a reduced Latin square satisfying every position blocker.

    Exhausting the search below ``max_nodes`` is a proof of UNSAT for this
    finite master model. Hitting the limit raises a distinct exception.
    """

    if order <= 0:
        raise ValueError("order must be positive")
    if max_nodes <= 0:
        raise ValueError("max_nodes must be positive")
    normalized_blockers = tuple(
        _validate_blocker(order, blocker) for blocker in blockers
    )

    full_mask = (1 << order) - 1
    grid = [[-1] * order for _ in range(order)]
    grid[0] = list(range(order))
    for row in range(1, order):
        grid[row][0] = row

    row_masks = [0] * order
    col_masks = [0] * order
    row_masks[0] = full_mask
    col_masks[0] = full_mask
    for index in range(1, order):
        bit = 1 << index
        row_masks[index] = bit
        col_masks[index] = bit

    unfilled = {
        (row, col)
        for row in range(1, order)
        for col in range(1, order)
    }
    nodes = 0

    def violates_complete_blocker() -> bool:
        for blocker in normalized_blockers:
            selected: list[int] = []
            for row, col in enumerate(blocker):
                value = grid[row][col]
                if value == -1:
                    break
                selected.append(value)
            else:
                if len(set(selected)) == order:
                    return True
        return False

    def complete() -> bool:
        nonlocal nodes
        if not unfilled:
            return not violates_complete_blocker()
        nodes += 1
        if nodes > max_nodes:
            raise MasterNodeLimit(
                f"master exceeded max_nodes={max_nodes} with "
                f"{len(normalized_blockers)} blockers"
            )

        best_count = order + 1
        best_cells: list[tuple[int, int, int]] = []
        for row, col in sorted(unfilled):
            candidates = full_mask & ~(row_masks[row] | col_masks[col])
            count = candidates.bit_count()
            if count == 0:
                return False
            if count < best_count:
                best_count = count
                best_cells = [(row, col, candidates)]
            elif count == best_count:
                best_cells.append((row, col, candidates))

        row, col, candidate_mask = rng.choice(best_cells)
        values: list[int] = []
        while candidate_mask:
            bit = candidate_mask & -candidate_mask
            candidate_mask ^= bit
            values.append(bit.bit_length() - 1)
        rng.shuffle(values)

        unfilled.remove((row, col))
        for value in values:
            bit = 1 << value
            grid[row][col] = value
            row_masks[row] |= bit
            col_masks[col] |= bit
            if not violates_complete_blocker() and complete():
                return True
            row_masks[row] ^= bit
            col_masks[col] ^= bit
            grid[row][col] = -1
        unfilled.add((row, col))
        return False

    if not complete():
        raise MasterUnsatisfiable(
            f"no reduced order-{order} Latin square satisfies "
            f"{len(normalized_blockers)} blockers"
        )

    square = tuple(tuple(row) for row in grid)
    validation = validate_latin(square)
    if not validation.is_latin:
        raise AssertionError("CEGIS master produced a non-Latin square")
    if not all(
        blocks_position_transversal(square, blocker)
        for blocker in normalized_blockers
    ):
        raise AssertionError("CEGIS master returned a violated blocker")
    return square


def run_cegis(
    *,
    order: int = 11,
    iterations: int = 100,
    seed: int = 2026072503,
    max_master_nodes: int = 5_000_000,
) -> CegisResult:
    if iterations <= 0:
        raise ValueError("iterations must be positive")

    rng = random.Random(seed)
    blockers: list[tuple[int, ...]] = []
    history: list[dict] = []
    best_square: Square | None = None
    best_count: int | None = None
    status = "ITERATION_LIMIT"
    completed = 0
    started = time.perf_counter()

    for iteration in range(1, iterations + 1):
        try:
            square = constrained_reduced_latin(
                order,
                blockers,
                rng,
                max_nodes=max_master_nodes,
            )
        except MasterUnsatisfiable:
            status = "MASTER_UNSAT"
            break
        except MasterNodeLimit:
            status = "MASTER_NODE_LIMIT"
            break

        completed = iteration
        exact_count = count_transversals(square)
        if best_count is None or exact_count < best_count:
            best_count = exact_count
            best_square = square

        checked = solve_transversal(square)
        entry = {
            "iteration": iteration,
            "blockers_before": len(blockers),
            "sha256": square_sha256(square),
            "transversals": exact_count,
            "checker_status": checked.status,
            "checker_decisions": checked.decisions,
        }
        if checked.status == "UNSAT":
            if exact_count != 0:
                raise AssertionError("SAT and DP verifiers disagree")
            history.append(entry)
            status = "NO_TRANSVERSAL_FOUND"
            break

        if exact_count == 0 or checked.columns is None:
            raise AssertionError("SAT and DP verifiers disagree")
        blocker = tuple(checked.columns)
        if blocker in blockers:
            raise AssertionError("checker returned an already blocked position")
        if blocks_position_transversal(square, blocker):
            raise AssertionError("SAT checker witness is not a transversal")
        blockers.append(blocker)
        entry["witness_columns"] = list(blocker)
        history.append(entry)

    return CegisResult(
        order=order,
        seed=seed,
        requested_iterations=iterations,
        completed_iterations=completed,
        status=status,
        best_count=best_count,
        best_square=best_square,
        blockers=tuple(blockers),
        history=tuple(history),
        elapsed_seconds=time.perf_counter() - started,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--order", type=int, default=11)
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--seed", type=int, default=2026072503)
    parser.add_argument("--max-master-nodes", type=int, default=5_000_000)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--best-square", type=Path, required=True)
    parser.add_argument("--cnf", type=Path)
    parser.add_argument("--proof", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(command_args)
    try:
        preflight_new_outputs(
            output_paths=[
                ("output JSON", args.output),
                ("best-square", args.best_square),
                ("CNF", args.cnf),
                ("proof", args.proof),
            ],
        )
        result = run_cegis(
            order=args.order,
            iterations=args.iterations,
            seed=args.seed,
            max_master_nodes=args.max_master_nodes,
        )
        payload = asdict(result)
        payload.update(
            {
                "schema": "ryser-exact-backtracking-cegis-v1",
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            }
        )
        module_dir = Path(__file__).resolve().parent
        payload["provenance"] = build_provenance(
            command=[sys.executable, str(Path(__file__).resolve()), *command_args],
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
        write_text_exclusive(
            args.output,
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        if result.best_square is not None:
            write_text_exclusive(
                args.best_square,
                format_square(result.best_square),
                encoding="ascii",
            )
        if result.status == "NO_TRANSVERSAL_FOUND":
            assert result.best_square is not None
            cnf = encode_transversal_cnf(result.best_square)
            if args.cnf:
                write_text_exclusive(
                    args.cnf,
                    cnf.to_dimacs(),
                    encoding="ascii",
                )
            if args.proof:
                args.proof.parent.mkdir(parents=True, exist_ok=True)
            solve_transversal(result.best_square, proof_path=args.proof)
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
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
