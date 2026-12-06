"""Optional contextual models with chronological calibration and explicit relationships."""
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite
from statistics import median

from .adaptive import AdaptiveConfig, _segments, _aligned
from .baseline import _quantile
from .models import Finding


@dataclass(frozen=True)
class ContextualConfig:
    sampling: AdaptiveConfig = AdaptiveConfig()
    relationships: tuple = ()  # (target, (predictor, ...))
    min_train: int = 40
    min_calibration: int = 20
    calibration_fraction: float = 0.3
    residual_quantile: float = 0.95
    min_validation_r2: float = 0.6
    residual_floor: float = 0.0
    min_consecutive: int = 3
    flatline_window: int = 12
    flatline_quantile: float = 0.05
    min_reference_windows: int = 10
    max_features: int = 16
    flatline_range_fraction: float = 1.0
    flatline_min_windows: int = 1
    flatline_sliding_reference: bool = False

    def __post_init__(self):
        if not isinstance(self.sampling, AdaptiveConfig):
            raise TypeError("sampling must be AdaptiveConfig")
        for name in ("min_train", "min_calibration", "min_consecutive",
                     "flatline_window", "min_reference_windows", "max_features"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 2:
                raise ValueError(name + " must be integer >= 2")
        if type(self.flatline_min_windows) is not int or self.flatline_min_windows < 1:
            raise ValueError("flatline_min_windows must be positive")
        if type(self.flatline_sliding_reference) is not bool:
            raise TypeError("flatline_sliding_reference must be bool")
        for name in ("flatline_range_fraction", "calibration_fraction", "residual_quantile", "min_validation_r2",
                     "residual_floor", "flatline_quantile"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v):
                raise ValueError(name + " must be finite")
        if not 0 < self.calibration_fraction < 1 or not 0.5 < self.residual_quantile < 1:
            raise ValueError("Invalid calibration settings")
        if not 0 <= self.min_validation_r2 <= 1 or self.residual_floor < 0:
            raise ValueError("Invalid validation settings")
        if not 0 < self.flatline_range_fraction <= 1:
            raise ValueError("flatline_range_fraction must be in (0, 1]")
        if not 0 < self.flatline_quantile < 0.5:
            raise ValueError("Invalid flatline quantile")
        seen = set()
        for target, features in self.relationships:
            if (not isinstance(target, str) or not target or not isinstance(features, tuple)
                    or not 1 <= len(features) <= self.max_features
                    or any(not isinstance(f, str) or not f for f in features)
                    or target in features or len(set(features)) != len(features) or target in seen):
                raise ValueError("Relationships require unique targets and distinct predictor tags")
            seen.add(target)


def _ranges(runs, size, sliding=False):
    """Nonoverlapping historical windows avoid counting overlapping windows as independent."""
    return [max(float(r.value) for r in run[i:i+size]) -
            min(float(r.value) for r in run[i:i+size])
            for run in runs for i in range(0, len(run)-size+1, 1 if sliding else size)]


def _matrix(segments, tags):
    indexed = [_aligned(segments, tag) for tag in tags]
    result = defaultdict(list)
    for stamp in sorted(set.intersection(*(set(index) for index in indexed))):
        rows = [index[stamp] for index in indexed]
        context = rows[0][1]
        if all(key == context for _, key in rows):
            result[context].append((stamp, [float(row.value) for row, _ in rows]))
    return result


def _find(kind, tags, first, last, context, evidence, action):
    mode, band, recorded = context
    return Finding(kind, "medium", tuple(tags), first, last,
                   dict(evidence, operating_mode_key=mode, operating_load_band_index=band,
                        recorded_values_only=recorded,
                        interpretation="Statistical investigation candidate; physical fault not established."),
                   "moderate" if recorded and mode is not None and band is not None else "low",
                   "OPERATIONS", action)


def _flatlines(current, historical, settings):
    findings, summary = [], []
    for key, runs in sorted(current.items(), key=lambda item: repr(item[0])):
        historical_runs = historical.get(key, [])
        independent_count = len(_ranges(historical_runs, settings.flatline_window))
        ref = _ranges(historical_runs, settings.flatline_window, settings.flatline_sliding_reference)
        entry = {"tag": key[0], "context": list(key[1:]), "reference_windows": len(ref),
                 "status": "INSUFFICIENT_EVIDENCE", "nonoverlapping_reference_windows": independent_count}
        summary.append(entry)
        if independent_count < settings.min_reference_windows:
            continue
        threshold = _quantile(ref, settings.flatline_quantile) * settings.flatline_range_fraction
        entry["historical_range_limit"] = threshold
        entry["historical_median_range"] = median(ref)
        if threshold <= 0:
            entry["status"] = "REFERENCE_INCLUDES_FLAT_WINDOWS"
            continue
        entry["status"] = "SCREENED"
        for run in runs:
            active = None
            end = None
            smallest = None
            n = settings.flatline_window
            def emit():
                if active is not None and end-active-n+2 >= settings.flatline_min_windows:
                    findings.append(_find("ADAPTIVE_FLATLINE_CANDIDATE", (key[0],),
                        run[active].timestamp, run[end].timestamp, key[1:],
                        {"reference_windows": len(ref), "historical_range_limit": threshold,
                         "historical_median_range": median(ref), "minimum_observed_window_range": smallest,
                         "window_samples": n, "observed_samples": end-active+1,
                         "range_fraction": settings.flatline_range_fraction,
                         "minimum_consecutive_windows": settings.flatline_min_windows},
                        "Compare independent process measurements and archived events; unusually low variability alone does not prove freezing."))
            for i in range(len(run)-n+1):
                values = [float(r.value) for r in run[i:i+n]]
                spread = max(values)-min(values)
                if spread < threshold:
                    if active is None:
                        active, smallest = i, spread
                    end = i+n-1
                    smallest = min(smallest, spread)
                elif active is not None:
                    emit()
                    active = end = smallest = None
            emit()
    return findings, summary


def _models(current, historical, settings):
    if not settings.relationships:
        return [], []
    try:
        import numpy as np
        from sklearn.linear_model import LinearRegression
        from sklearn.metrics import r2_score
    except ImportError as exc:
        raise ImportError("Install historecon[ml] for contextual regression") from exc
    findings, summary = [], []
    for target, features in settings.relationships:
        tags = (target,) + features
        refs, now = _matrix(historical, tags), _matrix(current, tags)
        if not now:
            summary.append({"target": target, "predictors": list(features),
                            "status": "INSUFFICIENT_ALIGNED_EVIDENCE"})
        for context, samples in now.items():
            reference = refs.get(context, [])
            ncal = max(settings.min_calibration, int(len(reference)*settings.calibration_fraction))
            ntrain = len(reference)-ncal
            entry = {"target": target, "predictors": list(features), "context": list(context),
                     "train_count": max(0, ntrain), "calibration_count": min(ncal, len(reference)),
                     "current_count": len(samples), "status": "INSUFFICIENT_EVIDENCE"}
            summary.append(entry)
            if ntrain < max(settings.min_train, 2*len(features)+1) or len(samples) < settings.min_consecutive:
                continue
            ref = np.asarray([v for _, v in reference], dtype=float)
            x, y = ref[:, 1:], ref[:, 0]
            low, high = x[:ntrain].min(axis=0), x[:ntrain].max(axis=0)
            if np.any(high <= low):
                entry["status"] = "CONSTANT_PREDICTOR"
                continue
            model = LinearRegression().fit(x[:ntrain], y[:ntrain])
            valid = np.all((x[ntrain:] >= low) & (x[ntrain:] <= high), axis=1)
            if int(valid.sum()) < settings.min_calibration:
                entry["status"] = "INSUFFICIENT_IN_DOMAIN_CALIBRATION"
                continue
            cy = y[ntrain:][valid]
            pred = model.predict(x[ntrain:][valid])
            if np.ptp(cy) == 0:
                entry["status"] = "CONSTANT_CALIBRATION_TARGET"
                continue
            score = float(r2_score(cy, pred))
            errors = np.abs(cy-pred)
            limit = max(settings.residual_floor, _quantile(errors.tolist(), settings.residual_quantile))
            entry.update(validation_r2=score, calibration_residual_limit=limit,
                         in_domain_calibration_count=int(valid.sum()))
            if not isfinite(score) or not isfinite(limit) or score < settings.min_validation_r2 or limit <= 0:
                entry["status"] = "MODEL_NOT_VALIDATED"
                continue
            entry["status"] = "SCREENED"
            entry["out_of_domain_count"] = 0
            active = []
            previous = None
            def emit():
                if len(active) >= settings.min_consecutive:
                    findings.append(_find("CONTEXTUAL_SENSOR_DEVIATION", tags, active[0][0], active[-1][0],
                        context, {"target": target, "predictors": list(features), "validation_r2": score,
                                  "residual_limit": limit, "sample_count": len(active),
                                  "maximum_absolute_residual": max(abs(v[1]-v[2]) for v in active),
                                  "first_actual": active[0][1], "first_expected": active[0][2],
                                  "last_actual": active[-1][1], "last_expected": active[-1][2]},
                        "Compare expected and actual target behaviour, verify predictor health and inspect process changes."))
            for stamp, values in samples:
                vector = np.asarray(values[1:])
                if previous is not None and (stamp-previous).total_seconds() > (
                        settings.sampling.expected_interval_seconds*settings.sampling.gap_factor):
                    emit()
                    active = []
                previous = stamp
                if not np.all((vector >= low) & (vector <= high)):
                    entry["out_of_domain_count"] += 1
                    emit()
                    active = []
                    continue
                expected = float(model.predict(vector.reshape(1,-1))[0])
                if abs(values[0]-expected) > limit:
                    active.append((stamp, values[0], expected))
                else:
                    emit()
                    active = []
            emit()
    return findings, summary


def analyze_contextual(current, historical, config, settings):
    if not isinstance(settings, ContextualConfig):
        raise TypeError("contextual must be ContextualConfig")
    cutoff = min((r.timestamp for r in current), default=None)
    if cutoff is not None and any(r.timestamp >= cutoff for r in historical):
        raise ValueError("Contextual reference must strictly precede current window")
    refs = _segments(historical, config, settings.sampling)
    now = _segments(current, config, settings.sampling)
    flat, flat_summary = _flatlines(now, refs, settings)
    model, model_summary = _models(now, refs, settings)
    covered = {entry["tag"] for entry in flat_summary}
    for tag in sorted({r.tag for r in current}-covered):
        flat_summary.append({"tag": tag, "status": "INSUFFICIENT_EVIDENCE"})
    return flat + model, {"flatlines": flat_summary, "models": model_summary}
