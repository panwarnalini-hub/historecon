from datetime import datetime, timedelta, timezone
import math
import json

import pytest

from historecon import AdaptiveConfig, DiagnosticEngine, PatternConfig

START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def rows(values, start=0, recorded=True, mode="RUNNING"):
    return [dict(tag="A", timestamp=START+timedelta(hours=start+i),
                 value=v, status="Good", operating_mode=mode,
                 operating_load=50, is_recorded=recorded)
            for i,v in enumerate(values)]


def cycle(n):
    return [math.sin(i*math.pi/6) for i in range(n)]


def run(current, reference, **kwargs):
    pytest.importorskip("stumpy")
    return DiagnosticEngine().analyze(current, baseline_data=reference,
        patterns=PatternConfig(tags=("A",), **kwargs))


def patterns(report):
    return [f for f in report.findings if f.diagnostic_type == "TEMPORAL_PATTERN_ANOMALY"]


def test_unusual_waveform_and_nearest_historical_match():
    result = run(rows([(-1)**i for i in range(48)], 240), rows(cycle(240)))
    assert patterns(result)
    finding = patterns(result)[0]
    assert finding.evidence["maximum_distance"] > finding.evidence["distance_limit"]
    assert datetime.fromisoformat(finding.evidence["nearest_reference_end"]) < START+timedelta(hours=168)
    json.dumps(finding.to_dict(), allow_nan=False)
    json.dumps(result.summary, allow_nan=False)


def test_recurring_shape_and_affine_scaling():
    result = run(rows([10+4*v for v in cycle(48)], 240), rows(cycle(240)))
    assert not patterns(result)
    assert result.summary["temporal_pattern_intelligence"]["tags"][0]["status"] == "SCREENED"


def test_constant_current_is_not_shape_anomaly():
    result = run(rows([5]*48, 240), rows(cycle(240)))
    entry = result.summary["temporal_pattern_intelligence"]["tags"][0]
    assert entry["status"] == "NO_VALID_CURRENT_WINDOWS"
    assert entry["constant_windows_excluded"] == 37
    assert not patterns(result)


def test_constant_reference_is_ineligible():
    result = run(rows(cycle(48), 240), rows([5]*240))
    assert result.summary["temporal_pattern_intelligence"]["tags"][0]["status"] == "INSUFFICIENT_EVIDENCE"


def test_missing_bad_duplicate_and_irregular_samples_break_windows():
    current = rows(cycle(47), 240)
    current[11]["status"] = "Bad Input"
    current.append(dict(current[23]))
    current[35]["timestamp"] += timedelta(minutes=20)
    result = run(current, rows(cycle(240)))
    entry = result.summary["temporal_pattern_intelligence"]["tags"][0]
    assert entry["current_windows"] == 0
    assert not patterns(result)


def test_provenance_opt_in():
    current, reference = rows(cycle(48), 240, False), rows(cycle(240), recorded=False)
    assert run(current, reference).summary["temporal_pattern_intelligence"]["tags"][0]["status"] == "INSUFFICIENT_EVIDENCE"
    result = run(current, reference, sampling=AdaptiveConfig(allow_interpolated=True))
    assert result.summary["temporal_pattern_intelligence"]["tags"][0]["status"] == "SCREENED"


def test_mismatched_context():
    result = run(rows(cycle(48), 240, mode="STOPPED"), rows(cycle(240)))
    assert result.summary["temporal_pattern_intelligence"]["tags"][0]["status"] == "INSUFFICIENT_EVIDENCE"


def test_reference_overlap_rejected():
    with pytest.raises(ValueError, match="strictly precede"):
        run(rows(cycle(48), 100), rows(cycle(240)))


@pytest.mark.parametrize("kwargs, status", [
    ({"max_points_per_context": 100}, "POINT_BUDGET_EXCEEDED"),
    ({"max_join_comparisons": 100}, "JOIN_BUDGET_EXCEEDED"),
])
def test_work_budgets(kwargs, status):
    result = run(rows(cycle(48), 240), rows(cycle(240)), **kwargs)
    assert result.summary["temporal_pattern_intelligence"]["tags"][0]["status"] == status


def test_default_and_config_validation():
    assert "temporal_pattern_intelligence" not in DiagnosticEngine().analyze([]).summary
    with pytest.raises(ValueError):
        PatternConfig(window_samples=2)
    with pytest.raises(ValueError):
        PatternConfig(tags=("A", "A"))
