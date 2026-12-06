from datetime import datetime, timedelta, timezone
import json

import pytest

from historecon import DiagnosticEngine, SensorHealthConfig, AvevaPIProfile

START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def sample(tag, hour, status="Good", value=5, recorded=False):
    return dict(tag=tag, timestamp=START + timedelta(hours=hour),
                status=status, value=value, is_recorded=recorded)


def run(rows, **kwargs):
    return DiagnosticEngine().analyze(rows, sensor_health=SensorHealthConfig(**kwargs))


def test_month_of_bad_samples_consolidates_without_claiming_continuity():
    rows = [sample("S%02d" % tag, hour, "Bad Input", None)
            for tag in range(16) for hour in range(721)]
    rows += [sample("healthy", hour, value=hour) for hour in range(721)]
    report = run(rows)
    incidents = [f for f in report.findings if f.diagnostic_type == "PERSISTENT_DATA_QUALITY_FAILURE"]
    shared = [f for f in report.findings if f.diagnostic_type == "SIMULTANEOUS_PERSISTENT_QUALITY_FAILURE"]
    assert len(incidents) == 16 and len(shared) == 1
    assert len(report.findings) == 17
    assert shared[0].evidence["samples_per_tag"] == 721
    assert shared[0].evidence["observed_span_seconds"] == 720 * 3600
    assert all(f.evidence["onset"] == "UNKNOWN" for f in incidents)
    assert all(f.evidence["recovery"] == "NOT_ESTABLISHED" for f in incidents)
    assert all(f.evidence["last_good_recorded"] is None for f in incidents)
    assert report.summary["sensor_health_eligibility"]["S00"]["good_numeric_samples"] == 0
    json.dumps([f.to_dict() for f in report.findings], allow_nan=False)


def test_interpolated_flatline_is_not_frozen_sensor():
    report = run([sample("A", h) for h in range(25)])
    assert [f.diagnostic_type for f in report.findings] == ["INTERPOLATED_FLATLINE"]
    assert report.findings[0].confidence == "low"
    assert report.findings[0].evidence["recorded_values_only"] is False


@pytest.mark.parametrize("breaker", [
    sample("A", 12, "Bad Input", None),
    sample("A", 12, "Good", float("nan")),
    sample("A", 12, recorded=True),
    sample("A", 12, value=6),
])
def test_flatline_does_not_bridge_ineligible_sample(breaker):
    rows = [sample("A", h) for h in range(25) if h != 12] + [breaker]
    assert not any(f.diagnostic_type == "INTERPOLATED_FLATLINE" for f in run(rows).findings)


def test_missing_sample_and_duplicate_barrier():
    rows = [sample("A", h) for h in range(25) if h != 12]
    assert not run(rows).findings
    rows = [sample("A", h) for h in range(25)] + [sample("A", 12, value=7)]
    report = run(rows)
    assert not report.findings
    assert report.summary["sensor_health_eligibility"]["A"]["duplicate_timestamp_rows_excluded"] == 2


def test_boundary_and_last_good_recorded():
    rows = [sample("A", 0, value=10, recorded=True)] + [
        sample("A", h, "Bad Input", None) for h in range(1, 5)
    ] + [sample("A", 5, value=12)]
    finding = run(rows).findings[0]
    assert finding.evidence["onset"] == "BRACKETED_BY_GOOD_SAMPLE"
    assert finding.evidence["recovery"] == "GOOD_SAMPLE_OBSERVED"
    assert finding.evidence["last_good_recorded"] == {"timestamp": START.isoformat(), "value": 10.0}


def test_bad_runs_split_at_good_or_missing_samples():
    rows = [sample("A", h, "Bad Input", None) for h in [0, 1, 2, 3, 8, 9, 10, 11]]
    findings = run(rows).findings
    assert len(findings) == 2
    assert all(f.evidence["sample_count"] == 4 for f in findings)


def test_pi_profile_enriches_without_claiming_sensor_failure():
    rows = [sample("A", h) for h in range(25)]
    report = DiagnosticEngine().analyze(rows, sensor_health=SensorHealthConfig(),
                                        investigation_profile=AvevaPIProfile())
    finding = report.findings[0]
    assert finding.evidence["source_intelligence"]["hypotheses"][0]["code"] == "RECORDED_EVENT_CHECK"


def test_default_engine_does_not_change():
    report = DiagnosticEngine().analyze([sample("A", h) for h in range(25)])
    assert not report.findings
    assert "sensor_health_eligibility" not in report.summary


@pytest.mark.parametrize("kwargs", [{"expected_interval_seconds": 0}, {"gap_factor": 0.5},
                                    {"min_points": True}, {"flatline_tolerance": float("nan")}])
def test_invalid_config(kwargs):
    with pytest.raises(ValueError):
        SensorHealthConfig(**kwargs)
