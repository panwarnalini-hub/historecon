from datetime import datetime, timedelta, timezone
import json

import pytest

from historecon import AssessmentConfig, DiagnosticConfig, DiagnosticEngine, TagContext, SensorHealthConfig
from historecon.assessment import assess_findings
from historecon.models import Finding, NormalizedObservation

START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def finding(kind, fid, tags=("A",), start=0, end=5, **extra):
    evidence = dict(operating_mode_key="running", operating_load_band_index=10,
                    recorded_values_only=True)
    evidence.update(extra)
    return Finding(kind, "medium", tags, START+timedelta(hours=start),
                   START+timedelta(hours=end), evidence, "moderate",
                   "OPERATIONS", "Investigate", fid)


def observations(tags=("A", "B"), **kwargs):
    return [NormalizedObservation(tag, START+timedelta(hours=i), 10.0,
                kwargs.get("status", "Good"), is_recorded=kwargs.get("recorded", True),
                operating_mode="RUNNING", operating_load=50)
            for tag in tags for i in range(10)]


def combine(findings, data=None, context=None, settings=None):
    return assess_findings(findings, observations() if data is None else data,
        DiagnosticConfig(), settings or AssessmentConfig(), context)


def frozen():
    return [finding("ADAPTIVE_FLATLINE_CANDIDATE", "flat"),
            finding("CONTEXTUAL_SENSOR_DEVIATION", "model", ("A", "B"), 3, 8, target="A")]


def test_frozen_overlap_and_source_linkage():
    raw = frozen()
    original = [f.to_dict() for f in raw]
    result = combine(raw, context={"A": TagContext(process_running=True)})
    item = result["assessments"][0]
    assert item["classification"] == "SUSPECTED_FROZEN_SENSOR"
    assert item["affected_tags"] == ["A"]
    assert item["dependency_tags"] == ["B"]
    assert item["first_observed"] == (START+timedelta(hours=3)).isoformat()
    assert item["last_observed"] == (START+timedelta(hours=5)).isoformat()
    assert item["supporting_finding_ids"] == ["flat", "model"]
    assert item["status"] == "CORROBORATED"
    assert [f.to_dict() for f in raw] == original
    json.dumps(result, allow_nan=False)


def test_duplicate_detectors_do_not_create_extra_families():
    raw = frozen()
    raw += [raw[0], finding("POSSIBLE_FROZEN_SIGNAL", "another_flat")]
    items = combine(raw)["assessments"]
    assert len(items) == 1
    assert len(items[0]["evidence_families"]) == 2
    assert items[0]["supporting_finding_ids"] == ["another_flat", "flat", "model"]


@pytest.mark.parametrize("model", [
    finding("CONTEXTUAL_SENSOR_DEVIATION", "model", ("A", "B"), 6, 8, target="A"),
    finding("CONTEXTUAL_SENSOR_DEVIATION", "model", ("B", "A"), target="B"),
    finding("CONTEXTUAL_SENSOR_DEVIATION", "model", ("A", "B"), target="A", recorded_values_only=False),
    finding("CONTEXTUAL_SENSOR_DEVIATION", "model", ("A", "B"), target="A", operating_mode_key="stopped"),
    finding("CONTEXTUAL_SENSOR_DEVIATION", "model", ("A", "B"), target="A", operating_load_band_index=20),
])
def test_no_fusion_for_mismatched_scope_time_or_context(model):
    assert not combine([frozen()[0], model])["assessments"]


def test_interpolated_evidence_is_qualified():
    raw = frozen()
    for f in raw:
        f.evidence["recorded_values_only"] = False
    item = combine(raw, observations(recorded=False),
        {"A": TagContext(process_running=True)})["assessments"][0]
    assert item["status"] == "QUALIFIED_CORROBORATION"
    assert any("Interpolated" in x for x in item["limitations"])


def test_bad_predictor_and_stopped_process_conflicts():
    raw = frozen()+[finding("PERSISTENT_DATA_QUALITY_FAILURE", "quality", ("B",), 4, 6)]
    item = combine(raw, context={"A": TagContext(process_running=False)})["assessments"][0]
    assert item["status"] == "EVIDENCE_CONFLICT"
    assert item["priority"] == "LOW"
    assert item["conflicting_finding_ids"] == ["quality"]
    assert "Caller reports stopped process" in item["conflicts"]


def test_actual_bad_values_cannot_be_hidden_by_missing_quality_findings():
    item = combine(frozen(), observations(status="Bad Input"))["assessments"][0]
    assert item["status"] == "EVIDENCE_CONFLICT"


def test_multivariate_requires_same_group():
    pca = finding("PCA_RECONSTRUCTION_ANOMALY", "pca", ("A", "B"))
    forest = finding("ISOLATION_FOREST_ANOMALY", "forest", ("B", "A"))
    item = combine([pca, forest])["assessments"][0]
    assert item["classification"] == "CORROBORATED_MULTIVARIATE_ANOMALY"
    assert item["affected_tags"] == ["A", "B"]
    assert not combine([pca, finding("ISOLATION_FOREST_ANOMALY", "other", ("B", "C"))])["assessments"]


def test_temporal_and_sustained_rules():
    raw = [finding("SIGNAL_CHANGE_POINT", "pelt", start=3, end=4),
           finding("TEMPORAL_PATTERN_ANOMALY", "shape"),
           finding("SUSTAINED_SIGNAL_DEVIATION", "ewma"),
           frozen()[1]]
    items = combine(raw)["assessments"]
    assert {x["classification"] for x in items} == {
        "OPERATING_PATTERN_CHANGE", "CORROBORATED_SUSTAINED_DEVIATION"}


def test_shared_quality_not_independent_votes():
    raw = [finding("SIMULTANEOUS_PERSISTENT_QUALITY_FAILURE", "shared", ("A", "B")),
           finding("PERSISTENT_DATA_QUALITY_FAILURE", "a"),
           finding("PERSISTENT_DATA_QUALITY_FAILURE", "b", ("B",))]
    item = combine(raw, context={"A": TagContext(interface="connector"), "B": TagContext(interface="connector")})["assessments"][0]
    assert item["classification"] == "SHARED_DATA_QUALITY_INVESTIGATION"
    assert item["evidence_families"] == ["source_quality"]
    assert item["shared_interface_supplied"]
    assert item["priority"] == "HIGH"


def test_budget_abstains_without_partial_results():
    result = combine(frozen(), settings=AssessmentConfig(max_comparisons=1))
    assert result["status"] == "WORK_BUDGET_EXCEEDED"
    assert result["assessments"] == []


def test_default_engine_and_integrated_quality_assessment():
    assert "sensor_health_assessments" not in DiagnosticEngine().analyze([]).summary
    data = [dict(tag=tag, timestamp=START+timedelta(hours=i), value=None,
                 status="Bad Input", is_recorded=False)
            for tag in ("A", "B") for i in range(8)]
    report = DiagnosticEngine().analyze(data, sensor_health=SensorHealthConfig(),
                                       assessment=AssessmentConfig())
    assessment = report.summary["sensor_health_assessments"]["assessments"][0]
    assert assessment["classification"] == "SHARED_DATA_QUALITY_INVESTIGATION"
    assert set(assessment["supporting_finding_ids"]) <= {f.finding_id for f in report.findings}
