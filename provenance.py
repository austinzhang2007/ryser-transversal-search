"""Runtime and SHA-256 provenance records for reproducible experiments."""

from __future__ import annotations

import hashlib
import argparse
import json
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def preflight_new_outputs(
    *,
    input_paths: Sequence[str | Path | None] = (),
    output_paths: Sequence[tuple[str, str | Path | None]],
) -> None:
    """Reject aliases and existing targets before an expensive CLI run."""

    resolved_inputs = {
        Path(raw_path).resolve()
        for raw_path in input_paths
        if raw_path is not None
    }
    outputs = [
        (label, Path(raw_path), Path(raw_path).resolve())
        for label, raw_path in output_paths
        if raw_path is not None
    ]
    for label, path, resolved in outputs:
        if resolved in resolved_inputs:
            raise ValueError(f"{label} output path aliases an input path: {path}")

    seen_outputs: dict[Path, str] = {}
    for label, _path, resolved in outputs:
        previous = seen_outputs.get(resolved)
        if previous is not None:
            raise ValueError(
                f"{previous} and {label} output paths must be different"
            )
        seen_outputs[resolved] = label

    for label, path, _resolved in outputs:
        if path.exists():
            raise FileExistsError(f"{label} target already exists: {path}")


def write_text_exclusive(
    path: str | Path,
    text: str,
    *,
    encoding: str,
) -> None:
    """Create a text artifact without ever truncating an existing file."""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding=encoding) as stream:
        stream.write(text)


def _hash_files(paths: Sequence[str | Path]) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw_path in paths:
        path = Path(raw_path).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"provenance file does not exist: {path}")
        result[str(path)] = sha256_file(path)
    return dict(sorted(result.items()))


def build_provenance(
    *,
    command: Sequence[str],
    source_files: Sequence[str | Path],
    input_files: Sequence[str | Path] = (),
) -> dict:
    return {
        "command": list(command),
        "working_directory": os.getcwd(),
        "python": {
            "executable": sys.executable,
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "compiler": platform.python_compiler(),
        },
        "platform": platform.platform(),
        "sources": _hash_files(source_files),
        "inputs": _hash_files(input_files),
    }


def build_artifact_manifest(
    *,
    source_files: Sequence[str | Path],
    artifact_files: Sequence[str | Path],
    commands: Sequence[str],
) -> dict:
    return {
        "schema": "ryser-artifact-manifest-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "python": {
            "executable": sys.executable,
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "compiler": platform.python_compiler(),
        },
        "platform": platform.platform(),
        "working_directory": os.getcwd(),
        "sources": _hash_files(source_files),
        "artifacts": _hash_files(artifact_files),
        "commands": list(commands),
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, action="append", default=[])
    parser.add_argument("--artifact", type=Path, action="append", default=[])
    parser.add_argument("--command", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.output.exists():
        print(f"ERROR: manifest target already exists: {args.output}")
        return 2
    try:
        manifest = build_artifact_manifest(
            source_files=args.source,
            artifact_files=args.artifact,
            commands=args.command,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(manifest, stream, indent=2, sort_keys=True)
            stream.write("\n")
    except OSError as exc:
        print(f"ERROR: {exc}")
        return 2
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
