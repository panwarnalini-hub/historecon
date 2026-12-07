from datetime import datetime, timedelta, timezone
import pytest
from historecon import DiagnosticConfig, DiagnosticEngine, AdaptiveConfig
from historecon.model_quality import ModelQualityPolicy

START = datetime(2025,1,1,tzinfo=timezone.utc)

def rows(start, n, value=5):
    return [dict(tag="A", timestamp=START+timedelta(hours=start+i), value=value,
                 status="Good", is_recorded=True, operating_mode="RUN") for i in range(n)]

def run(current, ref, policy=None, **kwargs):
    engine=DiagnosticEngine(DiagnosticConfig(baseline_min_points=2))
    return engine.analyze(current, baseline_data=ref,
                          model_quality=policy or ModelQualityPolicy(minimum_reference_points=2), **kwargs)

def test_clean_gate_preserves_baseline():
    report=run(rows(10,2,10),rows(0,4))
    assert report.summary["model_quality"]["eligible"]
    assert any(f.diagnostic_type=="HISTORICAL_BASELINE_DEVIATION" for f in report.findings)

@pytest.mark.parametrize("field,value,reason", [
    ("status","Bad Input","INSUFFICIENT_GOOD_FRACTION"),
    ("status",None,"MISSING_STATUS"),
    ("operating_mode",None,"UNKNOWN_MODE"),
    ("is_recorded",False,"INTERPOLATED_INPUT"),
    ("operating_load",float("inf"),"NONFINITE_LOAD")])
def test_invalid_inputs_abstain(field,value,reason):
    current=rows(10,2,10)
    current[0][field]=value
    report=run(current,rows(0,4))
    gate=report.summary["model_quality"]
    assert not gate["eligible"]
    assert reason in gate["per_tag"]["A"]["current"]["reasons"]
    assert not any(f.diagnostic_type=="HISTORICAL_BASELINE_DEVIATION" for f in report.findings)

def test_duplicate_reference_abstains():
    ref=rows(0,4)
    ref.append(dict(ref[0]))
    report=run(rows(10,2,10),ref)
    assert "DUPLICATE_TIMESTAMPS" in report.summary["model_quality"]["per_tag"]["A"]["reference"]["reasons"]

def test_temporal_leakage_abstains_all_optional_models():
    report=run(rows(2,4,10),rows(0,4),adaptive=AdaptiveConfig())
    assert not report.summary["model_quality"]["eligible"]
    assert "GLOBAL_REFERENCE_NOT_STRICTLY_EARLIER" in report.summary["model_quality"]["reasons"]
    assert "adaptive_statistics" not in report.summary

def test_missing_provenance_rejected():
    current=rows(10,2)
    del current[0]["is_recorded"]
    with pytest.raises(ValueError,match="requires explicit"):
        run(current,rows(0,4))

def test_bad_quality_findings_still_available():
    current=rows(10,2)
    current[0]["status"]="Bad Input"
    report=run(current,rows(0,4))
    assert any(f.diagnostic_type=="BAD_QUALITY_EVENTS" for f in report.findings)
