from itertools import permutations

from latin_generators import cyclic_square
from latin_isotopy import (
    apply_coordinate_permutation,
    find_isotopism,
    find_paratopism,
    iter_isotopisms,
    iter_paratopisms,
    transport_square,
    verify_isotopism,
    verify_paratopism,
)


def _relabel(square, row_permutation, column_permutation, symbol_permutation):
    order = len(square)
    result = [[-1] * order for _ in range(order)]
    for row in range(order):
        for column in range(order):
            result[row_permutation[row]][column_permutation[column]] = (
                symbol_permutation[square[row][column]]
            )
    return tuple(tuple(row) for row in result)


def test_find_isotopism_returns_a_replayable_exact_witness() -> None:
    source = cyclic_square(5)
    target = _relabel(
        source,
        (3, 0, 4, 1, 2),
        (2, 4, 1, 0, 3),
        (4, 1, 3, 2, 0),
    )

    witness = find_isotopism(source, target)

    assert witness is not None
    assert verify_isotopism(source, target, witness)
    assert witness == next(iter_isotopisms(source, target))


def test_cyclic_four_and_klein_four_are_not_isotopic() -> None:
    cyclic = cyclic_square(4)
    klein = tuple(
        tuple(row ^ column for column in range(4)) for row in range(4)
    )

    assert find_isotopism(cyclic, klein) is None
    assert tuple(iter_isotopisms(cyclic, klein)) == ()


def test_coordinate_permutations_are_latin_and_reversible() -> None:
    square = cyclic_square(5)
    for coordinate_order in permutations((0, 1, 2)):
        conjugate = apply_coordinate_permutation(square, coordinate_order)
        assert find_paratopism(square, conjugate) is not None


def test_order11_hamming_shell_pair_has_a_verified_nontrivial_paratopism() -> None:
    first = (
        (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10),
        (1, 0, 7, 10, 2, 6, 5, 3, 9, 8, 4),
        (2, 7, 0, 9, 1, 4, 10, 8, 6, 3, 5),
        (3, 10, 8, 1, 6, 2, 4, 9, 7, 5, 0),
        (4, 3, 6, 5, 7, 8, 9, 0, 2, 10, 1),
        (5, 6, 4, 2, 8, 3, 7, 10, 1, 0, 9),
        (6, 5, 10, 4, 9, 7, 3, 2, 0, 1, 8),
        (7, 4, 9, 8, 0, 10, 2, 1, 5, 6, 3),
        (8, 9, 5, 7, 3, 0, 1, 6, 10, 4, 2),
        (9, 8, 3, 6, 10, 1, 0, 5, 4, 2, 7),
        (10, 2, 1, 0, 5, 9, 8, 4, 3, 7, 6),
    )
    second = (
        (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10),
        (1, 0, 7, 10, 3, 6, 5, 4, 9, 8, 2),
        (2, 7, 0, 9, 5, 4, 10, 8, 6, 3, 1),
        (3, 10, 8, 1, 6, 2, 4, 9, 7, 5, 0),
        (4, 2, 1, 5, 7, 9, 8, 0, 3, 10, 6),
        (5, 6, 4, 2, 9, 3, 7, 10, 1, 0, 8),
        (6, 5, 10, 4, 8, 7, 3, 2, 0, 1, 9),
        (7, 3, 9, 8, 0, 10, 2, 1, 5, 6, 4),
        (8, 9, 5, 7, 2, 0, 1, 6, 10, 4, 3),
        (9, 8, 3, 6, 10, 1, 0, 5, 4, 2, 7),
        (10, 4, 6, 0, 1, 8, 9, 3, 2, 7, 5),
    )

    assert find_isotopism(first, second) is None
    witness = find_paratopism(first, second)

    assert witness is not None
    assert witness.coordinate_order == (1, 2, 0)
    assert verify_paratopism(first, second, witness)
    assert witness in tuple(iter_paratopisms(first, second))
    assert transport_square(first, witness) == second
