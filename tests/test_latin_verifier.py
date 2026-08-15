from pathlib import Path

import pytest

from latin_verifier import (
    SquareFormatError,
    format_square,
    normalize_reduced,
    parse_square,
    read_square,
    validate_latin,
)


DATA = Path(__file__).parent / "data"


def cyclic_square(n: int) -> tuple[tuple[int, ...], ...]:
    return tuple(tuple((row + col) % n for col in range(n)) for row in range(n))


def test_parse_and_format_round_trip_ignores_comments_and_blank_lines() -> None:
    text = """
    # a cyclic square
    0 1 2

    1 2 0
    2 0 1
    """
    square = parse_square(text)
    assert square == cyclic_square(3)
    assert parse_square(format_square(square)) == square


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "no matrix rows"),
        ("0 1\n1", "ragged"),
        ("0 1 2\n1 2 0", "square"),
        ("0 x\n1 0", "integer"),
        ("0 2\n1 0", "outside"),
    ],
)
def test_parse_rejects_malformed_square(text: str, message: str) -> None:
    with pytest.raises(SquareFormatError, match=message):
        parse_square(text)


def test_validation_reports_duplicate_column() -> None:
    invalid = ((0, 1, 2), (1, 2, 0), (1, 0, 2))
    result = validate_latin(invalid)
    assert not result.is_latin
    assert any("column 0" in error for error in result.errors)


@pytest.mark.parametrize("bad_value", [0.0, True, "0", None])
def test_validation_rejects_non_integer_symbol_types(bad_value: object) -> None:
    square = ((bad_value, 1), (1, 0))
    result = validate_latin(square)
    assert not result.is_latin
    assert any("must be an integer" in error for error in result.errors)


def test_literature_fixtures_are_latin() -> None:
    for filename in ("order9_min68.txt", "order11_wanless_778.txt"):
        result = validate_latin(read_square(DATA / filename))
        assert result.is_latin, result.errors


def test_normalization_is_reduced_and_preserves_values() -> None:
    square = (
        (2, 0, 1),
        (1, 2, 0),
        (0, 1, 2),
    )
    normalized = normalize_reduced(square)
    assert normalized[0] == (0, 1, 2)
    assert tuple(row[0] for row in normalized) == (0, 1, 2)
    assert validate_latin(normalized).is_latin


def test_normalization_rejects_non_latin_input() -> None:
    with pytest.raises(ValueError, match="not Latin"):
        normalize_reduced(((0, 1), (0, 1)))
