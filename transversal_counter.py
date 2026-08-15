#!/usr/bin/env python3
"""Exact full-transversal counting by row and two bit masks."""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterator, Sequence

from latin_verifier import Square, read_square, require_latin


Position = tuple[int, ...]


@dataclass(frozen=True)
class CountResult:
    order: int
    count: int
    states: int
    transitions: int
    layer_states: tuple[int, ...]
    elapsed_seconds: float


def count_transversals_with_stats(
    square: Sequence[Sequence[int]],
) -> CountResult:
    """Count full transversals exactly.

    After processing ``row`` rows, ``current[(C, S)]`` is the number of
    partial transversals that use precisely the columns in ``C`` and symbols
    in ``S``. Rows need no mask because they are processed in fixed order.
    """

    latin: Square = require_latin(square)
    order = len(latin)
    full_mask = (1 << order) - 1
    symbol_bits = tuple(
        tuple(1 << latin[row][col] for col in range(order))
        for row in range(order)
    )

    started = time.perf_counter()
    current: dict[tuple[int, int], int] = {(0, 0): 1}
    layer_states = [1]
    states = 1
    transitions = 0

    for row in range(order):
        following: dict[tuple[int, int], int] = {}
        for (used_columns, used_symbols), multiplicity in current.items():
            available_columns = full_mask ^ used_columns
            while available_columns:
                column_bit = available_columns & -available_columns
                available_columns ^= column_bit
                column = column_bit.bit_length() - 1
                symbol_bit = symbol_bits[row][column]
                if used_symbols & symbol_bit:
                    continue
                key = (
                    used_columns | column_bit,
                    used_symbols | symbol_bit,
                )
                following[key] = following.get(key, 0) + multiplicity
                transitions += 1
        current = following
        layer_states.append(len(current))
        states += len(current)

    count = current.get((full_mask, full_mask), 0)
    return CountResult(
        order=order,
        count=count,
        states=states,
        transitions=transitions,
        layer_states=tuple(layer_states),
        elapsed_seconds=time.perf_counter() - started,
    )


def count_transversals(square: Sequence[Sequence[int]]) -> int:
    return count_transversals_with_stats(square).count


def iter_transversal_positions(
    square: Sequence[Sequence[int]],
) -> Iterator[Position]:
    """Yield all full transversal positions in lexicographic order."""

    latin: Square = require_latin(square)
    order = len(latin)

    def search(
        row: int,
        used_columns: int,
        used_symbols: int,
        columns: Position,
    ) -> Iterator[Position]:
        if row == order:
            yield columns
            return

        for column in range(order):
            column_bit = 1 << column
            if used_columns & column_bit:
                continue
            symbol_bit = 1 << latin[row][column]
            if used_symbols & symbol_bit:
                continue
            yield from search(
                row + 1,
                used_columns | column_bit,
                used_symbols | symbol_bit,
                columns + (column,),
            )

    yield from search(0, 0, 0, ())


def enumerate_transversal_positions(
    square: Sequence[Sequence[int]],
) -> tuple[Position, ...]:
    """Return all full transversal positions in lexicographic order."""

    return tuple(iter_transversal_positions(square))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("square", type=Path)
    parser.add_argument(
        "--json",
        action="store_true",
        help="print count and reproducibility statistics as JSON",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        result = count_transversals_with_stats(read_square(args.square))
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2
    if args.json:
        print(json.dumps(asdict(result), sort_keys=True))
    else:
        print(result.count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
