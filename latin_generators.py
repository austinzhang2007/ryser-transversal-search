#!/usr/bin/env python3
"""Deterministic constructions and reproducible randomized Latin completion."""

from __future__ import annotations

import hashlib
import math
import random
from typing import Sequence

from latin_verifier import Square, format_square, normalize_reduced, validate_latin


def cyclic_square(order: int) -> Square:
    if order <= 0:
        raise ValueError("order must be positive")
    return tuple(
        tuple((row + col) % order for col in range(order))
        for row in range(order)
    )


def affine_square(
    order: int,
    row_coefficient: int = 1,
    col_coefficient: int = 1,
) -> Square:
    if order <= 0:
        raise ValueError("order must be positive")
    if (
        math.gcd(row_coefficient, order) != 1
        or math.gcd(col_coefficient, order) != 1
    ):
        raise ValueError("both affine coefficients must be coprime to the order")
    square = tuple(
        tuple(
            (row_coefficient * row + col_coefficient * col) % order
            for col in range(order)
        )
        for row in range(order)
    )
    return normalize_reduced(square)


def square_sha256(square: Sequence[Sequence[int]]) -> str:
    return hashlib.sha256(format_square(square).encode("ascii")).hexdigest()


def random_reduced_latin(
    order: int,
    rng: random.Random,
    *,
    max_nodes: int = 5_000_000,
) -> Square:
    """Complete a random reduced Latin square with MRV backtracking.

    This is a reproducible randomized completion procedure, not a uniform
    sampler over reduced Latin squares.
    """

    if order <= 0:
        raise ValueError("order must be positive")
    if max_nodes <= 0:
        raise ValueError("max_nodes must be positive")
    if order == 1:
        return ((0,),)

    full_mask = (1 << order) - 1
    grid = [[-1] * order for _ in range(order)]
    grid[0] = list(range(order))
    for row in range(1, order):
        grid[row][0] = row

    row_masks = [0] * order
    col_masks = [0] * order
    row_masks[0] = full_mask
    col_masks[0] = full_mask
    for index in range(1, order):
        bit = 1 << index
        row_masks[index] = bit
        col_masks[index] = bit

    unfilled = {
        (row, col)
        for row in range(1, order)
        for col in range(1, order)
    }
    nodes = 0

    def complete() -> bool:
        nonlocal nodes
        if not unfilled:
            return True
        nodes += 1
        if nodes > max_nodes:
            raise RuntimeError(
                f"random Latin completion exceeded max_nodes={max_nodes}"
            )

        best_count = order + 1
        best_cells: list[tuple[int, int, int]] = []
        for row, col in sorted(unfilled):
            candidates = full_mask & ~(row_masks[row] | col_masks[col])
            count = candidates.bit_count()
            if count == 0:
                return False
            if count < best_count:
                best_count = count
                best_cells = [(row, col, candidates)]
            elif count == best_count:
                best_cells.append((row, col, candidates))

        row, col, candidate_mask = rng.choice(best_cells)
        values: list[int] = []
        while candidate_mask:
            bit = candidate_mask & -candidate_mask
            candidate_mask ^= bit
            values.append(bit.bit_length() - 1)
        rng.shuffle(values)

        unfilled.remove((row, col))
        for value in values:
            bit = 1 << value
            grid[row][col] = value
            row_masks[row] |= bit
            col_masks[col] |= bit
            if complete():
                return True
            row_masks[row] ^= bit
            col_masks[col] ^= bit
            grid[row][col] = -1
        unfilled.add((row, col))
        return False

    if not complete():
        raise RuntimeError("no Latin completion found")

    square = tuple(tuple(row) for row in grid)
    validation = validate_latin(square)
    if not validation.is_latin:
        raise AssertionError(
            "random completion produced a non-Latin square: "
            + "; ".join(validation.errors)
        )
    return square
