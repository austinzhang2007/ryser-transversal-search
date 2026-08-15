from __future__ import annotations

from itertools import combinations
from pathlib import Path

import pytest

import baseline_experiments
import cegis_search
from latin_generators import cyclic_square
from latin_verifier import format_square
import latin_trade_search
import patternboost_search
import transversal_sat


def _square_file(tmp_path: Path) -> Path:
    path = tmp_path / "input.txt"
    path.write_text(format_square(cyclic_square(3)), encoding="ascii")
    return path


def _unexpected(*args: object, **kwargs: object) -> None:
    raise AssertionError("CLI performed expensive computation before preflight")


def _invoke(
    kind: str,
    input_path: Path,
    outputs: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> int:
    if kind == "patternboost":
        monkeypatch.setattr(patternboost_search, "run_patternboost", _unexpected)
        return patternboost_search.main(
            [
                str(input_path),
                "--seed",
                "1",
                "--steps",
                "0",
                "--output",
                str(outputs["output"]),
                "--best-square",
                str(outputs["best-square"]),
            ]
        )
    if kind == "trade":
        monkeypatch.setattr(latin_trade_search, "anneal", _unexpected)
        return latin_trade_search.main(
            [
                str(input_path),
                "--seed",
                "1",
                "--steps",
                "0",
                "--output",
                str(outputs["output"]),
                "--best-square",
                str(outputs["best-square"]),
            ]
        )
    if kind == "baseline":
        monkeypatch.setattr(
            baseline_experiments, "build_baseline_report", _unexpected
        )
        return baseline_experiments.main(
            [
                "--order",
                "3",
                "--random-samples",
                "0",
                "--literature",
                str(input_path),
                "--output",
                str(outputs["output"]),
            ]
        )
    if kind == "cegis":
        monkeypatch.setattr(cegis_search, "run_cegis", _unexpected)
        arguments = [
            "--order",
            "3",
            "--iterations",
            "0",
            "--output",
            str(outputs["output"]),
            "--best-square",
            str(outputs["best-square"]),
        ]
        for name in ("cnf", "proof"):
            if name in outputs:
                arguments.extend((f"--{name}", str(outputs[name])))
        return cegis_search.main(arguments)
    if kind == "sat":
        monkeypatch.setattr(transversal_sat, "encode_transversal_cnf", _unexpected)
        arguments = [str(input_path)]
        for name in ("cnf", "proof"):
            if name in outputs:
                arguments.extend((f"--{name}", str(outputs[name])))
        return transversal_sat.main(arguments)
    raise AssertionError(f"unknown test CLI {kind}")


@pytest.mark.parametrize(
    ("kind", "target_names"),
    [
        ("patternboost", ("output", "best-square")),
        ("trade", ("output", "best-square")),
        ("baseline", ("output",)),
        ("cegis", ("output", "best-square", "cnf", "proof")),
        ("sat", ("cnf", "proof")),
    ],
)
def test_cli_rejects_each_existing_output_before_computation(
    kind: str,
    target_names: tuple[str, ...],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _square_file(tmp_path)
    for existing_name in target_names:
        outputs = {
            name: tmp_path / f"{kind}-{name}.out" for name in target_names
        }
        outputs[existing_name].write_bytes(b"EXISTING\n")
        before_input = input_path.read_bytes()

        status = _invoke(kind, input_path, outputs, monkeypatch)

        captured = capsys.readouterr()
        assert status == 2
        assert captured.out == ""
        assert "already exists" in captured.err
        assert input_path.read_bytes() == before_input
        assert outputs[existing_name].read_bytes() == b"EXISTING\n"
        assert all(
            not path.exists()
            for name, path in outputs.items()
            if name != existing_name
        )
        outputs[existing_name].unlink()


@pytest.mark.parametrize(
    ("kind", "target_names"),
    [
        ("patternboost", ("output", "best-square")),
        ("trade", ("output", "best-square")),
        ("baseline", ("output",)),
        ("sat", ("cnf", "proof")),
    ],
)
def test_cli_rejects_every_input_output_alias_without_modifying_input(
    kind: str,
    target_names: tuple[str, ...],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _square_file(tmp_path)
    original = input_path.read_bytes()
    for alias_name in target_names:
        outputs = {
            name: tmp_path / f"{kind}-{name}.out" for name in target_names
        }
        outputs[alias_name] = input_path

        status = _invoke(kind, input_path, outputs, monkeypatch)

        captured = capsys.readouterr()
        assert status == 2
        assert captured.out == ""
        assert "input" in captured.err.lower()
        assert input_path.read_bytes() == original
        assert all(
            not path.exists()
            for name, path in outputs.items()
            if name != alias_name
        )


@pytest.mark.parametrize(
    ("kind", "target_names"),
    [
        ("patternboost", ("output", "best-square")),
        ("trade", ("output", "best-square")),
        ("cegis", ("output", "best-square", "cnf", "proof")),
        ("sat", ("cnf", "proof")),
    ],
)
def test_cli_rejects_all_pairwise_output_aliases_before_computation(
    kind: str,
    target_names: tuple[str, ...],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = _square_file(tmp_path)
    for first, second in combinations(target_names, 2):
        outputs = {
            name: tmp_path / f"{kind}-{first}-{second}-{name}.out"
            for name in target_names
        }
        shared = tmp_path / f"{kind}-{first}-{second}-shared.out"
        outputs[first] = shared
        outputs[second] = shared

        status = _invoke(kind, input_path, outputs, monkeypatch)

        captured = capsys.readouterr()
        assert status == 2
        assert captured.out == ""
        assert "different" in captured.err
        assert not shared.exists()
        assert all(not path.exists() for path in outputs.values())
