#!/usr/bin/env python3
"""Parse, validate, and reduce finite Latin squares."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence


Square = tuple[tuple[int, ...], ...]


class SquareFormatError(ValueError):
    """Raised when a text matrix cannot represent a square over 0..n-1."""


@dataclass(frozen=True)
class ValidationResult:
    order: int
    is_latin: bool
    errors: tuple[str, ...]


def _as_square(rows: Iterable[Sequence[int]]) -> Square:
    return tuple(tuple(value for value in row) for row in rows)


def parse_square(text: str) -> Square:
    """Parse a whitespace-separated integer square.

    Blank lines and text from ``#`` to the end of a line are ignored.
    """

    rows: list[tuple[int, ...]] = []
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            row = tuple(int(token) for token in line.split())
        except ValueError as exc:
            raise SquareFormatError(
                f"line {line_number} contains a non-integer token"
            ) from exc
        rows.append(row)

    if not rows:
        raise SquareFormatError("no matrix rows found")

    width = len(rows[0])
    if any(len(row) != width for row in rows):
        lengths = ", ".join(str(len(row)) for row in rows)
        raise SquareFormatError(f"ragged matrix rows have lengths: {lengths}")
    if len(rows) != width:
        raise SquareFormatError(
            f"matrix is not square: {len(rows)} rows and {width} columns"
        )

    order = len(rows)
    for row_index, row in enumerate(rows):
        for col_index, value in enumerate(row):
            if not 0 <= value < order:
                raise SquareFormatError(
                    f"value {value} at ({row_index}, {col_index}) is outside "
                    f"0..{order - 1}"
                )
    return tuple(rows)


def read_square(path: str | Path) -> Square:
    return parse_square(Path(path).read_text(encoding="utf-8"))


def format_square(square: Sequence[Sequence[int]]) -> str:
    return "\n".join(" ".join(str(value) for value in row) for row in square) + "\n"


def validate_latin(square: Sequence[Sequence[int]]) -> ValidationResult:
    """Return all structural and Latin-property errors without mutating input."""

    rows = _as_square(square)
    order = len(rows)
    errors: list[str] = []
    if order == 0:
        return ValidationResult(0, False, ("square has no rows",))
    for row_index, row in enumerate(rows):
        if len(row) != order:
            errors.append(
                f"row {row_index} has length {len(row)} instead of {order}"
            )
    if errors:
        return ValidationResult(order, False, tuple(errors))

    for row_index, row in enumerate(rows):
        for col_index, value in enumerate(row):
            if type(value) is not int:
                errors.append(
                    f"value at ({row_index}, {col_index}) must be an integer, "
                    f"got {type(value).__name__}"
                )
            elif not 0 <= value < order:
                errors.append(
                    f"value {value} at ({row_index}, {col_index}) is outside "
                    f"0..{order - 1}"
                )
    if errors:
        return ValidationResult(order, False, tuple(errors))

    expected = set(range(order))
    for row_index, row in enumerate(rows):
        values = set(row)
        if values != expected:
            errors.append(
                f"row {row_index} is not a permutation of 0..{order - 1}: "
                f"missing={sorted(expected - values)}, "
                f"extra={sorted(values - expected)}"
            )
    for col_index in range(order):
        column = tuple(rows[row][col_index] for row in range(order))
        values = set(column)
        if values != expected:
            errors.append(
                f"column {col_index} is not a permutation of 0..{order - 1}: "
                f"missing={sorted(expected - values)}, "
                f"extra={sorted(values - expected)}"
            )
    return ValidationResult(order, not errors, tuple(errors))


def require_latin(square: Sequence[Sequence[int]]) -> Square:
    rows = _as_square(square)
    result = validate_latin(rows)
    if not result.is_latin:
        raise ValueError("square is not Latin: " + "; ".join(result.errors))
    return rows


def normalize_reduced(square: Sequence[Sequence[int]]) -> Square:
    """Return an isotopic square whose first row and column are 0..n-1."""

    rows = require_latin(square)
    order = len(rows)

    symbol_map = {symbol: col for col, symbol in enumerate(rows[0])}
    relabelled = tuple(
        tuple(symbol_map[value] for value in row)
        for row in rows
    )

    row_for_first_symbol = {
        relabelled[row][0]: row for row in range(order)
    }
    reduced = tuple(
        relabelled[row_for_first_symbol[first_symbol]]
        for first_symbol in range(order)
    )
    assert reduced[0] == tuple(range(order))
    assert tuple(row[0] for row in reduced) == tuple(range(order))
    return reduced


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("square", type=Path, help="whitespace-separated square file")
    parser.add_argument(
        "--normalize",
        action="store_true",
        help="print an isotopic reduced square after validation",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        square = read_square(args.square)
    except (OSError, SquareFormatError) as exc:
        print(f"INVALID: {exc}")
        return 2

    result = validate_latin(square)
    if not result.is_latin:
        for error in result.errors:
            print(f"INVALID: {error}")
        return 1

    print(f"LATIN order={result.order}")
    if args.normalize:
        print(format_square(normalize_reduced(square)), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
