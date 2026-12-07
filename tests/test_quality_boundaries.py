from datetime import datetime, timedelta, timezone

import pytest

from historecon import DiagnosticConfig, DiagnosticEngine
from historecon.normalize import normalize_observations


def rows():
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return [dict(tag="sensor", timestamp=start + timedelta(seconds=10*i),
                 value=5.0, status="Good", is_recorded=True) for i in range(7)]


def kinds(data, **kwargs):
    config = DiagnosticConfig(frozen_after_seconds=30, frozen_min_points=4, **kwargs)
    return {f.diagnostic_type for f in DiagnosticEngine(config).analyze(data).findings}


@pytest.mark.parametrize("status", ["Bad Input", "questionable", "unknown-code"])
def test_invalid_quality_breaks_frozen_run(status):
    data = rows()
    assert "POSSIBLE_FROZEN_SIGNAL" in kinds(data)
    data[3]["status"] = status
    assert "POSSIBLE_FROZEN_SIGNAL" not in kinds(data)


def test_duplicate_timestamp_breaks_run():
    data = rows()
    data.append(dict(data[3], value=6))
    assert "POSSIBLE_FROZEN_SIGNAL" not in kinds(data)


def test_interpolated_observation_breaks_recorded_run():
    data = rows()
    data[3]["is_recorded"] = False
    assert "POSSIBLE_FROZEN_SIGNAL" not in kinds(data)


def test_bad_numeric_does_not_trigger_range_rate_or_variability():
    data = rows()
    data[3].update(status="Bad Input", value=1000, engineering_max=10)
    result = kinds(data, rate_of_change_threshold=1, noisy_stddev_threshold=1, noisy_min_points=2)
    assert not result.intersection({"RATE_OF_CHANGE_ANOMALY", "ENGINEERING_RANGE_VIOLATION", "HIGH_VARIABILITY"})


def test_no_rate_across_invalid_boundary():
    data = rows()
    data[3]["status"] = "Bad Input"
    for row in data[4:]:
        row["value"] = 1000
    assert "RATE_OF_CHANGE_ANOMALY" not in kinds(data, rate_of_change_threshold=1)


@pytest.mark.parametrize("value", ["False", "True", 0, 1, None])
def test_reject_ambiguous_provenance(value):
    data = rows()
    data[0]["is_recorded"] = value
    with pytest.raises(ValueError, match="must be a boolean"):
        normalize_observations(data)


def test_missing_provenance_preserves_legacy_default_and_strict_mode_rejects():
    data = rows()
    for row in data:
        del row["is_recorded"]
    assert all(row.is_recorded for row in normalize_observations(data))
    assert "POSSIBLE_FROZEN_SIGNAL" in kinds(data)
    with pytest.raises(ValueError, match="requires explicit"):
        kinds(data, require_explicit_provenance=True)


def test_strict_quality_requires_good_status():
    data = rows()
    data[3].pop("status")
    assert "POSSIBLE_FROZEN_SIGNAL" not in kinds(data, require_good_status=True)
