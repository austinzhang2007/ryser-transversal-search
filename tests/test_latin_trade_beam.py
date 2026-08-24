import json
from dataclasses import asdict
from pathlib import Path

import pytest

from latin_trade_beam import main, run_trade_beam
from latin_isotopy import find_paratopism
from latin_trade_search import apply_trade
from latin_verifier import normalize_reduced, read_square, validate_latin
from transversal_counter import count_transversals


DATA = Path(__file__).parent / "data"

ORDER7_WITH_IMPROVING_TRADE = (
    (0, 1, 2, 3, 4, 5, 6),
    (1, 4, 6, 5, 3, 2, 0),
    (2, 5, 3, 1, 6, 0, 4),
    (3, 6, 4, 0, 2, 1, 5),
    (4, 0, 1, 6, 5, 3, 2),
    (5, 2, 0, 4, 1, 6, 3),
    (6, 3, 5, 2, 0, 4, 1),
)


def test_trade_beam_rejects_invalid_parameters_and_non_latin_input() -> None:
    square = read_square(DATA / "order9_min68.txt")
    with pytest.raises(ValueError, match="depth"):
        run_trade_beam(square, depth=-1, beam_width=1)
    with pytest.raises(ValueError, match="beam_width"):
        run_trade_beam(square, depth=1, beam_width=0)
    with pytest.raises(ValueError, match="workers"):
        run_trade_beam(square, depth=1, beam_width=1, workers=True)
    with pytest.raises(ValueError, match="not Latin"):
        run_trade_beam(((0, 1), (0, 1)), depth=1, beam_width=1)


def test_trade_beam_is_deterministic_exact_and_globally_cached() -> None:
    square = read_square(DATA / "order9_min68.txt")
    left = run_trade_beam(square, depth=1, beam_width=4)
    right = run_trade_beam(square, depth=1, beam_width=4)

    assert left.starting_count == 68
    assert left.completed_depth == 1
    assert left.termination_reason == "depth_limit"
    assert left.layers == right.layers
    assert left.best_square == right.best_square
    assert left.best_path == right.best_path
    assert left.exact_evaluations == left.visited_states - 1
    assert left.exact_evaluations == sum(
        layer.fresh_states for layer in left.layers
    )
    frontier_keys = [
        (entry.transversal_count, entry.sha256)
        for entry in left.layers[0].frontier
    ]
    assert frontier_keys == sorted(frontier_keys)
    assert len(frontier_keys) == 4
    assert validate_latin(left.best_square).is_latin
    assert left.best_count == count_transversals(left.best_square)


def test_zero_depth_returns_only_the_exact_start_state() -> None:
    square = read_square(DATA / "order9_min68.txt")
    result = run_trade_beam(square, depth=0, beam_width=3)
    assert result.completed_depth == 0
    assert result.layers == ()
    assert result.starting_count == result.best_count == 68
    assert result.best_path == ()
    assert result.exact_evaluations == 0
    assert result.visited_states == 1


def test_best_path_replays_to_the_exact_best_square() -> None:
    result = run_trade_beam(
        ORDER7_WITH_IMPROVING_TRADE,
        depth=1,
        beam_width=4,
    )
    assert result.starting_count == 45
    assert result.best_count == 18
    assert result.best_depth == 1
    assert len(result.best_path) == 1
    assert normalize_reduced(
        apply_trade(ORDER7_WITH_IMPROVING_TRADE, result.best_path[0])
    ) == result.best_square


def test_worker_count_does_not_change_mathematical_result() -> None:
    square = read_square(DATA / "order9_min68.txt")
    serial = run_trade_beam(square, depth=1, beam_width=4, workers=1)
    parallel = run_trade_beam(square, depth=1, beam_width=4, workers=2)
    serial_payload = asdict(serial)
    parallel_payload = asdict(parallel)
    serial_payload.pop("elapsed_seconds")
    parallel_payload.pop("elapsed_seconds")
    assert serial_payload == parallel_payload


def test_exact_paratopy_quotient_keeps_distinct_frontier_classes() -> None:
    result = run_trade_beam(
        ORDER7_WITH_IMPROVING_TRADE,
        depth=1,
        beam_width=8,
        deduplicate_paratopies=True,
    )
    start = normalize_reduced(ORDER7_WITH_IMPROVING_TRADE)
    frontier = result.layers[0].frontier
    assert result.deduplicate_paratopies is True
    assert all(
        find_paratopism(start, entry.square) is None for entry in frontier
    )
    assert all(
        find_paratopism(frontier[left].square, frontier[right].square) is None
        for left in range(len(frontier))
        for right in range(left)
    )
    assert result.layers[0].paratopy_rejections >= 0


def test_cli_writes_exclusive_audited_outputs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = DATA / "order9_min68.txt"
    report = tmp_path / "beam.json"
    best = tmp_path / "best.txt"
    arguments = [
        str(source),
        "--depth",
        "1",
        "--beam-width",
        "3",
        "--workers",
        "1",
        "--deduplicate-paratopies",
        "--output",
        str(report),
        "--best-square",
        str(best),
    ]

    assert main(arguments) == 0
    summary = json.loads(capsys.readouterr().out)
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert summary["best_count"] == payload["best_count"]
    assert payload["schema"] == "ryser-latin-trade-beam-v1"
    assert payload["parameters"] == {
        "beam_width": 3,
        "deduplicate_paratopies": True,
        "depth": 1,
        "workers": 1,
    }
    assert payload["provenance"]["inputs"]
    assert read_square(best) == tuple(
        tuple(row) for row in payload["best_square"]
    )

    assert main(arguments) == 2
    assert "target already exists" in capsys.readouterr().err
