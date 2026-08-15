"""Independent addition-only RUP proof replay.

This module deliberately does not import the SAT solver or reuse its unit
propagation code. It accepts plain integer clauses so proof production and
proof replay have separate implementations.
"""

from __future__ import annotations

from typing import Sequence


Clause = tuple[int, ...]


def _rup_conflict(
    num_vars: int,
    clauses: Sequence[Clause],
    assumptions: Sequence[int],
) -> bool:
    assignment: list[bool | None] = [None] * (num_vars + 1)

    def force(literal: int) -> bool:
        variable = abs(literal)
        value = literal > 0
        previous = assignment[variable]
        if previous is None:
            assignment[variable] = value
            return True
        return previous == value

    for literal in assumptions:
        if not 1 <= abs(literal) <= num_vars or not force(literal):
            return True

    while True:
        changed = False
        for clause in clauses:
            unresolved: list[int] = []
            satisfied = False
            for literal in clause:
                value = assignment[abs(literal)]
                if value is None:
                    unresolved.append(literal)
                elif value == (literal > 0):
                    satisfied = True
                    break
            if satisfied:
                continue
            if not unresolved:
                return True
            if len(unresolved) == 1:
                if not force(unresolved[0]):
                    return True
                changed = True
        if not changed:
            return False


def verify_rup_additions(
    num_vars: int,
    initial_clauses: Sequence[Sequence[int]],
    proof: Sequence[Sequence[int]],
) -> bool:
    """Verify an addition-only DRAT proof where every addition is RUP."""

    normalized_proof = [tuple(clause) for clause in proof]
    if not normalized_proof or normalized_proof[-1] != ():
        return False

    clauses: list[Clause] = [tuple(clause) for clause in initial_clauses]
    for clause in normalized_proof:
        if any(
            literal == 0 or abs(literal) > num_vars
            for literal in clause
        ):
            return False
        assumptions = tuple(-literal for literal in clause)
        if not _rup_conflict(num_vars, clauses, assumptions):
            return False
        clauses.append(clause)
    return True

