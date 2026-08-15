#!/usr/bin/env python3
"""Strict Jacobson--Matthews proper/improper Latin-square states."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Sequence

from latin_verifier import Square, require_latin


@dataclass(frozen=True)
class CubeMove:
    i: int
    j: int
    k: int
    i_prime: int
    j_prime: int
    k_prime: int

    def inverse(self) -> "CubeMove":
        """Return the cube move whose update negates this move's update."""

        return CubeMove(
            self.i_prime,
            self.j_prime,
            self.k_prime,
            self.i,
            self.j,
            self.k,
        )


@dataclass(frozen=True)
class ImproperLatinState:
    order: int
    entries: tuple[int, ...]

    @property
    def is_proper(self) -> bool:
        validate_improper_state(self)
        return -1 not in self.entries

    @property
    def defect(self) -> tuple[int, int, int] | None:
        """Return the unique negative coordinate, if there is one."""

        validate_improper_state(self)
        negative_offsets = [
            offset for offset, value in enumerate(self.entries) if value == -1
        ]
        if len(negative_offsets) != 1:
            return None
        offset = negative_offsets[0]
        i, remainder = divmod(offset, self.order * self.order)
        j, k = divmod(remainder, self.order)
        return i, j, k


def _offset(order: int, i: int, j: int, k: int) -> int:
    return (i * order + j) * order + k


def _entry(state: ImproperLatinState, i: int, j: int, k: int) -> int:
    return state.entries[_offset(state.order, i, j, k)]


def validate_improper_state(state: ImproperLatinState) -> None:
    """Raise when ``state`` is not a strict proper or one-defect state."""

    if not isinstance(state, ImproperLatinState):
        raise TypeError("state must be an ImproperLatinState")
    if type(state.order) is not int:
        raise TypeError("state order must be an exact integer")
    if state.order <= 0:
        raise ValueError("state order must be positive")
    if type(state.entries) is not tuple:
        raise TypeError("state entries must be a tuple")

    order = state.order
    expected_length = order**3
    if len(state.entries) != expected_length:
        raise ValueError(
            f"state entries have length {len(state.entries)} "
            f"instead of {expected_length}"
        )
    for offset, value in enumerate(state.entries):
        if type(value) is not int:
            raise TypeError(f"entry {offset} must be an exact integer")
        if value not in (-1, 0, 1):
            raise ValueError(f"entry {offset} must be one of -1, 0, 1")

    for i in range(order):
        for j in range(order):
            if sum(_entry(state, i, j, k) for k in range(order)) != 1:
                raise ValueError(
                    f"line with fixed coordinates i={i}, j={j} does not sum to one"
                )
    for i in range(order):
        for k in range(order):
            if sum(_entry(state, i, j, k) for j in range(order)) != 1:
                raise ValueError(
                    f"line with fixed coordinates i={i}, k={k} does not sum to one"
                )
    for j in range(order):
        for k in range(order):
            if sum(_entry(state, i, j, k) for i in range(order)) != 1:
                raise ValueError(
                    f"line with fixed coordinates j={j}, k={k} does not sum to one"
                )

    negative_count = state.entries.count(-1)
    positive_count = state.entries.count(1)
    if negative_count == 0:
        if positive_count != order**2:
            raise ValueError(
                f"proper state has {positive_count} positive entries "
                f"instead of {order**2}"
            )
    elif negative_count == 1:
        if positive_count != order**2 + 1:
            raise ValueError(
                f"improper state has {positive_count} positive entries "
                f"instead of {order**2 + 1}"
            )
    else:
        raise ValueError(
            f"state has invalid negative-entry count {negative_count}; expected 0 or 1"
        )


def state_from_square(square: Sequence[Sequence[int]]) -> ImproperLatinState:
    """Encode a Latin square as its proper incidence tensor."""

    latin = require_latin(square)
    order = len(latin)
    entries = [0] * (order**3)
    for i, row in enumerate(latin):
        for j, symbol in enumerate(row):
            entries[_offset(order, i, j, symbol)] = 1
    state = ImproperLatinState(order, tuple(entries))
    validate_improper_state(state)
    return state


def state_to_square(state: ImproperLatinState) -> Square:
    """Extract a Latin square from a proper incidence tensor."""

    validate_improper_state(state)
    if not state.is_proper:
        raise ValueError("cannot extract a square from an improper state")

    order = state.order
    rows: list[tuple[int, ...]] = []
    for i in range(order):
        row: list[int] = []
        for j in range(order):
            symbols = [
                k for k in range(order) if _entry(state, i, j, k) == 1
            ]
            if len(symbols) != 1:
                raise ValueError(
                    f"cell ({i}, {j}) does not have exactly one positive symbol"
                )
            row.append(symbols[0])
        rows.append(tuple(row))
    return require_latin(tuple(rows))


def _positive_coordinates_on_base_lines(
    state: ImproperLatinState,
    base: tuple[int, int, int],
) -> tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...]]:
    i, j, k = base
    order = state.order
    i_choices = tuple(
        i_prime
        for i_prime in range(order)
        if _entry(state, i_prime, j, k) == 1
    )
    j_choices = tuple(
        j_prime
        for j_prime in range(order)
        if _entry(state, i, j_prime, k) == 1
    )
    k_choices = tuple(
        k_prime
        for k_prime in range(order)
        if _entry(state, i, j, k_prime) == 1
    )
    expected = 1 if state.is_proper else 2
    if not all(
        len(choices) == expected
        for choices in (i_choices, j_choices, k_choices)
    ):
        raise ValueError(
            "base lines do not have the required number of positive entries"
        )
    return i_choices, j_choices, k_choices


def choose_cube_move(
    state: ImproperLatinState,
    rng: random.Random,
) -> CubeMove:
    """Choose a Jacobson--Matthews cube move from a validated state."""

    validate_improper_state(state)
    if not isinstance(rng, random.Random):
        raise TypeError("rng must be a random.Random")

    if state.is_proper:
        zero_entries = tuple(
            (i, j, k)
            for i in range(state.order)
            for j in range(state.order)
            for k in range(state.order)
            if _entry(state, i, j, k) == 0
        )
        if not zero_entries:
            raise ValueError("order 1 has no cube move")
        base = rng.choice(zero_entries)
    else:
        defect = state.defect
        if defect is None:
            raise ValueError("improper state does not have a unique defect")
        base = defect

    i_choices, j_choices, k_choices = _positive_coordinates_on_base_lines(
        state, base
    )
    i, j, k = base
    return CubeMove(
        i,
        j,
        k,
        rng.choice(i_choices),
        rng.choice(j_choices),
        rng.choice(k_choices),
    )


def _validate_move(state: ImproperLatinState, move: CubeMove) -> None:
    if not isinstance(move, CubeMove):
        raise TypeError("move must be a CubeMove")
    coordinates = (
        move.i,
        move.j,
        move.k,
        move.i_prime,
        move.j_prime,
        move.k_prime,
    )
    for coordinate in coordinates:
        if type(coordinate) is not int:
            raise TypeError("move coordinates must be exact integers")
        if not 0 <= coordinate < state.order:
            raise ValueError(
                f"move coordinate {coordinate} is outside the valid range"
            )
    if (
        move.i == move.i_prime
        or move.j == move.j_prime
        or move.k == move.k_prime
    ):
        raise ValueError(
            "each primed move coordinate must differ from its unprimed partner"
        )


def apply_cube_move(
    state: ImproperLatinState,
    move: CubeMove,
) -> ImproperLatinState:
    """Apply the signed eight-corner cube update and validate its result."""

    validate_improper_state(state)
    _validate_move(state, move)
    entries = list(state.entries)
    additions = (
        (move.i, move.j, move.k),
        (move.i_prime, move.j_prime, move.k),
        (move.i_prime, move.j, move.k_prime),
        (move.i, move.j_prime, move.k_prime),
    )
    subtractions = (
        (move.i_prime, move.j, move.k),
        (move.i, move.j_prime, move.k),
        (move.i, move.j, move.k_prime),
        (move.i_prime, move.j_prime, move.k_prime),
    )
    for coordinate in additions:
        entries[_offset(state.order, *coordinate)] += 1
    for coordinate in subtractions:
        entries[_offset(state.order, *coordinate)] -= 1

    result = ImproperLatinState(state.order, tuple(entries))
    validate_improper_state(result)
    return result


def cube_step(
    state: ImproperLatinState,
    rng: random.Random,
) -> ImproperLatinState:
    """Choose and apply one validated cube move."""

    return apply_cube_move(state, choose_cube_move(state, rng))
