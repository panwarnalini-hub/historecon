"""Historical reference baselines, segmented by operating mode."""

from collections import defaultdict
from statistics import median

from .classifier import classify_status
from .models import Finding, StatusCategory


def _mad(values, center):
    return median([abs(value - center) for value in values])


def _quantile(values, fraction):
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _scale(values, center):
    """Return a robust standard-deviation estimate, preferring MAD to IQR."""
    mad = _mad(values, center)
    if mad > 0:
        return 1.4826 * mad, "MAD"
    iqr = _quantile(values, 0.75) - _quantile(values, 0.25)
    if iqr > 0:
        return iqr / 1.349, "IQR"
    return 0.0, "ZERO_SPREAD"


def _mode_key(mode):
    return None if mode is None else mode.strip().casefold()


def _load_band(load, width):
    if load is None or width is None:
        return None
    return int(load // width)


def historical_baseline_findings(current, historical, config):
    """Compare values only with matching tag, operating mode and load band."""
    baseline_values = defaultdict(list)
    baseline_labels = {}
    for row in historical:
        category = classify_status(row.status, config)
        if not row.is_recorded or category not in {StatusCategory.GOOD, StatusCategory.NOT_PROVIDED}:
            continue
        if _is_number(row.value):
            key = (row.tag, _mode_key(row.operating_mode), _load_band(row.operating_load, config.baseline_load_band_width))
            baseline_values[key].append(float(row.value))
            baseline_labels[key] = row.operating_mode

    current_values = defaultdict(list)
    current_labels = {}
    for row in current:
        category = classify_status(row.status, config)
        if not row.is_recorded or category not in {StatusCategory.GOOD, StatusCategory.NOT_PROVIDED}:
            continue
        if _is_number(row.value):
            key = (row.tag, _mode_key(row.operating_mode), _load_band(row.operating_load, config.baseline_load_band_width))
            current_values[key].append(row)
            current_labels[key] = row.operating_mode

    findings = []
    for key, rows in current_values.items():
        tag, mode_key, load_band = key
        values = baseline_values.get(key, [])
        if len(values) < config.baseline_min_points:
            # Never fall back to a pooled tag baseline: it can mix unlike operating states.
            continue
        center = median(values)
        scale, scale_method = _scale(values, center)
        deviations = []
        for row in sorted(rows, key=lambda item: item.timestamp):
            value = float(row.value)
            delta = value - center
            if scale > 0:
                score = abs(delta) / scale
                anomalous = score >= config.baseline_z_threshold and abs(delta) >= config.baseline_min_deviation
            else:
                score = None
                anomalous = abs(delta) >= max(config.baseline_min_deviation, config.baseline_zero_spread_tolerance) and abs(delta) > 0
            if anomalous:
                deviations.append((row, delta, score))

        windows = []
        active = []
        for item in deviations:
            if active and (item[0].timestamp - active[0][0].timestamp).total_seconds() > config.baseline_incident_gap_seconds:
                windows.append(active)
                active = []
            active.append(item)
        if active:
            windows.append(active)

        for incident_number, window in enumerate(windows, start=1):
            observed = [float(item[0].value) for item in window]
            deltas = [item[1] for item in window]
            scores = [item[2] for item in window if item[2] is not None]
            direction = "ABOVE_BASELINE" if median(deltas) > 0 else "BELOW_BASELINE"
            findings.append(Finding(
                diagnostic_type="HISTORICAL_BASELINE_DEVIATION",
                severity="medium",
                affected_tags=(tag,),
                first_observed=window[0][0].timestamp,
                last_observed=window[-1][0].timestamp,
                evidence={
                    "baseline_point_count": len(values),
                    "current_deviation_point_count": len(window),
                    "operating_mode": baseline_labels.get(key) or current_labels.get(key),
                    "operating_mode_key": mode_key,
                    "operating_load_band_index": load_band,
                    "operating_load_band_min": (load_band * config.baseline_load_band_width) if load_band is not None else None,
                    "operating_load_band_max": ((load_band + 1) * config.baseline_load_band_width) if load_band is not None else None,
                    "operating_load_band_width": config.baseline_load_band_width,
                    "baseline_median": center,
                    "baseline_robust_scale": scale,
                    "scale_method": scale_method,
                    "median_absolute_z_score": median(scores) if scores else None,
                    "median_deviation": median(deltas),
                    "deviation_direction": direction,
                    "observed_min": min(observed),
                    "observed_max": max(observed),
                    "minimum_z_score": config.baseline_z_threshold,
                    "minimum_absolute_deviation": config.baseline_min_deviation,
                    "incident_number_for_tag_and_mode": incident_number,
                    "recorded_values_only": True,
                    "baseline_segmentation": "tag_operating_mode_and_load_band",
                    "interpretation": "Deviation from the historical reference for this operating mode and load band; investigate process context before attributing cause.",
                },
                confidence="moderate" if len(window) > 1 else "low",
                suggested_owner="OPERATIONS",
                recommended_action="Compare the deviation with operating mode, setpoint changes, maintenance activity and the tag's historical context.",
            ))
    return findings


def _is_number(value):
    if value is None or isinstance(value, bool):
        return False
    try:
        import math
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False
