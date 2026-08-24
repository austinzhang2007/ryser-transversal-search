#!/usr/bin/env python3
"""Deterministic exact beam search over complete hybrid Latin trades."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from latin_generators import square_sha256
from latin_isotopy import find_paratopism
from latin_trade_search import (
    Trade,
    apply_trade,
    enumerate_hybrid_trades,
)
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
from transversal_counter import count_transversals, iter_transversal_positions
from transversal_sat import solve_transversal


@dataclass(frozen=True)
class BeamEntry:
    sha256: str
    transversal_count: int
    square: Square
    parent_sha256: str
    trade: Trade


@dataclass(frozen=True)
class BeamLayer:
    depth: int
    generated_moves: int
    unique_candidates: int
    fresh_states: int
    layer_min_count: int | None
    paratopy_rejections: int
    frontier: tuple[BeamEntry, ...]


@dataclass(frozen=True)
class BeamSearchResult:
    requested_depth: int
    beam_width: int
    deduplicate_paratopies: bool
    starting_count: int
    best_count: int
    best_square: Square
    best_sha256: str
    best_depth: int
    best_path: tuple[Trade, ...]
    completed_depth: int
    exact_evaluations: int
    visited_states: int
    termination_reason: str
    elapsed_seconds: float
    layers: tuple[BeamLayer, ...]


def _require_nonnegative_integer(name: str, value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a nonnegative exact integer")
    return value


def _require_positive_integer(name: str, value: object) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive exact integer")
    return value


def _score_squares(
    squares: Sequence[Square],
    *,
    workers: int,
) -> tuple[int, ...]:
    if workers == 1 or not squares:
        return tuple(count_transversals(square) for square in squares)

    process_count = min(workers, len(squares))
    chunk_size = (len(squares) + process_count - 1) // process_count
    chunks = [
        squares[start : start + chunk_size]
        for start in range(0, len(squares), chunk_size)
    ]
    processes: list[subprocess.Popen[str]] = []
    for _chunk in chunks:
        processes.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(Path(__file__).resolve()),
                    "--score-worker",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        )

    for process, chunk in zip(processes, chunks, strict=True):
        if process.stdin is None:
            raise AssertionError("score worker stdin was not created")
        json.dump(chunk, process.stdin, separators=(",", ":"))
        process.stdin.close()

    scores: list[int] = []
    for process, chunk in zip(processes, chunks, strict=True):
        if process.stdout is None or process.stderr is None:
            raise AssertionError("score worker pipes were not created")
        stdout = process.stdout.read()
        stderr = process.stderr.read()
        return_code = process.wait()
        if return_code != 0:
            raise RuntimeError(
                f"score worker exited {return_code}: {stderr.strip()}"
            )
        decoded = json.loads(stdout)
        if (
            not isinstance(decoded, list)
            or len(decoded) != len(chunk)
            or any(type(value) is not int or value < 0 for value in decoded)
        ):
            raise RuntimeError("score worker returned invalid counts")
        scores.extend(decoded)
    return tuple(scores)


def _score_worker_main() -> int:
    raw_squares = json.load(sys.stdin)
    if not isinstance(raw_squares, list):
        raise ValueError("score worker input must be a list")
    squares = [
        tuple(tuple(row) for row in raw_square)
        for raw_square in raw_squares
    ]
    json.dump(
        [count_transversals(square) for square in squares],
        sys.stdout,
        separators=(",", ":"),
    )
    return 0


def _reconstruct_path(
    start: Square,
    target: Square,
    parents: dict[Square, tuple[Square, Trade]],
) -> tuple[Trade, ...]:
    reversed_path: list[Trade] = []
    current = target
    while current != start:
        parent, trade = parents[current]
        reversed_path.append(trade)
        current = parent
    reversed_path.reverse()
    return tuple(reversed_path)


def run_trade_beam(
    square: Sequence[Sequence[int]],
    *,
    depth: int,
    beam_width: int,
    workers: int = 1,
    deduplicate_paratopies: bool = False,
) -> BeamSearchResult:
    """Expand complete hybrid-trade layers and retain exact lowest states."""

    requested_depth = _require_nonnegative_integer("depth", depth)
    width = _require_positive_integer("beam_width", beam_width)
    worker_count = _require_positive_integer("workers", workers)
    if type(deduplicate_paratopies) is not bool:
        raise ValueError("deduplicate_paratopies must be an exact bool")
    start = normalize_reduced(require_latin(square))
    started = time.perf_counter()
    start_count = count_transversals(start)
    start_sha = square_sha256(start)

    visited_counts: dict[Square, int] = {start: start_count}
    parents: dict[Square, tuple[Square, Trade]] = {}
    state_depth: dict[Square, int] = {start: 0}
    frontier: tuple[Square, ...] = (start,)
    layers: list[BeamLayer] = []
    best = start
    best_count = start_count
    best_sha = start_sha
    exact_evaluations = 0
    completed_depth = 0
    termination = "depth_limit"
    paratopy_representatives: dict[int, list[Square]] = {
        start_count: [start]
    }

    for layer_depth in range(1, requested_depth + 1):
        candidate_parents: dict[Square, tuple[Square, Trade]] = {}
        generated_moves = 0
        for parent in frontier:
            for trade in enumerate_hybrid_trades(parent):
                generated_moves += 1
                candidate = normalize_reduced(apply_trade(parent, trade))
                candidate_parents.setdefault(candidate, (parent, trade))

        fresh = [
            candidate
            for candidate in candidate_parents
            if candidate not in visited_counts
        ]
        fresh.sort(key=square_sha256)
        scores = _score_squares(fresh, workers=worker_count)
        exact_evaluations += len(fresh)

        entries: list[BeamEntry] = []
        for candidate, count in zip(fresh, scores, strict=True):
            parent, trade = candidate_parents[candidate]
            digest = square_sha256(candidate)
            visited_counts[candidate] = count
            parents[candidate] = (parent, trade)
            state_depth[candidate] = layer_depth
            entries.append(
                BeamEntry(
                    sha256=digest,
                    transversal_count=count,
                    square=candidate,
                    parent_sha256=square_sha256(parent),
                    trade=trade,
                )
            )
            if (count, digest) < (best_count, best_sha):
                best = candidate
                best_count = count
                best_sha = digest

        entries.sort(key=lambda entry: (entry.transversal_count, entry.sha256))
        retained_list: list[BeamEntry] = []
        paratopy_rejections = 0
        for entry in entries:
            if deduplicate_paratopies:
                representatives = paratopy_representatives.setdefault(
                    entry.transversal_count,
                    [],
                )
                if any(
                    find_paratopism(representative, entry.square) is not None
                    for representative in representatives
                ):
                    paratopy_rejections += 1
                    continue
                representatives.append(entry.square)
            retained_list.append(entry)
            if len(retained_list) >= width:
                break
        retained = tuple(retained_list)
        layers.append(
            BeamLayer(
                depth=layer_depth,
                generated_moves=generated_moves,
                unique_candidates=len(candidate_parents),
                fresh_states=len(fresh),
                layer_min_count=(entries[0].transversal_count if entries else None),
                paratopy_rejections=paratopy_rejections,
                frontier=retained,
            )
        )
        completed_depth = layer_depth

        if best_count == 0:
            termination = "zero_found"
            break
        if not retained:
            termination = "no_fresh_states"
            break
        frontier = tuple(entry.square for entry in retained)

    elapsed = time.perf_counter() - started
    return BeamSearchResult(
        requested_depth=requested_depth,
        beam_width=width,
        deduplicate_paratopies=deduplicate_paratopies,
        starting_count=start_count,
        best_count=best_count,
        best_square=best,
        best_sha256=best_sha,
        best_depth=state_depth[best],
        best_path=_reconstruct_path(start, best, parents),
        completed_depth=completed_depth,
        exact_evaluations=exact_evaluations,
        visited_states=len(visited_counts),
        termination_reason=termination,
        elapsed_seconds=elapsed,
        layers=tuple(layers),
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("square", type=Path)
    parser.add_argument("--depth", type=int, required=True)
    parser.add_argument("--beam-width", type=int, required=True)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--deduplicate-paratopies", action="store_true")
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
        result = run_trade_beam(
            start_square,
            depth=args.depth,
            beam_width=args.beam_width,
            workers=args.workers,
            deduplicate_paratopies=args.deduplicate_paratopies,
        )
        payload = asdict(result)
        payload.update(
            {
                "schema": "ryser-latin-trade-beam-v1",
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "source_path": str(args.square),
                "source_sha256": square_sha256(start_square),
                "parameters": {
                    "depth": args.depth,
                    "beam_width": args.beam_width,
                    "deduplicate_paratopies": args.deduplicate_paratopies,
                    "workers": args.workers,
                },
                "is_ryser_counterexample_certificate": False,
            }
        )
        if result.best_count == 0:
            concrete_count = sum(
                1 for _ in iter_transversal_positions(result.best_square)
            )
            sat_result = solve_transversal(result.best_square)
            if concrete_count != 0 or sat_result.status != "UNSAT":
                raise AssertionError("independent zero-candidate audit disagreed")
            payload["zero_candidate_gate"] = {
                "concrete_enumeration_count": concrete_count,
                "cell_sat": asdict(sat_result),
                "external_formal_certificate_required": True,
            }

        module_dir = Path(__file__).resolve().parent
        payload["provenance"] = build_provenance(
            command=[sys.executable, str(Path(__file__).resolve()), *command_args],
            source_files=[
                Path(__file__),
                module_dir / "latin_generators.py",
                module_dir / "latin_trade_search.py",
                module_dir / "latin_verifier.py",
                module_dir / "transversal_counter.py",
                module_dir / "transversal_sat.py",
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
    except (AssertionError, OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(
        json.dumps(
            {
                "best_count": result.best_count,
                "best_depth": result.best_depth,
                "best_sha256": result.best_sha256,
                "completed_depth": result.completed_depth,
                "elapsed_seconds": result.elapsed_seconds,
                "exact_evaluations": result.exact_evaluations,
                "starting_count": result.starting_count,
                "termination_reason": result.termination_reason,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--score-worker"]:
        raise SystemExit(_score_worker_main())
    raise SystemExit(main())
