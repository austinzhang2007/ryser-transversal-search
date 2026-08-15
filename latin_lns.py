"""Exact, bounded Latin-square completions on a selected set of lines."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import random
from typing import Literal, Sequence

from latin_verifier import (
    Square,
    format_square,
    normalize_reduced,
    require_latin,
    validate_latin,
)


Orientation = Literal["row", "column"]


@dataclass(frozen=True)
class LineSetMove:
    """Replacement of selected rows or columns of a Latin square.

    ``anchor`` is the position held fixed while completing the selected lines.
    ``replacement`` follows the order of ``lines`` and contains complete lines.
    """

    orientation: Orientation
    lines: tuple[int, ...]
    anchor: int
    replacement: tuple[tuple[int, ...], ...]


@dataclass
class _NodeBudget:
    """Count expanded backtracking nodes without exceeding a fixed budget."""

    limit: int
    expanded_nodes: int = 0

    def try_expand(self) -> bool:
        if self.expanded_nodes >= self.limit:
            return False
        self.expanded_nodes += 1
        return True


@dataclass(frozen=True)
class TransversalPrefixCache:
    """Exact transversal DP prefix for replacements in selected *rows*.

    ``changed_rows`` identifies the only rows a candidate may replace.  The
    unchanged rows are processed once, before those rows, so ``count`` only
    needs to complete the saved DP layer.  Column-move callers should transpose
    both squares and pass column indices as ``changed_rows``.
    """

    square: Square
    changed_rows: tuple[int, ...]
    _fixed_rows: tuple[int, ...]
    _prefix_layer: dict[tuple[int, int], int]
    _full_mask: int

    @classmethod
    def from_square(
        cls, square: Sequence[Sequence[int]], changed_rows: Sequence[int]
    ) -> "TransversalPrefixCache":
        """Build a cache whose candidates may differ only in ``changed_rows``."""

        latin = require_latin(square)
        changed = tuple(changed_rows)
        order = len(latin)
        if len(set(changed)) != len(changed) or any(
            type(row) is not int or not 0 <= row < order for row in changed
        ):
            raise ValueError(f"changed rows must be unique values in range 0..{order - 1}")

        changed = tuple(sorted(changed))
        fixed_rows = tuple(row for row in range(order) if row not in changed)
        full_mask = (1 << order) - 1
        prefix_layer = _advance_transversal_layer(
            {(0, 0): 1}, latin, fixed_rows, full_mask
        )
        return cls(latin, changed, fixed_rows, prefix_layer, full_mask)

    def count(self, candidate: Sequence[Sequence[int]]) -> int:
        """Return the exact count, rejecting changes outside ``changed_rows``."""

        latin = require_latin(candidate)
        if len(latin) != len(self.square):
            raise ValueError("candidate order does not match the cached square")
        for row in self._fixed_rows:
            if latin[row] != self.square[row]:
                raise ValueError(f"candidate changes fixed row {row}")
        final_layer = _advance_transversal_layer(
            self._prefix_layer, latin, self.changed_rows, self._full_mask
        )
        return final_layer.get((self._full_mask, self._full_mask), 0)


def _advance_transversal_layer(
    initial: dict[tuple[int, int], int],
    square: Square,
    rows: Sequence[int],
    full_mask: int,
) -> dict[tuple[int, int], int]:
    """Advance a transversal DP layer through the given rows exactly."""

    current = initial
    for row in rows:
        following: dict[tuple[int, int], int] = {}
        for (used_columns, used_symbols), multiplicity in current.items():
            available_columns = full_mask ^ used_columns
            while available_columns:
                column_bit = available_columns & -available_columns
                available_columns ^= column_bit
                column = column_bit.bit_length() - 1
                symbol_bit = 1 << square[row][column]
                if used_symbols & symbol_bit:
                    continue
                key = (used_columns | column_bit, used_symbols | symbol_bit)
                following[key] = following.get(key, 0) + multiplicity
        current = following
    return current


def _intercalate_count(square: Square) -> int:
    """Count two-by-two subsquares of the form ``a b / b a``."""

    order = len(square)
    count = 0
    for first_row in range(order):
        for second_row in range(first_row + 1, order):
            for first_column in range(order):
                for second_column in range(first_column + 1, order):
                    if (
                        square[first_row][first_column]
                        == square[second_row][second_column]
                        and square[first_row][second_column]
                        == square[second_row][first_column]
                    ):
                        count += 1
    return count


def _pair_cycle_count(square: Square, first_row: int, second_row: int) -> int:
    """Return the number of cycles in the symbol permutation of two rows."""

    mapping = {
        square[first_row][column]: square[second_row][column]
        for column in range(len(square))
    }
    seen: set[int] = set()
    cycles = 0
    for symbol in range(len(square)):
        if symbol in seen:
            continue
        cycles += 1
        while symbol not in seen:
            seen.add(symbol)
            symbol = mapping[symbol]
    return cycles


def _partial_transversal_total(square: Square, depth: int) -> int:
    """Count partial transversals on the first bounded number of rows."""

    full_mask = (1 << len(square)) - 1
    layer = _advance_transversal_layer(
        {(0, 0): 1}, square, range(min(depth, len(square))), full_mask
    )
    return sum(layer.values())


def candidate_features(
    current: Sequence[Sequence[int]],
    candidate: Sequence[Sequence[int]],
    orientation: Orientation,
    lines: Sequence[int],
) -> dict[str, int]:
    """Return deterministic structural proxies, never a transversal estimate.

    For column moves, the line-based and bounded partial-transversal features
    are computed on the transposed candidate.  This mirrors the cache's
    row-only semantics while keeping the original-cell Hamming distance.
    """

    current_latin = require_latin(current)
    candidate_latin = require_latin(candidate)
    if len(current_latin) != len(candidate_latin):
        raise ValueError("current and candidate must have the same order")
    selected_orientation, selected_lines = _validate_selection(
        current_latin, orientation, lines
    )
    hamming_distance = sum(
        before != after
        for before_row, after_row in zip(current_latin, candidate_latin, strict=True)
        for before, after in zip(before_row, after_row, strict=True)
    )
    oriented_candidate = (
        candidate_latin
        if selected_orientation == "row"
        else _transpose(candidate_latin)
    )
    pair_cycles = [
        _pair_cycle_count(oriented_candidate, first, second)
        for index, first in enumerate(selected_lines)
        for second in selected_lines[index + 1 :]
    ]
    return {
        "line_count": len(selected_lines),
        "orientation": 0 if selected_orientation == "row" else 1,
        "hamming_distance": hamming_distance,
        "intercalate_count": _intercalate_count(candidate_latin),
        "pair_cycle_count": sum(pair_cycles),
        "max_pair_cycle_count": max(pair_cycles, default=0),
        "partial_transversals_4": _partial_transversal_total(oriented_candidate, 4),
        "partial_transversals_6": _partial_transversal_total(oriented_candidate, 6),
    }


def _transpose(square: Square) -> Square:
    return tuple(
        tuple(square[row][column] for row in range(len(square)))
        for column in range(len(square))
    )


def _normalised_sha256(square: Square) -> str:
    normalised = normalize_reduced(square)
    return hashlib.sha256(format_square(normalised).encode("ascii")).hexdigest()


def _validate_selection(
    square: Square, orientation: str, lines: Sequence[int]
) -> tuple[Orientation, tuple[int, ...]]:
    if orientation not in ("row", "column"):
        raise ValueError("orientation must be 'row' or 'column'")
    selected = tuple(lines)
    if len(selected) < 2:
        raise ValueError("at least two lines must be selected")
    if len(set(selected)) != len(selected):
        raise ValueError("selected lines must be unique")
    order = len(square)
    if any(type(line) is not int or not 0 <= line < order for line in selected):
        raise ValueError(f"selected lines must be in range 0..{order - 1}")
    return orientation, selected


def _row_completions(
    square: Square,
    lines: tuple[int, ...],
    rng: random.Random,
    limit: int,
    max_nodes: int,
) -> list[LineSetMove]:
    """Enumerate bounded alternative completions for selected rows."""

    order = len(square)
    anchor = 0
    allowed_by_column = [
        sum(1 << square[row][column] for row in lines)
        for column in range(order)
    ]
    replacement = [[-1] * order for _ in lines]
    row_used = [0] * len(lines)
    column_used = [0] * order
    for line_index, row in enumerate(lines):
        value = square[row][anchor]
        bit = 1 << value
        replacement[line_index][anchor] = value
        row_used[line_index] = bit
        column_used[anchor] |= bit

    unfilled = {
        (line_index, column)
        for line_index in range(len(lines))
        for column in range(order)
        if column != anchor
    }
    original_hash = _normalised_sha256(square)
    seen_hashes: set[str] = set()
    moves: list[LineSetMove] = []
    budget = _NodeBudget(max_nodes)
    exhausted = False

    def record_completion() -> None:
        candidate_rows = [list(row) for row in square]
        for line_index, row in enumerate(lines):
            candidate_rows[row] = replacement[line_index]
        candidate = tuple(tuple(row) for row in candidate_rows)
        candidate_hash = _normalised_sha256(candidate)
        if candidate_hash == original_hash or candidate_hash in seen_hashes:
            return
        seen_hashes.add(candidate_hash)
        moves.append(
            LineSetMove(
                "row",
                lines,
                anchor,
                tuple(tuple(row) for row in replacement),
            )
        )

    def search() -> None:
        nonlocal exhausted
        if exhausted or len(moves) >= limit:
            return
        if not unfilled:
            record_completion()
            return
        if not budget.try_expand():
            exhausted = True
            return

        best_count = order + 1
        best_cells: list[tuple[int, int, int]] = []
        for line_index, column in sorted(unfilled):
            candidates = allowed_by_column[column] & ~(
                row_used[line_index] | column_used[column]
            )
            count = candidates.bit_count()
            if count == 0:
                return
            if count < best_count:
                best_count = count
                best_cells = [(line_index, column, candidates)]
            elif count == best_count:
                best_cells.append((line_index, column, candidates))

        line_index, column, candidate_mask = rng.choice(best_cells)
        values: list[int] = []
        while candidate_mask:
            bit = candidate_mask & -candidate_mask
            candidate_mask ^= bit
            values.append(bit.bit_length() - 1)
        rng.shuffle(values)

        unfilled.remove((line_index, column))
        for value in values:
            bit = 1 << value
            replacement[line_index][column] = value
            row_used[line_index] |= bit
            column_used[column] |= bit
            search()
            row_used[line_index] ^= bit
            column_used[column] ^= bit
            replacement[line_index][column] = -1
            if exhausted or len(moves) >= limit:
                break
        unfilled.add((line_index, column))

    search()
    return moves


def generate_line_set_completions(
    square: Sequence[Sequence[int]],
    orientation: Orientation,
    lines: Sequence[int],
    rng: random.Random,
    limit: int,
    max_nodes: int,
) -> list[LineSetMove]:
    """Return up to ``limit`` distinct normalised alternatives for selected lines.

    The bounded MRV search preserves each selected-column symbol multiset.  It
    stops when ``max_nodes`` is reached, so an empty or partial result is not an
    exhaustive non-existence certificate.
    """

    latin = require_latin(square)
    selected_orientation, selected = _validate_selection(latin, orientation, lines)
    if limit <= 0:
        raise ValueError("limit must be positive")
    if max_nodes <= 0:
        raise ValueError("max_nodes must be positive")
    if not isinstance(rng, random.Random):
        raise TypeError("rng must be a random.Random instance")

    if selected_orientation == "row":
        return _row_completions(latin, selected, rng, limit, max_nodes)

    transposed = _transpose(latin)
    row_moves = _row_completions(transposed, selected, rng, limit, max_nodes)
    return [
        LineSetMove("column", move.lines, move.anchor, move.replacement)
        for move in row_moves
    ]


def apply_line_set_move(
    square: Sequence[Sequence[int]], move: LineSetMove
) -> Square:
    """Apply a line-set move, rejecting malformed moves before replacement."""

    latin = require_latin(square)
    orientation, lines = _validate_selection(latin, move.orientation, move.lines)
    order = len(latin)
    if type(move.anchor) is not int or not 0 <= move.anchor < order:
        raise ValueError(f"move anchor must be in range 0..{order - 1}")
    if len(move.replacement) != len(lines) or any(
        len(line) != order for line in move.replacement
    ):
        raise ValueError("move replacement must contain one complete selected line")

    result = [list(line) for line in latin]
    if orientation == "row":
        for row, replacement in zip(lines, move.replacement, strict=True):
            result[row] = list(replacement)
    else:
        for column, replacement in zip(lines, move.replacement, strict=True):
            for row, value in enumerate(replacement):
                result[row][column] = value
    applied = tuple(tuple(line) for line in result)
    validation = validate_latin(applied)
    if not validation.is_latin:
        raise ValueError(
            "move replacement does not produce a Latin square: "
            + "; ".join(validation.errors)
        )
    return applied
