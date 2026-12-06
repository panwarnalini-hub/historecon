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
