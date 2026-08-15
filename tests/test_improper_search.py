from __future__ import annotations

from collections import deque
from dataclasses import asdict
import hashlib
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys

import pytest

import improper_search
from improper_search import (
    ProperReturnProposal,
    _tabu_decision,
    main,
    propose_proper_return,
    run_improper_search,
)
from latin_generators import cyclic_square, square_sha256
from latin_verifier import format_square, normalize_reduced, require_latin
from transversal_counter import count_transversals


Square = tuple[tuple[int, ...], ...]

KLEIN_FOUR: Square = (
    (0, 1, 2, 3),
    (1, 0, 3, 2),
    (2, 3, 0, 1),
    (3, 2, 1, 0),
)
OTHER_FOUR: Square = (
    (0, 1, 2, 3),
    (1, 0, 3, 2),
    (2, 3, 1, 0),
    (3, 2, 0, 1),
)


def _run(
    square: Square = cyclic_square(3),
    **overrides: object,
):
    arguments: dict[str, object] = {
        "seed": 17,
        "proposals": 3,
        "max_excursion": 20,
        "initial_temperature": 2.0,
        "cooling": 0.9,
        "tabu_tenure": 4,
    }
    arguments.update(overrides)
    return run_improper_search(square, **arguments)


def _proposal_sequence(
    monkeypatch: pytest.MonkeyPatch,
    proposals: list[ProperReturnProposal],
) -> None:
    pending = deque(proposals)

    def fake_proposal(
        square: Square,
        rng: random.Random,
        *,
        max_excursion: int,
    ) -> ProperReturnProposal:
        del square, rng, max_excursion
        return pending.popleft()

    monkeypatch.setattr(improper_search, "propose_proper_return", fake_proposal)


@pytest.mark.parametrize("order", [3, 4, 5, 6])
def test_proper_return_is_fixed_seed_deterministic_reduced_and_bounded(
    order: int,
) -> None:
    square = cyclic_square(order)

    left = propose_proper_return(square, random.Random(20260731), max_excursion=80)
    right = propose_proper_return(square, random.Random(20260731), max_excursion=80)

    assert left == right
    assert 1 <= left.cube_steps <= 80
    if left.status == "PROPER_RETURN":
        assert left.square is not None
        assert require_latin(left.square) == left.square
        assert normalize_reduced(left.square) == left.square
    else:
        assert left.status == "EXCURSION_LIMIT"
        assert left.square is None
        assert left.cube_steps == 80


def test_proposal_takes_a_step_and_does_not_mutate_nested_list_input() -> None:
    square = [list(row) for row in cyclic_square(5)]
    before = [row[:] for row in square]

    result = propose_proper_return(square, random.Random(9), max_excursion=30)

    assert result.cube_steps >= 1
    assert square == before


def test_never_proper_steps_use_the_complete_excursion_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    improper = improper_search.apply_cube_move(
        improper_search.state_from_square(cyclic_square(3)),
        improper_search.CubeMove(0, 0, 1, 1, 1, 0),
    )
    calls = 0

    def never_proper(state: object, rng: random.Random):
        nonlocal calls
        del state, rng
        calls += 1
        return improper

    monkeypatch.setattr(improper_search, "cube_step", never_proper)

    result = propose_proper_return(
        cyclic_square(3), random.Random(4), max_excursion=7
    )

    assert result == ProperReturnProposal("EXCURSION_LIMIT", None, 7)
    assert calls == 7


@pytest.mark.parametrize("bad_rng", [None, 1, random])
def test_proposal_requires_an_actual_random_instance(bad_rng: object) -> None:
    with pytest.raises(TypeError, match="random.Random"):
        propose_proper_return(
            cyclic_square(3), bad_rng, max_excursion=2  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("bad_max", [True, 1.0, 0, -1])
def test_proposal_strictly_validates_excursion_bound(bad_max: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        propose_proper_return(
            cyclic_square(3),
            random.Random(1),
            max_excursion=bad_max,  # type: ignore[arg-type]
        )


def test_real_history_exact_labels_match_fresh_independent_dp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_proposal = propose_proper_return
    proposed_squares: dict[str, Square] = {}

    def recording_proposal(
        square: Square,
        rng: random.Random,
        *,
        max_excursion: int,
    ) -> ProperReturnProposal:
        proposal = real_proposal(square, rng, max_excursion=max_excursion)
        if proposal.square is not None:
            proposed_squares[square_sha256(proposal.square)] = proposal.square
        return proposal

    monkeypatch.setattr(
        improper_search, "propose_proper_return", recording_proposal
    )
    result = _run(
        cyclic_square(5),
        seed=31,
        proposals=12,
        max_excursion=40,
        initial_temperature=3.0,
        cooling=0.95,
        tabu_tenure=5,
    )

    assert result.completed_proposals == len(result.history)
    for entry in result.history:
        expected_keys = {
            "proposal_index",
            "proposal_status",
            "cube_steps",
            "candidate_sha256",
            "candidate_count",
            "duplicate",
            "tabu",
            "aspiration",
            "accepted",
            "current_count",
            "best_count",
            "temperature",
            "stop_reason",
        }
        assert set(entry) == expected_keys
        if entry["proposal_status"] == "PROPER_RETURN":
            digest = entry["candidate_sha256"]
            candidate = proposed_squares[digest]
            assert entry["candidate_count"] == count_transversals(candidate)
        else:
            assert entry["candidate_sha256"] is None
            assert entry["candidate_count"] is None


def test_duplicate_proposals_share_one_exact_evaluation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate = normalize_reduced(KLEIN_FOUR)
    proposal = ProperReturnProposal("PROPER_RETURN", candidate, 2)
    _proposal_sequence(monkeypatch, [proposal, proposal])
    calls: list[str] = []

    def recording_counter(square: Square) -> int:
        calls.append(square_sha256(square))
        return 5

    monkeypatch.setattr(improper_search, "count_transversals", recording_counter)

    result = _run(
        cyclic_square(4),
        proposals=2,
        initial_temperature=1.0,
        cooling=1.0,
        tabu_tenure=0,
    )

    assert calls == [
        square_sha256(normalize_reduced(cyclic_square(4))),
        square_sha256(candidate),
    ]
    assert result.unique_exact_evaluations == 1
    assert result.duplicate_proposals == 1
    assert result.history[0]["duplicate"] is False
    assert result.history[1]["duplicate"] is True


def test_start_digest_is_prepopulated_duplicate_and_tabu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = cyclic_square(3)
    _proposal_sequence(
        monkeypatch,
        [ProperReturnProposal("PROPER_RETURN", start, 1)],
    )
    calls = 0
    real_counter = count_transversals

    def recording_counter(square: Square) -> int:
        nonlocal calls
        calls += 1
        return real_counter(square)

    monkeypatch.setattr(improper_search, "count_transversals", recording_counter)

    result = _run(start, proposals=1, tabu_tenure=4)

    assert calls == 1
    assert result.unique_exact_evaluations == 0
    assert result.duplicate_proposals == 1
    assert result.history[0]["duplicate"] is True
    assert result.history[0]["tabu"] is True
    assert result.history[0]["aspiration"] is False
    assert result.history[0]["accepted"] is False


def test_rejected_candidate_updates_best_but_preserves_current(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = cyclic_square(4)
    candidate = normalize_reduced(KLEIN_FOUR)
    _proposal_sequence(
        monkeypatch,
        [ProperReturnProposal("PROPER_RETURN", candidate, 3)],
    )
    counts = {
        square_sha256(normalize_reduced(start)): 5,
        square_sha256(candidate): 8,
    }
    monkeypatch.setattr(
        improper_search,
        "count_transversals",
        lambda square: counts[square_sha256(square)],
    )

    result = _run(
        start,
        proposals=1,
        initial_temperature=1e-300,
        cooling=1.0,
        tabu_tenure=0,
    )

    assert result.history[0]["accepted"] is False
    assert result.history[0]["current_count"] == 5
    assert result.final_count == 5
    assert result.final_square == normalize_reduced(start)
    assert result.best_count == 5


def test_best_updates_independently_before_a_forced_tabu_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = cyclic_square(4)
    candidate = normalize_reduced(KLEIN_FOUR)
    _proposal_sequence(
        monkeypatch,
        [ProperReturnProposal("PROPER_RETURN", candidate, 1)],
    )
    counts = {
        square_sha256(normalize_reduced(start)): 9,
        square_sha256(candidate): 4,
    }
    monkeypatch.setattr(
        improper_search,
        "count_transversals",
        lambda square: counts[square_sha256(square)],
    )
    monkeypatch.setattr(
        improper_search,
        "_tabu_decision",
        lambda is_tabu, candidate_count, best_count: (True, False),
    )

    result = _run(start, proposals=1, tabu_tenure=3)

    assert result.history[0]["tabu"] is True
    assert result.history[0]["accepted"] is False
    assert result.final_square == normalize_reduced(start)
    assert result.final_count == 9
    assert result.best_square == candidate
    assert result.best_count == 4
    assert result.improving_proposals == 1


def test_tabu_aspiration_requires_a_strict_global_improvement() -> None:
    assert _tabu_decision(False, 10, 3) == (False, False)
    assert _tabu_decision(True, 3, 3) == (True, False)
    assert _tabu_decision(True, 2, 3) == (True, True)


def test_zero_candidate_has_precedence_and_exact_termination_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = cyclic_square(4)
    candidate = normalize_reduced(KLEIN_FOUR)
    _proposal_sequence(
        monkeypatch,
        [ProperReturnProposal("PROPER_RETURN", candidate, 4)],
    )
    counts = {
        square_sha256(normalize_reduced(start)): 7,
        square_sha256(candidate): 0,
    }
    monkeypatch.setattr(
        improper_search,
        "count_transversals",
        lambda square: counts[square_sha256(square)],
    )

    result = _run(start, proposals=5, tabu_tenure=0)

    assert result.termination_reason == "ZERO_FOUND"
    assert result.completed_proposals == 1
    assert result.best_count == result.final_count == 0
    assert result.best_square == result.final_square == candidate
    assert result.accepted_proposals == 1
    assert result.improving_proposals == 1
    assert result.history[0]["stop_reason"] == "ZERO_FOUND"
    assert result.improvements == (
        {
            "proposal_index": 0,
            "candidate_sha256": square_sha256(candidate),
            "candidate_count": 0,
            "cube_steps": 4,
            "square": candidate,
        },
    )


def test_zero_start_precedes_a_zero_proposal_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(improper_search, "count_transversals", lambda square: 0)

    result = _run(cyclic_square(3), proposals=0)

    assert result.termination_reason == "ZERO_FOUND"
    assert result.completed_proposals == 0
    assert result.starting_count == result.best_count == result.final_count == 0
    assert result.history == ()
    assert result.improvements == ()


def test_no_proposals_returns_the_normalized_start() -> None:
    start = [list(row) for row in cyclic_square(3)]

    result = _run(start, proposals=0)

    expected = normalize_reduced(start)
    assert result.requested_proposals == 0
    assert result.completed_proposals == 0
    assert result.termination_reason == "PROPOSAL_LIMIT"
    assert result.starting_count == result.best_count == result.final_count
    assert result.best_square == result.final_square == expected
    assert result.history == ()
    assert result.improvements == ()
    assert result.unique_exact_evaluations == 0


def test_all_excursion_limits_are_completed_without_state_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        improper_search,
        "propose_proper_return",
        lambda square, rng, *, max_excursion: ProperReturnProposal(
            "EXCURSION_LIMIT", None, max_excursion
        ),
    )

    result = _run(cyclic_square(3), proposals=4, max_excursion=7)

    assert result.completed_proposals == 4
    assert result.excursion_limit_proposals == 4
    assert result.unique_exact_evaluations == 0
    assert result.duplicate_proposals == 0
    assert result.accepted_proposals == 0
    assert result.final_square == normalize_reduced(cyclic_square(3))
    assert all(
        entry
        == {
            "proposal_index": index,
            "proposal_status": "EXCURSION_LIMIT",
            "cube_steps": 7,
            "candidate_sha256": None,
            "candidate_count": None,
            "duplicate": False,
            "tabu": False,
            "aspiration": False,
            "accepted": False,
            "current_count": result.starting_count,
            "best_count": result.starting_count,
            "temperature": pytest.approx(2.0 * 0.9**index),
            "stop_reason": None,
        }
        for index, entry in enumerate(result.history)
    )


@pytest.mark.parametrize(
    "proposal",
    [
        ProperReturnProposal("PROPER_RETURN", cyclic_square(3), True),
        ProperReturnProposal("PROPER_RETURN", cyclic_square(3), 0),
        ProperReturnProposal("PROPER_RETURN", cyclic_square(3), 8),
        ProperReturnProposal("PROPER_RETURN", None, 1),
        ProperReturnProposal("EXCURSION_LIMIT", cyclic_square(3), 7),
        ProperReturnProposal("EXCURSION_LIMIT", None, 6),
        ProperReturnProposal("UNKNOWN", None, 7),  # type: ignore[arg-type]
        object(),
    ],
)
def test_search_rejects_forged_proposal_payloads_before_history_or_dp(
    proposal: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        improper_search,
        "propose_proper_return",
        lambda *args, **kwargs: proposal,
    )
    real_counter = count_transversals
    calls = 0

    def start_only_counter(square: Square) -> int:
        nonlocal calls
        calls += 1
        if calls > 1:
            pytest.fail("invalid proposal reached candidate exact DP")
        return real_counter(square)

    monkeypatch.setattr(
        improper_search, "count_transversals", start_only_counter
    )

    with pytest.raises((TypeError, ValueError), match="proposal"):
        _run(cyclic_square(3), proposals=1, max_excursion=7)

    assert calls == 1


@pytest.mark.parametrize(
    ("name", "bad_value"),
    [
        ("seed", True),
        ("seed", 1.0),
        ("proposals", True),
        ("proposals", 1.0),
        ("proposals", -1),
        ("max_excursion", True),
        ("max_excursion", 1.0),
        ("max_excursion", 0),
        ("initial_temperature", True),
        ("initial_temperature", 0.0),
        ("initial_temperature", math.inf),
        ("initial_temperature", math.nan),
        ("cooling", True),
        ("cooling", 0.0),
        ("cooling", 1.1),
        ("cooling", math.nan),
        ("tabu_tenure", True),
        ("tabu_tenure", 1.0),
        ("tabu_tenure", -1),
    ],
)
def test_search_strictly_validates_configuration(
    name: str, bad_value: object
) -> None:
    with pytest.raises((TypeError, ValueError)):
        _run(**{name: bad_value})


@pytest.mark.parametrize(
    ("argument_name", "bad_value"),
    [
        ("provenance_command", "python improper_search.py"),
        ("provenance_command", b"python improper_search.py"),
        ("provenance_command", [1]),
        ("provenance_command", [True]),
        ("provenance_command", [Path("improper_search.py")]),
        ("provenance_input_files", "input.txt"),
        ("provenance_input_files", b"input.txt"),
        ("provenance_input_files", [1]),
        ("provenance_input_files", [True]),
        ("provenance_input_files", [object()]),
    ],
)
def test_provenance_containers_and_items_are_validated_before_dp(
    argument_name: str,
    bad_value: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        improper_search,
        "count_transversals",
        lambda square: pytest.fail("DP ran before provenance validation"),
    )

    with pytest.raises(TypeError, match="provenance"):
        _run(proposals=0, **{argument_name: bad_value})


def test_python_api_freezes_source_and_input_hashes_before_proposals(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_path = tmp_path / "source.py"
    input_path = tmp_path / "input.txt"
    source_before = b"SOURCE BEFORE\n"
    input_before = b"INPUT BEFORE\n"
    source_path.write_bytes(source_before)
    input_path.write_bytes(input_before)
    monkeypatch.setattr(improper_search, "_source_files", lambda: (source_path,))

    def mutate_provenance_files(
        square: Square,
        rng: random.Random,
        *,
        max_excursion: int,
    ) -> ProperReturnProposal:
        del square, rng
        source_path.write_bytes(b"SOURCE AFTER\n")
        input_path.write_bytes(b"INPUT AFTER\n")
        return ProperReturnProposal("EXCURSION_LIMIT", None, max_excursion)

    monkeypatch.setattr(
        improper_search, "propose_proper_return", mutate_provenance_files
    )

    result = _run(
        cyclic_square(3),
        proposals=1,
        max_excursion=4,
        provenance_input_files=[input_path],
    )

    assert result.provenance["sources"] == {
        str(source_path.resolve()): hashlib.sha256(source_before).hexdigest()
    }
    assert result.provenance["inputs"] == {
        str(input_path.resolve()): hashlib.sha256(input_before).hexdigest()
    }


def test_complete_order5_trajectory_is_stable_across_python_hash_seeds() -> None:
    script = """
import json
from latin_generators import cyclic_square
from improper_search import run_improper_search
result = run_improper_search(
    cyclic_square(5),
    seed=20260731,
    proposals=12,
    max_excursion=40,
    initial_temperature=2.5,
    cooling=0.93,
    tabu_tenure=5,
)
print(json.dumps({
    "history": result.history,
    "improvements": result.improvements,
    "best_count": result.best_count,
    "final_count": result.final_count,
    "best_square": result.best_square,
    "completed_proposals": result.completed_proposals,
}, sort_keys=True))
"""
    outputs = []
    for hash_seed in ("1", "987654"):
        environment = dict(os.environ)
        environment["PYTHONHASHSEED"] = hash_seed
        completed = subprocess.run(
            [sys.executable, "-c", script],
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        )
        outputs.append(completed.stdout)

    assert outputs[0] == outputs[1]


def _cli_args(
    input_path: Path, output: Path, best_square: Path
) -> list[str]:
    return [
        "--input",
        str(input_path),
        "--seed",
        "23",
        "--proposals",
        "2",
        "--max-excursion",
        "20",
        "--temperature",
        "2.0",
        "--cooling",
        "0.9",
        "--tabu-tenure",
        "4",
        "--output",
        str(output),
        "--best-square",
        str(best_square),
    ]


def _write_input(tmp_path: Path) -> Path:
    input_path = tmp_path / "input.txt"
    input_path.write_text(format_square(cyclic_square(3)), encoding="ascii")
    return input_path


@pytest.mark.parametrize("existing_name", ["output", "best"])
def test_cli_rejects_existing_targets_before_reading_or_work(
    existing_name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = tmp_path / "missing-input.txt"
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    target = output if existing_name == "output" else best
    target.write_bytes(b"KEEP\n")
    monkeypatch.setattr(
        improper_search,
        "run_improper_search",
        lambda *args, **kwargs: pytest.fail("search ran before preflight"),
    )

    status = main(_cli_args(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "already exists" in captured.err
    assert target.read_bytes() == b"KEEP\n"
    assert not (best if existing_name == "output" else output).exists()


def test_cli_rejects_output_aliases_before_reading_or_work(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = tmp_path / "missing-input.txt"
    shared = tmp_path / "shared.out"
    monkeypatch.setattr(
        improper_search,
        "run_improper_search",
        lambda *args, **kwargs: pytest.fail("search ran before preflight"),
    )

    status = main(_cli_args(input_path, shared, shared))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "different" in captured.err
    assert not shared.exists()


@pytest.mark.parametrize("alias_name", ["output", "best"])
def test_cli_rejects_input_output_alias_without_modifying_input(
    alias_name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_input(tmp_path)
    original = input_path.read_bytes()
    output = input_path if alias_name == "output" else tmp_path / "result.json"
    best = input_path if alias_name == "best" else tmp_path / "best.txt"
    monkeypatch.setattr(
        improper_search,
        "run_improper_search",
        lambda *args, **kwargs: pytest.fail("search ran before preflight"),
    )

    status = main(_cli_args(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "input" in captured.err.lower()
    assert input_path.read_bytes() == original
    assert not (best if alias_name == "output" else output).exists()


def test_cli_search_failure_leaves_no_partial_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("controlled failure")

    monkeypatch.setattr(improper_search, "run_improper_search", fail)

    status = main(_cli_args(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "controlled failure" in captured.err
    assert not output.exists()
    assert not best.exists()


def test_cli_second_artifact_failure_rolls_back_created_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    real_writer = improper_search.write_text_exclusive
    calls = 0

    def fail_second_write(
        path: str | Path,
        text: str,
        *,
        encoding: str,
    ) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("controlled best-square write failure")
        real_writer(path, text, encoding=encoding)

    monkeypatch.setattr(
        improper_search, "write_text_exclusive", fail_second_write
    )

    status = main(_cli_args(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "controlled best-square write failure" in captured.err
    assert not output.exists()
    assert not best.exists()


@pytest.mark.parametrize("failing_write", [1, 2])
def test_cli_real_partial_stage_write_leaves_no_final_or_staging_artifact(
    failing_write: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    real_writer = improper_search.write_text_exclusive
    calls = 0

    def partial_writer(
        path: str | Path,
        text: str,
        *,
        encoding: str,
    ) -> None:
        nonlocal calls
        calls += 1
        if calls != failing_write:
            real_writer(path, text, encoding=encoding)
            return
        with Path(path).open("x", encoding=encoding) as stream:
            stream.write("PARTIAL")
            stream.flush()
        raise OSError(f"controlled partial write {failing_write}")

    monkeypatch.setattr(improper_search, "write_text_exclusive", partial_writer)

    status = main(_cli_args(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert f"controlled partial write {failing_write}" in captured.err
    assert not output.exists()
    assert not best.exists()
    assert list(tmp_path.glob(".improper-search-*")) == []


def test_cli_foreign_replacement_is_not_deleted_when_second_publish_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    real_link = os.link
    links = 0

    def replace_then_fail(
        source: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        destination: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        *,
        src_dir_fd: int | None = None,
        dst_dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> None:
        nonlocal links
        links += 1
        if links == 2:
            output.unlink()
            output.write_bytes(b"FOREIGN\n")
            raise OSError("controlled second publish failure")
        real_link(
            source,
            destination,
            src_dir_fd=src_dir_fd,
            dst_dir_fd=dst_dir_fd,
            follow_symlinks=follow_symlinks,
        )

    monkeypatch.setattr(os, "link", replace_then_fail)

    status = main(_cli_args(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "controlled second publish failure" in captured.err
    assert output.read_bytes() == b"FOREIGN\n"
    assert not best.exists()
    assert list(tmp_path.glob(".improper-search-*")) == []


def test_cli_second_publish_failure_rolls_back_owned_first_final(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    real_link = os.link
    links = 0

    def fail_second_link(
        source: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        destination: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        *,
        src_dir_fd: int | None = None,
        dst_dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> None:
        nonlocal links
        links += 1
        if links == 2:
            raise OSError("controlled second publish failure")
        real_link(
            source,
            destination,
            src_dir_fd=src_dir_fd,
            dst_dir_fd=dst_dir_fd,
            follow_symlinks=follow_symlinks,
        )

    monkeypatch.setattr(os, "link", fail_second_link)

    status = main(_cli_args(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "controlled second publish failure" in captured.err
    assert not output.exists()
    assert not best.exists()
    assert list(tmp_path.glob(".improper-search-*")) == []


def test_cli_rollback_never_stats_then_unlinks_the_shared_final(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    real_link = os.link
    real_stat = Path.stat
    links = 0
    shared_stat_race_triggered = False

    def fail_second_link(
        source: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        destination: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        *,
        src_dir_fd: int | None = None,
        dst_dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> None:
        nonlocal links
        links += 1
        if links == 2:
            raise OSError("controlled second publish failure")
        real_link(
            source,
            destination,
            src_dir_fd=src_dir_fd,
            dst_dir_fd=dst_dir_fd,
            follow_symlinks=follow_symlinks,
        )

    def replace_after_shared_stat(
        path: Path,
        *,
        follow_symlinks: bool = True,
    ) -> os.stat_result:
        nonlocal shared_stat_race_triggered
        result = real_stat(path, follow_symlinks=follow_symlinks)
        if path == output and not shared_stat_race_triggered:
            shared_stat_race_triggered = True
            output.unlink()
            output.write_bytes(b"FOREIGN-IN-STAT-UNLINK-WINDOW\n")
        return result

    monkeypatch.setattr(os, "link", fail_second_link)
    monkeypatch.setattr(Path, "stat", replace_after_shared_stat)

    status = main(_cli_args(input_path, output, best))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "controlled second publish failure" in captured.err
    assert shared_stat_race_triggered is False
    assert not output.exists()
    assert not best.exists()
    assert list(tmp_path.glob(".improper-search-*")) == []


def test_cli_restore_collision_preserves_foreign_quarantine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _write_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    real_link = os.link
    links = 0

    def replace_fail_then_collide(
        source: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        destination: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        *,
        src_dir_fd: int | None = None,
        dst_dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> None:
        nonlocal links
        links += 1
        if links == 2:
            output.unlink()
            output.write_bytes(b"FOREIGN-TO-PRESERVE\n")
            raise OSError("controlled second publish failure")
        if links == 3:
            output.write_bytes(b"RESTORE-COLLIDER\n")
            raise FileExistsError("controlled restore collision")
        real_link(
            source,
            destination,
            src_dir_fd=src_dir_fd,
            dst_dir_fd=dst_dir_fd,
            follow_symlinks=follow_symlinks,
        )

    monkeypatch.setattr(os, "link", replace_fail_then_collide)

    status = main(_cli_args(input_path, output, best))

    captured = capsys.readouterr()
    recovery_directories = list(
        tmp_path.glob(".improper-search-recovery-*")
    )
    assert status == 2
    assert captured.out == ""
    assert output.read_bytes() == b"RESTORE-COLLIDER\n"
    assert not best.exists()
    assert len(recovery_directories) == 1
    quarantine = recovery_directories[0] / "quarantine"
    assert quarantine.read_bytes() == b"FOREIGN-TO-PRESERVE\n"
    assert str(quarantine) in captured.err


def test_cli_provenance_hashes_the_single_parsed_input_bytes_before_proposal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    input_path = _write_input(tmp_path)
    input_before = input_path.read_bytes()
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"

    def mutate_input_after_parse(
        square: Square,
        rng: random.Random,
        *,
        max_excursion: int,
    ) -> ProperReturnProposal:
        del square, rng
        input_path.write_bytes(format_square(cyclic_square(4)).encode("ascii"))
        return ProperReturnProposal("EXCURSION_LIMIT", None, max_excursion)

    monkeypatch.setattr(
        improper_search, "propose_proper_return", mutate_input_after_parse
    )
    args = _cli_args(input_path, output, best)

    status = main(args)

    assert status == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["provenance"]["inputs"] == {
        str(input_path.resolve()): hashlib.sha256(input_before).hexdigest()
    }
    assert payload["starting_count"] == count_transversals(cyclic_square(3))
    assert tuple(tuple(row) for row in payload["final_square"]) == cyclic_square(3)


def test_cli_writes_finite_json_exact_replay_and_noncertificate_provenance(
    tmp_path: Path,
) -> None:
    input_path = _write_input(tmp_path)
    output = tmp_path / "result.json"
    best = tmp_path / "best.txt"
    args = _cli_args(input_path, output, best)

    status = main(args)

    assert status == 0
    raw = output.read_text(encoding="utf-8")
    payload = json.loads(
        raw,
        parse_constant=lambda value: pytest.fail(f"nonfinite JSON: {value}"),
    )
    assert raw.endswith("\n")
    assert not raw.endswith("\n\n")
    assert payload["is_mathematical_certificate"] is False
    assert payload["provenance"]["invocation"] == "cli"
    assert payload["provenance"]["command"] == [
        sys.executable,
        str(Path(improper_search.__file__).resolve()),
        *args,
    ]
    assert payload["provenance"]["parameters"] == {
        "seed": 23,
        "proposals": 2,
        "max_excursion": 20,
        "initial_temperature": 2.0,
        "cooling": 0.9,
        "tabu_tenure": 4,
    }
    assert str(input_path.resolve()) in payload["provenance"]["inputs"]
    assert str(Path(improper_search.__file__).resolve()) in payload["provenance"][
        "sources"
    ]
    assert "sat_proof" not in payload
    assert "drat_proof" not in payload
    assert best.read_text(encoding="ascii") == format_square(
        tuple(tuple(row) for row in payload["best_square"])
    )
    assert json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n" == raw


def test_python_api_provenance_has_empty_command_and_explicit_kind(
    tmp_path: Path,
) -> None:
    input_path = _write_input(tmp_path)

    result = _run(
        cyclic_square(3),
        proposals=0,
        provenance_input_files=[input_path],
    )

    assert result.provenance["invocation"] == "python-api"
    assert result.provenance["command"] == []
    assert result.provenance["parameters"]["proposals"] == 0
    assert str(input_path.resolve()) in result.provenance["inputs"]
    assert str(Path(improper_search.__file__).resolve()) in result.provenance[
        "sources"
    ]
    assert json.dumps(asdict(result), allow_nan=False)
