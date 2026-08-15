import json
import os
from pathlib import Path
import random
import subprocess
import sys
from types import SimpleNamespace

import pytest
from sklearn.ensemble import GradientBoostingRegressor

from latin_generators import cyclic_square
from latin_lns import apply_line_set_move, generate_line_set_completions
from latin_verifier import format_square, normalize_reduced, validate_latin
import patternboost_search
from patternboost_search import (
    _candidate_pool,
    main,
    rank_candidates,
    run_patternboost,
)
from transversal_counter import count_transversals


def _ranking_features(count: int) -> list[dict[str, int]]:
    return [
        {
            "first": index,
            "second": (index * 7) % 11,
            "parity": index % 2,
        }
        for index in range(count)
    ]


def test_fewer_than_32_labels_uses_seeded_deterministic_exploration() -> None:
    features = _ranking_features(12)
    labels: list[int | None] = [index * index for index in range(7)] + [None] * 5

    first = rank_candidates(features, labels, seed=19)
    second = rank_candidates(features, labels, seed=19)

    assert first == second
    assert not first.model_used
    assert set(first.ordered_indices) == set(range(7, 12))
    assert first.exploration_index in first.ordered_indices
    assert first.predictions == (None,) * len(features)


def test_32_labels_uses_the_specified_deterministic_gradient_boosting_model() -> None:
    features = _ranking_features(40)
    labels: list[int | None] = [
        (index - 9) ** 2 + 3 * (index % 2) for index in range(32)
    ] + [None] * 8

    ranking = rank_candidates(features, labels, seed=23)
    repeat = rank_candidates(features, labels, seed=23)

    model = GradientBoostingRegressor(
        random_state=23,
        n_estimators=64,
        max_depth=2,
        learning_rate=0.05,
        loss="huber",
    )
    keys = tuple(sorted(features[0]))
    model.fit(
        [[feature[key] for key in keys] for feature in features[:32]],
        labels[:32],
    )
    expected_predictions = model.predict(
        [[feature[key] for key in keys] for feature in features[32:]]
    )
    expected_order = tuple(
        sorted(
            range(32, 40),
            key=lambda index: (expected_predictions[index - 32], index),
        )
    )

    assert ranking == repeat
    assert ranking.model_used
    assert ranking.ordered_indices == expected_order
    assert ranking.exploration_index in expected_order
    assert ranking.exploration_index != expected_order[0]
    assert ranking.predictions[:32] == (None,) * 32
    assert ranking.predictions[32:] == pytest.approx(expected_predictions)


def test_model_ranking_canonicalizes_a_seed_larger_than_uint32() -> None:
    features = _ranking_features(40)
    labels: list[int | None] = list(range(32)) + [None] * 8
    large_seed = (1 << 63) - 17

    ranking = rank_candidates(features, labels, seed=large_seed)

    model = GradientBoostingRegressor(
        random_state=large_seed % (1 << 32),
        n_estimators=64,
        max_depth=2,
        learning_rate=0.05,
        loss="huber",
    )
    keys = tuple(sorted(features[0]))
    model.fit(
        [[feature[key] for key in keys] for feature in features[:32]],
        labels[:32],
    )
    expected = model.predict(
        [[feature[key] for key in keys] for feature in features[32:]]
    )

    assert ranking.model_used
    assert ranking.predictions[32:] == pytest.approx(expected)


def test_model_ranking_is_stable_across_python_hash_seeds() -> None:
    script = """
import json
from patternboost_search import rank_candidates
features = [
    {"first": i, "second": (i * 7) % 11, "parity": i % 2}
    for i in range(40)
]
labels = list(range(32)) + [None] * 8
result = rank_candidates(features, labels, seed=(1 << 63) - 17)
print(json.dumps({
    "order": result.ordered_indices,
    "predictions": result.predictions,
    "exploration": result.exploration_index,
}, sort_keys=True))
"""
    outputs = []
    for hash_seed in ("1", "987"):
        environment = dict(os.environ)
        environment["PYTHONHASHSEED"] = hash_seed
        completed = subprocess.run(
            [sys.executable, "-c", script],
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        )
        outputs.append(completed.stdout)

    assert outputs[0] == outputs[1]


def test_complete_search_trajectory_is_stable_across_python_hash_seeds() -> None:
    script = """
import json
from latin_generators import cyclic_square
from patternboost_search import run_patternboost
result = run_patternboost(
    cyclic_square(5),
    seed=20260725,
    steps=18,
    pool_size=6,
    exact_candidates_per_step=2,
    initial_temperature=2.0,
    cooling=0.9,
    tabu_tenure=8,
    max_nodes=50000,
    intensification_interval=6,
    intensification_steps=2,
)
print(json.dumps({
    "candidate_hashes": [item.sha256 for item in result.labeled_examples],
    "accepted_history": result.accepted_history,
    "improvements": result.improvements,
    "best_count": result.best_count,
    "final_count": result.final_count,
    "completed_steps": result.completed_steps,
    "ranking_seeds": result.ranking_seeds,
    "intensification_seeds": result.intensification_seeds,
}, sort_keys=True))
"""
    outputs = []
    for hash_seed in ("2", "1009"):
        environment = dict(os.environ)
        environment["PYTHONHASHSEED"] = hash_seed
        completed = subprocess.run(
            [sys.executable, "-c", script],
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        )
        outputs.append(completed.stdout)

    assert outputs[0] == outputs[1]


def test_real_search_crosses_32_exact_labels_and_enters_model_stage() -> None:
    result = run_patternboost(
        cyclic_square(5),
        seed=71,
        steps=18,
        pool_size=6,
        exact_candidates_per_step=2,
        initial_temperature=2.0,
        cooling=0.9,
        intensification_steps=0,
    )

    hashes = [example.sha256 for example in result.labeled_examples]
    assert len(hashes) >= 32
    assert len(hashes) == len(set(hashes))
    assert result.model_ranked_steps >= 1
    assert all(0 <= seed < (1 << 32) for seed in result.ranking_seeds)


def test_short_search_labels_only_fresh_exact_counts_and_returns_a_latin_square() -> None:
    result = run_patternboost(
        cyclic_square(5),
        seed=31,
        steps=3,
        pool_size=6,
        exact_candidates_per_step=2,
        initial_temperature=5.0,
        cooling=0.95,
        intensification_steps=0,
    )

    assert validate_latin(result.best_square).is_latin
    assert result.best_count == count_transversals(result.best_square)
    assert result.exact_evaluations == len(result.labeled_examples)
    assert result.exploration_evaluations >= min(result.completed_steps, 1)
    assert result.labeled_examples
    for example in result.labeled_examples:
        assert example.exact_count == count_transversals(example.square)
        assert isinstance(example.exact_count, int)
        assert example.predicted_count is None or isinstance(
            example.predicted_count, float
        )


def test_small_order_caps_line_count_and_terminates_without_retrying_forever() -> None:
    result = run_patternboost(
        cyclic_square(3),
        seed=7,
        steps=2,
        pool_size=2,
        exact_candidates_per_step=1,
        initial_temperature=1.0,
        cooling=1.0,
        intensification_steps=0,
    )

    assert result.completed_steps <= 2
    assert validate_latin(result.best_square).is_latin
    assert result.best_count == count_transversals(result.best_square)


def test_candidate_pool_excludes_every_historically_labeled_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    square = cyclic_square(5)
    move = generate_line_set_completions(
        square,
        "row",
        (0, 1, 2),
        random.Random(7),
        limit=1,
        max_nodes=50_000,
    )[0]
    candidate = apply_line_set_move(square, move)
    digest = patternboost_search.square_sha256(normalize_reduced(candidate))

    monkeypatch.setattr(
        patternboost_search,
        "generate_line_set_completions",
        lambda *args, **kwargs: [move],
    )

    assert (
        _candidate_pool(
            square,
            random.Random(3),
            pool_size=2,
            max_nodes=1_000,
            excluded_hashes={digest},
        )
        is None
    )


@pytest.mark.parametrize("order", [1, 2])
def test_orders_without_a_nonempty_pool_report_zero_completed_steps(order: int) -> None:
    result = run_patternboost(
        cyclic_square(order),
        seed=5,
        steps=3,
        pool_size=2,
        exact_candidates_per_step=1,
        intensification_steps=0,
    )

    assert result.completed_steps == 0
    assert not result.labeled_examples


def test_intensification_starts_from_current_and_aggregates_inner_stats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = cyclic_square(5)
    move = generate_line_set_completions(
        start,
        "row",
        (0, 1, 2),
        random.Random(7),
        limit=1,
        max_nodes=50_000,
    )[0]
    candidate = apply_line_set_move(start, move)
    expected_current = normalize_reduced(candidate)
    monkeypatch.setattr(
        patternboost_search,
        "_candidate_pool",
        lambda *args, **kwargs: ("row", (0, 1, 2), [candidate]),
    )

    class FakeCache:
        @classmethod
        def from_square(cls, *args: object, **kwargs: object) -> "FakeCache":
            return cls()

        def count(self, square: object) -> int:
            return count_transversals(start) + 1

    monkeypatch.setattr(patternboost_search, "TransversalPrefixCache", FakeCache)
    calls: list[tuple[tuple[tuple[int, ...], ...], int]] = []

    def fake_anneal(
        square: tuple[tuple[int, ...], ...], **kwargs: int | float
    ) -> SimpleNamespace:
        calls.append((square, int(kwargs["seed"])))
        return SimpleNamespace(
            best_square=square,
            best_count=count_transversals(start) + 1,
            evaluated_moves=4,
            accepted_moves=2,
            completed_steps=3,
            termination_reason="step_limit",
        )

    monkeypatch.setattr(patternboost_search, "anneal", fake_anneal)
    result = run_patternboost(
        start,
        seed=13,
        steps=1,
        pool_size=1,
        exact_candidates_per_step=1,
        initial_temperature=1e9,
        cooling=1.0,
        intensification_interval=1,
        intensification_steps=3,
    )

    assert calls[0][0] == expected_current
    assert result.intensification_exact_evaluations == 4
    assert result.intensification_accepted_moves == 2
    assert result.intensification_completed_steps == 3
    assert result.intensification_termination_reasons == ("step_limit",)
    assert result.accepted_moves == 3
    assert [entry["kind"] for entry in result.accepted_history] == ["line_set"]


def test_run_records_derived_ranking_and_intensification_seeds() -> None:
    result = run_patternboost(
        cyclic_square(5),
        seed=43,
        steps=1,
        pool_size=3,
        exact_candidates_per_step=1,
        initial_temperature=1.0,
        cooling=1.0,
        intensification_interval=1,
        intensification_steps=1,
    )

    assert len(result.ranking_seeds) == 1
    assert len(result.intensification_seeds) == 1
    assert result.intensification_runs == 1
    assert set(result.dependencies) >= {"numpy", "scipy", "scikit-learn"}


def test_cli_writes_result_square_dependencies_and_provenance(tmp_path: Path) -> None:
    input_path = tmp_path / "input.txt"
    output_path = tmp_path / "result.json"
    best_path = tmp_path / "best.txt"
    input_path.write_text(format_square(cyclic_square(5)), encoding="ascii")

    return_code = main(
        [
            str(input_path),
            "--seed",
            "11",
            "--steps",
            "0",
            "--pool-size",
            "3",
            "--exact-candidates-per-step",
            "1",
            "--temperature",
            "2.0",
            "--cooling",
            "0.9",
            "--intensification-steps",
            "0",
            "--output",
            str(output_path),
            "--best-square",
            str(best_path),
        ]
    )

    assert return_code == 0
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert payload["schema"] == "ryser-patternboost-search-v1"
    assert payload["parameters"]["pool_size"] == 3
    assert payload["parameters"]["exact_candidates_per_step"] == 1
    assert payload["dependencies"]["scikit-learn"]
    assert payload["provenance"]["inputs"][str(input_path.resolve())]
    assert validate_latin(cyclic_square(5)).is_latin
    assert best_path.read_text(encoding="ascii") == format_square(cyclic_square(5))


def test_cli_rejects_same_output_paths_before_overwriting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path = tmp_path / "input.txt"
    shared_path = tmp_path / "shared.out"
    input_path.write_text(format_square(cyclic_square(5)), encoding="ascii")
    shared_path.write_text("sentinel\n", encoding="utf-8")

    return_code = main(
        [
            str(input_path),
            "--seed",
            "3",
            "--steps",
            "0",
            "--output",
            str(shared_path),
            "--best-square",
            str(shared_path),
        ]
    )

    captured = capsys.readouterr()
    assert return_code == 2
    assert captured.out == ""
    assert "must be different" in captured.err
    assert shared_path.read_text(encoding="utf-8") == "sentinel\n"
