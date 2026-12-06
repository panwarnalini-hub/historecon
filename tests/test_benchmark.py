import json

import pytest

from historecon.benchmark import (
    scenarios, score_samples, run_benchmark, CURRENT_POINTS,
    REFERENCE_POINTS, METHODS, ASSESSMENTS,
)


def test_metric_arithmetic():
    result = score_samples({1, 2, 3}, {2, 3, 4}, 10)
    assert (result["tp"], result["fp"], result["fn"], result["tn"]) == (2, 1, 1, 6)
    assert result["precision"] == pytest.approx(2/3)
    assert result["recall"] == pytest.approx(2/3)
    assert result["f1"] == pytest.approx(2/3)
    assert result["false_positive_rate"] == pytest.approx(1/7)
    assert score_samples(set(), set(), 10)["f1"] is None
    with pytest.raises(ValueError):
        score_samples({10}, set(), 10)


def test_reproducible_chronological_scenarios():
    a, b = list(scenarios(42)), list(scenarios(42))
    assert a == b
    assert len(a) == 8
    assert not a[0].truth
    for case in a:
        assert len(case.reference) == 2*REFERENCE_POINTS
        assert len(case.current) == 2*CURRENT_POINTS
        assert max(r["timestamp"] for r in case.reference) < min(r["timestamp"] for r in case.current)
        assert all(k in METHODS or k in ASSESSMENTS for k in case.truth)
        assert all(v <= set(range(CURRENT_POINTS)) for v in case.truth.values())


def test_core_benchmark_reports_actual_metrics_and_exclusions():
    result = run_benchmark()
    json.dumps(result, allow_nan=False)
    assert len(result["scenarios"]) == 8
    assert "pca" not in result["aggregate"]
    assert result["aggregate"]["quality"]["tp"] == 48
    assert result["aggregate"]["quality"]["fp"] == 0
    assert result["aggregate"]["quality"]["evaluated_scenarios"] == 2
    assert result["aggregate"]["shared_quality_assessment"]["tp"] == 48
    for case in result["scenarios"]:
        assert case["median_runtime_seconds"] >= 0
        assert case["peak_traced_python_bytes"] > 0
        for metric in case["metrics"].values():
            assert sum(metric[k] for k in ("tp", "fp", "fn", "tn")) == CURRENT_POINTS


def test_invalid_repeats():
    with pytest.raises(ValueError):
        run_benchmark(repeats=0)
