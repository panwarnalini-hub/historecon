from historecon import DashboardConfig, DiagnosticReport, ModelMonitor, render_dashboard


def _report(status, run, rmse, coverage, count=12):
    return DiagnosticReport(summary={
        "regression_model_validation": [{
            "tag": "PUMP-VIBRATION",
            "operating_mode_key": "RUNNING",
            "model_reliability_status": status,
            "selected_model_walk_forward_rmse": rmse,
            "selected_model_walk_forward_r_squared": 0.95,
            "walk_forward_prediction_count": 50,
            "prediction_interval_coverage": 0.95,
            "prediction_interval_status": ("INSUFFICIENT_CALIBRATION" if coverage is None else "CALIBRATED_FROM_WALK_FORWARD_ERRORS"),
            "current_prediction_intervals": [
                {"lower": 9.0, "upper": 11.0, "observed_value": 10.0 if coverage >= 0.9 else 12.0}
                for _ in range(count)
            ] if coverage is not None else [],
        }]
    })


def test_dashboard_renders_health_metrics_and_transitions():
    monitor = ModelMonitor()
    monitor.record(_report("TRUSTWORTHY", 1, 0.2, 0.95), run_id="1",
                   recorded_at="2026-01-01T00:00:00Z")
    monitor.record(_report("WEAK_FIT", 2, 0.4, 0.70), run_id="2",
                   recorded_at="2026-01-02T00:00:00Z")
    html = monitor.render_dashboard()

    assert "Historecon · Model Health" in html
    assert "PUMP-VIBRATION" in html
    assert "TRUSTWORTHY -&gt; WEAK_FIT" in html
    assert "Walk-forward RMSE" in html
    assert "Interval coverage" in html
    assert "Empirical interval coverage is below target" in html


def test_dashboard_flags_persistent_distribution_shift():
    monitor = ModelMonitor()
    for index in range(3):
        monitor.record(
            _report("DISTRIBUTION_SHIFT_SUSPECTED", index, 0.2, 0.95),
            run_id=str(index),
            recorded_at="2026-01-0{}T00:00:00Z".format(index + 1),
        )
    html = monitor.render_dashboard(config=DashboardConfig(distribution_shift_runs=3))
    assert "Distribution shift persisted for 3 consecutive runs" in html


def test_dashboard_flags_insufficient_calibration_and_empty_history():
    monitor = ModelMonitor()
    monitor.record(_report("INSUFFICIENT_CALIBRATION", 1, None, None))
    html = monitor.render_dashboard()
    assert "Insufficient calibration" in html
    assert "Prediction interval calibration is unavailable" in html

    empty = render_dashboard([])
    assert "No model-monitor records yet" in empty


def test_dashboard_writes_self_contained_html_file(tmp_path):
    monitor = ModelMonitor()
    monitor.record(_report("TRUSTWORTHY", 1, 0.2, 0.95))
    target = tmp_path / "reports" / "model-health.html"
    html = monitor.render_dashboard(target)
    assert target.read_text(encoding="utf-8") == html
    assert "<!doctype html>" in html.lower()
    assert "<script" not in html.lower()


def test_dashboard_includes_notification_delivery_health():
    monitor = ModelMonitor()
    monitor.record(_report("TRUSTWORTHY", 1, 0.2, 0.95))
    dispatcher = type("DispatcherView", (), {
        "deliveries": lambda self: [
            {"event_id": "evt-1", "adapter": "slack", "status": "DELIVERED",
             "attempts": 1, "delivered_at": "2026-01-01T00:00:00Z"},
            {"event_id": "evt-2", "adapter": "microsoft-teams", "status": "FAILED",
             "attempts": 2, "next_attempt_at": "2026-01-01T00:01:00Z",
             "error": "timeout"},
            {"event_id": "evt-3", "adapter": "webhook", "status": "GAVE_UP",
             "attempts": 5, "error": "HTTP 500"},
        ]
    })()
    html = monitor.render_dashboard(notification_dispatcher=dispatcher)
    assert "Notification delivery health" in html
    assert "microsoft-teams" in html
    assert "evt-1" in html
    assert "evt-2" in html
    assert "evt-3" in html
    assert "GAVE_UP" in html
