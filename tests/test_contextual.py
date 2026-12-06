from datetime import datetime, timedelta, timezone
import json
import pytest

from historecon import DiagnosticEngine, ContextualConfig, AdaptiveConfig

START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def rows(tag, values, start=0, recorded=True, mode="RUNNING"):
    return [dict(tag=tag, value=v, timestamp=START+timedelta(hours=start+i),
                 status="Good", is_recorded=recorded, operating_mode=mode,
                 operating_load=50) for i,v in enumerate(values)]


def run(current, reference, **kwargs):
    return DiagnosticEngine().analyze(current, baseline_data=reference,
                                      contextual=ContextualConfig(**kwargs))


def test_learned_flatline_from_variable_reference():
    ref = rows("A", list(range(12))*15)
    now = rows("A", [5]*24, 180)
    result = run(now, ref)
    found = next(f for f in result.findings if f.diagnostic_type == "ADAPTIVE_FLATLINE_CANDIDATE")
    assert found.evidence["historical_range_limit"] == 11
    assert found.evidence["observed_samples"] == 24
    json.dumps(found.to_dict(), allow_nan=False)


def test_stable_reference_not_a_frozen_sensor():
    result = run(rows("A", [5]*24, 180), rows("A", [5]*180))
    assert not any(f.diagnostic_type == "ADAPTIVE_FLATLINE_CANDIDATE" for f in result.findings)
    assert result.summary["contextual_sensor_models"]["flatlines"][0]["status"] == "REFERENCE_INCLUDES_FLAT_WINDOWS"


def test_missing_and_bad_values_break_flatline():
    ref = rows("A", list(range(12))*15)
    now = rows("A", [5]*23, 180)
    now[11]["status"] = "Bad Input"
    assert not any(f.diagnostic_type == "ADAPTIVE_FLATLINE_CANDIDATE" for f in run(now, ref).findings)


def test_interpolated_opt_in():
    ref = rows("A", list(range(12))*15, recorded=False)
    now = rows("A", [5]*24, 180, recorded=False)
    assert not run(now, ref).findings
    result = run(now, ref, sampling=AdaptiveConfig(allow_interpolated=True))
    found = next(f for f in result.findings if f.diagnostic_type == "ADAPTIVE_FLATLINE_CANDIDATE")
    assert found.confidence == "low"


def test_lookahead_rejected():
    with pytest.raises(ValueError, match="strictly precede"):
        run(rows("A", [5]*24, 10), rows("A", [5]*180))


def reference():
    x = list(range(10))*15
    return rows("X", x) + rows("Y", [2*v+5+0.01*((i%3)-1) for i,v in enumerate(x)])


def test_contextual_expected_values_detect_flat_target():
    pytest.importorskip("sklearn")
    x = list(range(10))*3
    now = rows("X", x, 150) + rows("Y", [5]*30, 150)
    result = run(now, reference(), relationships=(("Y", ("X",)),), residual_floor=0.1)
    model = result.summary["contextual_sensor_models"]["models"][0]
    assert model["status"] == "SCREENED"
    assert model["validation_r2"] > 0.99
    found = [f for f in result.findings if f.diagnostic_type == "CONTEXTUAL_SENSOR_DEVIATION"]
    assert found and all(f.evidence["target"] == "Y" for f in found)


def test_healthy_target_and_extrapolation():
    pytest.importorskip("sklearn")
    x = list(range(10))*3 + [100]*5
    now = rows("X", x, 150) + rows("Y", [2*v+5 for v in x], 150)
    result = run(now, reference(), relationships=(("Y", ("X",)),), residual_floor=0.1)
    assert not any(f.diagnostic_type == "CONTEXTUAL_SENSOR_DEVIATION" for f in result.findings)
    assert result.summary["contextual_sensor_models"]["models"][0]["out_of_domain_count"] == 5


def test_model_not_validated_on_unpredictable_reference():
    pytest.importorskip("sklearn")
    x = list(range(10))*15
    ref = rows("X", x) + rows("Y", [1 if i%20 < 10 else 9 for i in range(150)])
    now = rows("X", x[:30], 150) + rows("Y", [999]*30, 150)
    result = run(now, ref, relationships=(("Y", ("X",)),))
    assert result.summary["contextual_sensor_models"]["models"][0]["status"] == "MODEL_NOT_VALIDATED"
    assert not any(f.diagnostic_type == "CONTEXTUAL_SENSOR_DEVIATION" for f in result.findings)


def test_default_api_unchanged():
    assert "contextual_sensor_models" not in DiagnosticEngine().analyze([]).summary
