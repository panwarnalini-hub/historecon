from historecon import DiagnosticReport, ModelMonitor


def _report(status):
    return DiagnosticReport(summary={
        "regression_model_validation": [{
            "tag": "PUMP-101",
            "operating_mode_key": "RUNNING",
            "model_reliability_status": status,
            "current_prediction_intervals": [],
        }]
    })


def test_persistent_shift_opens_one_deduplicated_alert(tmp_path):
    history = tmp_path / "history.jsonl"
    events = tmp_path / "alerts.jsonl"
    monitor = ModelMonitor(history, alert_path=events, distribution_shift_runs=3)

    monitor.record(_report("DISTRIBUTION_SHIFT_SUSPECTED"), run_id="run-1",
                   recorded_at="2026-01-01T00:00:00Z")
    assert monitor.alerts() == []
    monitor.record(_report("DISTRIBUTION_SHIFT_SUSPECTED"), run_id="run-2",
                   recorded_at="2026-01-02T00:00:00Z")
    assert monitor.alerts() == []
    monitor.record(_report("DISTRIBUTION_SHIFT_SUSPECTED"), run_id="run-3",
                   recorded_at="2026-01-03T00:00:00Z")
    opened = monitor.alerts(status="OPEN")
    assert len(opened) == 1
    alert_id = opened[0]["alert_id"]
    assert opened[0]["rule"] == "PERSISTENT_DISTRIBUTION_SHIFT"

    # A further run does not create another open alert for the same model/rule.
    monitor.record(_report("DISTRIBUTION_SHIFT_SUSPECTED"), run_id="run-4",
                   recorded_at="2026-01-04T00:00:00Z")
    assert len(monitor.alerts(status="OPEN")) == 1
    assert len([e for e in monitor.alert_events() if e["event_type"] == "OPENED"]) == 1


def test_acknowledgement_is_persisted_and_recovery_closes_alert(tmp_path):
    history = tmp_path / "history.jsonl"
    events = tmp_path / "alerts.jsonl"
    monitor = ModelMonitor(history, alert_path=events, distribution_shift_runs=2)
    for index in range(2):
        monitor.record(_report("DISTRIBUTION_SHIFT_SUSPECTED"), run_id="s{}".format(index),
                       recorded_at="2026-02-0{}T00:00:00Z".format(index + 1))
    alert = monitor.alerts(status="OPEN")[0]
    ack = monitor.acknowledge_alert(
        alert["alert_id"], acknowledged_by="operator@example.test",
        note="Investigating trend", acknowledged_at="2026-02-03T00:00:00Z",
    )
    assert ack["event_type"] == "ACKNOWLEDGED"
    assert monitor.alerts()[0]["status"] == "ACKNOWLEDGED"

    # Acknowledgement survives a process restart.
    restarted = ModelMonitor(history, alert_path=events, distribution_shift_runs=2)
    assert restarted.alerts()[0]["status"] == "ACKNOWLEDGED"
    assert restarted.alerts()[0]["acknowledged_by"] == "operator@example.test"

    restarted.record(_report("TRUSTWORTHY"), run_id="recovered",
                     recorded_at="2026-02-04T00:00:00Z")
    assert restarted.alerts()[0]["status"] == "RECOVERED"
    kinds = [event["event_type"] for event in restarted.alert_events()]
    assert kinds == ["OPENED", "ACKNOWLEDGED", "RECOVERED"]


def test_duplicate_run_id_does_not_advance_shift_streak(tmp_path):
    monitor = ModelMonitor(alert_path=tmp_path / "alerts.jsonl", distribution_shift_runs=2)
    monitor.record(_report("DISTRIBUTION_SHIFT_SUSPECTED"), run_id="same",
                   recorded_at="2026-03-01T00:00:00Z")
    monitor.record(_report("DISTRIBUTION_SHIFT_SUSPECTED"), run_id="same",
                   recorded_at="2026-03-02T00:00:00Z")
    assert monitor.alerts() == []
    monitor.record(_report("DISTRIBUTION_SHIFT_SUSPECTED"), run_id="next",
                   recorded_at="2026-03-03T00:00:00Z")
    assert len(monitor.alerts(status="OPEN")) == 1


def test_acknowledgement_rejects_unknown_or_already_acknowledged_alert():
    monitor = ModelMonitor(distribution_shift_runs=1)
    monitor.record(_report("DISTRIBUTION_SHIFT_SUSPECTED"), run_id="one",
                   recorded_at="2026-04-01T00:00:00Z")
    alert_id = monitor.alerts()[0]["alert_id"]
    assert monitor.acknowledge_alert("missing") is None
    assert monitor.acknowledge_alert(alert_id, acknowledged_by="operator")["event_type"] == "ACKNOWLEDGED"
    assert monitor.acknowledge_alert(alert_id, acknowledged_by="operator") is None
