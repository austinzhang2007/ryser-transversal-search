from pathlib import Path

import pytest

from latin_verifier import read_square
from transversal_sat import (
    CNF,
    encode_transversal_cnf,
    main,
    parse_dimacs,
    parse_drat,
    solve_transversal,
    validate_witness,
    verify_rup_drat,
)


DATA = Path(__file__).parent / "data"


def cyclic_square(n: int) -> tuple[tuple[int, ...], ...]:
    return tuple(tuple((row + col) % n for col in range(n)) for row in range(n))


def test_cell_cnf_has_three_families_of_exact_one_constraints() -> None:
    cnf = encode_transversal_cnf(cyclic_square(3))
    assert isinstance(cnf, CNF)
    assert cnf.num_vars == 9
    assert len(cnf.clauses) == 3 * 3 * (1 + 3)
    assert parse_dimacs(cnf.to_dimacs()) == cnf


def test_sat_result_contains_checked_transversal_witness() -> None:
    square = cyclic_square(3)
    result = solve_transversal(square)
    assert result.status == "SAT"
    assert result.columns is not None
    assert validate_witness(square, result.columns)
    assert sorted(result.columns) == [0, 1, 2]


def test_unsat_result_emits_valid_rup_only_drat(tmp_path: Path) -> None:
    square = cyclic_square(2)
    proof_path = tmp_path / "order2.drat"
    result = solve_transversal(square, proof_path=proof_path)
    assert result.status == "UNSAT"
    assert result.columns is None
    assert result.proof_clauses > 0
    assert result.proof_verified is True

    proof = parse_drat(proof_path.read_text(encoding="ascii"))
    assert proof[-1] == ()
    assert verify_rup_drat(encode_transversal_cnf(square), proof)


def test_rup_checker_rejects_unjustified_empty_clause() -> None:
    cnf = encode_transversal_cnf(cyclic_square(3))
    assert not verify_rup_drat(cnf, [()])


def test_rup_checker_rejects_literal_outside_dimacs_range() -> None:
    cnf = encode_transversal_cnf(cyclic_square(2))
    assert not verify_rup_drat(cnf, [(cnf.num_vars + 1,), ()])


def test_solver_refuses_to_leave_or_overwrite_stale_proof_file(
    tmp_path: Path,
) -> None:
    proof_path = tmp_path / "stale.drat"
    proof_path.write_text("stale\n", encoding="ascii")
    with pytest.raises(FileExistsError, match="already exists"):
        solve_transversal(cyclic_square(3), proof_path=proof_path)
    assert proof_path.read_text(encoding="ascii") == "stale\n"


def test_cli_preflights_existing_proof_before_writing_cnf(
    tmp_path: Path,
) -> None:
    proof_path = tmp_path / "stale.drat"
    cnf_path = tmp_path / "sentinel.cnf"
    proof_path.write_text("stale proof\n", encoding="ascii")
    cnf_path.write_text("untouched cnf\n", encoding="ascii")

    exit_code = main(
        [
            str(DATA / "order2_no_transversal.txt"),
            "--cnf",
            str(cnf_path),
            "--proof",
            str(proof_path),
        ]
    )

    assert exit_code == 2
    assert proof_path.read_text(encoding="ascii") == "stale proof\n"
    assert cnf_path.read_text(encoding="ascii") == "untouched cnf\n"


def test_cli_rejects_same_cnf_and_proof_target_before_writing(
    tmp_path: Path,
) -> None:
    shared_path = tmp_path / "shared.out"
    exit_code = main(
        [
            str(DATA / "order2_no_transversal.txt"),
            "--cnf",
            str(shared_path),
            "--proof",
            str(shared_path),
        ]
    )
    assert exit_code == 2
    assert not shared_path.exists()


def test_published_order9_square_is_sat_with_valid_witness() -> None:
    square = read_square(DATA / "order9_min68.txt")
    result = solve_transversal(square)
    assert result.status == "SAT"
    assert result.columns is not None
    assert validate_witness(square, result.columns)


def test_sat_encoder_rejects_non_latin_input() -> None:
    with pytest.raises(ValueError, match="not Latin"):
        encode_transversal_cnf(((0, 1), (0, 1)))
