from datetime import datetime, timedelta, timezone
import pytest
from historecon import DiagnosticConfig, DiagnosticEngine
from historecon.operating_context import OperatingContextPolicy

def rows(modes):
    return [dict(tag="A", timestamp=datetime(2025,1,1,tzinfo=timezone.utc)+timedelta(seconds=10*i),
                 value=5, status="Good", is_recorded=True, operating_mode=mode)
            for i,mode in enumerate(modes)]

def result(modes):
    engine=DiagnosticEngine(DiagnosticConfig(frozen_after_seconds=30))
    policy={"A": OperatingContextPolicy(expected_stable_modes=("STOP",), running_modes=("RUN",))}
    report=engine.analyze(rows(modes), operating_context=policy)
    finding=next(f for f in report.findings if f.diagnostic_type=="POSSIBLE_FROZEN_SIGNAL")
    return finding, finding.evidence["operating_context_assessment"]["per_tag"]["A"]["state"]

@pytest.mark.parametrize("modes,state", [
    (["STOP"]*4,"EXPECTED_STABILITY_PLAUSIBLE"),
    (["RUN"]*4,"RUNNING_MODE_OBSERVED"),
    (["RUN","RUN","STOP","STOP"],"MIXED_OPERATING_CONTEXT"),
    (["RUN","RUN","RUN",None],"INSUFFICIENT_CONTEXT"),
    (["IDLE"]*4,"UNCLASSIFIED_MODE")])
def test_context_states(modes,state):
    finding, actual=result(modes)
    assert actual==state
    original=DiagnosticEngine(DiagnosticConfig(frozen_after_seconds=30)).analyze(rows(modes)).findings[0]
    assert finding.finding_id==original.finding_id
    assert finding.confidence==original.confidence
    assert finding.severity==original.severity

def test_policy_rejects_conflicts():
    with pytest.raises(ValueError):
        OperatingContextPolicy(expected_stable_modes=("STOP",),running_modes=("stop",))
