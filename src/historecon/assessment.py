"""Rule-based corroboration, not a probability or physical root-cause model."""
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json

from .intelligence import TagContext, ObservationIndex
from .classifier import classify_status
from .models import StatusCategory
from .sensor_health import _numeric


@dataclass(frozen=True)
class AssessmentConfig:
    """Bound comparisons; abstain explicitly rather than silently truncating."""
    max_comparisons: int = 100000
    max_assessments: int = 10000

    def __post_init__(self):
        for name in ("max_comparisons", "max_assessments"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 1:
                raise ValueError(name + " must be a positive integer")


FLAT = {"ADAPTIVE_FLATLINE_CANDIDATE", "POSSIBLE_FROZEN_SIGNAL", "INTERPOLATED_FLATLINE"}
QUALITY = {"PERSISTENT_DATA_QUALITY_FAILURE", "SAMPLED_DATA_QUALITY_EVENT",
           "BAD_QUALITY_EVENTS", "SIMULTANEOUS_PERSISTENT_QUALITY_FAILURE",
           "SIMULTANEOUS_STATUS_FAILURE", "STALE_DATA_GAP"}

# The second member of a rule is deliberately a different detector family.
# EWMA and CUSUM are a single finding, not two independent votes.
RULES = (
    ("SUSPECTED_FROZEN_SENSOR", FLAT, {"CONTEXTUAL_SENSOR_DEVIATION"},
     ("low_variability", "conditional_residual")),
    ("CORROBORATED_SUSTAINED_DEVIATION", {"SUSTAINED_SIGNAL_DEVIATION"},
     {"CONTEXTUAL_SENSOR_DEVIATION"}, ("sequential_statistics", "conditional_residual")),
    ("CORROBORATED_MULTIVARIATE_ANOMALY", {"PCA_RECONSTRUCTION_ANOMALY"},
     {"ISOLATION_FOREST_ANOMALY"}, ("reconstruction_error", "isolation_score")),
    ("OPERATING_PATTERN_CHANGE", {"SIGNAL_CHANGE_POINT"},
     {"TEMPORAL_PATTERN_ANOMALY"}, ("change_point", "shape_novelty")),
)


def _context(f):
    return tuple(f.evidence.get(k) for k in
                 ("operating_mode_key", "operating_load_band_index", "recorded_values_only"))


def _overlap(a, b):
    first, last = max(a.first_observed, b.first_observed), min(a.last_observed, b.last_observed)
    return (first, last) if first <= last else None


def _scope(code, a, b):
    if code in ("SUSPECTED_FROZEN_SENSOR", "CORROBORATED_SUSTAINED_DEVIATION"):
        target = b.evidence.get("target")
        return (target,) if target and a.affected_tags == (target,) and target in b.affected_tags else ()
    return tuple(sorted(a.affected_tags)) if set(a.affected_tags) == set(b.affected_tags) else ()


def _compatible(a, b):
    ca, cb = _context(a), _context(b)
    # Require explicitly known matching provenance, reject conflicting context.
    return (type(ca[2]) is bool and ca[2] == cb[2]
            and ca[0] == cb[0] and ca[1] == cb[1])


def _is_quality(f):
    return f.diagnostic_type in QUALITY or f.diagnostic_type.startswith("STATUS_")


def _identity(code, tags, first, last, context):
    return sha256(json.dumps([code, list(tags), first.isoformat(), last.isoformat(),
                              list(context)], separators=(",", ":")).encode()).hexdigest()[:20]


def _metadata(contexts):
    if contexts is None:
        return {}
    if not isinstance(contexts, Mapping) or any(not isinstance(k, str) or not isinstance(v, TagContext)
                                               for k, v in contexts.items()):
        raise TypeError("assessment_context must map tags to TagContext")
    return dict(contexts)


def assess_findings(findings, observations, config, settings, assessment_context=None):
    """Preserve raw findings and report only directly overlapping support."""
    if not isinstance(settings, AssessmentConfig):
        raise TypeError("assessment must be AssessmentConfig")
    contexts = _metadata(assessment_context)
    index = ObservationIndex(observations, config)
    by_kind = defaultdict(list)
    unique = {}
    for f in findings:
        if not f.finding_id:
            raise ValueError("Assessments require assigned finding IDs")
        unique.setdefault(f.finding_id, f)
    for f in unique.values():
        by_kind[f.diagnostic_type].append(f)
    result = {}
    comparisons = 0

    def consume():
        nonlocal comparisons
        comparisons += 1
        return comparisons <= settings.max_comparisons

    def abort():
        return {"status": "WORK_BUDGET_EXCEEDED", "assessments": [],
                "comparisons": comparisons, "interpretation": "No partial assessments returned."}

    def emit(code, tags, first, last, context, sources, families, dependencies=()):
        key = _identity(code, tags, first, last, context)
        if key not in result and len(result) >= settings.max_assessments:
            return False
        item = result.setdefault(key, {
            "assessment_id": key, "classification": code, "affected_tags": list(tags),
            "first_observed": first.isoformat(), "last_observed": last.isoformat(),
            "operating_context": list(context), "evidence_families": list(families),
            "supporting_finding_ids": [], "supporting_diagnostic_types": [],
            "dependency_tags": list(dependencies),
        })
        item["supporting_finding_ids"] = sorted(set(item["supporting_finding_ids"]) |
                                                {f.finding_id for f in sources})
        item["supporting_diagnostic_types"] = sorted(set(item["supporting_diagnostic_types"]) |
                                                     {f.diagnostic_type for f in sources})
        item["dependency_tags"] = sorted(set(item["dependency_tags"]) | set(dependencies))
        return True

    for code, left, right, families in RULES:
        # Index candidates by scope before temporal comparisons.
        rhs = defaultdict(list)
        for kind in sorted(right):
            for b in by_kind[kind]:
                scope = ((b.evidence.get("target"),) if "CONTEXTUAL_SENSOR_DEVIATION" == kind
                         else tuple(sorted(b.affected_tags)))
                rhs[scope].append(b)
        for kind in sorted(left):
            for a in by_kind[kind]:
                for b in rhs.get(tuple(sorted(a.affected_tags)), ()):
                    if not consume():
                        return abort()
                    scope = _scope(code, a, b)
                    overlap = _overlap(a, b)
                    if not scope or not overlap or not _compatible(a, b):
                        continue
                    if not emit(code, scope, *overlap, _context(a), (a, b), families,
                                tuple(sorted(set(b.affected_tags)-set(scope)))):
                        return abort()

    # A correlated quality finding is one family, never N independent votes.
    for kind in ("SIMULTANEOUS_PERSISTENT_QUALITY_FAILURE", "SIMULTANEOUS_STATUS_FAILURE"):
        for f in by_kind[kind]:
            if len(set(f.affected_tags)) < 2:
                continue
            tags = tuple(sorted(set(f.affected_tags)))
            if not emit("SHARED_DATA_QUALITY_INVESTIGATION", tags, f.first_observed,
                        f.last_observed, (None, None, None), (f,), ("source_quality",)):
                return abort()

    quality_by_tag = defaultdict(list)
    for f in unique.values():
        if _is_quality(f):
            for tag in set(f.affected_tags):
                quality_by_tag[tag].append(f)
    for item in result.values():
        # Use the actual intersection, not the union of detector windows.
        first = datetime.fromisoformat(item["first_observed"])
        last = datetime.fromisoformat(item["last_observed"])
        code = item["classification"]
        tags = item["affected_tags"]
        relevant = sorted(set(tags) | set(item["dependency_tags"]))
        limitations, conflicts = [], []
        quality_ids = set()
        recorded = item["operating_context"][2]
        if code == "SHARED_DATA_QUALITY_INVESTIGATION":
            shared = [contexts.get(tag, TagContext()).interface for tag in tags]
            item["shared_interface_supplied"] = bool(all(shared) and len(set(shared)) == 1)
            limitations.append("Common acquisition root cause is not established.")
            if item["shared_interface_supplied"]:
                limitations.append("Caller-supplied common interface is an investigation lead.")
            item["priority"] = "HIGH"
            item["status"] = "INVESTIGATE_SOURCE_QUALITY"
            item["recommended_action"] = "Verify point mappings, source quality and shared acquisition dependencies."
        else:
            for tag in relevant:
                for f in quality_by_tag[tag]:
                    if not consume():
                        return abort()
                    if f.first_observed <= last and f.last_observed >= first:
                        quality_ids.add(f.finding_id)
                rows = index.window(tag, first, last)
                stamps = set()
                for row in rows:
                    if not consume():
                        return abort()
                    if row.timestamp in stamps:
                        conflicts.append("Duplicate timestamp in " + tag)
                    stamps.add(row.timestamp)
                    if (classify_status(row.status, config) != StatusCategory.GOOD
                            or _numeric(row.value) is None):
                        conflicts.append("Unusable measurement in " + tag)
                    if row.is_recorded != recorded:
                        conflicts.append("Mixed measurement provenance in " + tag)
                if not rows:
                    limitations.append("No supplied observations inside overlap for " + tag)
                meta = contexts.get(tag, TagContext())
                if meta.interface_healthy is False or meta.mapping_valid is False or meta.point_exists is False:
                    conflicts.append("Caller reports an acquisition or mapping problem for " + tag)
            if quality_ids:
                conflicts.append("Overlapping quality or stale-data findings")
            if recorded is not True:
                limitations.append("Interpolated evidence cannot establish physical sensor freezing.")
            if item["operating_context"][0] is None or item["operating_context"][1] is None:
                limitations.append("Operating mode or load context is unknown.")
            if code == "SUSPECTED_FROZEN_SENSOR":
                meta = contexts.get(tags[0], TagContext())
                if meta.process_running is False:
                    conflicts.append("Caller reports stopped process")
                if meta.compression_enabled is True:
                    limitations.append("Historian compression may explain low variability.")
                if meta.process_running is None:
                    limitations.append("Process running state is unverified.")
            item["status"] = ("EVIDENCE_CONFLICT" if conflicts else
                              "QUALIFIED_CORROBORATION" if limitations else "CORROBORATED")
            item["priority"] = "LOW" if conflicts else "MEDIUM"
            item["recommended_action"] = (
                "Resolve data quality, operating-state and provenance conflicts before interpreting the anomaly."
                if conflicts else
                "Validate the overlapping evidence with independent measurements and process context before diagnosing equipment.")
        item["conflicting_finding_ids"] = sorted(quality_ids)
        item["conflicts"] = sorted(set(conflicts))
        item["limitations"] = sorted(set(limitations))
        item["interpretation"] = "Heuristic investigation assessment; detector families are not statistically independent, and no physical fault or probability is established."
    return {"status": "COMPLETE", "comparisons": comparisons,
            "assessments": sorted(result.values(), key=lambda a: (
                {"HIGH": 0, "MEDIUM": 1, "LOW": 2}[a["priority"]], a["first_observed"], a["assessment_id"]))}
