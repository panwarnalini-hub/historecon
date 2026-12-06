from datetime import datetime, timezone, timedelta
import pytest

from historecon import DiagnosticConfig, DiagnosticEngine
from historecon.classifier import classify_status
from historecon.models import StatusCategory


def ts(minutes):
    return datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(minutes=minutes)


def test_unknown_status_is_not_guessed():
    assert classify_status("?204", DiagnosticConfig()) == StatusCategory.UNKNOWN


def test_bad_quality_null_values_are_retained_and_reported():
    rows = [
        {"tag": "A", "timestamp": ts(0), "value": None, "status": "Bad Input"},
        {"tag": "A", "timestamp": ts(5), "value": None, "status": "Bad Input"},
    ]
    report = DiagnosticEngine().analyze(rows)
    finding = next(f for f in report.findings if f.diagnostic_type == "BAD_QUALITY_EVENTS")
    assert finding.evidence["event_count"] == 2
    assert finding.evidence["null_value_count"] == 2


def test_correlates_multiple_tags_but_does_not_claim_cause():
    rows = [
        {"tag": "A", "timestamp": ts(0), "value": None, "status": "Bad Input", "source": "IFACE1"},
        {"tag": "B", "timestamp": ts(2), "value": None, "status": "Bad Input", "source": "IFACE1"},
    ]
    report = DiagnosticEngine().analyze(rows)
    finding = next(f for f in report.findings if f.diagnostic_type == "SIMULTANEOUS_STATUS_FAILURE")
    assert finding.affected_tags == ("A", "B")
    assert "not established" in finding.evidence["interpretation"]


def test_detects_stale_gap_using_tag_sampling_interval():
    rows = [
        {"tag": "A", "timestamp": ts(0), "value": 1, "sampling_interval_seconds": 60},
        {"tag": "A", "timestamp": ts(10), "value": 1, "sampling_interval_seconds": 60},
    ]
    report = DiagnosticEngine().analyze(rows)
    assert any(f.diagnostic_type == "STALE_DATA_GAP" for f in report.findings)


def test_frozen_uses_recorded_values_only():
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    rows = [
        {"tag": "A", "timestamp": start + timedelta(seconds=i * 10),
         "value": 5.0, "is_recorded": True}
        for i in range(4)
    ]
    cfg = DiagnosticConfig(frozen_after_seconds=20, frozen_min_points=4)
    report = DiagnosticEngine(cfg).analyze(rows)
    assert any(f.diagnostic_type == "POSSIBLE_FROZEN_SIGNAL" for f in report.findings)

    interpolated = [dict(row, is_recorded=False) for row in rows]
    report2 = DiagnosticEngine(cfg).analyze(interpolated)
    assert not any(f.diagnostic_type == "POSSIBLE_FROZEN_SIGNAL" for f in report2.findings)


def test_range_and_rate_anomalies():
    rows = [
        {"tag": "A", "timestamp": ts(0), "value": 2, "engineering_min": 0, "engineering_max": 10},
        {"tag": "A", "timestamp": ts(1), "value": 30, "engineering_min": 0, "engineering_max": 10},
    ]
    report = DiagnosticEngine(DiagnosticConfig(rate_of_change_threshold=0.1)).analyze(rows)
    kinds = {finding.diagnostic_type for finding in report.findings}
    assert "ENGINEERING_RANGE_VIOLATION" in kinds
    assert "RATE_OF_CHANGE_ANOMALY" in kinds


def test_pandas_is_optional_but_supported_when_installed():
    pd = pytest.importorskip("pandas")
    frame = pd.DataFrame([{"tag": "A", "timestamp": ts(0), "value": 1, "status": "Good"}])
    report = DiagnosticEngine().analyze(frame)
    assert report.observations_analyzed == 1


def test_deterministic_finding_ids():
    rows = [{"tag": "A", "timestamp": ts(0), "value": None, "status": "Bad Input"}]
    first = DiagnosticEngine().analyze(rows)
    second = DiagnosticEngine().analyze(rows)
    assert first.findings[0].finding_id == second.findings[0].finding_id


def test_short_flatline_does_not_meet_minimum_duration():
    rows = [{"tag": "A", "timestamp": ts(0) + timedelta(seconds=i), "value": 5}
            for i in range(4)]
    config = DiagnosticConfig(frozen_after_seconds=20, frozen_min_points=4)
    assert not any(f.diagnostic_type == "POSSIBLE_FROZEN_SIGNAL"
                   for f in DiagnosticEngine(config).analyze(rows).findings)


def test_gradual_drift_does_not_accumulate_frozen_tolerance():
    rows = [{"tag": "A", "timestamp": ts(0) + timedelta(seconds=i * 10),
             "value": i * 0.5} for i in range(4)]
    config = DiagnosticConfig(frozen_after_seconds=20, frozen_min_points=4,
                              frozen_tolerance=0.6)
    assert not any(f.diagnostic_type == "POSSIBLE_FROZEN_SIGNAL"
                   for f in DiagnosticEngine(config).analyze(rows).findings)
