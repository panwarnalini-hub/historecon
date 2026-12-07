from datetime import datetime, timedelta, timezone
import pytest
from historecon import DiagnosticEngine
from historecon.sensor_health import SensorHealthConfig

START = datetime(2025, 1, 1, tzinfo=timezone.utc)

def row(tag, minute, status="Good"):
    return dict(tag=tag, timestamp=START+timedelta(minutes=minute),
                status=status, value=1, is_recorded=False)

def test_terminal_staleness_and_missing_tag():
    report = DiagnosticEngine().analyze([row("A", 0), row("B", 8)],
        as_of=START+timedelta(minutes=10), expected_cadence={"A":60,"B":60,"C":60})
    assert [f.affected_tags for f in report.findings if f.diagnostic_type=="TERMINAL_STALENESS"] == [("A",)]
    assert report.summary["terminal_freshness"]["C"]["state"] == "NO_OBSERVATIONS"
    assert report.summary["terminal_freshness"]["B"]["state"] == "CURRENT"

def test_freshness_requires_explicit_inputs_and_rejects_future():
    with pytest.raises(ValueError):
        DiagnosticEngine().analyze([row("A",0)], as_of=START)
    with pytest.raises(ValueError):
        DiagnosticEngine().analyze([row("A",1)], as_of=START, expected_cadence={"A":60})
    with pytest.raises(ValueError):
        DiagnosticEngine().analyze([], as_of=START, expected_cadence={"A":0})

def test_overlapping_quality_runs_not_transitive():
    data = [row(tag,i,"Bad Input") for tag, seq in [("A",range(4)),("B",range(2,7)),("C",range(5,9))] for i in seq]
    settings = SensorHealthConfig(expected_interval_seconds=60,min_points=4,correlate_overlapping_runs=True)
    findings = DiagnosticEngine().analyze(data,sensor_health=settings).findings
    groups = [f for f in findings if f.diagnostic_type=="OVERLAPPING_PERSISTENT_QUALITY_FAILURE"]
    assert [f.affected_tags for f in groups] == [("A","B"),("B","C")]
    assert all(f.evidence["overlap_seconds"]==60 for f in groups)

def test_overlap_threshold_and_default_compatibility():
    data = [row(tag,i,"Bad Input") for tag, seq in [("A",range(4)),("B",range(2,6))] for i in seq]
    for settings in [SensorHealthConfig(expected_interval_seconds=60),
                     SensorHealthConfig(expected_interval_seconds=60,correlate_overlapping_runs=True,minimum_overlap_seconds=61)]:
        assert not any(f.diagnostic_type=="OVERLAPPING_PERSISTENT_QUALITY_FAILURE"
                       for f in DiagnosticEngine().analyze(data,sensor_health=settings).findings)
