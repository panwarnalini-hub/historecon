"""Optional operating-context annotations; never suppress diagnostic evidence."""
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from bisect import bisect_left, bisect_right

from .classifier import classify_status
from .models import StatusCategory


@dataclass(frozen=True)
class OperatingContextPolicy:
    """Caller-verified modes in which a stable signal may be expected."""
    expected_stable_modes: tuple = ()
    running_modes: tuple = ()
    minimum_points: int = 2

    def __post_init__(self):
        for name in ("expected_stable_modes", "running_modes"):
            modes = getattr(self, name)
            if not isinstance(modes, tuple) or any(not isinstance(x, str) or not x.strip() for x in modes):
                raise ValueError(name + " must be a tuple of nonempty strings")
            object.__setattr__(self, name, tuple(sorted({x.strip().casefold() for x in modes})))
        if set(self.expected_stable_modes) & set(self.running_modes):
            raise ValueError("Stable and running modes must not overlap")
        if type(self.minimum_points) is not int or self.minimum_points < 2:
            raise ValueError("minimum_points must be an integer >= 2")


def annotate_operating_context(findings, observations, config, policies):
    """Attach per-tag observed mode context to flatline candidates only."""
    if not isinstance(policies, Mapping) or any(
            not isinstance(tag, str) or not isinstance(p, OperatingContextPolicy)
            for tag, p in policies.items()):
        raise TypeError("operating_context must map tags to OperatingContextPolicy")
    by_tag = defaultdict(list)
    for row in observations:
        if row.tag in policies:
            by_tag[row.tag].append(row)
    timestamps = {}
    for tag, rows in by_tag.items():
        rows.sort(key=lambda r: r.timestamp)
        timestamps[tag] = [r.timestamp for r in rows]
    counts = Counter()
    for f in findings:
        if f.diagnostic_type not in {"POSSIBLE_FROZEN_SIGNAL", "INTERPOLATED_FLATLINE",
                                     "ADAPTIVE_FLATLINE_CANDIDATE"}:
            continue
        details = {}
        for tag in f.affected_tags:
            policy = policies.get(tag)
            if policy is None:
                details[tag] = {"state": "NO_POLICY"}
                continue
            times = timestamps.get(tag, [])
            rows = by_tag[tag][bisect_left(times, f.first_observed):bisect_right(times, f.last_observed)]
            duplicates = Counter(r.timestamp for r in rows)
            modes = Counter(r.operating_mode.strip().casefold() for r in rows
                            if r.operating_mode and duplicates[r.timestamp] == 1
                            and classify_status(r.status, config) == StatusCategory.GOOD)
            known = sum(modes.values())
            if known < policy.minimum_points or known != len(rows):
                state = "INSUFFICIENT_CONTEXT"
            elif len(modes) != 1:
                state = "MIXED_OPERATING_CONTEXT"
            elif next(iter(modes)) in policy.expected_stable_modes:
                state = "EXPECTED_STABILITY_PLAUSIBLE"
            elif next(iter(modes)) in policy.running_modes:
                state = "RUNNING_MODE_OBSERVED"
            else:
                state = "UNCLASSIFIED_MODE"
            details[tag] = {"state": state, "mode_counts": dict(modes),
                            "observations": len(rows), "eligible_mode_observations": known}
        f.evidence["operating_context_assessment"] = {
            "per_tag": details,
            "interpretation": "Observed mode context only; does not establish normal operation or physical sensor failure."}
        counts.update(d["state"] for d in details.values())
    return {"counts": dict(counts), "policy_tags": sorted(policies)}
