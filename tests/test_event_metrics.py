from datetime import datetime, timedelta, timezone
import math
import pytest
from historecon import AdaptiveConfig, DiagnosticEngine
from historecon.event_metrics import intervals, score_events
from historecon.benchmark import _engine_options, run_benchmark
from historecon.reliability import DEVELOPMENT_SEEDS, EVALUATION_SEEDS

def test_matching():
    assert intervals({1,2,5}) == [(1,2),(5,5)]
    m = score_events({10,20},{9,10,21},boundary=True)
    assert (m["tp"],m["fp"],m["fn"]) == (2,1,0)
    assert score_events({1,2,3,4,5},{1,2,4,5})["tp"] == 1
    assert score_events({1,2},{8,9})["f1"] == 0
    assert score_events(set(),set())["f1"] is None
    assert score_events({1,3},{2,4},boundary=True)["tp"] == 2

def test_hybrid_preserves_raw_forest():
    a = _engine_options(True,"hybrid")
    assert a["multivariate"].forest_features == "raw"
    assert a["adaptive"].seasonal_baseline_enabled
    assert not _engine_options(False)["adaptive"].seasonal_rate_enabled
    assert not set(DEVELOPMENT_SEEDS) & set(EVALUATION_SEEDS)

def test_seasonal_baseline_and_rate():
    origin = datetime(2025,1,1,tzinfo=timezone.utc)
    def rows(start,n,step=False):
        return [dict(tag="A",timestamp=origin+timedelta(hours=i),
                     value=math.sin(i*math.pi/6)+(2 if step and start+12<=i<start+36 else 0),
                     status="Good",operating_mode="RUNNING",operating_load=50)
                for i in range(start,start+n)]
    ref = rows(0,180)
    settings = AdaptiveConfig(seasonal_period_samples=12,scale_floor=.05,
        seasonal_baseline_enabled=True,seasonal_rate_enabled=True,seasonal_rate_floor=.1/3600)
    engine = DiagnosticEngine()
    normal = engine.analyze(rows(180,48),baseline_data=ref,adaptive=settings)
    fault = engine.analyze(rows(180,48,True),baseline_data=ref,adaptive=settings)
    kinds = {"SEASONAL_BASELINE_DEVIATION","ADAPTIVE_RATE_CHANGE"}
    assert not kinds & {f.diagnostic_type for f in normal.findings}
    assert kinds <= {f.diagnostic_type for f in fault.findings}
    assert len([f for f in fault.findings if f.diagnostic_type=="ADAPTIVE_RATE_CHANGE"]) == 2
    with pytest.raises(ValueError):
        AdaptiveConfig(seasonal_baseline_enabled=True)

def test_hybrid_core_benchmark():
    result = run_benchmark(profile="hybrid")
    assert result["aggregate"]["historical_baseline"]["event"]["tp"] == 1
    assert result["aggregate"]["adaptive_rate"]["event"]["tp"] == 2
