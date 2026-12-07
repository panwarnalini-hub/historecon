"""Opt-in prioritization of multivariate evidence; never suppress raw findings."""
from bisect import bisect_right
from collections import defaultdict

from .models import Finding


_ANCHOR = "ISOLATION_FOREST_ANOMALY"
_SUPPORT = ("PCA_RECONSTRUCTION_ANOMALY", "MULTIVARIATE_REFERENCE_RANGE_EXCURSION")
_TYPES = frozenset((_ANCHOR, *_SUPPORT))


def _series(findings):
    """Return start times and the best-ending witness seen at each position."""
    starts, witnesses = [], []
    for finding in sorted(findings, key=lambda f: (f.first_observed, f.last_observed, f.finding_id)):
        starts.append(finding.first_observed)
        if not witnesses or finding.last_observed > witnesses[-1].last_observed:
            witnesses.append(finding)
        else:
            witnesses.append(witnesses[-1])
    return starts, witnesses


def triage_multivariate_findings(findings):
    """Prioritize Forest intervals corroborated by PCA or the reference-range screen.

    Matching is by overlapping observed interval, exact tag group, declared mode,
    matching load band, and recorded data. It does not fuse scores, establish
    physical faults, create notifications, or make unsupported intervals healthy.
    Raw findings are not modified. Scope with no evidence is not assessed.
    """
    groups = defaultdict(lambda: defaultdict(list))
    ordinary = set()
    inputs = set()
    for finding in findings:
        if not isinstance(finding, Finding):
            raise TypeError("Expected DiagnosticReport findings")
        if finding.diagnostic_type not in _TYPES:
            continue
        ident = finding.finding_id
        if not isinstance(ident, str) or not ident or ident in inputs:
            raise ValueError("Expected unique multivariate finding IDs")
        inputs.add(ident)
        ordinary.add(ident)
        evidence = finding.evidence
        mode = evidence.get("operating_mode_key")
        band = evidence.get("operating_load_band_index")
        tags = tuple(sorted(set(finding.affected_tags)))
        if (not tags or not isinstance(mode, str) or not mode or
                evidence.get("recorded_values_only") is not True or
                (band is not None and type(band) is not int) or
                finding.last_observed < finding.first_observed):
            continue
        groups[(tags, mode, band)][finding.diagnostic_type].append(finding)
    priority = []
    for (tags, mode, band), kinds in groups.items():
        lookup = [_series(kinds[method]) for method in _SUPPORT if kinds.get(method)]
        for anchor in kinds.get(_ANCHOR, ()):
            support = []
            for starts, witnesses in lookup:
                i = bisect_right(starts, anchor.last_observed) - 1
                if i >= 0:
                    other = witnesses[i]
                    first = max(anchor.first_observed, other.first_observed)
                    last = min(anchor.last_observed, other.last_observed)
                    if first <= last:
                        support.append({"finding_id": other.finding_id, "diagnostic_type": other.diagnostic_type,
                                        "first_observed": first.isoformat(), "last_observed": last.isoformat()})
            if support:
                ordinary.discard(anchor.finding_id)
                ordinary.difference_update(s["finding_id"] for s in support)
                priority.append({
                    "anchor_finding_id": anchor.finding_id,
                    "affected_tags": list(tags),
                    "operating_mode_key": mode,
                    "operating_load_band_index": band,
                    "support": support,
                })
    return {
        "schema_version": 1,
        "policy": "forest_with_overlapping_support",
        "input_finding_count": len(inputs),
        "priority_investigations": sorted(priority, key=lambda x: x["anchor_finding_id"]),
        "other_finding_ids": sorted(ordinary),
        "interpretation": "Review priority only; unprioritized findings still need review. No physical fault established.",
    }
