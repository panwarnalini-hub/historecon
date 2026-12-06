from datetime import datetime, timedelta, timezone
import json

import pytest

from historecon import AdaptiveConfig, DiagnosticEngine

START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def rows(values, start=0, tag="A", recorded=True, mode="RUNNING"):
    return [dict(tag=tag, timestamp=START + timedelta(hours=start+i), value=v,
                 status="Good", is_recorded=recorded, operating_mode=mode)
            for i, v in enumerate(values)]


def run(current, history, **kwargs):
    return DiagnosticEngine().analyze(current, baseline_data=history,
                                      adaptive=AdaptiveConfig(**kwargs))


def test_historical_rate_and_sustained_deviation():
    history = rows([10, 11, 9, 10] * 15)
    current = rows([10, 11, 9, 10] * 4 + [30] * 20, start=60)
    result = run(current, history)
    kinds = {f.diagnostic_type for f in result.findings}
    assert "ADAPTIVE_RATE_CHANGE" in kinds
    assert "SUSTAINED_SIGNAL_DEVIATION" in kinds
    assert result.summary["adaptive_statistics"]["tags"][0]["reference_count"] == 60
    json.dumps(result.summary, allow_nan=False)


def test_stable_reference_pattern_no_adaptive_alarm():
    history = rows([10, 11, 9, 10] * 15)
    result = run(rows([10, 11, 9, 10] * 8, start=60), history)
    assert not any(f.diagnostic_type in ("ADAPTIVE_RATE_CHANGE", "SUSTAINED_SIGNAL_DEVIATION")
                   for f in result.findings)


def test_no_lookahead():
    with pytest.raises(ValueError, match="strictly precede"):
        run(rows([10]*20, start=10), rows([10]*60))


def test_interpolated_requires_explicit_opt_in_and_matching_provenance():
    history = rows([10, 11, 9, 10]*15, recorded=False)
    current = rows([30]*20, start=60, recorded=False)
    assert run(current, history).summary["adaptive_statistics"]["tags"][0]["status"] == "INSUFFICIENT_EVIDENCE"
    result = run(current, history, allow_interpolated=True)
    found = next(f for f in result.findings if f.diagnostic_type == "SUSTAINED_SIGNAL_DEVIATION")
    assert found.confidence == "low"
    assert found.evidence["recorded_values_only"] is False
    assert run(current, rows([10,11,9,10]*15), allow_interpolated=True).summary["adaptive_statistics"]["tags"][0]["status"] == "INSUFFICIENT_EVIDENCE"


def test_operating_mode_must_match():
    history = rows([10,11,9,10]*15)
    result = run(rows([30]*20, start=60, mode="STOPPED"), history)
    assert result.summary["adaptive_statistics"]["tags"][0]["status"] == "INSUFFICIENT_EVIDENCE"


def test_pair_relationship_change_and_constant_signal():
    x = list(range(60))
    history = rows(x, tag="A") + rows(x, tag="B")
    now = rows(list(range(20)), start=60, tag="A")
    result = run(now + rows(list(reversed(range(20))), start=60, tag="B"),
                 history, relationship_pairs=(("A","B"),))
    finding = next(f for f in result.findings if f.diagnostic_type == "SENSOR_RELATIONSHIP_CHANGE")
    assert finding.evidence["correlation_delta"] > 1.9
    constant = run(now + rows([4]*20, start=60, tag="B"),
                   history, relationship_pairs=(("A","B"),))
    assert constant.summary["adaptive_statistics"]["relationships"][0]["status"] == "INSUFFICIENT_EVIDENCE"


def test_pelt_detects_large_shift():
    pytest.importorskip("ruptures")
    history = rows([10,11,9,10]*15)
    current = rows([10]*20 + [25]*20, start=60)
    result = run(current, history, change_backend="pelt")
    found = [f for f in result.findings if f.diagnostic_type == "SIGNAL_CHANGE_POINT"]
    assert any(f.first_observed <= START+timedelta(hours=80) <= f.last_observed for f in found)


def test_duplicate_and_bad_samples_do_not_form_rate_intervals():
    history = rows([10,11,9,10]*15)
    current = rows([10]*30, start=60)
    current[14]["status"] = "Bad Input"
    current[14]["value"] = 1000
    current += [dict(current[10], value=1000)]
    result = run(current, history)
    assert not any(f.diagnostic_type == "ADAPTIVE_RATE_CHANGE" for f in result.findings)


def test_zero_spread_does_not_divide_by_zero():
    result = run(rows([11]*20, start=60), rows([10]*60))
    assert not result.summary["adaptive_statistics"]["tags"][0]["drift_eligible"]
    assert not result.summary["adaptive_statistics"]["tags"][0]["rate_eligible"]


def test_default_no_adaptive_summary():
    assert "adaptive_statistics" not in DiagnosticEngine().analyze(rows([1,2])).summary
