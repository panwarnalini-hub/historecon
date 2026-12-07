from datetime import datetime, timedelta, timezone
from historecon import DiagnosticConfig, DiagnosticEngine
from historecon.operating_context import OperatingContextPolicy
from historecon.model_quality import ModelQualityPolicy

def test_context_survives_model_gate_abstention():
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = [dict(tag="A", timestamp=start+timedelta(seconds=i*10),
                 value=5, status="Good", is_recorded=True, operating_mode="STOP")
            for i in range(4)]
    report = DiagnosticEngine(DiagnosticConfig(frozen_after_seconds=30)).analyze(
        rows, baseline_data=[], model_quality=ModelQualityPolicy(),
        operating_context={"A": OperatingContextPolicy(expected_stable_modes=("STOP",))})
    assert not report.summary["model_quality"]["eligible"]
    assert report.summary["operating_context"]["counts"]["EXPECTED_STABILITY_PLAUSIBLE"] == 1
    finding = next(f for f in report.findings if f.diagnostic_type=="POSSIBLE_FROZEN_SIGNAL")
    assert finding.evidence["operating_context_assessment"]["per_tag"]["A"]["state"] == "EXPECTED_STABILITY_PLAUSIBLE"
