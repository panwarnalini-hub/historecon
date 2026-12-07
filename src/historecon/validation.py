"""Evaluate externally adjudicated timestamped incidents without training on labels."""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from collections import defaultdict, deque
import json
from math import isfinite

from .models import Finding
from .normalize import _timestamp


def _utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Validation timestamps must include a timezone")
    return _timestamp(value)


def _tags(tags):
    if not isinstance(tags, (tuple, list)) or not tags or any(
            not isinstance(t, str) or not t.strip() for t in tags):
        raise ValueError("Explicit nonempty affected tags required")
    if len(set(tags)) != len(tags):
        raise ValueError("Duplicate tags")
    return tuple(sorted(tags))


@dataclass(frozen=True)
class EvaluationWindow:
    """Exhaustively adjudicated window for one diagnostic type and exact tag scope."""
    diagnostic_type: str
    affected_tags: tuple
    start: datetime
    end: datetime
    eligible: bool = True

    def __post_init__(self):
        object.__setattr__(self, "affected_tags", _tags(self.affected_tags))
        for name in ("start", "end"):
            object.__setattr__(self, name, _utc(getattr(self, name)))
        if not isinstance(self.diagnostic_type, str) or not self.diagnostic_type.strip():
            raise ValueError("Diagnostic type required")
        if self.end <= self.start or type(self.eligible) is not bool:
            raise ValueError("Invalid window")


@dataclass(frozen=True)
class LabelledIncident:
    label_id: str
    diagnostic_type: str
    affected_tags: tuple
    start: datetime
    end: datetime

    def __post_init__(self):
        object.__setattr__(self, "affected_tags", _tags(self.affected_tags))
        for name in ("start", "end"):
            object.__setattr__(self, name, _utc(getattr(self, name)))
        if any(not isinstance(x, str) or not x.strip() for x in (self.label_id, self.diagnostic_type)):
            raise ValueError("Label ID and diagnostic type required")
        if self.end < self.start:
            raise ValueError("Reversed label interval")


def _scope(obj):
    return obj.diagnostic_type, obj.affected_tags


def _ratio(a, b):
    return a / b if b else None


def _match(truth, alerts, minimum_iou, tolerance, budget):
    """Iterative maximum-cardinality matching; deterministic, not minimum cost."""
    adjacency = []
    work = 0
    for a in truth:
        edges = []
        for j, b in enumerate(alerts):
            work += 1
            if work > budget:
                raise ValueError("Validation matching budget exceeded")
            if a.start == a.end or b.start == b.end:
                if a.start == a.end and b.start == b.end:
                    distance = abs((b.start - a.start).total_seconds())
                    if distance <= tolerance:
                        edges.append((distance, j))
            else:
                intersection = max(0, (min(a.end, b.end) - max(a.start, b.start)).total_seconds())
                union = (max(a.end, b.end) - min(a.start, b.start)).total_seconds()
                if intersection / union >= minimum_iou:
                    edges.append((-intersection / union, j))
        adjacency.append([j for _, j in sorted(edges)])
    right = {}
    left = {}
    for root in range(len(truth)):
        queue = deque([root])
        parents = {}
        visited = {root}
        found = None
        while queue and found is None:
            i = queue.popleft()
            for j in adjacency[i]:
                work += 1
                if work > budget:
                    raise ValueError("Validation matching budget exceeded")
                if j in parents:
                    continue
                parents[j] = i
                if j not in right:
                    found = j
                    break
                other = right[j]
                if other not in visited:
                    visited.add(other)
                    queue.append(other)
        if found is not None:
            j = found
            while j is not None:
                i = parents[j]
                old = left.get(i)
                right[j], left[i] = i, j
                j = old
    return sorted(left.items()), work


def evaluate_incidents(labels, findings, windows, *, dataset_id, dataset_sha256,
                       protocol_id, minimum_iou=0.1, point_tolerance_seconds=0,
                       max_comparisons=1000000):
    """Score only exhaustively labelled, eligible windows; no inferred negatives."""
    if any(not isinstance(x, str) or not x.strip() for x in (dataset_id, protocol_id)):
        raise ValueError("Dataset and protocol identifiers required")
    if (not isinstance(dataset_sha256, str) or len(dataset_sha256) != 64
            or any(c not in "0123456789abcdef" for c in dataset_sha256.lower())):
        raise ValueError("Dataset SHA-256 required")
    for value in (minimum_iou, point_tolerance_seconds):
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not isfinite(value):
            raise ValueError("Invalid matching settings")
    if not 0 < minimum_iou <= 1 or point_tolerance_seconds < 0 or type(max_comparisons) is not int or max_comparisons < 1:
        raise ValueError("Invalid matching settings")
    windows = list(windows)
    labels = list(labels)
    if not windows or any(not isinstance(w, EvaluationWindow) for w in windows):
        raise ValueError("Evaluation windows required")
    if any(not isinstance(a, LabelledIncident) for a in labels):
        raise TypeError("Expected LabelledIncident labels")
    scopes = defaultdict(list)
    for w in sorted(windows, key=lambda w: (_scope(w), w.start, w.end)):
        group = scopes[_scope(w)]
        if group and w.start <= group[-1].end:
            raise ValueError("Overlapping or touching evaluation windows within scope")
        group.append(w)
    truth_by = defaultdict(list)
    alerts_by = defaultdict(list)
    excluded = []
    label_ids = set()
    def locate(a):
        return next((w for w in scopes[_scope(a)] if w.start <= a.start <= a.end <= w.end), None)
    for a in labels:
        if a.label_id in label_ids:
            raise ValueError("Duplicate label ID")
        label_ids.add(a.label_id)
        w = locate(a)
        if w is None:
            raise ValueError("Label outside a single adjudicated window")
        truth_by[w].append(a)
    seen = {}
    for f in findings:
        if not isinstance(f, Finding) or not f.finding_id:
            raise ValueError("Findings with stable IDs required")
        payload = f.to_dict()
        if f.finding_id in seen:
            if payload != seen[f.finding_id]:
                raise ValueError("Conflicting duplicate finding ID")
            continue
        seen[f.finding_id] = payload
        a = LabelledIncident(f.finding_id, f.diagnostic_type, f.affected_tags,
                             f.first_observed, f.last_observed)
        w = locate(a)
        if w is None:
            excluded.append({"finding_id": a.label_id, "reason": "OUTSIDE_OR_CROSSES_ADJUDICATED_WINDOW"})
        elif not w.eligible:
            excluded.append({"finding_id": a.label_id, "reason": "INELIGIBLE_WINDOW"})
        else:
            alerts_by[w].append(a)
    results, pairs = [], []
    tp = fp = fn = abstained_labels = work = 0
    eligible_seconds = total_seconds = exposure = 0.0
    for w in sorted(windows, key=lambda w: (_scope(w), w.start)):
        a = sorted(truth_by[w], key=lambda x: (x.start, x.end, x.label_id))
        b = sorted(alerts_by[w], key=lambda x: (x.start, x.end, x.label_id))
        seconds = (w.end - w.start).total_seconds()
        total_seconds += seconds
        item = {"diagnostic_type": w.diagnostic_type, "affected_tags": list(w.affected_tags),
                "start": w.start.isoformat(), "end": w.end.isoformat(), "eligible": w.eligible,
                "label_count": len(a)}
        if not w.eligible:
            abstained_labels += len(a)
            results.append(dict(item, state="ABSTAINED"))
            continue
        eligible_seconds += seconds
        exposure += seconds * len(w.affected_tags) / 86400
        matched, used = _match(a, b, minimum_iou, point_tolerance_seconds, max_comparisons - work)
        work += used
        t, p, n = len(matched), len(b)-len(matched), len(a)-len(matched)
        tp += t
        fp += p
        fn += n
        results.append(dict(item, state="SCORED", tp=t, fp=p, fn=n,
                            precision=_ratio(t,t+p), recall=_ratio(t,t+n), f1=_ratio(2*t,2*t+p+n)))
        for i, j in matched:
            pairs.append({"label_id": a[i].label_id, "finding_id": b[j].label_id,
                          "onset_offset_seconds": (b[j].start-a[i].start).total_seconds(),
                          "end_offset_seconds": (b[j].end-a[i].end).total_seconds()})
    payload = {"labels": sorted([dict(id=a.label_id, scope=_scope(a), start=a.start.isoformat(),
                    end=a.end.isoformat()) for a in labels], key=lambda a: a["id"]),
               "windows": sorted([dict(scope=_scope(w), start=w.start.isoformat(),
                    end=w.end.isoformat(), eligible=w.eligible) for w in windows], key=lambda w: (w["scope"],w["start"])),
               "findings": [seen[k] for k in sorted(seen)]}
    fingerprint = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    return {"schema_version": 1, "dataset_id": dataset_id, "dataset_sha256": dataset_sha256.lower(),
            "protocol_id": protocol_id, "evaluation_input_sha256": fingerprint,
            "matching": {"minimum_iou": minimum_iou, "point_tolerance_seconds": point_tolerance_seconds,
                         "method": "maximum_cardinality_exact_scope"},
            "metrics": {"tp":tp,"fp":fp,"fn":fn,"precision":_ratio(tp,tp+fp),
                        "recall":_ratio(tp,tp+fn),"f1":_ratio(2*tp,2*tp+fp+fn),
                        "recall_including_abstentions":_ratio(tp,tp+fn+abstained_labels),
                        "abstained_labels":abstained_labels,
                        "abstention_scope_time_fraction":_ratio(total_seconds-eligible_seconds,total_seconds),
                        "eligible_diagnostic_tag_days":exposure,
                        "false_alerts_per_diagnostic_tag_day":_ratio(fp,exposure)},
            "windows":results,"matched_events":pairs,
            "unscored_findings":sorted(excluded,key=lambda x:x["finding_id"]),
            "limitations":["Requires independently exhaustive adjudication within declared windows.",
                           "Onset/end offsets are retrospective interval errors, not online detection latency or verified recovery.",
                           "No event-level true-negative count or specificity is inferred.",
                           "Exposure is summed across diagnostic scopes; overlapping scopes can reuse tag time.",
                           "Abstention flags are caller-supplied; eligibility must be independently checked."]}
