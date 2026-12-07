"""Bounded status-event incident reconstruction."""

from collections import defaultdict, Counter

from .models import Finding, StatusCategory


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


def reconstruct_status_findings(events, config):
    """Create bounded per-tag/category incidents; gaps are measured from incident start."""
    grouped = defaultdict(list)
    for observation, category in events:
        grouped[(observation.tag, category)].append(observation)

    findings = []
    for (tag, category), rows in grouped.items():
        rows.sort(key=lambda row: row.timestamp)
        windows = []
        current = []
        for row in rows:
            if current and (row.timestamp - current[0].timestamp).total_seconds() > config.incident_gap_seconds:
                windows.append(current)
                current = []
            current.append(row)
        if current:
            windows.append(current)

        owner, action, severity = _routing(category)
        profile = config.status_profile
        if profile is not None:
            owner = profile.owner_overrides.get(category.value, owner)
            action = profile.action_overrides.get(category.value, action)
            severity = profile.severity_overrides.get(category.value, severity)

        for index, incident_rows in enumerate(windows, start=1):
            raw_statuses = sorted({row.status for row in incident_rows if row.status is not None})
            findings.append(Finding(
                diagnostic_type="BAD_QUALITY_EVENTS" if category == StatusCategory.BAD_QUALITY
                    else "STATUS_" + category.value,
                severity=severity,
                affected_tags=(tag,),
                first_observed=incident_rows[0].timestamp,
                last_observed=incident_rows[-1].timestamp,
                evidence={
                    "incident_index_for_tag_category": index,
                    "raw_statuses": raw_statuses,
                    "event_count": len(incident_rows),
                    "null_value_count": sum(row.value is None for row in incident_rows),
                    "timestamps": [row.timestamp.isoformat() for row in incident_rows[:100]],
                    "status_category": category.value,
                    "incident_gap_seconds": config.incident_gap_seconds,
                    "profile": profile.name if profile is not None else None,
                },
                confidence="high" if len(incident_rows) > 1 else "moderate",
                suggested_owner=owner,
                recommended_action=action,
            ))
    return findings


def correlate_status_incidents(events, window_seconds):
    """Correlate distinct tags in anchored time windows, not transitive time chains."""
    if len(events) < 2:
        return []
    ordered = sorted(events, key=lambda item: item[0].timestamp)
    # Maintain the same anchored windows and last-write dedup semantics.
    # Each input enters and leaves the window once; evidence materialization
    # remains proportional to the distinct values emitted in each finding.
    unique = {}
    tags, sources, statuses, categories = Counter(), Counter(), Counter(), Counter()
    end = 0

    def change(item, delta):
        obs, category = item
        for counter, value in ((tags, obs.tag), (sources, obs.source),
                               (statuses, obs.status), (categories, category.value)):
            if counter is tags or counter is categories or value:
                counter[value] += delta
                if not counter[value]:
                    del counter[value]

    for start, (observation, _) in enumerate(ordered):
        anchor = observation.timestamp
        while end < len(ordered) and (end == start or
                (ordered[end][0].timestamp-anchor).total_seconds() <= window_seconds):
            change(ordered[end], 1)
            end += 1
        if len(tags) >= 2:
            affected = tuple(sorted(tags))
            source_values = sorted(sources)
            finding = Finding(
                "SIMULTANEOUS_STATUS_FAILURE", "medium", affected,
                anchor, ordered[end-1][0].timestamp,
                {
                    "affected_tag_count": len(affected),
                    "event_count": end-start,
                    "raw_statuses": sorted(statuses),
                    "status_categories": sorted(categories),
                    "shared_sources": source_values,
                    "correlation_window_seconds": window_seconds,
                    "interpretation": "Temporal correlation only; common cause is not established.",
                },
                "moderate" if source_values else "low",
                "PI_OR_INTEGRATION",
                "Check shared source/interface dependencies and compare event timing before assigning root cause.",
            )
            unique[(affected, finding.first_observed, finding.last_observed)] = finding
        change(ordered[start], -1)
    return list(unique.values())
