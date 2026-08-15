from dataclasses import replace
from itertools import product
import json
from pathlib import Path

import pycosat
import pytest

from hamming_sat_search import (
    audit_hamming_candidate,
    build_hamming_master,
    build_sequential_at_most,
    canonical_hamming_dimacs,
    decode_and_validate_hamming_model,
    main,
)
from latin_generators import cyclic_square, square_sha256
from latin_verifier import format_square, read_square, validate_latin
from sat_master import build_sat_master_cnf, cell_variable
from transversal_counter import count_transversals, enumerate_transversal_positions


def test_sequential_counter_matches_truth_table_for_signed_literals() -> None:
    literals = (1, -2, 3, -4, 5)
    for bound in range(0, len(literals) + 1):
        clauses, num_variables = build_sequential_at_most(
            literals,
            bound,
            next_variable=6,
        )
        for values in product((False, True), repeat=len(literals)):
            units = tuple(
                (literal if value else -literal,)
                for literal, value in zip(literals, values, strict=True)
            )
            result = pycosat.solve(
                (*clauses, *units),
                vars=num_variables,
            )
            assert (result != "UNSAT") == (sum(values) <= bound)


def test_hamming_master_extends_exact_target_blocker_stream() -> None:
    target = cyclic_square(5)
    positions = enumerate_transversal_positions(target)
    base = build_sat_master_cnf(5, positions)

    model = build_hamming_master(target, max_changes=3)

    assert model.target_square == target
    assert model.target_count == 15
    assert model.positions == positions
    assert model.base_num_variables == base.num_variables
    assert model.base_num_clauses == len(base.clauses)
    assert model.clauses[: model.base_num_clauses] == base.clauses
    assert model.mutable_cells == tuple(
        (row, column) for row in range(1, 5) for column in range(1, 5)
    )
    assert model.num_variables == base.num_variables + (16 - 1) * 3
    assert len(model.clauses) == len(base.clauses) + 100


def test_zero_bound_fixes_every_interior_cell_to_target() -> None:
    target = cyclic_square(5)
    model = build_hamming_master(target, max_changes=0)
    suffix = model.clauses[model.base_num_clauses :]

    assert suffix == tuple(
        (cell_variable(5, row, column, target[row][column]),)
        for row, column in model.mutable_cells
    )


def test_redundant_bound_adds_no_counter_variables_or_clauses() -> None:
    target = cyclic_square(5)
    positions = enumerate_transversal_positions(target)
    base = build_sat_master_cnf(5, positions)
    model = build_hamming_master(target, max_changes=16)

    assert model.num_variables == base.num_variables
    assert model.clauses == base.clauses


def test_exclusion_adds_exact_full_interior_no_good() -> None:
    target = cyclic_square(5)
    model = build_hamming_master(
        target,
        max_changes=16,
        exclusions=(target,),
    )

    assert model.exclusions == (target,)
    assert model.clauses[-1] == tuple(
        -cell_variable(5, row, column, target[row][column])
        for row, column in model.mutable_cells
    )


@pytest.mark.parametrize("bound", [-1, True, 1.5, "3"])
def test_hamming_bound_requires_a_nonnegative_exact_integer(bound: object) -> None:
    with pytest.raises(ValueError, match="max_changes"):
        build_hamming_master(cyclic_square(5), max_changes=bound)


def test_target_must_be_reduced_and_exclusions_must_be_unique_reduced_latin() -> None:
    non_reduced = ((0, 1, 2), (2, 0, 1), (1, 2, 0))
    with pytest.raises(ValueError, match="target.*reduced"):
        build_hamming_master(non_reduced, max_changes=2)
    with pytest.raises(ValueError, match="exclusion.*reduced"):
        build_hamming_master(
            cyclic_square(3),
            max_changes=2,
            exclusions=(non_reduced,),
        )
    with pytest.raises(ValueError, match="duplicate exclusion"):
        build_hamming_master(
            cyclic_square(3),
            max_changes=2,
            exclusions=(cyclic_square(3), cyclic_square(3)),
        )


def test_canonical_hamming_dimacs_round_trips_exact_clause_stream() -> None:
    model = build_hamming_master(cyclic_square(5), max_changes=3)
    data = canonical_hamming_dimacs(model)

    assert data.startswith(
        f"p cnf {model.num_variables} {len(model.clauses)}\n".encode("ascii")
    )
    assert data.endswith(b"\n")
    assert b"\r" not in data


def _order_five_sat_fixture():
    model = build_hamming_master(cyclic_square(5), max_changes=16)
    raw = pycosat.solve(model.clauses, vars=model.num_variables)
    assert isinstance(raw, list)
    return model, raw


def test_full_model_replay_decodes_a_checked_nearby_latin_square() -> None:
    model, raw = _order_five_sat_fixture()

    square = decode_and_validate_hamming_model(model, raw)
    audit = audit_hamming_candidate(model, square)

    assert validate_latin(square).is_latin
    assert square[0] == tuple(range(5))
    assert tuple(row[0] for row in square) == tuple(range(5))
    assert len(audit.changed_cells) <= 16
    assert audit.old_blocker_overlap == 0
    assert audit.exact_count == audit.enumerated_count
    assert audit.sat_status == ("UNSAT" if audit.exact_count == 0 else "SAT")
    assert audit.square_sha256 == square_sha256(square)
    assert audit.is_mathematical_certificate is False


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (lambda raw, n: raw[:-1], "every declared variable"),
        (lambda raw, n: [*raw, raw[0]], "duplicate"),
        (lambda raw, n: [0, *raw[1:]], "nonzero"),
        (lambda raw, n: [n + 1, *raw[1:]], "out of range"),
        (lambda raw, n: [-raw[0], *raw[1:]], "satisfy every frozen clause"),
    ],
)
def test_model_replay_rejects_malformed_or_clause_violating_assignments(
    mutation,
    message: str,
) -> None:
    model, raw = _order_five_sat_fixture()
    with pytest.raises(ValueError, match=message):
        decode_and_validate_hamming_model(
            model,
            mutation(raw, model.num_variables),
        )


def test_model_replay_rejects_a_forged_hamming_cnf_object() -> None:
    model, raw = _order_five_sat_fixture()
    forged = replace(model, clauses=model.clauses[:-1])
    with pytest.raises(ValueError, match="deterministic Hamming master"):
        decode_and_validate_hamming_model(forged, raw)


def test_candidate_audit_rejects_radius_blocker_and_exclusion_violations() -> None:
    loose, raw = _order_five_sat_fixture()
    candidate = decode_and_validate_hamming_model(loose, raw)

    radius_zero = build_hamming_master(cyclic_square(5), max_changes=0)
    with pytest.raises(ValueError, match="Hamming radius"):
        audit_hamming_candidate(radius_zero, candidate)

    with pytest.raises(ValueError, match="installed target blocker"):
        audit_hamming_candidate(loose, cyclic_square(5))

    excluded = build_hamming_master(
        cyclic_square(5),
        max_changes=16,
        exclusions=(candidate,),
    )
    with pytest.raises(ValueError, match="explicitly excluded"):
        audit_hamming_candidate(excluded, candidate)


def test_cli_writes_exclusive_external_evidence_and_audited_candidate(
    tmp_path: Path,
) -> None:
    target_path = tmp_path / "target.txt"
    report_path = tmp_path / "report.json"
    candidate_path = tmp_path / "candidate.txt"
    certificate_dir = tmp_path / "certificate"
    target_path.write_text(format_square(cyclic_square(5)), encoding="ascii")

    arguments = [
        str(target_path),
        "--max-changes",
        "16",
        "--output",
        str(report_path),
        "--candidate-square",
        str(candidate_path),
        "--certificate-dir",
        str(certificate_dir),
    ]
    assert main(arguments) == 0

    payload = json.loads(report_path.read_text(encoding="utf-8"))
    candidate = read_square(candidate_path)
    assert payload["schema"] == "ryser-hamming-sat-search-v1"
    assert payload["external_status"] == "SAT_VALIDATED"
    assert payload["audit"]["exact_count"] == count_transversals(candidate)
    assert payload["audit"]["old_blocker_overlap"] == 0
    assert payload["audit"]["is_mathematical_certificate"] is False
    assert payload["is_ryser_counterexample_certificate"] is False
    manifest = json.loads(
        (certificate_dir / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["claim_scope"] == "hamming_ball"
    assert manifest["files"]["master.cnf"]["sha256"] == payload["cnf_sha256"]

    assert main(arguments) == 2
    assert read_square(candidate_path) == candidate


def test_cli_exploratory_mode_records_that_unsat_would_not_be_formal(
    tmp_path: Path,
) -> None:
    target_path = tmp_path / "target.txt"
    report_path = tmp_path / "report.json"
    candidate_path = tmp_path / "candidate.txt"
    certificate_dir = tmp_path / "certificate"
    target_path.write_text(format_square(cyclic_square(3)), encoding="ascii")

    assert main(
        [
            str(target_path),
            "--max-changes",
            "4",
            "--exploratory-no-proof",
            "--output",
            str(report_path),
            "--candidate-square",
            str(candidate_path),
            "--certificate-dir",
            str(certificate_dir),
        ]
    ) == 3

    payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert payload["external_status"] == "UNSAT_UNCHECKED"
    assert payload["unsat_proof_requested"] is False
    assert payload["fixed_cnf_unsat_certified"] is False
    assert payload["audit"] is None
    assert not candidate_path.exists()
