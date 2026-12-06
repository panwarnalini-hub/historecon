from datetime import datetime, timezone, timedelta

from historecon import DiagnosticConfig, DiagnosticEngine, StatusProfile
from historecon.models import StatusCategory


def stamp(seconds):
    return datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(seconds=seconds)


def test_source_profile_maps_only_explicit_labels():
    profile = StatusProfile(
        name="synthetic-pi-profile",
        mappings={"Vendor Comm Lost": StatusCategory.COMMUNICATION_FAILURE},
        owner_overrides={"COMMUNICATION_FAILURE": "INTEGRATION_TEAM"},
    )
    engine = DiagnosticEngine(DiagnosticConfig(status_profile=profile))
    report = engine.analyze([
        {"tag": "P-1", "timestamp": stamp(0), "status": "Vendor Comm Lost"},
        {"tag": "P-1", "timestamp": stamp(1), "status": "?204"},
    ])
    status_findings = [f for f in report.findings if f.diagnostic_type.startswith("STATUS_")]
    assert len(status_findings) == 1
    assert status_findings[0].suggested_owner == "INTEGRATION_TEAM"
    assert status_findings[0].evidence["profile"] == "synthetic-pi-profile"


def test_status_events_split_into_bounded_per_tag_incidents():
    rows = [
        {"tag": "A", "timestamp": stamp(0), "status": "Bad Input"},
        {"tag": "A", "timestamp": stamp(60), "status": "Bad Input"},
        {"tag": "A", "timestamp": stamp(600), "status": "Bad Input"},
    ]
    report = DiagnosticEngine(DiagnosticConfig(incident_gap_seconds=120)).analyze(rows)
    incidents = [f for f in report.findings if f.diagnostic_type == "BAD_QUALITY_EVENTS"]
    assert len(incidents) == 2
    assert [f.evidence["event_count"] for f in incidents] == [2, 1]


def test_incident_window_does_not_grow_through_transitive_event_chain():
    rows = [
        {"tag": "A", "timestamp": stamp(0), "status": "Bad Input"},
        {"tag": "A", "timestamp": stamp(100), "status": "Bad Input"},
        {"tag": "A", "timestamp": stamp(200), "status": "Bad Input"},
    ]
    report = DiagnosticEngine(DiagnosticConfig(incident_gap_seconds=120)).analyze(rows)
    incidents = [f for f in report.findings if f.diagnostic_type == "BAD_QUALITY_EVENTS"]
    assert len(incidents) == 2
    assert incidents[0].last_observed == stamp(100)
    assert incidents[1].first_observed == stamp(200)


def test_cross_tag_correlation_uses_anchored_window_not_chain():
    rows = [
        {"tag": "A", "timestamp": stamp(0), "status": "Bad Input"},
        {"tag": "B", "timestamp": stamp(100), "status": "Bad Input"},
        {"tag": "C", "timestamp": stamp(200), "status": "Bad Input"},
    ]
    report = DiagnosticEngine(DiagnosticConfig(correlation_window_seconds=120)).analyze(rows)
    correlations = [f for f in report.findings if f.diagnostic_type == "SIMULTANEOUS_STATUS_FAILURE"]
    assert correlations
    assert all((f.last_observed - f.first_observed).total_seconds() <= 120 for f in correlations)
    assert not any(f.affected_tags == ("A", "B", "C") for f in correlations)
