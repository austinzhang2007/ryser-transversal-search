#!/usr/bin/env python3
"""Exact-scored simulated annealing over proper two-line Latin cycle trades."""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from itertools import combinations, permutations
from pathlib import Path
from typing import Sequence

from latin_generators import square_sha256
from latin_verifier import (
    Square,
    format_square,
    normalize_reduced,
    read_square,
    require_latin,
    validate_latin,
)
from provenance import (
    build_provenance,
    preflight_new_outputs,
    write_text_exclusive,
)
from transversal_counter import count_transversals


@dataclass(frozen=True, order=True)
class Trade:
    orientation: str
    first: int
    second: int
    positions: tuple[int, ...]


@dataclass(frozen=True)
class SearchResult:
    seed: int
    requested_steps: int
    completed_steps: int
    starting_count: int
    best_count: int
    final_count: int
    best_step: int
    evaluated_moves: int
    accepted_moves: int
    improving_moves: int
    termination_reason: str
    elapsed_seconds: float
    best_square: Square
    final_square: Square
    improvements: tuple[dict, ...]


def _permutation_cycles(mapping: dict[int, int]) -> list[tuple[int, ...]]:
    unseen = set(mapping)
    cycles: list[tuple[int, ...]] = []
    while unseen:
        start = min(unseen)
        cycle: list[int] = []
        value = start
        while value in unseen:
            unseen.remove(value)
            cycle.append(value)
            value = mapping[value]
        if value != start:
            raise AssertionError("relative line mapping is not a permutation")
        cycles.append(tuple(cycle))
    return cycles


def _proper_cycle_unions(
    cycles: Sequence[tuple[int, ...]],
    order: int,
) -> list[tuple[int, ...]]:
    unions: list[tuple[int, ...]] = []
    for subset_mask in range(1, (1 << len(cycles)) - 1):
        symbols = tuple(
            symbol
            for cycle_index, cycle in enumerate(cycles)
            if subset_mask & (1 << cycle_index)
            for symbol in cycle
        )
        if 2 <= len(symbols) < order:
            unions.append(symbols)
    return unions


def enumerate_cycle_trades(
    square: Sequence[Sequence[int]],
) -> tuple[Trade, ...]:
    """Enumerate proper cycle unions of every pair of rows and columns."""

    latin = require_latin(square)
    order = len(latin)
    trades: list[Trade] = []

    for first in range(order):
        for second in range(first + 1, order):
            symbol_to_position = {
                latin[first][col]: col for col in range(order)
            }
            mapping = {
                latin[first][col]: latin[second][col]
                for col in range(order)
            }
            cycles = _permutation_cycles(mapping)
            for symbols in _proper_cycle_unions(cycles, order):
                trades.append(
                    Trade(
                        "row",
                        first,
                        second,
                        tuple(sorted(symbol_to_position[s] for s in symbols)),
                    )
                )

    for first in range(order):
        for second in range(first + 1, order):
            symbol_to_position = {
                latin[row][first]: row for row in range(order)
            }
            mapping = {
                latin[row][first]: latin[row][second]
                for row in range(order)
            }
            cycles = _permutation_cycles(mapping)
            for symbols in _proper_cycle_unions(cycles, order):
                trades.append(
                    Trade(
                        "column",
                        first,
                        second,
                        tuple(sorted(symbol_to_position[s] for s in symbols)),
                    )
                )
    return tuple(sorted(set(trades)))


def symbol_component_cycles(
    square: Sequence[Sequence[int]],
    first_symbol: int,
    second_symbol: int,
) -> tuple[tuple[int, ...], ...]:
    """Return row cycles of the two-symbol row-column incidence graph.

    The cells containing two fixed symbols form disjoint even cycles in the
    bipartite graph on rows and columns.  Projecting each component to its row
    vertices gives the cycles returned here.
    """

    latin = require_latin(square)
    order = len(latin)
    if (
        type(first_symbol) is not int
        or type(second_symbol) is not int
        or not 0 <= first_symbol < second_symbol < order
    ):
        raise ValueError(
            "symbols must be distinct exact integers in increasing order"
        )

    symbol_columns = [
        {symbol: column for column, symbol in enumerate(row)}
        for row in latin
    ]
    symbol_rows = [
        {latin[row][column]: row for row in range(order)}
        for column in range(order)
    ]
    mapping = {
        row: symbol_rows[symbol_columns[row][first_symbol]][second_symbol]
        for row in range(order)
    }
    return tuple(_permutation_cycles(mapping))


def enumerate_symbol_cycle_trades(
    square: Sequence[Sequence[int]],
) -> tuple[Trade, ...]:
    """Enumerate proper two-symbol component swaps.

    Swapping the two symbols on a union of connected components is a proper
    Latin bitrade.  A component union and its complement differ only by the
    global interchange of the same two symbols, so exactly one lexicographic
    representative is retained.  This removes only isotopy-equivalent moves.
    """

    latin = require_latin(square)
    order = len(latin)
    all_rows = tuple(range(order))
    trades: list[Trade] = []
    for first, second in combinations(range(order), 2):
        cycles = symbol_component_cycles(latin, first, second)
        for subset_mask in range(1, (1 << len(cycles)) - 1):
            rows = tuple(
                sorted(
                    row
                    for cycle_index, cycle in enumerate(cycles)
                    if subset_mask & (1 << cycle_index)
                    for row in cycle
                )
            )
            selected = set(rows)
            complement = tuple(row for row in all_rows if row not in selected)
            if rows > complement:
                continue
            trades.append(Trade("symbol", first, second, rows))
    return tuple(sorted(set(trades)))


def enumerate_hybrid_trades(
    square: Sequence[Sequence[int]],
) -> tuple[Trade, ...]:
    """Return the union of line-cycle and two-symbol component trades."""

    latin = require_latin(square)
    return tuple(
        sorted(
            set(enumerate_cycle_trades(latin))
            | set(enumerate_symbol_cycle_trades(latin))
        )
    )


def _parastrophe(
    square: Square,
    coordinate_order: tuple[int, int, int],
) -> Square:
    order = len(square)
    result = [[-1] * order for _ in range(order)]
    for row in range(order):
        for column in range(order):
            triple = (row, column, square[row][column])
            new_row, new_column, new_symbol = (
                triple[coordinate_order[0]],
                triple[coordinate_order[1]],
                triple[coordinate_order[2]],
            )
            result[new_row][new_column] = new_symbol
    return require_latin(result)


def parastrophe_orbit_key(square: Sequence[Sequence[int]]) -> str:
    """Return a safe labeled-parastrophe deduplication key.

    All six coordinate permutations are reduced before hashing.  Equal keys
    therefore certify a paratopy relation.  Different keys do *not* certify
    inequivalence, because this deliberately avoids an expensive full
    canonical-labelling calculation over every isotopic representative.
    """

    latin = require_latin(square)
    return min(
        square_sha256(normalize_reduced(_parastrophe(latin, order)))
        for order in permutations((0, 1, 2))
    )


def apply_trade(
    square: Sequence[Sequence[int]],
    trade: Trade,
) -> Square:
    latin = require_latin(square)
    order = len(latin)
    if trade.orientation not in {"row", "column", "symbol"}:
        raise ValueError(f"unknown trade orientation {trade.orientation!r}")
    if not (
        0 <= trade.first < trade.second < order
        and 2 <= len(trade.positions) < order
        and len(set(trade.positions)) == len(trade.positions)
        and all(0 <= position < order for position in trade.positions)
    ):
        raise ValueError("trade indices do not describe a proper line cycle")

    moved = [list(row) for row in latin]
    if trade.orientation == "row":
        for col in trade.positions:
            moved[trade.first][col], moved[trade.second][col] = (
                moved[trade.second][col],
                moved[trade.first][col],
            )
    elif trade.orientation == "column":
        for row in trade.positions:
            moved[row][trade.first], moved[row][trade.second] = (
                moved[row][trade.second],
                moved[row][trade.first],
            )
    else:
        selected_rows = set(trade.positions)
        for row in selected_rows:
            for column, symbol in enumerate(moved[row]):
                if symbol == trade.first:
                    moved[row][column] = trade.second
                elif symbol == trade.second:
                    moved[row][column] = trade.first
    result = tuple(tuple(row) for row in moved)
    validation = validate_latin(result)
    if not validation.is_latin:
        raise ValueError(
            "trade does not preserve the Latin property: "
            + "; ".join(validation.errors)
        )
    return result


def anneal(
    square: Sequence[Sequence[int]],
    *,
    seed: int,
    steps: int,
    initial_temperature: float = 40.0,
    cooling: float = 0.997,
    tabu_tenure: int = 64,
    candidates_per_step: int = 8,
    move_family: str = "line",
    deduplicate_parastrophes: bool = False,
) -> SearchResult:
    if steps < 0:
        raise ValueError("steps must be nonnegative")
    if initial_temperature <= 0:
        raise ValueError("initial_temperature must be positive")
    if not 0 < cooling <= 1:
        raise ValueError("cooling must lie in (0, 1]")
    if tabu_tenure < 0:
        raise ValueError("tabu_tenure must be nonnegative")
    if candidates_per_step <= 0:
        raise ValueError("candidates_per_step must be positive")
    if move_family not in {"line", "symbol", "hybrid"}:
        raise ValueError("move_family must be 'line', 'symbol', or 'hybrid'")
    if type(deduplicate_parastrophes) is not bool:
        raise ValueError("deduplicate_parastrophes must be a boolean")

    enumerate_moves = {
        "line": enumerate_cycle_trades,
        "symbol": enumerate_symbol_cycle_trades,
        "hybrid": enumerate_hybrid_trades,
    }[move_family]

    rng = random.Random(seed)
    current = normalize_reduced(require_latin(square))
    current_count = count_transversals(current)
    starting_count = current_count
    best = current
    best_count = current_count
    best_step = 0
    evaluated = 0
    accepted = 0
    improving = 0
    improvements: list[dict] = []
    termination = "step_limit"
    completed_steps = 0
    started = time.perf_counter()

    tabu_queue: deque[str] = deque()
    tabu_set: set[str] = set()

    def state_key(state: Square) -> str:
        if deduplicate_parastrophes:
            return parastrophe_orbit_key(state)
        return square_sha256(state)

    def remember(state: Square) -> None:
        if tabu_tenure == 0:
            return
        digest = state_key(state)
        if len(tabu_queue) >= tabu_tenure:
            expired = tabu_queue.popleft()
            tabu_set.remove(expired)
        tabu_queue.append(digest)
        tabu_set.add(digest)

    remember(current)

    for step in range(1, steps + 1):
        completed_steps = step
        trades = list(enumerate_moves(current))
        if not trades:
            termination = {
                "line": "no_proper_cycle_trades",
                "symbol": "no_proper_symbol_cycle_trades",
                "hybrid": "no_proper_hybrid_trades",
            }[move_family]
            break
        rng.shuffle(trades)

        sampled: list[tuple[int, Square]] = []
        for trade in trades:
            candidate = normalize_reduced(apply_trade(current, trade))
            digest = state_key(candidate)
            if digest in tabu_set:
                continue
            candidate_count = count_transversals(candidate)
            evaluated += 1
            sampled.append((candidate_count, candidate))
            if len(sampled) >= candidates_per_step:
                break
        if not sampled:
            continue

        candidate_count, candidate = min(
            sampled,
            key=lambda item: (item[0], square_sha256(item[1])),
        )
        delta = candidate_count - current_count
        temperature = max(
            initial_temperature * (cooling ** (step - 1)),
            1e-12,
        )
        if delta <= 0 or rng.random() < math.exp(-delta / temperature):
            current = candidate
            current_count = candidate_count
            accepted += 1
            remember(current)
            if current_count < best_count:
                best = current
                best_count = current_count
                best_step = step
                improving += 1
                improvements.append(
                    {
                        "step": step,
                        "transversals": best_count,
                        "sha256": square_sha256(best),
                    }
                )

    elapsed = time.perf_counter() - started
    return SearchResult(
        seed=seed,
        requested_steps=steps,
        completed_steps=completed_steps,
        starting_count=starting_count,
        best_count=best_count,
        final_count=current_count,
        best_step=best_step,
        evaluated_moves=evaluated,
        accepted_moves=accepted,
        improving_moves=improving,
        termination_reason=termination,
        elapsed_seconds=elapsed,
        best_square=best,
        final_square=current,
        improvements=tuple(improvements),
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("square", type=Path)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--steps", type=int, default=2000)
    parser.add_argument("--temperature", type=float, default=40.0)
    parser.add_argument("--cooling", type=float, default=0.997)
    parser.add_argument("--tabu-tenure", type=int, default=64)
    parser.add_argument("--candidates-per-step", type=int, default=8)
    parser.add_argument(
        "--move-family",
        choices=("line", "symbol", "hybrid"),
        default="line",
    )
    parser.add_argument(
        "--deduplicate-parastrophes",
        action="store_true",
        help="tabu-deduplicate the six explicitly normalized parastrophes",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--best-square", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(command_args)
    try:
        preflight_new_outputs(
            input_paths=[args.square],
            output_paths=[
                ("output JSON", args.output),
                ("best-square", args.best_square),
            ],
        )
        start_square = read_square(args.square)
        result = anneal(
            start_square,
            seed=args.seed,
            steps=args.steps,
            initial_temperature=args.temperature,
            cooling=args.cooling,
            tabu_tenure=args.tabu_tenure,
            candidates_per_step=args.candidates_per_step,
            move_family=args.move_family,
            deduplicate_parastrophes=args.deduplicate_parastrophes,
        )
        payload = asdict(result)
        payload.update(
            {
                "schema": "ryser-latin-bitrade-search-v2",
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "source_path": str(args.square),
                "source_sha256": square_sha256(start_square),
                "best_sha256": square_sha256(result.best_square),
                "parameters": {
                    "initial_temperature": args.temperature,
                    "cooling": args.cooling,
                    "tabu_tenure": args.tabu_tenure,
                    "candidates_per_step": args.candidates_per_step,
                    "move_family": args.move_family,
                    "deduplicate_parastrophes": (
                        args.deduplicate_parastrophes
                    ),
                },
            }
        )
        module_dir = Path(__file__).resolve().parent
        payload["provenance"] = build_provenance(
            command=[sys.executable, str(Path(__file__).resolve()), *command_args],
            source_files=[
                Path(__file__),
                module_dir / "latin_generators.py",
                module_dir / "latin_verifier.py",
                module_dir / "transversal_counter.py",
                module_dir / "provenance.py",
            ],
            input_files=[args.square],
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
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(
        json.dumps(
            {
                "starting_count": result.starting_count,
                "best_count": result.best_count,
                "best_step": result.best_step,
                "completed_steps": result.completed_steps,
                "elapsed_seconds": result.elapsed_seconds,
                "best_sha256": square_sha256(result.best_square),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
