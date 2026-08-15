#!/usr/bin/env python3
"""Independent cell-CNF transversal solver with RUP-only DRAT proofs."""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass
from itertools import combinations
from pathlib import Path
from typing import Iterable, Sequence

from drat_rup_checker import verify_rup_additions
from latin_verifier import Square, read_square, require_latin
from provenance import preflight_new_outputs, write_text_exclusive


Clause = tuple[int, ...]


@dataclass(frozen=True)
class CNF:
    num_vars: int
    clauses: tuple[Clause, ...]

    def to_dimacs(self) -> str:
        lines = [f"p cnf {self.num_vars} {len(self.clauses)}"]
        lines.extend(
            (" ".join(str(literal) for literal in clause) + " 0")
            if clause
            else "0"
            for clause in self.clauses
        )
        return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class SatResult:
    status: str
    columns: tuple[int, ...] | None
    decisions: int
    propagations: int
    proof_clauses: int
    proof_verified: bool | None
    elapsed_seconds: float


def _cell_var(order: int, row: int, col: int) -> int:
    return row * order + col + 1


def _exactly_one(variables: Sequence[int]) -> list[Clause]:
    clauses: list[Clause] = [tuple(variables)]
    clauses.extend((-left, -right) for left, right in combinations(variables, 2))
    return clauses


def encode_transversal_cnf(square: Sequence[Sequence[int]]) -> CNF:
    """Encode a transversal using one Boolean variable per literal cell."""

    latin: Square = require_latin(square)
    order = len(latin)
    clauses: list[Clause] = []

    for row in range(order):
        clauses.extend(
            _exactly_one(
                [_cell_var(order, row, col) for col in range(order)]
            )
        )
    for col in range(order):
        clauses.extend(
            _exactly_one(
                [_cell_var(order, row, col) for row in range(order)]
            )
        )
    for symbol in range(order):
        cells = [
            _cell_var(order, row, col)
            for row in range(order)
            for col in range(order)
            if latin[row][col] == symbol
        ]
        clauses.extend(_exactly_one(cells))

    return CNF(order * order, tuple(clauses))


def parse_dimacs(text: str) -> CNF:
    num_vars: int | None = None
    declared_clauses: int | None = None
    clauses: list[Clause] = []
    pending: list[int] = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("c"):
            continue
        if line.startswith("p"):
            fields = line.split()
            if len(fields) != 4 or fields[:2] != ["p", "cnf"]:
                raise ValueError("invalid DIMACS header")
            num_vars, declared_clauses = int(fields[2]), int(fields[3])
            continue
        for token in line.split():
            literal = int(token)
            if literal == 0:
                clauses.append(tuple(pending))
                pending.clear()
            else:
                pending.append(literal)

    if pending:
        raise ValueError("DIMACS clause does not end in 0")
    if num_vars is None or declared_clauses is None:
        raise ValueError("missing DIMACS header")
    if len(clauses) != declared_clauses:
        raise ValueError(
            f"DIMACS declares {declared_clauses} clauses but contains "
            f"{len(clauses)}"
        )
    if any(abs(literal) > num_vars for clause in clauses for literal in clause):
        raise ValueError("DIMACS literal exceeds declared variable count")
    return CNF(num_vars, tuple(clauses))


def parse_drat(text: str) -> list[Clause]:
    proof: list[Clause] = []
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("c"):
            continue
        if line.startswith("d "):
            raise ValueError("deletion steps are not supported by the RUP checker")
        try:
            values = [int(token) for token in line.split()]
        except ValueError as exc:
            raise ValueError(f"invalid DRAT token on line {line_number}") from exc
        if not values or values[-1] != 0 or 0 in values[:-1]:
            raise ValueError(f"DRAT line {line_number} must end in one 0")
        proof.append(tuple(values[:-1]))
    return proof


def _format_drat(proof: Iterable[Clause]) -> str:
    return "".join(
        (" ".join(str(literal) for literal in clause) + " 0\n")
        if clause
        else "0\n"
        for clause in proof
    )


def _literal_value(literal: int, assignment: Sequence[int]) -> int:
    value = assignment[abs(literal)]
    if value == -1:
        return -1
    return value if literal > 0 else 1 - value


def _unit_propagate(
    num_vars: int,
    clauses: Sequence[Clause],
    assumptions: Sequence[int] = (),
) -> tuple[list[int] | None, int]:
    """Return a propagated assignment, or None on unit-propagation conflict."""

    assignment = [-1] * (num_vars + 1)
    propagations = 0

    def assign(literal: int) -> bool:
        nonlocal propagations
        variable = abs(literal)
        wanted = 1 if literal > 0 else 0
        previous = assignment[variable]
        if previous != -1:
            return previous == wanted
        assignment[variable] = wanted
        propagations += 1
        return True

    for literal in assumptions:
        if not 1 <= abs(literal) <= num_vars or not assign(literal):
            return None, propagations

    changed = True
    while changed:
        changed = False
        for clause in clauses:
            unassigned_literal = 0
            unassigned_count = 0
            satisfied = False
            for literal in clause:
                value = _literal_value(literal, assignment)
                if value == 1:
                    satisfied = True
                    break
                if value == -1:
                    unassigned_literal = literal
                    unassigned_count += 1
            if satisfied:
                continue
            if unassigned_count == 0:
                return None, propagations
            if unassigned_count == 1:
                if not assign(unassigned_literal):
                    return None, propagations
                changed = True
    return assignment, propagations


def _clause_satisfied(clause: Clause, assignment: Sequence[int]) -> bool:
    return any(_literal_value(literal, assignment) == 1 for literal in clause)


class _ProofDPLL:
    """Small DPLL refuter whose learned clauses are all RUP additions."""

    def __init__(self, cnf: CNF):
        self.num_vars = cnf.num_vars
        self.clauses: list[Clause] = list(cnf.clauses)
        self.proof: list[Clause] = []
        self.decisions = 0
        self.propagations = 0

    def _learn_blocking_clause(self, assumptions: Sequence[int]) -> None:
        clause = tuple(-literal for literal in assumptions)
        self.clauses.append(clause)
        self.proof.append(clause)

    def search(self, assumptions: tuple[int, ...] = ()) -> list[int] | None:
        assignment, propagated = _unit_propagate(
            self.num_vars, self.clauses, assumptions
        )
        self.propagations += propagated
        if assignment is None:
            self._learn_blocking_clause(assumptions)
            return None

        best_unassigned: list[int] | None = None
        for clause in self.clauses:
            if _clause_satisfied(clause, assignment):
                continue
            candidates = [
                literal
                for literal in clause
                if _literal_value(literal, assignment) == -1
            ]
            if best_unassigned is None or len(candidates) < len(best_unassigned):
                best_unassigned = candidates

        if best_unassigned is None:
            return assignment
        if not best_unassigned:
            self._learn_blocking_clause(assumptions)
            return None

        branch_literal = best_unassigned[0]
        self.decisions += 1
        model = self.search(assumptions + (branch_literal,))
        if model is not None:
            return model
        model = self.search(assumptions + (-branch_literal,))
        if model is not None:
            return model

        self._learn_blocking_clause(assumptions)
        return None


def validate_witness(
    square: Sequence[Sequence[int]], columns: Sequence[int]
) -> bool:
    latin = tuple(tuple(row) for row in square)
    order = len(latin)
    if len(columns) != order or sorted(columns) != list(range(order)):
        return False
    try:
        symbols = [latin[row][columns[row]] for row in range(order)]
    except (IndexError, TypeError):
        return False
    return sorted(symbols) == list(range(order))


def solve_transversal(
    square: Sequence[Sequence[int]],
    proof_path: str | Path | None = None,
) -> SatResult:
    latin: Square = require_latin(square)
    proof_target = Path(proof_path) if proof_path is not None else None
    if proof_target is not None and proof_target.exists():
        raise FileExistsError(f"proof target already exists: {proof_target}")
    order = len(latin)
    cnf = encode_transversal_cnf(latin)
    solver = _ProofDPLL(cnf)
    started = time.perf_counter()
    assignment = solver.search()
    elapsed = time.perf_counter() - started

    if assignment is not None:
        columns = tuple(
            next(
                col
                for col in range(order)
                if assignment[_cell_var(order, row, col)] == 1
            )
            for row in range(order)
        )
        if not validate_witness(latin, columns):
            raise AssertionError("internal SAT assignment is not a transversal")
        return SatResult(
            status="SAT",
            columns=columns,
            decisions=solver.decisions,
            propagations=solver.propagations,
            proof_clauses=0,
            proof_verified=None,
            elapsed_seconds=elapsed,
        )

    if not solver.proof or solver.proof[-1] != ():
        raise AssertionError("UNSAT DPLL run did not derive the empty clause")
    proof_verified = verify_rup_drat(cnf, solver.proof)
    if not proof_verified:
        raise AssertionError("independent RUP replay rejected generated proof")
    if proof_target is not None:
        with proof_target.open("x", encoding="ascii") as stream:
            stream.write(_format_drat(solver.proof))
    return SatResult(
        status="UNSAT",
        columns=None,
        decisions=solver.decisions,
        propagations=solver.propagations,
        proof_clauses=len(solver.proof),
        proof_verified=proof_verified,
        elapsed_seconds=elapsed,
    )


def verify_rup_drat(cnf: CNF, proof: Sequence[Clause]) -> bool:
    """Check an addition-only DRAT proof in which every step is RUP."""

    return verify_rup_additions(cnf.num_vars, cnf.clauses, proof)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("square", type=Path)
    parser.add_argument("--cnf", type=Path, help="write the exact DIMACS instance")
    parser.add_argument("--proof", type=Path, help="write DRAT if UNSAT")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        preflight_new_outputs(
            input_paths=[args.square],
            output_paths=[
                ("CNF", args.cnf),
                ("proof", args.proof),
            ],
        )
        square = read_square(args.square)
        cnf = encode_transversal_cnf(square)
        if args.cnf:
            write_text_exclusive(
                args.cnf,
                cnf.to_dimacs(),
                encoding="ascii",
            )
        if args.proof:
            args.proof.parent.mkdir(parents=True, exist_ok=True)
        result = solve_transversal(square, proof_path=args.proof)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(asdict(result), sort_keys=True))
    elif result.status == "SAT":
        assert result.columns is not None
        print("SAT " + " ".join(str(column) for column in result.columns))
    else:
        print("UNSAT")
    return 0 if result.status == "SAT" else 20


if __name__ == "__main__":
    raise SystemExit(main())
