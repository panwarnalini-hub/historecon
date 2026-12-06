"""Opt-in statistical screening using strictly earlier reference observations."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite
from statistics import median, mean, stdev

from .baseline import _quantile, _scale
from .sensor_health import _good_numeric, _numeric
from .models import Finding


@dataclass(frozen=True)
class AdaptiveConfig:
    min_reference_points: int = 30
    min_current_points: int = 12
    expected_interval_seconds: float = 3600
    gap_factor: float = 1.5
    rate_quantile: float = 0.99
    rate_multiplier: float = 3.0
    scale_floor: float = 0.0
    ewma_alpha: float = 0.2
    ewma_limit: float = 3.0
    cusum_allowance: float = 0.5
    cusum_limit: float = 8.0
    min_sustained_points: int = 3
    allow_interpolated: bool = False
    allow_unknown_mode: bool = False
    change_backend: str = "none"
    change_penalty: float = 10.0
    change_min_size: int = 6
    relationship_pairs: tuple = ()
    correlation_delta: float = 0.3
    seasonal_period_samples: int = 0
    seasonal_baseline_enabled: bool = False
    seasonal_rate_enabled: bool = False
    seasonal_baseline_z: float = 3.5
    seasonal_baseline_min_points: int = 3
    seasonal_rate_floor: float = 0.0

    def __post_init__(self):
        if type(self.seasonal_period_samples) is not int or self.seasonal_period_samples == 1 or self.seasonal_period_samples < 0:
            raise ValueError("seasonal_period_samples must be zero or >= 2")
        if type(self.seasonal_baseline_enabled) is not bool or type(self.seasonal_rate_enabled) is not bool:
            raise TypeError("Seasonal screening switches must be boolean")
        if (self.seasonal_baseline_enabled or self.seasonal_rate_enabled) and not self.seasonal_period_samples:
            raise ValueError("Seasonal screening requires a known period")
        for name in ("seasonal_baseline_min_points", "min_reference_points", "min_current_points",
                     "min_sustained_points", "change_min_size"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 2:
                raise ValueError(name + " must be an integer >= 2")
        for name in ("expected_interval_seconds", "gap_factor", "rate_quantile",
                     "rate_multiplier", "scale_floor", "ewma_alpha", "ewma_limit",
                     "cusum_allowance", "cusum_limit", "change_penalty", "correlation_delta",
                     "seasonal_baseline_z", "seasonal_rate_floor"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v):
                raise ValueError(name + " must be finite")
        if self.expected_interval_seconds <= 0 or self.gap_factor < 1:
            raise ValueError("Invalid cadence")
        if not 0 < self.rate_quantile < 1 or self.rate_multiplier < 1:
            raise ValueError("Invalid rate threshold")
        if self.seasonal_baseline_z <= 0 or self.seasonal_rate_floor < 0:
            raise ValueError("Invalid seasonal screening limits")
        if self.scale_floor < 0 or not 0 < self.ewma_alpha <= 1:
            raise ValueError("Invalid scale or EWMA alpha")
        if min(self.ewma_limit, self.cusum_limit, self.change_penalty) <= 0 or self.cusum_allowance < 0:
            raise ValueError("Invalid statistical limits")
        if not 0 < self.correlation_delta <= 2:
            raise ValueError("Invalid correlation delta")
        if self.change_backend not in ("none", "pelt"):
            raise ValueError("Unsupported change backend")
        if type(self.allow_interpolated) is not bool or type(self.allow_unknown_mode) is not bool:
            raise TypeError("Provenance/context switches must be boolean")
        seen = set()
        for pair in self.relationship_pairs:
            if (not isinstance(pair, tuple) or len(pair) != 2
                    or any(not isinstance(t, str) or not t for t in pair) or pair[0] == pair[1]):
                raise ValueError("relationship_pairs must contain distinct tag-name tuples")
            key = tuple(sorted(pair))
            if key in seen:
                raise ValueError("Duplicate relationship pair")
            seen.add(key)


def _key(row, config):
    mode = row.operating_mode.strip().casefold() if row.operating_mode else None
    load = row.operating_load
    width = config.baseline_load_band_width
    band = None if load is None or not isfinite(load) or width is None else int(load // width)
    return row.tag, mode, band, row.is_recorded


def _segments(rows, config, settings):
    """Quality, provenance, context, duplicates and gaps are hard boundaries."""
    by_tag = defaultdict(list)
    for row in rows:
        by_tag[row.tag].append(row)
    result = defaultdict(list)
    for tag, series in by_tag.items():
        series.sort(key=lambda r: r.timestamp)
        counts = Counter(r.timestamp for r in series)
        active = []
        active_key = None
        for row in series:
            key = _key(row, config)
            eligible = (counts[row.timestamp] == 1 and _good_numeric(row, config)
                        and (row.is_recorded or settings.allow_interpolated)
                        and (key[1] is not None or settings.allow_unknown_mode)
                        and (row.operating_load is None or isfinite(row.operating_load)))
            gap = active and not 0 < (row.timestamp - active[-1].timestamp).total_seconds() <= (
                settings.expected_interval_seconds * settings.gap_factor)
            if active and (not eligible or key != active_key or gap):
                result[active_key].append(active)
                active = []
            if eligible:
                active_key = key
                active.append(row)
        if active:
            result[active_key].append(active)
    return result


def _rates(segments):
    return [abs(_numeric(b.value) - _numeric(a.value)) /
            (b.timestamp - a.timestamp).total_seconds()
            for run in segments for a, b in zip(run, run[1:])]


def _finding(kind, key, rows, evidence, action):
    tag, mode, band, recorded = key
    return Finding(kind, "medium", (tag,), rows[0].timestamp, rows[-1].timestamp,
                   dict(evidence, operating_mode_key=mode, operating_load_band_index=band,
                        recorded_values_only=recorded,
                        interpretation="Statistical screening candidate, not a confirmed sensor fault."),
                   "moderate" if recorded and mode is not None else "low", "OPERATIONS", action)


def _runs(flags):
    active = []
    for row, flagged in flags:
        if flagged:
            active.append(row)
        elif active:
            yield active
            active = []
    if active:
        yield active


def _drift_flags(rows, center, scale, settings, expected=None):
    ewma = pos = neg = 0.0
    for row in rows:
        z = (_numeric(row.value) - (expected(row) if expected else 0) - center) / scale
        ewma = settings.ewma_alpha * z + (1 - settings.ewma_alpha) * ewma
        pos = max(0.0, pos + z - settings.cusum_allowance)
        neg = min(0.0, neg + z + settings.cusum_allowance)
        yield row, (abs(ewma) >= settings.ewma_limit or
                    max(pos, -neg) >= settings.cusum_limit)


def _pelt(rows, center, scale, settings, expected=None):
    try:
        import ruptures
    except ImportError as exc:
        raise ImportError("Install historecon[statistics] to use PELT") from exc
    if len(rows) < 2 * settings.change_min_size:
        return []
    import numpy as np
    signal = np.asarray([[(_numeric(r.value) - (expected(r) if expected else 0) - center) / scale] for r in rows], dtype=float)
    return ruptures.Pelt(model="l2", min_size=settings.change_min_size, jump=1).fit(
        signal).predict(pen=settings.change_penalty)[:-1]


def _seasonal_reference(ref, runs, settings):
    """Fit phase medians on historical samples only; abstain on off-grid inputs."""
    period = settings.seasonal_period_samples
    anchor = ref[0][0].timestamp
    cadence = settings.expected_interval_seconds
    def phase(row):
        position = (row.timestamp-anchor).total_seconds()/cadence
        if abs(position-round(position)) > 1e-6:
            return None
        return round(position) % period
    bins = defaultdict(list)
    for run in ref:
        for row in run:
            p = phase(row)
            if p is None:
                return None
            bins[p].append(_numeric(row.value))
    if len(bins) != period or min(map(len, bins.values())) < 3:
        return None
    if any(phase(row) is None for run in runs for row in run):
        return None
    centers = {p: median(v) for p, v in bins.items()}
    return lambda row: centers[phase(row)]


def _aligned(segments, tag):
    return {r.timestamp: (r, key[1:]) for key, runs in segments.items()
            if key[0] == tag for run in runs for r in run}


def _pair_groups(segments, pair):
    left, right = (_aligned(segments, tag) for tag in pair)
    result = defaultdict(list)
    for stamp in sorted(left.keys() & right.keys()):
        a, ka = left[stamp]
        b, kb = right[stamp]
        # Require matching mode, load band and sampling provenance for both tags.
        if ka == kb:
            result[ka].append((a, b))
    return result


def _corr(pairs):
    try:
        x = [_numeric(a.value) for a, _ in pairs]
        y = [_numeric(b.value) for _, b in pairs]
        mx, my = mean(x), mean(y)
        sx, sy = stdev(x), stdev(y)
        if sx == 0 or sy == 0:
            return None
        result = max(-1.0, min(1.0, sum(((a-mx)/sx)*((b-my)/sy) for a,b in zip(x,y))/(len(x)-1)))
        return result if isfinite(result) else None
    except (ValueError, ArithmeticError):
        return None


def analyze_adaptive(current, historical, config, settings):
    if not isinstance(settings, AdaptiveConfig):
        raise TypeError("adaptive must be AdaptiveConfig")
    if settings.change_backend == "pelt":
        try:
            import ruptures
        except ImportError as exc:
            raise ImportError("Install historecon[statistics] to use PELT") from exc
    # Reject look-ahead globally, including history belonging to other tags.
    cutoff = min((r.timestamp for r in current), default=None)
    if cutoff is not None and any(r.timestamp >= cutoff for r in historical):
        raise ValueError("Adaptive reference must strictly precede current window")
    refs = _segments(historical, config, settings)
    segments = _segments(current, config, settings)
    findings, eligibility = [], []
    for key, runs in sorted(segments.items(), key=lambda item: repr(item[0])):
        ref = refs.get(key, [])
        values = [_numeric(r.value) for run in ref for r in run]
        current_count = sum(map(len, runs))
        entry = {"tag": key[0], "operating_mode": key[1], "load_band": key[2],
                 "recorded": key[3], "reference_count": len(values),
                 "current_count": current_count, "status": "INSUFFICIENT_EVIDENCE"}
        eligibility.append(entry)
        if len(values) < settings.min_reference_points or current_count < settings.min_current_points:
            continue
        center = median(values)
        scale, method = _scale(values, center)
        scale = max(scale, settings.scale_floor)
        rates = _rates(ref)
        rate_limit = (_quantile(rates, settings.rate_quantile) * settings.rate_multiplier
                      if len(rates) >= settings.min_reference_points - 1 else None)
        entry.update(status="SCREENED", reference_median=center, robust_scale=scale,
                     scale_method=method, rate_limit=rate_limit,
                     drift_eligible=scale > 0, rate_eligible=rate_limit is not None and rate_limit > 0,
                     pelt_eligible=scale > 0 and settings.change_backend == "pelt" and any(len(run) >= 2 * settings.change_min_size for run in runs))
        base = {"reference_point_count": len(values), "reference_median": center,
                "reference_robust_scale": scale, "scale_floor": settings.scale_floor}
        expected = None
        if settings.seasonal_period_samples:
            expected = _seasonal_reference(ref, runs, settings)
            entry["seasonal_period_samples"] = settings.seasonal_period_samples
            entry["seasonal_status"] = "SCREENED" if expected else "INSUFFICIENT_PHASE_EVIDENCE"
            if expected:
                residuals = [_numeric(r.value)-expected(r) for run in ref for r in run]
                center = median(residuals)
                scale, method = _scale(residuals, center)
                scale = max(scale, settings.scale_floor)
                base.update(seasonal_period_samples=settings.seasonal_period_samples,
                            residual_center=center, residual_scale=scale)
            else:
                scale = 0
            entry.update(drift_eligible=scale > 0, pelt_eligible=scale > 0 and
                         settings.change_backend == "pelt" and
                         any(len(run) >= 2*settings.change_min_size for run in runs))
        if settings.seasonal_rate_enabled:
            # Calibrate residual rates only on historical adjacent grid samples.
            rates = []
            if expected:
                for run in ref:
                    for a, b in zip(run, run[1:]):
                        dt = (b.timestamp-a.timestamp).total_seconds()
                        if abs(dt-settings.expected_interval_seconds) <= 1e-6:
                            rates.append(abs((_numeric(b.value)-expected(b))-(_numeric(a.value)-expected(a)))/dt)
            rate_limit = (max(settings.seasonal_rate_floor,
                              _quantile(rates, settings.rate_quantile)*settings.rate_multiplier)
                          if len(rates) >= settings.min_reference_points-1 else None)
            entry.update(rate_limit=rate_limit, rate_eligible=rate_limit is not None and rate_limit > 0,
                         rate_basis="seasonal_residual", seasonal_rate_reference_pairs=len(rates))
        entry["seasonal_baseline_eligible"] = bool(settings.seasonal_baseline_enabled and expected and scale > 0)
        for run in runs:
            if entry["seasonal_baseline_eligible"]:
                flags = ((row, abs(_numeric(row.value)-expected(row)-center) >=
                          settings.seasonal_baseline_z*scale) for row in run)
                for active in _runs(flags):
                    if len(active) >= settings.seasonal_baseline_min_points:
                        findings.append(_finding("SEASONAL_BASELINE_DEVIATION", key, active,
                            dict(base, method="PHASE_MEDIAN_RESIDUAL", sample_count=len(active),
                                 z_threshold=settings.seasonal_baseline_z,
                                 maximum_absolute_residual=max(abs(_numeric(r.value)-expected(r)-center) for r in active)),
                            "Check the departure from the expected cycle against actual equipment state and independent measurements."))
            if rate_limit is not None and rate_limit > 0:
                for a, b in zip(run, run[1:]):
                    dt = (b.timestamp-a.timestamp).total_seconds()
                    if settings.seasonal_rate_enabled and abs(dt-settings.expected_interval_seconds) > 1e-6:
                        continue
                    delta = _numeric(b.value)-_numeric(a.value)
                    if settings.seasonal_rate_enabled:
                        delta -= expected(b)-expected(a)
                    rate = abs(delta)/dt
                    if rate > rate_limit:
                        findings.append(_finding("ADAPTIVE_RATE_CHANGE", key, [a, b],
                            dict(base, rate=rate, historical_rate_limit=rate_limit,
                                 rate_quantile=settings.rate_quantile,
                                 rate_basis="seasonal_residual" if settings.seasonal_rate_enabled else "raw"),
                            "Check process transitions, sampling and signal scaling against historical behaviour."))
            if scale <= 0:
                continue
            for active in _runs(_drift_flags(run, center, scale, settings, expected)):
                if len(active) >= settings.min_sustained_points:
                    findings.append(_finding("SUSTAINED_SIGNAL_DEVIATION", key, active,
                        dict(base, method="EWMA_OR_CUSUM", sample_count=len(active),
                             ewma_alpha=settings.ewma_alpha, ewma_limit=settings.ewma_limit,
                             cusum_limit=settings.cusum_limit, cusum_allowance=settings.cusum_allowance),
                        "Check operating changes, calibration and independent measurements; sustained deviation is not proof of drift."))
            if settings.change_backend == "pelt":
                for index in _pelt(run, center, scale, settings, expected):
                    findings.append(_finding("SIGNAL_CHANGE_POINT", key, run[index-1:index+1],
                        dict(base, method="PELT_L2", penalty=settings.change_penalty,
                             min_segment_size=settings.change_min_size),
                        "Investigate process transitions or changes in signal acquisition around this sampled boundary."))
    covered = {entry["tag"] for entry in eligibility}
    for tag in sorted({r.tag for r in current} - covered):
        eligibility.append({"tag": tag, "status": "INSUFFICIENT_EVIDENCE",
                            "reason": "No eligible numeric samples with permitted provenance and context"})
    pair_summary = []
    for pair in settings.relationship_pairs:
        earlier = _pair_groups(refs, pair)
        now = _pair_groups(segments, pair)
        if not now:
            pair_summary.append({"tags": list(pair), "status": "INSUFFICIENT_EVIDENCE"})
        for context, pairs in now.items():
            ref_pairs = earlier.get(context, [])
            entry = {"tags": list(pair), "context": list(context), "reference_pairs": len(ref_pairs),
                     "current_pairs": len(pairs), "status": "INSUFFICIENT_EVIDENCE"}
            pair_summary.append(entry)
            if len(ref_pairs) < settings.min_reference_points or len(pairs) < settings.min_current_points:
                continue
            before, after = _corr(ref_pairs), _corr(pairs)
            if before is None or after is None:
                continue
            delta = abs(after - before)
            entry.update(status="SCREENED", reference_correlation=before, current_correlation=after)
            if delta >= settings.correlation_delta:
                findings.append(Finding("SENSOR_RELATIONSHIP_CHANGE", "medium", tuple(sorted(pair)),
                    pairs[0][0].timestamp, pairs[-1][0].timestamp,
                    dict(entry, correlation_delta=delta, operating_mode_key=context[0],
                         operating_load_band_index=context[1], recorded_values_only=context[2],
                         interpretation="Matched-time Pearson correlation change; association is not causation."),
                    "low", "OPERATIONS", "Verify the supplied sensor relationship, operating conditions and sampling before investigating equipment."))
    return findings, {"tags": eligibility, "relationships": pair_summary}
