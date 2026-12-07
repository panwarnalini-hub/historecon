"""Opt-in, conservative sensor health and sampled incident screening."""
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite

from .classifier import classify_status
from .models import Finding, StatusCategory

BAD = frozenset({
    StatusCategory.BAD_QUALITY, StatusCategory.QUESTIONABLE_QUALITY,
    StatusCategory.COMMUNICATION_FAILURE, StatusCategory.EQUIPMENT_FAILURE,
    StatusCategory.ACCESS_OR_CONFIGURATION,
})


@dataclass(frozen=True)
class SensorHealthConfig:
    """Explicit screening parameters, not engineering limits."""
    expected_interval_seconds: float = 3600
    gap_factor: float = 1.5
    min_points: int = 4
    flatline_seconds: float = 86400
    flatline_tolerance: float = 0.0
    min_good_coverage: float = 0.8
    correlate_overlapping_runs: bool = False
    minimum_overlap_seconds: float = 0.0

    def __post_init__(self):
        for name in ("expected_interval_seconds", "gap_factor", "flatline_seconds",
                     "flatline_tolerance", "min_good_coverage", "minimum_overlap_seconds"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v):
                raise ValueError(name + " must be finite")
        if self.minimum_overlap_seconds < 0 or type(self.correlate_overlapping_runs) is not bool:
            raise ValueError("Invalid overlap settings")
        if self.expected_interval_seconds <= 0 or self.gap_factor < 1:
            raise ValueError("Invalid cadence or gap factor")
        if type(self.min_points) is not int or self.min_points < 2:
            raise ValueError("min_points must be an integer >= 2")
        if self.flatline_seconds <= 0 or self.flatline_tolerance < 0:
            raise ValueError("Invalid flatline settings")
        if not 0 < self.min_good_coverage <= 1:
            raise ValueError("min_good_coverage must be in (0, 1]")


def _numeric(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if isfinite(result) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _good_numeric(row, config):
    return (classify_status(row.status, config) == StatusCategory.GOOD
            and _numeric(row.value) is not None)


def _last_good(row):
    if row is None:
        return None
    return {"timestamp": row.timestamp.isoformat(), "value": _numeric(row.value)}


def _span(rows):
    return (rows[-1].timestamp - rows[0].timestamp).total_seconds()


def _gap(left, right, settings):
    return not 0 < (right.timestamp - left.timestamp).total_seconds() <= (
        settings.expected_interval_seconds * settings.gap_factor)


def _status_runs(rows, config, settings):
    """Split at good/unknown observations, duplicate timestamps and sampling gaps."""
    runs = []
    run = []
    previous = None
    last_good = None
    prior = None

    def flush(next_row):
        if not run:
            return
        onset_bracket = (prior is not None
                         and classify_status(prior.status, config) == StatusCategory.GOOD
                         and not _gap(prior, run[0], settings))
        recovery = (next_row is not None
                    and classify_status(next_row.status, config) == StatusCategory.GOOD
                    and not _gap(run[-1], next_row, settings))
        runs.append((tuple(run), {
            "observed_span_seconds": _span(run),
            "sample_count": len(run),
            "null_sample_count": sum(r.value is None for r in run),
            "recorded_sample_count": sum(r.is_recorded for r in run),
            "onset": "BRACKETED_BY_GOOD_SAMPLE" if onset_bracket else "UNKNOWN",
            "previous_good_sample_timestamp": prior.timestamp.isoformat() if onset_bracket else None,
            "recovery": "GOOD_SAMPLE_OBSERVED" if recovery else "NOT_ESTABLISHED",
            "next_good_sample_timestamp": next_row.timestamp.isoformat() if recovery else None,
            "last_good_recorded": _last_good(last_good),
            "interpretation": "Observed sampled span only; uninterrupted failure is not established.",
        }))
    for row in rows:
        category = classify_status(row.status, config)
        if run and (_gap(run[-1], row, settings) or category not in BAD):
            flush(row)
            run = []
        if category in BAD:
            if not run:
                prior = previous
            run.append(row)
        if row.is_recorded and _good_numeric(row, config):
            last_good = row
        previous = row
    flush(None)
    return runs


def _flatlines(rows, config, settings):
    """Screen good numeric interpolated samples only; do not bridge missing data."""
    run = []
    low = high = None
    for row in rows:
        value = _numeric(row.value)
        eligible = not row.is_recorded and _good_numeric(row, config)
        if run and (not eligible or _gap(run[-1], row, settings)
                    or max(high, value) - min(low, value) > settings.flatline_tolerance):
            if len(run) >= settings.min_points and _span(run) >= settings.flatline_seconds:
                yield tuple(run)
            run = []
        if eligible:
            if not run:
                low = high = value
            else:
                low, high = min(low, value), max(high, value)
            run.append(row)
    if len(run) >= settings.min_points and _span(run) >= settings.flatline_seconds:
        yield tuple(run)


def analyze_sensor_health(observations, config, settings):
    """Return consolidated findings and per-tag evidence eligibility."""
    if not isinstance(settings, SensorHealthConfig):
        raise TypeError("sensor_health must be SensorHealthConfig")
    by_tag = defaultdict(list)
    for row in observations:
        by_tag[row.tag].append(row)
    findings, eligibility, groups = [], {}, defaultdict(list)
    for tag, rows in sorted(by_tag.items()):
        rows.sort(key=lambda r: r.timestamp)
        # Conflicting or duplicate observations at a timestamp are not resolved
        # by arbitrary input order. Exclude those timestamps from screening.
        counts = defaultdict(int)
        for row in rows:
            counts[row.timestamp] += 1
        unique = [r for r in rows if counts[r.timestamp] == 1]
        good = [r for r in unique if _good_numeric(r, config)]
        recorded = [r for r in good if r.is_recorded]
        sampled = [r for r in good if not r.is_recorded]
        expected = max(len(counts), int(_span(rows) / settings.expected_interval_seconds) + 1)
        coverage = len(good) / expected
        sufficient = coverage >= settings.min_good_coverage
        eligibility[tag] = {
            "input_rows": len(rows), "unique_timestamps": len(counts),
            "duplicate_timestamp_rows_excluded": len(rows) - len(unique),
            "good_numeric_samples": len(good), "good_recorded_samples": len(recorded),
            "good_interpolated_samples": len(sampled),
            "estimated_good_numeric_coverage": coverage,
            "expected_interval_seconds": settings.expected_interval_seconds,
            "recorded_flatline": "CANDIDATE_INPUT_AVAILABLE" if len(recorded) >= config.frozen_min_points and config.frozen_after_seconds else "INSUFFICIENT_EVIDENCE_OR_DISABLED",
            "interpolated_flatline": "CANDIDATE_INPUT_AVAILABLE" if sufficient and len(sampled) >= settings.min_points else "INSUFFICIENT_EVIDENCE",
            "physical_sensor_failure": "NOT_ESTABLISHED",
        }
        # Retain duplicate rows as explicit barriers rather than bridging them.
        segments = []
        segment = []
        for row in rows:
            if counts[row.timestamp] != 1:
                if segment:
                    segments.append(segment)
                    segment = []
            else:
                segment.append(row)
        if segment:
            segments.append(segment)
        # Preserve last-good context across clean segments without treating gaps as failures.
        earlier_good = None
        for segment in segments:
            for run, evidence in _status_runs(segment, config, settings):
                if evidence["last_good_recorded"] is None and earlier_good is not None:
                    evidence["last_good_recorded"] = _last_good(earlier_good)
                evidence["status_categories"] = sorted({classify_status(r.status, config).value for r in run})
                findings.append(Finding(
                    "PERSISTENT_DATA_QUALITY_FAILURE" if len(run) >= settings.min_points else "SAMPLED_DATA_QUALITY_EVENT",
                    "medium", (tag,), run[0].timestamp, run[-1].timestamp, evidence,
                    "moderate", "PI_OR_INTEGRATION",
                    "Verify source quality and mapping; retrieve recorded history to establish onset and recovery."
                ))
                # Group only identical observed timestamp sequences, not assumed overlaps.
                groups[tuple(r.timestamp for r in run)].append((tag, evidence))
            for row in segment:
                if row.is_recorded and _good_numeric(row, config):
                    earlier_good = row
            if sufficient:
                for run in _flatlines(segment, config, settings):
                    findings.append(Finding(
                        "INTERPOLATED_FLATLINE", "medium", (tag,),
                        run[0].timestamp, run[-1].timestamp,
                        {"sample_count": len(run), "observed_span_seconds": _span(run),
                         "minimum_value": min(_numeric(r.value) for r in run),
                         "maximum_value": max(_numeric(r.value) for r in run),
                         "tolerance": settings.flatline_tolerance,
                         "recorded_values_only": False,
                         "interpretation": "Interpolated flatline candidate; not evidence of physical sensor failure."},
                        "low", "PI_OR_INTEGRATION",
                        "Retrieve recorded events and compare process state, compression and independent measurements."
                    ))
    if settings.correlate_overlapping_runs:
        from .freshness import correlate_quality_runs
        findings.extend(correlate_quality_runs(findings, settings.minimum_overlap_seconds))
        return findings, eligibility
    for timestamps, members in groups.items():
        if len(members) < 2 or len(timestamps) < settings.min_points:
            continue
        tags = tuple(sorted(tag for tag, _ in members))
        findings.append(Finding(
            "SIMULTANEOUS_PERSISTENT_QUALITY_FAILURE", "medium", tags,
            timestamps[0], timestamps[-1],
            {"affected_tag_count": len(tags), "samples_per_tag": len(timestamps),
             "observed_span_seconds": (timestamps[-1] - timestamps[0]).total_seconds(),
             "per_tag": {tag: evidence for tag, evidence in members},
             "interpretation": "Identical bad sample timestamps; common root cause and continuous failure are unverified."},
            "moderate", "PI_OR_INTEGRATION",
            "Compare verified shared dependencies and healthy related tags; inspect point mappings and acquisition health."
        ))
    return findings, eligibility
