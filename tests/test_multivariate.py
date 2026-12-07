from datetime import datetime, timedelta, timezone
import json
import math

import pytest

from historecon import AdaptiveConfig, DiagnosticEngine, MultivariateConfig

START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def samples(n=240, start=0, unusual=False, recorded=True, mode="RUNNING"):
    result = []
    for i in range(n):
        x = 10 * math.sin(i * 0.13)
        y = (-x if unusual else x) + 0.05 * math.cos(i * 0.37)
        for tag, value in (("A", x), ("B", y)):
            result.append(dict(tag=tag, value=value,
                timestamp=START + timedelta(hours=start+i), status="Good",
                is_recorded=recorded, operating_mode=mode, operating_load=50))
    return result


def run(current, reference, **kwargs):
    pytest.importorskip("sklearn")
    return DiagnosticEngine().analyze(current, baseline_data=reference,
        multivariate=MultivariateConfig(groups=(("A", "B"),), **kwargs))


def kinds(report):
    return {f.diagnostic_type for f in report.findings}


def test_joint_anomaly_inside_individual_sensor_ranges():
    ref = samples()
    current = samples(n=80, start=240, unusual=True)
    report = run(current, ref)
    assert "PCA_RECONSTRUCTION_ANOMALY" in kinds(report)
    found = next(f for f in report.findings if f.diagnostic_type == "PCA_RECONSTRUCTION_ANOMALY")
    assert set(found.evidence["mean_squared_standardized_residual_by_tag"]) == {"A", "B"}
    group = report.summary["multivariate_intelligence"]["groups"][0]
    assert group["train_count"] + group["calibration_count"] == 240
    assert group["methods"]["isolation_forest"]["status"] == "SCREENED"
    json.dumps(report.summary, allow_nan=False)
    json.dumps(found.to_dict(), allow_nan=False)


def test_extreme_reference_excursion_even_if_forest_score_saturates():
    current = samples(n=30, start=240)
    for row in current:
        row["value"] += 100
    report = run(current, samples(), methods=("isolation_forest",))
    assert "MULTIVARIATE_REFERENCE_RANGE_EXCURSION" in kinds(report)
    assert "PCA_RECONSTRUCTION_ANOMALY" not in kinds(report)
    assert report.summary["multivariate_intelligence"]["groups"][0]["reference_range_exceedance_count"] == 30


def test_isolation_forest_detects_sparse_region():
    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(42)
    ref = samples()
    for row, value in zip(ref, rng.normal(0, 1, (240, 2)).ravel()):
        row["value"] = float(value)
    current = samples(n=30, start=240)
    for row in current:
        row["value"] = 10.0
    report = run(current, ref, methods=("isolation_forest",))
    assert "ISOLATION_FOREST_ANOMALY" in kinds(report)
    assert "PCA_RECONSTRUCTION_ANOMALY" not in kinds(report)


def test_healthy_reference_pattern_has_no_sustained_pca_alarm():
    report = run(samples(n=80, start=240), samples(),
                 methods=("pca",), min_consecutive=8)
    assert "PCA_RECONSTRUCTION_ANOMALY" not in kinds(report)


def test_lookahead_rejected():
    with pytest.raises(ValueError, match="strictly precede"):
        run(samples(n=30, start=200), samples())


def test_insufficient_reference_and_mismatched_mode():
    report = run(samples(n=30, start=240), samples(n=10))
    assert report.summary["multivariate_intelligence"]["groups"][0]["status"] == "INSUFFICIENT_EVIDENCE"
    report = run(samples(n=30, start=240, mode="STOPPED"), samples())
    assert report.summary["multivariate_intelligence"]["groups"][0]["status"] == "INSUFFICIENT_EVIDENCE"


def test_interpolated_opt_in_and_low_confidence():
    current = samples(n=80, start=240, unusual=True, recorded=False)
    reference = samples(recorded=False)
    assert run(current, reference).summary["multivariate_intelligence"]["groups"][0]["status"] == "INSUFFICIENT_ALIGNED_EVIDENCE"
    report = run(current, reference, sampling=AdaptiveConfig(allow_interpolated=True))
    found = next(f for f in report.findings if f.diagnostic_type == "PCA_RECONSTRUCTION_ANOMALY")
    assert found.confidence == "low"
    assert found.evidence["recorded_values_only"] is False


def test_missing_and_duplicate_samples_not_aligned():
    current = samples(n=30, start=240, unusual=True)
    current[0]["status"] = "Bad Input"
    current.append(dict(current[2]))
    report = run(current, samples())
    assert report.summary["multivariate_intelligence"]["groups"][0]["current_count"] == 28


def test_constant_feature_rejected():
    reference = samples()
    for row in reference:
        if row["tag"] == "A":
            row["value"] = 1
    report = run(samples(n=30, start=240), reference)
    assert report.summary["multivariate_intelligence"]["groups"][0]["status"] == "CONSTANT_TRAINING_FEATURE"


@pytest.mark.parametrize("kwargs", [
    {"groups": (("A", "A"),)}, {"groups": (("A", "B"), ("B", "A"))},
    {"methods": ("invalid",)}, {"score_quantile": float("nan")},
])
def test_config_validation(kwargs):
    with pytest.raises(ValueError):
        MultivariateConfig(**kwargs)


def test_default_api_unchanged():
    assert "multivariate_intelligence" not in DiagnosticEngine().analyze([]).summary


def test_reference_shift_is_reported_without_changing_detector_findings():
    historical = samples()
    for row in historical[-100:]:
        if row["tag"] == "A":
            row["value"] += 30
    current = samples(n=30, start=240)
    old = run(current, historical, methods=("pca",))
    new = run(current, historical, methods=("pca",), reference_shift_scale_limit=1.0)
    assert [f.to_dict() for f in old.findings] == [f.to_dict() for f in new.findings]
    summary = new.summary["multivariate_intelligence"]["groups"][0]["reference_shift"]
    assert summary["status"] == "REVIEW_REFERENCE_DRIFT"
    assert summary["shifted_tags"] == ["A"]
    assert summary["median_change_in_training_sd"]["A"] > 1.0
    changed_current = samples(n=30, start=240, unusual=True)
    result = run(changed_current, historical, methods=("pca",), reference_shift_scale_limit=1.0)
    assert result.summary["multivariate_intelligence"]["groups"][0]["reference_shift"] == summary
    assert "reference_shift" not in old.summary["multivariate_intelligence"]["groups"][0]


@pytest.mark.parametrize("value", [-1, 0, float("inf"), True, "1"])
def test_reference_shift_limit_must_be_positive_and_finite(value):
    with pytest.raises(ValueError, match="Reference shift limit"):
        MultivariateConfig(reference_shift_scale_limit=value)
