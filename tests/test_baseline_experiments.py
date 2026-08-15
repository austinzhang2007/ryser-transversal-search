from baseline_experiments import build_baseline_report
from latin_verifier import validate_latin


def test_baseline_report_is_reproducible_and_contains_exact_counts() -> None:
    left = build_baseline_report(order=5, random_samples=3, master_seed=90210)
    right = build_baseline_report(order=5, random_samples=3, master_seed=90210)

    def stable_projection(report: dict) -> list[tuple[str, int, str]]:
        return [
            (entry["kind"], entry["transversals"], entry["sha256"])
            for entry in report["squares"]
        ]

    assert stable_projection(left) == stable_projection(right)
    assert left["order"] == 5
    assert left["random_distribution"]["samples"] == 3
    assert left["squares"][0]["kind"] == "cyclic_group"
    assert left["squares"][0]["transversals"] == 15
    for entry in left["squares"]:
        assert validate_latin(entry["square"]).is_latin
        assert isinstance(entry["transversals"], int)


def test_order_two_baseline_skips_unavailable_distinct_affine_form() -> None:
    report = build_baseline_report(order=2, random_samples=0, master_seed=2)
    assert [(entry["kind"], entry["transversals"]) for entry in report["squares"]] == [
        ("cyclic_group", 0)
    ]
