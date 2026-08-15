#!/usr/bin/env python3
"""Exact-scored annealing over proper returns from improper excursions."""

from __future__ import annotations

import argparse
from collections.abc import Sequence as SequenceABC
from collections import deque
from contextlib import ExitStack
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import random
import sys
import tempfile
from typing import Literal, Sequence

from improper_latin import (
    CubeMove,
    apply_cube_move,
    cube_step,
    state_from_square,
    state_to_square,
)
from latin_generators import square_sha256
from latin_verifier import (
    Square,
    format_square,
    normalize_reduced,
    parse_square,
    require_latin,
)
from provenance import (
    build_provenance,
    preflight_new_outputs,
    write_text_exclusive,
)
from transversal_counter import count_transversals


@dataclass(frozen=True)
class ProperReturnProposal:
    status: Literal["PROPER_RETURN", "EXCURSION_LIMIT"]
    square: Square | None
    cube_steps: int


@dataclass(frozen=True)
class ImproperSearchResult:
    seed: int
    requested_proposals: int
    completed_proposals: int
    starting_count: int
    best_count: int
    final_count: int
    unique_exact_evaluations: int
    duplicate_proposals: int
    excursion_limit_proposals: int
    accepted_proposals: int
    improving_proposals: int
    termination_reason: Literal["PROPOSAL_LIMIT", "ZERO_FOUND"]
    best_square: Square
    final_square: Square
    history: tuple[dict, ...]
    improvements: tuple[dict, ...]
    provenance: dict


@dataclass(frozen=True)
class _StagedOutput:
    target: Path
    staged_path: Path
    device: int
    inode: int


def _require_exact_integer(name: str, value: object) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} must be an exact integer")
    return value


def _require_finite_number(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a real number")
    converted = float(value)
    if not math.isfinite(converted):
        raise ValueError(f"{name} must be finite")
    return converted


def propose_proper_return(
    square: Sequence[Sequence[int]],
    rng: random.Random,
    *,
    max_excursion: int,
) -> ProperReturnProposal:
    """Take a bounded improper excursion and return its first proper state."""

    reduced = normalize_reduced(require_latin(square))
    if not isinstance(rng, random.Random):
        raise TypeError("rng must be a random.Random")
    bound = _require_exact_integer("max_excursion", max_excursion)
    if bound <= 0:
        raise ValueError("max_excursion must be positive")

    state = state_from_square(reduced)
    for cube_steps in range(1, bound + 1):
        state = cube_step(state, rng)
        if state.is_proper:
            returned = normalize_reduced(require_latin(state_to_square(state)))
            return ProperReturnProposal("PROPER_RETURN", returned, cube_steps)
    return ProperReturnProposal("EXCURSION_LIMIT", None, bound)


def _tabu_decision(
    is_tabu: bool,
    candidate_count: int,
    best_count: int,
) -> tuple[bool, bool]:
    """Return the tabu flag and strict-global-improvement aspiration flag."""

    tabu = bool(is_tabu)
    return tabu, tabu and candidate_count < best_count


def _validate_proposal(
    proposal: object,
    *,
    max_excursion: int,
) -> ProperReturnProposal:
    if not isinstance(proposal, ProperReturnProposal):
        raise TypeError("proposal must be a ProperReturnProposal")
    if type(proposal.cube_steps) is not int:
        raise TypeError("proposal cube_steps must be an exact integer")
    if not 1 <= proposal.cube_steps <= max_excursion:
        raise ValueError(
            "proposal cube_steps must lie in 1..max_excursion"
        )
    if proposal.status == "EXCURSION_LIMIT":
        if proposal.square is not None:
            raise ValueError("EXCURSION_LIMIT proposal square must be None")
        if proposal.cube_steps != max_excursion:
            raise ValueError(
                "EXCURSION_LIMIT proposal must consume max_excursion"
            )
    elif proposal.status == "PROPER_RETURN":
        if proposal.square is None:
            raise ValueError("PROPER_RETURN proposal square must not be None")
    else:
        raise ValueError("proposal status is invalid")
    return proposal


def _source_files() -> tuple[Path, ...]:
    module_dir = Path(__file__).resolve().parent
    return (
        Path(__file__).resolve(),
        module_dir / "improper_latin.py",
        module_dir / "latin_generators.py",
        module_dir / "latin_verifier.py",
        module_dir / "transversal_counter.py",
        module_dir / "provenance.py",
    )


def _validate_provenance_arguments(
    provenance_command: Sequence[str] | None,
    provenance_input_files: Sequence[str | Path],
) -> tuple[list[str], tuple[str | Path, ...]]:
    if provenance_command is None:
        command: list[str] = []
    else:
        if isinstance(provenance_command, (str, bytes)) or not isinstance(
            provenance_command, SequenceABC
        ):
            raise TypeError(
                "provenance_command must be a sequence of strings or None"
            )
        command = list(provenance_command)
        if any(not isinstance(item, str) for item in command):
            raise TypeError("every provenance_command item must be a string")

    if isinstance(provenance_input_files, (str, bytes)) or not isinstance(
        provenance_input_files, SequenceABC
    ):
        raise TypeError(
            "provenance_input_files must be a sequence of strings or Paths"
        )
    input_files = tuple(provenance_input_files)
    if any(not isinstance(item, (str, Path)) for item in input_files):
        raise TypeError(
            "every provenance_input_files item must be a string or Path"
        )
    return command, input_files


def _rollback_published_output(output: _StagedOutput) -> None:
    """Atomically isolate a final before deciding whether it is ours."""

    recovery_directory = Path(
        tempfile.mkdtemp(
            prefix=".improper-search-recovery-",
            dir=output.target.parent,
        )
    )
    quarantine = recovery_directory / "quarantine"
    try:
        os.replace(output.target, quarantine)
    except FileNotFoundError:
        recovery_directory.rmdir()
        return
    except OSError:
        recovery_directory.rmdir()
        raise

    quarantined_identity = quarantine.stat(follow_symlinks=False)
    if (quarantined_identity.st_dev, quarantined_identity.st_ino) == (
        output.device,
        output.inode,
    ):
        quarantine.unlink()
        recovery_directory.rmdir()
        return

    try:
        os.link(
            quarantine,
            output.target,
            follow_symlinks=False,
        )
    except (OSError, TypeError, ValueError) as restore_error:
        raise RuntimeError(
            "foreign output could not be restored; preserved at "
            f"{quarantine}: {restore_error}"
        ) from restore_error
    quarantine.unlink()
    recovery_directory.rmdir()


def _write_output_pair_exclusive(
    first_path: Path,
    first_text: str,
    first_encoding: str,
    second_path: Path,
    second_text: str,
    second_encoding: str,
) -> None:
    """Stage complete files privately, then publish them as exclusive links."""

    specifications = (
        (first_path, first_text, first_encoding),
        (second_path, second_text, second_encoding),
    )
    staged_outputs: list[_StagedOutput] = []
    with ExitStack() as staging:
        for target, text, encoding in specifications:
            target.parent.mkdir(parents=True, exist_ok=True)
            staging_directory = Path(
                staging.enter_context(
                    tempfile.TemporaryDirectory(
                        prefix=".improper-search-",
                        dir=target.parent,
                    )
                )
            )
            staged_path = staging_directory / "content"
            write_text_exclusive(
                staged_path,
                text,
                encoding=encoding,
            )
            identity = staged_path.stat(follow_symlinks=False)
            staged_outputs.append(
                _StagedOutput(
                    target,
                    staged_path,
                    identity.st_dev,
                    identity.st_ino,
                )
            )

        published: list[_StagedOutput] = []
        try:
            for output in staged_outputs:
                os.link(
                    output.staged_path,
                    output.target,
                    follow_symlinks=False,
                )
                published.append(output)
        except (OSError, TypeError, ValueError) as publish_error:
            for output in reversed(published):
                try:
                    _rollback_published_output(output)
                except (OSError, RuntimeError) as rollback_error:
                    raise rollback_error from publish_error
            raise


def run_improper_search(
    square: Sequence[Sequence[int]],
    *,
    seed: int,
    proposals: int,
    max_excursion: int,
    initial_temperature: float,
    cooling: float,
    tabu_tenure: int,
    provenance_command: Sequence[str] | None = None,
    provenance_input_files: Sequence[str | Path] = (),
) -> ImproperSearchResult:
    """Run exact-scored proper-return annealing with accepted-state tabu."""

    selected_seed = _require_exact_integer("seed", seed)
    proposal_limit = _require_exact_integer("proposals", proposals)
    excursion_bound = _require_exact_integer("max_excursion", max_excursion)
    tenure = _require_exact_integer("tabu_tenure", tabu_tenure)
    temperature_start = _require_finite_number(
        "initial_temperature", initial_temperature
    )
    cooling_rate = _require_finite_number("cooling", cooling)
    if proposal_limit < 0:
        raise ValueError("proposals must be nonnegative")
    if excursion_bound <= 0:
        raise ValueError("max_excursion must be positive")
    if temperature_start <= 0:
        raise ValueError("initial_temperature must be positive")
    if not 0 < cooling_rate <= 1:
        raise ValueError("cooling must lie in (0, 1]")
    if tenure < 0:
        raise ValueError("tabu_tenure must be nonnegative")

    command, input_files = _validate_provenance_arguments(
        provenance_command,
        provenance_input_files,
    )
    parameters = {
        "seed": selected_seed,
        "proposals": proposal_limit,
        "max_excursion": excursion_bound,
        "initial_temperature": temperature_start,
        "cooling": cooling_rate,
        "tabu_tenure": tenure,
    }
    provenance = build_provenance(
        command=command,
        source_files=_source_files(),
        input_files=input_files,
    )
    provenance["invocation"] = (
        "python-api" if provenance_command is None else "cli"
    )
    provenance["parameters"] = parameters

    current_square = normalize_reduced(require_latin(square))
    current_count = count_transversals(current_square)
    starting_count = current_count
    current_digest = square_sha256(current_square)
    exact_cache = {current_digest: current_count}

    best_square = current_square
    best_count = current_count
    completed_proposals = 0
    unique_exact_evaluations = 0
    duplicate_proposals = 0
    excursion_limit_proposals = 0
    accepted_proposals = 0
    improving_proposals = 0
    termination_reason: Literal["PROPOSAL_LIMIT", "ZERO_FOUND"] = (
        "ZERO_FOUND" if starting_count == 0 else "PROPOSAL_LIMIT"
    )
    history: list[dict] = []
    improvements: list[dict] = []
    rng = random.Random(selected_seed)

    tabu_queue: deque[str] = deque()
    tabu_set: set[str] = set()

    def remember(digest: str) -> None:
        if tenure == 0 or digest in tabu_set:
            return
        if len(tabu_queue) >= tenure:
            expired = tabu_queue.popleft()
            tabu_set.remove(expired)
        tabu_queue.append(digest)
        tabu_set.add(digest)

    remember(current_digest)

    if termination_reason != "ZERO_FOUND":
        for proposal_index in range(proposal_limit):
            temperature = temperature_start * cooling_rate**proposal_index
            proposal = propose_proper_return(
                current_square,
                rng,
                max_excursion=excursion_bound,
            )
            proposal = _validate_proposal(
                proposal,
                max_excursion=excursion_bound,
            )
            completed_proposals += 1

            if proposal.status == "EXCURSION_LIMIT":
                excursion_limit_proposals += 1
                history.append(
                    {
                        "proposal_index": proposal_index,
                        "proposal_status": proposal.status,
                        "cube_steps": proposal.cube_steps,
                        "candidate_sha256": None,
                        "candidate_count": None,
                        "duplicate": False,
                        "tabu": False,
                        "aspiration": False,
                        "accepted": False,
                        "current_count": current_count,
                        "best_count": best_count,
                        "temperature": temperature,
                        "stop_reason": None,
                    }
                )
                continue

            assert proposal.status == "PROPER_RETURN"
            assert proposal.square is not None
            candidate_square = normalize_reduced(require_latin(proposal.square))
            candidate_digest = square_sha256(candidate_square)
            duplicate = candidate_digest in exact_cache
            if duplicate:
                duplicate_proposals += 1
                candidate_count = exact_cache[candidate_digest]
            else:
                candidate_count = count_transversals(candidate_square)
                exact_cache[candidate_digest] = candidate_count
                unique_exact_evaluations += 1

            previous_best_count = best_count
            tabu, aspiration = _tabu_decision(
                candidate_digest in tabu_set,
                candidate_count,
                previous_best_count,
            )
            if candidate_count < best_count:
                best_count = candidate_count
                best_square = candidate_square
                improving_proposals += 1
                improvements.append(
                    {
                        "proposal_index": proposal_index,
                        "candidate_sha256": candidate_digest,
                        "candidate_count": candidate_count,
                        "cube_steps": proposal.cube_steps,
                        "square": candidate_square,
                    }
                )

            accepted = False
            if not tabu or aspiration:
                delta = candidate_count - current_count
                accepted = delta <= 0 or rng.random() < math.exp(
                    -delta / max(temperature, 1e-12)
                )
            if accepted:
                accepted_proposals += 1
                current_square = candidate_square
                current_count = candidate_count
                current_digest = candidate_digest
                remember(current_digest)

            stop_reason = None
            if candidate_count == 0:
                termination_reason = "ZERO_FOUND"
                stop_reason = "ZERO_FOUND"
            history.append(
                {
                    "proposal_index": proposal_index,
                    "proposal_status": proposal.status,
                    "cube_steps": proposal.cube_steps,
                    "candidate_sha256": candidate_digest,
                    "candidate_count": candidate_count,
                    "duplicate": duplicate,
                    "tabu": tabu,
                    "aspiration": aspiration,
                    "accepted": accepted,
                    "current_count": current_count,
                    "best_count": best_count,
                    "temperature": temperature,
                    "stop_reason": stop_reason,
                }
            )
            if stop_reason is not None:
                break

    return ImproperSearchResult(
        seed=selected_seed,
        requested_proposals=proposal_limit,
        completed_proposals=completed_proposals,
        starting_count=starting_count,
        best_count=best_count,
        final_count=current_count,
        unique_exact_evaluations=unique_exact_evaluations,
        duplicate_proposals=duplicate_proposals,
        excursion_limit_proposals=excursion_limit_proposals,
        accepted_proposals=accepted_proposals,
        improving_proposals=improving_proposals,
        termination_reason=termination_reason,
        best_square=best_square,
        final_square=current_square,
        history=tuple(history),
        improvements=tuple(improvements),
        provenance=provenance,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--proposals", type=int, default=1_000)
    parser.add_argument("--max-excursion", type=int, default=200)
    parser.add_argument("--temperature", type=float, default=40.0)
    parser.add_argument("--cooling", type=float, default=0.997)
    parser.add_argument("--tabu-tenure", type=int, default=64)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--best-square", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(command_args)
    try:
        preflight_new_outputs(
            input_paths=[args.input],
            output_paths=[
                ("output JSON", args.output),
                ("best-square", args.best_square),
            ],
        )
        input_bytes = args.input.read_bytes()
        start_square = parse_square(input_bytes.decode("utf-8"))
        frozen_input_hash = hashlib.sha256(input_bytes).hexdigest()
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            *command_args,
        ]
        result = run_improper_search(
            start_square,
            seed=args.seed,
            proposals=args.proposals,
            max_excursion=args.max_excursion,
            initial_temperature=args.temperature,
            cooling=args.cooling,
            tabu_tenure=args.tabu_tenure,
            provenance_command=command,
            provenance_input_files=[],
        )
        result.provenance["inputs"] = {
            str(args.input.resolve()): frozen_input_hash
        }
        payload = asdict(result)
        payload.update(
            {
                "schema": "ryser-improper-proper-return-search-v1",
                "source_path": str(args.input),
                "source_sha256": square_sha256(start_square),
                "best_sha256": square_sha256(result.best_square),
                "is_mathematical_certificate": False,
            }
        )
        output_text = (
            json.dumps(
                payload,
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
            + "\n"
        )
        best_text = format_square(result.best_square)
        _write_output_pair_exclusive(
            args.output,
            output_text,
            "utf-8",
            args.best_square,
            best_text,
            "ascii",
        )
    except (OSError, TypeError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(
        json.dumps(
            {
                "starting_count": result.starting_count,
                "best_count": result.best_count,
                "final_count": result.final_count,
                "completed_proposals": result.completed_proposals,
                "unique_exact_evaluations": result.unique_exact_evaluations,
                "termination_reason": result.termination_reason,
                "best_sha256": square_sha256(result.best_square),
            },
            sort_keys=True,
            allow_nan=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
