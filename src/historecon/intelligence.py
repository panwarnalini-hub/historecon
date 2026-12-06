"""Source-aware investigation guidance, independent of diagnostic detection."""
from dataclasses import dataclass
from typing import Optional, Protocol, Mapping
from collections import defaultdict
from bisect import bisect_left, bisect_right
from math import isfinite

from .classifier import classify_status
from .models import StatusCategory


@dataclass(frozen=True)
class TagContext:
    """Caller-supplied metadata; None means unknown, not failed.

    Identifiers are optional, and are not copied into recommendation outputs.
    Boolean checks describe independently verified observations, not guesses.
    """
    pi_point: Optional[str] = None
    af_attribute: Optional[str] = None
    interface: Optional[str] = None
    point_exists: Optional[bool] = None
    mapping_valid: Optional[bool] = None
    interface_healthy: Optional[bool] = None
    compression_enabled: Optional[bool] = None
    process_running: Optional[bool] = None

    def __post_init__(self):
        for name in ("point_exists", "mapping_valid", "interface_healthy",
                     "compression_enabled", "process_running"):
            value = getattr(self, name)
            if value is not None and type(value) is not bool:
                raise TypeError(name + " must be bool or None")
        for name in ("pi_point", "af_attribute", "interface"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(name + " must be a nonempty string or None")


@dataclass(frozen=True)
class InvestigationHypothesis:
    code: str
    owner: str
    action: str
    evidence: tuple
    priority: int = 0

    def to_dict(self):
        return {"code": self.code, "owner": self.owner, "action": self.action,
                "evidence": list(self.evidence), "priority": self.priority,
                "interpretation": "Investigation hypothesis, not confirmed root cause."}


class InvestigationProfile(Protocol):
    name: str

    def investigate(self, finding, contexts, observations, config):
        """Return investigation hypotheses for a finding."""
        ...


class ObservationIndex:
    """Index current-window observations once; avoid scanning every tag per finding."""
    def __init__(self, observations, config):
        self.rows = defaultdict(list)
        self.good = defaultdict(list)
        for row in observations:
            self.rows[row.tag].append(row)
            if (row.is_recorded and row.value is not None
                    and classify_status(row.status, config) == StatusCategory.GOOD):
                self.good[row.tag].append(row)
        for groups in (self.rows, self.good):
            for rows in groups.values():
                rows.sort(key=lambda row: row.timestamp)
        self.times = {tag: [r.timestamp for r in rows] for tag, rows in self.rows.items()}
        self.good_times = {tag: [r.timestamp for r in rows] for tag, rows in self.good.items()}

    def last_good(self, tag, before):
        rows = self.good.get(tag, ())
        i = bisect_left(self.good_times.get(tag, ()), before)
        return rows[i - 1] if i else None

    def window(self, tag, first, last):
        times = self.times.get(tag, ())
        return self.rows.get(tag, ())[bisect_left(times, first):bisect_right(times, last)]


class AvevaPIProfile:
    """Conservative PI investigation playbook; no PI SDK or network access."""
    name = "aveva-pi"

    def investigate(self, finding, contexts, observations, config):
        kind = finding.diagnostic_type
        tags = finding.affected_tags
        metadata = [contexts.get(tag, TagContext()) for tag in tags]
        result = []

        def add(code, owner, action, evidence=(), priority=10):
            result.append(InvestigationHypothesis(code, owner, action, tuple(evidence), priority))

        status_issue = kind in ("BAD_QUALITY_EVENTS", "PERSISTENT_DATA_QUALITY_FAILURE", "SAMPLED_DATA_QUALITY_EVENT") or kind.startswith("STATUS_")
        correlated = kind in ("SIMULTANEOUS_STATUS_FAILURE", "SIMULTANEOUS_PERSISTENT_QUALITY_FAILURE")
        if status_issue or correlated or kind == "STALE_DATA_GAP":
            if any(c.point_exists is False for c in metadata):
                add("PI_POINT_REFERENCE", "PI_ADMIN",
                    "Verify the referenced PI point exists on the intended Data Archive and correct the reference.",
                    ("Caller reports a missing PI point.",), 100)
            elif status_issue:
                add("PI_POINT_REFERENCE", "PI_ADMIN",
                    "Verify the PI point reference, point configuration and source quality directly in the Data Archive.")
            if any(c.mapping_valid is False for c in metadata):
                add("AF_MAPPING", "PI_ADMIN",
                    "Check the AF attribute data reference and its mapping to the intended PI point.",
                    ("Caller reports an invalid AF mapping.",), 100)
            elif any(c.af_attribute is not None for c in metadata):
                add("AF_MAPPING", "PI_ADMIN",
                    "Validate the configured AF attribute data reference against the PI point.",
                    ("AF attribute context supplied.",), 20)
            if any(c.interface_healthy is False for c in metadata):
                add("ACQUISITION_HEALTH", "PI_OR_INTEGRATION",
                    "Inspect acquisition interface or connector health, connectivity and upstream source diagnostics.",
                    ("Caller reports unhealthy acquisition infrastructure.",), 100)
            else:
                shared = len(tags) > 1 and all(c.interface for c in metadata) and len({c.interface for c in metadata}) == 1
                add("ACQUISITION_HEALTH", "PI_OR_INTEGRATION",
                    "Check acquisition health and compare related tags before attributing a source failure.",
                    ("Affected tags share a caller-supplied interface.",) if shared else (),
                    50 if shared else (40 if kind == "STATUS_COMMUNICATION_FAILURE" else 10))
            if kind == "STATUS_ACCESS_OR_CONFIGURATION":
                add("ACCESS_CONFIGURATION", "DATA_ENGINEERING",
                    "Verify effective PI Data Archive and AF access for the querying identity and validate connection configuration.",
                    ("Access or configuration status was classified.",), 60)
            if kind == "STATUS_EQUIPMENT_FAILURE":
                add("SOURCE_EQUIPMENT", "MAINTENANCE",
                    "Validate the reported equipment state with the upstream controller and maintenance team.",
                    ("Equipment failure status was classified.",), 60)
            good = [observations.last_good(tag, finding.first_observed) for tag in tags]
            known = sum(row is not None for row in good)
            add("LAST_GOOD_RECORDED", "PI_OR_INTEGRATION",
                "Compare the last known good recorded event with incident onset; retrieve earlier recorded history if unavailable.",
                ("Earlier explicitly good recorded events available for %d of %d affected tags." % (known, len(tags)),),
                15)
        elif kind in ("POSSIBLE_FROZEN_SIGNAL", "INTERPOLATED_FLATLINE", "ADAPTIVE_FLATLINE_CANDIDATE"):
            if kind == "INTERPOLATED_FLATLINE" or not finding.evidence.get("recorded_values_only", True):
                add("RECORDED_EVENT_CHECK", "PI_OR_INTEGRATION",
                    "Retrieve recorded events and verify sampling provenance before diagnosing a frozen sensor.", (), 90)
            stopped = any(c.process_running is False for c in metadata)
            compressed = any(c.compression_enabled is True for c in metadata)
            add("PROCESS_STABILITY", "OPERATIONS",
                "Check operating state, setpoints and independent measurements before diagnosing a frozen instrument.",
                ("Caller reports a stopped process.",) if stopped else (), 60 if stopped else 30)
            add("HISTORIAN_COMPRESSION", "PI_ADMIN",
                "Review exception and compression settings and compare recorded events with acquisition-side values.",
                ("Caller reports compression enabled.",) if compressed else (), 50 if compressed else 20)
            add("INSTRUMENT_SIGNAL", "INSTRUMENTATION",
                "Compare the source signal with independent instrumentation and verify acquisition updates; a flatline alone is not a fault.", (), 10)
        elif kind in ("ENGINEERING_RANGE_VIOLATION", "RATE_OF_CHANGE_ANOMALY", "HIGH_VARIABILITY"):
            add("PROCESS_AND_SCALING", "OPERATIONS",
                "Confirm engineering units, scaling, configured limits and actual operating conditions against the source.", (), 30)
            add("RECORDED_EVENT_CHECK", "PI_OR_INTEGRATION",
                "Compare recorded PI events with interpolated values and upstream measurements.", (), 20)
        elif kind == "TEMPORAL_PATTERN_ANOMALY":
            add("HISTORICAL_PATTERN_COMPARISON", "OPERATIONS",
                "Compare the flagged sequence with its closest historical match and verify the operating state.", (), 50)
            add("PATTERN_SAMPLING_VALIDITY", "PI_OR_INTEGRATION",
                "Check regular sampling, interpolation and archived events before attributing the waveform change to equipment.", (), 30)
        elif kind in ("PCA_RECONSTRUCTION_ANOMALY", "ISOLATION_FOREST_ANOMALY"):
            add("JOINT_SENSOR_BEHAVIOUR", "OPERATIONS",
                "Compare the group against representative operating states and inspect independent sensor measurements.", (), 50)
            add("DATA_ALIGNMENT_AND_QUALITY", "DATA_ENGINEERING",
                "Verify aligned timestamps, units, provenance and reference coverage before interpreting the joint anomaly.", (), 30)
        elif kind == "CONTEXTUAL_SENSOR_DEVIATION":
            add("MODEL_AND_PREDICTOR_VALIDITY", "DATA_ENGINEERING",
                "Check predictor quality, operating context and calibration coverage before interpreting model residuals.", (), 50)
            add("INDEPENDENT_MEASUREMENT", "INSTRUMENTATION",
                "Compare the target with independent measurements and review process changes.", (), 30)
        elif "BASELINE" in kind or "REGRESSION" in kind:
            add("REFERENCE_VALIDITY", "DATA_ENGINEERING",
                "Validate historical recorded data, operating modes, load units and model applicability before assigning a cause.", (), 30)
        return sorted(result, key=lambda h: -h.priority)


def enrich_findings(findings, observations, config, profile, tag_context=None):
    """Attach optional hypotheses without modifying detection, severity or confidence."""
    if not isinstance(getattr(profile, "name", None), str) or not callable(getattr(profile, "investigate", None)):
        raise TypeError("profile must provide a name and investigate method")
    if tag_context is not None and not isinstance(tag_context, Mapping):
        raise TypeError("tag_context must be a mapping from tag to TagContext")
    contexts = dict(tag_context or {})
    for tag, context in contexts.items():
        if not isinstance(tag, str) or not isinstance(context, TagContext):
            raise TypeError("tag_context must map string tags to TagContext instances")
    index = ObservationIndex(observations, config)
    count = 0
    for finding in findings:
        hypotheses = profile.investigate(finding, contexts, index, config)
        if not hypotheses:
            continue
        finding.evidence["source_intelligence"] = {
            "profile": profile.name,
            "hypotheses": [h.to_dict() for h in hypotheses],
            "original_recommended_action": finding.recommended_action,
            "ranking": "Heuristic investigation priority, not probability.",
        }
        finding.recommended_action = hypotheses[0].action
        count += 1
    return count
