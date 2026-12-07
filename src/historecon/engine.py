from collections import defaultdict
from hashlib import sha256
from statistics import pstdev
from typing import List, Optional
import math

from .baseline import historical_baseline_findings
from .regression import regression_analysis
from .classifier import classify_status
from .config import DiagnosticConfig
from .models import DiagnosticReport, Finding, StatusCategory
from .normalize import normalize_observations
from .incidents import reconstruct_status_findings, correlate_status_incidents


class DiagnosticEngine:
    """Run explainable diagnostics over historian-style observations."""

    def __init__(self, config: Optional[DiagnosticConfig] = None):
        self.config = config or DiagnosticConfig()

    def analyze(self, data, baseline_data=None, *, investigation_profile=None, tag_context=None, sensor_health=None, adaptive=None, contextual=None, multivariate=None, patterns=None, assessment=None, assessment_context=None, consolidation=None, as_of=None, expected_cadence=None, operating_context=None, model_quality=None, playbook=None, playbook_context=None) -> DiagnosticReport:
        """Analyze current observations, optionally against an independent historical baseline."""
        if model_quality is not None:
            from .model_quality import ModelQualityPolicy, assess_model_inputs
            if not isinstance(model_quality, ModelQualityPolicy):
                raise TypeError("model_quality must be ModelQualityPolicy")
        strict_provenance = self.config.require_explicit_provenance or model_quality is not None
        observations = normalize_observations(data, require_explicit_provenance=strict_provenance)
        baseline_observations = normalize_observations(baseline_data, require_explicit_provenance=strict_provenance) if baseline_data is not None else []
        by_tag = defaultdict(list)
        for obs in observations:
            by_tag[obs.tag].append(obs)

        findings: List[Finding] = []
        regression_validations = []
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

        health_summary = {}
        if sensor_health is None:
            findings.extend(reconstruct_status_findings(bad_events, self.config))
        else:
            from .sensor_health import analyze_sensor_health
            health_findings, eligibility = analyze_sensor_health(observations, self.config, sensor_health)
            findings.extend(health_findings)
            health_summary = {"sensor_health_eligibility": eligibility}
        freshness_summary = {}
        if as_of is not None or expected_cadence is not None:
            from .freshness import analyze_freshness
            fresh_findings, freshness_summary = analyze_freshness(observations, as_of, expected_cadence)
            findings.extend(fresh_findings)
        for tag, series in by_tag.items():
            findings.extend(self._tag_diagnostics(tag, series))
        if sensor_health is None:
            findings.extend(correlate_status_incidents(bad_events, self.config.correlation_window_seconds))
        model_quality_summary = {}
        model_inputs_eligible = True
        if model_quality is not None:
            model_quality_summary = assess_model_inputs(observations, baseline_observations, self.config, model_quality)
            model_inputs_eligible = model_quality_summary["eligible"]
        if baseline_data is not None and model_inputs_eligible:
            findings.extend(historical_baseline_findings(
                observations, baseline_observations, self.config
            ))
            regression_validations = []
            if self.config.baseline_regression_enabled:
                regression_findings, regression_validations = regression_analysis(
                    observations, baseline_observations, self.config
                )
                findings.extend(regression_findings)
            else:
                regression_validations = []

        adaptive_summary = {}
        if adaptive is not None and model_inputs_eligible:
            from .adaptive import analyze_adaptive
            adaptive_findings, eligibility = analyze_adaptive(
                observations, baseline_observations, self.config, adaptive
            )
            findings.extend(adaptive_findings)
            adaptive_summary = {"adaptive_statistics": eligibility}

        contextual_summary = {}
        if contextual is not None and model_inputs_eligible:
            from .contextual import analyze_contextual
            contextual_findings, eligibility = analyze_contextual(
                observations, baseline_observations, self.config, contextual
            )
            findings.extend(contextual_findings)
            contextual_summary = {"contextual_sensor_models": eligibility}

        multivariate_summary = {}
        if multivariate is not None and model_inputs_eligible:
            from .multivariate import analyze_multivariate
            group_findings, eligibility = analyze_multivariate(
                observations, baseline_observations, self.config, multivariate
            )
            findings.extend(group_findings)
            multivariate_summary = {"multivariate_intelligence": eligibility}

        pattern_summary = {}
        if patterns is not None and model_inputs_eligible:
            from .patterns import analyze_patterns
            pattern_findings, eligibility = analyze_patterns(
                observations, baseline_observations, self.config, patterns
            )
            findings.extend(pattern_findings)
            pattern_summary = {"temporal_pattern_intelligence": eligibility}

        for finding in findings:
            finding.finding_id = self._finding_id(finding)
        findings.sort(key=lambda f: (f.first_observed, f.diagnostic_type, f.affected_tags))
        intelligence_summary = {}
        if investigation_profile is not None:
            from .intelligence import enrich_findings
            enriched = enrich_findings(findings, observations, self.config,
                                       investigation_profile, tag_context)
            intelligence_summary = {"source_intelligence": {"profile": investigation_profile.name,
                                                             "findings_enriched": enriched}}
        elif tag_context is not None:
            raise ValueError("tag_context requires an investigation_profile")
        assessment_summary = {}
        if assessment is not None:
            from .assessment import assess_findings
            assessment_summary = {"sensor_health_assessments": assess_findings(
                findings, observations, self.config, assessment,
                assessment_context if assessment_context is not None else tag_context
            )}
        elif assessment_context is not None:
            raise ValueError("assessment_context requires assessment")
        consolidation_summary = {}
        if consolidation is not None:
            from .consolidation import consolidate_findings
            consolidation_summary = {"consolidated_incidents": consolidate_findings(
                findings, observations, self.config, consolidation
            )}
        operating_summary = {}
        if operating_context is not None:
            from .operating_context import annotate_operating_context
            operating_summary = {"operating_context": annotate_operating_context(
                findings, observations, self.config, operating_context)}
        playbook_summary = {}
        if playbook is not None:
            from .playbooks import apply_playbook
            playbook_summary = {"investigation_playbook": apply_playbook(findings, playbook, playbook_context)}
        elif playbook_context is not None:
            raise ValueError("playbook_context requires playbook")
        counts = defaultdict(int)
        for finding in findings:
            counts[finding.diagnostic_type] += 1
        return DiagnosticReport(
            findings=findings,
            observations_analyzed=len(observations),
            tags_analyzed=len(by_tag),
            summary={
                "findings_by_type": dict(counts),
                "status_events": len(bad_events),
                "baseline_observations": len(baseline_observations),
                "baseline_tags": len({row.tag for row in baseline_observations}),
                "regression_model_validation": regression_validations,
                **({"model_quality": model_quality_summary} if model_quality is not None else {}),
                **intelligence_summary,
                **health_summary,
                **freshness_summary,
                **adaptive_summary,
                **contextual_summary,
                **multivariate_summary,
                **pattern_summary,
                **assessment_summary,
                **consolidation_summary,
                **operating_summary,
                **playbook_summary,
            },
        )

    def _tag_diagnostics(self, tag, rows):
        findings = []
        ordered_rows = sorted(rows, key=lambda row: row.timestamp)
        intervals = [row.sampling_interval_seconds for row in ordered_rows if row.sampling_interval_seconds]
        stale_after = min(intervals) * 2 if intervals else self.config.stale_after_seconds
        if stale_after and len(ordered_rows) >= 2:
            for left, right in zip(ordered_rows, ordered_rows[1:]):
                gap = (right.timestamp - left.timestamp).total_seconds()
                if gap > stale_after:
                    findings.append(Finding(
                        "STALE_DATA_GAP", "medium", (tag,), left.timestamp, right.timestamp,
                        {"gap_seconds": gap, "threshold_seconds": stale_after},
                        "moderate", "PI_OR_INTEGRATION",
                        "Investigate expected update cadence, source availability and acquisition/interface health."
                    ))

        for numeric in self._numeric_segments(ordered_rows):
            findings.extend(self._numeric_diagnostics(tag, numeric))
        return findings

    def _numeric_segments(self, rows):
        """Invalid quality, duplicate timestamps and provenance changes are boundaries."""
        counts = defaultdict(int)
        for row in rows:
            counts[row.timestamp] += 1
        segment = []
        allowed = {StatusCategory.GOOD}
        if not self.config.require_good_status:
            allowed.add(StatusCategory.NOT_PROVIDED)
        for row in rows:
            valid = (counts[row.timestamp] == 1 and _is_number(row.value)
                     and classify_status(row.status, self.config) in allowed)
            if not valid or (segment and row.is_recorded != segment[-1].is_recorded):
                if segment:
                    yield segment
                    segment = []
            if valid:
                segment.append(row)
        if segment:
            yield segment

    def _numeric_diagnostics(self, tag, numeric):
        findings = []
        recorded = numeric if numeric[0].is_recorded else []
        threshold = self.config.frozen_after_seconds
        if threshold and len(recorded) >= self.config.frozen_min_points:
            run = [recorded[0]]
            for current in recorded[1:]:
                previous = run[-1]
                same = abs(float(current.value) - float(run[0].value)) <= self.config.frozen_tolerance
                within = (current.timestamp - previous.timestamp).total_seconds() <= threshold
                if same and within:
                    run.append(current)
                else:
                    if (len(run) >= self.config.frozen_min_points
                            and (run[-1].timestamp - run[0].timestamp).total_seconds() >= threshold):
                        findings.append(self._frozen_finding(tag, run, threshold))
                    run = [current]
            if (len(run) >= self.config.frozen_min_points
                            and (run[-1].timestamp - run[0].timestamp).total_seconds() >= threshold):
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

    @staticmethod
    def _finding_id(finding):
        key = "|".join([
            finding.diagnostic_type, ",".join(finding.affected_tags),
            finding.first_observed.isoformat(), finding.last_observed.isoformat(),
            str(finding.evidence.get("operating_mode_key", "")),
            str(finding.evidence.get("operating_load_band_index", "")),
            *([str(finding.evidence["target"])] if finding.diagnostic_type == "CONTEXTUAL_SENSOR_DEVIATION" else [])
        ])
        return sha256(key.encode("utf-8")).hexdigest()[:16]


def _is_number(value):
    if value is None or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False
