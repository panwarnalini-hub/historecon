"""Opt-in joint sensor behaviour screening with chronological calibration."""
from dataclasses import dataclass
from math import isfinite
from typing import Optional

from .adaptive import AdaptiveConfig, _segments
from .contextual import _matrix, _find
from .baseline import _quantile


@dataclass(frozen=True)
class MultivariateConfig:
    sampling: AdaptiveConfig = AdaptiveConfig()
    groups: tuple = ()
    methods: tuple = ("pca", "isolation_forest")
    min_train: int = 60
    min_calibration: int = 40
    calibration_fraction: float = 0.3
    score_quantile: float = 0.975
    pca_variance: float = 0.9
    min_consecutive: int = 3
    max_features: int = 32
    trees: int = 100
    random_state: int = 42
    forest_features: str = "raw"
    range_mode: str = "observed"
    range_quantile: float = 0.99
    dynamic_lags: int = 0
    reference_shift_scale_limit: Optional[float] = None

    def __post_init__(self):
        if not isinstance(self.sampling, AdaptiveConfig):
            raise TypeError("sampling must be AdaptiveConfig")
        for name in ("min_train", "min_calibration", "min_consecutive", "max_features", "trees"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 2:
                raise ValueError(name + " must be an integer >= 2")
        for name in ("calibration_fraction", "score_quantile", "pca_variance"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v):
                raise ValueError(name + " must be finite")
        if not 0 < self.calibration_fraction < 1 or not 0.5 < self.score_quantile < 1:
            raise ValueError("Invalid calibration settings")
        if not 0 < self.pca_variance < 1:
            raise ValueError("pca_variance must be in (0, 1)")
        if type(self.random_state) is not int or not 0 <= self.random_state < 2**32:
            raise ValueError("Invalid random state")
        if (not isinstance(self.methods, tuple) or not self.methods
                or any(m not in ("pca", "isolation_forest", "dynamic_pca") for m in self.methods)
                or len(set(self.methods)) != len(self.methods)):
            raise ValueError("Select unique supported methods")
        if self.range_mode not in ("observed", "calibrated"):
            raise ValueError("Unsupported range mode")
        if isinstance(self.range_quantile, bool) or not isinstance(self.range_quantile, (float,int)) or not 0.5 < self.range_quantile < 1:
            raise ValueError("Invalid range quantile")
        if type(self.dynamic_lags) is not int or not 0 <= self.dynamic_lags <= 8:
            raise ValueError("dynamic_lags must be an integer from 0 to 8")
        if self.forest_features not in ("raw", "principal_coordinates"):
            raise ValueError("Unsupported forest feature representation")
        if "dynamic_pca" in self.methods and not self.dynamic_lags:
            raise ValueError("Dynamic PCA requires at least one lag")
        limit = self.reference_shift_scale_limit
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, (float, int))
                                  or not isfinite(limit) or limit <= 0):
            raise ValueError("Reference shift limit must be positive and finite")
        if not isinstance(self.groups, tuple):
            raise TypeError("groups must be a tuple")
        seen = set()
        for group in self.groups:
            if (not isinstance(group, tuple) or not 2 <= len(group) <= self.max_features
                    or any(not isinstance(t, str) or not t.strip() for t in group)
                    or len(set(group)) != len(group)):
                raise ValueError("Each group requires distinct sensor tags")
            key = tuple(sorted(group))
            if key in seen:
                raise ValueError("Duplicate sensor group")
            seen.add(key)


def _incidents(samples, scores, limit, settings):
    active = []
    previous = None
    for i, ((stamp, _), score) in enumerate(zip(samples, scores)):
        if previous is not None and (stamp-previous).total_seconds() > (
                settings.sampling.expected_interval_seconds * settings.sampling.gap_factor):
            if len(active) >= settings.min_consecutive:
                yield active
            active = []
        previous = stamp
        if score > limit:
            active.append(i)
        else:
            if len(active) >= settings.min_consecutive:
                yield active
            active = []
    if len(active) >= settings.min_consecutive:
        yield active


def analyze_multivariate(current, historical, config, settings):
    if not isinstance(settings, MultivariateConfig):
        raise TypeError("multivariate must be MultivariateConfig")
    cutoff = min((r.timestamp for r in current), default=None)
    if cutoff is not None and any(r.timestamp >= cutoff for r in historical):
        raise ValueError("Multivariate reference must strictly precede current window")
    if not settings.groups:
        return [], {"groups": []}
    try:
        import numpy as np
        from sklearn.preprocessing import StandardScaler
        from sklearn.decomposition import PCA
        from sklearn.ensemble import IsolationForest
    except ImportError as exc:
        raise ImportError("Install historecon[ml] for multivariate diagnostics") from exc
    refs = _segments(historical, config, settings.sampling)
    now = _segments(current, config, settings.sampling)
    findings, summary = [], []
    for group in settings.groups:
        tags = tuple(sorted(group))
        earlier, later = _matrix(refs, tags), _matrix(now, tags)
        if not later:
            summary.append({"tags": list(tags), "status": "INSUFFICIENT_ALIGNED_EVIDENCE"})
        for context, samples in later.items():
            reference = earlier.get(context, [])
            ncal = max(settings.min_calibration, int(len(reference)*settings.calibration_fraction))
            ntrain = len(reference)-ncal
            entry = {"tags": list(tags), "context": list(context), "status": "INSUFFICIENT_EVIDENCE",
                     "train_count": max(0, ntrain), "calibration_count": min(ncal, len(reference)),
                     "current_count": len(samples), "methods": {}}
            summary.append(entry)
            if ntrain < max(settings.min_train, 3*len(tags)) or len(samples) < settings.min_consecutive:
                continue
            ref = np.asarray([v for _, v in reference], dtype=float)
            cur = np.asarray([v for _, v in samples], dtype=float)
            train = ref[:ntrain]
            if np.any(np.ptp(train, axis=0) == 0):
                entry["status"] = "CONSTANT_TRAINING_FEATURE"
                continue
            scaler = StandardScaler().fit(train)
            x, cal, z = scaler.transform(train), scaler.transform(ref[ntrain:]), scaler.transform(cur)
            if not all(np.isfinite(a).all() for a in (x, cal, z)):
                entry["status"] = "NONFINITE_STANDARDIZED_VALUES"
                continue
            entry["status"] = "SCREENED"
            if settings.reference_shift_scale_limit is not None:
                # Use historic fit/calibration only, never current or held-out labels.
                displacement = np.median(cal, axis=0) - np.median(x, axis=0)
                limit = settings.reference_shift_scale_limit
                if np.isfinite(displacement).all():
                    by_tag = dict(zip(tags, map(float, displacement)))
                    shifted = [tag for tag in tags if abs(by_tag[tag]) > limit]
                    entry["reference_shift"] = {
                        "status": "REVIEW_REFERENCE_DRIFT" if shifted else "NO_SHIFT_OVER_LIMIT",
                        "median_change_in_training_sd": by_tag,
                        "shifted_tags": shifted,
                        "limit": limit,
                    }
                else:
                    entry["reference_shift"] = {"status": "INSUFFICIENT_FINITE_SHIFT_EVIDENCE"}

            # Tree scores saturate outside observed split ranges. Report marginal
            # reference-range excursions separately; do not mislabel them as
            # Isolation Forest scores or change the calibrated threshold.
            low, high = ref.min(axis=0), ref.max(axis=0)
            if settings.range_mode == "calibrated":
                # Training extrema, scaled excess beyond the box, calibrated
                # jointly over all channels on held-out normal observations.
                lo, hi = train.min(axis=0), train.max(axis=0)
                def excess(a):
                    return np.maximum(np.maximum(lo-a,a-hi),0)/scaler.scale_
                calibration_excess = excess(ref[ntrain:]).max(axis=1)
                range_limit = _quantile(calibration_excess.tolist(),settings.range_quantile)
                cur_excess = excess(cur)
                range_flags = (cur_excess.max(axis=1)>range_limit).astype(float)
                outside = cur_excess>range_limit
                low, high = lo-range_limit*scaler.scale_, hi+range_limit*scaler.scale_
                entry["range_calibration"] = {"mode":"calibrated","score_limit":range_limit,
                    "quantile":settings.range_quantile,
                    "calibration_exceedance_fraction":float(np.mean(calibration_excess>range_limit))}
            else:
                outside = (cur < low) | (cur > high)
                range_flags = outside.any(axis=1).astype(float)
                entry["range_calibration"] = {"mode":"observed"}
            entry["reference_range_exceedance_count"] = int(range_flags.sum())
            for indices in _incidents(samples, range_flags, 0.5, settings):
                affected = [tag for j, tag in enumerate(tags) if outside[indices, j].any()]
                findings.append(_find("MULTIVARIATE_REFERENCE_RANGE_EXCURSION", tags,
                    samples[indices[0]][0], samples[indices[-1]][0], context,
                    {"sample_count": len(indices), "outside_reference_tags": affected,
                     "reference_ranges": {tag: [float(low[j]), float(high[j])]
                                          for j, tag in enumerate(tags)},
                     "reference_count": len(reference), "range_calibration":entry["range_calibration"]},
                    "Check whether these measurements represent a new operating regime or a measurement issue; historical ranges are not engineering limits."))
            methods = []
            if "pca" in settings.methods:
                # Keep at least one residual dimension, even for weakly correlated features.
                full = PCA(svd_solver="full").fit(x)
                cumulative = np.cumsum(full.explained_variance_ratio_)
                n = min(len(tags)-1, int(np.searchsorted(cumulative, settings.pca_variance))+1)
                pca = PCA(n_components=n, svd_solver="full").fit(x)
                def residual(a):
                    return (a-pca.inverse_transform(pca.transform(a)))**2
                c_err, z_err = residual(cal), residual(z)
                methods.append(("PCA_RECONSTRUCTION_ANOMALY", "pca",
                                c_err.sum(axis=1), z_err.sum(axis=1), z_err,
                                {"components": n, "explained_variance_ratio": float(sum(pca.explained_variance_ratio_))}))
            if "isolation_forest" in settings.methods:
                fx, fc, fz = x, cal, z
                if settings.forest_features == "principal_coordinates":
                    # Rotate to training-only principal coordinates. Unlike raw
                    # axes, a broken correlated relationship is directly visible.
                    rotation = PCA(svd_solver="full").fit(x)
                    fx, fc, fz = (rotation.transform(a) for a in (x, cal, z))
                forest = IsolationForest(n_estimators=settings.trees, contamination="auto",
                                         random_state=settings.random_state, n_jobs=1).fit(fx)
                methods.append(("ISOLATION_FOREST_ANOMALY", "isolation_forest",
                                -forest.score_samples(fc), -forest.score_samples(fz), None,
                                {"trees": settings.trees, "random_state": settings.random_state,
                                 "feature_representation": settings.forest_features}))
            if "dynamic_pca" in settings.methods:
                # Each lag vector uses only the present and preceding samples.
                # Never bridge gaps, or cross fit/calibration/current boundaries.
                lag = settings.dynamic_lags
                cadence = settings.sampling.expected_interval_seconds
                def lagged(rows, values):
                    indices = [i for i in range(lag,len(rows))
                        if all(abs((rows[j][0]-rows[j-1][0]).total_seconds()-cadence)<1e-6
                               for j in range(i-lag+1,i+1))]
                    return indices, np.asarray([values[i-lag:i+1].ravel() for i in indices])
                _, dx = lagged(reference[:ntrain],x)
                _, dc = lagged(reference[ntrain:],cal)
                di, dz = lagged(samples,z)
                dynamic = {"status":"INSUFFICIENT_LAGGED_EVIDENCE","lags":lag,
                           "train_windows":len(dx),"calibration_windows":len(dc),"current_windows":len(dz)}
                entry["methods"]["dynamic_pca"] = dynamic
                if len(dx)>=max(settings.min_train,3*len(tags)*(lag+1)) and len(dc)>=settings.min_calibration and len(dz):
                    rotation = PCA(svd_solver="full").fit(dx)
                    n = min(dx.shape[1]-1,int(np.searchsorted(np.cumsum(rotation.explained_variance_ratio_),settings.pca_variance))+1)
                    model = PCA(n_components=n,svd_solver="full").fit(dx)
                    def err(a):
                        return (a-model.inverse_transform(model.transform(a)))**2
                    ce, ze = err(dc), err(dz)
                    cs, zs = ce.sum(axis=1),ze.sum(axis=1)
                    limit = _quantile(cs.tolist(),settings.score_quantile)
                    dynamic.update(status="SCREENED",components=n,score_limit=limit,
                                   calibration_exceedance_fraction=float(np.mean(cs>limit)))
                    ds = [samples[i] for i in di]
                    for ids in _incidents(ds,zs,limit,settings):
                        findings.append(_find("DYNAMIC_PCA_ANOMALY",tags,ds[ids[0]][0],ds[ids[-1]][0],context,
                            {"lags":lag,"components":n,"score_limit":limit,"maximum_score":float(max(zs[i] for i in ids)),
                             "sample_count":len(ids),"mean_squared_standardized_residual_by_tag":dict(zip(tags, map(float,ze[ids].reshape(len(ids),lag+1,len(tags)).sum(axis=1).mean(axis=0))))},
                            "Investigate unusual temporal relationships; lagged reconstruction is not root-cause evidence."))
            for kind, method, cal_scores, scores, contributions, details in methods:
                if not np.isfinite(cal_scores).all() or not np.isfinite(scores).all():
                    entry["methods"][method] = {"status": "NONFINITE_SCORES"}
                    continue
                limit = _quantile(cal_scores.tolist(), settings.score_quantile)
                entry["methods"][method] = dict(details, status="SCREENED",
                    score_limit=limit, score_quantile=settings.score_quantile,
                    calibration_exceedance_fraction=float(np.mean(cal_scores > limit)),
                    current_exceedance_count=int(np.sum(scores > limit)))
                for indices in _incidents(samples, scores, limit, settings):
                    evidence = dict(details, score_limit=limit, score_quantile=settings.score_quantile,
                                    maximum_score=float(max(scores[i] for i in indices)),
                                    sample_count=len(indices), train_count=ntrain, calibration_count=ncal)
                    if contributions is not None:
                        mean = contributions[indices].mean(axis=0)
                        evidence["mean_squared_standardized_residual_by_tag"] = {
                            tag: float(v) for tag, v in zip(tags, mean)}
                    findings.append(_find(kind, tags, samples[indices[0]][0], samples[indices[-1]][0],
                        context, evidence,
                        "Investigate joint sensor behaviour, operating context and measurement integrity; anomaly scores do not identify a physical root cause."))
    return findings, {"groups": summary}
