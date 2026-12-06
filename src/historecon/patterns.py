"""Optional historical AB-join matrix profile screening."""
from dataclasses import dataclass
from math import isfinite

from .adaptive import AdaptiveConfig, _segments
from .baseline import _quantile
from .contextual import _find


@dataclass(frozen=True)
class PatternConfig:
    sampling: AdaptiveConfig = AdaptiveConfig()
    tags: tuple = ()
    window_samples: int = 12
    calibration_fraction: float = 0.3
    min_reference_windows: int = 20
    min_calibration_windows: int = 20
    score_quantile: float = 0.975
    distance_floor: float = 0.1
    min_consecutive: int = 2
    cadence_tolerance_fraction: float = 0.05
    max_points_per_context: int = 10000
    max_join_comparisons: int = 25000000
    distance_multiplier: float = 1.0
    report_window_centers: bool = False

    def __post_init__(self):
        if not isinstance(self.sampling, AdaptiveConfig):
            raise TypeError("sampling must be AdaptiveConfig")
        for name in ("window_samples", "min_reference_windows", "min_calibration_windows",
                     "min_consecutive", "max_points_per_context", "max_join_comparisons"):
            v = getattr(self, name)
            if type(v) is not int or v < (3 if name == "window_samples" else 1):
                raise ValueError("Invalid " + name)
        for name in ("calibration_fraction", "score_quantile", "distance_floor",
                     "cadence_tolerance_fraction", "distance_multiplier"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v):
                raise ValueError("Invalid " + name)
        if not 0 < self.calibration_fraction < 1 or not 0.5 < self.score_quantile < 1:
            raise ValueError("Invalid calibration settings")
        if self.distance_multiplier < 1 or type(self.report_window_centers) is not bool:
            raise ValueError("Invalid pattern threshold multiplier or localization setting")
        if self.distance_floor < 0 or not 0 <= self.cadence_tolerance_fraction < 0.5:
            raise ValueError("Invalid distance or cadence tolerance")
        if (not isinstance(self.tags, tuple) or any(not isinstance(t, str) or not t.strip()
                for t in self.tags) or len(set(self.tags)) != len(self.tags)):
            raise ValueError("tags must be a tuple of distinct sensor names")


def _regular(runs, settings):
    """Split at cadence departures, including oversampling."""
    expected = settings.sampling.expected_interval_seconds
    tolerance = expected * settings.cadence_tolerance_fraction
    result = []
    for run in runs:
        active = []
        for row in run:
            if active and abs((row.timestamp-active[-1].timestamp).total_seconds()-expected) > tolerance:
                result.append(active)
                active = []
            active.append(row)
        if active:
            result.append(active)
    return result


def _windows(runs, m):
    return sum(max(0, len(run)-m+1) for run in runs)


def _split_reference(runs, settings):
    """Disjoint chronological fit and calibration samples, without bridging gaps."""
    n = sum(map(len, runs))
    cut = int(n*(1-settings.calibration_fraction))
    fit, calibration = [], []
    for run in runs:
        k = min(max(cut, 0), len(run))
        if k:
            fit.append(run[:k])
        if k < len(run):
            calibration.append(run[k:])
        cut -= k
    return fit, calibration


def _join(query, fit, m, np, stumpy):
    """Nearest historical subsequence using separate AB joins per contiguous run."""
    q = np.asarray([float(r.value) for r in query], dtype=np.float64)
    best = np.full(len(query)-m+1, np.inf)
    matches = [None]*len(best)
    for run in fit:
        if len(run) < m:
            continue
        values = np.asarray([float(r.value) for r in run], dtype=np.float64)
        profile = stumpy.stump(q, m, T_B=values, ignore_trivial=False)
        distances = np.asarray(profile[:, 0], dtype=float)
        indices = np.asarray(profile[:, 1], dtype=int)
        for i in np.flatnonzero(np.isfinite(distances) & (indices >= 0) & (distances < best)):
            j = indices[i]
            best[i] = distances[i]
            matches[i] = (run[j].timestamp, run[j+m-1].timestamp)
    return best, matches


def _valid_windows(run, m, np):
    values = np.asarray([float(r.value) for r in run], dtype=float)
    # Flat/near-constant windows are handled by other detectors, not shape novelty.
    return np.asarray([np.std(values[i:i+m]) > 1e-8 for i in range(len(run)-m+1)])


def _nonconstant_runs(runs, m, np):
    """Remove constant candidate windows without creating synthetic adjacency.

    STUMPY handles constant subsequences internally. For reference matches we
    retain them only if the matched reference window is nonconstant; instead
    split the reference into individual valid-window blocks here.
    """
    result = []
    for run in runs:
        if len(run) < m:
            continue
        active = None
        valid = _valid_windows(run, m, np)
        for i, flag in enumerate(valid):
            if flag and active is None:
                active = i
            if not flag and active is not None:
                result.append(run[active:i+m-1])
                active = None
        if active is not None:
            result.append(run[active:])
    return result


def analyze_patterns(current, historical, config, settings):
    if not isinstance(settings, PatternConfig):
        raise TypeError("patterns must be PatternConfig")
    cutoff = min((r.timestamp for r in current), default=None)
    if cutoff is not None and any(r.timestamp >= cutoff for r in historical):
        raise ValueError("Pattern reference must strictly precede current window")
    if not settings.tags:
        return [], {"tags": []}
    try:
        import numpy as np
        import stumpy
    except ImportError as exc:
        raise ImportError("Install historecon[patterns] for pattern diagnostics") from exc
    selected = set(settings.tags)
    refs = _segments([r for r in historical if r.tag in selected], config, settings.sampling)
    now = _segments([r for r in current if r.tag in selected], config, settings.sampling)
    findings, summary = [], []
    m = settings.window_samples
    for key, raw_runs in sorted(now.items(), key=lambda item: repr(item[0])):
        runs = _regular(raw_runs, settings)
        reference = _regular(refs.get(key, []), settings)
        entry = {"tag": key[0], "context": list(key[1:]), "status": "INSUFFICIENT_EVIDENCE",
                 "window_samples": m, "current_windows": _windows(runs, m)}
        summary.append(entry)
        if sum(map(len, runs))+sum(map(len, reference)) > settings.max_points_per_context:
            entry["status"] = "POINT_BUDGET_EXCEEDED"
            continue
        fit, calibration = _split_reference(reference, settings)
        fit = _nonconstant_runs(fit, m, np)
        nfit, ncal = _windows(fit, m), _windows(calibration, m)
        entry.update(reference_windows=nfit, calibration_windows=ncal)
        if nfit < settings.min_reference_windows or ncal < settings.min_calibration_windows or not entry["current_windows"]:
            continue
        if nfit*(ncal+entry["current_windows"]) > settings.max_join_comparisons:
            entry["status"] = "JOIN_BUDGET_EXCEEDED"
            continue
        scores = []
        for run in calibration:
            if len(run) >= m:
                dist, _ = _join(run, fit, m, np, stumpy)
                scores.extend(dist[_valid_windows(run, m, np) & np.isfinite(dist)].tolist())
        entry["valid_calibration_windows"] = len(scores)
        if len(scores) < settings.min_calibration_windows:
            continue
        limit = max(settings.distance_floor, _quantile(scores, settings.score_quantile) * settings.distance_multiplier)
        entry.update(status="SCREENED", distance_limit=limit, score_quantile=settings.score_quantile,
                     scored_windows=0, constant_windows_excluded=0, anomalous_windows=0)
        for run in runs:
            if len(run) < m:
                continue
            dist, matches = _join(run, fit, m, np, stumpy)
            valid = _valid_windows(run, m, np)
            entry["constant_windows_excluded"] += int((~valid).sum())
            valid &= np.isfinite(dist)
            entry["scored_windows"] += int(valid.sum())
            flags = valid & (dist > limit)
            entry["anomalous_windows"] += int(flags.sum())
            active = []
            def emit():
                if len(active) < settings.min_consecutive:
                    return
                peak = max(active, key=lambda i: dist[i])
                nearest = matches[peak]
                first = active[0] + (m//2 if settings.report_window_centers else 0)
                last = active[-1] + (m//2 if settings.report_window_centers else m-1)
                findings.append(_find("TEMPORAL_PATTERN_ANOMALY", (key[0],),
                    run[first].timestamp, run[last].timestamp, key[1:],
                    {"method": "STUMPY_AB_JOIN", "window_samples": m,
                     "anomalous_window_count": len(active), "maximum_distance": float(dist[peak]),
                     "distance_limit": limit, "reference_windows": nfit,
                     "valid_calibration_windows": len(scores),
                     "peak_window_start": run[peak].timestamp.isoformat(),
                     "nearest_reference_start": nearest[0].isoformat(),
                     "nearest_reference_end": nearest[1].isoformat(),
                     "normalization": "z-normalized Euclidean distance",
                     "window_coverage_start": run[active[0]].timestamp.isoformat(),
                     "window_coverage_end": run[active[-1]+m-1].timestamp.isoformat(),
                     "localization": "window_centers" if settings.report_window_centers else "full_windows",
                     "distance_multiplier": settings.distance_multiplier},
                    "Compare the unusual sequence with the closest historical pattern and verify operating conditions and source sampling."))
            for i, flag in enumerate(flags):
                if flag:
                    active.append(i)
                else:
                    emit()
                    active = []
            emit()
        if not entry["scored_windows"]:
            entry["status"] = "NO_VALID_CURRENT_WINDOWS"
    covered = {entry["tag"] for entry in summary}
    for tag in sorted(selected-covered):
        summary.append({"tag": tag, "status": "INSUFFICIENT_EVIDENCE"})
    return findings, {"tags": summary}
