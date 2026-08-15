from __future__ import annotations

import hashlib
from itertools import permutations
import json
from pathlib import Path
import stat

import pytest

from external_sat_backend import (
    ExternalProofToolchain,
    ToolIdentity,
    canonical_dimacs,
    run_external_canonical_cnf,
    run_external_sat_backend,
    validate_dimacs_bytes,
    verify_existing_lrat_formally,
    verify_unsat_proof_chain,
)
from latin_generators import cyclic_square
from hamming_sat_search import (
    build_hamming_master,
    canonical_hamming_dimacs,
    decode_and_validate_hamming_model,
)
from sat_master import build_sat_master_cnf
from transversal_counter import enumerate_transversal_positions


ROOT = Path(__file__).resolve().parents[1]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _identity(
    name: str,
    path: Path,
    *,
    commit: str,
    archive_sha256: str,
    url: str,
) -> ToolIdentity:
    return ToolIdentity(
        name=name,
        executable=path,
        expected_sha256=_sha256(path),
        source_url=url,
        source_commit=commit,
        source_archive_sha256=archive_sha256,
    )


@pytest.fixture(scope="session")
def official_toolchain() -> ExternalProofToolchain:
    kissat = ROOT / "toolchain/kissat-rel-4.0.4/build/kissat"
    drat_trim = ROOT / "toolchain/drat-trim/drat-trim"
    cake_lpr = ROOT / "toolchain/cake_lpr/cake_lpr"
    for path in (kissat, drat_trim, cake_lpr):
        assert path.is_file(), f"required pinned binary is missing: {path}"
    return ExternalProofToolchain(
        solver=_identity(
            "kissat",
            kissat,
            commit="8af8e56f174b778aef3aa45af9f739b2a5f492c2",
            archive_sha256=(
                "bfe93eaa6323b48011e4b1fcf74b3f2e20f9de544767e728009e5b2018296193"
            ),
            url="https://github.com/arminbiere/kissat/releases/tag/rel-4.0.4",
        ),
        drat_trim=_identity(
            "drat-trim",
            drat_trim,
            commit="2e3b2dc0ecf938addbd779d42877b6ed69d9a985",
            archive_sha256=(
                "a75e5a2072fa5a5493ee8504067661c6b452d45a32f889ac5b2c9470c227b58c"
            ),
            url="https://github.com/marijnheule/drat-trim",
        ),
        cake_lpr=_identity(
            "cake_lpr",
            cake_lpr,
            commit="a36874a8b750b43fe4b385b8ddbf5b033e46a3fa",
            archive_sha256=(
                "3aa1257ae39cdb2d29343c0c26d1ab455f6089475dbb4f339393c57613c5073c"
            ),
            url="https://github.com/tanyongkiam/cake_lpr",
        ),
        cake_heap_mb=512,
        cake_stack_mb=512,
    )


def test_canonical_dimacs_round_trips_exact_counts() -> None:
    cnf = build_sat_master_cnf(3, ())
    data = canonical_dimacs(cnf)
    assert data.startswith(
        f"p cnf {cnf.num_variables} {len(cnf.clauses)}\n".encode("ascii")
    )
    assert data.endswith(b" 0\n")
    parsed = validate_dimacs_bytes(data)
    assert parsed.num_variables == cnf.num_variables
    assert parsed.clauses == cnf.clauses
    assert parsed.literal_occurrences == sum(map(len, cnf.clauses))
    assert parsed.sha256 == hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    "payload",
    [
        b"p cnf 2 1\n1 0\n-1 0\n",
        b"p cnf 1 1\n2 0\n",
        b"p cnf 1 1\n1\n",
        b"p cnf 1 1\n1 1 0\n",
        b"p cnf 1 1\n1 -1 0\n",
        b"p cnf 1 1\n0\ntrailing\n",
    ],
)
def test_validate_dimacs_rejects_malformed_or_noncanonical(payload: bytes) -> None:
    with pytest.raises(ValueError):
        validate_dimacs_bytes(payload)


def test_tool_identity_rejects_hash_mismatch_before_output_creation(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    solver = official_toolchain.solver
    forged = ToolIdentity(
        name=solver.name,
        executable=solver.executable,
        expected_sha256="0" * 64,
        source_url=solver.source_url,
        source_commit=solver.source_commit,
        source_archive_sha256=solver.source_archive_sha256,
    )
    toolchain = ExternalProofToolchain(
        solver=forged,
        drat_trim=official_toolchain.drat_trim,
        cake_lpr=official_toolchain.cake_lpr,
        cake_heap_mb=512,
        cake_stack_mb=512,
    )
    output = tmp_path / "certificate"
    with pytest.raises(ValueError, match="SHA-256"):
        run_external_sat_backend(
            build_sat_master_cnf(3, ()),
            certificate_dir=output,
            toolchain=toolchain,
        )
    assert not output.exists()


def test_forged_task1_clause_stream_is_rejected_before_output_creation(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    cnf = build_sat_master_cnf(3, ())
    object.__setattr__(cnf, "clauses", cnf.clauses[:-1])
    output = tmp_path / "forged-cnf"
    with pytest.raises(ValueError, match="deterministic Task-1"):
        run_external_sat_backend(
            cnf,
            certificate_dir=output,
            toolchain=official_toolchain,
        )
    assert not output.exists()


def test_public_proof_check_rejects_noncanonical_cnf_before_output_creation(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    cnf_path = tmp_path / "noncanonical.cnf"
    cnf_path.write_bytes(b"p cnf 1 1\n1  0\n")
    drat_path = tmp_path / "proof.drat"
    drat_path.write_bytes(b"0\n")
    output = tmp_path / "proof-check"
    with pytest.raises(ValueError, match="single spaces|canonical"):
        verify_unsat_proof_chain(
            cnf_path=cnf_path,
            drat_path=drat_path,
            output_dir=output,
            toolchain=official_toolchain,
        )
    assert not output.exists()


def test_real_sat_model_satisfies_every_frozen_clause(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    cnf = build_sat_master_cnf(3, ())
    output = tmp_path / "sat-certificate"
    result = run_external_sat_backend(
        cnf,
        certificate_dir=output,
        toolchain=official_toolchain,
    )
    assert result.status == "SAT_VALIDATED"
    assert result.solver_exit_code == 10
    assert result.model_validated is True
    assert result.model is not None
    assignment = {abs(literal): literal > 0 for literal in result.model}
    assert set(assignment) == set(range(1, cnf.num_variables + 1))
    assert all(
        any(assignment[abs(literal)] == (literal > 0) for literal in clause)
        for clause in cnf.clauses
    )
    assert result.drat_checked is False
    assert result.lrat_formally_checked is False
    assert result.fixed_cnf_unsat_certified is False
    assert result.backend_unsat_is_mathematical_certificate is False
    assert result.is_ryser_counterexample_certificate is False
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "SAT_VALIDATED"
    assert manifest["files"]["master.cnf"]["sha256"] == hashlib.sha256(
        canonical_dimacs(cnf)
    ).hexdigest()


def test_real_unsat_runs_drat_to_formally_checked_lrat(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    square = cyclic_square(3)
    blockers = enumerate_transversal_positions(square)
    assert len(blockers) == 3
    cnf = build_sat_master_cnf(3, blockers)
    output = tmp_path / "unsat-certificate"
    result = run_external_sat_backend(
        cnf,
        certificate_dir=output,
        toolchain=official_toolchain,
    )
    assert result.status == "UNSAT_FORMALLY_VERIFIED"
    assert result.solver_exit_code == 20
    assert result.model is None
    assert result.model_validated is False
    assert result.drat_checked is True
    assert result.lrat_formally_checked is True
    assert result.fixed_cnf_unsat_certified is True
    assert result.backend_unsat_is_mathematical_certificate is False
    assert result.is_ryser_counterexample_certificate is False
    assert (output / "solver.drat").stat().st_size > 0
    assert (output / "master.lrat").stat().st_size > 0
    assert "s VERIFIED" in (output / "drat_trim.stdout").read_text()
    assert (output / "cake_lpr.stdout").read_text() == "s VERIFIED UNSAT\n"
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["fixed_cnf_unsat_certified"] is True
    assert manifest["lrat_formally_checked"] is True
    assert manifest["is_ryser_counterexample_certificate"] is False
    expected_sources = {
        str((ROOT / name).resolve())
        for name in (
            "external_sat_backend.py",
            "sat_master.py",
            "latin_verifier.py",
        )
    }
    assert set(manifest["producer_sources"]) == expected_sources
    for path_text, digest in manifest["producer_sources"].items():
        assert _sha256(Path(path_text)) == digest
    assert manifest["runtime"]["python"]
    assert manifest["runtime"]["platform"]


def test_real_hamming_sat_model_is_fully_replayed_and_decodable(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    cnf = build_hamming_master(cyclic_square(5), max_changes=16)
    output = tmp_path / "hamming-sat"
    result = run_external_canonical_cnf(
        canonical_hamming_dimacs(cnf),
        certificate_dir=output,
        toolchain=official_toolchain,
        producer_files=(ROOT / "hamming_sat_search.py",),
        claim_scope="hamming_ball",
        claim_metadata={"max_changes": 16, "target_count": 15},
    )

    assert result.status == "SAT_VALIDATED"
    assert result.model is not None
    square = decode_and_validate_hamming_model(cnf, result.model)
    assert square != cyclic_square(5)
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["claim_scope"] == "hamming_ball"
    assert manifest["claim_status"] == "HAMMING_BALL_SAT_VALIDATED"
    assert manifest["claim_metadata"] == {
        "max_changes": 16,
        "target_count": 15,
    }
    assert manifest["is_ryser_counterexample_certificate"] is False


def test_generic_backend_records_a_validated_kissat_seed(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    cnf = build_hamming_master(cyclic_square(5), max_changes=16)
    output = tmp_path / "seeded-hamming-sat"
    result = run_external_canonical_cnf(
        canonical_hamming_dimacs(cnf),
        certificate_dir=output,
        toolchain=official_toolchain,
        producer_files=(ROOT / "hamming_sat_search.py",),
        claim_scope="hamming_ball",
        solver_seed=17,
        solver_phase=False,
    )

    assert result.status == "SAT_VALIDATED"
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert "--seed=17" in manifest["processes"]["solver"]["argv"]
    assert "--phase=false" in manifest["processes"]["solver"]["argv"]


@pytest.mark.parametrize("seed", [-1, True, 1.5, "17"])
def test_generic_backend_rejects_an_invalid_kissat_seed(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
    seed: object,
) -> None:
    cnf = build_hamming_master(cyclic_square(5), max_changes=16)
    with pytest.raises(ValueError, match="solver_seed"):
        run_external_canonical_cnf(
            canonical_hamming_dimacs(cnf),
            certificate_dir=tmp_path / f"invalid-seed-{seed}",
            toolchain=official_toolchain,
            producer_files=(ROOT / "hamming_sat_search.py",),
            claim_scope="hamming_ball",
            solver_seed=seed,
        )


@pytest.mark.parametrize("phase", [0, 1, "false"])
def test_generic_backend_rejects_an_invalid_initial_phase(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
    phase: object,
) -> None:
    cnf = build_hamming_master(cyclic_square(5), max_changes=16)
    with pytest.raises(ValueError, match="solver_phase"):
        run_external_canonical_cnf(
            canonical_hamming_dimacs(cnf),
            certificate_dir=tmp_path / f"invalid-phase-{phase}",
            toolchain=official_toolchain,
            producer_files=(ROOT / "hamming_sat_search.py",),
            claim_scope="hamming_ball",
            solver_phase=phase,
        )


def test_real_hamming_unsat_gets_local_formal_claim_only(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    cnf = build_hamming_master(cyclic_square(3), max_changes=4)
    output = tmp_path / "hamming-unsat"
    result = run_external_canonical_cnf(
        canonical_hamming_dimacs(cnf),
        certificate_dir=output,
        toolchain=official_toolchain,
        producer_files=(ROOT / "hamming_sat_search.py",),
        claim_scope="hamming_ball",
        claim_metadata={"max_changes": 4, "target_count": 3},
    )

    assert result.status == "UNSAT_FORMALLY_VERIFIED"
    assert result.fixed_cnf_unsat_certified is True
    assert result.is_ryser_counterexample_certificate is False
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["claim_status"] == (
        "HAMMING_BALL_UNSAT_FORMALLY_VERIFIED"
    )
    assert manifest["fixed_cnf_unsat_certified"] is True
    assert manifest["is_ryser_counterexample_certificate"] is False


def test_exploratory_unsat_is_recorded_without_a_proof_claim_or_trace(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    cnf = build_hamming_master(cyclic_square(3), max_changes=4)
    output = tmp_path / "hamming-unsat-exploratory"
    result = run_external_canonical_cnf(
        canonical_hamming_dimacs(cnf),
        certificate_dir=output,
        toolchain=official_toolchain,
        producer_files=(ROOT / "hamming_sat_search.py",),
        claim_scope="hamming_ball",
        claim_metadata={"max_changes": 4, "target_count": 3},
        formal_unsat=False,
    )

    assert result.status == "UNSAT_UNCHECKED"
    assert result.fixed_cnf_unsat_certified is False
    assert not (output / "solver.drat").exists()
    assert not (output / "master.lrat").exists()
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["unsat_proof_requested"] is False
    assert manifest["claim_status"] == "HAMMING_BALL_UNSAT_UNCHECKED"
    assert manifest["processes"]["drat_trim"] is None
    assert manifest["processes"]["cake_lpr"] is None
    assert manifest["fixed_cnf_unsat_certified"] is False


def test_existing_lrat_can_be_formally_rechecked_without_regenerating_it(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    cnf = build_hamming_master(cyclic_square(3), max_changes=4)
    original = tmp_path / "original"
    generated = run_external_canonical_cnf(
        canonical_hamming_dimacs(cnf),
        certificate_dir=original,
        toolchain=official_toolchain,
        producer_files=(ROOT / "hamming_sat_search.py",),
        claim_scope="hamming_ball",
    )
    assert generated.fixed_cnf_unsat_certified is True

    supplement = tmp_path / "supplement"
    result = verify_existing_lrat_formally(
        cnf_path=(original / "master.cnf").resolve(),
        lrat_path=(original / "master.lrat").resolve(),
        output_dir=supplement.resolve(),
        toolchain=official_toolchain,
        producer_files=(ROOT / "hamming_sat_search.py",),
    )

    assert result.lrat_formally_checked is True
    assert result.fixed_cnf_unsat_certified is True
    assert result.is_ryser_counterexample_certificate is False
    assert (supplement / "cake_lpr.stdout").read_bytes() == (
        b"s VERIFIED UNSAT\n"
    )
    assert (supplement / "cake_lpr.stderr").read_bytes() == b""
    assert not (supplement / "master.cnf").exists()
    assert not (supplement / "master.lrat").exists()
    manifest = json.loads(
        (supplement / "formal_lrat_check.json").read_text(encoding="utf-8")
    )
    assert manifest["schema"] == "ryser-external-lrat-check-v1"
    assert manifest["cnf"]["sha256"] == _sha256(original / "master.cnf")
    assert manifest["lrat"]["sha256"] == _sha256(original / "master.lrat")
    assert manifest["lrat_formally_checked"] is True
    assert manifest["fixed_cnf_unsat_certified"] is True


def test_utf8_certificate_paths_do_not_invalidate_ascii_status_and_model_lines(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    unicode_parent = tmp_path / "含中文路径"
    unicode_parent.mkdir()
    sat = run_external_sat_backend(
        build_sat_master_cnf(3, ()),
        certificate_dir=unicode_parent / "sat",
        toolchain=official_toolchain,
    )
    assert sat.status == "SAT_VALIDATED"
    blockers = enumerate_transversal_positions(cyclic_square(3))
    unsat = run_external_sat_backend(
        build_sat_master_cnf(3, blockers),
        certificate_dir=unicode_parent / "unsat",
        toolchain=official_toolchain,
    )
    assert unsat.status == "UNSAT_FORMALLY_VERIFIED"
    assert unsat.fixed_cnf_unsat_certified is True


def test_one_byte_corruption_is_rejected_by_independent_checker(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    cnf = build_sat_master_cnf(5, tuple(permutations(range(5))))
    produced = tmp_path / "produced"
    result = run_external_sat_backend(
        cnf,
        certificate_dir=produced,
        toolchain=official_toolchain,
    )
    assert result.fixed_cnf_unsat_certified is True
    corrupted = tmp_path / "corrupted.drat"
    proof = bytearray((produced / "solver.drat").read_bytes())
    marker = b"390 85 0\n"
    assert proof.count(marker) >= 1
    index = proof.index(marker) + len(b"390 8")
    assert proof[index] == ord("5")
    proof[index] = ord("9")
    corrupted.write_bytes(proof)
    check = verify_unsat_proof_chain(
        cnf_path=produced / "master.cnf",
        drat_path=corrupted,
        output_dir=tmp_path / "corruption-check",
        toolchain=official_toolchain,
        timeout_seconds=1.0,
    )
    assert check.drat_checked is False
    assert check.lrat_formally_checked is False
    assert check.fixed_cnf_unsat_certified is False
    assert check.is_ryser_counterexample_certificate is False
    evidence = json.loads(
        (tmp_path / "corruption-check/proof_check.json").read_text(
            encoding="utf-8"
        )
    )
    assert evidence["processes"]["drat_trim"]["timed_out"] is False
    assert evidence["processes"]["drat_trim"]["exit_code"] == 1
    assert b"s NOT VERIFIED" in (
        tmp_path / "corruption-check/drat_trim.stdout"
    ).read_bytes()


def test_invalid_sat_model_remains_nonproof(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    fake = tmp_path / "fake-solver"
    fake.write_text(
        "#!/bin/sh\nprintf 's SATISFIABLE\\nv 1 0\\n'\nexit 10\n",
        encoding="utf-8",
    )
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    fake_identity = _identity(
        "fake-solver",
        fake,
        commit="f" * 40,
        archive_sha256="e" * 64,
        url="https://example.invalid/fake-solver",
    )
    toolchain = ExternalProofToolchain(
        solver=fake_identity,
        drat_trim=official_toolchain.drat_trim,
        cake_lpr=official_toolchain.cake_lpr,
        cake_heap_mb=512,
        cake_stack_mb=512,
    )
    result = run_external_sat_backend(
        build_sat_master_cnf(3, ()),
        certificate_dir=tmp_path / "invalid-model",
        toolchain=toolchain,
    )
    assert result.status == "BACKEND_INVALID"
    assert result.model_validated is False
    assert result.validation_error == (
        "solver model must assign every declared variable exactly once"
    )
    assert result.fixed_cnf_unsat_certified is False
    assert result.backend_unsat_is_mathematical_certificate is False
    assert result.is_ryser_counterexample_certificate is False
    manifest = json.loads(
        (tmp_path / "invalid-model/manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["validation_error"] == result.validation_error


def test_existing_certificate_directory_is_never_overwritten(
    tmp_path: Path,
    official_toolchain: ExternalProofToolchain,
) -> None:
    output = tmp_path / "certificate"
    output.mkdir()
    sentinel = output / "sentinel"
    sentinel.write_bytes(b"foreign")
    with pytest.raises(FileExistsError):
        run_external_sat_backend(
            build_sat_master_cnf(3, ()),
            certificate_dir=output,
            toolchain=official_toolchain,
        )
    assert sentinel.read_bytes() == b"foreign"
