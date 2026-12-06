import json
from datetime import datetime, timedelta, timezone
import pytest
from historecon import AvevaPIProfile, DiagnosticEngine, DiagnosticConfig, TagContext

START = datetime(2026, 1, 1, tzinfo=timezone.utc)

def row(tag="A", seconds=0, status="Bad Input", value=None, **kwargs):
    return dict(tag=tag, timestamp=START + timedelta(seconds=seconds),
                status=status, value=value, **kwargs)

def findings(rows, context=None, config=None):
    return DiagnosticEngine(config).analyze(
        rows, investigation_profile=AvevaPIProfile(), tag_context=context).findings

def hypotheses(finding):
    return finding.evidence["source_intelligence"]["hypotheses"]

def test_optional_enrichment_preserves_detection_and_serialization():
    rows = [row(), row(seconds=10)]
    plain = DiagnosticEngine().analyze(rows)
    enriched = DiagnosticEngine().analyze(rows, investigation_profile=AvevaPIProfile())
    assert len(plain.findings) == len(enriched.findings)
    assert "source_intelligence" not in plain.findings[0].evidence
    a, b = plain.findings[0], enriched.findings[0]
    assert (a.finding_id, a.severity, a.confidence) == (b.finding_id, b.severity, b.confidence)
    assert b.evidence["source_intelligence"]["original_recommended_action"] == a.recommended_action
    assert enriched.summary["source_intelligence"]["findings_enriched"] == 1
    json.dumps(b.to_dict(), allow_nan=False)

def test_verified_mapping_failure_ranked_first():
    result = findings([row()], {"A": TagContext(af_attribute="synthetic", mapping_valid=False)})
    first = hypotheses(result[0])[0]
    assert first["code"] == "AF_MAPPING"
    assert first["priority"] == 100
    assert "Caller reports" in first["evidence"][0]
    assert "synthetic" not in json.dumps(result[0].to_dict())

def test_missing_context_is_not_failure_evidence():
    result = findings([row()])
    assert all(h["priority"] < 100 for h in hypotheses(result[0]))
    assert all("not confirmed" in h["interpretation"] for h in hypotheses(result[0]))

def test_shared_interface_evidence_requires_same_known_interface():
    rows = [row("A"), row("B", seconds=1)]
    for context, expected in [
        ({"A": TagContext(interface="I"), "B": TagContext(interface="I")}, True),
        ({"A": TagContext(interface="I"), "B": TagContext(interface="J")}, False),
        ({"A": TagContext(interface="I")}, False),
    ]:
        correlated = next(f for f in findings(rows, context)
                          if f.diagnostic_type == "SIMULTANEOUS_STATUS_FAILURE")
        acquisition = next(h for h in hypotheses(correlated) if h["code"] == "ACQUISITION_HEALTH")
        assert bool(acquisition["evidence"]) == expected

def test_last_good_excludes_future_interpolated_and_unknown():
    rows = [row(seconds=0, status="Good", value=1, is_recorded=False),
            row(seconds=1, status="unknown", value=1),
            row(seconds=2), row(seconds=3, status="Good", value=1)]
    bad = next(f for f in findings(rows) if f.diagnostic_type == "BAD_QUALITY_EVENTS")
    last = next(h for h in hypotheses(bad) if h["code"] == "LAST_GOOD_RECORDED")
    assert "0 of 1" in last["evidence"][0]
    rows.append(row(seconds=-1, status="Good", value=1))
    bad = next(f for f in findings(rows) if f.diagnostic_type == "BAD_QUALITY_EVENTS")
    last = next(h for h in hypotheses(bad) if h["code"] == "LAST_GOOD_RECORDED")
    assert "1 of 1" in last["evidence"][0]

def test_frozen_process_context_ranks_stability_without_confirming_fault():
    rows = [row(seconds=i*10, status="Good", value=5) for i in range(4)]
    result = findings(rows, {"A": TagContext(process_running=False, compression_enabled=True)},
                      DiagnosticConfig(frozen_after_seconds=20))
    frozen = next(f for f in result if f.diagnostic_type == "POSSIBLE_FROZEN_SIGNAL")
    assert hypotheses(frozen)[0]["code"] == "PROCESS_STABILITY"

def test_invalid_context_rejected():
    with pytest.raises(TypeError):
        TagContext(mapping_valid="false")
    with pytest.raises(TypeError):
        findings([row()], {"A": {}})
    with pytest.raises(ValueError):
        DiagnosticEngine().analyze([row()], tag_context={})
