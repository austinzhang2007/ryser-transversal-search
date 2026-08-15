import json
from pathlib import Path

from external_cegis_step import main
from latin_verifier import read_square
from transversal_counter import count_transversals


def test_two_external_steps_form_a_replayable_order3_cegis_loop(
    tmp_path: Path,
) -> None:
    initial = tmp_path / "initial.json"
    initial.write_text(
        json.dumps({"order": 3, "blockers": []}) + "\n",
        encoding="utf-8",
    )
    first_report = tmp_path / "first.json"
    first_square = tmp_path / "first.txt"
    first_certificate = tmp_path / "first-certificate"

    assert main(
        [
            str(initial),
            "--exploratory-no-proof",
            "--solver-seed",
            "17",
            "--solver-phase-false",
            "--output",
            str(first_report),
            "--candidate-square",
            str(first_square),
            "--certificate-dir",
            str(first_certificate),
        ]
    ) == 0

    first = json.loads(first_report.read_text(encoding="utf-8"))
    candidate = read_square(first_square)
    assert first["schema"] == "ryser-external-cegis-step-v1"
    assert first["external_status"] == "SAT_VALIDATED"
    assert first["blockers_before"] == 0
    assert first["candidate_audit"]["exact_count"] == count_transversals(
        candidate
    ) == 3
    assert first["candidate_audit"]["old_blocker_overlap"] == 0
    assert first["blockers_added"] == 3
    assert first["blockers_after"] == 3
    assert len(first["blockers"]) == 3
    assert first["is_ryser_counterexample_certificate"] is False
    first_manifest = json.loads(
        (first_certificate / "manifest.json").read_text(encoding="utf-8")
    )
    assert "--seed=17" in first_manifest["processes"]["solver"]["argv"]
    assert "--phase=false" in first_manifest["processes"]["solver"]["argv"]

    second_report = tmp_path / "second.json"
    second_square = tmp_path / "second.txt"
    second_certificate = tmp_path / "second-certificate"
    assert main(
        [
            str(first_report),
            "--exploratory-no-proof",
            "--output",
            str(second_report),
            "--candidate-square",
            str(second_square),
            "--certificate-dir",
            str(second_certificate),
        ]
    ) == 3

    second = json.loads(second_report.read_text(encoding="utf-8"))
    assert second["external_status"] == "UNSAT_UNCHECKED"
    assert second["blockers_before"] == 3
    assert second["blockers_after"] == 3
    assert second["blockers_added"] == 0
    assert second["candidate_audit"] is None
    assert second["fixed_cnf_unsat_certified"] is False
    assert second["is_ryser_counterexample_certificate"] is False
    assert not second_square.exists()
