#!/usr/bin/env python3
"""Exact batched SAT-CEGIS with independent enumeration and cell-SAT checks."""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence as SequenceABC
from contextlib import ExitStack
from dataclasses import dataclass, fields
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import resource
import secrets
import stat
import sys
import time
from typing import Sequence

import pycosat

from latin_generators import square_sha256
from latin_verifier import Square, format_square, parse_square, require_latin
from provenance import (
    build_provenance,
    preflight_new_outputs,
)
from sat_master import build_sat_master_cnf, solve_sat_master
from transversal_counter import (
    Position,
    count_transversals,
    enumerate_transversal_positions,
)
from transversal_sat import solve_transversal, validate_witness


class _FrozenMapping(Mapping[str, object]):
    """An owned tuple-pair mapping with no mutable mapping underneath."""

    def __init_subclass__(cls, **kwargs: object) -> None:
        raise TypeError("_FrozenMapping cannot be subclassed")

    __slots__ = ("_items",)

    def __init__(self, items: Sequence[tuple[str, object]]) -> None:
        try:
            object.__getattribute__(self, "_items")
        except AttributeError:
            pass
        else:
            raise TypeError("frozen evidence mapping is already initialized")
        object.__setattr__(self, "_items", tuple(items))

    def __setattr__(self, name: str, value: object) -> None:
        raise TypeError("frozen evidence mapping does not allow assignment")

    def __delattr__(self, name: str) -> None:
        raise TypeError("frozen evidence mapping does not allow deletion")

    def __getitem__(self, key: str) -> object:
        for candidate, value in self._items:
            if candidate == key:
                return value
        raise KeyError(key)

    def __iter__(self):  # type: ignore[no-untyped-def]
        return (key for key, _value in self._items)

    def __len__(self) -> int:
        return len(self._items)


def _freeze_json(value: object, *, context: str) -> object:
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError(f"{context} must contain only finite numbers")
        return value
    if isinstance(value, Mapping):
        if any(type(key) is not str for key in value):
            raise ValueError(f"{context} mapping keys must be strings")
        return _FrozenMapping(
            tuple(
                (
                    key,
                    _freeze_json(item, context=f"{context}.{key}"),
                )
                for key, item in value.items()
            )
        )
    if isinstance(value, SequenceABC) and not isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return tuple(
            _freeze_json(item, context=f"{context}[]")
            for item in value
        )
    raise ValueError(f"{context} contains a non-JSON value")


def _thaw_json(value: object) -> object:
    """Return an independent plain-dict/list JSON tree."""

    if isinstance(value, Mapping):
        return {key: _thaw_json(item) for key, item in value.items()}
    if type(value) is tuple:
        return [_thaw_json(item) for item in value]
    return value


def _result_to_json(result: SatBatchCegisResult) -> dict[str, object]:
    """Serialize a result without relying on dataclass deep-copy behavior."""

    return {
        field.name: _thaw_json(getattr(result, field.name))
        for field in fields(result)
    }


def _validate_certificate_flags(value: object) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key.endswith("is_mathematical_certificate") and item is not False:
                raise ValueError("every nested certificate flag must be false")
            _validate_certificate_flags(item)
    elif type(value) is tuple:
        for item in value:
            _validate_certificate_flags(item)


_HISTORY_KEYS = frozenset(
    {
        "iteration",
        "blockers_before",
        "selection_seed",
        "master_status",
        "master_elapsed_seconds",
        "master_num_variables",
        "master_num_clauses",
        "master_blocker_count",
        "master_backend",
        "master_backend_version",
        "master_is_mathematical_certificate",
        "candidate_sha256",
        "exact_transversal_count",
        "enumerated_transversal_count",
        "old_blocker_overlap",
        "fresh_blockers_discovered",
        "blockers_added",
        "blockers_deferred",
        "blockers_after",
        "cell_sat_status",
        "cell_sat_witness",
        "cell_sat_witness_columns",
        "cell_sat_decisions",
        "cell_sat_propagations",
        "cell_sat_proof_clauses",
        "cell_sat_proof_verified",
        "cell_sat_elapsed_seconds",
        "zero_certificate_gate",
        "improves_historical_778",
        "stop_reason",
    }
)
_ZERO_GATE_KEYS = frozenset(
    {
        "latin_validated",
        "reduced_validated",
        "aggregate_dp_zero",
        "concrete_enumeration_empty",
        "cell_sat_unsat",
        "all_five_checks_passed",
    }
)


def _exact_nonnegative(name: str, value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a nonnegative exact integer")
    return value


def _finite_nonnegative_float(name: str, value: object) -> float:
    if (
        type(value) is not float
        or not math.isfinite(value)
        or value < 0.0
    ):
        raise ValueError(f"{name} must be a finite nonnegative float")
    return value


def _lowercase_sha256(name: str, value: object) -> str:
    if (
        type(value) is not str
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise ValueError(f"{name} must be lowercase SHA-256")
    return value


def _validate_result_history(
    result: SatBatchCegisResult,
    history: tuple[Mapping[str, object], ...],
    blockers: tuple[Position, ...],
) -> None:
    """Validate the complete run protocol retained by a public result."""

    expected_before = result.initial_count
    candidate_evidence: list[tuple[int, str, Position | None]] = []
    sat_iterations = 0
    for index, entry in enumerate(history, start=1):
        if frozenset(entry) != _HISTORY_KEYS:
            missing = sorted(_HISTORY_KEYS - frozenset(entry))
            extra = sorted(frozenset(entry) - _HISTORY_KEYS)
            raise ValueError(
                "history entry keys disagree with schema: "
                f"missing={missing}, extra={extra}"
            )
        if (
            type(entry["iteration"]) is not int
            or entry["iteration"] != index
        ):
            raise ValueError("history iteration sequence is inconsistent")
        if (
            type(entry["selection_seed"]) is not int
            or entry["selection_seed"] != result.selection_seed + index - 1
        ):
            raise ValueError("history selection_seed sequence is inconsistent")
        if (
            type(entry["blockers_before"]) is not int
            or entry["blockers_before"] != expected_before
        ):
            raise ValueError("history blockers_before arithmetic is inconsistent")
        if (
            type(entry["master_blocker_count"]) is not int
            or entry["master_blocker_count"] != expected_before
        ):
            raise ValueError("master blocker count disagrees with history")
        _finite_nonnegative_float(
            "master_elapsed_seconds",
            entry["master_elapsed_seconds"],
        )
        _exact_nonnegative("master_num_variables", entry["master_num_variables"])
        _exact_nonnegative("master_num_clauses", entry["master_num_clauses"])
        if (
            type(entry["master_backend"]) is not str
            or not entry["master_backend"]
            or type(entry["master_backend_version"]) is not str
            or not entry["master_backend_version"]
        ):
            raise ValueError("master backend identity must use nonempty strings")
        if entry["master_is_mathematical_certificate"] is not False:
            raise ValueError("master history cannot claim a certificate")

        master_status = entry["master_status"]
        if type(master_status) is not str:
            raise ValueError("history master_status is invalid")
        if master_status in {"UNSAT", "UNKNOWN"}:
            expected_backend_status = f"BACKEND_{master_status}"
            if index != len(history) or result.status != expected_backend_status:
                raise ValueError("backend history entry must be the terminal status")
            nullable = {
                "candidate_sha256",
                "exact_transversal_count",
                "enumerated_transversal_count",
                "old_blocker_overlap",
                "cell_sat_status",
                "cell_sat_witness",
                "cell_sat_witness_columns",
                "cell_sat_decisions",
                "cell_sat_propagations",
                "cell_sat_proof_clauses",
                "cell_sat_proof_verified",
                "cell_sat_elapsed_seconds",
                "zero_certificate_gate",
                "improves_historical_778",
            }
            if any(entry[key] is not None for key in nullable):
                raise ValueError("backend terminal history contains candidate evidence")
            if any(
                type(entry[key]) is not int or entry[key] != 0
                for key in (
                    "fresh_blockers_discovered",
                    "blockers_added",
                    "blockers_deferred",
                )
            ):
                raise ValueError("backend terminal history changed blockers")
            if (
                type(entry["blockers_after"]) is not int
                or entry["blockers_after"] != expected_before
            ):
                raise ValueError("backend blockers_after arithmetic is inconsistent")
            if entry["stop_reason"] != expected_backend_status:
                raise ValueError("backend stop_reason disagrees with master status")
            continue

        if master_status != "SAT":
            raise ValueError("history master_status is invalid")
        sat_iterations += 1
        candidate_hash = _lowercase_sha256(
            "candidate_sha256",
            entry["candidate_sha256"],
        )
        exact_count = _exact_nonnegative(
            "exact_transversal_count",
            entry["exact_transversal_count"],
        )
        enumerated_count = _exact_nonnegative(
            "enumerated_transversal_count",
            entry["enumerated_transversal_count"],
        )
        if exact_count != enumerated_count:
            raise ValueError("exact and enumerated transversal counts disagree")
        if (
            type(entry["old_blocker_overlap"]) is not int
            or entry["old_blocker_overlap"] != 0
        ):
            raise ValueError("old_blocker_overlap must be zero")
        if (
            type(entry["fresh_blockers_discovered"]) is not int
            or entry["fresh_blockers_discovered"] != exact_count
        ):
            raise ValueError("fresh blocker count disagrees with enumeration")
        if entry["improves_historical_778"] is not (
            exact_count < result.historical_reference_count
        ):
            raise ValueError("historical improvement flag disagrees with count")
        _exact_nonnegative("cell_sat_decisions", entry["cell_sat_decisions"])
        _exact_nonnegative(
            "cell_sat_propagations",
            entry["cell_sat_propagations"],
        )
        proof_clauses = _exact_nonnegative(
            "cell_sat_proof_clauses",
            entry["cell_sat_proof_clauses"],
        )
        _finite_nonnegative_float(
            "cell_sat_elapsed_seconds",
            entry["cell_sat_elapsed_seconds"],
        )

        witness: Position | None = None
        if exact_count == 0:
            if (
                entry["cell_sat_status"] != "UNSAT"
                or entry["cell_sat_witness"] is not None
                or entry["cell_sat_witness_columns"] is not None
                or entry["cell_sat_proof_verified"] is not True
                or proof_clauses <= 0
            ):
                raise ValueError("zero candidate cell-SAT evidence is inconsistent")
            gate = entry["zero_certificate_gate"]
            if (
                not isinstance(gate, Mapping)
                or frozenset(gate) != _ZERO_GATE_KEYS
                or any(gate[key] is not True for key in _ZERO_GATE_KEYS)
            ):
                raise ValueError("zero certificate gate schema or checks are invalid")
            added = 0
            expected_stop: str | None = "ZERO_FOUND"
        else:
            if (
                entry["cell_sat_status"] != "SAT"
                or entry["cell_sat_proof_verified"] is not None
                or entry["zero_certificate_gate"] is not None
            ):
                raise ValueError("positive candidate cell-SAT evidence is inconsistent")
            witness = _position(result.order, entry["cell_sat_witness"])
            witness_columns = _position(
                result.order,
                entry["cell_sat_witness_columns"],
            )
            if witness != witness_columns:
                raise ValueError("cell-SAT witness fields disagree")
            added = min(
                exact_count,
                result.batch_size,
                result.max_blockers - expected_before,
            )
            next_iteration = index
            if expected_before + added >= result.max_blockers:
                expected_stop = "BLOCKER_LIMIT"
            elif next_iteration >= result.max_iterations:
                expected_stop = "ITERATION_LIMIT"
            else:
                expected_stop = None

        if (
            type(entry["blockers_added"]) is not int
            or entry["blockers_added"] != added
        ):
            raise ValueError("blockers_added disagrees with configured batch budget")
        if (
            type(entry["blockers_deferred"]) is not int
            or entry["blockers_deferred"] != exact_count - added
        ):
            raise ValueError("blockers_deferred arithmetic is inconsistent")
        expected_after = expected_before + added
        if (
            type(entry["blockers_after"]) is not int
            or entry["blockers_after"] != expected_after
        ):
            raise ValueError("blockers_after arithmetic is inconsistent")
        if entry["stop_reason"] != expected_stop:
            raise ValueError("history stop_reason disagrees with loop bounds")
        if expected_stop is not None and index != len(history):
            raise ValueError("history continues after a terminal stop_reason")
        expected_before = expected_after
        candidate_evidence.append((exact_count, candidate_hash, witness))

    if expected_before != len(blockers):
        raise ValueError("final blockers disagree with history blockers_after")
    if sat_iterations != result.completed_iterations:
        raise ValueError("completed_iterations disagrees with SAT history")

    if not history:
        if result.status != "BLOCKER_LIMIT" or len(blockers) < result.max_blockers:
            raise ValueError("empty history does not match the terminal status")
    else:
        final_reason = history[-1]["stop_reason"]
        if final_reason != result.status:
            raise ValueError("result status disagrees with final history stop_reason")

    if not candidate_evidence:
        if result.best_count is not None or result.best_square is not None:
            raise ValueError("best evidence exists without a checked SAT candidate")
        return
    minimum_count = min(count for count, _sha, _witness in candidate_evidence)
    if result.best_count != minimum_count or result.best_square is None:
        raise ValueError("best_count disagrees with checked candidate history")
    recomputed_count = count_transversals(result.best_square)
    recomputed_positions = enumerate_transversal_positions(result.best_square)
    normalized_positions = stable_unique_positions(
        result.order,
        recomputed_positions,
    )
    if (
        recomputed_count != result.best_count
        or len(normalized_positions) != recomputed_count
        or normalized_positions != recomputed_positions
        or normalized_positions != tuple(sorted(normalized_positions))
    ):
        raise ValueError("best square evidence disagrees with best_count")
    best_hash = square_sha256(result.best_square)
    matching_best = [
        witness
        for count, candidate_hash, witness in candidate_evidence
        if (count, candidate_hash) == (result.best_count, best_hash)
    ]
    if not matching_best:
        raise ValueError("best square hash/count is absent from candidate history")
    if result.best_count > 0 and any(
        witness is None
        or witness not in normalized_positions
        or not validate_witness(result.best_square, witness)
        for witness in matching_best
    ):
        raise ValueError("best square cell-SAT witness is invalid")


@dataclass(frozen=True, slots=True)
class SatBatchCegisResult:
    """One bounded SAT-master run with independently checked candidates."""

    order: int
    expected_initial_count: int
    initial_count: int
    initial_square_sha256: str
    batch_size: int
    max_blockers: int
    max_iterations: int
    selection_seed: int
    prop_limit: int | None
    historical_reference_count: int
    completed_iterations: int
    status: str
    best_count: int | None
    best_square: Square | None
    initial_blockers: tuple[Position, ...]
    blockers: tuple[Position, ...]
    history: tuple[Mapping[str, object], ...]
    elapsed_seconds: float
    dependencies: Mapping[str, str]
    configuration: Mapping[str, object]
    provenance: Mapping[str, object]
    is_mathematical_certificate: bool = False
    backend_unsat_is_mathematical_certificate: bool = False
    backend_unknown_is_mathematical_certificate: bool = False

    def __init_subclass__(cls, **kwargs: object) -> None:
        raise TypeError("SatBatchCegisResult cannot be subclassed")

    def __post_init__(self) -> None:
        for name, value in (
            ("order", self.order),
            ("expected_initial_count", self.expected_initial_count),
            ("initial_count", self.initial_count),
            ("batch_size", self.batch_size),
            ("max_blockers", self.max_blockers),
            ("max_iterations", self.max_iterations),
            ("selection_seed", self.selection_seed),
            ("historical_reference_count", self.historical_reference_count),
        ):
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive exact integer")
        if self.prop_limit is not None and (
            type(self.prop_limit) is not int or self.prop_limit <= 0
        ):
            raise ValueError("prop_limit must be a positive exact integer or None")
        if (
            type(self.completed_iterations) is not int
            or not 0 <= self.completed_iterations <= self.max_iterations
        ):
            raise ValueError("completed_iterations is outside configured bounds")
        if type(self.status) is not str or self.status not in {
            "ZERO_FOUND",
            "BACKEND_UNSAT",
            "BACKEND_UNKNOWN",
            "BLOCKER_LIMIT",
            "ITERATION_LIMIT",
        }:
            raise ValueError("invalid SAT batch CEGIS status")
        if any(
            flag is not False
            for flag in (
                self.is_mathematical_certificate,
                self.backend_unsat_is_mathematical_certificate,
                self.backend_unknown_is_mathematical_certificate,
            )
        ):
            raise ValueError("SAT batch results cannot claim a certificate")
        if (
            type(self.elapsed_seconds) is not float
            or not math.isfinite(self.elapsed_seconds)
            or self.elapsed_seconds < 0.0
        ):
            raise ValueError("elapsed_seconds must be a finite nonnegative float")

        if (
            type(self.initial_square_sha256) is not str
            or len(self.initial_square_sha256) != 64
            or any(
                character not in "0123456789abcdef"
                for character in self.initial_square_sha256
            )
        ):
            raise ValueError("initial_square_sha256 must be lowercase SHA-256")

        _require_non_string_sequence("initial_blockers", self.initial_blockers)
        _require_non_string_sequence("blockers", self.blockers)
        initial_blockers = tuple(
            _position(self.order, position)
            for position in self.initial_blockers
        )
        blockers = tuple(
            _position(self.order, position)
            for position in self.blockers
        )
        if (
            self.expected_initial_count != self.initial_count
            or len(initial_blockers) != self.initial_count
        ):
            raise ValueError(
                "initial_count, expected_initial_count and initial_blockers "
                "must agree"
            )
        if (
            len(set(initial_blockers)) != len(initial_blockers)
            or initial_blockers != tuple(sorted(initial_blockers))
        ):
            raise ValueError("initial_blockers must be unique and ordered")
        if blockers[: len(initial_blockers)] != initial_blockers:
            raise ValueError("blockers must retain initial_blockers as a prefix")
        if len(set(blockers)) != len(blockers):
            raise ValueError("blockers must be unique")
        if len(blockers) > self.max_blockers:
            raise ValueError("blockers exceed max_blockers")
        object.__setattr__(self, "initial_blockers", initial_blockers)
        object.__setattr__(self, "blockers", blockers)

        if (self.best_square is None) != (self.best_count is None):
            raise ValueError("best_square and best_count must both be present or absent")
        if self.best_square is not None:
            if type(self.best_count) is not int or self.best_count < 0:
                raise ValueError("best_count must be a nonnegative exact integer")
            best_square = require_latin(self.best_square)
            if len(best_square) != self.order:
                raise ValueError("best_square order disagrees with result order")
            expected_axis = tuple(range(self.order))
            if (
                best_square[0] != expected_axis
                or tuple(row[0] for row in best_square) != expected_axis
            ):
                raise ValueError("best_square must be reduced")
            object.__setattr__(self, "best_square", best_square)
        if self.status == "ZERO_FOUND" and self.best_count != 0:
            raise ValueError("ZERO_FOUND must retain a zero-count best square")

        history = _freeze_json(self.history, context="history")
        configuration = _freeze_json(
            self.configuration,
            context="configuration",
        )
        dependencies = _freeze_json(
            self.dependencies,
            context="dependencies",
        )
        provenance = _freeze_json(self.provenance, context="provenance")
        if type(history) is not tuple or any(
            type(entry) is not _FrozenMapping for entry in history
        ):
            raise ValueError("history must be a sequence of JSON objects")
        if type(configuration) is not _FrozenMapping:
            raise ValueError("configuration must be a JSON object")
        if type(dependencies) is not _FrozenMapping:
            raise ValueError("dependencies must be a JSON object")
        if type(provenance) is not _FrozenMapping:
            raise ValueError("provenance must be a JSON object")
        for evidence in (history, configuration, dependencies, provenance):
            _validate_certificate_flags(evidence)
        if self.status in {"BACKEND_UNSAT", "BACKEND_UNKNOWN"}:
            expected_history_length = self.completed_iterations + 1
        else:
            expected_history_length = self.completed_iterations
        if len(history) != expected_history_length:
            raise ValueError("history length disagrees with status and iterations")

        expected_configuration = {
            "order": self.order,
            "expected_initial_count": self.expected_initial_count,
            "batch_size": self.batch_size,
            "max_blockers": self.max_blockers,
            "max_iterations": self.max_iterations,
            "selection_seed": self.selection_seed,
            "prop_limit": self.prop_limit,
            "historical_reference_count": self.historical_reference_count,
        }
        if configuration != expected_configuration:
            raise ValueError("configuration disagrees with result fields")
        if any(
            type(key) is not str or type(value) is not str
            for key, value in dependencies.items()
        ):
            raise ValueError("dependencies must map strings to strings")
        _validate_result_history(self, history, blockers)
        object.__setattr__(self, "history", history)
        object.__setattr__(self, "configuration", configuration)
        object.__setattr__(self, "dependencies", dependencies)
        object.__setattr__(self, "provenance", provenance)


@dataclass(frozen=True, slots=True)
class _OutputTarget:
    parent_fd: int
    parent_path: Path
    parent_device: int
    parent_inode: int
    name: str


@dataclass(frozen=True, slots=True)
class _StagedOutput:
    target: _OutputTarget
    staged_name: str
    descriptor: int
    device: int
    inode: int


def _positive_int(name: str, value: object) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _require_non_string_sequence(name: str, value: object) -> None:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(
        value,
        SequenceABC,
    ):
        raise ValueError(f"{name} must be a non-string sequence")


def _position(order: int, raw_position: object) -> Position:
    _require_non_string_sequence("position", raw_position)
    position = tuple(raw_position)  # type: ignore[arg-type]
    if (
        len(position) != order
        or any(type(column) is not int for column in position)
        or tuple(sorted(position)) != tuple(range(order))
    ):
        raise ValueError(f"position must be a permutation of 0..{order - 1}")
    return position


def stable_unique_positions(
    order: int,
    positions: Sequence[Sequence[int]],
) -> tuple[Position, ...]:
    """Validate and stably deduplicate concrete column positions."""

    order = _positive_int("order", order)
    _require_non_string_sequence("positions", positions)
    result: list[Position] = []
    seen: set[Position] = set()
    for raw_position in positions:
        normalized = _position(order, raw_position)
        if normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return tuple(result)


def select_position_batch(
    positions: Sequence[Sequence[int]],
    *,
    limit: int | None,
    seed: int,
) -> tuple[Position, ...]:
    """Return the canonical SHA-256-ranked prefix of unique positions."""

    seed = _positive_int("seed", seed)
    if limit is not None:
        limit = _positive_int("limit", limit)
    _require_non_string_sequence("positions", positions)
    raw_positions = tuple(positions)
    if not raw_positions:
        return ()
    _require_non_string_sequence("position", raw_positions[0])
    order = len(raw_positions[0])
    normalized = stable_unique_positions(order, raw_positions)

    def rank(position: Position) -> tuple[bytes, Position]:
        material = f"{seed}:" + ",".join(map(str, position))
        return hashlib.sha256(material.encode("utf-8")).digest(), position

    ranked = tuple(sorted(normalized, key=rank))
    return ranked if limit is None else ranked[:limit]


def _source_files() -> tuple[Path, ...]:
    module_dir = Path(__file__).resolve().parent
    return (
        Path(__file__).resolve(),
        module_dir / "sat_master.py",
        module_dir / "latin_generators.py",
        module_dir / "latin_verifier.py",
        module_dir / "transversal_counter.py",
        module_dir / "transversal_sat.py",
        module_dir / "drat_rup_checker.py",
        module_dir / "provenance.py",
    )


def _validate_provenance_arguments(
    provenance_command: Sequence[str] | None,
    provenance_input_files: Sequence[str | Path],
) -> tuple[list[str], tuple[str | Path, ...]]:
    if provenance_command is None:
        command: list[str] = []
    else:
        _require_non_string_sequence("provenance_command", provenance_command)
        command = list(provenance_command)
        if any(type(item) is not str for item in command):
            raise ValueError("every provenance_command item must be a string")

    _require_non_string_sequence(
        "provenance_input_files",
        provenance_input_files,
    )
    input_files = tuple(provenance_input_files)
    if any(not isinstance(item, (str, Path)) for item in input_files):
        raise ValueError(
            "every provenance_input_files item must be a string or Path"
        )
    return command, input_files


def _validate_frozen_input_hashes(
    hashes: Mapping[str, str] | None,
) -> dict[str, str] | None:
    if hashes is None:
        return None
    if not isinstance(hashes, Mapping):
        raise ValueError("provenance_input_hashes must be a mapping or None")
    frozen: dict[str, str] = {}
    for path, digest in hashes.items():
        if type(path) is not str or not path:
            raise ValueError("frozen provenance input paths must be strings")
        if str(Path(path).resolve(strict=False)) != path:
            raise ValueError("frozen provenance input paths must be resolved")
        if (
            type(digest) is not str
            or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest)
        ):
            raise ValueError("frozen provenance input hashes must be SHA-256")
        frozen[path] = digest
    return dict(sorted(frozen.items()))


def _dependencies() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "pycosat": pycosat.__version__,
        "picosat_backend": "bundled with pycosat",
    }


def _runtime_context() -> dict[str, object]:
    environment_names = (
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "PATH",
        "PYTHONHASHSEED",
        "TZ",
    )
    environment = {
        name: os.environ.get(name)
        for name in environment_names
    }

    def normalize_limit(value: int) -> int | str:
        if value == resource.RLIM_INFINITY or value < 0:
            return "infinity"
        return int(value)

    resource_limits: dict[str, dict[str, int | str]] = {}
    for name in (
        "RLIMIT_AS",
        "RLIMIT_CPU",
        "RLIMIT_DATA",
        "RLIMIT_FSIZE",
        "RLIMIT_NOFILE",
        "RLIMIT_NPROC",
        "RLIMIT_STACK",
    ):
        identifier = getattr(resource, name, None)
        if identifier is None:
            continue
        soft, hard = resource.getrlimit(identifier)
        resource_limits[name] = {
            "soft": normalize_limit(soft),
            "hard": normalize_limit(hard),
        }
    return {
        "environment": environment,
        "resource_limits": resource_limits,
    }


def _master_history(result: object) -> dict:
    return {
        "master_status": getattr(result, "status"),
        "master_elapsed_seconds": getattr(result, "elapsed_seconds"),
        "master_num_variables": getattr(result, "num_variables"),
        "master_num_clauses": getattr(result, "num_clauses"),
        "master_blocker_count": getattr(result, "blocker_count"),
        "master_backend": getattr(result, "backend"),
        "master_backend_version": getattr(result, "backend_version"),
        "master_is_mathematical_certificate": getattr(
            result,
            "is_mathematical_certificate",
        ),
    }


def _cell_sat_history(result: object, witness: Position | None) -> dict:
    return {
        "cell_sat_status": getattr(result, "status"),
        "cell_sat_witness": list(witness) if witness is not None else None,
        "cell_sat_witness_columns": (
            list(witness) if witness is not None else None
        ),
        "cell_sat_decisions": getattr(result, "decisions"),
        "cell_sat_propagations": getattr(result, "propagations"),
        "cell_sat_proof_clauses": getattr(result, "proof_clauses"),
        "cell_sat_proof_verified": getattr(result, "proof_verified"),
        "cell_sat_elapsed_seconds": getattr(result, "elapsed_seconds"),
    }


def run_sat_batch_cegis(
    *,
    initial_blocker_square: Sequence[Sequence[int]],
    expected_initial_count: int,
    batch_size: int,
    max_blockers: int,
    max_iterations: int,
    selection_seed: int,
    prop_limit: int | None = None,
    provenance_command: Sequence[str] | None = None,
    provenance_input_files: Sequence[str | Path] = (),
    provenance_input_hashes: Mapping[str, str] | None = None,
) -> SatBatchCegisResult:
    """Run exact batched blocker generation from a reduced SAT master."""

    expected_initial_count = _positive_int(
        "expected_initial_count",
        expected_initial_count,
    )
    batch_size = _positive_int("batch_size", batch_size)
    max_blockers = _positive_int("max_blockers", max_blockers)
    max_iterations = _positive_int("max_iterations", max_iterations)
    selection_seed = _positive_int("selection_seed", selection_seed)
    if prop_limit is not None:
        prop_limit = _positive_int("prop_limit", prop_limit)
    command, input_files = _validate_provenance_arguments(
        provenance_command,
        provenance_input_files,
    )
    frozen_input_hashes = _validate_frozen_input_hashes(
        provenance_input_hashes
    )
    if frozen_input_hashes is not None and input_files:
        raise ValueError(
            "use provenance_input_files or provenance_input_hashes, not both"
        )

    initial_square = require_latin(initial_blocker_square)
    order = len(initial_square)
    expected_axis = tuple(range(order))
    if (
        initial_square[0] != expected_axis
        or tuple(row[0] for row in initial_square) != expected_axis
    ):
        raise ValueError("initial_blocker_square must be reduced")

    configuration = {
        "order": order,
        "expected_initial_count": expected_initial_count,
        "batch_size": batch_size,
        "max_blockers": max_blockers,
        "max_iterations": max_iterations,
        "selection_seed": selection_seed,
        "prop_limit": prop_limit,
        "historical_reference_count": 778,
    }
    dependencies = _dependencies()
    provenance = build_provenance(
        command=command,
        source_files=_source_files(),
        input_files=input_files,
    )
    if frozen_input_hashes is not None:
        provenance["inputs"] = frozen_input_hashes
    provenance.update(_runtime_context())
    provenance["invocation"] = (
        "python-api" if provenance_command is None else "cli"
    )
    provenance["api_configuration"] = configuration
    provenance["dependencies"] = dependencies

    enumerated_initial = enumerate_transversal_positions(initial_square)
    initial_blockers = stable_unique_positions(order, enumerated_initial)
    if initial_blockers != enumerated_initial:
        raise AssertionError(
            "initial enumerator did not return unique concrete positions"
        )
    if initial_blockers != tuple(sorted(initial_blockers)):
        raise AssertionError(
            "initial enumerator did not return lexicographic positions"
        )
    initial_dp_count = count_transversals(initial_square)
    if (
        len(initial_blockers) != expected_initial_count
        or initial_dp_count != expected_initial_count
    ):
        raise ValueError(
            "expected_initial_count disagrees with concrete enumeration "
            f"({len(initial_blockers)}) or independent aggregate DP "
            f"({initial_dp_count})"
        )
    if max_blockers < len(initial_blockers):
        raise ValueError(
            "max_blockers must be at least expected_initial_count"
        )

    blockers = list(initial_blockers)
    blocker_set = set(initial_blockers)
    history: list[dict] = []
    best_square: Square | None = None
    best_count: int | None = None
    completed_iterations = 0
    status = "ITERATION_LIMIT"
    started = time.perf_counter()

    while True:
        if len(blockers) >= max_blockers:
            status = "BLOCKER_LIMIT"
            break
        if completed_iterations >= max_iterations:
            status = "ITERATION_LIMIT"
            break

        current_selection_seed = selection_seed + completed_iterations
        cnf = build_sat_master_cnf(order, tuple(blockers))
        master = solve_sat_master(cnf, prop_limit=prop_limit)
        if master.is_mathematical_certificate is not False:
            raise AssertionError("SAT master result overclaimed a certificate")
        base_entry = {
            "iteration": completed_iterations + 1,
            "blockers_before": len(blockers),
            "selection_seed": current_selection_seed,
            **_master_history(master),
        }

        if master.status != "SAT":
            if master.status == "UNSAT":
                backend_status = "BACKEND_UNSAT"
            elif master.status == "UNKNOWN":
                backend_status = "BACKEND_UNKNOWN"
            else:
                raise AssertionError(
                    f"unexpected SAT master status: {master.status!r}"
                )
            history.append(
                {
                    **base_entry,
                    "candidate_sha256": None,
                    "exact_transversal_count": None,
                    "enumerated_transversal_count": None,
                    "old_blocker_overlap": None,
                    "fresh_blockers_discovered": 0,
                    "blockers_added": 0,
                    "blockers_deferred": 0,
                    "blockers_after": len(blockers),
                    "cell_sat_status": None,
                    "cell_sat_witness": None,
                    "cell_sat_witness_columns": None,
                    "cell_sat_decisions": None,
                    "cell_sat_propagations": None,
                    "cell_sat_proof_clauses": None,
                    "cell_sat_proof_verified": None,
                    "cell_sat_elapsed_seconds": None,
                    "zero_certificate_gate": None,
                    "improves_historical_778": None,
                    "stop_reason": backend_status,
                }
            )
            status = backend_status
            break

        if master.square is None:
            raise AssertionError("SAT master result did not contain a square")
        try:
            square = require_latin(master.square)
        except ValueError as exc:
            raise AssertionError(
                "SAT master candidate failed Latin validation"
            ) from exc
        if (
            square[0] != expected_axis
            or tuple(row[0] for row in square) != expected_axis
        ):
            raise AssertionError(
                "SAT master candidate failed reduced validation"
            )

        exact_count = count_transversals(square)
        positions = enumerate_transversal_positions(square)
        normalized_positions = stable_unique_positions(order, positions)
        if normalized_positions != positions:
            raise AssertionError(
                "candidate enumerator did not return unique positions"
            )
        if normalized_positions != tuple(sorted(normalized_positions)):
            raise AssertionError(
                "candidate enumerator did not return lexicographic positions"
            )
        if len(normalized_positions) != exact_count:
            raise AssertionError(
                "aggregate DP and enumeration disagree: "
                f"DP={exact_count}, enumeration={len(normalized_positions)}"
            )

        overlap = tuple(
            position
            for position in normalized_positions
            if position in blocker_set
        )
        if overlap:
            raise AssertionError(
                "old blocker overlap invariant failed: "
                f"{len(overlap)} candidate transversals were already blocked"
            )

        cell_sat = solve_transversal(square)
        witness: Position | None = None
        if exact_count == 0:
            if (
                cell_sat.status != "UNSAT"
                or cell_sat.columns is not None
                or cell_sat.proof_verified is not True
            ):
                raise AssertionError(
                    "zero aggregate DP and independent cell-SAT disagree"
                )
        else:
            if cell_sat.status != "SAT" or cell_sat.columns is None:
                raise AssertionError(
                    "positive aggregate DP and independent cell-SAT disagree"
                )
            try:
                witness = _position(order, cell_sat.columns)
            except ValueError as exc:
                raise AssertionError(
                    "malformed cell-SAT witness violated position invariant"
                ) from exc
            if not validate_witness(square, witness):
                raise AssertionError(
                    "positive aggregate DP and independent cell-SAT disagree"
                )
            if witness not in normalized_positions:
                raise AssertionError(
                    "cell-SAT witness does not occur in concrete enumeration"
                )

        candidate_hash = square_sha256(square)
        if best_count is None or exact_count < best_count:
            best_count = exact_count
            best_square = square
        entry = {
            **base_entry,
            "candidate_sha256": candidate_hash,
            "exact_transversal_count": exact_count,
            "enumerated_transversal_count": len(normalized_positions),
            "old_blocker_overlap": len(overlap),
            "improves_historical_778": exact_count < 778,
            **_cell_sat_history(cell_sat, witness),
        }

        if exact_count == 0:
            entry.update(
                {
                    "fresh_blockers_discovered": 0,
                    "blockers_added": 0,
                    "blockers_deferred": 0,
                    "blockers_after": len(blockers),
                    "zero_certificate_gate": {
                        "latin_validated": True,
                        "reduced_validated": True,
                        "aggregate_dp_zero": True,
                        "concrete_enumeration_empty": True,
                        "cell_sat_unsat": True,
                        "all_five_checks_passed": True,
                    },
                    "stop_reason": "ZERO_FOUND",
                }
            )
            history.append(entry)
            completed_iterations += 1
            status = "ZERO_FOUND"
            break

        selection_limit = min(
            len(normalized_positions),
            batch_size,
            max_blockers - len(blockers),
        )
        selected = select_position_batch(
            normalized_positions,
            limit=selection_limit,
            seed=current_selection_seed,
        )
        blockers.extend(selected)
        blocker_set.update(selected)
        next_completed_iterations = completed_iterations + 1
        stop_reason: str | None = None
        if len(blockers) >= max_blockers:
            stop_reason = "BLOCKER_LIMIT"
        elif next_completed_iterations >= max_iterations:
            stop_reason = "ITERATION_LIMIT"
        entry.update(
            {
                "fresh_blockers_discovered": len(normalized_positions),
                "blockers_added": len(selected),
                "blockers_deferred": len(normalized_positions) - len(selected),
                "blockers_after": len(blockers),
                "zero_certificate_gate": None,
                "stop_reason": stop_reason,
            }
        )
        history.append(entry)
        completed_iterations = next_completed_iterations
        if stop_reason is not None:
            status = stop_reason
            break

    elapsed = float(time.perf_counter() - started)
    if not math.isfinite(elapsed):
        raise AssertionError("run elapsed time must be finite")
    initial_hash = square_sha256(initial_square)
    provenance["initial_square_sha256"] = initial_hash
    provenance["initial_count"] = initial_dp_count
    return SatBatchCegisResult(
        order=order,
        expected_initial_count=expected_initial_count,
        initial_count=initial_dp_count,
        initial_square_sha256=initial_hash,
        batch_size=batch_size,
        max_blockers=max_blockers,
        max_iterations=max_iterations,
        selection_seed=selection_seed,
        prop_limit=prop_limit,
        historical_reference_count=778,
        completed_iterations=completed_iterations,
        status=status,
        best_count=best_count,
        best_square=best_square,
        initial_blockers=initial_blockers,
        blockers=tuple(blockers),
        history=tuple(history),
        elapsed_seconds=elapsed,
        dependencies=dependencies,
        configuration=configuration,
        provenance=provenance,
    )


def _unique_private_name(prefix: str) -> str:
    return f"{prefix}{secrets.token_hex(16)}"


def _open_output_target(path: Path) -> _OutputTarget:
    frozen = path.resolve(strict=False)
    frozen.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    flags |= getattr(os, "O_CLOEXEC", 0)
    parent_fd = os.open(frozen.parent, flags)
    identity = os.fstat(parent_fd)
    if not stat.S_ISDIR(identity.st_mode):
        os.close(parent_fd)
        raise ValueError("output parent handle is not a directory")
    return _OutputTarget(
        parent_fd=parent_fd,
        parent_path=frozen.parent,
        parent_device=identity.st_dev,
        parent_inode=identity.st_ino,
        name=frozen.name,
    )


def _preflight_output_targets(targets: tuple[_OutputTarget, _OutputTarget]) -> None:
    first, second = targets
    if (
        first.parent_device,
        first.parent_inode,
        first.name,
    ) == (
        second.parent_device,
        second.parent_inode,
        second.name,
    ):
        raise ValueError("output JSON and best-square targets must be different")
    for target in targets:
        if not target.name or target.name in {".", ".."}:
            raise ValueError("output target must have a leaf filename")
        try:
            os.stat(
                target.name,
                dir_fd=target.parent_fd,
                follow_symlinks=False,
            )
        except FileNotFoundError:
            continue
        raise FileExistsError(
            f"output target already exists in frozen parent: "
            f"{target.parent_path / target.name}"
        )


def _open_output_pair(
    paths: tuple[Path, Path],
) -> tuple[_OutputTarget, _OutputTarget]:
    """Open and validate both frozen parents without leaking a partial pair."""

    opened: list[_OutputTarget] = []
    try:
        for path in paths:
            opened.append(_open_output_target(path))
        targets = (opened[0], opened[1])
        _preflight_output_targets(targets)
        return targets
    except BaseException:
        for target in reversed(opened):
            os.close(target.parent_fd)
        raise


def _stage_output(
    target: _OutputTarget,
    text: str,
    encoding: str,
) -> _StagedOutput:
    encoded = text.encode(encoding)
    staged_name = _unique_private_name(".sat-batch-cegis-stage-")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(
        staged_name,
        flags,
        0o600,
        dir_fd=target.parent_fd,
    )
    identity = os.fstat(descriptor)
    output = _StagedOutput(
        target=target,
        staged_name=staged_name,
        descriptor=descriptor,
        device=identity.st_dev,
        inode=identity.st_ino,
    )
    try:
        offset = 0
        while offset < len(encoded):
            written = os.write(descriptor, encoded[offset:])
            if written <= 0:
                raise OSError("staged output write made no progress")
            offset += written
        os.fsync(descriptor)
    except BaseException:
        try:
            _cleanup_staged_output(output)
        finally:
            os.close(descriptor)
        raise
    return output


def _matches_staged_identity(
    output: _StagedOutput,
    identity: os.stat_result,
) -> bool:
    held_identity = os.fstat(output.descriptor)
    held = (held_identity.st_dev, held_identity.st_ino)
    expected = (output.device, output.inode)
    observed = (identity.st_dev, identity.st_ino)
    if held != expected:
        raise RuntimeError("held staged output identity changed unexpectedly")
    return observed == held


def _cleanup_staged_output(output: _StagedOutput) -> None:
    """Remove only the held stage inode; restore a replaced foreign leaf."""

    target = output.target
    quarantine = _unique_private_name(".sat-batch-cegis-stage-recovery-")
    try:
        os.replace(
            output.staged_name,
            quarantine,
            src_dir_fd=target.parent_fd,
            dst_dir_fd=target.parent_fd,
        )
    except FileNotFoundError:
        return

    quarantined_identity = os.stat(
        quarantine,
        dir_fd=target.parent_fd,
        follow_symlinks=False,
    )
    if _matches_staged_identity(output, quarantined_identity):
        os.unlink(quarantine, dir_fd=target.parent_fd)
        return

    try:
        os.link(
            quarantine,
            output.staged_name,
            src_dir_fd=target.parent_fd,
            dst_dir_fd=target.parent_fd,
            follow_symlinks=False,
        )
    except (OSError, TypeError, ValueError) as restore_error:
        raise RuntimeError(
            "foreign stage replacement could not be restored; preserved in "
            f"frozen parent inode {target.parent_device}:{target.parent_inode} "
            f"as {quarantine} (historical parent {target.parent_path}): "
            f"{restore_error}"
        ) from restore_error
    os.unlink(quarantine, dir_fd=target.parent_fd)


def _rollback_published_output(output: _StagedOutput) -> None:
    """Quarantine a final by directory FD, then remove only our inode."""

    target = output.target
    quarantine = _unique_private_name(".sat-batch-cegis-recovery-")
    try:
        os.replace(
            target.name,
            quarantine,
            src_dir_fd=target.parent_fd,
            dst_dir_fd=target.parent_fd,
        )
    except FileNotFoundError:
        return

    quarantined_identity = os.stat(
        quarantine,
        dir_fd=target.parent_fd,
        follow_symlinks=False,
    )
    if (quarantined_identity.st_dev, quarantined_identity.st_ino) == (
        output.device,
        output.inode,
    ):
        os.unlink(quarantine, dir_fd=target.parent_fd)
        return

    try:
        os.link(
            quarantine,
            target.name,
            src_dir_fd=target.parent_fd,
            dst_dir_fd=target.parent_fd,
            follow_symlinks=False,
        )
    except (OSError, TypeError, ValueError) as restore_error:
        raise RuntimeError(
            "foreign output could not be restored; preserved in frozen "
            f"parent inode {target.parent_device}:{target.parent_inode} as "
            f"{quarantine} (historical parent {target.parent_path}): "
            f"{restore_error}"
        ) from restore_error
    os.unlink(quarantine, dir_fd=target.parent_fd)


def _write_output_pair_exclusive(
    first_path: Path,
    first_text: str,
    first_encoding: str,
    second_path: Path,
    second_text: str,
    second_encoding: str,
) -> None:
    """Open two parent inode handles, then publish through those handles."""

    with ExitStack() as handles:
        targets = _open_output_pair((first_path, second_path))
        for target in targets:
            handles.callback(os.close, target.parent_fd)
        _write_output_pair_handles(
            (
                (targets[0], first_text, first_encoding),
                (targets[1], second_text, second_encoding),
            )
        )


def _write_output_pair_handles(
    specifications: tuple[
        tuple[_OutputTarget, str, str],
        tuple[_OutputTarget, str, str],
    ],
) -> None:
    """Stage and publish through already-open frozen parent handles."""

    staged_outputs: list[_StagedOutput] = []
    try:
        for target, text, encoding in specifications:
            staged_outputs.append(_stage_output(target, text, encoding))

        published: list[_StagedOutput] = []
        try:
            for output in staged_outputs:
                os.link(
                    output.staged_name,
                    output.target.name,
                    src_dir_fd=output.target.parent_fd,
                    dst_dir_fd=output.target.parent_fd,
                    follow_symlinks=False,
                )
                final_identity = os.stat(
                    output.target.name,
                    dir_fd=output.target.parent_fd,
                    follow_symlinks=False,
                )
                if not _matches_staged_identity(output, final_identity):
                    raise RuntimeError(
                        "published target does not match held stage identity"
                    )
                published.append(output)
        except (OSError, RuntimeError, TypeError, ValueError) as publish_error:
            for output in reversed(published):
                try:
                    _rollback_published_output(output)
                except (OSError, RuntimeError) as rollback_error:
                    raise rollback_error from publish_error
            raise
    finally:
        cleanup_error: BaseException | None = None
        for output in staged_outputs:
            try:
                _cleanup_staged_output(output)
            except BaseException as exc:
                if cleanup_error is None:
                    cleanup_error = exc
            finally:
                try:
                    os.close(output.descriptor)
                except OSError as exc:
                    if cleanup_error is None:
                        cleanup_error = exc
        if cleanup_error is not None:
            raise cleanup_error


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--initial-blocker-square", type=Path, required=True)
    parser.add_argument("--expected-initial-count", type=int, required=True)
    parser.add_argument("--batch-size", type=int, required=True)
    parser.add_argument("--max-blockers", type=int, required=True)
    parser.add_argument("--max-iterations", type=int, required=True)
    parser.add_argument("--selection-seed", type=int, required=True)
    parser.add_argument("--prop-limit", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--best-square", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(command_args)
    output_targets: tuple[_OutputTarget, _OutputTarget] | tuple[()] = ()
    try:
        preflight_new_outputs(
            input_paths=[args.initial_blocker_square],
            output_paths=[
                ("output JSON", args.output),
                ("best-square", args.best_square),
            ],
        )
        frozen_input_path = args.initial_blocker_square.resolve(strict=True)
        frozen_output_path = args.output.resolve(strict=False)
        frozen_best_path = args.best_square.resolve(strict=False)
        preflight_new_outputs(
            input_paths=[frozen_input_path],
            output_paths=[
                ("frozen output JSON", frozen_output_path),
                ("frozen best-square", frozen_best_path),
            ],
        )
        output_targets = _open_output_pair(
            (frozen_output_path, frozen_best_path)
        )
        input_bytes = frozen_input_path.read_bytes()
        initial_square = parse_square(input_bytes.decode("utf-8"))
        frozen_input_hash = hashlib.sha256(input_bytes).hexdigest()
        frozen_inputs = {
            str(frozen_input_path): frozen_input_hash,
        }
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            *command_args,
        ]
        result = run_sat_batch_cegis(
            initial_blocker_square=initial_square,
            expected_initial_count=args.expected_initial_count,
            batch_size=args.batch_size,
            max_blockers=args.max_blockers,
            max_iterations=args.max_iterations,
            selection_seed=args.selection_seed,
            prop_limit=args.prop_limit,
            provenance_command=command,
            provenance_input_files=(),
            provenance_input_hashes=frozen_inputs,
        )
        if result.provenance.get("inputs") != frozen_inputs:
            raise AssertionError("runner did not retain frozen input provenance")
        if result.best_square is None:
            best_sha256: str | None = None
            companion_kind = "no-checked-sat-candidate-marker"
            companion_text = "# NO CHECKED SAT CANDIDATE\n"
        else:
            best_sha256 = square_sha256(result.best_square)
            companion_kind = "canonical-square"
            companion_text = format_square(result.best_square)
        companion_bytes = companion_text.encode("ascii")
        companion_artifact = {
            "kind": companion_kind,
            "encoding": "ascii",
            "text": companion_text,
            "sha256": hashlib.sha256(companion_bytes).hexdigest(),
        }
        payload = _result_to_json(result)
        payload.update(
            {
                "schema": "ryser-exact-batched-sat-cegis-v1",
                "source_path": str(args.initial_blocker_square),
                "source_resolved_path": str(frozen_input_path),
                "source_sha256": square_sha256(initial_square),
                "best_sha256": best_sha256,
                "companion_artifact": companion_artifact,
                "is_mathematical_certificate": False,
                "backend_unsat_is_mathematical_certificate": False,
                "backend_unknown_is_mathematical_certificate": False,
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
        _write_output_pair_handles(
            (
                (output_targets[0], output_text, "utf-8"),
                (output_targets[1], companion_text, "ascii"),
            )
        )
    except (AssertionError, OSError, RuntimeError, TypeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        for target in output_targets:
            os.close(target.parent_fd)

    print(
        json.dumps(
            {
                "status": result.status,
                "completed_iterations": result.completed_iterations,
                "blockers": len(result.blockers),
                "best_count": result.best_count,
                "best_sha256": best_sha256,
                "elapsed_seconds": result.elapsed_seconds,
                "is_mathematical_certificate": False,
                "backend_unsat_is_mathematical_certificate": False,
                "backend_unknown_is_mathematical_certificate": False,
            },
            sort_keys=True,
            allow_nan=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
