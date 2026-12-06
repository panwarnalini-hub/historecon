from collections import defaultdict
from hashlib import sha256
from statistics import pstdev
from typing import List, Optional
import math

from .classifier import classify_status
from .config import DiagnosticConfig
from .models import DiagnosticReport, Finding, StatusCategory
from .normalize import normalize_observations
from .incidents import reconstruct_status_findings, correlate_status_incidents


class DiagnosticEngine:
    """Run explainable diagnostics over historian-style observations."""

    def __init__(self, config: Optional[DiagnosticConfig] = None):
        self.config = config or DiagnosticConfig()

    def analyze(self, data) -> DiagnosticReport:
        observations = normalize_observations(data)
        by_tag = defaultdict(list)
        for obs in observations:
            by_tag[obs.tag].append(obs)

        findings: List[Finding] = []
        bad_events = []
        for obs in observations:
            category = classify_status(obs.status, self.config)
            if category in {
                StatusCategory.BAD_QUALITY,
                StatusCategory.QUESTIONABLE_QUALITY,
                StatusCategory.COMMUNICATION_FAILURE,
                StatusCategory.EQUIPMENT_FAILURE,
                StatusCategory.ACCESS_OR_CONFIGURATION,
            }:
                bad_events.append((obs, category))

        findings.extend(reconstruct_status_findings(bad_events, self.config))
        for tag, series in by_tag.items():
            findings.extend(self._tag_diagnostics(tag, series))
        findings.extend(correlate_status_incidents(bad_events, self.config.correlation_window_seconds))

        for finding in findings:
            finding.finding_id = self._finding_id(finding)
        findings.sort(key=lambda f: (f.first_observed, f.diagnostic_type, f.affected_tags))
        counts = defaultdict(int)
        for finding in findings:
            counts[finding.diagnostic_type] += 1
        return DiagnosticReport(
            findings=findings,
            observations_analyzed=len(observations),
            tags_analyzed=len(by_tag),
            summary={"findings_by_type": dict(counts), "status_events": len(bad_events)},
        )

    def _status_findings(self, events):
        grouped = defaultdict(list)
        for obs, category in events:
            grouped[(obs.tag, category)].append(obs)
        result = []
        for (tag, category), rows in grouped.items():
            rows.sort(key=lambda row: row.timestamp)
            raw_statuses = sorted({row.status for row in rows if row.status is not None})
            owner, action, severity = self._routing(category)
            result.append(Finding(
                diagnostic_type="BAD_QUALITY_EVENTS" if category == StatusCategory.BAD_QUALITY
                    else f"STATUS_{category.value}",
                severity=severity, affected_tags=(tag,),
                first_observed=rows[0].timestamp, last_observed=rows[-1].timestamp,
                evidence={
                    "raw_statuses": raw_statuses, "event_count": len(rows),
                    "null_value_count": sum(row.value is None for row in rows),
                    "timestamps": [row.timestamp.isoformat() for row in rows[:100]],
                    "status_category": category.value,
                },
                confidence="high" if len(rows) > 1 else "moderate",
                suggested_owner=owner, recommended_action=action,
            ))
        return result

    def _tag_diagnostics(self, tag, rows):
        findings = []
        numeric = [row for row in rows if _is_number(row.value)]
        numeric.sort(key=lambda row: row.timestamp)
        intervals = [row.sampling_interval_seconds for row in rows if row.sampling_interval_seconds]
        stale_after = min(intervals) * 2 if intervals else self.config.stale_after_seconds
        if stale_after and len(rows) >= 2:
            for left, right in zip(rows, rows[1:]):
                gap = (right.timestamp - left.timestamp).total_seconds()
                if gap > stale_after:
                    findings.append(Finding(
                        "STALE_DATA_GAP", "medium", (tag,), left.timestamp, right.timestamp,
                        {"gap_seconds": gap, "threshold_seconds": stale_after},
                        "moderate", "PI_OR_INTEGRATION",
                        "Investigate expected update cadence, source availability and acquisition/interface health."
                    ))

        recorded = [row for row in numeric if row.is_recorded]
        threshold = self.config.frozen_after_seconds
        if threshold and len(recorded) >= self.config.frozen_min_points:
            run = [recorded[0]]
            for current in recorded[1:]:
                previous = run[-1]
                same = abs(float(current.value) - float(previous.value)) <= self.config.frozen_tolerance
                within = (current.timestamp - previous.timestamp).total_seconds() <= threshold
                if same and within:
                    run.append(current)
                else:
                    if len(run) >= self.config.frozen_min_points:
                        findings.append(self._frozen_finding(tag, run, threshold))
                    run = [current]
            if len(run) >= self.config.frozen_min_points:
                findings.append(self._frozen_finding(tag, run, threshold))

        if self.config.noisy_stddev_threshold is not None and len(numeric) >= self.config.noisy_min_points:
            values = [float(row.value) for row in numeric]
            sd = pstdev(values)
            if sd > self.config.noisy_stddev_threshold:
                findings.append(Finding(
                    "HIGH_VARIABILITY", "medium", (tag,), numeric[0].timestamp, numeric[-1].timestamp,
                    {"population_stddev": sd, "configured_threshold": self.config.noisy_stddev_threshold,
                     "point_count": len(values)},
                    "moderate", "OPERATIONS",
                    "Compare variability with the tag's normal operating envelope and process context."
                ))

        for row in numeric:
            low, high, value = row.engineering_min, row.engineering_max, float(row.value)
            if (low is not None and value < low) or (high is not None and value > high):
                findings.append(Finding(
                    "ENGINEERING_RANGE_VIOLATION", self.config.range_violation_severity, (tag,),
                    row.timestamp, row.timestamp,
                    {"value": value, "engineering_min": low, "engineering_max": high},
                    "high", "OPERATIONS",
                    "Verify configured engineering limits and investigate the process condition; do not assume a sensor fault."
                ))

        if self.config.rate_of_change_threshold is not None and len(numeric) >= 2:
            for left, right in zip(numeric, numeric[1:]):
                seconds = (right.timestamp - left.timestamp).total_seconds()
                if seconds <= 0:
                    continue
                rate = abs(float(right.value) - float(left.value)) / seconds
                if rate > self.config.rate_of_change_threshold:
                    findings.append(Finding(
                        "RATE_OF_CHANGE_ANOMALY", "medium", (tag,), left.timestamp, right.timestamp,
                        {"absolute_rate_per_second": rate,
                         "configured_threshold_per_second": self.config.rate_of_change_threshold},
                        "moderate", "OPERATIONS",
                        "Validate the change against process dynamics, engineering limits and source sampling."
                    ))
        return findings

    def _frozen_finding(self, tag, run, threshold):
        return Finding(
            "POSSIBLE_FROZEN_SIGNAL", "medium", (tag,), run[0].timestamp, run[-1].timestamp,
            {"unchanged_value": float(run[0].value), "recorded_point_count": len(run),
             "duration_seconds": (run[-1].timestamp-run[0].timestamp).total_seconds(),
             "minimum_duration_seconds": threshold, "recorded_values_only": True},
            "moderate", "INSTRUMENTATION",
            "Investigate the instrument and acquisition path. A stable process or historian compression may also explain a flatline."
        )

    def _correlation_findings(self, events):
        if len(events) < 2:
            return []
        events = sorted(events, key=lambda item: item[0].timestamp)
        clusters, current = [], [events[0]]
        window = self.config.correlation_window_seconds
        for item in events[1:]:
            if (item[0].timestamp - current[-1][0].timestamp).total_seconds() <= window:
                current.append(item)
            else:
                clusters.append(current)
                current = [item]
        clusters.append(current)
        findings = []
        for cluster in clusters:
            tags = tuple(sorted({obs.tag for obs, _ in cluster}))
            if len(tags) < 2:
                continue
            sources = sorted({obs.source for obs, _ in cluster if obs.source})
            statuses = sorted({obs.status for obs, _ in cluster if obs.status})
            findings.append(Finding(
                "SIMULTANEOUS_STATUS_FAILURE", "medium", tags,
                min(obs.timestamp for obs, _ in cluster), max(obs.timestamp for obs, _ in cluster),
                {"affected_tag_count": len(tags), "event_count": len(cluster),
                 "raw_statuses": statuses, "shared_sources": sources,
                 "correlation_window_seconds": window,
                 "interpretation": "Temporal correlation only; common cause is not established."},
                "moderate" if sources else "low", "PI_OR_INTEGRATION",
                "Check shared source/interface dependencies and compare event timing before assigning root cause."
            ))
        return findings

    @staticmethod
    def _routing(category):
        if category == StatusCategory.ACCESS_OR_CONFIGURATION:
            return "DATA_ENGINEERING", "Check permissions, configuration and source mapping.", "medium"
        if category == StatusCategory.COMMUNICATION_FAILURE:
            return "PI_OR_INTEGRATION", "Investigate interface, connectivity and acquisition health.", "high"
        if category == StatusCategory.EQUIPMENT_FAILURE:
            return "MAINTENANCE", "Validate the equipment-failure state with the source system and maintenance team.", "high"
        if category == StatusCategory.QUESTIONABLE_QUALITY:
            return "PI_OR_INTEGRATION", "Review source quality semantics and surrounding observations.", "medium"
        return "PI_OR_INTEGRATION", "Inspect source quality, acquisition behaviour and recurrence before assigning a physical cause.", "medium"

    @staticmethod
    def _finding_id(finding):
        key = "|".join([
            finding.diagnostic_type, ",".join(finding.affected_tags),
            finding.first_observed.isoformat(), finding.last_observed.isoformat()
        ])
        return sha256(key.encode("utf-8")).hexdigest()[:16]


def _is_number(value):
    if value is None or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False
