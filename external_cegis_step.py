#!/usr/bin/env python3
"""Run one evidence-safe external SAT step of the Latin-square CEGIS loop."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Sequence

from external_sat_backend import canonical_dimacs, run_external_canonical_cnf
from hamming_sat_search import load_pinned_toolchain
from latin_generators import square_sha256
from latin_verifier import Square, format_square
from provenance import (
    build_provenance,
    preflight_new_outputs,
    sha256_file,
    write_text_exclusive,
)
from sat_master import build_sat_master_cnf, decode_latin_model
from transversal_counter import (
    count_transversals,
    enumerate_transversal_positions,
)
from transversal_sat import solve_transversal, validate_witness

Position = tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ExternalCegisCandidateAudit:
    square: Square
    square_sha256: str
    exact_count: int
    enumerated_count: int
    old_blocker_overlap: int
    sat_status: str
    sat_witness: Position | None
    is_zero_candidate: bool
    is_mathematical_certificate: bool = False


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def load_blocker_state(path: Path) -> tuple[int, tuple[Position, ...]]:
    """Load only the exact order and blocker stream from a JSON state."""

    if not isinstance(path, Path) or not path.is_file():
        raise ValueError("state path must be an existing pathlib.Path")
    try:
        raw = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=lambda token: (_ for _ in ()).throw(
                ValueError(f"non-finite JSON value {token}")
            ),
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("state must be valid finite UTF-8 JSON") from exc
    if not isinstance(raw, dict):
        raise ValueError("state must be a JSON object")
    order = raw.get("order")
    blockers_raw = raw.get("blockers")
    if type(order) is not int or order <= 0:
        raise ValueError("state order must be a positive exact integer")
    if not isinstance(blockers_raw, list):
        raise ValueError("state blockers must be a JSON list")
    blockers: list[Position] = []
    seen: set[Position] = set()
    expected = tuple(range(order))
    for index, item in enumerate(blockers_raw):
        if (
            not isinstance(item, list)
            or len(item) != order
            or any(type(column) is not int for column in item)
        ):
            raise ValueError(f"blocker {index} is not an exact position")
        position = tuple(item)
        if tuple(sorted(position)) != expected:
            raise ValueError(f"blocker {index} is not a column permutation")
        if position in seen:
            raise ValueError(f"blocker {index} duplicates an earlier position")
        seen.add(position)
        blockers.append(position)
    return order, tuple(blockers)


def audit_external_cegis_candidate(
    square: Square,
    old_blockers: Sequence[Position],
) -> tuple[ExternalCegisCandidateAudit, tuple[Position, ...]]:
    """Independently score and cell-SAT-check one decoded candidate."""

    positions = enumerate_transversal_positions(square)
    exact_count = count_transversals(square)
    if len(positions) != exact_count:
        raise AssertionError("candidate DP and concrete enumeration disagree")
    blocker_set = set(old_blockers)
    overlap = sum(position in blocker_set for position in positions)
    if overlap:
        raise ValueError("candidate violates an installed CEGIS blocker")
    sat = solve_transversal(square)
    if exact_count == 0:
        if sat.status != "UNSAT" or sat.columns is not None:
            raise AssertionError("zero DP count and independent cell-SAT disagree")
    elif (
        sat.status != "SAT"
        or sat.columns is None
        or not validate_witness(square, sat.columns)
        or sat.columns not in positions
    ):
        raise AssertionError("positive DP count and independent cell-SAT disagree")
    return (
        ExternalCegisCandidateAudit(
            square=square,
            square_sha256=square_sha256(square),
            exact_count=exact_count,
            enumerated_count=len(positions),
            old_blocker_overlap=overlap,
            sat_status=sat.status,
            sat_witness=sat.columns,
            is_zero_candidate=exact_count == 0,
        ),
        positions,
    )


def _build_parser() -> argparse.ArgumentParser:
    module_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    parser.add_argument(
        "--toolchain-manifest",
        type=Path,
        default=module_dir / "toolchain/toolchain_manifest.json",
    )
    parser.add_argument("--exploratory-no-proof", action="store_true")
    parser.add_argument("--solver-seed", type=int)
    parser.add_argument(
        "--solver-phase-false",
        dest="solver_phase",
        action="store_const",
        const=False,
        default=None,
    )
    parser.add_argument("--timeout-seconds", type=float)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candidate-square", type=Path, required=True)
    parser.add_argument("--certificate-dir", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(command_args)
    try:
        preflight_new_outputs(
            input_paths=[args.state, args.toolchain_manifest],
            output_paths=[
                ("output JSON", args.output),
                ("candidate square", args.candidate_square),
                ("certificate directory", args.certificate_dir),
            ],
        )
        order, blockers = load_blocker_state(args.state)
        cnf = build_sat_master_cnf(order, blockers)
        dimacs = canonical_dimacs(cnf)
        cnf_sha256 = hashlib.sha256(dimacs).hexdigest()
        toolchain = load_pinned_toolchain(args.toolchain_manifest)
        module_dir = Path(__file__).resolve().parent
        producer_files = (
            Path(__file__).resolve(),
            module_dir / "hamming_sat_search.py",
            module_dir / "sat_master.py",
            module_dir / "latin_verifier.py",
            module_dir / "transversal_counter.py",
            module_dir / "transversal_sat.py",
        )
        external = run_external_canonical_cnf(
            dimacs,
            certificate_dir=args.certificate_dir.resolve(),
            toolchain=toolchain,
            producer_files=producer_files,
            claim_scope="cegis_master",
            claim_metadata={
                "order": order,
                "blocker_count": len(blockers),
                "state_sha256": sha256_file(args.state),
            },
            formal_unsat=not args.exploratory_no_proof,
            solver_seed=args.solver_seed,
            solver_phase=args.solver_phase,
            timeout_seconds=args.timeout_seconds,
        )

        audit: ExternalCegisCandidateAudit | None = None
        added: tuple[Position, ...] = ()
        if external.status == "SAT_VALIDATED":
            assert external.model is not None
            candidate = decode_latin_model(cnf, external.model)
            audit, added = audit_external_cegis_candidate(candidate, blockers)
            write_text_exclusive(
                args.candidate_square,
                format_square(candidate),
                encoding="ascii",
            )
        next_blockers = (*blockers, *added)
        payload = {
            "schema": "ryser-external-cegis-step-v1",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "state_path": str(args.state),
            "state_sha256": sha256_file(args.state),
            "order": order,
            "blockers_before": len(blockers),
            "blockers_added": len(added),
            "blockers_after": len(next_blockers),
            "blockers": [list(position) for position in next_blockers],
            "num_variables": cnf.num_variables,
            "num_clauses": len(cnf.clauses),
            "cnf_sha256": cnf_sha256,
            "unsat_proof_requested": not args.exploratory_no_proof,
            "solver_seed": args.solver_seed,
            "solver_phase": args.solver_phase,
            "external_status": external.status,
            "external_model_validated": external.model_validated,
            "fixed_cnf_unsat_certified": external.fixed_cnf_unsat_certified,
            "certificate_dir": str(external.certificate_dir),
            "certificate_manifest_sha256": sha256_file(
                external.certificate_dir / "manifest.json"
            ),
            "candidate_audit": None if audit is None else asdict(audit),
            "is_ryser_counterexample_certificate": False,
        }
        payload["provenance"] = build_provenance(
            command=[sys.executable, str(Path(__file__).resolve()), *command_args],
            source_files=[*producer_files, module_dir / "external_sat_backend.py"],
            input_files=[args.state, args.toolchain_manifest],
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
                "blockers_before": len(blockers),
                "blockers_after": len(next_blockers),
                "exact_count": None if audit is None else audit.exact_count,
                "fixed_cnf_unsat_certified": external.fixed_cnf_unsat_certified,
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
