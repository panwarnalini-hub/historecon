from datetime import datetime, timezone

from historecon import DiagnosticReport, ModelMonitor


def _report(status, offset=0):
    return DiagnosticReport(
        summary={
            "regression_model_validation": [{
                "tag": "PUMP-VIBRATION",
                "operating_mode_key": "RUNNING",
                "model_reliability_status": status,
                "selected_model_walk_forward_rmse": 0.25 + offset,
                "selected_model_walk_forward_r_squared": 0.98 - offset,
                "walk_forward_prediction_count": 40,
                "low_load_residual_robust_scale": 0.1,
                "high_load_residual_robust_scale": 0.2,
                "prediction_interval_coverage": 0.95,
                "prediction_interval_status": "CALIBRATED_FROM_WALK_FORWARD_ERRORS",
                "current_prediction_intervals": [
                    {"lower": 9.0, "upper": 11.0, "observed_value": 10.0, "interval_radius": 1.0},
                    {"lower": 9.0, "upper": 11.0, "observed_value": 12.0, "interval_radius": 1.0},
                ],
            }]
        }
    )


def test_monitor_tracks_reliability_transitions_and_metrics():
    monitor = ModelMonitor()
    first = monitor.record(
        _report("TRUSTWORTHY"), run_id="run-1",
        recorded_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )[0]
    second = monitor.record(
        _report("DISTRIBUTION_SHIFT_SUSPECTED", 0.1), run_id="run-2",
        recorded_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )[0]

    assert first["previous_reliability_status"] is None
    assert first["reliability_transition"] is None
    assert second["previous_reliability_status"] == "TRUSTWORTHY"
    assert second["reliability_transition"] == "TRUSTWORTHY -> DISTRIBUTION_SHIFT_SUSPECTED"
    assert second["reliability_changed"] is True
    assert second["validation_metrics"]["walk_forward_rmse"] == 0.35
    assert second["validation_metrics"]["empirical_interval_coverage"] == 0.5
    assert second["validation_metrics"]["calibration_observation_count"] == 2


def test_monitor_persists_history_between_instances(tmp_path):
    path = tmp_path / "monitor" / "history.jsonl"
    first_monitor = ModelMonitor(path)
    first_monitor.record(_report("TRUSTWORTHY"), run_id="run-1")
    first_monitor.record(_report("WEAK_FIT"), run_id="run-2")

    second_monitor = ModelMonitor(path)
    latest = second_monitor.latest("PUMP-VIBRATION", "RUNNING")
    assert latest["reliability_status"] == "WEAK_FIT"
    assert latest["reliability_transition"] == "TRUSTWORTHY -> WEAK_FIT"
    assert len(second_monitor.history(tag="PUMP-VIBRATION")) == 2


def test_monitor_does_not_invent_calibration_metrics_when_intervals_missing():
    report = DiagnosticReport(summary={
        "regression_model_validation": [{
            "tag": "TEMP",
            "operating_mode_key": None,
            "model_reliability_status": "INSUFFICIENT_CALIBRATION",
            "current_prediction_intervals": [],
        }]
    })
    snapshot = ModelMonitor().record(report)[0]
    assert snapshot["validation_metrics"]["empirical_interval_coverage"] is None
    assert snapshot["validation_metrics"]["mean_interval_width"] is None
    assert snapshot["validation_metrics"]["calibration_observation_count"] == 0


def test_monitor_separates_modes_for_same_tag():
    monitor = ModelMonitor()
    report = DiagnosticReport(summary={
        "regression_model_validation": [
            {"tag": "PUMP", "operating_mode_key": "RUNNING", "model_reliability_status": "TRUSTWORTHY"},
            {"tag": "PUMP", "operating_mode_key": "STOPPED", "model_reliability_status": "WEAK_FIT"},
        ]
    })
    monitor.record(report)
    assert monitor.latest("PUMP", "RUNNING")["reliability_status"] == "TRUSTWORTHY"
    assert monitor.latest("PUMP", "STOPPED")["reliability_status"] == "WEAK_FIT"
