"""Conservative, caller-persisted incident identity across diagnostic snapshots."""
from copy import deepcopy
from hashlib import sha256
import json

from .models import Finding
from .normalize import _timestamp


def _key(f):
    return json.dumps([f["diagnostic_type"], sorted(set(f["affected_tags"])),
                       [f.get("evidence", {}).get(k) for k in
                        ("target", "operating_mode_key", "operating_load_band_index",
                         "recorded_values_only", "status_category", "status_categories",
                         "profile")]], sort_keys=True, separators=(",", ":"), allow_nan=False)


def _bounds(f):
    start, end = _timestamp(f["first_observed"]), _timestamp(f["last_observed"])
    if end < start:
        raise ValueError("Incident interval is reversed")
    return start, end


def _overlap(a, b):
    x, y = _bounds(a)
    u, v = _bounds(b)
    return max(x, u) <= min(y, v)


def _digest(parts):
    return sha256(json.dumps(parts, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def reconcile_incidents(findings, previous=None, *, run_id, namespace, policy_version,
                        complete=False, max_comparisons=1000000):
    """Return a new JSON-compatible state; never infer recovery from absence.

    Callers must persist the returned state atomically and serialize writers.
    Use a different namespace/policy_version for incompatible detector policies.
    Only one-to-one overlapping candidates are automatically reconciled.
    """
    if not all(isinstance(x, str) and x.strip() for x in (run_id, namespace, policy_version)):
        raise ValueError("run_id, namespace and policy_version must be nonempty strings")
    if type(complete) is not bool or type(max_comparisons) is not int or max_comparisons < 1:
        raise ValueError("Invalid completeness or comparison budget")
    state = deepcopy(previous) if previous is not None else {
        "namespace": namespace, "policy_version": policy_version, "incidents": [],
        "processed_runs": {}, "schema_version": 1}
    if (state.get("schema_version"), state.get("namespace"), state.get("policy_version")) != (1, namespace, policy_version):
        raise ValueError("Incompatible incident state namespace, policy or schema")
    current = {}
    for item in findings:
        f = item.to_dict() if isinstance(item, Finding) else deepcopy(item)
        if not f.get("finding_id") or not f.get("affected_tags") or not f.get("diagnostic_type"):
            raise ValueError("Finding identity, type and tags are required")
        _bounds(f)
        if f["finding_id"] in current and current[f["finding_id"]] != f:
            raise ValueError("Conflicting duplicate finding ID")
        current[f["finding_id"]] = f
    fingerprint = _digest([complete, [current[k] for k in sorted(current)]])
    if run_id in state["processed_runs"]:
        if state["processed_runs"][run_id] != fingerprint:
            raise ValueError("Run ID reused with different content")
        return state
    # Incomplete results are not authoritative even for opening incidents.
    if not complete:
        return state
    existing = state["incidents"]
    candidates = {}
    reverse = {}
    by_key = {}
    for i, incident in enumerate(existing):
        by_key.setdefault(incident["signature"], []).append(i)
    work = 0
    for fid, f in sorted(current.items()):
        matches = []
        for i in by_key.get(_key(f), []):
            work += 1
            if work > max_comparisons:
                raise ValueError("Incident reconciliation comparison budget exceeded")
            if any(_overlap(f, interval) for interval in existing[i]["supported_intervals"]):
                matches.append(i)
                reverse.setdefault(i, []).append(fid)
        candidates[fid] = matches
    # Never silently merge or split an ambiguous incident.
    for fid, f in sorted(current.items()):
        matches = candidates[fid]
        if len(matches) == 1 and len(reverse[matches[0]]) == 1:
            incident = existing[matches[0]]
            incident["first_observed"] = min(_timestamp(incident["first_observed"]), _bounds(f)[0]).isoformat()
            incident["last_observed"] = max(_timestamp(incident["last_observed"]), _bounds(f)[1]).isoformat()
            incident["supporting_finding_ids"] = sorted(set(incident["supporting_finding_ids"]) | {fid})
            interval = {"first_observed": _bounds(f)[0].isoformat(), "last_observed": _bounds(f)[1].isoformat()}
            if interval not in incident["supported_intervals"]:
                incident["supported_intervals"].append(interval)
                incident["supported_intervals"].sort(key=lambda x: (x["first_observed"], x["last_observed"]))
            incident["last_seen_run_id"] = run_id
        elif not matches:
            ident = _digest([namespace, policy_version, _key(f), fid])[:32]
            existing.append({"incident_id": ident, "signature": _key(f),
                "diagnostic_type": f["diagnostic_type"], "affected_tags": sorted(set(f["affected_tags"])),
                "first_observed": _bounds(f)[0].isoformat(), "last_observed": _bounds(f)[1].isoformat(),
                "supporting_finding_ids": [fid], "supported_intervals": [
                    {"first_observed": _bounds(f)[0].isoformat(), "last_observed": _bounds(f)[1].isoformat()}],
                "first_seen_run_id": run_id, "last_seen_run_id": run_id,
                "status": "OPEN", "continuous_fault_established": False})
        else:
            state.setdefault("review_required", []).append({
                "run_id": run_id, "finding_id": fid,
                "candidate_incident_ids": sorted(existing[i]["incident_id"] for i in matches),
                "reason": "AMBIGUOUS_OVERLAP", "finding": f})
    state["processed_runs"][run_id] = fingerprint
    existing.sort(key=lambda x: x["incident_id"])
    return state
