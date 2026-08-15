from pathlib import Path

from provenance import build_artifact_manifest, build_provenance, sha256_file


def test_provenance_records_command_runtime_and_file_hashes(tmp_path: Path) -> None:
    source = tmp_path / "source.py"
    source.write_text("print('ok')\n", encoding="utf-8")
    input_file = tmp_path / "input.txt"
    input_file.write_text("data\n", encoding="utf-8")

    record = build_provenance(
        command=["python", "source.py", "--seed", "7"],
        source_files=[source],
        input_files=[input_file],
    )

    assert record["command"] == ["python", "source.py", "--seed", "7"]
    assert record["python"]["version"]
    assert record["python"]["executable"]
    assert record["sources"][str(source.resolve())] == sha256_file(source)
    assert record["inputs"][str(input_file.resolve())] == sha256_file(input_file)


def test_artifact_manifest_hashes_sources_and_outputs(tmp_path: Path) -> None:
    source = tmp_path / "source.py"
    source.write_text("x = 1\n", encoding="utf-8")
    artifact = tmp_path / "result.json"
    artifact.write_text('{"count": 68}\n', encoding="utf-8")
    manifest = build_artifact_manifest(
        source_files=[source],
        artifact_files=[artifact],
        commands=["python source.py"],
    )
    assert manifest["sources"][str(source.resolve())] == sha256_file(source)
    assert manifest["artifacts"][str(artifact.resolve())] == sha256_file(artifact)
    assert manifest["commands"] == ["python source.py"]
