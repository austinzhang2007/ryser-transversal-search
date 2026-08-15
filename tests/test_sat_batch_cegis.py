from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
import hashlib
from itertools import permutations
import json
import os
from pathlib import Path
import sys

import pytest

import sat_batch_cegis
from batch_milp_cegis import select_position_batch as select_milp_batch
from latin_generators import cyclic_square, square_sha256
from latin_verifier import format_square
from sat_batch_cegis import (
    SatBatchCegisResult,
    run_sat_batch_cegis,
    select_position_batch,
    stable_unique_positions,
)
from sat_master import SatMasterSolveResult
from transversal_counter import (
    count_transversals,
    enumerate_transversal_positions,
)
from transversal_sat import SatResult


ORDER5_THREE_A = (
    (0, 1, 2, 3, 4),
    (1, 3, 4, 0, 2),
    (2, 0, 1, 4, 3),
    (3, 4, 0, 2, 1),
    (4, 2, 3, 1, 0),
)
ORDER5_THREE_B = (
    (0, 1, 2, 3, 4),
    (1, 2, 0, 4, 3),
    (2, 4, 3, 1, 0),
    (3, 0, 4, 2, 1),
    (4, 3, 1, 0, 2),
)


def _master(
    status: str,
    square: tuple[tuple[int, ...], ...] | None,
    *,
    blockers: int = 15,
) -> SatMasterSolveResult:
    return SatMasterSolveResult(
        status=status,  # type: ignore[arg-type]
        square=square,
        elapsed_seconds=0.01,
        num_variables=125 + 5 * blockers,
        num_clauses=1_000 + blockers,
        blocker_count=blockers,
        backend="synthetic-picosat",
        backend_version="test",
        is_mathematical_certificate=False,
    )


def _cell_sat(
    square: tuple[tuple[int, ...], ...],
    *,
    status: str = "SAT",
    columns: tuple[int, ...] | None = None,
) -> SatResult:
    if status == "SAT" and columns is None:
        columns = enumerate_transversal_positions(square)[0]
    return SatResult(
        status=status,
        columns=columns,
        decisions=7,
        propagations=11,
        proof_clauses=3 if status == "UNSAT" else 0,
        proof_verified=True if status == "UNSAT" else None,
        elapsed_seconds=0.02,
    )


def _run(**kwargs: object) -> SatBatchCegisResult:
    arguments: dict[str, object] = {
        "initial_blocker_square": cyclic_square(5),
        "expected_initial_count": 15,
        "batch_size": 2,
        "max_blockers": 30,
        "max_iterations": 3,
        "selection_seed": 19,
        "prop_limit": 10_000,
    }
    arguments.update(kwargs)
    return run_sat_batch_cegis(  # type: ignore[arg-type]
        **arguments,
    )


def test_stable_unique_positions_preserves_first_occurrence() -> None:
    positions = ((0, 1, 2), (2, 0, 1), (0, 1, 2), (1, 2, 0))

    assert stable_unique_positions(3, positions) == (
        (0, 1, 2),
        (2, 0, 1),
        (1, 2, 0),
    )


@pytest.mark.parametrize(
    ("order", "positions"),
    [
        (True, ()),
        (0, ()),
        (3, ((0, 1),)),
        (3, ((0, 1, 1),)),
        (3, ((0, 1, 3),)),
        (3, ((0, True, 2),)),
        (3, (None,)),
    ],
)
def test_stable_unique_positions_rejects_malformed_values(
    order: object,
    positions: object,
) -> None:
    with pytest.raises(ValueError, match="positive integer|permutation|sequence"):
        stable_unique_positions(order, positions)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "positions",
    [
        {(0, 1, 2)},
        {(0, 1, 2): "value"},
        iter(((0, 1, 2),)),
        "positions",
        b"positions",
        bytearray(b"positions"),
    ],
)
def test_stable_unique_positions_requires_outer_non_string_sequence(
    positions: object,
) -> None:
    with pytest.raises(ValueError, match="non-string sequence"):
        stable_unique_positions(3, positions)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "position",
    [
        {0, 1, 2},
        {0: "zero", 1: "one", 2: "two"},
        iter((0, 1, 2)),
        "012",
        b"012",
        bytearray(b"012"),
    ],
)
def test_stable_unique_positions_requires_inner_non_string_sequence(
    position: object,
) -> None:
    with pytest.raises(ValueError, match="non-string sequence"):
        stable_unique_positions(3, (position,))  # type: ignore[arg-type]


def test_select_position_batch_is_sha_ranked_and_input_order_independent() -> None:
    seed = 19
    positions = tuple(permutations(range(4))) + (
        (0, 1, 2, 3),
        (3, 2, 1, 0),
    )
    expected = tuple(
        sorted(
            set(positions),
            key=lambda position: (
                hashlib.sha256(
                    (
                        f"{seed}:" + ",".join(map(str, position))
                    ).encode("utf-8")
                ).digest(),
                position,
            ),
        )
    )

    assert select_position_batch(positions, limit=None, seed=seed) == expected
    assert select_position_batch(positions, limit=7, seed=seed) == expected[:7]
    assert select_position_batch(tuple(reversed(positions)), limit=7, seed=seed) == expected[:7]


def test_sat_and_milp_selection_helpers_have_identical_contract() -> None:
    positions = tuple(permutations(range(5))) + ((0, 1, 2, 3, 4),)

    for seed in (1, 19, 20260804):
        for limit in (None, 1, 17, 121):
            assert select_position_batch(
                positions,
                limit=limit,
                seed=seed,
            ) == select_milp_batch(positions, limit=limit, seed=seed)


@pytest.mark.parametrize(
    ("positions", "limit", "seed"),
    [
        (((0, 1, 2),), True, 1),
        (((0, 1, 2),), 0, 1),
        (((0, 1, 2),), 1, True),
        (((0, 1, 2),), 1, 0),
        (((0, 2),), 1, 1),
    ],
)
def test_select_position_batch_rejects_invalid_arguments(
    positions: object,
    limit: object,
    seed: object,
) -> None:
    with pytest.raises(ValueError):
        select_position_batch(  # type: ignore[arg-type]
            positions,
            limit=limit,
            seed=seed,
        )


@pytest.mark.parametrize(
    "positions",
    [
        {(0, 1, 2)},
        {(0, 1, 2): "value"},
        iter(((0, 1, 2),)),
        "positions",
        ({0, 1, 2},),
        ({0: "zero", 1: "one", 2: "two"},),
        (iter((0, 1, 2)),),
        ("012",),
    ],
)
def test_select_position_batch_requires_non_string_sequences(
    positions: object,
) -> None:
    with pytest.raises(ValueError, match="non-string sequence"):
        select_position_batch(  # type: ignore[arg-type]
            positions,
            limit=1,
            seed=19,
        )


def test_initial_complete_enumeration_and_dp_are_checked_before_master(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: pytest.fail("master must not be called"),
    )

    with pytest.raises(ValueError, match="expected_initial_count"):
        _run(expected_initial_count=14)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("expected_initial_count", True),
        ("expected_initial_count", 0),
        ("batch_size", True),
        ("batch_size", 0),
        ("max_blockers", True),
        ("max_blockers", 0),
        ("max_iterations", True),
        ("max_iterations", 0),
        ("selection_seed", True),
        ("selection_seed", 0),
        ("prop_limit", True),
        ("prop_limit", 0),
    ],
)
def test_loop_configuration_is_strictly_validated_before_master(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: object,
) -> None:
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: pytest.fail("master must not be called"),
    )

    with pytest.raises(ValueError):
        _run(**{name: value})


def test_two_mocked_rounds_add_exact_ranked_batches_and_stop_on_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    masters = iter(
        (
            _master("SAT", ORDER5_THREE_A, blockers=15),
            _master("SAT", ORDER5_THREE_B, blockers=17),
        )
    )
    cnf_calls: list[tuple[tuple[int, ...], ...]] = []

    def solve(cnf: object, *, prop_limit: int | None) -> SatMasterSolveResult:
        cnf_calls.append(getattr(cnf, "positions"))
        assert prop_limit == 10_000
        return next(masters)

    monkeypatch.setattr(sat_batch_cegis, "solve_sat_master", solve)

    result = _run(max_blockers=18, max_iterations=5)

    assert result.status == "BLOCKER_LIMIT"
    assert result.completed_iterations == 2
    assert len(result.initial_blockers) == 15
    assert len(result.blockers) == 18
    assert cnf_calls == [result.initial_blockers, result.blockers[:17]]
    assert [entry["blockers_before"] for entry in result.history] == [15, 17]
    assert [entry["blockers_after"] for entry in result.history] == [17, 18]
    assert [entry["blockers_added"] for entry in result.history] == [2, 1]
    assert [entry["blockers_deferred"] for entry in result.history] == [1, 2]
    assert [entry["selection_seed"] for entry in result.history] == [19, 20]
    assert [entry["old_blocker_overlap"] for entry in result.history] == [0, 0]
    assert [entry["stop_reason"] for entry in result.history] == [
        None,
        "BLOCKER_LIMIT",
    ]
    assert result.blockers[15:17] == select_position_batch(
        enumerate_transversal_positions(ORDER5_THREE_A),
        limit=2,
        seed=19,
    )
    assert result.blockers[17:] == select_position_batch(
        enumerate_transversal_positions(ORDER5_THREE_B),
        limit=1,
        seed=20,
    )


def test_iteration_limit_is_recorded_after_a_complete_checked_round(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: _master("SAT", ORDER5_THREE_A),
    )

    result = _run(max_iterations=1)

    assert result.status == "ITERATION_LIMIT"
    assert result.completed_iterations == 1
    assert result.history[0]["stop_reason"] == "ITERATION_LIMIT"
    assert result.history[0]["blockers_added"] == 2


@pytest.mark.parametrize(
    ("backend_status", "expected_status"),
    [("UNSAT", "BACKEND_UNSAT"), ("UNKNOWN", "BACKEND_UNKNOWN")],
)
def test_backend_stop_statuses_are_explicitly_noncertifying(
    monkeypatch: pytest.MonkeyPatch,
    backend_status: str,
    expected_status: str,
) -> None:
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: _master(backend_status, None),
    )

    result = _run()

    assert result.status == expected_status
    assert result.completed_iterations == 0
    assert result.best_square is None
    assert result.history[0]["stop_reason"] == expected_status
    assert result.history[0]["master_is_mathematical_certificate"] is False
    assert result.is_mathematical_certificate is False
    assert result.backend_unsat_is_mathematical_certificate is False
    assert result.backend_unknown_is_mathematical_certificate is False


def test_zero_found_precedes_blocker_and_iteration_limits_and_records_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_counter = sat_batch_cegis.count_transversals
    original_enumerator = sat_batch_cegis.enumerate_transversal_positions
    count_calls = 0
    enumeration_calls = 0

    def count(square: object) -> int:
        nonlocal count_calls
        count_calls += 1
        return original_counter(square) if count_calls == 1 else 0

    def enumerate_positions(square: object) -> tuple[tuple[int, ...], ...]:
        nonlocal enumeration_calls
        enumeration_calls += 1
        return original_enumerator(square) if enumeration_calls == 1 else ()

    monkeypatch.setattr(sat_batch_cegis, "count_transversals", count)
    monkeypatch.setattr(
        sat_batch_cegis,
        "enumerate_transversal_positions",
        enumerate_positions,
    )
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: _master("SAT", cyclic_square(5)),
    )
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_transversal",
        lambda square: _cell_sat(cyclic_square(5), status="UNSAT", columns=None),
    )

    result = _run(max_blockers=16, max_iterations=1)

    assert result.status == "ZERO_FOUND"
    assert result.completed_iterations == 1
    assert result.best_count == 0
    assert result.history[0]["stop_reason"] == "ZERO_FOUND"
    assert result.history[0]["blockers_added"] == 0
    assert result.history[0]["zero_certificate_gate"] == {
        "latin_validated": True,
        "reduced_validated": True,
        "aggregate_dp_zero": True,
        "concrete_enumeration_empty": True,
        "cell_sat_unsat": True,
        "all_five_checks_passed": True,
    }
    assert result.is_mathematical_certificate is False


def test_blocker_limit_precedes_iteration_limit_after_positive_candidate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: _master("SAT", ORDER5_THREE_A),
    )

    result = _run(max_blockers=16, max_iterations=1)

    assert result.status == "BLOCKER_LIMIT"
    assert result.history[0]["blockers_added"] == 1
    assert result.history[0]["stop_reason"] == "BLOCKER_LIMIT"


def test_first_sat_candidate_is_best_even_above_historical_778(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_counter = sat_batch_cegis.count_transversals
    original_enumerator = sat_batch_cegis.enumerate_transversal_positions
    initial_set = set(enumerate_transversal_positions(cyclic_square(7)))
    synthetic = tuple(
        position
        for position in permutations(range(7))
        if position not in initial_set
    )[:779]
    count_calls = 0
    enumeration_calls = 0

    def count(square: object) -> int:
        nonlocal count_calls
        count_calls += 1
        return original_counter(square) if count_calls == 1 else len(synthetic)

    def enumerate_positions(square: object) -> tuple[tuple[int, ...], ...]:
        nonlocal enumeration_calls
        enumeration_calls += 1
        return (
            original_enumerator(square)
            if enumeration_calls == 1
            else synthetic
        )

    monkeypatch.setattr(sat_batch_cegis, "count_transversals", count)
    monkeypatch.setattr(
        sat_batch_cegis,
        "enumerate_transversal_positions",
        enumerate_positions,
    )
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: _master(
            "SAT",
            cyclic_square(7),
            blockers=133,
        ),
    )
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_transversal",
        lambda square: _cell_sat(cyclic_square(7), columns=synthetic[0]),
    )
    monkeypatch.setattr(sat_batch_cegis, "validate_witness", lambda *args: True)

    result = _run(
        initial_blocker_square=cyclic_square(7),
        expected_initial_count=count_transversals(cyclic_square(7)),
        max_blockers=1_000,
        max_iterations=1,
    )

    assert result.best_count == 779
    assert result.best_square == cyclic_square(7)
    assert result.historical_reference_count == 778
    assert result.history[0]["improves_historical_778"] is False


def test_candidate_dp_enumerator_disagreement_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = sat_batch_cegis.enumerate_transversal_positions
    calls = 0

    def disagree(square: object) -> tuple[tuple[int, ...], ...]:
        nonlocal calls
        calls += 1
        positions = original(square)
        return positions if calls == 1 else positions[:-1]

    monkeypatch.setattr(sat_batch_cegis, "enumerate_transversal_positions", disagree)
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: _master("SAT", ORDER5_THREE_A),
    )

    with pytest.raises(AssertionError, match="DP and enumeration"):
        _run()


@pytest.mark.parametrize("failure", ["unsat-positive", "missing-witness"])
def test_candidate_cell_sat_must_match_count_and_enumeration(
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    positions = enumerate_transversal_positions(ORDER5_THREE_A)
    cell = (
        _cell_sat(ORDER5_THREE_A, status="UNSAT", columns=None)
        if failure == "unsat-positive"
        else _cell_sat(ORDER5_THREE_A, columns=(0, 1, 2, 3, 4))
    )
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: _master("SAT", ORDER5_THREE_A),
    )
    monkeypatch.setattr(sat_batch_cegis, "solve_transversal", lambda square: cell)
    if failure == "missing-witness":
        assert cell.columns not in positions
        monkeypatch.setattr(sat_batch_cegis, "validate_witness", lambda *args: True)

    with pytest.raises(AssertionError, match="cell-SAT|enumeration"):
        _run()


def test_candidate_old_blocker_overlap_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: _master("SAT", cyclic_square(5)),
    )

    with pytest.raises(AssertionError, match="old blocker overlap"):
        _run()


def test_api_freezes_source_and_input_hashes_before_first_master_build(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.py"
    provenance_input = tmp_path / "input.txt"
    source.write_bytes(b"SOURCE-BEFORE\n")
    provenance_input.write_bytes(b"INPUT-BEFORE\n")
    source_before = source.read_bytes()
    input_before = provenance_input.read_bytes()
    monkeypatch.setattr(sat_batch_cegis, "_source_files", lambda: (source,))

    def mutate_then_stop(*args: object, **kwargs: object) -> SatMasterSolveResult:
        source.write_bytes(b"SOURCE-AFTER\n")
        provenance_input.write_bytes(b"INPUT-AFTER\n")
        return _master("UNKNOWN", None, blockers=3)

    monkeypatch.setattr(sat_batch_cegis, "solve_sat_master", mutate_then_stop)
    command = ("python", "sat_batch_cegis.py", "--demo")
    result = run_sat_batch_cegis(
        initial_blocker_square=cyclic_square(3),
        expected_initial_count=3,
        batch_size=1,
        max_blockers=4,
        max_iterations=1,
        selection_seed=7,
        prop_limit=99,
        provenance_command=command,
        provenance_input_files=(provenance_input,),
    )

    assert result.provenance["sources"] == {
        str(source.resolve()): hashlib.sha256(source_before).hexdigest()
    }
    assert result.provenance["inputs"] == {
        str(provenance_input.resolve()): hashlib.sha256(input_before).hexdigest()
    }
    assert result.provenance["command"] == command
    assert result.provenance["invocation"] == "cli"
    assert result.provenance["api_configuration"] == result.configuration
    assert result.provenance["dependencies"] == result.dependencies
    assert set(result.dependencies) == {"python", "pycosat", "picosat_backend"}


def test_default_api_provenance_has_no_fake_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: _master("UNKNOWN", None),
    )

    result = _run()

    assert result.provenance["command"] == ()
    assert result.provenance["invocation"] == "python-api"
    assert json.dumps(sat_batch_cegis._result_to_json(result), allow_nan=False)


def _cli_arguments(input_path: Path, output: Path, best: Path) -> list[str]:
    return [
        "--initial-blocker-square",
        str(input_path),
        "--expected-initial-count",
        "15",
        "--batch-size",
        "2",
        "--max-blockers",
        "30",
        "--max-iterations",
        "1",
        "--selection-seed",
        "19",
        "--prop-limit",
        "10000",
        "--output",
        str(output),
        "--best-square",
        str(best),
    ]


def _order3_cli_arguments(
    input_path: Path,
    output: Path,
    best: Path,
) -> list[str]:
    return [
        "--initial-blocker-square",
        str(input_path),
        "--expected-initial-count",
        "3",
        "--batch-size",
        "1",
        "--max-blockers",
        "4",
        "--max-iterations",
        "2",
        "--selection-seed",
        "3",
        "--prop-limit",
        "1000000",
        "--output",
        str(output),
        "--best-square",
        str(best),
    ]


def _write_cli_input(tmp_path: Path) -> Path:
    input_path = tmp_path / "input.txt"
    input_path.write_text(format_square(cyclic_square(5)), encoding="ascii")
    return input_path


def _synthetic_cli_result(
    command: object,
    inputs: object | None = None,
) -> SatBatchCegisResult:
    initial = enumerate_transversal_positions(cyclic_square(5))
    positions = enumerate_transversal_positions(ORDER5_THREE_A)
    selected = select_position_batch(positions, limit=2, seed=19)
    witness = positions[0]
    return SatBatchCegisResult(
        order=5,
        expected_initial_count=15,
        initial_count=15,
        initial_square_sha256=square_sha256(cyclic_square(5)),
        batch_size=2,
        max_blockers=30,
        max_iterations=1,
        selection_seed=19,
        prop_limit=10_000,
        historical_reference_count=778,
        completed_iterations=1,
        status="ITERATION_LIMIT",
        best_count=3,
        best_square=ORDER5_THREE_A,
        initial_blockers=initial,
        blockers=initial + selected,
        history=(
            {
                "iteration": 1,
                "blockers_before": 15,
                "selection_seed": 19,
                "master_status": "SAT",
                "master_elapsed_seconds": 0.01,
                "master_num_variables": 200,
                "master_num_clauses": 1_015,
                "master_blocker_count": 15,
                "master_backend": "synthetic-picosat",
                "master_backend_version": "test",
                "master_is_mathematical_certificate": False,
                "candidate_sha256": square_sha256(ORDER5_THREE_A),
                "exact_transversal_count": 3,
                "enumerated_transversal_count": 3,
                "old_blocker_overlap": 0,
                "fresh_blockers_discovered": 3,
                "blockers_added": 2,
                "blockers_deferred": 1,
                "blockers_after": 17,
                "cell_sat_status": "SAT",
                "cell_sat_witness": list(witness),
                "cell_sat_witness_columns": list(witness),
                "cell_sat_decisions": 7,
                "cell_sat_propagations": 11,
                "cell_sat_proof_clauses": 0,
                "cell_sat_proof_verified": None,
                "cell_sat_elapsed_seconds": 0.02,
                "zero_certificate_gate": None,
                "improves_historical_778": True,
                "stop_reason": "ITERATION_LIMIT",
            },
        ),
        elapsed_seconds=0.01,
        dependencies={
            "python": "test",
            "pycosat": "test",
            "picosat_backend": "test",
        },
        configuration={
            "order": 5,
            "expected_initial_count": 15,
            "batch_size": 2,
            "max_blockers": 30,
            "max_iterations": 1,
            "selection_seed": 19,
            "prop_limit": 10_000,
            "historical_reference_count": 778,
        },
        provenance={
            "command": list(command),
            "sources": {"synthetic": "0" * 64},
            "inputs": {} if inputs is None else inputs,
            "invocation": "cli",
        },
    )


def _install_fake_cli_run(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    calls: list[dict] = []

    def run(**kwargs: object) -> SatBatchCegisResult:
        calls.append(kwargs)
        return _synthetic_cli_result(
            kwargs["provenance_command"],
            kwargs.get("provenance_input_hashes"),
        )

    monkeypatch.setattr(sat_batch_cegis, "run_sat_batch_cegis", run)
    return calls


@pytest.mark.parametrize("existing", ["output", "best"])
def test_cli_rejects_existing_targets_before_reading_or_solving(
    existing: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = tmp_path / "missing.txt"
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    target = output if existing == "output" else best
    target.write_bytes(b"FOREIGN\n")
    monkeypatch.setattr(
        sat_batch_cegis,
        "run_sat_batch_cegis",
        lambda **kwargs: pytest.fail("solve ran before preflight"),
    )

    status = sat_batch_cegis.main(_cli_arguments(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "already exists" in captured.err
    assert target.read_bytes() == b"FOREIGN\n"


@pytest.mark.parametrize("alias", ["input-output", "input-best", "outputs"])
def test_cli_rejects_all_resolved_path_aliases_without_modification(
    alias: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_cli_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    if alias == "input-output":
        output = input_path
    elif alias == "input-best":
        best = input_path
    else:
        best = output
    before = input_path.read_bytes()
    monkeypatch.setattr(
        sat_batch_cegis,
        "run_sat_batch_cegis",
        lambda **kwargs: pytest.fail("solve ran before preflight"),
    )

    status = sat_batch_cegis.main(_cli_arguments(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "alias" in captured.err or "different" in captured.err
    assert input_path.read_bytes() == before


@pytest.mark.parametrize("failing_write", [1, 2])
def test_cli_partial_stage_write_leaves_no_final_or_stage(
    failing_write: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_cli_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    _install_fake_cli_run(monkeypatch)
    real_stage = sat_batch_cegis._stage_output
    calls = 0

    def partial_stage(
        target: object,
        text: str,
        encoding: str,
    ) -> object:
        nonlocal calls
        calls += 1
        if calls != failing_write:
            return real_stage(target, text, encoding)
        real_write = os.write
        writes = 0

        def write_partial_then_fail(descriptor: int, data: bytes) -> int:
            nonlocal writes
            writes += 1
            if writes == 1:
                return real_write(descriptor, data[:7])
            raise OSError(f"controlled partial write {failing_write}")

        with monkeypatch.context() as context:
            context.setattr(os, "write", write_partial_then_fail)
            return real_stage(target, text, encoding)

    monkeypatch.setattr(sat_batch_cegis, "_stage_output", partial_stage)

    status = sat_batch_cegis.main(_cli_arguments(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert f"controlled partial write {failing_write}" in captured.err
    assert not output.exists()
    assert not best.exists()
    assert list(tmp_path.glob(".sat-batch-cegis-*")) == []


def test_cli_second_publish_failure_rolls_back_owned_first_final(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_cli_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    _install_fake_cli_run(monkeypatch)
    real_link = os.link
    links = 0

    def fail_second_link(source: object, destination: object, **kwargs: object) -> None:
        nonlocal links
        links += 1
        if links == 2:
            raise OSError("controlled second publish failure")
        real_link(source, destination, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "link", fail_second_link)

    status = sat_batch_cegis.main(_cli_arguments(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "controlled second publish failure" in captured.err
    assert not output.exists()
    assert not best.exists()
    assert list(tmp_path.glob(".sat-batch-cegis-*")) == []


@pytest.mark.parametrize("swapped_publish", [1, 2])
def test_pair_rejects_stage_name_replacement_before_hard_link(
    swapped_publish: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = tmp_path / "result.json"
    second = tmp_path / "best.txt"
    real_link = os.link
    publish_calls = 0

    def swap_stage_then_link(
        source: object,
        destination: object,
        **kwargs: object,
    ) -> None:
        nonlocal publish_calls
        if isinstance(source, str) and source.startswith(
            ".sat-batch-cegis-stage-"
        ):
            publish_calls += 1
            if publish_calls == swapped_publish:
                parent_fd = kwargs["src_dir_fd"]
                os.unlink(source, dir_fd=parent_fd)  # type: ignore[arg-type]
                descriptor = os.open(
                    source,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    0o600,
                    dir_fd=parent_fd,  # type: ignore[arg-type]
                )
                try:
                    os.write(descriptor, b"FOREIGN-STAGE\n")
                finally:
                    os.close(descriptor)
        real_link(source, destination, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "link", swap_stage_then_link)

    with pytest.raises(RuntimeError, match="stage|identity"):
        sat_batch_cegis._write_output_pair_exclusive(
            first,
            "FIRST\n",
            "ascii",
            second,
            "SECOND\n",
            "ascii",
        )

    raced_target = first if swapped_publish == 1 else second
    rolled_back_target = second if swapped_publish == 1 else first
    assert raced_target.read_bytes() == b"FOREIGN-STAGE\n"
    assert not rolled_back_target.exists()
    preserved_stages = list(tmp_path.glob(".sat-batch-cegis-stage-*"))
    assert len(preserved_stages) == 1
    assert preserved_stages[0].read_bytes() == b"FOREIGN-STAGE\n"


def test_pair_preserves_external_target_replacement_after_stage_swap(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = tmp_path / "result.json"
    second = tmp_path / "best.txt"
    real_link = os.link
    swapped = False

    def swap_stage_link_then_replace_target(
        source: object,
        destination: object,
        **kwargs: object,
    ) -> None:
        nonlocal swapped
        if (
            not swapped
            and isinstance(source, str)
            and source.startswith(".sat-batch-cegis-stage-")
        ):
            swapped = True
            parent_fd = kwargs["src_dir_fd"]
            target_fd = kwargs["dst_dir_fd"]
            os.unlink(source, dir_fd=parent_fd)  # type: ignore[arg-type]
            stage_fd = os.open(
                source,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
                dir_fd=parent_fd,  # type: ignore[arg-type]
            )
            try:
                os.write(stage_fd, b"FOREIGN-STAGE\n")
            finally:
                os.close(stage_fd)
            real_link(source, destination, **kwargs)  # type: ignore[arg-type]
            os.unlink(destination, dir_fd=target_fd)  # type: ignore[arg-type]
            target_descriptor = os.open(
                destination,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
                dir_fd=target_fd,  # type: ignore[arg-type]
            )
            try:
                os.write(target_descriptor, b"FOREIGN-TARGET\n")
            finally:
                os.close(target_descriptor)
            return
        real_link(source, destination, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "link", swap_stage_link_then_replace_target)

    with pytest.raises(RuntimeError, match="stage|identity"):
        sat_batch_cegis._write_output_pair_exclusive(
            first,
            "FIRST\n",
            "ascii",
            second,
            "SECOND\n",
            "ascii",
        )

    assert first.read_bytes() == b"FOREIGN-TARGET\n"
    assert not second.exists()
    preserved_stages = list(tmp_path.glob(".sat-batch-cegis-stage-*"))
    assert len(preserved_stages) == 1
    assert preserved_stages[0].read_bytes() == b"FOREIGN-STAGE\n"


def test_cli_foreign_replacement_before_identity_check_is_restored(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_cli_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    _install_fake_cli_run(monkeypatch)
    real_link = os.link
    links = 0

    def replace_then_fail(source: object, destination: object, **kwargs: object) -> None:
        nonlocal links
        links += 1
        if links == 2:
            output.unlink()
            output.write_bytes(b"FOREIGN-BEFORE-IDENTITY\n")
            raise OSError("controlled second publish failure")
        real_link(source, destination, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "link", replace_then_fail)

    status = sat_batch_cegis.main(_cli_arguments(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert output.read_bytes() == b"FOREIGN-BEFORE-IDENTITY\n"
    assert not best.exists()
    assert list(tmp_path.glob(".sat-batch-cegis-*")) == []


@pytest.mark.parametrize("raced_target", ["output", "best"])
def test_cli_publish_race_never_overwrites_or_removes_foreign_target(
    raced_target: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_cli_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    target = output if raced_target == "output" else best

    def race(**kwargs: object) -> SatBatchCegisResult:
        target.write_bytes(f"FOREIGN-{raced_target}\n".encode("ascii"))
        return _synthetic_cli_result(
            kwargs["provenance_command"],
            kwargs.get("provenance_input_hashes"),
        )

    monkeypatch.setattr(sat_batch_cegis, "run_sat_batch_cegis", race)

    status = sat_batch_cegis.main(_cli_arguments(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert target.read_bytes() == f"FOREIGN-{raced_target}\n".encode("ascii")
    assert not (best if raced_target == "output" else output).exists()
    assert list(tmp_path.glob(".sat-batch-cegis-*")) == []


def test_cli_foreign_created_after_owned_identity_check_is_not_deleted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_cli_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    _install_fake_cli_run(monkeypatch)
    real_link = os.link
    real_stat = os.stat
    links = 0
    injected = False

    def fail_second_link(source: object, destination: object, **kwargs: object) -> None:
        nonlocal links
        links += 1
        if links == 2:
            raise OSError("controlled second publish failure")
        real_link(source, destination, **kwargs)  # type: ignore[arg-type]

    def inject_after_quarantine_identity(
        path: object,
        *args: object,
        **kwargs: object,
    ) -> os.stat_result:
        nonlocal injected
        result = real_stat(path, *args, **kwargs)  # type: ignore[arg-type]
        if (
            isinstance(path, str)
            and path.startswith(".sat-batch-cegis-recovery-")
            and kwargs.get("dir_fd") is not None
            and not injected
        ):
            injected = True
            output.write_bytes(b"FOREIGN-AFTER-IDENTITY\n")
        return result

    monkeypatch.setattr(os, "link", fail_second_link)
    monkeypatch.setattr(os, "stat", inject_after_quarantine_identity)

    status = sat_batch_cegis.main(_cli_arguments(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert injected is True
    assert output.read_bytes() == b"FOREIGN-AFTER-IDENTITY\n"
    assert not best.exists()
    assert list(tmp_path.glob(".sat-batch-cegis-*")) == []


def test_cli_restore_collision_preserves_foreign_quarantine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_cli_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    _install_fake_cli_run(monkeypatch)
    real_link = os.link
    links = 0

    def replace_fail_collide(source: object, destination: object, **kwargs: object) -> None:
        nonlocal links
        links += 1
        if links == 2:
            output.unlink()
            output.write_bytes(b"FOREIGN-TO-PRESERVE\n")
            raise OSError("controlled second publish failure")
        if links == 3:
            output.write_bytes(b"RESTORE-COLLIDER\n")
            raise FileExistsError("controlled restore collision")
        real_link(source, destination, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "link", replace_fail_collide)

    status = sat_batch_cegis.main(_cli_arguments(input_path, output, best))

    captured = capsys.readouterr()
    recovery = list(tmp_path.glob(".sat-batch-cegis-recovery-*"))
    assert status == 2
    assert captured.out == ""
    assert output.read_bytes() == b"RESTORE-COLLIDER\n"
    assert not best.exists()
    assert len(recovery) == 1
    quarantine = recovery[0]
    assert quarantine.read_bytes() == b"FOREIGN-TO-PRESERVE\n"
    assert quarantine.name in captured.err


def test_pair_publication_freezes_two_actual_parents_before_retarget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actual_first = tmp_path / "actual-first"
    actual_second = tmp_path / "actual-second"
    foreign_first = tmp_path / "foreign-first"
    foreign_second = tmp_path / "foreign-second"
    for directory in (
        actual_first,
        actual_second,
        foreign_first,
        foreign_second,
    ):
        directory.mkdir()
    first_parent = tmp_path / "first-parent"
    second_parent = tmp_path / "second-parent"
    first_parent.symlink_to(actual_first, target_is_directory=True)
    second_parent.symlink_to(actual_second, target_is_directory=True)
    real_link = os.link
    calls = 0

    def retarget_before_first_link(
        source: object,
        destination: object,
        **kwargs: object,
    ) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            first_parent.unlink()
            second_parent.unlink()
            first_parent.symlink_to(foreign_first, target_is_directory=True)
            second_parent.symlink_to(foreign_second, target_is_directory=True)
        real_link(source, destination, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "link", retarget_before_first_link)

    sat_batch_cegis._write_output_pair_exclusive(
        first_parent / "result.json",
        "FIRST\n",
        "ascii",
        second_parent / "best.txt",
        "SECOND\n",
        "ascii",
    )

    assert (actual_first / "result.json").read_bytes() == b"FIRST\n"
    assert (actual_second / "best.txt").read_bytes() == b"SECOND\n"
    assert list(foreign_first.iterdir()) == []
    assert list(foreign_second.iterdir()) == []


def test_pair_rollback_uses_frozen_multilevel_parent_after_first_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actual = tmp_path / "actual"
    foreign = tmp_path / "foreign"
    actual.mkdir()
    foreign.mkdir()
    inner = tmp_path / "inner"
    outer = tmp_path / "outer"
    inner.symlink_to(actual, target_is_directory=True)
    outer.symlink_to(inner, target_is_directory=True)
    (foreign / "result.json").write_bytes(b"FOREIGN\n")
    real_link = os.link
    calls = 0

    def retarget_after_first_then_fail(
        source: object,
        destination: object,
        **kwargs: object,
    ) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            real_link(source, destination, **kwargs)  # type: ignore[arg-type]
            inner.unlink()
            inner.symlink_to(foreign, target_is_directory=True)
            return
        raise OSError("controlled second publish failure after retarget")

    monkeypatch.setattr(os, "link", retarget_after_first_then_fail)

    with pytest.raises(OSError, match="controlled second publish"):
        sat_batch_cegis._write_output_pair_exclusive(
            outer / "result.json",
            "FIRST\n",
            "ascii",
            outer / "best.txt",
            "SECOND\n",
            "ascii",
        )

    assert not (actual / "result.json").exists()
    assert not (actual / "best.txt").exists()
    assert (foreign / "result.json").read_bytes() == b"FOREIGN\n"
    assert not (foreign / "best.txt").exists()
    assert list(actual.glob(".sat-batch-cegis-*")) == []
    assert list(foreign.glob(".sat-batch-cegis-*")) == []


def test_cli_parent_inode_survives_rename_before_first_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    input_path = _write_cli_input(tmp_path)
    actual_parent = tmp_path / "actual-parent"
    moved_parent = tmp_path / "moved-parent"
    foreign_parent = tmp_path / "foreign-parent"
    actual_parent.mkdir()
    foreign_parent.mkdir()
    output = actual_parent / "result.json"
    best = actual_parent / "best.txt"

    def rename_parent_during_solve(**kwargs: object) -> SatBatchCegisResult:
        actual_parent.rename(moved_parent)
        actual_parent.symlink_to(foreign_parent, target_is_directory=True)
        return _synthetic_cli_result(
            kwargs["provenance_command"],
            kwargs.get("provenance_input_hashes"),
        )

    monkeypatch.setattr(
        sat_batch_cegis,
        "run_sat_batch_cegis",
        rename_parent_during_solve,
    )

    status = sat_batch_cegis.main(_cli_arguments(input_path, output, best))

    assert status == 0
    assert (moved_parent / "result.json").is_file()
    assert (moved_parent / "best.txt").is_file()
    assert list(foreign_parent.iterdir()) == []
    assert list(moved_parent.glob(".sat-batch-cegis-*")) == []


def test_cli_parent_inode_rollback_survives_rename_after_first_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_cli_input(tmp_path)
    actual_parent = tmp_path / "actual-parent"
    moved_parent = tmp_path / "moved-parent"
    foreign_parent = tmp_path / "foreign-parent"
    actual_parent.mkdir()
    foreign_parent.mkdir()
    (foreign_parent / "result.json").write_bytes(b"FOREIGN\n")
    output = actual_parent / "result.json"
    best = actual_parent / "best.txt"
    _install_fake_cli_run(monkeypatch)
    real_link = os.link
    links = 0

    def rename_after_first_then_fail(
        source: object,
        destination: object,
        **kwargs: object,
    ) -> None:
        nonlocal links
        links += 1
        if links == 1:
            real_link(source, destination, **kwargs)  # type: ignore[arg-type]
            actual_parent.rename(moved_parent)
            actual_parent.symlink_to(foreign_parent, target_is_directory=True)
            return
        raise OSError("controlled second publish failure after parent rename")

    monkeypatch.setattr(os, "link", rename_after_first_then_fail)

    status = sat_batch_cegis.main(_cli_arguments(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "controlled second publish failure" in captured.err
    assert not (moved_parent / "result.json").exists()
    assert not (moved_parent / "best.txt").exists()
    assert (foreign_parent / "result.json").read_bytes() == b"FOREIGN\n"
    assert not (foreign_parent / "best.txt").exists()
    assert list(moved_parent.glob(".sat-batch-cegis-*")) == []


def test_cli_reads_input_once_freezes_hash_and_writes_exact_finite_pair(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    input_path = _write_cli_input(tmp_path)
    before = input_path.read_bytes()
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    calls = _install_fake_cli_run(monkeypatch)
    real_read_bytes = Path.read_bytes
    input_reads = 0

    def count_reads(path: Path) -> bytes:
        nonlocal input_reads
        if path == input_path:
            input_reads += 1
        return real_read_bytes(path)

    def mutate_after_run(**kwargs: object) -> SatBatchCegisResult:
        calls.append(kwargs)
        input_path.write_bytes(format_square(cyclic_square(4)).encode("ascii"))
        return _synthetic_cli_result(
            kwargs["provenance_command"],
            kwargs.get("provenance_input_hashes"),
        )

    monkeypatch.setattr(Path, "read_bytes", count_reads)
    monkeypatch.setattr(sat_batch_cegis, "run_sat_batch_cegis", mutate_after_run)
    arguments = _cli_arguments(input_path, output, best)

    status = sat_batch_cegis.main(arguments)

    assert status == 0
    assert input_reads == 1
    raw = output.read_text(encoding="utf-8")
    payload = json.loads(
        raw,
        parse_constant=lambda value: pytest.fail(f"nonfinite JSON: {value}"),
    )
    assert raw == json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n"
    assert payload["schema"] == "ryser-exact-batched-sat-cegis-v1"
    assert payload["provenance"]["command"] == [
        sys.executable,
        str(Path(sat_batch_cegis.__file__).resolve()),
        *arguments,
    ]
    assert payload["provenance"]["inputs"] == {
        str(input_path.resolve()): hashlib.sha256(before).hexdigest()
    }
    assert payload["is_mathematical_certificate"] is False
    assert payload["backend_unsat_is_mathematical_certificate"] is False
    assert payload["backend_unknown_is_mathematical_certificate"] is False
    assert payload["best_sha256"] == square_sha256(ORDER5_THREE_A)
    assert best.read_text(encoding="ascii") == format_square(
        tuple(tuple(row) for row in payload["best_square"])
    )
    assert "milp" not in raw.lower()
    assert "sat_master_proof" not in raw.lower()


def test_cli_freezes_resolved_input_path_bytes_and_hash_before_retarget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actual_a = tmp_path / "actual-a.txt"
    actual_b = tmp_path / "actual-b.txt"
    bytes_a = format_square(cyclic_square(5)).encode("ascii")
    actual_a.write_bytes(bytes_a)
    actual_b.write_text(format_square(cyclic_square(4)), encoding="ascii")
    literal_input = tmp_path / "input-link.txt"
    literal_input.symlink_to(actual_a)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    real_read_bytes = Path.read_bytes
    reads: list[Path] = []
    calls: list[dict[str, object]] = []

    def track_reads(path: Path) -> bytes:
        reads.append(path)
        return real_read_bytes(path)

    def mutate_and_retarget(**kwargs: object) -> SatBatchCegisResult:
        calls.append(kwargs)
        assert kwargs["initial_blocker_square"] == cyclic_square(5)
        actual_a.write_bytes(b"A-MUTATED-DURING-SOLVE\n")
        literal_input.unlink()
        literal_input.symlink_to(actual_b)
        return _synthetic_cli_result(
            kwargs["provenance_command"],
            kwargs.get("provenance_input_hashes"),
        )

    monkeypatch.setattr(Path, "read_bytes", track_reads)
    monkeypatch.setattr(sat_batch_cegis, "run_sat_batch_cegis", mutate_and_retarget)

    status = sat_batch_cegis.main(
        _cli_arguments(literal_input, output, best)
    )

    assert status == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    frozen_a = actual_a.resolve()
    assert reads == [frozen_a]
    assert payload["source_path"] == str(literal_input)
    assert payload["source_resolved_path"] == str(frozen_a)
    assert payload["source_sha256"] == square_sha256(cyclic_square(5))
    assert payload["provenance"]["inputs"] == {
        str(frozen_a): hashlib.sha256(bytes_a).hexdigest()
    }
    assert literal_input.resolve() == actual_b.resolve()


def test_api_accepts_already_frozen_input_hashes_without_rereading(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "frozen-input.txt"
    input_path.write_bytes(b"ORIGINAL\n")
    digest = hashlib.sha256(b"ORIGINAL\n").hexdigest()
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: _master("UNKNOWN", None),
    )
    monkeypatch.setattr(
        Path,
        "read_bytes",
        lambda path: pytest.fail("frozen input hashes must not be reread"),
    )

    result = _run(
        provenance_input_hashes={str(input_path.resolve()): digest},
    )

    assert result.provenance["inputs"] == {str(input_path.resolve()): digest}


def test_runtime_environment_and_resource_context_are_frozen_before_solve(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    before_cwd = Path.cwd()
    after_cwd = tmp_path / "after-cwd"
    after_cwd.mkdir()
    monkeypatch.setenv("PATH", "/frozen/bin")
    monkeypatch.setenv("LANG", "frozen_LANG.UTF-8")
    monkeypatch.setenv("LC_ALL", "frozen_LC_ALL.UTF-8")
    monkeypatch.setenv("LC_CTYPE", "frozen_LC_CTYPE.UTF-8")
    monkeypatch.setenv("PYTHONHASHSEED", "12345")
    monkeypatch.setenv("TZ", "Frozen/Zone")
    monkeypatch.setenv("SECRET_TOKEN", "must-not-be-recorded")

    def mutate_runtime(*args: object, **kwargs: object) -> SatMasterSolveResult:
        os.environ["PATH"] = "/mutated/bin"
        os.environ["LANG"] = "mutated"
        os.environ["PYTHONHASHSEED"] = "99999"
        os.environ["SECRET_TOKEN"] = "mutated-secret"
        os.chdir(after_cwd)
        return _master("UNKNOWN", None)

    monkeypatch.setattr(sat_batch_cegis, "solve_sat_master", mutate_runtime)
    try:
        result = _run()
    finally:
        os.chdir(before_cwd)

    assert result.provenance["working_directory"] == str(before_cwd)
    assert result.provenance["environment"] == {
        "LANG": "frozen_LANG.UTF-8",
        "LC_ALL": "frozen_LC_ALL.UTF-8",
        "LC_CTYPE": "frozen_LC_CTYPE.UTF-8",
        "PATH": "/frozen/bin",
        "PYTHONHASHSEED": "12345",
        "TZ": "Frozen/Zone",
    }
    assert "SECRET_TOKEN" not in result.provenance["environment"]
    resource_limits = result.provenance["resource_limits"]
    assert {"RLIMIT_CPU", "RLIMIT_NOFILE", "RLIMIT_STACK"} <= set(
        resource_limits
    )
    for limit in resource_limits.values():
        assert set(limit) == {"soft", "hard"}
        assert all(
            type(value) is int or value == "infinity"
            for value in limit.values()
        )
    assert json.dumps(
        sat_batch_cegis._result_to_json(result),
        sort_keys=True,
        allow_nan=False,
    )


def test_production_module_does_not_import_scipy_or_milp() -> None:
    source = Path(sat_batch_cegis.__file__).read_text(encoding="utf-8")
    import_lines = [
        line.strip()
        for line in source.splitlines()
        if line.strip().startswith(("import ", "from "))
    ]
    assert all("scipy" not in line.lower() for line in import_lines)
    assert all("milp" not in line.lower() for line in import_lines)


def test_result_deeply_snapshots_nested_evidence_and_remains_json_serializable() -> None:
    base = _synthetic_cli_result(("python", "sat_batch_cegis.py"))
    history = [dict(base.history[0])]
    witness = list(history[0]["cell_sat_witness"])
    history[0]["cell_sat_witness"] = witness
    history[0]["cell_sat_witness_columns"] = witness
    configuration = dict(base.configuration)
    dependencies = dict(base.dependencies)
    command = ["python", "sat_batch_cegis.py"]
    provenance = dict(base.provenance)
    provenance["command"] = command
    provenance["nested"] = {"labels": ["frozen"]}
    result = replace(
        base,
        history=history,  # type: ignore[arg-type]
        configuration=configuration,
        dependencies=dependencies,
        provenance=provenance,
    )

    witness[0], witness[1] = witness[1], witness[0]
    history[0]["iteration"] = 999
    configuration["max_iterations"] = 999
    dependencies["python"] = "mutated"
    command.append("--mutated")
    provenance["nested"]["labels"].append("mutated")  # type: ignore[index,union-attr]

    assert result.history[0]["iteration"] == 1
    assert result.history[0]["cell_sat_witness"] == tuple(
        base.history[0]["cell_sat_witness"]
    )
    assert result.configuration["max_iterations"] == 1
    assert result.dependencies["python"] == "test"
    assert result.provenance["command"] == (
        "python",
        "sat_batch_cegis.py",
    )
    assert result.provenance["nested"]["labels"] == ("frozen",)
    with pytest.raises(TypeError):
        result.provenance["inputs"] = {"forged": "0" * 64}
    with pytest.raises((AttributeError, TypeError)):
        result.provenance["command"].append("--forged")
    with pytest.raises(TypeError):
        result.history[0]["cell_sat_witness"][0] = 999
    assert json.dumps(
        sat_batch_cegis._result_to_json(result),
        sort_keys=True,
        allow_nan=False,
    )


def test_result_uses_non_dict_recursive_frozen_mappings_and_explicit_thaw() -> None:
    result = _synthetic_cli_result(("python", "sat_batch_cegis.py"))

    def assert_no_mutable_containers(value: object) -> None:
        assert type(value) not in {dict, list}
        if isinstance(value, Mapping):
            assert not isinstance(value, dict)
            for item in value.values():
                assert_no_mutable_containers(item)
        elif type(value) is tuple:
            for item in value:
                assert_no_mutable_containers(item)

    for evidence in (
        result.history,
        result.configuration,
        result.dependencies,
        result.provenance,
    ):
        assert_no_mutable_containers(evidence)

    with pytest.raises(TypeError):
        dict.__setitem__(result.provenance, "forged", True)

    first = sat_batch_cegis._result_to_json(result)
    second = sat_batch_cegis._result_to_json(result)
    assert type(first) is dict
    assert type(first["history"]) is list
    assert type(first["history"][0]) is dict
    assert type(first["provenance"]["command"]) is list
    assert json.dumps(first, sort_keys=True, allow_nan=False) == json.dumps(
        second,
        sort_keys=True,
        allow_nan=False,
    )

    first["provenance"]["command"].append("--forged")
    first["history"][0]["iteration"] = 999
    assert result.provenance["command"] == (
        "python",
        "sat_batch_cegis.py",
    )
    assert result.history[0]["iteration"] == 1


def test_frozen_mapping_rejects_slot_reassignment_and_deletion() -> None:
    result = _synthetic_cli_result(("python", "sat_batch_cegis.py"))
    history_entry = result.history[0]
    forged_history = tuple(
        (
            key,
            True if key == "master_is_mathematical_certificate" else value,
        )
        for key, value in history_entry.items()
    )

    with pytest.raises((AttributeError, TypeError)):
        history_entry._items = forged_history  # type: ignore[attr-defined]
    with pytest.raises((AttributeError, TypeError)):
        result.provenance._items = (  # type: ignore[attr-defined]
            ("backend_unsat_is_mathematical_certificate", True),
        )
    with pytest.raises((AttributeError, TypeError)):
        del history_entry._items  # type: ignore[attr-defined]
    with pytest.raises((AttributeError, TypeError)):
        history_entry.__init__(forged_history)  # type: ignore[attr-defined]

    assert history_entry["master_is_mathematical_certificate"] is False
    assert "backend_unsat_is_mathematical_certificate" not in result.provenance


def test_result_class_is_sealed_against_validation_bypass() -> None:
    with pytest.raises(TypeError, match="cannot be subclassed"):
        class ForgedSatBatchCegisResult(SatBatchCegisResult):
            def __post_init__(self) -> None:
                pass


def test_result_rejects_history_with_missing_schema_key() -> None:
    base = _synthetic_cli_result(("python", "sat_batch_cegis.py"))
    entry = dict(base.history[0])
    del entry["cell_sat_propagations"]

    with pytest.raises(ValueError, match="history.*schema|keys"):
        replace(base, history=(entry,))


def test_result_rejects_forged_exact_and_enumerated_history_counts() -> None:
    base = _synthetic_cli_result(("python", "sat_batch_cegis.py"))
    entry = dict(base.history[0])
    entry["exact_transversal_count"] = 4

    with pytest.raises(ValueError, match="exact|enumerated"):
        replace(base, history=(entry,))


def test_result_rejects_final_blockers_disagreeing_with_history_arithmetic() -> None:
    base = _synthetic_cli_result(("python", "sat_batch_cegis.py"))

    with pytest.raises(ValueError, match="blockers_after|final blockers"):
        replace(base, blockers=base.blockers[:-1])


def test_result_rejects_best_count_disagreeing_with_recomputed_square() -> None:
    base = _synthetic_cli_result(("python", "sat_batch_cegis.py"))

    with pytest.raises(ValueError, match="best_count|best square"):
        replace(base, best_count=2)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"is_mathematical_certificate": True}, "certificate"),
        ({"backend_unsat_is_mathematical_certificate": True}, "certificate"),
        ({"backend_unknown_is_mathematical_certificate": True}, "certificate"),
        ({"elapsed_seconds": float("nan")}, "finite"),
        ({"best_count": None}, "best"),
        ({"status": "ZERO_FOUND", "best_count": 3}, "ZERO_FOUND"),
        ({"blockers": ()}, "initial_blockers|prefix"),
    ],
)
def test_result_rejects_invalid_or_nonfinite_public_state(
    changes: dict[str, object],
    message: str,
) -> None:
    base = _synthetic_cli_result(("python", "sat_batch_cegis.py"))
    with pytest.raises(ValueError, match=message):
        replace(base, **changes)


def test_api_rejects_nonfinite_cell_sat_evidence_at_result_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_sat_master",
        lambda *args, **kwargs: _master("SAT", ORDER5_THREE_A),
    )
    valid = _cell_sat(ORDER5_THREE_A)
    monkeypatch.setattr(
        sat_batch_cegis,
        "solve_transversal",
        lambda square: replace(valid, elapsed_seconds=float("nan")),
    )

    with pytest.raises(ValueError, match="finite"):
        _run(max_iterations=1)


@pytest.mark.parametrize("location", ["history", "provenance"])
def test_result_rejects_nested_certificate_overclaims(location: str) -> None:
    base = _synthetic_cli_result(("python", "sat_batch_cegis.py"))
    if location == "history":
        history = [dict(base.history[0])]
        history[0]["master_is_mathematical_certificate"] = True
        changes: dict[str, object] = {"history": history}
    else:
        provenance = dict(base.provenance)
        provenance["backend_unsat_is_mathematical_certificate"] = True
        changes = {"provenance": provenance}

    with pytest.raises(ValueError, match="certificate"):
        replace(base, **changes)


def test_real_order3_complete_seed_closes_as_backend_unsat_only() -> None:
    result = run_sat_batch_cegis(
        initial_blocker_square=cyclic_square(3),
        expected_initial_count=3,
        batch_size=1,
        max_blockers=4,
        max_iterations=2,
        selection_seed=3,
        prop_limit=None,
    )

    assert result.status == "BACKEND_UNSAT"
    assert result.completed_iterations == 0
    assert result.best_square is None
    assert len(result.blockers) == 3
    assert result.history[0]["stop_reason"] == "BACKEND_UNSAT"
    assert result.is_mathematical_certificate is False
    assert result.backend_unsat_is_mathematical_certificate is False


def test_real_order5_one_bounded_round_has_all_independent_evidence() -> None:
    result = run_sat_batch_cegis(
        initial_blocker_square=cyclic_square(5),
        expected_initial_count=15,
        batch_size=2,
        max_blockers=30,
        max_iterations=1,
        selection_seed=19,
        prop_limit=1_000_000,
    )

    assert result.status == "ITERATION_LIMIT"
    assert result.completed_iterations == 1
    assert result.best_square is not None
    assert result.best_count == count_transversals(result.best_square)
    entry = result.history[0]
    assert entry["exact_transversal_count"] == entry[
        "enumerated_transversal_count"
    ]
    assert entry["old_blocker_overlap"] == 0
    assert entry["cell_sat_status"] == "SAT"
    assert tuple(entry["cell_sat_witness_columns"]) in (
        enumerate_transversal_positions(result.best_square)
    )
    assert entry["blockers_added"] == 2
    assert entry["stop_reason"] == "ITERATION_LIMIT"


def test_real_order3_cli_publishes_backend_status_with_explicit_marker(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = tmp_path / "order3.txt"
    input_path.write_text(format_square(cyclic_square(3)), encoding="ascii")
    output = tmp_path / "result.json"
    companion = tmp_path / "best.txt"
    arguments = _order3_cli_arguments(input_path, output, companion)

    status = sat_batch_cegis.main(arguments)

    captured = capsys.readouterr()
    assert status == 0
    summary = json.loads(captured.out)
    payload = json.loads(output.read_text(encoding="utf-8"))
    marker = "# NO CHECKED SAT CANDIDATE\n"
    marker_bytes = marker.encode("ascii")
    assert summary["status"] == payload["status"] == "BACKEND_UNSAT"
    assert summary["best_count"] is None
    assert summary["best_sha256"] is None
    assert payload["best_square"] is None
    assert payload["best_count"] is None
    assert payload["best_sha256"] is None
    assert payload["companion_artifact"] == {
        "kind": "no-checked-sat-candidate-marker",
        "encoding": "ascii",
        "text": marker,
        "sha256": hashlib.sha256(marker_bytes).hexdigest(),
    }
    assert companion.read_bytes() == marker_bytes
    assert payload["history"][0]["master_is_mathematical_certificate"] is False
    assert payload["backend_unsat_is_mathematical_certificate"] is False


def test_real_order5_cli_publishes_canonical_square_companion_metadata(
    tmp_path: Path,
) -> None:
    input_path = _write_cli_input(tmp_path)
    output = tmp_path / "result.json"
    companion = tmp_path / "best.txt"

    status = sat_batch_cegis.main(_cli_arguments(input_path, output, companion))

    assert status == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    companion_bytes = companion.read_bytes()
    companion_text = companion_bytes.decode("ascii")
    assert payload["best_square"] is not None
    assert payload["best_count"] == 3
    assert payload["best_sha256"] == square_sha256(
        tuple(tuple(row) for row in payload["best_square"])
    )
    assert payload["companion_artifact"] == {
        "kind": "canonical-square",
        "encoding": "ascii",
        "text": companion_text,
        "sha256": hashlib.sha256(companion_bytes).hexdigest(),
    }
    assert companion_text == format_square(
        tuple(tuple(row) for row in payload["best_square"])
    )
