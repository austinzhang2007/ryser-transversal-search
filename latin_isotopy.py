#!/usr/bin/env python3
"""Exact isotopy and paratopy witnesses for Latin squares.

The search fixes two source rows.  Their row permutation must be conjugate to
the corresponding permutation of two target rows, which reduces the search
from arbitrary triples of label permutations to the small set of explicit
cycle conjugacies.  Every returned witness is replayed cell by cell.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations
from typing import Iterator, Sequence

from latin_verifier import Square, require_latin

Permutation = tuple[int, ...]
CoordinateOrder = tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class Isotopism:
    """Maps source row, column, and symbol labels to target labels."""

    row_permutation: Permutation
    column_permutation: Permutation
    symbol_permutation: Permutation


@dataclass(frozen=True, slots=True)
class Paratopism:
    """An isotopism from the source to a coordinate conjugate of the target."""

    coordinate_order: CoordinateOrder
    isotopism: Isotopism


def _require_same_order(
    source: Sequence[Sequence[int]],
    target: Sequence[Sequence[int]],
) -> tuple[Square, Square]:
    left = require_latin(source)
    right = require_latin(target)
    if len(left) != len(right):
        raise ValueError("Latin squares must have the same order")
    return left, right


def _is_permutation(values: object, order: int) -> bool:
    return (
        isinstance(values, tuple)
        and len(values) == order
        and all(type(value) is int for value in values)
        and tuple(sorted(values)) == tuple(range(order))
    )


def apply_coordinate_permutation(
    square: Sequence[Sequence[int]],
    coordinate_order: CoordinateOrder,
) -> Square:
    """Permute the row/column/symbol roles of a Latin square."""

    latin = require_latin(square)
    if (
        not isinstance(coordinate_order, tuple)
        or tuple(sorted(coordinate_order)) != (0, 1, 2)
        or any(type(value) is not int for value in coordinate_order)
    ):
        raise ValueError("coordinate_order must be a permutation of (0, 1, 2)")
    order = len(latin)
    result = [[-1] * order for _ in range(order)]
    for row in range(order):
        for column in range(order):
            triple = (row, column, latin[row][column])
            new_row, new_column, new_symbol = (
                triple[coordinate_order[0]],
                triple[coordinate_order[1]],
                triple[coordinate_order[2]],
            )
            result[new_row][new_column] = new_symbol
    return require_latin(result)


def verify_isotopism(
    source: Sequence[Sequence[int]],
    target: Sequence[Sequence[int]],
    witness: object,
) -> bool:
    """Replay an isotopism witness against all cells."""

    left, right = _require_same_order(source, target)
    order = len(left)
    if type(witness) is not Isotopism or not all(
        _is_permutation(candidate, order)
        for candidate in (
            witness.row_permutation,
            witness.column_permutation,
            witness.symbol_permutation,
        )
    ):
        return False
    return all(
        right[witness.row_permutation[row]][
            witness.column_permutation[column]
        ]
        == witness.symbol_permutation[left[row][column]]
        for row in range(order)
        for column in range(order)
    )


def _cycles(permutation: Sequence[int]) -> tuple[Permutation, ...]:
    seen: set[int] = set()
    result: list[Permutation] = []
    for start in range(len(permutation)):
        if start in seen:
            continue
        cycle: list[int] = []
        value = start
        while value not in seen:
            seen.add(value)
            cycle.append(value)
            value = permutation[value]
        result.append(tuple(cycle))
    return tuple(result)


def _cycle_conjugacies(
    source_permutation: Permutation,
    target_permutation: Permutation,
) -> Iterator[Permutation]:
    """Yield every gamma satisfying gamma*p = q*gamma."""

    source_cycles = _cycles(source_permutation)
    target_cycles = _cycles(target_permutation)
    if sorted(map(len, source_cycles)) != sorted(map(len, target_cycles)):
        return
    target_by_length: dict[int, tuple[Permutation, ...]] = {}
    for length in sorted({len(cycle) for cycle in target_cycles}):
        target_by_length[length] = tuple(
            cycle for cycle in target_cycles if len(cycle) == length
        )

    image = [-1] * len(source_permutation)
    used: set[tuple[int, int]] = set()

    def visit(index: int) -> Iterator[Permutation]:
        if index == len(source_cycles):
            yield tuple(image)
            return
        source_cycle = source_cycles[index]
        length = len(source_cycle)
        for target_index, target_cycle in enumerate(target_by_length[length]):
            key = (length, target_index)
            if key in used:
                continue
            used.add(key)
            for shift in range(length):
                for offset, symbol in enumerate(source_cycle):
                    image[symbol] = target_cycle[(offset + shift) % length]
                yield from visit(index + 1)
            used.remove(key)

    yield from visit(0)


def iter_isotopisms(
    source: Sequence[Sequence[int]],
    target: Sequence[Sequence[int]],
) -> Iterator[Isotopism]:
    """Yield every checked isotopism witness in a stable order."""

    left, right = _require_same_order(source, target)
    order = len(left)
    if order == 1:
        witness = Isotopism((0,), (0,), (0,))
        if verify_isotopism(left, right, witness):
            yield witness
        return

    source_anchor_inverse = {
        symbol: column for column, symbol in enumerate(left[0])
    }
    source_row_permutation = tuple(
        left[1][source_anchor_inverse[symbol]] for symbol in range(order)
    )
    target_rows = {row: index for index, row in enumerate(right)}

    for first_target_row in range(order):
        target_anchor_inverse = {
            symbol: column
            for column, symbol in enumerate(right[first_target_row])
        }
        for second_target_row in range(order):
            if second_target_row == first_target_row:
                continue
            target_row_permutation = tuple(
                right[second_target_row][target_anchor_inverse[symbol]]
                for symbol in range(order)
            )
            for symbol_permutation in _cycle_conjugacies(
                source_row_permutation,
                target_row_permutation,
            ):
                column_permutation = tuple(
                    target_anchor_inverse[
                        symbol_permutation[left[0][column]]
                    ]
                    for column in range(order)
                )
                row_permutation: list[int] = []
                for row in range(order):
                    transformed = [-1] * order
                    for column, target_column in enumerate(column_permutation):
                        transformed[target_column] = symbol_permutation[
                            left[row][column]
                        ]
                    target_row = target_rows.get(tuple(transformed))
                    if target_row is None:
                        break
                    row_permutation.append(target_row)
                if len(row_permutation) != order:
                    continue
                witness = Isotopism(
                    tuple(row_permutation),
                    column_permutation,
                    symbol_permutation,
                )
                if verify_isotopism(left, right, witness):
                    yield witness


def find_isotopism(
    source: Sequence[Sequence[int]],
    target: Sequence[Sequence[int]],
) -> Isotopism | None:
    """Return the first checked isotopism witness, or ``None``."""

    return next(iter_isotopisms(source, target), None)


def verify_paratopism(
    source: Sequence[Sequence[int]],
    target: Sequence[Sequence[int]],
    witness: object,
) -> bool:
    """Replay a paratopism against the stated target conjugate."""

    if type(witness) is not Paratopism:
        return False
    try:
        conjugate = apply_coordinate_permutation(
            target,
            witness.coordinate_order,
        )
    except ValueError:
        return False
    return verify_isotopism(source, conjugate, witness.isotopism)


def iter_paratopisms(
    source: Sequence[Sequence[int]],
    target: Sequence[Sequence[int]],
) -> Iterator[Paratopism]:
    """Yield every checked paratopism witness in a stable order."""

    left, right = _require_same_order(source, target)
    for coordinate_order in permutations((0, 1, 2)):
        conjugate = apply_coordinate_permutation(right, coordinate_order)
        for isotopism in iter_isotopisms(left, conjugate):
            witness = Paratopism(coordinate_order, isotopism)
            if verify_paratopism(left, right, witness):
                yield witness


def find_paratopism(
    source: Sequence[Sequence[int]],
    target: Sequence[Sequence[int]],
) -> Paratopism | None:
    """Return the first checked paratopism witness, or ``None``."""

    return next(iter_paratopisms(source, target), None)


def transport_square(
    square: Sequence[Sequence[int]],
    witness: Paratopism,
) -> Square:
    """Apply the ambient coordinate-and-label map encoded by a witness.

    This preserves Latin structure and transversal *counts*.  It does not in
    general preserve a fixed-position blocker relation between two different
    squares when the coordinate permutation mixes symbols with rows or
    columns; callers must audit that relation again after transport.
    """

    latin = require_latin(square)
    order = len(latin)
    if (
        type(witness) is not Paratopism
        or tuple(sorted(witness.coordinate_order)) != (0, 1, 2)
        or any(type(value) is not int for value in witness.coordinate_order)
        or type(witness.isotopism) is not Isotopism
        or not all(
            _is_permutation(candidate, order)
            for candidate in (
                witness.isotopism.row_permutation,
                witness.isotopism.column_permutation,
                witness.isotopism.symbol_permutation,
            )
        )
    ):
        raise ValueError("witness must contain valid permutations of this order")

    inverse_coordinate_order = [-1, -1, -1]
    for conjugate_index, original_index in enumerate(witness.coordinate_order):
        inverse_coordinate_order[original_index] = conjugate_index
    label_maps = (
        witness.isotopism.row_permutation,
        witness.isotopism.column_permutation,
        witness.isotopism.symbol_permutation,
    )
    result = [[-1] * order for _ in range(order)]
    for row in range(order):
        for column in range(order):
            conjugate_triple = (
                label_maps[0][row],
                label_maps[1][column],
                label_maps[2][latin[row][column]],
            )
            target_row, target_column, target_symbol = tuple(
                conjugate_triple[inverse_coordinate_order[index]]
                for index in range(3)
            )
            result[target_row][target_column] = target_symbol
    return require_latin(result)
