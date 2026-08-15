import json
from dataclasses import asdict
from itertools import permutations
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import sparse

import milp_cegis
from latin_generators import cyclic_square
from latin_verifier import validate_latin
from transversal_counter import count_transversals


def _position_transversals(square: tuple[tuple[int, ...], ...]) -> tuple[tuple[int, ...], ...]:
    """Independently enumerate all column permutations that are transversals."""

    order = len(square)
    return tuple(
        columns
        for columns in permutations(range(order))
        if len({square[row][columns[row]] for row in range(order)}) == order
    )


def _is_blocked(
    square: tuple[tuple[int, ...], ...],
    columns: tuple[int, ...],
) -> bool:
    return len({square[row][columns[row]] for row in range(len(square))}) < len(
        square
    )


def _encoded_binary_solution(
    square: tuple[tuple[int, ...], ...],
    blockers: tuple[tuple[int, ...], ...] = (),
) -> tuple[milp_cegis.MilpModel, np.ndarray]:
    model = milp_cegis.build_milp(len(square), blockers, objective_seed=1)
    values = np.zeros(model.variable_count)
    for row, square_row in enumerate(square):
        for column, symbol in enumerate(square_row):
            values[model.x_index(row, column, symbol)] = 1.0
    for blocker_index, blocker in enumerate(blockers):
        present = {square[row][blocker[row]] for row in range(len(square))}
        absent = sorted(set(range(len(square))) - present)
        if not absent:
            raise AssertionError("test fixture square does not satisfy blocker")
        values[model.missing_index(blocker_index, absent[0])] = 1.0
    return model, values


def _backend_result(
    status: int,
    values: np.ndarray | None,
    *,
    message: str = "synthetic backend result",
) -> SimpleNamespace:
    return SimpleNamespace(
        status=status,
        x=values,
        fun=7.0 if values is not None else None,
        message=message,
        success=status == 0,
        mip_node_count=3,
        mip_gap=0.0,
        mip_dual_bound=7.0,
    )


def test_build_milp_uses_sparse_one_hot_and_missing_variables() -> None:
    blocker = (0, 1, 2)
    model = milp_cegis.build_milp(
        order=3,
        blockers=(blocker,),
        objective_seed=17,
    )
    repeated = milp_cegis.build_milp(
        order=3,
        blockers=(blocker,),
        objective_seed=17,
    )

    assert model.variable_count == 3**3 + 3
    assert model.x_variable_count == 3**3
    assert sparse.issparse(model.constraints.A)
    assert model.constraints.A.shape == (3 * 3**2 + 3**2 + 1, 3**3 + 3)
    assert np.array_equal(model.objective, repeated.objective)
    assert np.all(model.objective == np.floor(model.objective))
    assert np.all(model.integrality[: 3**3] == 1)
    assert np.all(model.integrality[3**3 :] == 0)

    # Reduced normalization is encoded in bounds, including both fixed axes.
    for column in range(3):
        for symbol in range(3):
            index = model.x_index(0, column, symbol)
            expected = float(symbol == column)
            assert model.bounds.lb[index] == expected
            assert model.bounds.ub[index] == expected


def test_build_milp_feasibility_mode_has_zero_objective() -> None:
    model = milp_cegis.build_milp(
        order=3,
        blockers=((0, 1, 2),),
        objective_seed=7,
        objective_mode="feasibility",
    )

    assert np.all(model.objective == 0)
    for row in range(3):
        for symbol in range(3):
            index = model.x_index(row, 0, symbol)
            expected = float(symbol == row)
            assert model.bounds.lb[index] == expected
            assert model.bounds.ub[index] == expected


def test_build_milp_target_mode_maximizes_cell_agreement_without_perturbation() -> None:
    target = cyclic_square(5)
    model = milp_cegis.build_milp(
        order=5,
        blockers=(),
        objective_seed=20260804,
        objective_mode="target",
        target_square=target,
    )

    assert model.target_square == target
    for row in range(5):
        for column in range(5):
            target_index = model.x_index(row, column, target[row][column])
            assert model.objective[target_index] == -1.0
            alternatives = [
                model.objective[model.x_index(row, column, symbol)]
                for symbol in range(5)
                if symbol != target[row][column]
            ]
            assert alternatives == [0.0] * 4


def test_target_mode_requires_a_reduced_latin_target_and_other_modes_reject_it() -> None:
    with pytest.raises(ValueError, match="target_square is required"):
        milp_cegis.build_milp(3, (), 1, objective_mode="target")
    with pytest.raises(ValueError, match="only valid"):
        milp_cegis.build_milp(
            3,
            (),
            1,
            objective_mode="feasibility",
            target_square=cyclic_square(3),
        )
    with pytest.raises(ValueError, match="reduced Latin"):
        milp_cegis.build_milp(
            3,
            (),
            1,
            objective_mode="target",
            target_square=((0, 1, 2), (2, 0, 1), (1, 2, 0)),
        )


def test_target_master_returns_the_target_when_it_satisfies_all_constraints() -> None:
    target = cyclic_square(5)
    result = milp_cegis.solve_milp_master(
        order=5,
        blockers=(),
        objective_seed=20260805,
        objective_mode="target",
        target_square=target,
    )

    assert result.status == "OPTIMAL"
    assert result.square == target


def test_unblocked_order_three_master_returns_reduced_latin_square() -> None:
    result = milp_cegis.solve_milp_master(
        order=3,
        blockers=(),
        objective_seed=31,
    )

    assert result.status == "OPTIMAL"
    assert result.square is not None
    assert validate_latin(result.square).is_latin
    assert result.square[0] == (0, 1, 2)
    assert tuple(row[0] for row in result.square) == (0, 1, 2)


def test_feasible_master_square_satisfies_every_supplied_position_blocker() -> None:
    blocker = tuple(range(5))
    assert not _is_blocked(cyclic_square(5), blocker)

    result = milp_cegis.solve_milp_master(
        order=5,
        blockers=(blocker,),
        objective_seed=53,
    )

    assert result.status == "OPTIMAL"
    assert result.square is not None
    assert validate_latin(result.square).is_latin
    assert _is_blocked(result.square, blocker)


def test_all_independently_enumerated_order_three_positions_make_master_infeasible() -> None:
    unique_reduced = cyclic_square(3)
    blockers = _position_transversals(unique_reduced)
    assert blockers == ((0, 1, 2), (1, 2, 0), (2, 0, 1))

    result = milp_cegis.solve_milp_master(
        order=3,
        blockers=blockers,
        objective_seed=71,
    )

    assert result.status == "INFEASIBLE"
    assert result.square is None
    assert result.backend_status_code == 2
    assert result.is_mathematical_certificate is False


@pytest.mark.parametrize(
    "blocker",
    [
        (0, 1),
        (0, 0, 2),
        (0, 1, 3),
        (0, 1, "2"),
    ],
)
def test_malformed_blocker_is_rejected_before_scipy_is_called(
    monkeypatch: pytest.MonkeyPatch,
    blocker: tuple[object, ...],
) -> None:
    def unexpected_scipy_call(*args: object, **kwargs: object) -> None:
        raise AssertionError("SciPy must not be called for malformed blockers")

    monkeypatch.setattr(milp_cegis, "milp", unexpected_scipy_call)

    with pytest.raises(ValueError, match="position blocker"):
        milp_cegis.solve_milp_master(
            order=3,
            blockers=(blocker,),
            objective_seed=89,
        )


def test_cegis_records_exact_and_independent_checks_with_provenance() -> None:
    result = milp_cegis.run_milp_cegis(
        order=3,
        max_blockers=1,
        objective_seed=101,
    )

    assert result.status == "BLOCKER_LIMIT"
    assert result.completed_iterations == 1
    assert len(result.blockers) == 1
    assert result.best_square is not None
    assert result.best_count == count_transversals(result.best_square)
    assert result.history[0]["exact_transversal_count"] == result.best_count
    assert result.history[0]["sat_status"] == "SAT"
    assert result.history[0]["objective_seed"] == 101
    assert result.history[0]["solver"]["backend"] == "scipy.optimize.milp/HiGHS"
    assert result.dependencies["scipy"]
    assert result.provenance["sources"]
    assert result.initial_blockers == ()
    assert result.configuration["initial_blockers"] == []
    assert result.provenance["initial_blockers"] == []
    assert result.provenance["api_configuration"] == result.configuration
    json.dumps(asdict(result), allow_nan=False)


def test_order_five_milp_cegis_closed_loop_adds_fresh_checked_blockers() -> None:
    result = milp_cegis.run_milp_cegis(
        order=5,
        max_blockers=4,
        objective_seed=20260725,
        time_limit=5.0,
        node_limit=10_000,
    )

    assert result.status == "BLOCKER_LIMIT"
    assert result.completed_iterations == 4
    assert len(result.blockers) == 4
    assert len(set(result.blockers)) == 4
    assert all(item["sat_status"] == "SAT" for item in result.history)
    assert all(item["exact_transversal_count"] > 0 for item in result.history)
    assert result.best_square is not None
    assert result.best_count == count_transversals(result.best_square)


@pytest.mark.parametrize(
    ("case", "mutate", "error"),
    [
        (
            "out-of-range x",
            lambda model, values: (
                values.__setitem__(model.x_index(0, 0, 0), 100.0),
                values.__setitem__(model.x_index(0, 0, 1), -100.0),
            ),
            r"outside \[0, 1\]",
        ),
        (
            "fractional x",
            lambda model, values: values.__setitem__(
                model.x_index(0, 0, 1), 0.5
            ),
            "binary variable",
        ),
        (
            "nonfinite x",
            lambda model, values: values.__setitem__(
                model.x_index(0, 0, 1), np.nan
            ),
            "malformed candidate vector",
        ),
    ],
)
def test_optimal_rejects_every_nonbinary_x_value(
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    mutate: object,
    error: str,
) -> None:
    model, values = _encoded_binary_solution(cyclic_square(3))
    mutate(model, values)  # type: ignore[operator]
    monkeypatch.setattr(
        milp_cegis,
        "milp",
        lambda **kwargs: _backend_result(0, values, message=case),
    )

    with pytest.raises(RuntimeError, match=error):
        milp_cegis.solve_milp_master(3, (), objective_seed=1)


def test_optimal_accepts_fractional_in_range_missing_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocker = (0, 2, 1)
    model, values = _encoded_binary_solution(
        cyclic_square(3),
        (blocker,),
    )
    values[model.missing_index(0, 1)] = 0.5
    values[model.missing_index(0, 2)] = 0.5
    monkeypatch.setattr(
        milp_cegis,
        "milp",
        lambda **kwargs: _backend_result(0, values),
    )

    result = milp_cegis.solve_milp_master(3, (blocker,), objective_seed=1)

    assert result.square == cyclic_square(3)


def test_optimal_rejects_out_of_range_missing_variables_as_range_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocker = (0, 2, 1)
    model, values = _encoded_binary_solution(cyclic_square(3), (blocker,))
    values[model.missing_index(0, 1)] = 1.5
    monkeypatch.setattr(
        milp_cegis,
        "milp",
        lambda **kwargs: _backend_result(0, values),
    )

    with pytest.raises(RuntimeError, match=r"outside \[0, 1\]"):
        milp_cegis.solve_milp_master(3, (blocker,), objective_seed=1)


def test_malformed_objective_mode_is_rejected_before_scipy_is_called(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_scipy_call(*args: object, **kwargs: object) -> None:
        raise AssertionError("SciPy must not be called for malformed mode")

    monkeypatch.setattr(milp_cegis, "milp", unexpected_scipy_call)

    with pytest.raises(ValueError, match="objective_mode"):
        milp_cegis.solve_milp_master(
            3,
            (),
            objective_mode="not-a-mode",  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("status_code", [2, 3, 4, 99])
def test_nonconsumable_backend_status_never_decodes_carried_vector(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
) -> None:
    model, values = _encoded_binary_solution(cyclic_square(3))
    values[model.x_index(0, 0, 0)] = 100.0
    monkeypatch.setattr(
        milp_cegis,
        "milp",
        lambda **kwargs: _backend_result(status_code, values),
    )

    result = milp_cegis.solve_milp_master(3, (), objective_seed=1)

    assert result.square is None
    assert result.solver["solution_available"] is False
    assert result.solver["backend_infeasible_status_only"] is (
        status_code == 2
    )


def test_optimal_without_vector_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        milp_cegis,
        "milp",
        lambda **kwargs: _backend_result(0, None),
    )

    with pytest.raises(RuntimeError, match="optimal without"):
        milp_cegis.solve_milp_master(3, (), objective_seed=1)


def test_limit_with_fractional_incumbent_is_resource_stop_not_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, values = _encoded_binary_solution(cyclic_square(3))
    values[model.x_index(0, 0, 1)] = 0.5
    monkeypatch.setattr(
        milp_cegis,
        "milp",
        lambda **kwargs: _backend_result(1, values),
    )

    result = milp_cegis.solve_milp_master(3, (), objective_seed=1)

    assert result.status == "LIMIT_REACHED"
    assert result.square is None
    assert result.solver["solution_available"] is False
    assert "binary variable" in result.solver["incumbent_rejection"]


def test_cegis_verifies_limit_incumbent_then_stops_without_next_master(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, values = _encoded_binary_solution(cyclic_square(3))
    calls = 0

    def limited_backend(**kwargs: object) -> SimpleNamespace:
        nonlocal calls
        calls += 1
        if calls > 1:
            raise AssertionError("CEGIS called another master after limit")
        return _backend_result(1, values)

    monkeypatch.setattr(milp_cegis, "milp", limited_backend)

    result = milp_cegis.run_milp_cegis(
        order=3,
        max_blockers=2,
        objective_seed=123,
    )

    assert calls == 1
    assert result.status == "BACKEND_LIMIT_REACHED"
    assert result.completed_iterations == 1
    assert result.best_count == 3
    assert result.history[0]["solver"]["status"] == "LIMIT_REACHED"


def test_zero_candidate_takes_priority_over_backend_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, values = _encoded_binary_solution(cyclic_square(2))
    monkeypatch.setattr(
        milp_cegis,
        "milp",
        lambda **kwargs: _backend_result(1, values),
    )

    result = milp_cegis.run_milp_cegis(
        order=2,
        max_blockers=1,
        objective_seed=5,
    )

    assert result.status == "ZERO_TRANSVERSAL_CANDIDATE"
    assert result.best_count == 0


def test_solver_metadata_records_complete_effective_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, values = _encoded_binary_solution(cyclic_square(3))
    captured: dict[str, object] = {}

    def configured_backend(**kwargs: object) -> SimpleNamespace:
        captured.update(kwargs)
        return _backend_result(0, values)

    monkeypatch.setattr(milp_cegis, "milp", configured_backend)
    result = milp_cegis.solve_milp_master(
        3,
        (),
        objective_seed=19,
        time_limit=1.25,
        node_limit=7,
        mip_rel_gap=0.125,
        solver_options={"presolve": False, "disp": False},
    )

    expected = {
        "presolve": False,
        "disp": False,
        "time_limit": 1.25,
        "node_limit": 7,
        "mip_rel_gap": 0.125,
    }
    assert captured["options"] == expected
    assert result.solver["objective_mode"] == "random"
    assert result.solver["configuration"] == {
        "objective_mode": "random",
        "time_limit": 1.25,
        "node_limit": 7,
        "mip_rel_gap": 0.125,
        "solver_options": {"disp": False, "presolve": False},
        "effective_solver_options": expected,
    }
    json.dumps(result.solver, allow_nan=False)


def test_backend_option_mutation_does_not_change_recorded_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, values = _encoded_binary_solution(cyclic_square(3))

    def mutating_backend(**kwargs: object) -> SimpleNamespace:
        options = kwargs["options"]
        assert isinstance(options, dict)
        options.pop("node_limit")
        return _backend_result(0, values)

    monkeypatch.setattr(milp_cegis, "milp", mutating_backend)
    result = milp_cegis.solve_milp_master(
        3,
        (),
        node_limit=13,
    )

    assert result.solver["configuration"]["effective_solver_options"][
        "node_limit"
    ] == 13


def test_non_json_solver_configuration_is_rejected_before_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_backend(**kwargs: object) -> None:
        raise AssertionError("backend must not receive non-JSON configuration")

    monkeypatch.setattr(milp_cegis, "milp", unexpected_backend)

    with pytest.raises(ValueError, match="JSON"):
        milp_cegis.solve_milp_master(
            3,
            (),
            solver_options={"not_serializable": object()},
        )


def test_run_records_initial_blockers_and_full_api_configuration() -> None:
    initial = ((0, 2, 1),)
    result = milp_cegis.run_milp_cegis(
        order=3,
        max_blockers=2,
        objective_seed=211,
        blockers=initial,
        time_limit=2.0,
        node_limit=11,
        mip_rel_gap=0.0,
        solver_options={"presolve": True},
    )

    assert result.initial_blockers == initial
    assert result.configuration == {
        "order": 3,
        "max_blockers": 2,
        "objective_seed": 211,
        "objective_mode": "random",
        "initial_blockers": [[0, 2, 1]],
        "time_limit": 2.0,
        "node_limit": 11,
        "mip_rel_gap": 0.0,
        "solver_options": {"presolve": True},
    }
    assert result.provenance["initial_blockers"] == [[0, 2, 1]]
    assert result.provenance["api_configuration"] == result.configuration
    json.dumps(asdict(result), allow_nan=False)


def test_run_records_feasibility_mode_in_configuration_and_provenance() -> None:
    result = milp_cegis.run_milp_cegis(
        order=2,
        max_blockers=1,
        objective_seed=13,
        objective_mode="feasibility",
    )

    assert result.configuration["objective_mode"] == "feasibility"
    assert result.provenance["objective_mode"] == "feasibility"
    assert result.provenance["api_configuration"]["objective_mode"] == (
        "feasibility"
    )


def test_cli_passes_objective_mode_to_cegis(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}
    fixture = milp_cegis.run_milp_cegis(
        order=2,
        max_blockers=1,
        objective_seed=17,
    )

    def fake_run(**kwargs: object) -> milp_cegis.MilpCegisResult:
        captured.update(kwargs)
        return fixture

    monkeypatch.setattr(milp_cegis, "run_milp_cegis", fake_run)

    status = milp_cegis.main(
        [
            "--order",
            "2",
            "--max-blockers",
            "1",
            "--objective-mode",
            "feasibility",
            "--output",
            str(tmp_path / "result.json"),
        ]
    )

    assert status == 0
    assert captured["objective_mode"] == "feasibility"


def test_cli_rejects_same_output_targets_before_solve_or_write(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "same-target"
    monkeypatch.setattr(
        milp_cegis,
        "run_milp_cegis",
        lambda **kwargs: pytest.fail("CLI must reject paths before solving"),
    )

    status = milp_cegis.main(
        ["--output", str(target), "--best-square", str(target)]
    )

    captured = capsys.readouterr()
    assert status == 2
    assert "different" in captured.err
    assert captured.out == ""
    assert not target.exists()


@pytest.mark.parametrize("existing_target", ["output", "best-square"])
def test_cli_refuses_existing_target_without_writing_or_solving(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    existing_target: str,
) -> None:
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    existing = output if existing_target == "output" else best
    existing.write_text("SENTINEL\n", encoding="ascii")
    monkeypatch.setattr(
        milp_cegis,
        "run_milp_cegis",
        lambda **kwargs: pytest.fail("CLI must reject paths before solving"),
    )

    status = milp_cegis.main(
        ["--output", str(output), "--best-square", str(best)]
    )

    captured = capsys.readouterr()
    assert status == 2
    assert "already exists" in captured.err
    assert captured.out == ""
    assert existing.read_text(encoding="ascii") == "SENTINEL\n"
    other = best if existing is output else output
    assert not other.exists()
