from datetime import datetime, timezone, timedelta

from historecon import DiagnosticConfig, DiagnosticEngine


def moment(minutes):
    return datetime(2026, 11, 1, tzinfo=timezone.utc) + timedelta(minutes=minutes)


def test_historical_baseline_flags_current_deviation_with_robust_evidence():
    historical = [
        {"tag": "TEMP-1", "timestamp": moment(i), "value": value, "status": "Good"}
        for i, value in enumerate([10, 10.1, 9.9, 10.0, 10.2, 9.8, 10.1, 10.0])
    ]
    current = [
        {"tag": "TEMP-1", "timestamp": moment(100), "value": 10.0, "status": "Good"},
        {"tag": "TEMP-1", "timestamp": moment(101), "value": 15.0, "status": "Good"},
        {"tag": "TEMP-1", "timestamp": moment(102), "value": 15.2, "status": "Good"},
    ]
    config = DiagnosticConfig(
        baseline_min_points=8,
        baseline_z_threshold=3.5,
        baseline_incident_gap_seconds=120,
    )
    report = DiagnosticEngine(config).analyze(current, baseline_data=historical)
    findings = [f for f in report.findings if f.diagnostic_type == "HISTORICAL_BASELINE_DEVIATION"]
    assert len(findings) == 1
    finding = findings[0]
    assert finding.affected_tags == ("TEMP-1",)
    assert finding.evidence["baseline_point_count"] == 8
    assert finding.evidence["current_deviation_point_count"] == 2
    assert finding.evidence["deviation_direction"] == "ABOVE_BASELINE"
    assert finding.evidence["recorded_values_only"] is True


def test_historical_baseline_excludes_bad_and_interpolated_reference_points():
    historical = [
        {"tag": "FLOW-1", "timestamp": moment(i), "value": 20.0, "status": "Good"}
        for i in range(5)
    ] + [
        {"tag": "FLOW-1", "timestamp": moment(5), "value": 999.0, "status": "Bad Input"},
        {"tag": "FLOW-1", "timestamp": moment(6), "value": 999.0, "status": "Good", "is_recorded": False},
    ]
    current = [
        {"tag": "FLOW-1", "timestamp": moment(20), "value": 30.0, "status": "Good"}
    ]
    report = DiagnosticEngine(DiagnosticConfig(baseline_min_points=5)).analyze(
        current, baseline_data=historical
    )
    finding = next(f for f in report.findings if f.diagnostic_type == "HISTORICAL_BASELINE_DEVIATION")
    assert finding.evidence["baseline_point_count"] == 5
    assert finding.evidence["baseline_median"] == 20.0


def test_historical_baseline_skips_tags_without_enough_reference_points():
    historical = [
        {"tag": "PRESSURE-1", "timestamp": moment(0), "value": 1.0}
    ]
    current = [
        {"tag": "PRESSURE-1", "timestamp": moment(10), "value": 100.0}
    ]
    report = DiagnosticEngine(DiagnosticConfig(baseline_min_points=5)).analyze(
        current, baseline_data=historical
    )
    assert not any(f.diagnostic_type == "HISTORICAL_BASELINE_DEVIATION" for f in report.findings)


def test_zero_spread_baseline_flags_material_change_without_division_by_zero():
    historical = [
        {"tag": "LEVEL-1", "timestamp": moment(i), "value": 5.0}
        for i in range(6)
    ]
    current = [
        {"tag": "LEVEL-1", "timestamp": moment(20), "value": 7.0}
    ]
    config = DiagnosticConfig(baseline_min_points=6, baseline_min_deviation=0.5)
    report = DiagnosticEngine(config).analyze(current, baseline_data=historical)
    finding = next(f for f in report.findings if f.diagnostic_type == "HISTORICAL_BASELINE_DEVIATION")
    assert finding.evidence["scale_method"] == "ZERO_SPREAD"
    assert finding.evidence["median_deviation"] == 2.0


def test_no_baseline_argument_preserves_existing_analysis():
    rows = [{"tag": "A", "timestamp": moment(0), "value": 1.0}]
    report = DiagnosticEngine().analyze(rows)
    assert report.summary["baseline_observations"] == 0
    assert not any(f.diagnostic_type == "HISTORICAL_BASELINE_DEVIATION" for f in report.findings)


def test_operating_modes_get_independent_baselines():
    historical = []
    for i, value in enumerate([19.9, 20.0, 20.1, 20.0, 19.8, 20.2]):
        historical.append({
            "tag": "PUMP-FLOW", "timestamp": moment(i), "value": value,
            "status": "Good", "operating_mode": "LOW_LOAD",
        })
    for i, value in enumerate([99.8, 100.0, 100.2, 100.1, 99.9, 100.0]):
        historical.append({
            "tag": "PUMP-FLOW", "timestamp": moment(i), "value": value,
            "status": "Good", "operating_mode": "HIGH_LOAD",
        })

    current = [
        {"tag": "PUMP-FLOW", "timestamp": moment(100), "value": 20.0,
         "status": "Good", "operating_mode": "low_load"},
        {"tag": "PUMP-FLOW", "timestamp": moment(101), "value": 120.0,
         "status": "Good", "operating_mode": "HIGH_LOAD"},
    ]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_min_points=6,
        baseline_z_threshold=3.5,
    )).analyze(current, baseline_data=historical)

    findings = [f for f in report.findings if f.diagnostic_type == "HISTORICAL_BASELINE_DEVIATION"]
    assert len(findings) == 1
    assert findings[0].evidence["operating_mode"] == "HIGH_LOAD"
    assert findings[0].evidence["baseline_median"] == 100.0
    assert findings[0].evidence["baseline_segmentation"] == "tag_operating_mode_and_load_band"


def test_mode_specific_baseline_does_not_fall_back_to_pooled_tag_history():
    historical = [
        {"tag": "PUMP-PRESSURE", "timestamp": moment(i), "value": 5.0 + (i % 2) * 0.1,
         "status": "Good", "operating_mode": "LOW_LOAD"}
        for i in range(10)
    ]
    current = [
        {"tag": "PUMP-PRESSURE", "timestamp": moment(100), "value": 50.0,
         "status": "Good", "operating_mode": "HIGH_LOAD"}
    ]
    report = DiagnosticEngine(DiagnosticConfig(baseline_min_points=5)).analyze(
        current, baseline_data=historical
    )
    assert not any(f.diagnostic_type == "HISTORICAL_BASELINE_DEVIATION" for f in report.findings)


def test_missing_operating_mode_only_matches_missing_mode_history():
    historical = [
        {"tag": "TEMP-2", "timestamp": moment(i), "value": 10.0 + (i % 2) * 0.1}
        for i in range(6)
    ]
    current = [
        {"tag": "TEMP-2", "timestamp": moment(20), "value": 15.0}
    ]
    report = DiagnosticEngine(DiagnosticConfig(baseline_min_points=6)).analyze(
        current, baseline_data=historical
    )
    finding = next(f for f in report.findings if f.diagnostic_type == "HISTORICAL_BASELINE_DEVIATION")
    assert finding.evidence["operating_mode"] is None
    assert finding.evidence["operating_mode_key"] is None


def test_continuous_load_is_segmented_into_independent_bands():
    historical = []
    for i, value in enumerate([39.8, 40.0, 40.1, 40.2, 39.9, 40.0]):
        historical.append({
            "tag": "PUMP-FLOW", "timestamp": moment(i), "value": value,
            "status": "Good", "operating_mode": "RUNNING", "operating_load": 40.0,
        })
    for i, value in enumerate([47.8, 48.0, 48.1, 48.2, 47.9, 48.0]):
        historical.append({
            "tag": "PUMP-FLOW", "timestamp": moment(i), "value": value,
            "status": "Good", "operating_mode": "RUNNING", "operating_load": 48.0,
        })

    current = [
        {"tag": "PUMP-FLOW", "timestamp": moment(100), "value": 40.0,
         "status": "Good", "operating_mode": "RUNNING", "operating_load": 41.0},
        {"tag": "PUMP-FLOW", "timestamp": moment(101), "value": 60.0,
         "status": "Good", "operating_mode": "RUNNING", "operating_load": 49.0},
    ]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_min_points=6,
        baseline_z_threshold=3.5,
        baseline_load_band_width=5.0,
    )).analyze(current, baseline_data=historical)

    findings = [f for f in report.findings if f.diagnostic_type == "HISTORICAL_BASELINE_DEVIATION"]
    assert len(findings) == 1
    evidence = findings[0].evidence
    assert evidence["baseline_median"] == 48.0
    assert evidence["operating_load_band_min"] == 45.0
    assert evidence["operating_load_band_max"] == 50.0
    assert evidence["operating_load_band_width"] == 5.0


def test_load_band_with_insufficient_history_does_not_pool_other_bands():
    historical = [
        {"tag": "PUMP-TEMP", "timestamp": moment(i), "value": 70.0 + (i % 2) * 0.1,
         "status": "Good", "operating_load": 40.0}
        for i in range(8)
    ]
    current = [
        {"tag": "PUMP-TEMP", "timestamp": moment(100), "value": 90.0,
         "status": "Good", "operating_load": 48.0}
    ]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_min_points=5,
        baseline_load_band_width=5.0,
    )).analyze(current, baseline_data=historical)
    assert not any(f.diagnostic_type == "HISTORICAL_BASELINE_DEVIATION" for f in report.findings)


def test_load_segmentation_can_be_disabled_explicitly():
    historical = [
        {"tag": "PUMP-VIB", "timestamp": moment(i), "value": 2.0 + (i % 2) * 0.1,
         "status": "Good", "operating_load": float(35 + i)}
        for i in range(6)
    ]
    current = [
        {"tag": "PUMP-VIB", "timestamp": moment(100), "value": 10.0,
         "status": "Good", "operating_load": 48.0}
    ]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_min_points=6,
        baseline_load_band_width=None,
    )).analyze(current, baseline_data=historical)
    assert any(f.diagnostic_type == "HISTORICAL_BASELINE_DEVIATION" for f in report.findings)


def test_optional_regression_baseline_detects_load_conditioned_residual():
    historical = []
    noise = [-0.12, -0.08, -0.04, 0.0, 0.04, 0.08, 0.12]
    for i in range(42):
        load = 20.0 + i * 1.5
        value = 2.0 + 3.0 * load + noise[i % len(noise)]
        historical.append({
            "tag": "PUMP-FLOW", "timestamp": moment(i), "value": value,
            "status": "Good", "operating_mode": "RUNNING", "operating_load": load,
        })
    current = [
        {"tag": "PUMP-FLOW", "timestamp": moment(100), "value": 170.0,
         "status": "Good", "operating_mode": "RUNNING", "operating_load": 47.0},
    ]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=30,
        baseline_regression_z_threshold=3.5,
        baseline_load_band_width=None,
    )).analyze(current, baseline_data=historical)

    findings = [f for f in report.findings if f.diagnostic_type == "LOAD_CONDITIONAL_REGRESSION_DEVIATION"]
    assert len(findings) == 1
    evidence = findings[0].evidence
    assert evidence["baseline_method"] == "ordinary_least_squares_with_robust_residual_screening"
    assert abs(evidence["regression_slope"] - 3.0) < 0.01
    assert evidence["observations"][0]["predicted_value"] < 150.0
    assert evidence["observations"][0]["residual"] > 20.0
    assert evidence["extrapolation"] == "excluded"


def test_regression_baseline_is_opt_in_and_does_not_flag_without_load():
    historical = [
        {"tag": "PUMP-PRESSURE", "timestamp": moment(i), "value": 10.0 + i,
         "status": "Good", "operating_load": float(i)}
        for i in range(10)
    ]
    current = [{"tag": "PUMP-PRESSURE", "timestamp": moment(20), "value": 100.0}]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=5,
    )).analyze(current, baseline_data=historical)
    assert not any(f.diagnostic_type == "LOAD_CONDITIONAL_REGRESSION_DEVIATION" for f in report.findings)


def test_regression_baseline_excludes_bad_and_interpolated_history():
    historical = [
        {"tag": "PUMP-TEMP", "timestamp": moment(i), "value": 5.0 + 2.0 * i + (i % 3) * 0.01,
         "status": "Good", "operating_load": float(i)}
        for i in range(8)
    ] + [
        {"tag": "PUMP-TEMP", "timestamp": moment(8), "value": 999.0,
         "status": "Bad Input", "operating_load": 8.0},
        {"tag": "PUMP-TEMP", "timestamp": moment(9), "value": 999.0,
         "status": "Good", "operating_load": 9.0, "is_recorded": False},
    ]
    current = [
        {"tag": "PUMP-TEMP", "timestamp": moment(20), "value": 80.0,
         "status": "Good", "operating_load": 4.0}
    ]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=8,
        baseline_load_band_width=None,
    )).analyze(current, baseline_data=historical)
    validation = report.summary["regression_model_validation"][0]
    assert validation["validation_status"] == "INSUFFICIENT_TIME_HOLDOUT"
    assert validation["prediction_interval_status"] == "INSUFFICIENT_CALIBRATION"
    assert not any(f.diagnostic_type == "LOAD_CONDITIONAL_REGRESSION_DEVIATION" for f in report.findings)


def test_regression_validation_selects_quadratic_when_holdout_improves():
    historical = []
    for i in range(100):
        load = float(i)
        value = 5.0 + 0.08 * load + 0.025 * load * load
        historical.append({
            "tag": "PUMP-POWER", "timestamp": moment(i), "value": value,
            "status": "Good", "operating_mode": "RUNNING", "operating_load": load,
        })
    current = [{
        "tag": "PUMP-POWER", "timestamp": moment(120), "value": 90.0,
        "status": "Good", "operating_mode": "RUNNING", "operating_load": 50.0,
    }]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=30,
        baseline_regression_nonlinear_improvement=0.10,
        baseline_regression_min_r_squared=0.5,
        baseline_load_band_width=None,
    )).analyze(current, baseline_data=historical)
    validation = report.summary["regression_model_validation"][0]
    assert validation["selected_degree"] == 2
    assert validation["nonlinearity_assessment"] == "QUADRATIC_IMPROVES_WALK_FORWARD"
    assert validation["quadratic_walk_forward_rmse"] < validation["linear_walk_forward_rmse"]


def test_regression_validation_is_reported_without_anomaly_findings():
    historical = []
    for i in range(60):
        load = float(i)
        historical.append({
            "tag": "PUMP-FLOW", "timestamp": moment(i),
            "value": 10.0 + 2.0 * load + (0.02 if i % 2 else -0.02),
            "status": "Good", "operating_load": load,
        })
    current = [{
        "tag": "PUMP-FLOW", "timestamp": moment(100), "value": 70.0,
        "status": "Good", "operating_load": 30.0,
    }]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=30,
        baseline_load_band_width=None,
    )).analyze(current, baseline_data=historical)
    assert report.summary["regression_model_validation"]
    assert not any(f.diagnostic_type == "LOAD_CONDITIONAL_REGRESSION_DEVIATION" for f in report.findings)


def test_regression_validation_reports_insufficient_history():
    historical = [{
        "tag": "TEMP", "timestamp": moment(i), "value": float(i),
        "status": "Good", "operating_load": float(i),
    } for i in range(8)]
    current = [{
        "tag": "TEMP", "timestamp": moment(20), "value": 50.0,
        "status": "Good", "operating_load": 5.0,
    }]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=30,
    )).analyze(current, baseline_data=historical)
    assert report.summary["regression_model_validation"][0]["validation_status"] == "INSUFFICIENT_HISTORY"


def test_regression_uses_expanding_time_aware_validation_and_prediction_interval():
    historical = []
    for i in range(80):
        load = float(i)
        historical.append({
            "tag": "PUMP-FLOW", "timestamp": moment(i),
            "value": 10.0 + 2.0 * load + (0.15 if i % 2 else -0.15),
            "status": "Good", "operating_mode": "RUNNING", "operating_load": load,
        })
    current = [{
        "tag": "PUMP-FLOW", "timestamp": moment(100), "value": 90.0,
        "status": "Good", "operating_mode": "RUNNING", "operating_load": 30.0,
    }]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=30,
        baseline_regression_prediction_interval_coverage=0.90,
        baseline_load_band_width=None,
    )).analyze(current, baseline_data=historical)
    validation = report.summary["regression_model_validation"][0]
    assert validation["holdout_strategy"] == "expanding_window_walk_forward"
    assert validation["walk_forward_prediction_count"] > 0
    assert validation["prediction_interval_status"] == "CALIBRATED_FROM_WALK_FORWARD_ERRORS"
    assert validation["prediction_interval_radius_at_minimum_load"] >= 0


def test_regression_prediction_interval_blocks_small_residual_outlier_flags():
    historical = []
    for i in range(80):
        load = float(i)
        historical.append({
            "tag": "PUMP-FLOW", "timestamp": moment(i),
            "value": 10.0 + 2.0 * load + (0.2 if i % 2 else -0.2),
            "status": "Good", "operating_load": load,
        })
    current = [{
        "tag": "PUMP-FLOW", "timestamp": moment(100), "value": 70.1,
        "status": "Good", "operating_load": 30.0,
    }]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=30,
        baseline_regression_prediction_interval_coverage=0.95,
        baseline_load_band_width=None,
    )).analyze(current, baseline_data=historical)
    assert not any(f.diagnostic_type == "LOAD_CONDITIONAL_REGRESSION_DEVIATION" for f in report.findings)


def test_regression_prediction_intervals_widen_with_load_dependent_noise():
    historical = []
    for i in range(100):
        load = float(i)
        noise = (1 if i % 2 else -1) * (0.01 + 0.025 * load)
        historical.append({
            "tag": "PUMP-VIBRATION", "timestamp": moment(i),
            "value": 5.0 + 0.5 * load + noise,
            "status": "Good", "operating_mode": "RUNNING", "operating_load": load,
        })
    current = [
        {"tag": "PUMP-VIBRATION", "timestamp": moment(120), "value": 27.5,
         "status": "Good", "operating_mode": "RUNNING", "operating_load": 45.0},
        {"tag": "PUMP-VIBRATION", "timestamp": moment(121), "value": 44.5,
         "status": "Good", "operating_mode": "RUNNING", "operating_load": 79.0},
    ]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=30,
        baseline_regression_interval_min_points=10,
        baseline_regression_prediction_interval_coverage=0.90,
        baseline_load_band_width=None,
    )).analyze(current, baseline_data=historical)
    validation = report.summary["regression_model_validation"][0]
    intervals = validation["current_prediction_intervals"]
    assert len(intervals) == 2
    assert intervals[1]["interval_radius"] > intervals[0]["interval_radius"]
    assert validation["prediction_interval_method"] == "load_local_walk_forward_error_quantile"


def test_regression_interval_reports_insufficient_calibration_when_sample_too_small():
    historical = [{
        "tag": "TEMP", "timestamp": moment(i), "value": 10.0 + i,
        "status": "Good", "operating_load": float(i),
    } for i in range(30)]
    current = [{
        "tag": "TEMP", "timestamp": moment(40), "value": 30.0,
        "status": "Good", "operating_load": 20.0,
    }]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=20,
        baseline_regression_interval_min_points=20,
        baseline_regression_prediction_interval_coverage=0.95,
    )).analyze(current, baseline_data=historical)
    validation = report.summary["regression_model_validation"][0]
    assert validation["prediction_interval_status"] == "INSUFFICIENT_CALIBRATION"
    assert not validation["current_prediction_intervals"][0]["interval_radius"]


def test_regression_model_reliability_status_trustworthy():
    historical = [{
        "tag": "PUMP-FLOW", "timestamp": moment(i),
        "value": 10.0 + 2.0 * i + (0.15 if i % 2 else -0.15),
        "status": "Good", "operating_load": float(i),
    } for i in range(80)]
    current = [{
        "tag": "PUMP-FLOW", "timestamp": moment(100 + i),
        "value": 10.0 + 2.0 * (40 + i) + (0.15 if i % 2 else -0.15),
        "status": "Good", "operating_load": float(40 + i),
    } for i in range(6)]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=30,
        baseline_regression_shift_min_points=5,
        baseline_load_band_width=None,
    )).analyze(current, baseline_data=historical)
    assert report.summary["regression_model_validation"][0]["model_reliability_status"] == "TRUSTWORTHY"


def test_regression_model_reliability_status_distribution_shift_suspected():
    historical = [{
        "tag": "PUMP-FLOW", "timestamp": moment(i),
        "value": 10.0 + 2.0 * i + (0.15 if i % 2 else -0.15),
        "status": "Good", "operating_load": float(i),
    } for i in range(80)]
    current = [{
        "tag": "PUMP-FLOW", "timestamp": moment(100 + i),
        "value": 10.0 + 2.0 * (40 + i) + 20.0,
        "status": "Good", "operating_load": float(40 + i),
    } for i in range(6)]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=30,
        baseline_regression_shift_min_points=5,
        baseline_regression_shift_z_threshold=3.5,
        baseline_load_band_width=None,
    )).analyze(current, baseline_data=historical)
    validation = report.summary["regression_model_validation"][0]
    assert validation["model_reliability_status"] == "DISTRIBUTION_SHIFT_SUSPECTED"
    assert validation["distribution_shift_assessment"]["suspected"] is True


def test_regression_model_reliability_status_weak_fit():
    historical = [{
        "tag": "PUMP-FLOW", "timestamp": moment(i),
        "value": float((i % 4) * 10),
        "status": "Good", "operating_load": float(i),
    } for i in range(100)]
    current = [{
        "tag": "PUMP-FLOW", "timestamp": moment(120 + i),
        "value": float(((80 + i) % 4) * 10),
        "status": "Good", "operating_load": float(80 + i),
    } for i in range(6)]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=30,
        baseline_regression_min_r_squared=0.5,
        baseline_regression_shift_min_points=20,
        baseline_load_band_width=None,
    )).analyze(current, baseline_data=historical)
    assert report.summary["regression_model_validation"][0]["model_reliability_status"] == "WEAK_FIT"


def test_regression_insufficient_calibration_sets_reliability_status():
    historical = [{
        "tag": "TEMP", "timestamp": moment(i), "value": 10.0 + i,
        "status": "Good", "operating_load": float(i),
    } for i in range(30)]
    current = [{
        "tag": "TEMP", "timestamp": moment(40), "value": 30.0,
        "status": "Good", "operating_load": 20.0,
    }]
    report = DiagnosticEngine(DiagnosticConfig(
        baseline_regression_enabled=True,
        baseline_regression_min_points=20,
        baseline_regression_interval_min_points=20,
        baseline_regression_prediction_interval_coverage=0.95,
    )).analyze(current, baseline_data=historical)
    assert report.summary["regression_model_validation"][0]["model_reliability_status"] == "INSUFFICIENT_CALIBRATION"
