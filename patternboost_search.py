#!/usr/bin/env python3
"""Deterministic learned ranking with exact-scored Latin-square basin hopping."""

from __future__ import annotations

import argparse
import itertools
import json
import math
import random
import sys
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Sequence

import numpy
import scipy
import sklearn
from sklearn.ensemble import GradientBoostingRegressor

from latin_generators import square_sha256
from latin_lns import (
    TransversalPrefixCache,
    apply_line_set_move,
    candidate_features,
    generate_line_set_completions,
)
from latin_trade_search import anneal
from latin_verifier import (
    Square,
    format_square,
    normalize_reduced,
    read_square,
    require_latin,
)
from provenance import (
    build_provenance,
    preflight_new_outputs,
    write_text_exclusive,
)
from transversal_counter import count_transversals


NumericFeatures = Mapping[str, int | float]


@dataclass(frozen=True)
class CandidateRanking:
    """Ranking metadata without conflating model output and exact labels."""

    ordered_indices: tuple[int, ...]
    predictions: tuple[float | None, ...]
    exploration_index: int | None
    model_used: bool


@dataclass(frozen=True)
class LabeledExample:
    """One candidate whose scientific label came from an exact counter."""

    step: int
    orientation: str
    lines: tuple[int, ...]
    features: dict[str, int | float]
    exact_count: int
    predicted_count: float | None
    exploration: bool
    sha256: str
    square: Square


@dataclass(frozen=True)
class PatternBoostResult:
    seed: int
    requested_steps: int
    completed_steps: int
    starting_count: int
    best_count: int
    final_count: int
    best_step: int
    exact_evaluations: int
    intensification_exact_evaluations: int
    accepted_moves: int
    intensification_accepted_moves: int
    intensification_completed_steps: int
    intensification_termination_reasons: tuple[str, ...]
    improving_moves: int
    exploration_evaluations: int
    model_ranked_steps: int
    intensification_runs: int
    termination_reason: str
    elapsed_seconds: float
    dependencies: dict[str, str]
    ranking_seeds: tuple[int, ...]
    intensification_seeds: tuple[int, ...]
    best_square: Square
    final_square: Square
    labeled_examples: tuple[LabeledExample, ...]
    accepted_history: tuple[dict, ...]
    improvements: tuple[dict, ...]


def _feature_matrix(
    features: Sequence[NumericFeatures],
) -> tuple[tuple[str, ...], list[list[float]]]:
    if not features:
        return (), []
    keys = tuple(sorted(features[0]))
    if not keys:
        raise ValueError("candidate features must not be empty")
    matrix: list[list[float]] = []
    for feature in features:
        if tuple(sorted(feature)) != keys:
            raise ValueError("all candidate feature mappings must use the same keys")
        row: list[float] = []
        for key in keys:
            value = feature[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError("candidate feature values must be numeric")
            row.append(float(value))
        matrix.append(row)
    return keys, matrix


def rank_candidates(
    features: Sequence[NumericFeatures],
    labels: Sequence[int | float | None],
    seed: int,
) -> CandidateRanking:
    """Rank unlabeled candidates, retaining one seeded exploration candidate.

    ``labels`` is aligned with ``features``.  A value of ``None`` marks a
    candidate awaiting exact evaluation.  Before 32 exact labels, candidates
    receive a seeded exploration ordering and no predictions.  At 32 labels,
    the specified deterministic gradient-boosting model ranks the unlabeled
    candidates.  Its predictions remain a separate nullable field.
    """

    if len(features) != len(labels):
        raise ValueError("features and labels must have the same length")
    _, matrix = _feature_matrix(features)
    labeled_indices = [index for index, label in enumerate(labels) if label is not None]
    unlabeled_indices = [
        index for index, label in enumerate(labels) if label is None
    ]
    predictions: list[float | None] = [None] * len(features)
    if not unlabeled_indices:
        return CandidateRanking((), tuple(predictions), None, False)

    rng = random.Random(seed)
    if len(labeled_indices) < 32:
        ordered = list(unlabeled_indices)
        rng.shuffle(ordered)
        return CandidateRanking(
            tuple(ordered),
            tuple(predictions),
            ordered[0],
            False,
        )

    model = GradientBoostingRegressor(
        random_state=seed % (1 << 32),
        n_estimators=64,
        max_depth=2,
        learning_rate=0.05,
        loss="huber",
    )
    model.fit(
        [matrix[index] for index in labeled_indices],
        [float(labels[index]) for index in labeled_indices],
    )
    model_predictions = model.predict(
        [matrix[index] for index in unlabeled_indices]
    )
    for index, prediction in zip(
        unlabeled_indices, model_predictions, strict=True
    ):
        predictions[index] = float(prediction)
    ordered = tuple(
        sorted(
            unlabeled_indices,
            key=lambda index: (predictions[index], index),
        )
    )
    exploration_pool = list(ordered[1:] if len(ordered) > 1 else ordered)
    exploration = rng.choice(exploration_pool)
    return CandidateRanking(
        ordered,
        tuple(predictions),
        exploration,
        True,
    )


def _transpose(square: Square) -> Square:
    return tuple(
        tuple(square[row][column] for row in range(len(square)))
        for column in range(len(square))
    )


def _line_configurations(
    order: int, rng: random.Random
) -> list[tuple[str, tuple[int, ...]]]:
    if order < 2:
        return []
    minimum = min(3, order)
    maximum = min(5, order)
    configurations = [
        (orientation, lines)
        for line_count in range(minimum, maximum + 1)
        for lines in itertools.combinations(range(order), line_count)
        for orientation in ("row", "column")
    ]
    rng.shuffle(configurations)
    return configurations


def _candidate_pool(
    current: Square,
    rng: random.Random,
    *,
    pool_size: int,
    max_nodes: int,
    excluded_hashes: set[str],
) -> tuple[str, tuple[int, ...], list[Square]] | None:
    for orientation, lines in _line_configurations(len(current), rng):
        moves = generate_line_set_completions(
            current,
            orientation,
            lines,
            rng,
            limit=pool_size,
            max_nodes=max_nodes,
        )
        candidates: list[Square] = []
        pool_hashes: set[str] = set()
        for move in moves:
            candidate = apply_line_set_move(current, move)
            digest = square_sha256(normalize_reduced(candidate))
            if digest in excluded_hashes or digest in pool_hashes:
                continue
            pool_hashes.add(digest)
            candidates.append(candidate)
        if candidates:
            return (
                orientation,
                lines,
                candidates,
            )
    return None


def _selected_indices(
    ranking: CandidateRanking,
    budget: int,
) -> tuple[int, ...]:
    if budget <= 0 or not ranking.ordered_indices:
        return ()
    limit = min(budget, len(ranking.ordered_indices))
    exploration = ranking.exploration_index
    if not ranking.model_used:
        return ranking.ordered_indices[:limit]
    if limit == 1:
        assert exploration is not None
        return (exploration,)
    predicted = [
        index for index in ranking.ordered_indices if index != exploration
    ]
    chosen = predicted[: limit - 1]
    assert exploration is not None
    chosen.append(exploration)
    return tuple(chosen)


def run_patternboost(
    square: Sequence[Sequence[int]],
    *,
    seed: int,
    steps: int,
    pool_size: int = 64,
    exact_candidates_per_step: int = 8,
    initial_temperature: float = 40.0,
    cooling: float = 0.997,
    tabu_tenure: int = 64,
    max_nodes: int = 200_000,
    intensification_interval: int = 25,
    intensification_steps: int = 50,
) -> PatternBoostResult:
    """Run bounded line-set basin hopping with exact candidate labels."""

    if steps < 0:
        raise ValueError("steps must be nonnegative")
    if pool_size <= 0:
        raise ValueError("pool_size must be positive")
    if exact_candidates_per_step <= 0:
        raise ValueError("exact_candidates_per_step must be positive")
    if initial_temperature <= 0:
        raise ValueError("initial_temperature must be positive")
    if not 0 < cooling <= 1:
        raise ValueError("cooling must lie in (0, 1]")
    if tabu_tenure < 0:
        raise ValueError("tabu_tenure must be nonnegative")
    if max_nodes <= 0:
        raise ValueError("max_nodes must be positive")
    if intensification_interval < 0:
        raise ValueError("intensification_interval must be nonnegative")
    if intensification_steps < 0:
        raise ValueError("intensification_steps must be nonnegative")

    rng = random.Random(seed)
    current = normalize_reduced(require_latin(square))
    current_count = count_transversals(current)
    starting_count = current_count
    best = current
    best_count = current_count
    best_step = 0
    completed_steps = 0
    exact_evaluations = 0
    intensification_exact_evaluations = 0
    accepted_moves = 0
    intensification_accepted_moves = 0
    intensification_completed_steps = 0
    intensification_termination_reasons: list[str] = []
    improving_moves = 0
    exploration_evaluations = 0
    model_ranked_steps = 0
    intensification_runs = 0
    termination = "step_limit"
    labeled_examples: list[LabeledExample] = []
    accepted_history: list[dict] = []
    improvements: list[dict] = []
    ranking_seeds: list[int] = []
    intensification_seeds: list[int] = []
    started = time.perf_counter()

    tabu_queue: deque[str] = deque()
    tabu_set: set[str] = set()

    def remember(state: Square) -> None:
        if tabu_tenure == 0:
            return
        digest = square_sha256(normalize_reduced(state))
        if digest in tabu_set:
            return
        if len(tabu_queue) >= tabu_tenure:
            expired = tabu_queue.popleft()
            tabu_set.remove(expired)
        tabu_queue.append(digest)
        tabu_set.add(digest)

    remember(current)

    for step in range(1, steps + 1):
        generated = _candidate_pool(
            current,
            rng,
            pool_size=pool_size,
            max_nodes=max_nodes,
            excluded_hashes={
                example.sha256 for example in labeled_examples
            },
        )
        if generated is None:
            termination = "no_line_set_alternatives"
            break
        completed_steps = step
        orientation, lines, candidates = generated
        pool_features = [
            candidate_features(current, candidate, orientation, lines)
            for candidate in candidates
        ]
        historic_features = [example.features for example in labeled_examples]
        combined_features = [*historic_features, *pool_features]
        combined_labels: list[int | None] = [
            example.exact_count for example in labeled_examples
        ] + [None] * len(candidates)
        ranking_seed = rng.randrange(1 << 32)
        ranking_seeds.append(ranking_seed)
        ranking = rank_candidates(
            combined_features,
            combined_labels,
            seed=ranking_seed,
        )
        if ranking.model_used:
            model_ranked_steps += 1
        selected = _selected_indices(ranking, exact_candidates_per_step)
        offset = len(historic_features)

        if orientation == "row":
            cache = TransversalPrefixCache.from_square(current, lines)
        else:
            cache = TransversalPrefixCache.from_square(
                _transpose(current), lines
            )

        scored: list[tuple[int, Square, str]] = []
        for combined_index in selected:
            candidate_index = combined_index - offset
            candidate = candidates[candidate_index]
            exact_count = (
                cache.count(candidate)
                if orientation == "row"
                else cache.count(_transpose(candidate))
            )
            exact_evaluations += 1
            is_exploration = combined_index == ranking.exploration_index
            exploration_evaluations += int(is_exploration)
            predicted = ranking.predictions[combined_index]
            digest = square_sha256(normalize_reduced(candidate))
            labeled_examples.append(
                LabeledExample(
                    step=step,
                    orientation=orientation,
                    lines=lines,
                    features=dict(pool_features[candidate_index]),
                    exact_count=exact_count,
                    predicted_count=predicted,
                    exploration=is_exploration,
                    sha256=digest,
                    square=candidate,
                )
            )
            scored.append((exact_count, candidate, digest))

        eligible = [
            item
            for item in scored
            if item[2] not in tabu_set or item[0] < best_count
        ]
        if eligible:
            candidate_count, candidate, digest = min(
                eligible, key=lambda item: (item[0], item[2])
            )
            delta = candidate_count - current_count
            temperature = max(
                initial_temperature * (cooling ** (step - 1)),
                1e-12,
            )
            if delta <= 0 or rng.random() < math.exp(-delta / temperature):
                current = normalize_reduced(candidate)
                current_count = candidate_count
                accepted_moves += 1
                remember(current)
                accepted_history.append(
                    {
                        "step": step,
                        "kind": "line_set",
                        "transversals": current_count,
                        "sha256": digest,
                    }
                )
                if current_count < best_count:
                    best = current
                    best_count = current_count
                    best_step = step
                    improving_moves += 1
                    improvements.append(
                        {
                            "step": step,
                            "kind": "line_set",
                            "transversals": best_count,
                            "sha256": square_sha256(best),
                        }
                    )

        if (
            intensification_steps > 0
            and intensification_interval > 0
            and step % intensification_interval == 0
        ):
            intensification_seed = rng.randrange(1 << 32)
            intensification_seeds.append(intensification_seed)
            intensified = anneal(
                current,
                seed=intensification_seed,
                steps=intensification_steps,
                initial_temperature=max(
                    initial_temperature * (cooling ** (step - 1)), 1e-12
                ),
                cooling=cooling,
                tabu_tenure=tabu_tenure,
                candidates_per_step=min(8, pool_size),
            )
            intensification_runs += 1
            intensification_exact_evaluations += intensified.evaluated_moves
            intensification_accepted_moves += intensified.accepted_moves
            accepted_moves += intensified.accepted_moves
            intensification_completed_steps += intensified.completed_steps
            intensification_termination_reasons.append(
                intensified.termination_reason
            )
            intensified_best = normalize_reduced(intensified.best_square)
            if intensified_best != current:
                current = intensified_best
                current_count = intensified.best_count
                remember(current)
                accepted_history.append(
                    {
                        "step": step,
                        "kind": "two_line_intensification",
                        "transversals": current_count,
                        "sha256": square_sha256(current),
                        "evaluated_moves": intensified.evaluated_moves,
                        "accepted_moves": intensified.accepted_moves,
                        "completed_steps": intensified.completed_steps,
                        "termination_reason": intensified.termination_reason,
                    }
                )
                if current_count < best_count:
                    best = current
                    best_count = current_count
                    best_step = step
                    improving_moves += 1
                    improvements.append(
                        {
                            "step": step,
                            "kind": "two_line_intensification",
                            "transversals": best_count,
                            "sha256": square_sha256(best),
                        }
                    )

    return PatternBoostResult(
        seed=seed,
        requested_steps=steps,
        completed_steps=completed_steps,
        starting_count=starting_count,
        best_count=best_count,
        final_count=current_count,
        best_step=best_step,
        exact_evaluations=exact_evaluations,
        intensification_exact_evaluations=intensification_exact_evaluations,
        accepted_moves=accepted_moves,
        intensification_accepted_moves=intensification_accepted_moves,
        intensification_completed_steps=intensification_completed_steps,
        intensification_termination_reasons=tuple(
            intensification_termination_reasons
        ),
        improving_moves=improving_moves,
        exploration_evaluations=exploration_evaluations,
        model_ranked_steps=model_ranked_steps,
        intensification_runs=intensification_runs,
        termination_reason=termination,
        elapsed_seconds=time.perf_counter() - started,
        dependencies={
            "numpy": numpy.__version__,
            "scipy": scipy.__version__,
            "scikit-learn": sklearn.__version__,
        },
        ranking_seeds=tuple(ranking_seeds),
        intensification_seeds=tuple(intensification_seeds),
        best_square=best,
        final_square=current,
        labeled_examples=tuple(labeled_examples),
        accepted_history=tuple(accepted_history),
        improvements=tuple(improvements),
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--steps", type=int, default=200)
    parser.add_argument("--pool-size", type=int, default=64)
    parser.add_argument("--exact-candidates-per-step", type=int, default=8)
    parser.add_argument("--temperature", type=float, default=40.0)
    parser.add_argument("--cooling", type=float, default=0.997)
    parser.add_argument("--tabu-tenure", type=int, default=64)
    parser.add_argument("--max-nodes", type=int, default=200_000)
    parser.add_argument("--intensification-interval", type=int, default=25)
    parser.add_argument("--intensification-steps", type=int, default=50)
    parser.add_argument(
        "--output",
        "--output-json",
        dest="output",
        type=Path,
        required=True,
    )
    parser.add_argument("--best-square", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(command_args)
    try:
        preflight_new_outputs(
            input_paths=[args.input],
            output_paths=[
                ("output JSON", args.output),
                ("best-square", args.best_square),
            ],
        )
        start_square = read_square(args.input)
        result = run_patternboost(
            start_square,
            seed=args.seed,
            steps=args.steps,
            pool_size=args.pool_size,
            exact_candidates_per_step=args.exact_candidates_per_step,
            initial_temperature=args.temperature,
            cooling=args.cooling,
            tabu_tenure=args.tabu_tenure,
            max_nodes=args.max_nodes,
            intensification_interval=args.intensification_interval,
            intensification_steps=args.intensification_steps,
        )
        payload = asdict(result)
        payload.update(
            {
                "schema": "ryser-patternboost-search-v1",
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "source_path": str(args.input),
                "source_sha256": square_sha256(start_square),
                "best_sha256": square_sha256(result.best_square),
                "parameters": {
                    "pool_size": args.pool_size,
                    "exact_candidates_per_step": args.exact_candidates_per_step,
                    "initial_temperature": args.temperature,
                    "cooling": args.cooling,
                    "tabu_tenure": args.tabu_tenure,
                    "max_nodes": args.max_nodes,
                    "intensification_interval": args.intensification_interval,
                    "intensification_steps": args.intensification_steps,
                },
            }
        )
        module_dir = Path(__file__).resolve().parent
        payload["provenance"] = build_provenance(
            command=[sys.executable, str(Path(__file__).resolve()), *command_args],
            source_files=[
                Path(__file__),
                module_dir / "latin_lns.py",
                module_dir / "latin_trade_search.py",
                module_dir / "latin_generators.py",
                module_dir / "latin_verifier.py",
                module_dir / "transversal_counter.py",
                module_dir / "provenance.py",
            ],
            input_files=[args.input],
        )
        write_text_exclusive(
            args.output,
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        write_text_exclusive(
            args.best_square,
            format_square(result.best_square),
            encoding="ascii",
        )
    except (OSError, TypeError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(
        json.dumps(
            {
                "starting_count": result.starting_count,
                "best_count": result.best_count,
                "best_step": result.best_step,
                "completed_steps": result.completed_steps,
                "exact_evaluations": result.exact_evaluations,
                "intensification_exact_evaluations": (
                    result.intensification_exact_evaluations
                ),
                "elapsed_seconds": result.elapsed_seconds,
                "best_sha256": square_sha256(result.best_square),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
