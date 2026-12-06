"""Optional load-conditioned linear regression baselines."""

from collections import defaultdict
from statistics import median

from .baseline import _scale
from .classifier import classify_status
from .models import Finding, StatusCategory


def regression_baseline_findings(current, historical, config):
    """Flag residual deviations from per-tag, per-mode load/value regressions.

    Uses ordinary least squares for an interpretable conditional expectation and
    robust residual spread (MAD/IQR) for screening. It intentionally avoids
    extrapolating beyond the historical load range.
    """
    history = defaultdict(list)
    for row in historical:
        if not _eligible(row, config) or row.operating_load is None:
            continue
        history[(row.tag, _mode_key(row.operating_mode))].append(
            (float(row.operating_load), float(row.value))
        )

    current_groups = defaultdict(list)
    for row in current:
        if not _eligible(row, config) or row.operating_load is None:
            continue
        current_groups[(row.tag, _mode_key(row.operating_mode))].append(row)

    findings = []
    for key, rows in current_groups.items():
        points = history.get(key, [])
        if len(points) < config.baseline_regression_min_points:
            continue
        loads = [point[0] for point in points]
        values = [point[1] for point in points]
        x_mean = sum(loads) / len(loads)
        y_mean = sum(values) / len(values)
        sxx = sum((x - x_mean) ** 2 for x in loads)
        if sxx <= 0:
            continue
        slope = sum((x - x_mean) * (y - y_mean) for x, y in points) / sxx
        intercept = y_mean - slope * x_mean
        residuals = [y - (intercept + slope * x) for x, y in points]
        residual_center = median(residuals)
        residual_scale, scale_method = _scale(residuals, residual_center)
        load_min, load_max = min(loads), max(loads)

        deviations = []
        for row in sorted(rows, key=lambda item: item.timestamp):
            load = float(row.operating_load)
            # Avoid making claims outside the domain represented by training data.
            if load < load_min or load > load_max:
                continue
            predicted = intercept + slope * load
            residual = float(row.value) - predicted
            centered_residual = residual - residual_center
            if residual_scale > 0:
                score = abs(centered_residual) / residual_scale
                anomalous = (
                    score >= config.baseline_regression_z_threshold
                    and abs(centered_residual) >= config.baseline_regression_min_deviation
                )
            else:
                score = None
                anomalous = (
                    abs(centered_residual) >= max(
                        config.baseline_regression_min_deviation,
                        config.baseline_regression_zero_spread_tolerance,
                    )
                    and abs(centered_residual) > 0
                )
            if anomalous:
                deviations.append((row, predicted, residual, centered_residual, score))

        windows = []
        active = []
        for item in deviations:
            if active and (
                item[0].timestamp - active[0][0].timestamp
            ).total_seconds() > config.baseline_incident_gap_seconds:
                windows.append(active)
                active = []
            active.append(item)
        if active:
            windows.append(active)

        for incident_number, window in enumerate(windows, start=1):
            residual_values = [item[3] for item in window]
            scores = [item[4] for item in window if item[4] is not None]
            findings.append(Finding(
                diagnostic_type="LOAD_CONDITIONAL_REGRESSION_DEVIATION",
                severity="medium",
                affected_tags=(key[0],),
                first_observed=window[0][0].timestamp,
                last_observed=window[-1][0].timestamp,
                evidence={
                    "baseline_method": "ordinary_least_squares_with_robust_residual_screening",
                    "baseline_point_count": len(points),
                    "current_deviation_point_count": len(window),
                    "operating_mode_key": key[1],
                    "load_variable": "operating_load",
                    "historical_load_min": load_min,
                    "historical_load_max": load_max,
                    "regression_intercept": intercept,
                    "regression_slope": slope,
                    "residual_center": residual_center,
                    "residual_robust_scale": residual_scale,
                    "residual_scale_method": scale_method,
                    "median_absolute_residual_z_score": median(scores) if scores else None,
                    "median_residual": median(residual_values),
                    "observations": [
                        {
                            "timestamp": item[0].timestamp.isoformat(),
                            "operating_load": float(item[0].operating_load),
                            "observed_value": float(item[0].value),
                            "predicted_value": item[1],
                            "residual": item[2],
                            "centered_residual": item[3],
                            "robust_z_score": item[4],
                        }
                        for item in window
                    ],
                    "minimum_z_score": config.baseline_regression_z_threshold,
                    "minimum_absolute_deviation": config.baseline_regression_min_deviation,
                    "recorded_values_only": True,
                    "extrapolation": "excluded",
                    "interpretation": "Observed value deviates from the historical load-conditioned linear expectation; this is a screening signal, not proof of equipment fault or process cause.",
                },
                confidence="moderate" if len(window) > 1 else "low",
                suggested_owner="OPERATIONS",
                recommended_action="Review the load-conditioned residual alongside operating mode, setpoints, process constraints, maintenance history and model fit before attributing cause.",
            ))
    return findings


def _eligible(row, config):
    category = classify_status(row.status, config)
    return (
        row.is_recorded
        and category in {StatusCategory.GOOD, StatusCategory.NOT_PROVIDED}
        and _is_number(row.value)
    )


def _mode_key(mode):
    return None if mode is None else mode.strip().casefold()


def _is_number(value):
    if value is None or isinstance(value, bool):
        return False
    try:
        import math
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False
