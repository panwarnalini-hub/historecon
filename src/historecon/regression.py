"""Optional load-conditioned regression baselines with model validation."""

from collections import defaultdict
from statistics import median
import math

from .baseline import _scale
from .classifier import classify_status
from .models import Finding, StatusCategory


def regression_analysis(current, historical, config):
    """Return regression findings and per-tag/mode model-validation summaries."""
    history = defaultdict(list)
    for row in historical:
        if _eligible(row, config) and row.operating_load is not None:
            history[(row.tag, _mode_key(row.operating_mode))].append(row)

    current_groups = defaultdict(list)
    for row in current:
        if _eligible(row, config) and row.operating_load is not None:
            current_groups[(row.tag, _mode_key(row.operating_mode))].append(row)

    findings, validations = [], []
    for key, rows in current_groups.items():
        points = sorted(history.get(key, []), key=lambda row: row.timestamp)
        if len(points) < config.baseline_regression_min_points:
            validations.append({
                "tag": key[0], "operating_mode_key": key[1],
                "validation_status": "INSUFFICIENT_HISTORY",
                "historical_point_count": len(points),
                "minimum_required": config.baseline_regression_min_points,
            })
            continue

        x = [float(row.operating_load) for row in points]
        y = [float(row.value) for row in points]
        if max(x) <= min(x):
            validations.append({
                "tag": key[0], "operating_mode_key": key[1],
                "validation_status": "INSUFFICIENT_LOAD_VARIATION",
                "historical_point_count": len(points),
            })
            continue

        # Deterministic interleaved holdout avoids evaluating only the fitted data.
        train = [(a, b) for i, (a, b) in enumerate(zip(x, y)) if i % 5 != 0]
        holdout = [(a, b) for i, (a, b) in enumerate(zip(x, y)) if i % 5 == 0]
        validation = _validate_models(train, holdout, config)
        validations.append({
            "tag": key[0],
            "operating_mode_key": key[1],
            "historical_point_count": len(points),
            **validation,
        })

        # Fit the selected model to all eligible historical data after validation.
        degree = validation.get("selected_degree", 1)
        model = _fit_polynomial(list(zip(x, y)), degree)
        if model is None:
            continue
        residuals = [value - _predict(model, load) for load, value in zip(x, y)]
        residual_center = median(residuals)
        residual_scale, scale_method = _scale(residuals, residual_center)
        load_min, load_max = min(x), max(x)

        deviations = []
        for row in sorted(rows, key=lambda item: item.timestamp):
            load = float(row.operating_load)
            if load < load_min or load > load_max:
                continue
            predicted = _predict(model, load)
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
                    ) and abs(centered_residual) > 0
                )
            if anomalous:
                deviations.append((row, predicted, residual, centered_residual, score))

        windows, active = [], []
        for item in deviations:
            if active and (item[0].timestamp - active[0][0][0].timestamp).total_seconds() > config.baseline_incident_gap_seconds:
                windows.append(active)
                active = []
            active.append(item)
        if active:
            windows.append(active)

        for incident_number, window in enumerate(windows, start=1):
            scores = [item[4] for item in window if item[4] is not None]
            findings.append(Finding(
                diagnostic_type="LOAD_CONDITIONAL_REGRESSION_DEVIATION",
                severity="medium",
                affected_tags=(key[0],),
                first_observed=window[0][0].timestamp,
                last_observed=window[-1][0].timestamp,
                evidence={
                    "baseline_method": "ordinary_least_squares_with_robust_residual_screening" if degree == 1 else "quadratic_least_squares_with_robust_residual_screening",
                    "selected_model_degree": degree,
                    "model_validation": validation,
                    "baseline_point_count": len(points),
                    "current_deviation_point_count": len(window),
                    "operating_mode_key": key[1],
                    "load_variable": "operating_load",
                    "historical_load_min": load_min,
                    "historical_load_max": load_max,
                    "model_coefficients_normalized_load": model,
                    "regression_slope": model["coefficients"][1] / model["scale"],
                    "regression_intercept": model["coefficients"][0] - (model["coefficients"][1] / model["scale"]) * model["center"],
                    "residual_center": residual_center,
                    "residual_robust_scale": residual_scale,
                    "residual_scale_method": scale_method,
                    "median_absolute_residual_z_score": median(scores) if scores else None,
                    "median_residual": median([item[3] for item in window]),
                    "observations": [
                        {
                            "timestamp": item[0].timestamp.isoformat(),
                            "operating_load": float(item[0].operating_load),
                            "observed_value": float(item[0].value),
                            "predicted_value": item[1],
                            "residual": item[2],
                            "centered_residual": item[3],
                            "robust_z_score": item[4],
                        } for item in window
                    ],
                    "minimum_z_score": config.baseline_regression_z_threshold,
                    "minimum_absolute_deviation": config.baseline_regression_min_deviation,
                    "recorded_values_only": True,
                    "extrapolation": "excluded",
                    "interpretation": "Deviation from a validated load-conditioned reference; screening evidence, not proof of equipment fault or process cause.",
                },
                confidence="moderate" if len(window) > 1 else "low",
                suggested_owner="OPERATIONS",
                recommended_action="Review residuals, model validation metrics, operating mode, setpoints and process context before attributing cause.",
            ))
    return findings, validations


def _validate_models(train, holdout, config):
    if len(holdout) < 3 or len(train) < 6:
        return {
            "validation_status": "INSUFFICIENT_HOLDOUT",
            "holdout_point_count": len(holdout),
            "selected_degree": 1,
        }
    linear = _fit_polynomial(train, 1)
    quadratic = _fit_polynomial(train, 2) if len(train) >= 10 else None
    if linear is None:
        return {"validation_status": "LINEAR_FIT_FAILED", "selected_degree": 1}

    linear_residuals = [y - _predict(linear, x) for x, y in holdout]
    linear_metrics = _metrics([y for _, y in holdout], linear_residuals)
    quadratic_metrics = None
    selected_degree = 1
    nonlinear_status = "NOT_SUPPORTED"
    if quadratic is not None:
        quadratic_residuals = [y - _predict(quadratic, x) for x, y in holdout]
        quadratic_metrics = _metrics([y for _, y in holdout], quadratic_residuals)
        improvement = _relative_improvement(linear_metrics["rmse"], quadratic_metrics["rmse"])
        if improvement >= config.baseline_regression_nonlinear_improvement:
            selected_degree = 2
            nonlinear_status = "QUADRATIC_IMPROVES_HOLDOUT"
        else:
            nonlinear_status = "NO_MATERIAL_QUADRATIC_IMPROVEMENT"

    residual_groups = _split_residuals_by_load(holdout, linear_residuals)
    low_scale = _scale(residual_groups[0], median(residual_groups[0]))[0] if residual_groups[0] else None
    high_scale = _scale(residual_groups[1], median(residual_groups[1]))[0] if residual_groups[1] else None
    variance_ratio = None
    heteroscedastic = None
    if low_scale is not None and high_scale is not None:
        variance_ratio = max(low_scale, high_scale) / max(min(low_scale, high_scale), 1e-12)
        heteroscedastic = variance_ratio >= config.baseline_regression_variance_ratio_threshold

    fit_status = "ACCEPTABLE_HOLDOUT_FIT"
    if linear_metrics["r_squared"] is not None and linear_metrics["r_squared"] < config.baseline_regression_min_r_squared:
        fit_status = "WEAK_HOLDOUT_FIT"
    if heteroscedastic:
        fit_status = "RESIDUAL_VARIANCE_CHANGES_WITH_LOAD"

    return {
        "validation_status": fit_status,
        "holdout_strategy": "every_fifth_timestamp_ordered_point",
        "holdout_point_count": len(holdout),
        "linear_holdout_rmse": linear_metrics["rmse"],
        "linear_holdout_r_squared": linear_metrics["r_squared"],
        "quadratic_holdout_rmse": quadratic_metrics["rmse"] if quadratic_metrics else None,
        "quadratic_holdout_r_squared": quadratic_metrics["r_squared"] if quadratic_metrics else None,
        "quadratic_relative_rmse_improvement": (
            _relative_improvement(linear_metrics["rmse"], quadratic_metrics["rmse"])
            if quadratic_metrics else None
        ),
        "nonlinearity_assessment": nonlinear_status,
        "selected_degree": selected_degree,
        "low_load_residual_robust_scale": low_scale,
        "high_load_residual_robust_scale": high_scale,
        "high_to_low_residual_scale_ratio": variance_ratio,
        "heteroscedasticity_suspected": heteroscedastic,
        "variance_assessment_note": "Exploratory low/high load residual-scale comparison; not a formal statistical test.",
    }


def _fit_polynomial(points, degree):
    if len(points) < degree + 2:
        return None
    loads = [x for x, _ in points]
    center = sum(loads) / len(loads)
    scale = math.sqrt(sum((x - center) ** 2 for x in loads) / len(loads))
    if scale <= 0:
        return None
    z = [(x - center) / scale for x, _ in points]
    y = [v for _, v in points]
    columns = [ [value ** power for value in z] for power in range(degree + 1) ]
    matrix = []
    for i in range(degree + 1):
        matrix.append([
            sum(columns[i][k] * columns[j][k] for k in range(len(points)))
            for j in range(degree + 1)
        ] + [sum(columns[i][k] * y[k] for k in range(len(points)))])
    coefficients = _solve(matrix)
    if coefficients is None:
        return None
    return {"center": center, "scale": scale, "coefficients": coefficients}


def _solve(matrix):
    n = len(matrix)
    a = [row[:] for row in matrix]
    for col in range(n):
        pivot = max(range(col, n), key=lambda row: abs(a[row][col]))
        if abs(a[pivot][col]) < 1e-12:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        divisor = a[col][col]
        a[col] = [v / divisor for v in a[col]]
        for row in range(n):
            if row == col:
                continue
            factor = a[row][col]
            a[row] = [a[row][j] - factor * a[col][j] for j in range(n + 1)]
    return [a[i][-1] for i in range(n)]


def _predict(model, load):
    z = (load - model["center"]) / model["scale"]
    return sum(coef * z ** power for power, coef in enumerate(model["coefficients"]))


def _metrics(actual, residuals):
    rmse = math.sqrt(sum(r * r for r in residuals) / len(residuals))
    mean = sum(actual) / len(actual)
    total = sum((v - mean) ** 2 for v in actual)
    r2 = 1.0 - sum(r * r for r in residuals) / total if total > 0 else None
    return {"rmse": rmse, "r_squared": r2}


def _relative_improvement(reference, candidate):
    if reference <= 1e-12:
        return 0.0
    return (reference - candidate) / reference


def _split_residuals_by_load(points, residuals):
    ordered = sorted(zip([x for x, _ in points], residuals), key=lambda item: item[0])
    midpoint = len(ordered) // 2
    return (
        [r for _, r in ordered[:midpoint]],
        [r for _, r in ordered[midpoint:]],
    )


def _eligible(row, config):
    category = classify_status(row.status, config)
    return row.is_recorded and category in {StatusCategory.GOOD, StatusCategory.NOT_PROVIDED} and _is_number(row.value)


def _mode_key(mode):
    return None if mode is None else mode.strip().casefold()


def _is_number(value):
    if value is None or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False
