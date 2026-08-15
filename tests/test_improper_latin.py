import inspect
import random
from dataclasses import replace

import pytest

import improper_latin
from improper_latin import (
    CubeMove,
    ImproperLatinState,
    apply_cube_move,
    choose_cube_move,
    cube_step,
    state_from_square,
    state_to_square,
    validate_improper_state,
)
from latin_generators import cyclic_square
from latin_verifier import require_latin


def _offset(order: int, i: int, j: int, k: int) -> int:
    return (i * order + j) * order + k


def _raw_cube_update(
    state: ImproperLatinState,
    move: CubeMove,
) -> ImproperLatinState:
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
    return ImproperLatinState(state.order, tuple(entries))


def _assert_move_round_trip(
    state: ImproperLatinState,
    move: CubeMove,
) -> ImproperLatinState:
    result = apply_cube_move(state, move)
    recovered = apply_cube_move(result, move.inverse())
    assert recovered.entries == state.entries
    assert recovered == state
    return result


@pytest.mark.parametrize("order", [1, 3, 4, 5])
def test_cyclic_square_state_round_trip(order: int) -> None:
    square = cyclic_square(order)
    state = state_from_square(square)

    validate_improper_state(state)
    assert state.order == order
    assert state.is_proper
    assert state.defect is None
    assert state.entries.count(1) == order**2
    assert state_to_square(state) == square


@pytest.mark.parametrize(
    "state",
    [
        ImproperLatinState(True, (1,)),
        ImproperLatinState(0, ()),
        ImproperLatinState(1.0, (1,)),
        ImproperLatinState(1, [1]),  # type: ignore[arg-type]
        ImproperLatinState(2, (0,) * 7),
        ImproperLatinState(1, (True,)),
        ImproperLatinState(1, (1.0,)),
        ImproperLatinState(1, (2,)),
        ImproperLatinState(1, (0,)),
    ],
)
def test_rejects_malformed_order_entries_length_type_value_and_line_sum(
    state: ImproperLatinState,
) -> None:
    with pytest.raises((TypeError, ValueError)):
        validate_improper_state(state)


@pytest.mark.parametrize("property_name", ["is_proper", "defect"])
@pytest.mark.parametrize(
    "state",
    [
        ImproperLatinState(1, (2,)),
        ImproperLatinState(0, (-1,)),
        ImproperLatinState(2, (-1,) + (0,) * 8),
        ImproperLatinState(1, [1]),  # type: ignore[arg-type]
    ],
)
def test_properties_strictly_validate_directly_constructed_malformed_states(
    state: ImproperLatinState,
    property_name: str,
) -> None:
    with pytest.raises((TypeError, ValueError)):
        getattr(state, property_name)


def test_rejects_state_with_two_negative_entries() -> None:
    state = state_from_square(cyclic_square(4))
    first = CubeMove(0, 0, 1, 1, 1, 0)
    second = CubeMove(0, 0, 2, 2, 2, 0)
    malformed = _raw_cube_update(_raw_cube_update(state, first), second)

    assert malformed.entries.count(-1) == 2
    with pytest.raises(ValueError, match="negative"):
        validate_improper_state(malformed)


def test_state_from_square_requires_a_latin_square() -> None:
    with pytest.raises(ValueError, match="not Latin"):
        state_from_square(((0, 1), (0, 1)))


def test_cyclic_order3_target_has_one_opposite_corner_defect() -> None:
    state = state_from_square(cyclic_square(3))
    move = CubeMove(0, 0, 1, 1, 1, 0)

    result = _assert_move_round_trip(state, move)

    validate_improper_state(result)
    assert not result.is_proper
    assert result.defect == (1, 1, 0)
    assert result.entries.count(-1) == 1
    assert result.entries.count(1) == 10
    with pytest.raises(ValueError, match="improper"):
        state_to_square(result)


def test_cyclic_order4_intercalate_produces_expected_proper_square() -> None:
    state = state_from_square(cyclic_square(4))
    move = CubeMove(0, 0, 2, 2, 2, 0)
    expected = (
        (2, 1, 0, 3),
        (1, 2, 3, 0),
        (0, 3, 2, 1),
        (3, 0, 1, 2),
    )

    result = _assert_move_round_trip(state, move)

    assert result.is_proper
    assert result.defect is None
    assert state_to_square(result) == expected
    assert require_latin(expected) == expected


def test_choose_proper_move_uses_lexicographic_zero_base_and_line_entries() -> None:
    class RecordingRandom(random.Random):
        def __init__(self) -> None:
            super().__init__(0)
            self.populations: list[tuple[int, ...] | tuple[tuple[int, ...], ...]] = []

        def choice(self, seq):  # type: ignore[no-untyped-def]
            self.populations.append(tuple(seq))
            return seq[0]

    state = state_from_square(cyclic_square(3))
    rng = RecordingRandom()

    move = choose_cube_move(state, rng)

    expected_zeros = tuple(
        (i, j, k)
        for i in range(3)
        for j in range(3)
        for k in range(3)
        if k != (i + j) % 3
    )
    assert rng.populations == [
        expected_zeros,
        (1,),
        (1,),
        (0,),
    ]
    assert move == CubeMove(0, 0, 1, 1, 1, 0)
    _assert_move_round_trip(state, move)


def test_choose_improper_move_uses_defect_and_sorted_independent_choices() -> None:
    class RecordingRandom(random.Random):
        def __init__(self) -> None:
            super().__init__(0)
            self.populations: list[tuple[int, ...]] = []

        def choice(self, seq):  # type: ignore[no-untyped-def]
            self.populations.append(tuple(seq))
            return seq[-1]

    proper = state_from_square(cyclic_square(3))
    state = apply_cube_move(proper, CubeMove(0, 0, 1, 1, 1, 0))
    rng = RecordingRandom()

    move = choose_cube_move(state, rng)

    assert state.defect == (1, 1, 0)
    assert rng.populations == [(0, 2), (0, 2), (1, 2)]
    assert move == CubeMove(1, 1, 0, 2, 2, 2)
    _assert_move_round_trip(state, move)


def test_fixed_seed_produces_identical_state_sequence() -> None:
    def sequence(seed: int) -> tuple[tuple[int, ...], ...]:
        rng = random.Random(seed)
        state = state_from_square(cyclic_square(5))
        entries = [state.entries]
        for _ in range(250):
            state = cube_step(state, rng)
            entries.append(state.entries)
        return tuple(entries)

    assert sequence(20260731) == sequence(20260731)
    assert sequence(20260731) != sequence(20260730)


def test_ten_thousand_seeded_steps_remain_valid_and_reversible() -> None:
    for order in range(3, 7):
        rng = random.Random(20260731 + order)
        state = state_from_square(cyclic_square(order))
        for _ in range(2_500):
            rng_state = rng.getstate()
            move = choose_cube_move(state, rng)
            next_state = _assert_move_round_trip(state, move)
            step_rng = random.Random()
            step_rng.setstate(rng_state)
            assert cube_step(state, step_rng) == next_state
            validate_improper_state(next_state)
            if next_state.is_proper:
                require_latin(state_to_square(next_state))
            state = next_state


@pytest.mark.parametrize("field", CubeMove.__dataclass_fields__)
@pytest.mark.parametrize("bad_value", [True, 1.0])
def test_rejects_non_exact_integer_move_coordinates(
    field: str,
    bad_value: object,
) -> None:
    state = state_from_square(cyclic_square(3))
    move = replace(CubeMove(0, 0, 1, 1, 1, 0), **{field: bad_value})
    with pytest.raises(TypeError, match="integer"):
        apply_cube_move(state, move)


@pytest.mark.parametrize("field", CubeMove.__dataclass_fields__)
@pytest.mark.parametrize("bad_value", [-1, 3])
def test_rejects_out_of_range_move_coordinates(
    field: str,
    bad_value: int,
) -> None:
    state = state_from_square(cyclic_square(3))
    move = replace(CubeMove(0, 0, 1, 1, 1, 0), **{field: bad_value})
    with pytest.raises(ValueError, match="range"):
        apply_cube_move(state, move)


@pytest.mark.parametrize(
    "move",
    [
        CubeMove(0, 0, 1, 0, 1, 0),
        CubeMove(0, 0, 1, 1, 0, 0),
        CubeMove(0, 0, 1, 1, 1, 1),
    ],
)
def test_rejects_equal_primed_unprimed_coordinate_pairs(move: CubeMove) -> None:
    state = state_from_square(cyclic_square(3))
    with pytest.raises(ValueError, match="differ"):
        apply_cube_move(state, move)


def test_rejects_non_move_and_wrong_rng() -> None:
    state = state_from_square(cyclic_square(3))
    with pytest.raises(TypeError, match="CubeMove"):
        apply_cube_move(state, (0, 0, 1, 1, 1, 0))  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="random.Random"):
        choose_cube_move(state, object())  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="random.Random"):
        cube_step(state, object())  # type: ignore[arg-type]


def test_order_one_has_no_cube_move() -> None:
    state = state_from_square(((0,),))
    with pytest.raises(ValueError, match="order 1.*no.*move"):
        choose_cube_move(state, random.Random(0))
    with pytest.raises(ValueError, match="order 1.*no.*move"):
        cube_step(state, random.Random(0))


def test_implementation_has_no_transversal_dependency() -> None:
    source = inspect.getsource(improper_latin)
    assert "transversal_counter" not in source
    assert "transversal_search" not in source
