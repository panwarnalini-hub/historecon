"""Opt-in conservative input gate for historical and optional statistical models."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite

from .classifier import classify_status
from .models import StatusCategory
from .sensor_health import _numeric


@dataclass(frozen=True)
class ModelQualityPolicy:
    """Reject model execution for unverified snapshot inputs; never filter rows."""
    minimum_good_fraction: float = 1.0
    minimum_reference_points: int = 20
    minimum_current_points: int = 2
    require_known_mode: bool = True
    allow_interpolated: bool = False

    def __post_init__(self):
        if (isinstance(self.minimum_good_fraction, bool)
                or not isinstance(self.minimum_good_fraction, (float, int))
                or not isfinite(self.minimum_good_fraction)
                or not 0 < self.minimum_good_fraction <= 1):
            raise ValueError("minimum_good_fraction must be in (0, 1]")
        for name in ("minimum_reference_points", "minimum_current_points"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 1:
                raise ValueError(name + " must be a positive integer")
        for name in ("require_known_mode", "allow_interpolated"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(name + " must be boolean")


def _group(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row.tag].append(row)
    return groups


def _inspect(rows, config, policy, minimum):
    counts = Counter(r.timestamp for r in rows)
    reasons = []
    duplicate_rows = sum(n for n in counts.values() if n > 1)
    if duplicate_rows:
        reasons.append("DUPLICATE_TIMESTAMPS")
    if any(not r.is_recorded for r in rows) and not policy.allow_interpolated:
        reasons.append("INTERPOLATED_INPUT")
    if any(r.operating_load is not None and not isfinite(r.operating_load) for r in rows):
        reasons.append("NONFINITE_LOAD")
    if policy.require_known_mode and any(not r.operating_mode for r in rows):
        reasons.append("UNKNOWN_MODE")
    good = sum(counts[r.timestamp] == 1 and _numeric(r.value) is not None
               and classify_status(r.status, config) == StatusCategory.GOOD for r in rows)
    fraction = good / len(rows) if rows else 0.0
    if fraction < policy.minimum_good_fraction:
        reasons.append("INSUFFICIENT_GOOD_FRACTION")
    if good < minimum:
        reasons.append("INSUFFICIENT_GOOD_POINTS")
    # Legacy baseline/regression accept missing quality; never let missing
    # quality through this gate, even when a lower coverage fraction is set.
    if any(classify_status(r.status, config) == StatusCategory.NOT_PROVIDED for r in rows):
        reasons.append("MISSING_STATUS")
    return {"input_rows": len(rows), "good_unique_numeric_rows": good,
            "good_fraction": fraction, "duplicate_rows": duplicate_rows,
            "reasons": reasons}


def assess_model_inputs(current, historical, config, policy):
    """Whole-snapshot eligibility. Detector-specific calibration still applies."""
    now, ref = _group(current), _group(historical)
    tags = sorted(set(now) | set(ref))
    details = {}
    for tag in tags:
        a, b = now[tag], ref[tag]
        current_result = _inspect(a, config, policy, policy.minimum_current_points)
        ref_result = _inspect(b, config, policy, policy.minimum_reference_points)
        reasons = []
        if a and b and max(r.timestamp for r in b) >= min(r.timestamp for r in a):
            reasons.append("REFERENCE_NOT_STRICTLY_EARLIER")
        details[tag] = {"current": current_result, "reference": ref_result,
                        "reasons": reasons,
                        "eligible": not (reasons or current_result["reasons"] or ref_result["reasons"])}
    # Joint models may use different tags, so check chronology globally too.
    global_reasons = []
    if current and historical and max(r.timestamp for r in historical) >= min(r.timestamp for r in current):
        global_reasons.append("GLOBAL_REFERENCE_NOT_STRICTLY_EARLIER")
    if not tags:
        global_reasons.append("EMPTY_INPUT")
    eligible = not global_reasons and all(x["eligible"] for x in details.values())
    return {"eligible": eligible, "state": "ELIGIBLE_FOR_DETECTOR_CHECKS" if eligible else "ABSTAINED_INPUT_QUALITY",
            "scope": "all supplied current and reference tags", "per_tag": details,
            "reasons": global_reasons,
            "interpretation": "Input gate only; not model validation or confirmed fault evidence."}
