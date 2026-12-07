from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json

import pytest

from historecon import Finding
from historecon.triage import triage_multivariate_findings

START = datetime(2025, 1, 1, tzinfo=timezone.utc)
FOREST = "ISOLATION_FOREST_ANOMALY"
PCA = "PCA_RECONSTRUCTION_ANOMALY"
RANGE = "MULTIVARIATE_REFERENCE_RANGE_EXCURSION"


def sample(ident, kind, start=0, last=5, tags=("A", "B"), mode="RUNNING", band=1, recorded=True):
    return Finding(kind, "medium", tags, START+timedelta(seconds=start),
                   START+timedelta(seconds=last), {"operating_mode_key": mode,
                   "operating_load_band_index": band, "recorded_values_only": recorded},
                   "moderate", "operations", "inspect", ident)


def test_overlapping_support_marks_one_investigation_and_preserves_raw_evidence():
    findings = [sample("forest", FOREST), sample("pca", PCA, 3, 8),
                sample("range", RANGE, 4, 10), sample("other", PCA, 15, 20)]
    before = deepcopy(findings)
    result = triage_multivariate_findings(findings)
    assert result["input_finding_count"] == 4
    assert result["other_finding_ids"] == ["other"]
    assert findings == before
    assert result == triage_multivariate_findings(reversed(findings))
    row, = result["priority_investigations"]
    assert row["anchor_finding_id"] == "forest"
    assert [s["finding_id"] for s in row["support"]] == ["pca", "range"]
    assert row["support"][0]["first_observed"] == (START+timedelta(seconds=3)).isoformat()
    assert row["support"][0]["last_observed"] == (START+timedelta(seconds=5)).isoformat()
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("kwargs", [
    {"tags": ("A", "C")}, {"mode": "STOPPED"}, {"band": 2}, {"recorded": False},
    {"start": 6, "last": 10}, {"mode": None},
])
def test_no_priority_without_compatible_overlapping_evidence(kwargs):
    result = triage_multivariate_findings([sample("forest", FOREST), sample("pca", PCA, **kwargs)])
    assert not result["priority_investigations"]
    assert result["other_finding_ids"] == ["forest", "pca"]


def test_pca_and_range_are_not_sufficient_and_earlier_long_overlap_is_not_lost():
    lone = [sample("pca", PCA, 0, 20), sample("range", RANGE), sample("short", PCA, 1, 2)]
    assert triage_multivariate_findings(lone)["other_finding_ids"] == ["pca", "range", "short"]
    r = triage_multivariate_findings(lone + [sample("forest", FOREST, 10, 15)])
    assert r["priority_investigations"][0]["support"][0]["finding_id"] == "pca"


def test_requires_unique_finding_ids():
    finding = sample("same", PCA)
    with pytest.raises(ValueError, match="unique"):
        triage_multivariate_findings([finding, finding])
