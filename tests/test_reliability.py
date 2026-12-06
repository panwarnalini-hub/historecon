from datetime import datetime, timedelta, timezone
import math
import pytest

from historecon import AdaptiveConfig, ContextualConfig, DiagnosticEngine, MultivariateConfig, PatternConfig
from historecon.reliability import aggregate_runs, compare
from historecon.benchmark import _engine_options

START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def rows(values, start=0):
    return [dict(tag="A", value=v, timestamp=START+timedelta(hours=start+i),
                 status="Good", operating_mode="RUNNING", operating_load=50)
            for i, v in enumerate(values)]


def test_conservative_flatline_rejects_normal_cycle_and_keeps_constant_signal():
    ref = rows([math.sin(i*math.pi/6) for i in range(180)])
    config = ContextualConfig(flatline_range_fraction=.25, flatline_min_windows=3,
                              flatline_sliding_reference=True)
    normal = DiagnosticEngine().analyze(rows([math.sin(i*math.pi/6) for i in range(48)], 180),
                                        baseline_data=ref, contextual=config)
    frozen = DiagnosticEngine().analyze(rows([0.0]*48, 180), baseline_data=ref, contextual=config)
    assert not any(f.diagnostic_type == "ADAPTIVE_FLATLINE_CANDIDATE" for f in normal.findings)
    assert any(f.diagnostic_type == "ADAPTIVE_FLATLINE_CANDIDATE" for f in frozen.findings)


def test_phase_conditioned_drift():
    ref = rows([math.sin(i*math.pi/6) for i in range(180)])
    config = AdaptiveConfig(seasonal_period_samples=12, scale_floor=.05)
    normal = rows([math.sin(i*math.pi/6) for i in range(48)], 180)
    shifted = rows([math.sin(i*math.pi/6)+1 for i in range(48)], 180)
    a = DiagnosticEngine().analyze(normal, baseline_data=ref, adaptive=config)
    b = DiagnosticEngine().analyze(shifted, baseline_data=ref, adaptive=config)
    assert not any(f.diagnostic_type == "SUSTAINED_SIGNAL_DEVIATION" for f in a.findings)
    assert any(f.diagnostic_type == "SUSTAINED_SIGNAL_DEVIATION" for f in b.findings)
    shifted[0]["timestamp"] += timedelta(minutes=10)
    c = DiagnosticEngine().analyze(shifted, baseline_data=ref, adaptive=config)
    assert c.summary["adaptive_statistics"]["tags"][0]["seasonal_status"] == "INSUFFICIENT_PHASE_EVIDENCE"


def test_opt_in_defaults_and_validation():
    assert _engine_options(True)["multivariate"].forest_features == "raw"
    assert _engine_options(True, "calibrated")["multivariate"].forest_features == "principal_coordinates"
    assert not PatternConfig().report_window_centers
    assert AdaptiveConfig().seasonal_period_samples == 0
    with pytest.raises(ValueError):
        ContextualConfig(flatline_range_fraction=0)
    with pytest.raises(ValueError):
        MultivariateConfig(forest_features="invalid")
    with pytest.raises(ValueError):
        PatternConfig(distance_multiplier=.5)
    with pytest.raises(ValueError):
        AdaptiveConfig(seasonal_period_samples=1)


def test_seed_splits_and_aggregation():
    with pytest.raises(ValueError):
        compare(full=False, development=(42,), evaluation=(42,))
    d = {"aggregate": {"x": dict(tp=1, fp=1, fn=0, tn=2, evaluated_scenarios=1)}}
    m = aggregate_runs([d,d])["x"]
    assert m["tp"] == 2 and m["precision"] == .5 and m["recall"] == 1
    assert m["evaluated_scenarios"] == 2
