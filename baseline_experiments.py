#!/usr/bin/env python3
"""Reproducible exact transversal baselines for constructed and random squares."""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from latin_generators import (
    affine_square,
    cyclic_square,
    random_reduced_latin,
    square_sha256,
)
from latin_verifier import Square, read_square, require_latin
from provenance import (
    build_provenance,
    preflight_new_outputs,
    write_text_exclusive,
)
from transversal_counter import count_transversals_with_stats


def _measure(
    kind: str,
    square: Sequence[Sequence[int]],
    *,
    seed: int | None = None,
    note: str | None = None,
) -> dict:
    latin = require_latin(square)
    result = count_transversals_with_stats(latin)
    entry = {
        "kind": kind,
        "sha256": square_sha256(latin),
        "transversals": result.count,
        "square": [list(row) for row in latin],
        "count_stats": asdict(result),
    }
    if seed is not None:
        entry["seed"] = seed
    if note is not None:
        entry["note"] = note
    return entry


def build_baseline_report(
    *,
    order: int = 11,
    random_samples: int = 20,
    master_seed: int = 2026072501,
    literature_square: Sequence[Sequence[int]] | None = None,
) -> dict:
    if order <= 0:
        raise ValueError("order must be positive")
    if random_samples < 0:
        raise ValueError("random_samples must be nonnegative")

    squares: list[dict] = []
    squares.append(_measure("cyclic_group", cyclic_square(order)))

    units = [value for value in range(1, order) if math.gcd(value, order) == 1]
    if len(units) >= 2:
        row_coefficient = next(value for value in units if value != 1)
        col_coefficient = next(
            value for value in units if value != row_coefficient
        )
        squares.append(
            _measure(
                f"affine_{row_coefficient}_{col_coefficient}",
                affine_square(order, row_coefficient, col_coefficient),
                note=(
                    "isotopic to the cyclic group table; included as a "
                    "symmetry check"
                ),
            )
        )

    if literature_square is not None:
        squares.append(
            _measure(
                "published_fewest_known",
                literature_square,
                note="author-maintained Wanless transversal data",
            )
        )

    master_rng = random.Random(master_seed)
    random_counts: list[int] = []
    for _ in range(random_samples):
        sample_seed = master_rng.getrandbits(64)
        square = random_reduced_latin(order, random.Random(sample_seed))
        entry = _measure("random_completion", square, seed=sample_seed)
        random_counts.append(entry["transversals"])
        squares.append(entry)

    distribution = {
        "samples": len(random_counts),
        "minimum": min(random_counts) if random_counts else None,
        "maximum": max(random_counts) if random_counts else None,
        "mean": statistics.fmean(random_counts) if random_counts else None,
        "median": statistics.median(random_counts) if random_counts else None,
        "counts": random_counts,
    }
    return {
        "schema": "ryser-order11-baseline-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "order": order,
        "master_seed": master_seed,
        "random_distribution": distribution,
        "squares": squares,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--order", type=int, default=11)
    parser.add_argument("--random-samples", type=int, default=20)
    parser.add_argument("--seed", type=int, default=2026072501)
    parser.add_argument("--literature", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(command_args)
    try:
        preflight_new_outputs(
            input_paths=[args.literature],
            output_paths=[("output JSON", args.output)],
        )
        literature: Square | None = (
            read_square(args.literature) if args.literature else None
        )
        report = build_baseline_report(
            order=args.order,
            random_samples=args.random_samples,
            master_seed=args.seed,
            literature_square=literature,
        )
        module_dir = Path(__file__).resolve().parent
        report["provenance"] = build_provenance(
            command=[sys.executable, str(Path(__file__).resolve()), *command_args],
            source_files=[
                Path(__file__),
                module_dir / "latin_generators.py",
                module_dir / "latin_verifier.py",
                module_dir / "transversal_counter.py",
                module_dir / "provenance.py",
            ],
            input_files=[args.literature] if args.literature else [],
        )
        write_text_exclusive(
            args.output,
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "order": report["order"],
                "random_distribution": report["random_distribution"],
                "output": str(args.output),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
