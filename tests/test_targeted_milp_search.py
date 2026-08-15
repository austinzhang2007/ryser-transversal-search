from latin_generators import cyclic_square
import json

from latin_verifier import format_square, read_square, validate_latin
from targeted_milp_search import main, run_targeted_milp_step
from transversal_counter import count_transversals, enumerate_transversal_positions


def test_targeted_step_kills_every_target_transversal_and_checks_candidate() -> None:
    target = cyclic_square(5)
    target_positions = set(enumerate_transversal_positions(target))
    assert len(target_positions) == 15

    result = run_targeted_milp_step(
        target,
        objective_seed=20260804,
        time_limit=10.0,
        node_limit=100_000,
        mip_rel_gap=0.0,
    )

    assert result.target_count == 15
    assert result.blocker_count == 15
    assert result.candidate_square is not None
    assert validate_latin(result.candidate_square).is_latin
    assert result.agreement is not None and result.agreement < 25
    candidate_positions = set(
        enumerate_transversal_positions(result.candidate_square)
    )
    assert target_positions.isdisjoint(candidate_positions)
    assert result.exact_count == len(candidate_positions)
    assert result.exact_count == count_transversals(result.candidate_square)
    assert result.enumerated_count == result.exact_count
    assert result.sat_status == ("UNSAT" if result.exact_count == 0 else "SAT")
    assert result.is_mathematical_certificate is False


def test_targeted_step_rejects_non_reduced_target() -> None:
    non_reduced = ((0, 1, 2), (2, 0, 1), (1, 2, 0))
    try:
        run_targeted_milp_step(non_reduced, objective_seed=1)
    except ValueError as exc:
        assert "reduced" in str(exc)
    else:
        raise AssertionError("non-reduced target was accepted")


def test_cli_writes_audited_json_and_candidate_exclusively(tmp_path) -> None:
    target_path = tmp_path / "target.txt"
    output_path = tmp_path / "result.json"
    candidate_path = tmp_path / "candidate.txt"
    target_path.write_text(format_square(cyclic_square(5)), encoding="ascii")

    assert main(
        [
            str(target_path),
            "--objective-seed",
            "20260806",
            "--time-limit",
            "10",
            "--node-limit",
            "100000",
            "--mip-rel-gap",
            "0",
            "--output",
            str(output_path),
            "--candidate-square",
            str(candidate_path),
        ]
    ) == 0

    payload = json.loads(output_path.read_text(encoding="utf-8"))
    candidate = read_square(candidate_path)
    assert payload["schema"] == "ryser-targeted-milp-step-v1"
    assert payload["exact_count"] == count_transversals(candidate)
    assert payload["provenance"]["sources"]
