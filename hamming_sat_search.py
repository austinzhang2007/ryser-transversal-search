#!/usr/bin/env python3
"""Deterministic Hamming-bounded SAT masters for nearby Latin squares."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from external_sat_backend import (
    ExternalProofToolchain,
    ToolIdentity,
    run_external_canonical_cnf,
    validate_dimacs_bytes,
)
from latin_generators import square_sha256
from latin_verifier import (
    Square,
    format_square,
    read_square,
    require_latin,
)
from provenance import (
    build_provenance,
    preflight_new_outputs,
    sha256_file,
    write_text_exclusive,
)
from sat_master import Clause, build_sat_master_cnf, cell_variable
from transversal_counter import (
    count_transversals,
    enumerate_transversal_positions,
)
from transversal_sat import solve_transversal, validate_witness


@dataclass(frozen=True, slots=True)
class HammingMasterCNF:
    target_square: Square
    target_count: int
    positions: tuple[tuple[int, ...], ...]
    max_changes: int
    mutable_cells: tuple[tuple[int, int], ...]
    exclusions: tuple[Square, ...]
    clauses: tuple[Clause, ...]
    num_variables: int
    base_num_variables: int
    base_num_clauses: int


@dataclass(frozen=True, slots=True)
class HammingCandidateAudit:
    square: Square
    agreement: int
    changed_cells: tuple[tuple[int, int], ...]
    exact_count: int
    enumerated_count: int
    old_blocker_overlap: int
    sat_status: str
    sat_witness: tuple[int, ...] | None
    square_sha256: str
    is_zero_candidate: bool
    is_mathematical_certificate: bool = False


def _require_exact_nonnegative(name: str, value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a nonnegative exact integer")
    return value


def _require_reduced(
    square: Sequence[Sequence[int]],
    *,
    context: str,
    order: int | None = None,
) -> Square:
    try:
        latin = require_latin(square)
    except ValueError as exc:
        raise ValueError(f"{context} must be a reduced Latin square") from exc
    if order is not None and len(latin) != order:
        raise ValueError(f"{context} must have order {order}")
    expected = tuple(range(len(latin)))
    if latin[0] != expected or tuple(row[0] for row in latin) != expected:
        raise ValueError(f"{context} must be a reduced Latin square")
    return latin


def build_sequential_at_most(
    literals: Sequence[int],
    max_true: int,
    *,
    next_variable: int,
) -> tuple[tuple[Clause, ...], int]:
    """Encode at most ``max_true`` signed literals using a Sinz counter.

    The returned integer is the largest declared variable after allocating
    auxiliaries.  ``next_variable`` must initially be above every variable
    occurring in ``literals``; lower-numbered variables may belong to another
    already-built encoding layer.
    """

    normalized = tuple(literals)
    bound = _require_exact_nonnegative("max_true", max_true)
    if (
        type(next_variable) is not int
        or next_variable <= 0
        or any(type(literal) is not int or literal == 0 for literal in normalized)
    ):
        raise ValueError("literals and next_variable must use exact variables")
    absolute = tuple(abs(literal) for literal in normalized)
    if len(set(absolute)) != len(absolute):
        raise ValueError("counter literals must use distinct variables")
    if absolute and next_variable <= max(absolute):
        raise ValueError(
            "next_variable must be above every counter variable"
        )

    count = len(normalized)
    if bound >= count:
        return (), next_variable - 1
    if bound == 0:
        return tuple((-literal,) for literal in normalized), next_variable - 1

    following = next_variable
    sequential: dict[tuple[int, int], int] = {}
    for prefix in range(1, count):
        for level in range(1, bound + 1):
            sequential[prefix, level] = following
            following += 1

    clauses: list[Clause] = [
        (-normalized[0], sequential[1, 1]),
    ]
    for prefix in range(2, count):
        literal = normalized[prefix - 1]
        clauses.extend(
            (
                (-literal, sequential[prefix, 1]),
                (-sequential[prefix - 1, 1], sequential[prefix, 1]),
            )
        )
    for level in range(2, bound + 1):
        for prefix in range(2, count):
            literal = normalized[prefix - 1]
            clauses.extend(
                (
                    (
                        -literal,
                        -sequential[prefix - 1, level - 1],
                        sequential[prefix, level],
                    ),
                    (
                        -sequential[prefix - 1, level],
                        sequential[prefix, level],
                    ),
                )
            )
    for prefix in range(2, count + 1):
        clauses.append(
            (
                -normalized[prefix - 1],
                -sequential[prefix - 1, bound],
            )
        )
    return tuple(clauses), following - 1


def _normalize_exclusions(
    raw_exclusions: Sequence[Sequence[Sequence[int]]],
    *,
    order: int,
) -> tuple[Square, ...]:
    try:
        items = tuple(raw_exclusions)
    except TypeError as exc:
        raise ValueError("exclusions must be a sequence") from exc
    exclusions = tuple(
        _require_reduced(item, context="exclusion square", order=order)
        for item in items
    )
    if len(set(exclusions)) != len(exclusions):
        raise ValueError("duplicate exclusion square")
    return exclusions


def build_hamming_master(
    target_square: Sequence[Sequence[int]],
    max_changes: int,
    *,
    exclusions: Sequence[Sequence[Sequence[int]]] = (),
) -> HammingMasterCNF:
    """Build a reduced-Latin master blocking every target transversal."""

    target = _require_reduced(target_square, context="target square")
    bound = _require_exact_nonnegative("max_changes", max_changes)
    order = len(target)
    normalized_exclusions = _normalize_exclusions(exclusions, order=order)

    target_count = count_transversals(target)
    positions = enumerate_transversal_positions(target)
    if len(positions) != target_count:
        raise AssertionError("target DP and concrete enumeration disagree")
    base = build_sat_master_cnf(order, positions)
    clauses = list(base.clauses)
    mutable_cells = tuple(
        (row, column)
        for row in range(1, order)
        for column in range(1, order)
    )
    mismatch_literals = tuple(
        -cell_variable(order, row, column, target[row][column])
        for row, column in mutable_cells
    )
    counter_clauses, num_variables = build_sequential_at_most(
        mismatch_literals,
        bound,
        next_variable=base.num_variables + 1,
    )
    clauses.extend(counter_clauses)
    for excluded in normalized_exclusions:
        clauses.append(
            tuple(
                -cell_variable(order, row, column, excluded[row][column])
                for row, column in mutable_cells
            )
        )

    return HammingMasterCNF(
        target_square=target,
        target_count=target_count,
        positions=positions,
        max_changes=bound,
        mutable_cells=mutable_cells,
        exclusions=normalized_exclusions,
        clauses=tuple(clauses),
        num_variables=num_variables,
        base_num_variables=base.num_variables,
        base_num_clauses=len(base.clauses),
    )


def _snapshot_hamming_master(cnf: object) -> HammingMasterCNF:
    if type(cnf) is not HammingMasterCNF:
        raise ValueError("cnf must be an exact HammingMasterCNF")
    expected = build_hamming_master(
        cnf.target_square,
        cnf.max_changes,
        exclusions=cnf.exclusions,
    )
    if cnf != expected:
        raise ValueError("cnf must equal the deterministic Hamming master")
    return expected


def _model_assignments(
    model: Sequence[int],
    *,
    num_variables: int,
) -> dict[int, bool]:
    if not isinstance(model, Sequence) or isinstance(
        model, (str, bytes, bytearray)
    ):
        raise ValueError("model must be a non-string sequence")
    assignments: dict[int, bool] = {}
    for literal in model:
        if type(literal) is not int or literal == 0:
            raise ValueError("model literal must be an exact nonzero integer")
        variable = abs(literal)
        if variable > num_variables:
            raise ValueError("model variable is out of range")
        if variable in assignments:
            raise ValueError("model contains a duplicate variable assignment")
        assignments[variable] = literal > 0
    if set(assignments) != set(range(1, num_variables + 1)):
        raise ValueError("model must assign every declared variable exactly once")
    return assignments


def decode_and_validate_hamming_model(
    cnf: HammingMasterCNF,
    model: Sequence[int],
) -> Square:
    """Replay every clause of a full model before decoding its Latin square."""

    snapshot = _snapshot_hamming_master(cnf)
    assignments = _model_assignments(
        model,
        num_variables=snapshot.num_variables,
    )
    if not all(
        any(assignments[abs(literal)] == (literal > 0) for literal in clause)
        for clause in snapshot.clauses
    ):
        raise ValueError("model does not satisfy every frozen clause")

    order = len(snapshot.target_square)
    rows: list[tuple[int, ...]] = []
    for row in range(order):
        decoded: list[int] = []
        for column in range(order):
            positive = tuple(
                symbol
                for symbol in range(order)
                if assignments[cell_variable(order, row, column, symbol)]
            )
            if len(positive) != 1:
                raise ValueError(
                    f"decoded cell ({row}, {column}) is not one-hot"
                )
            decoded.append(positive[0])
        rows.append(tuple(decoded))
    square = _require_reduced(
        rows,
        context="decoded square",
        order=order,
    )
    audit_hamming_candidate(snapshot, square)
    return square


def audit_hamming_candidate(
    cnf: HammingMasterCNF,
    square: Sequence[Sequence[int]],
) -> HammingCandidateAudit:
    """Independently check radius, blockers, exact count, and cell-SAT."""

    snapshot = _snapshot_hamming_master(cnf)
    order = len(snapshot.target_square)
    candidate = _require_reduced(
        square,
        context="candidate square",
        order=order,
    )
    changed_cells = tuple(
        (row, column)
        for row, column in snapshot.mutable_cells
        if candidate[row][column] != snapshot.target_square[row][column]
    )
    if len(changed_cells) > snapshot.max_changes:
        raise ValueError("candidate lies outside the requested Hamming radius")

    candidate_positions = enumerate_transversal_positions(candidate)
    blocker_set = set(snapshot.positions)
    overlap = sum(position in blocker_set for position in candidate_positions)
    if overlap:
        raise ValueError("candidate violates an installed target blocker")
    if candidate in snapshot.exclusions:
        raise ValueError("candidate was explicitly excluded")

    exact_count = count_transversals(candidate)
    if len(candidate_positions) != exact_count:
        raise AssertionError("candidate DP and concrete enumeration disagree")
    sat = solve_transversal(candidate)
    if exact_count == 0:
        if sat.status != "UNSAT" or sat.columns is not None:
            raise AssertionError("zero DP count and independent cell-SAT disagree")
    elif (
        sat.status != "SAT"
        or sat.columns is None
        or not validate_witness(candidate, sat.columns)
        or sat.columns not in candidate_positions
    ):
        raise AssertionError("positive DP count and independent cell-SAT disagree")

    return HammingCandidateAudit(
        square=candidate,
        agreement=order**2 - len(changed_cells),
        changed_cells=changed_cells,
        exact_count=exact_count,
        enumerated_count=len(candidate_positions),
        old_blocker_overlap=overlap,
        sat_status=sat.status,
        sat_witness=sat.columns,
        square_sha256=square_sha256(candidate),
        is_zero_candidate=exact_count == 0,
    )


def canonical_hamming_dimacs(cnf: HammingMasterCNF) -> bytes:
    """Serialize and strictly round-trip one Hamming master."""

    cnf = _snapshot_hamming_master(cnf)
    lines = [f"p cnf {cnf.num_variables} {len(cnf.clauses)}\n"]
    lines.extend(
        " ".join(map(str, clause)) + " 0\n"
        if clause
        else "0\n"
        for clause in cnf.clauses
    )
    data = "".join(lines).encode("ascii")
    parsed = validate_dimacs_bytes(data)
    if parsed.num_variables != cnf.num_variables or parsed.clauses != cnf.clauses:
        raise AssertionError("canonical Hamming DIMACS round trip changed CNF")
    return data


def load_pinned_toolchain(manifest_path: Path) -> ExternalProofToolchain:
    """Load exact binary identities from the frozen project manifest."""

    if not isinstance(manifest_path, Path) or not manifest_path.is_file():
        raise ValueError("toolchain manifest must be an existing pathlib.Path")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("toolchain manifest must be valid UTF-8 JSON") from exc
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema") != "ryser-external-proof-toolchain-v1"
        or not isinstance(manifest.get("tools"), dict)
    ):
        raise ValueError("toolchain manifest has an unexpected schema")
    root = manifest_path.resolve().parent

    def identity(key: str) -> ToolIdentity:
        raw = manifest["tools"].get(key)
        if not isinstance(raw, dict):
            raise ValueError(f"toolchain manifest is missing {key}")
        source_url = raw.get("release_url", raw.get("source_repository"))
        try:
            return ToolIdentity(
                name=key,
                executable=(root / raw["binary"]).resolve(),
                expected_sha256=raw["binary_sha256"],
                source_url=source_url,
                source_commit=raw["source_commit"],
                source_archive_sha256=raw["source_archive_sha256"],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(
                f"toolchain manifest contains malformed {key} identity"
            ) from exc

    return ExternalProofToolchain(
        solver=identity("kissat"),
        drat_trim=identity("drat_trim"),
        cake_lpr=identity("cake_lpr"),
        cake_heap_mb=512,
        cake_stack_mb=512,
    )


def _build_parser() -> argparse.ArgumentParser:
    module_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--max-changes", type=int, required=True)
    parser.add_argument("--exclude", type=Path, action="append", default=[])
    parser.add_argument(
        "--toolchain-manifest",
        type=Path,
        default=module_dir / "toolchain/toolchain_manifest.json",
    )
    parser.add_argument("--timeout-seconds", type=float)
    parser.add_argument(
        "--exploratory-no-proof",
        action="store_true",
        help=(
            "omit proof generation for a faster exploratory solve; any UNSAT "
            "result remains explicitly unchecked"
        ),
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candidate-square", type=Path, required=True)
    parser.add_argument("--certificate-dir", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(command_args)
    try:
        preflight_new_outputs(
            input_paths=[args.target, args.toolchain_manifest, *args.exclude],
            output_paths=[
                ("output JSON", args.output),
                ("candidate square", args.candidate_square),
                ("certificate directory", args.certificate_dir),
            ],
        )
        target = read_square(args.target)
        exclusions = tuple(read_square(path) for path in args.exclude)
        cnf = build_hamming_master(
            target,
            args.max_changes,
            exclusions=exclusions,
        )
        dimacs = canonical_hamming_dimacs(cnf)
        toolchain = load_pinned_toolchain(args.toolchain_manifest)
        module_dir = Path(__file__).resolve().parent
        producer_files = (
            Path(__file__).resolve(),
            module_dir / "sat_master.py",
            module_dir / "latin_verifier.py",
            module_dir / "transversal_counter.py",
            module_dir / "transversal_sat.py",
            module_dir / "drat_rup_checker.py",
        )
        external = run_external_canonical_cnf(
            dimacs,
            certificate_dir=args.certificate_dir.resolve(),
            toolchain=toolchain,
            producer_files=producer_files,
            claim_scope="hamming_ball",
            claim_metadata={
                "target_sha256": square_sha256(cnf.target_square),
                "target_count": cnf.target_count,
                "max_changes": cnf.max_changes,
                "exclusion_sha256": [
                    square_sha256(square) for square in cnf.exclusions
                ],
            },
            formal_unsat=not args.exploratory_no_proof,
            timeout_seconds=args.timeout_seconds,
        )

        audit: HammingCandidateAudit | None = None
        if external.status == "SAT_VALIDATED":
            assert external.model is not None
            candidate = decode_and_validate_hamming_model(cnf, external.model)
            audit = audit_hamming_candidate(cnf, candidate)
            write_text_exclusive(
                args.candidate_square,
                format_square(candidate),
                encoding="ascii",
            )

        parsed = validate_dimacs_bytes(dimacs)
        payload = {
            "schema": "ryser-hamming-sat-search-v1",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "target_path": str(args.target),
            "target_sha256": square_sha256(cnf.target_square),
            "target_count": cnf.target_count,
            "max_changes": cnf.max_changes,
            "mutable_cell_count": len(cnf.mutable_cells),
            "blocker_count": len(cnf.positions),
            "exclusion_sha256": [
                square_sha256(square) for square in cnf.exclusions
            ],
            "num_variables": cnf.num_variables,
            "num_clauses": len(cnf.clauses),
            "literal_occurrences": parsed.literal_occurrences,
            "cnf_sha256": hashlib.sha256(dimacs).hexdigest(),
            "external_status": external.status,
            "external_model_validated": external.model_validated,
            "unsat_proof_requested": not args.exploratory_no_proof,
            "fixed_cnf_unsat_certified": external.fixed_cnf_unsat_certified,
            "certificate_dir": str(external.certificate_dir),
            "certificate_manifest_sha256": sha256_file(
                external.certificate_dir / "manifest.json"
            ),
            "audit": None if audit is None else asdict(audit),
            "is_ryser_counterexample_certificate": False,
        }
        payload["provenance"] = build_provenance(
            command=[sys.executable, str(Path(__file__).resolve()), *command_args],
            source_files=[*producer_files, module_dir / "external_sat_backend.py"],
            input_files=[args.target, args.toolchain_manifest, *args.exclude],
        )
        write_text_exclusive(
            args.output,
            json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(
        json.dumps(
            {
                "external_status": external.status,
                "max_changes": cnf.max_changes,
                "changed_cells": (
                    None if audit is None else len(audit.changed_cells)
                ),
                "exact_count": None if audit is None else audit.exact_count,
                "fixed_cnf_unsat_certified": (
                    external.fixed_cnf_unsat_certified
                ),
            },
            sort_keys=True,
        )
    )
    return 0 if external.status in {
        "SAT_VALIDATED",
        "UNSAT_FORMALLY_VERIFIED",
    } else 3


if __name__ == "__main__":
    raise SystemExit(main())
