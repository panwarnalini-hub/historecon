"""Opt-in investigation grouping; never changes detector findings or imputes faults."""
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from math import isfinite

from .adaptive import AdaptiveConfig, _segments

# Boundary findings are deliberately excluded: adjacent boundaries can be
# separate transitions. Quality incidents already have dedicated reconstruction.
INTERVAL_TYPES = frozenset({
    "CONTEXTUAL_SENSOR_DEVIATION", "PCA_RECONSTRUCTION_ANOMALY",
    "ISOLATION_FOREST_ANOMALY", "ADAPTIVE_FLATLINE_CANDIDATE",
    "SUSTAINED_SIGNAL_DEVIATION", "SEASONAL_BASELINE_DEVIATION",
    "TEMPORAL_PATTERN_ANOMALY", "MULTIVARIATE_REFERENCE_RANGE_EXCURSION",
})


@dataclass(frozen=True)
class ConsolidationConfig:
    expected_interval_seconds: float = 3600
    max_unflagged_samples: int = 1
    max_incident_samples: int = 120
    max_work: int = 1000000

    def __post_init__(self):
        if (isinstance(self.expected_interval_seconds, bool)
                or not isinstance(self.expected_interval_seconds, (int, float))
                or not isfinite(self.expected_interval_seconds)
                or self.expected_interval_seconds <= 0):
            raise ValueError("Expected interval must be positive and finite")
        for name in ("max_unflagged_samples", "max_incident_samples", "max_work"):
            value = getattr(self, name)
            if type(value) is not int or value < (0 if name == "max_unflagged_samples" else 1):
                raise ValueError("Invalid " + name)


def consolidate_findings(findings, observations, config, settings):
    if not isinstance(settings, ConsolidationConfig):
        raise TypeError("consolidation must be ConsolidationConfig")
    cadence = settings.expected_interval_seconds
    # Assign each unique eligible timestamp to a contiguous run; missing,
    # duplicate, bad quality and provenance/context changes are hard boundaries.
    sampling = AdaptiveConfig(expected_interval_seconds=cadence, gap_factor=1,
                              allow_interpolated=True, allow_unknown_mode=True)
    segments = _segments(observations, config, sampling)
    index = {}
    work = 0
    def abort():
        return {"status": "WORK_BUDGET_EXCEEDED", "incidents": [],
                "interpretation": "No partial consolidation returned."}
    for key, runs in segments.items():
        for run in runs:
            number = 0
            previous = None
            for row in run:
                work += 1
                if work > settings.max_work:
                    return abort()
                if previous is not None and abs((row.timestamp-previous).total_seconds()-cadence)>1e-6:
                    number += 1
                index[(row.tag,row.timestamp)] = (key[1:], id(run), number)
                previous = row.timestamp
    groups = defaultdict(list)
    skipped = []
    seen = set()
    for f in findings:
        work += 1
        if work > settings.max_work:
            return abort()
        if f.diagnostic_type not in INTERVAL_TYPES or f.finding_id in seen:
            continue
        seen.add(f.finding_id)
        ctx = tuple(f.evidence.get(k) for k in
                    ("operating_mode_key","operating_load_band_index","recorded_values_only"))
        tags = tuple(sorted(set(f.affected_tags)))
        target = f.evidence.get("target")
        if not f.finding_id or not tags or ctx[0] is None or ctx[1] is None or type(ctx[2]) is not bool:
            skipped.append(f.finding_id)
            continue
        run_keys = []
        for tag in tags:
            start = index.get((tag,f.first_observed))
            end = index.get((tag,f.last_observed))
            if not start or start != end or start[0] != ctx:
                break
            run_keys.append(start[1:])
        if len(run_keys) != len(tags):
            skipped.append(f.finding_id)
            continue
        if f.last_observed < f.first_observed or (f.last_observed-f.first_observed).total_seconds() > cadence*(settings.max_incident_samples-1):
            skipped.append(f.finding_id)
            continue
        groups[(f.diagnostic_type,tags,target,ctx,tuple(run_keys))].append(f)
    incidents = []
    def emit(key, items):
        kind,tags,target,ctx,_ = key
        coverage = []
        for f in items:
            first,last = f.first_observed,f.last_observed
            if coverage and (first-coverage[-1][1]).total_seconds() <= cadence:
                coverage[-1] = (coverage[-1][0],max(last,coverage[-1][1]))
            else:
                coverage.append((first,last))
        # Preserve all unsupported times, even when grouped for investigation.
        gaps = [{"after": a[1].isoformat(), "before": b[0].isoformat(),
                 "unflagged_samples": max(0,round((b[0]-a[1]).total_seconds()/cadence)-1)}
                for a,b in zip(coverage,coverage[1:]) if (b[0]-a[1]).total_seconds()>cadence]
        first,last = coverage[0][0],coverage[-1][1]
        ids = sorted({f.finding_id for f in items})
        ident = sha256(json.dumps([kind,tags,target,ctx,ids],separators=(",",":")).encode()).hexdigest()[:20]
        incidents.append(dict(incident_id=ident, diagnostic_type=kind, affected_tags=list(tags),
            target=target, operating_context=list(ctx), first_observed=first.isoformat(),
            last_observed=last.isoformat(), supporting_finding_ids=ids,
            supported_intervals=[{"first":a.isoformat(),"last":b.isoformat()} for a,b in coverage],
            unflagged_gaps=gaps, continuous_fault_established=False,
            interpretation="Investigation envelope only; unflagged samples are not labelled abnormal."))
    for key, items in sorted(groups.items(),key=lambda x: repr(x[0][:4])):
        active = []
        last = None
        for f in sorted(items,key=lambda f:(f.first_observed,f.last_observed,f.finding_id)):
            if active and ((f.first_observed-last).total_seconds() > cadence*(1+settings.max_unflagged_samples)
                           or (max(last,f.last_observed)-active[0].first_observed).total_seconds() >
                              cadence*(settings.max_incident_samples-1)):
                emit(key,active)
                active=[]
            active.append(f)
            last=max(last,f.last_observed) if len(active)>1 else f.last_observed
        if active:
            emit(key,active)
    return {"status":"COMPLETE","incidents":sorted(incidents,key=lambda x:(x["first_observed"],x["incident_id"])),
            "skipped_finding_ids":sorted(set(skipped)), "eligible_findings":sum(len(v) for v in groups.values()),
            "interpretation":"Grouping is for investigation, not continuous failure or alert lifecycle."}
