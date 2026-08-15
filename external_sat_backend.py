#!/usr/bin/env python3
"""Pinned one-shot SAT solving with DRAT -> LRAT -> CakeML verification.

This module certifies only the exact frozen CNF.  It never promotes a backend
status, or even a formally checked fixed-CNF result, to a Ryser counterexample
certificate.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
import time
from typing import Literal, Mapping, Sequence

from sat_master import Clause, SatMasterCNF, build_sat_master_cnf


_SHA256_HEX = frozenset("0123456789abcdef")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def _require_sha256(name: str, value: object) -> str:
    if (
        type(value) is not str
        or len(value) != 64
        or any(character not in _SHA256_HEX for character in value)
    ):
        raise ValueError(f"{name} must be a lowercase SHA-256")
    return value


def _require_commit(name: str, value: object) -> str:
    if (
        type(value) is not str
        or len(value) != 40
        or any(character not in _SHA256_HEX for character in value)
    ):
        raise ValueError(f"{name} must be a full lowercase 40-hex commit")
    return value


def _require_positive_int(name: str, value: object) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive exact integer")
    return value


@dataclass(frozen=True, slots=True)
class ParsedDimacs:
    num_variables: int
    clauses: tuple[Clause, ...]
    literal_occurrences: int
    sha256: str


def _canonical_dimacs_from_parts(
    num_variables: int,
    clauses: tuple[Clause, ...],
) -> bytes:
    lines = [f"p cnf {num_variables} {len(clauses)}\n"]
    for clause in clauses:
        if clause:
            lines.append(" ".join(map(str, clause)) + " 0\n")
        else:
            lines.append("0\n")
    return "".join(lines).encode("ascii")


def canonical_dimacs(cnf: SatMasterCNF) -> bytes:
    """Serialize one exact Task-1 CNF in a unique comment-free DIMACS form."""

    if type(cnf) is not SatMasterCNF:
        raise ValueError("cnf must be an exact SatMasterCNF")
    expected = build_sat_master_cnf(cnf.order, cnf.positions)
    if cnf != expected:
        raise ValueError("cnf must equal the deterministic Task-1 clause stream")
    if type(cnf.num_variables) is not int or cnf.num_variables <= 0:
        raise ValueError("cnf.num_variables must be a positive exact integer")
    if type(cnf.clauses) is not tuple:
        raise ValueError("cnf.clauses must be a tuple")
    for clause in cnf.clauses:
        if type(clause) is not tuple or not clause:
            raise ValueError("Task-1 clauses must be nonempty tuples")
        seen: set[int] = set()
        for literal in clause:
            if (
                type(literal) is not int
                or literal == 0
                or abs(literal) > cnf.num_variables
            ):
                raise ValueError("CNF literal is outside the declared range")
            if literal in seen or -literal in seen:
                raise ValueError("CNF clause is duplicate or tautological")
            seen.add(literal)
    data = _canonical_dimacs_from_parts(cnf.num_variables, cnf.clauses)
    parsed = validate_dimacs_bytes(data)
    if parsed.clauses != cnf.clauses:
        raise AssertionError("canonical DIMACS round trip changed clauses")
    return data


def validate_dimacs_bytes(data: bytes) -> ParsedDimacs:
    """Strictly parse and require the project's canonical DIMACS encoding."""

    if type(data) is not bytes or not data:
        raise ValueError("DIMACS must be nonempty bytes")
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError("DIMACS must be ASCII") from exc
    if not text.endswith("\n") or "\r" in text:
        raise ValueError("DIMACS must use LF-terminated lines")
    lines = text.splitlines()
    if not lines:
        raise ValueError("DIMACS is empty")
    header = lines[0].split(" ")
    if len(header) != 4 or header[:2] != ["p", "cnf"]:
        raise ValueError("DIMACS header must be canonical 'p cnf V C'")
    try:
        num_variables = int(header[2])
        num_clauses = int(header[3])
    except ValueError as exc:
        raise ValueError("DIMACS counts must be decimal integers") from exc
    if num_variables <= 0 or num_clauses < 0:
        raise ValueError("DIMACS counts are outside the supported range")
    if str(num_variables) != header[2] or str(num_clauses) != header[3]:
        raise ValueError("DIMACS counts must use canonical decimals")
    if len(lines) != num_clauses + 1:
        raise ValueError("DIMACS clause count disagrees with its header")

    clauses: list[Clause] = []
    for line in lines[1:]:
        tokens = line.split(" ")
        if any(token == "" for token in tokens):
            raise ValueError("DIMACS clauses must use single spaces")
        if not tokens or tokens[-1] != "0" or "0" in tokens[:-1]:
            raise ValueError("every DIMACS clause must end in one zero")
        literals: list[int] = []
        seen: set[int] = set()
        for token in tokens[:-1]:
            try:
                literal = int(token)
            except ValueError as exc:
                raise ValueError("DIMACS literal is not an integer") from exc
            if (
                literal == 0
                or abs(literal) > num_variables
                or str(literal) != token
            ):
                raise ValueError("DIMACS literal is noncanonical or out of range")
            if literal in seen or -literal in seen:
                raise ValueError("DIMACS clause is duplicate or tautological")
            seen.add(literal)
            literals.append(literal)
        clauses.append(tuple(literals))
    normalized = tuple(clauses)
    if _canonical_dimacs_from_parts(num_variables, normalized) != data:
        raise ValueError("DIMACS bytes are not canonical")
    return ParsedDimacs(
        num_variables=num_variables,
        clauses=normalized,
        literal_occurrences=sum(map(len, normalized)),
        sha256=_sha256_bytes(data),
    )


@dataclass(frozen=True, slots=True)
class ToolIdentity:
    name: str
    executable: Path
    expected_sha256: str
    source_url: str
    source_commit: str
    source_archive_sha256: str

    def __post_init__(self) -> None:
        if type(self.name) is not str or not self.name:
            raise ValueError("tool name must be a nonempty string")
        if not isinstance(self.executable, Path):
            raise ValueError("tool executable must be a pathlib.Path")
        if not self.executable.is_absolute():
            raise ValueError("tool executable path must be absolute")
        _require_sha256("expected_sha256", self.expected_sha256)
        _require_sha256("source_archive_sha256", self.source_archive_sha256)
        _require_commit("source_commit", self.source_commit)
        if (
            type(self.source_url) is not str
            or not self.source_url.startswith("https://")
        ):
            raise ValueError("source_url must be an HTTPS URL")


@dataclass(frozen=True, slots=True)
class ExternalProofToolchain:
    solver: ToolIdentity
    drat_trim: ToolIdentity
    cake_lpr: ToolIdentity
    cake_heap_mb: int
    cake_stack_mb: int

    def __post_init__(self) -> None:
        if type(self.solver) is not ToolIdentity:
            raise ValueError("solver must be an exact ToolIdentity")
        if type(self.drat_trim) is not ToolIdentity:
            raise ValueError("drat_trim must be an exact ToolIdentity")
        if type(self.cake_lpr) is not ToolIdentity:
            raise ValueError("cake_lpr must be an exact ToolIdentity")
        _require_positive_int("cake_heap_mb", self.cake_heap_mb)
        _require_positive_int("cake_stack_mb", self.cake_stack_mb)


@dataclass(frozen=True, slots=True)
class ProofCheckResult:
    drat_exit_code: int
    cake_lpr_exit_code: int | None
    drat_checked: bool
    lrat_formally_checked: bool
    fixed_cnf_unsat_certified: bool
    is_ryser_counterexample_certificate: bool


@dataclass(frozen=True, slots=True)
class FormalLratCheckResult:
    certificate_dir: Path
    cnf_sha256: str
    lrat_sha256: str
    cake_lpr_exit_code: int
    lrat_formally_checked: bool
    fixed_cnf_unsat_certified: bool
    validation_error: str | None
    is_ryser_counterexample_certificate: bool = False

    def __post_init__(self) -> None:
        if self.is_ryser_counterexample_certificate is not False:
            raise ValueError("an LRAT check cannot certify a Ryser counterexample")
        if self.fixed_cnf_unsat_certified != self.lrat_formally_checked:
            raise ValueError("formal LRAT certificate flags are inconsistent")
        if self.lrat_formally_checked:
            if self.validation_error is not None:
                raise ValueError("a verified LRAT cannot retain an error")
        elif type(self.validation_error) is not str or not self.validation_error:
            raise ValueError("a rejected LRAT check must retain an error")


ExternalStatus = Literal[
    "SAT_VALIDATED",
    "UNSAT_FORMALLY_VERIFIED",
    "UNSAT_UNCHECKED",
    "BACKEND_INVALID",
    "BACKEND_INCONCLUSIVE",
]


@dataclass(frozen=True, slots=True)
class ExternalSatResult:
    status: ExternalStatus
    certificate_dir: Path
    cnf_sha256: str
    solver_exit_code: int
    model: tuple[int, ...] | None
    model_validated: bool
    validation_error: str | None
    drat_checked: bool
    lrat_formally_checked: bool
    fixed_cnf_unsat_certified: bool
    backend_unsat_is_mathematical_certificate: bool
    is_ryser_counterexample_certificate: bool

    def __post_init__(self) -> None:
        if self.backend_unsat_is_mathematical_certificate is not False:
            raise ValueError("a solver UNSAT status is never a certificate")
        if self.is_ryser_counterexample_certificate is not False:
            raise ValueError("this backend cannot certify a Ryser counterexample")
        if self.status in {"SAT_VALIDATED", "UNSAT_FORMALLY_VERIFIED"}:
            if self.validation_error is not None:
                raise ValueError("validated statuses cannot retain an error")
        elif type(self.validation_error) is not str or not self.validation_error:
            raise ValueError("nonvalidated statuses must retain a rejection reason")
        if self.fixed_cnf_unsat_certified != (
            self.status == "UNSAT_FORMALLY_VERIFIED"
            and self.drat_checked
            and self.lrat_formally_checked
        ):
            raise ValueError("fixed-CNF certificate flags are inconsistent")


def _validate_tool(identity: ToolIdentity) -> dict[str, object]:
    path = identity.executable
    try:
        info = path.lstat()
    except FileNotFoundError as exc:
        raise ValueError(f"tool executable is missing: {path}") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise ValueError(f"tool executable must be a regular non-symlink: {path}")
    if not os.access(path, os.X_OK):
        raise ValueError(f"tool executable is not executable: {path}")
    actual = _sha256_file(path)
    if actual != identity.expected_sha256:
        raise ValueError(
            f"{identity.name} SHA-256 mismatch: expected "
            f"{identity.expected_sha256}, got {actual}"
        )
    return {
        "name": identity.name,
        "executable": str(path),
        "binary_sha256": actual,
        "binary_bytes": info.st_size,
        "source_url": identity.source_url,
        "source_commit": identity.source_commit,
        "source_archive_sha256": identity.source_archive_sha256,
    }


def _validate_toolchain(toolchain: ExternalProofToolchain) -> dict[str, object]:
    if type(toolchain) is not ExternalProofToolchain:
        raise ValueError("toolchain must be an exact ExternalProofToolchain")
    return {
        "solver": _validate_tool(toolchain.solver),
        "drat_trim": _validate_tool(toolchain.drat_trim),
        "cake_lpr": _validate_tool(toolchain.cake_lpr),
        "cake_heap_mb": toolchain.cake_heap_mb,
        "cake_stack_mb": toolchain.cake_stack_mb,
    }


def _environment() -> dict[str, str]:
    return {
        "LANG": "C",
        "LC_ALL": "C",
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "TZ": "UTC",
    }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run_process(
    argv: list[str],
    *,
    cwd: Path,
    timeout_seconds: float | None = None,
) -> tuple[subprocess.CompletedProcess[bytes], dict[str, object]]:
    if timeout_seconds is not None and (
        type(timeout_seconds) is not float
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0.0
    ):
        raise ValueError("timeout_seconds must be a positive finite float or None")
    started_utc = _utc_now()
    started = time.perf_counter()
    timed_out = False
    try:
        completed = subprocess.run(
            argv,
            cwd=cwd,
            env=_environment(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = exc.stdout if isinstance(exc.stdout, bytes) else b""
        stderr = exc.stderr if isinstance(exc.stderr, bytes) else b""
        completed = subprocess.CompletedProcess(argv, -9, stdout, stderr)
    elapsed = float(time.perf_counter() - started)
    if not math.isfinite(elapsed) or elapsed < 0.0:
        raise RuntimeError("process elapsed time is invalid")
    record = {
        "argv": argv,
        "cwd": str(cwd),
        "environment": _environment(),
        "started_utc": started_utc,
        "ended_utc": _utc_now(),
        "elapsed_seconds": elapsed,
        "exit_code": None if timed_out else completed.returncode,
        "timed_out": timed_out,
        "stdout_sha256": _sha256_bytes(completed.stdout),
        "stderr_sha256": _sha256_bytes(completed.stderr),
    }
    return completed, record


def _write_exclusive(path: Path, data: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _file_record(path: Path) -> dict[str, object]:
    return {
        "sha256": _sha256_file(path),
        "bytes": path.stat().st_size,
    }


def _producer_source_hashes() -> dict[str, str]:
    module_dir = Path(__file__).resolve().parent
    paths = (
        Path(__file__).resolve(),
        module_dir / "sat_master.py",
        module_dir / "latin_verifier.py",
    )
    return {
        str(path): _sha256_file(path)
        for path in paths
    }


def _normalized_producer_paths(
    producer_files: Sequence[Path],
) -> tuple[Path, ...]:
    try:
        supplied = tuple(producer_files)
    except TypeError as exc:
        raise ValueError("producer_files must be a sequence of paths") from exc
    paths = (Path(__file__).resolve(), *supplied)
    normalized: list[Path] = []
    seen: set[Path] = set()
    for raw_path in paths:
        if not isinstance(raw_path, Path):
            raise ValueError("producer_files must contain pathlib.Path values")
        path = raw_path.resolve()
        try:
            info = path.lstat()
        except FileNotFoundError as exc:
            raise ValueError(f"producer source is missing: {path}") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise ValueError(f"producer source must be a regular file: {path}")
        if path not in seen:
            seen.add(path)
            normalized.append(path)
    return tuple(normalized)


def _source_hashes(paths: Sequence[Path]) -> dict[str, str]:
    return {str(path): _sha256_file(path) for path in paths}


def _normalized_claim_metadata(
    claim_metadata: Mapping[str, object] | None,
) -> dict[str, object]:
    if claim_metadata is None:
        return {}
    try:
        raw = dict(claim_metadata)
    except (TypeError, ValueError) as exc:
        raise ValueError("claim_metadata must be a JSON object") from exc
    if any(type(key) is not str for key in raw):
        raise ValueError("claim_metadata keys must be strings")
    try:
        encoded = json.dumps(raw, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("claim_metadata must be finite JSON data") from exc
    normalized = json.loads(encoded)
    if not isinstance(normalized, dict):
        raise ValueError("claim_metadata must be a JSON object")
    return normalized


def _runtime_metadata() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "machine": platform.machine(),
    }


def _status_lines(stdout: bytes) -> tuple[str, ...]:
    try:
        text = stdout.decode("utf-8")
    except UnicodeDecodeError:
        return ()
    return tuple(line for line in text.splitlines() if line.startswith("s "))


def _validated_model(stdout: bytes, parsed: ParsedDimacs) -> tuple[int, ...]:
    try:
        text = stdout.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("solver SAT output must be UTF-8") from exc
    if _status_lines(stdout) != ("s SATISFIABLE",):
        raise ValueError("solver did not emit exactly one SAT status line")
    assignments: dict[int, bool] = {}
    saw_model = False
    for line in text.splitlines():
        if not line.startswith("v"):
            continue
        if line != "v" and not line.startswith("v "):
            raise ValueError("malformed solver model line")
        saw_model = True
        for token in line[1:].split():
            try:
                literal = int(token)
            except ValueError as exc:
                raise ValueError("solver model literal is not an integer") from exc
            if literal == 0:
                continue
            variable = abs(literal)
            if variable > parsed.num_variables or variable in assignments:
                raise ValueError("solver model assignment is duplicate or out of range")
            assignments[variable] = literal > 0
    if not saw_model or set(assignments) != set(
        range(1, parsed.num_variables + 1)
    ):
        raise ValueError("solver model must assign every declared variable exactly once")
    if not all(
        any(assignments[abs(literal)] == (literal > 0) for literal in clause)
        for clause in parsed.clauses
    ):
        raise ValueError("solver model does not satisfy every frozen clause")
    return tuple(
        variable if assignments[variable] else -variable
        for variable in range(1, parsed.num_variables + 1)
    )


def _verify_chain_in_directory(
    *,
    cnf_path: Path,
    drat_path: Path,
    output_dir: Path,
    toolchain: ExternalProofToolchain,
    timeout_seconds: float | None = None,
) -> tuple[ProofCheckResult, dict[str, object]]:
    lrat_path = output_dir / "master.lrat"
    drat_argv = [
        str(toolchain.drat_trim.executable),
        str(cnf_path),
        str(drat_path),
        "-I",
        "-L",
        str(lrat_path),
    ]
    drat, drat_record = _run_process(
        drat_argv,
        cwd=output_dir,
        timeout_seconds=timeout_seconds,
    )
    _write_exclusive(output_dir / "drat_trim.stdout", drat.stdout)
    _write_exclusive(output_dir / "drat_trim.stderr", drat.stderr)
    drat_checked = (
        drat.returncode == 0
        and "s VERIFIED" in _status_lines(drat.stdout)
        and lrat_path.is_file()
        and lrat_path.stat().st_size > 0
    )
    cake_record: dict[str, object] | None = None
    cake_exit: int | None = None
    formally_checked = False
    if drat_checked:
        cake_argv = [
            str(toolchain.cake_lpr.executable),
            f"--CML_HEAP_SIZE={toolchain.cake_heap_mb}",
            f"--CML_STACK_SIZE={toolchain.cake_stack_mb}",
            str(cnf_path),
            str(lrat_path),
        ]
        cake, cake_record = _run_process(
            cake_argv,
            cwd=output_dir,
            timeout_seconds=timeout_seconds,
        )
        cake_exit = cake.returncode
        _write_exclusive(output_dir / "cake_lpr.stdout", cake.stdout)
        _write_exclusive(output_dir / "cake_lpr.stderr", cake.stderr)
        formally_checked = (
            cake.returncode == 0
            and cake.stdout == b"s VERIFIED UNSAT\n"
            and cake.stderr == b""
        )
    result = ProofCheckResult(
        drat_exit_code=drat.returncode,
        cake_lpr_exit_code=cake_exit,
        drat_checked=drat_checked,
        lrat_formally_checked=formally_checked,
        fixed_cnf_unsat_certified=drat_checked and formally_checked,
        is_ryser_counterexample_certificate=False,
    )
    return result, {"drat_trim": drat_record, "cake_lpr": cake_record}


def verify_unsat_proof_chain(
    *,
    cnf_path: Path,
    drat_path: Path,
    output_dir: Path,
    toolchain: ExternalProofToolchain,
    timeout_seconds: float | None = None,
) -> ProofCheckResult:
    """Independently check an existing ASCII DRAT and its generated LRAT."""

    _validate_toolchain(toolchain)
    producer_sources = _producer_source_hashes()
    for name, path in (("cnf_path", cnf_path), ("drat_path", drat_path)):
        if not isinstance(path, Path) or not path.is_absolute() or not path.is_file():
            raise ValueError(f"{name} must be an absolute existing file")
    cnf_bytes = cnf_path.read_bytes()
    validate_dimacs_bytes(cnf_bytes)
    drat_bytes = drat_path.read_bytes()
    if not drat_bytes:
        raise ValueError("drat_path must be nonempty")
    if not isinstance(output_dir, Path) or not output_dir.is_absolute():
        raise ValueError("output_dir must be an absolute pathlib.Path")
    if output_dir.exists():
        raise FileExistsError(output_dir)
    output_dir.mkdir()
    frozen_cnf_path = output_dir / "master.cnf"
    frozen_drat_path = output_dir / "solver.drat"
    _write_exclusive(frozen_cnf_path, cnf_bytes)
    _write_exclusive(frozen_drat_path, drat_bytes)
    result, records = _verify_chain_in_directory(
        cnf_path=frozen_cnf_path,
        drat_path=frozen_drat_path,
        output_dir=output_dir,
        toolchain=toolchain,
        timeout_seconds=timeout_seconds,
    )
    evidence = {
        "schema": "ryser-external-proof-check-v1",
        "cnf": _file_record(frozen_cnf_path),
        "drat": _file_record(frozen_drat_path),
        "source_cnf_path": str(cnf_path),
        "source_drat_path": str(drat_path),
        "processes": records,
        "producer_sources": producer_sources,
        "runtime": _runtime_metadata(),
        "drat_checked": result.drat_checked,
        "lrat_formally_checked": result.lrat_formally_checked,
        "fixed_cnf_unsat_certified": result.fixed_cnf_unsat_certified,
        "is_ryser_counterexample_certificate": False,
    }
    _write_exclusive(
        output_dir / "proof_check.json",
        (json.dumps(evidence, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    return result


def _files_manifest(directory: Path) -> dict[str, dict[str, object]]:
    return {
        path.name: _file_record(path)
        for path in sorted(directory.iterdir(), key=lambda candidate: candidate.name)
        if path.is_file() and path.name != "manifest.json"
    }


def verify_existing_lrat_formally(
    *,
    cnf_path: Path,
    lrat_path: Path,
    output_dir: Path,
    toolchain: ExternalProofToolchain,
    producer_files: Sequence[Path],
    timeout_seconds: float | None = None,
) -> FormalLratCheckResult:
    """Formally check an existing LRAT without copying or regenerating it."""

    tool_metadata = _validate_toolchain(toolchain)
    producer_paths = _normalized_producer_paths(producer_files)
    producer_sources = _source_hashes(producer_paths)
    for name, path in (("cnf_path", cnf_path), ("lrat_path", lrat_path)):
        if not isinstance(path, Path) or not path.is_absolute():
            raise ValueError(f"{name} must be an absolute pathlib.Path")
        try:
            info = path.lstat()
        except FileNotFoundError as exc:
            raise ValueError(f"{name} must exist") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise ValueError(f"{name} must be a regular non-symlink file")
        if info.st_size <= 0:
            raise ValueError(f"{name} must be nonempty")
    cnf_data = cnf_path.read_bytes()
    parsed = validate_dimacs_bytes(cnf_data)
    cnf_record = _file_record(cnf_path)
    lrat_record = _file_record(lrat_path)
    if cnf_record["sha256"] != parsed.sha256:
        raise AssertionError("canonical CNF hash changed while recording it")
    if not isinstance(output_dir, Path) or not output_dir.is_absolute():
        raise ValueError("output_dir must be an absolute pathlib.Path")
    if output_dir.exists():
        raise FileExistsError(output_dir)
    if not output_dir.parent.is_dir():
        raise ValueError("output_dir parent must already exist")
    output_dir.mkdir()

    argv = [
        str(toolchain.cake_lpr.executable),
        f"--CML_HEAP_SIZE={toolchain.cake_heap_mb}",
        f"--CML_STACK_SIZE={toolchain.cake_stack_mb}",
        str(cnf_path),
        str(lrat_path),
    ]
    cake, process = _run_process(
        argv,
        cwd=output_dir,
        timeout_seconds=timeout_seconds,
    )
    _write_exclusive(output_dir / "cake_lpr.stdout", cake.stdout)
    _write_exclusive(output_dir / "cake_lpr.stderr", cake.stderr)
    formally_checked = (
        cake.returncode == 0
        and cake.stdout == b"s VERIFIED UNSAT\n"
        and cake.stderr == b""
    )
    validation_error = None
    if not formally_checked:
        validation_error = (
            "CakeML did not accept the frozen CNF/LRAT pair with exact output"
        )
    if _source_hashes(producer_paths) != producer_sources:
        formally_checked = False
        validation_error = "producer source changed during the formal LRAT check"

    evidence = {
        "schema": "ryser-external-lrat-check-v1",
        "created_utc": _utc_now(),
        "cnf": cnf_record,
        "lrat": lrat_record,
        "source_cnf_path": str(cnf_path),
        "source_lrat_path": str(lrat_path),
        "toolchain": tool_metadata,
        "producer_sources": producer_sources,
        "runtime": _runtime_metadata(),
        "processes": {"cake_lpr": process},
        "validation_error": validation_error,
        "lrat_formally_checked": formally_checked,
        "fixed_cnf_unsat_certified": formally_checked,
        "is_ryser_counterexample_certificate": False,
        "files": _files_manifest(output_dir),
    }
    _write_exclusive(
        output_dir / "formal_lrat_check.json",
        (json.dumps(evidence, indent=2, sort_keys=True, allow_nan=False) + "\n").encode(
            "utf-8"
        ),
    )
    return FormalLratCheckResult(
        certificate_dir=output_dir,
        cnf_sha256=parsed.sha256,
        lrat_sha256=str(lrat_record["sha256"]),
        cake_lpr_exit_code=cake.returncode,
        lrat_formally_checked=formally_checked,
        fixed_cnf_unsat_certified=formally_checked,
        validation_error=validation_error,
    )


def _run_external_canonical_data(
    data: bytes,
    *,
    certificate_dir: Path,
    toolchain: ExternalProofToolchain,
    producer_paths: tuple[Path, ...],
    schema: str,
    claim_scope: str,
    claim_metadata: dict[str, object],
    formal_unsat: bool,
    solver_seed: int | None,
    solver_phase: bool | None,
    timeout_seconds: float | None,
) -> ExternalSatResult:
    """Run the pinned chain after producer-specific canonical construction."""

    parsed = validate_dimacs_bytes(data)
    tool_metadata = _validate_toolchain(toolchain)
    producer_sources = _source_hashes(producer_paths)
    if not isinstance(certificate_dir, Path) or not certificate_dir.is_absolute():
        raise ValueError("certificate_dir must be an absolute pathlib.Path")
    if certificate_dir.exists():
        raise FileExistsError(certificate_dir)
    if not certificate_dir.parent.is_dir():
        raise ValueError("certificate_dir parent must already exist")
    certificate_dir.mkdir()
    cnf_path = certificate_dir / "master.cnf"
    proof_path = certificate_dir / "solver.drat"
    _write_exclusive(cnf_path, data)

    if type(formal_unsat) is not bool:
        raise ValueError("formal_unsat must be an exact bool")
    if solver_seed is not None and (
        type(solver_seed) is not int or solver_seed < 0
    ):
        raise ValueError("solver_seed must be a nonnegative exact integer or None")
    if solver_phase is not None and type(solver_phase) is not bool:
        raise ValueError("solver_phase must be an exact bool or None")
    solver_argv = [
        str(toolchain.solver.executable),
        "--no-binary",
    ]
    if solver_seed is not None:
        solver_argv.append(f"--seed={solver_seed}")
    if solver_phase is not None:
        solver_argv.append(
            f"--phase={'true' if solver_phase else 'false'}"
        )
    solver_argv.append(str(cnf_path))
    if formal_unsat:
        solver_argv.append(str(proof_path))
    solver, solver_record = _run_process(
        solver_argv,
        cwd=certificate_dir,
        timeout_seconds=timeout_seconds,
    )
    _write_exclusive(certificate_dir / "solver.stdout", solver.stdout)
    _write_exclusive(certificate_dir / "solver.stderr", solver.stderr)

    status: ExternalStatus
    model: tuple[int, ...] | None = None
    model_validated = False
    validation_error: str | None = None
    check = ProofCheckResult(
        drat_exit_code=-1,
        cake_lpr_exit_code=None,
        drat_checked=False,
        lrat_formally_checked=False,
        fixed_cnf_unsat_certified=False,
        is_ryser_counterexample_certificate=False,
    )
    checker_records: dict[str, object] = {
        "drat_trim": None,
        "cake_lpr": None,
    }
    if solver_record["timed_out"] is True:
        status = "BACKEND_INCONCLUSIVE"
        validation_error = "solver timed out"
    elif solver.returncode == 10:
        try:
            model = _validated_model(solver.stdout, parsed)
        except ValueError as exc:
            status = "BACKEND_INVALID"
            validation_error = str(exc)
        else:
            status = "SAT_VALIDATED"
            model_validated = True
    elif solver.returncode == 20:
        if not formal_unsat and _status_lines(solver.stdout) == (
            "s UNSATISFIABLE",
        ):
            status = "UNSAT_UNCHECKED"
            validation_error = (
                "exploratory solver run did not request an UNSAT proof"
            )
        elif (
            _status_lines(solver.stdout) == ("s UNSATISFIABLE",)
            and proof_path.is_file()
            and proof_path.stat().st_size > 0
        ):
            check, checker_records = _verify_chain_in_directory(
                cnf_path=cnf_path,
                drat_path=proof_path,
                output_dir=certificate_dir,
                toolchain=toolchain,
                timeout_seconds=timeout_seconds,
            )
            status = (
                "UNSAT_FORMALLY_VERIFIED"
                if check.fixed_cnf_unsat_certified
                else "UNSAT_UNCHECKED"
            )
            if status == "UNSAT_UNCHECKED":
                validation_error = (
                    "UNSAT proof did not pass both DRAT and formal LRAT checks"
                )
        else:
            status = "UNSAT_UNCHECKED"
            validation_error = (
                "solver UNSAT output lacked an exact status or nonempty ASCII DRAT"
            )
    elif solver.returncode == 0:
        status = "BACKEND_INCONCLUSIVE"
        validation_error = "solver returned inconclusive exit code 0"
    else:
        status = "BACKEND_INVALID"
        validation_error = f"solver returned unexpected exit code {solver.returncode}"

    if _source_hashes(producer_paths) != producer_sources:
        status = "BACKEND_INVALID"
        validation_error = "producer source changed during the external run"
        model = None
        model_validated = False
        check = ProofCheckResult(
            drat_exit_code=check.drat_exit_code,
            cake_lpr_exit_code=check.cake_lpr_exit_code,
            drat_checked=False,
            lrat_formally_checked=False,
            fixed_cnf_unsat_certified=False,
            is_ryser_counterexample_certificate=False,
        )

    manifest = {
        "schema": schema,
        "created_utc": _utc_now(),
        "status": status,
        "claim_scope": claim_scope,
        "claim_status": f"{claim_scope.upper()}_{status}",
        "claim_metadata": claim_metadata,
        "unsat_proof_requested": formal_unsat,
        "solver_seed": solver_seed,
        "solver_phase": solver_phase,
        "cnf": {
            "sha256": parsed.sha256,
            "bytes": len(data),
            "num_variables": parsed.num_variables,
            "num_clauses": len(parsed.clauses),
            "literal_occurrences": parsed.literal_occurrences,
            "encoding": "canonical-comment-free-ascii-dimacs",
        },
        "toolchain": tool_metadata,
        "producer_sources": producer_sources,
        "runtime": _runtime_metadata(),
        "processes": {
            "solver": solver_record,
            **checker_records,
        },
        "solver_exit_code": solver.returncode,
        "model_validated": model_validated,
        "validation_error": validation_error,
        "model": list(model) if model is not None else None,
        "drat_checked": check.drat_checked,
        "lrat_formally_checked": check.lrat_formally_checked,
        "fixed_cnf_unsat_certified": check.fixed_cnf_unsat_certified,
        "backend_unsat_is_mathematical_certificate": False,
        "is_ryser_counterexample_certificate": False,
    }
    manifest["files"] = _files_manifest(certificate_dir)
    _write_exclusive(
        certificate_dir / "manifest.json",
        (json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n").encode(
            "utf-8"
        ),
    )
    return ExternalSatResult(
        status=status,
        certificate_dir=certificate_dir,
        cnf_sha256=parsed.sha256,
        solver_exit_code=solver.returncode,
        model=model,
        model_validated=model_validated,
        validation_error=validation_error,
        drat_checked=check.drat_checked,
        lrat_formally_checked=check.lrat_formally_checked,
        fixed_cnf_unsat_certified=check.fixed_cnf_unsat_certified,
        backend_unsat_is_mathematical_certificate=False,
        is_ryser_counterexample_certificate=False,
    )


def run_external_canonical_cnf(
    data: bytes,
    *,
    certificate_dir: Path,
    toolchain: ExternalProofToolchain,
    producer_files: Sequence[Path],
    claim_scope: str,
    claim_metadata: Mapping[str, object] | None = None,
    formal_unsat: bool = True,
    solver_seed: int | None = None,
    solver_phase: bool | None = None,
    timeout_seconds: float | None = None,
) -> ExternalSatResult:
    """Solve any producer-validated canonical CNF with the pinned toolchain.

    The producer is responsible for reconstructing its domain-specific clause
    stream before calling this function.  This entry point strictly reparses
    the bytes, freezes the named producer sources, and certifies only the fixed
    CNF represented by those bytes.
    """

    if (
        type(claim_scope) is not str
        or not claim_scope
        or any(
            character not in "abcdefghijklmnopqrstuvwxyz0123456789_"
            for character in claim_scope
        )
    ):
        raise ValueError("claim_scope must use lowercase letters, digits, or '_'")
    parsed = validate_dimacs_bytes(data)
    if solver_seed is not None and (
        type(solver_seed) is not int or solver_seed < 0
    ):
        raise ValueError("solver_seed must be a nonnegative exact integer or None")
    if solver_phase is not None and type(solver_phase) is not bool:
        raise ValueError("solver_phase must be an exact bool or None")
    if parsed.sha256 != _sha256_bytes(data):
        raise AssertionError("canonical CNF hash changed during validation")
    producer_paths = _normalized_producer_paths(producer_files)
    metadata = _normalized_claim_metadata(claim_metadata)
    return _run_external_canonical_data(
        data,
        certificate_dir=certificate_dir,
        toolchain=toolchain,
        producer_paths=producer_paths,
        schema="ryser-external-canonical-cnf-v1",
        claim_scope=claim_scope,
        claim_metadata=metadata,
        formal_unsat=formal_unsat,
        solver_seed=solver_seed,
        solver_phase=solver_phase,
        timeout_seconds=timeout_seconds,
    )


def run_external_sat_backend(
    cnf: SatMasterCNF,
    *,
    certificate_dir: Path,
    toolchain: ExternalProofToolchain,
) -> ExternalSatResult:
    """Solve one frozen Task-1 CNF and verify any UNSAT proof end to end."""

    data = canonical_dimacs(cnf)
    module_dir = Path(__file__).resolve().parent
    producer_paths = (
        Path(__file__).resolve(),
        module_dir / "sat_master.py",
        module_dir / "latin_verifier.py",
    )
    return _run_external_canonical_data(
        data,
        certificate_dir=certificate_dir,
        toolchain=toolchain,
        producer_paths=producer_paths,
        schema="ryser-external-sat-backend-v1",
        claim_scope="task1_master",
        claim_metadata={},
        formal_unsat=True,
        solver_seed=None,
        solver_phase=None,
        timeout_seconds=None,
    )
