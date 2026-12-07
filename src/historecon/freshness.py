"""Explicit snapshot freshness and sampled-quality overlap diagnostics."""
from collections import defaultdict
from collections.abc import Mapping
from datetime import timedelta
from math import isfinite

from .models import Finding
from .normalize import _timestamp


def analyze_freshness(observations, as_of, expected_cadence):
    """Screen observation arrival, not historian source freshness or sensor failure."""
    if as_of is None or not isinstance(expected_cadence, Mapping):
        raise ValueError("as_of and expected_cadence mapping must be supplied together")
    cutoff = _timestamp(as_of)
    latest = {}
    for row in observations:
        if row.timestamp > cutoff:
            raise ValueError("Observation timestamp is later than as_of")
        latest[row.tag] = max(latest.get(row.tag, row.timestamp), row.timestamp)
    findings, eligibility = [], {}
    for tag, cadence in sorted(expected_cadence.items()):
        if not isinstance(tag, str) or not tag:
            raise ValueError("Expected cadence keys must be nonempty tag strings")
        if isinstance(cadence, bool) or not isinstance(cadence, (int, float)) or not isfinite(cadence) or cadence <= 0:
            raise ValueError("Expected cadence must be positive finite seconds")
        last = latest.get(tag)
        if last is None:
            eligibility[tag] = {"state": "NO_OBSERVATIONS", "expected_cadence_seconds": cadence}
            continue
        elapsed = (cutoff - last).total_seconds()
        threshold = cadence * 2
        stale = elapsed > threshold
        evidence = {"last_observation": last.isoformat(), "as_of": cutoff.isoformat(),
                    "elapsed_seconds": elapsed, "expected_cadence_seconds": cadence,
                    "threshold_seconds": threshold,
                    "interpretation": "No later observation in the supplied snapshot; source failure is not established."}
        eligibility[tag] = {"state": "STALE" if stale else "CURRENT", **evidence}
        if stale:
            findings.append(Finding("TERMINAL_STALENESS", "medium", (tag,),
                                    last, cutoff, evidence, "moderate", "PI_OR_INTEGRATION",
                                    "Verify snapshot completeness, expected cadence and source update history."))
    return findings, {"terminal_freshness": eligibility}


def correlate_quality_runs(findings, minimum_overlap_seconds):
    """Sweep observed spans; report concurrent membership without transitive chains."""
    starts, ends = defaultdict(list), defaultdict(list)
    for f in findings:
        if f.diagnostic_type == "PERSISTENT_DATA_QUALITY_FAILURE" and f.first_observed < f.last_observed:
            starts[f.first_observed].append(f)
            ends[f.last_observed].append(f)
    times = sorted(set(starts) | set(ends))
    active = {}
    result = []
    for left, right in zip(times, times[1:]):
        for f in ends[left]:
            active.pop(id(f), None)
        for f in starts[left]:
            active[id(f)] = f
        tags = tuple(sorted({f.affected_tags[0] for f in active.values()}))
        duration = (right - left).total_seconds()
        if len(tags) < 2 or duration < minimum_overlap_seconds:
            continue
        evidence = {"affected_tag_count": len(tags), "overlap_seconds": duration,
                    "per_tag": {f.affected_tags[0]: {"first_observed": f.first_observed.isoformat(),
                                                    "last_observed": f.last_observed.isoformat(),
                                                    "sample_count": f.evidence["sample_count"]}
                                for f in active.values()},
                    "interpretation": "Overlapping observed bad-sample spans; simultaneous continuous failure and common cause are unverified."}
        result.append(Finding("OVERLAPPING_PERSISTENT_QUALITY_FAILURE", "medium", tags,
                              left, right, evidence, "low", "PI_OR_INTEGRATION",
                              "Check verified shared dependencies and recorded source history."))
    return result
