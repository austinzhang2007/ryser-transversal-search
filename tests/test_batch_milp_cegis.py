from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import sys

import pytest

import batch_milp_cegis
from batch_milp_cegis import (
    BatchMilpCegisResult,
    run_batch_milp_cegis,
    select_position_batch,
    stable_unique_positions,
)
from latin_generators import cyclic_square, square_sha256
from latin_verifier import format_square
from milp_cegis import MilpSolveResult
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
    square: tuple[tuple[int, ...], ...] | None,
    *,
    status: str = "OPTIMAL",
    seed: int = 101,
) -> MilpSolveResult:
    status_code = {
        "OPTIMAL": 0,
        "LIMIT_REACHED": 1,
        "INFEASIBLE": 2,
        "SOLVER_ERROR": 4,
    }[status]
    return MilpSolveResult(
        status=status,
        square=square,
        objective_seed=seed,
        objective_value=0.0 if square is not None else None,
        backend_status_code=status_code,
        backend_message=f"synthetic {status}",
        solver={
            "backend": "synthetic",
            "status": status,
            "status_code": status_code,
            "solution_available": square is not None,
        },
        is_mathematical_certificate=False,
    )


def _sat(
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
        elapsed_seconds=0.01,
    )


def _run(
    *,
    initial: tuple[tuple[int, ...], ...] | None = None,
    expected: int | None = None,
    batch_size: int | None = 2,
    max_blockers: int = 30,
    max_iterations: int = 3,
    selection_seed: int = 19,
    objective_seed: int = 101,
    **kwargs: object,
) -> BatchMilpCegisResult:
    square = cyclic_square(5) if initial is None else initial
    initial_count = count_transversals(square) if expected is None else expected
    return run_batch_milp_cegis(
        initial_blocker_square=square,
        expected_initial_count=initial_count,
        batch_size=batch_size,
        max_blockers=max_blockers,
        max_iterations=max_iterations,
        selection_seed=selection_seed,
        objective_seed=objective_seed,
        **kwargs,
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
def test_stable_unique_positions_rejects_malformed_inputs(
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
    ],
)
def test_stable_unique_positions_requires_inner_non_string_sequence(
    position: object,
) -> None:
    with pytest.raises(ValueError, match="non-string sequence"):
        stable_unique_positions(3, (position,))  # type: ignore[arg-type]


def test_select_position_batch_is_input_order_independent_and_sha_ranked() -> None:
    positions = (
        (0, 1, 2),
        (2, 0, 1),
        (1, 2, 0),
        (0, 1, 2),
    )

    selected = select_position_batch(positions, limit=2, seed=19)

    assert selected == select_position_batch(
        tuple(reversed(positions)), limit=2, seed=19
    )
    assert len(selected) == 2
    assert select_position_batch(positions, limit=None, seed=19) == (
        (0, 1, 2),
        (2, 0, 1),
        (1, 2, 0),
    )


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


def test_initial_expected_count_checks_enumerator_and_dp_before_master(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: pytest.fail("master must not be called"),
    )

    with pytest.raises(ValueError, match="expected_initial_count"):
        _run(expected=14)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("expected_initial_count", 0),
        ("expected_initial_count", True),
        ("batch_size", 0),
        ("batch_size", True),
        ("max_blockers", 0),
        ("max_blockers", True),
        ("max_iterations", 0),
        ("max_iterations", True),
        ("selection_seed", 0),
        ("selection_seed", True),
        ("objective_seed", 0),
        ("objective_seed", True),
        ("time_limit", 0),
        ("node_limit", 0),
        ("mip_rel_gap", -0.1),
    ],
)
def test_configuration_validation_happens_before_master(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: object,
) -> None:
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: pytest.fail("master must not be called"),
    )
    arguments: dict[str, object] = (
        {"expected": value}
        if name == "expected_initial_count"
        else {name: value}
    )

    with pytest.raises(ValueError):
        _run(**arguments)


def test_rejects_blocker_budget_smaller_than_initial_count_before_master(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: pytest.fail("master must not be called"),
    )

    with pytest.raises(ValueError, match="max_blockers"):
        _run(max_blockers=14)


def test_mocked_rounds_add_and_defer_exact_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    masters = iter((_master(ORDER5_THREE_A), _master(ORDER5_THREE_B)))
    calls: list[dict[str, object]] = []

    def solve(order: int, blockers: object, seed: int, **kwargs: object) -> object:
        calls.append(
            {
                "order": order,
                "blockers": blockers,
                "seed": seed,
                **kwargs,
            }
        )
        return next(masters)

    monkeypatch.setattr(batch_milp_cegis, "solve_milp_master", solve)

    result = _run(max_blockers=18, max_iterations=5)

    assert result.status == "BLOCKER_LIMIT"
    assert result.completed_iterations == 2
    assert len(result.initial_blockers) == 15
    assert len(result.blockers) == 18
    assert [entry["blockers_before"] for entry in result.history] == [15, 17]
    assert [entry["blockers_after"] for entry in result.history] == [17, 18]
    assert [entry["fresh_blockers_discovered"] for entry in result.history] == [
        3,
        3,
    ]
    assert [entry["blockers_added"] for entry in result.history] == [2, 1]
    assert [entry["blockers_deferred"] for entry in result.history] == [1, 2]
    assert [entry["selection_seed"] for entry in result.history] == [19, 20]
    assert [entry["objective_seed"] for entry in result.history] == [101, 102]
    assert all(entry["old_blocker_overlap"] == 0 for entry in result.history)
    assert all(
        entry["exact_transversal_count"]
        == entry["enumerated_transversal_count"]
        == 3
        for entry in result.history
    )
    assert all(call["objective_mode"] == "feasibility" for call in calls)
    assert calls[0]["blockers"] == result.initial_blockers
    assert calls[1]["blockers"] == result.blockers[:17]
    assert [entry["stop_reason"] for entry in result.history] == [
        None,
        "BLOCKER_LIMIT",
    ]


def test_iteration_limit_is_checked_after_recorded_round(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: _master(ORDER5_THREE_A),
    )

    result = _run(max_iterations=1, max_blockers=30)

    assert result.status == "ITERATION_LIMIT"
    assert result.completed_iterations == 1
    assert len(result.history) == 1
    assert result.history[0]["blockers_added"] == 2
    assert result.history[0]["stop_reason"] == "ITERATION_LIMIT"


@pytest.mark.parametrize(
    ("backend_status", "expected_status"),
    [
        ("INFEASIBLE", "BACKEND_INFEASIBLE"),
        ("LIMIT_REACHED", "BACKEND_LIMIT_REACHED"),
        ("SOLVER_ERROR", "BACKEND_FAILURE"),
    ],
)
def test_backend_without_incumbent_has_distinct_stop_status(
    monkeypatch: pytest.MonkeyPatch,
    backend_status: str,
    expected_status: str,
) -> None:
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: _master(None, status=backend_status),
    )

    result = _run()

    assert result.status == expected_status
    assert result.completed_iterations == 0
    assert result.history == (
        {
            "iteration": 1,
            "blockers_before": 15,
            "blockers_after": 15,
            "objective_seed": 101,
            "selection_seed": 19,
            "candidate_sha256": None,
            "exact_transversal_count": None,
            "enumerated_transversal_count": None,
            "old_blocker_overlap": None,
            "fresh_blockers_discovered": 0,
            "blockers_added": 0,
            "blockers_deferred": 0,
            "solver": {
                "backend": "synthetic",
                "status": backend_status,
                "status_code": {
                    "INFEASIBLE": 2,
                    "LIMIT_REACHED": 1,
                    "SOLVER_ERROR": 4,
                }[backend_status],
                "solution_available": False,
            },
            "sat_status": None,
            "sat_witness": None,
            "sat_witness_columns": None,
            "sat_decisions": None,
            "sat_propagations": None,
            "sat_proof_clauses": None,
            "sat_proof_verified": None,
            "sat_elapsed_seconds": None,
            "stop_reason": expected_status,
        },
    )
    assert result.is_mathematical_certificate is False
    assert result.backend_infeasible_is_mathematical_certificate is False


def test_validated_limit_incumbent_adds_batch_then_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def solve(*args: object, **kwargs: object) -> MilpSolveResult:
        nonlocal calls
        calls += 1
        if calls > 1:
            raise AssertionError("must not start another master")
        return _master(ORDER5_THREE_A, status="LIMIT_REACHED")

    monkeypatch.setattr(batch_milp_cegis, "solve_milp_master", solve)

    result = _run(max_blockers=30, max_iterations=5)

    assert result.status == "BACKEND_LIMIT_REACHED"
    assert result.completed_iterations == 1
    assert result.history[0]["blockers_added"] == 2
    assert result.history[0]["solver"]["status"] == "LIMIT_REACHED"
    assert result.history[0]["sat_witness_columns"] is not None
    assert result.history[0]["stop_reason"] == "BACKEND_LIMIT_REACHED"
    assert len(result.blockers) == 17


def test_zero_candidate_has_priority_over_limit_and_blocker_budgets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_enumerator = batch_milp_cegis.enumerate_transversal_positions
    calls = 0

    def enumerate_after_initial(square: object) -> object:
        nonlocal calls
        calls += 1
        if calls == 1:
            return original_enumerator(square)
        return ()

    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: _master(
            cyclic_square(5), status="LIMIT_REACHED"
        ),
    )
    monkeypatch.setattr(
        batch_milp_cegis,
        "enumerate_transversal_positions",
        enumerate_after_initial,
    )
    original_counter = batch_milp_cegis.count_transversals
    count_calls = 0

    def count_after_initial(square: object) -> int:
        nonlocal count_calls
        count_calls += 1
        return original_counter(square) if count_calls == 1 else 0

    monkeypatch.setattr(batch_milp_cegis, "count_transversals", count_after_initial)
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_transversal",
        lambda square: _sat(cyclic_square(5), status="UNSAT", columns=None),
    )

    result = _run(max_blockers=16, max_iterations=1)

    assert result.status == "ZERO_TRANSVERSAL_CANDIDATE"
    assert result.completed_iterations == 1
    assert result.best_count == 0
    assert result.history[0]["blockers_added"] == 0
    assert result.history[0]["sat_status"] == "UNSAT"
    assert result.history[0]["stop_reason"] == "ZERO_TRANSVERSAL_CANDIDATE"


def test_dp_enumerator_disagreement_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_enumerator = batch_milp_cegis.enumerate_transversal_positions
    calls = 0

    def disagree_after_initial(square: object) -> object:
        nonlocal calls
        calls += 1
        positions = original_enumerator(square)
        return positions if calls == 1 else positions[:-1]

    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: _master(ORDER5_THREE_A),
    )
    monkeypatch.setattr(
        batch_milp_cegis,
        "enumerate_transversal_positions",
        disagree_after_initial,
    )

    with pytest.raises(AssertionError, match="DP and enumeration"):
        _run()


def test_positive_dp_and_unsat_disagreement_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: _master(ORDER5_THREE_A),
    )
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_transversal",
        lambda square: _sat(ORDER5_THREE_A, status="UNSAT", columns=None),
    )

    with pytest.raises(AssertionError, match="DP.*SAT"):
        _run()


def test_sat_witness_must_occur_in_concrete_enumeration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_enumerator = batch_milp_cegis.enumerate_transversal_positions
    calls = 0

    def enumerate_after_initial(square: object) -> object:
        nonlocal calls
        calls += 1
        positions = original_enumerator(square)
        return positions if calls == 1 else positions[:-1]

    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: _master(ORDER5_THREE_A),
    )
    monkeypatch.setattr(
        batch_milp_cegis,
        "enumerate_transversal_positions",
        enumerate_after_initial,
    )
    monkeypatch.setattr(
        batch_milp_cegis,
        "count_transversals",
        lambda square: (
            15 if tuple(tuple(row) for row in square) == cyclic_square(5) else 2
        ),
    )
    missing_witness = enumerate_transversal_positions(ORDER5_THREE_A)[-1]
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_transversal",
        lambda square: _sat(ORDER5_THREE_A, columns=missing_witness),
    )

    with pytest.raises(AssertionError, match="enumeration"):
        _run()


def test_sat_boolean_witness_is_an_invariant_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: _master(ORDER5_THREE_A),
    )
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_transversal",
        lambda square: _sat(
            ORDER5_THREE_A,
            # Numerically this is the genuine witness (4, 0, 1, 3, 2), so
            # validate_witness alone would accept it.  Strict position typing
            # must reject the boolean before it is stored in history.
            columns=(4, False, 1, 3, 2),  # type: ignore[arg-type]
        ),
    )

    with pytest.raises(AssertionError, match="malformed cell-SAT witness"):
        _run()


def test_old_blocker_overlap_is_an_invariant_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: _master(cyclic_square(5)),
    )

    with pytest.raises(AssertionError, match="old blocker overlap"):
        _run()


def test_result_serializes_configuration_dependencies_and_provenance(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    provenance_input = tmp_path / "seed-note.txt"
    provenance_input.write_text("seed\n", encoding="ascii")
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: _master(None, status="INFEASIBLE"),
    )

    result = _run(
        batch_size=None,
        time_limit=2.5,
        node_limit=12,
        mip_rel_gap=0.0,
        solver_options={"presolve": True},
        provenance_command=("python", "batch_milp_cegis.py", "--demo"),
        provenance_input_files=(provenance_input,),
    )
    payload = asdict(result)
    serialized = json.dumps(payload, allow_nan=False, sort_keys=True)

    assert json.loads(serialized)["configuration"] == {
        "batch_size": None,
        "expected_initial_count": 15,
        "max_blockers": 30,
        "max_iterations": 3,
        "mip_rel_gap": 0.0,
        "node_limit": 12,
        "objective_mode": "feasibility",
        "objective_seed": 101,
        "order": 5,
        "selection_seed": 19,
        "solver_options": {"presolve": True},
        "time_limit": 2.5,
    }
    assert {"python", "numpy", "scipy", "highs_backend"} <= result.dependencies.keys()
    assert result.provenance["command"] == [
        "python",
        "batch_milp_cegis.py",
        "--demo",
    ]
    assert str(provenance_input.resolve()) in result.provenance["inputs"]
    assert result.provenance["api_configuration"] == result.configuration
    assert result.provenance["dependencies"] == result.dependencies
    assert result.initial_count == 15
    assert result.initial_square_sha256 == square_sha256(cyclic_square(5))
    assert result.provenance["invocation"] == "recorded-command"


def test_default_api_provenance_has_no_fake_replay_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        batch_milp_cegis,
        "solve_milp_master",
        lambda *args, **kwargs: _master(None, status="INFEASIBLE"),
    )

    result = _run()

    assert result.provenance["command"] == []
    assert result.provenance["invocation"] == "python-api"
    assert result.provenance["api_configuration"] == result.configuration
    assert "--initial-square-sha256" not in json.dumps(result.provenance)


def _cli_arguments(input_path: Path, output: Path, best: Path) -> list[str]:
    return [
        "--initial-blocker-square",
        str(input_path),
        "--expected-initial-count",
        "15",
        "--batch-size",
        "1",
        "--max-blockers",
        "16",
        "--max-iterations",
        "1",
        "--selection-seed",
        "19",
        "--objective-seed",
        "101",
        "--time-limit",
        "10",
        "--node-limit",
        "10000",
        "--mip-rel-gap",
        "0",
        "--output",
        str(output),
        "--best-square",
        str(best),
    ]


@pytest.mark.parametrize("existing", ["output", "best"])
def test_cli_rejects_each_existing_target_before_reading_input_or_master(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    existing: str,
) -> None:
    input_path = tmp_path / "input.txt"
    input_path.write_text(format_square(cyclic_square(5)), encoding="ascii")
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    target = output if existing == "output" else best
    target.write_bytes(b"KEEP\n")
    monkeypatch.setattr(
        batch_milp_cegis,
        "read_square",
        lambda path: pytest.fail("input must not be read"),
    )
    monkeypatch.setattr(
        batch_milp_cegis,
        "run_batch_milp_cegis",
        lambda **kwargs: pytest.fail("master must not be called"),
    )

    status = batch_milp_cegis.main(_cli_arguments(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "already exists" in captured.err
    assert target.read_bytes() == b"KEEP\n"


@pytest.mark.parametrize("alias", ["input-output", "input-best", "outputs"])
def test_cli_rejects_all_path_aliases_before_reading_input_or_master(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    alias: str,
) -> None:
    input_path = tmp_path / "input.txt"
    input_path.write_text(format_square(cyclic_square(5)), encoding="ascii")
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    if alias == "input-output":
        output = input_path
    elif alias == "input-best":
        best = input_path
    else:
        best = output
    original = input_path.read_bytes()
    monkeypatch.setattr(
        batch_milp_cegis,
        "read_square",
        lambda path: pytest.fail("input must not be read"),
    )
    monkeypatch.setattr(
        batch_milp_cegis,
        "run_batch_milp_cegis",
        lambda **kwargs: pytest.fail("master must not be called"),
    )

    status = batch_milp_cegis.main(_cli_arguments(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "alias" in captured.err or "different" in captured.err
    assert input_path.read_bytes() == original


def test_cli_exclusively_writes_json_and_best_square(tmp_path: Path) -> None:
    input_path = tmp_path / "input.txt"
    input_path.write_text(format_square(cyclic_square(5)), encoding="ascii")
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"

    arguments = _cli_arguments(input_path, output, best)
    status = batch_milp_cegis.main(arguments)

    assert status == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["schema"] == "ryser-batched-all-position-milp-cegis-v1"
    assert payload["backend_infeasible_is_mathematical_certificate"] is False
    assert payload["completed_iterations"] == 1
    assert payload["provenance"]["invocation"] == "recorded-command"
    assert payload["provenance"]["command"] == [
        sys.executable,
        str(Path(batch_milp_cegis.__file__).resolve()),
        *arguments,
    ]
    assert best.read_text(encoding="ascii") == format_square(
        tuple(tuple(row) for row in payload["best_square"])
    )
    with pytest.raises(FileExistsError):
        batch_milp_cegis.write_text_exclusive(
            output, "overwrite", encoding="utf-8"
        )


def test_real_order3_closed_loop_reports_backend_only_infeasibility() -> None:
    result = run_batch_milp_cegis(
        initial_blocker_square=cyclic_square(3),
        expected_initial_count=3,
        batch_size=None,
        max_blockers=4,
        max_iterations=2,
        selection_seed=3,
        objective_seed=7,
    )

    assert result.status == "BACKEND_INFEASIBLE"
    assert result.completed_iterations == 0
    assert result.best_square is None
    assert len(result.blockers) == 3
    assert result.is_mathematical_certificate is False
    assert result.history[0]["stop_reason"] == "BACKEND_INFEASIBLE"


def test_real_order5_one_iteration_smoke() -> None:
    result = _run(
        batch_size=2,
        max_blockers=30,
        max_iterations=1,
        time_limit=10.0,
        node_limit=10_000,
        mip_rel_gap=0.0,
    )

    assert result.status == "ITERATION_LIMIT"
    assert result.completed_iterations == 1
    assert result.best_square is not None
    assert result.best_count == count_transversals(result.best_square)
    entry = result.history[0]
    assert entry["old_blocker_overlap"] == 0
    assert entry["blockers_added"] == 2
    assert entry["fresh_blockers_discovered"] == entry["exact_transversal_count"]
    assert entry["solver"]["objective_mode"] == "feasibility"
    assert entry["stop_reason"] == "ITERATION_LIMIT"
