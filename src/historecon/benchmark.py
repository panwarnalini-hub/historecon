"""Reproducible offline synthetic benchmarks; no production accuracy claims."""
import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from importlib.metadata import version, PackageNotFoundError
import json
import math
import platform
import random
from pathlib import Path
from statistics import median
from time import perf_counter
import tracemalloc

from .engine import DiagnosticEngine
from .config import DiagnosticConfig
from .adaptive import AdaptiveConfig
from .contextual import ContextualConfig
from .multivariate import MultivariateConfig
from .patterns import PatternConfig
from .sensor_health import SensorHealthConfig
from .assessment import AssessmentConfig
from .event_metrics import score_events

START = datetime(2025, 1, 1, tzinfo=timezone.utc)
CADENCE = 3600
REFERENCE_POINTS = 360
CURRENT_POINTS = 120
ONSET = 48
END = 95


@dataclass(frozen=True)
class Scenario:
    name: str
    reference: list
    current: list
    truth: dict  # detector name -> positive sample indices at the scenario's scope
    scope: tuple


def _row(tag, i, value, status="Good"):
    return dict(tag=tag, timestamp=START+timedelta(hours=i), value=value,
                status=status, is_recorded=True, operating_mode="RUNNING",
                operating_load=50.0, sampling_interval_seconds=CADENCE)


def scenarios(seed=42):
    """Fixed injection boundaries, independent random reference/current samples."""
    rng = random.Random(seed)
    def normal(n):
        x = [math.sin(i*math.pi/6)+rng.gauss(0, .03) for i in range(n)]
        return x, [2*v+rng.gauss(0, .025) for v in x]
    ref_x, ref_y = normal(REFERENCE_POINTS)
    ref = [_row(tag, i, v) for tag, values in (("A", ref_x), ("B", ref_y))
           for i, v in enumerate(values)]
    names = ("healthy", "frozen", "drift", "step", "relationship_break",
             "waveform_change", "quality_failure", "joint_excursion")
    for name in names:
        x, y = normal(CURRENT_POINTS)
        status = ["Good"]*CURRENT_POINTS
        positive = set(range(ONSET, END+1))
        truth = {}
        if name == "frozen":
            y[ONSET:END+1] = [y[ONSET]]*len(positive)
            truth = {"adaptive_flatline": positive, "contextual_regression": positive,
                     "suspected_frozen": positive}
        elif name == "drift":
            for i in positive:
                y[i] += .06*(i-ONSET+1)
            truth = {"sustained_deviation": positive, "contextual_regression": positive}
        elif name == "step":
            for i in positive:
                y[i] += 3
            truth = {"historical_baseline": positive, "sustained_deviation": positive,
                     "contextual_regression": positive,
                     "change_point": {ONSET, END+1},
                     "adaptive_rate": {ONSET, END+1}}
        elif name == "relationship_break":
            for i in positive:
                y[i] = -2*x[i]
            truth = {"pca": positive, "isolation_forest": positive,
                     "contextual_regression": positive, "multivariate_assessment": positive}
        elif name == "waveform_change":
            for i in positive:
                y[i] = 1.8*(-1)**i
            truth = {"temporal_pattern": positive}
        elif name == "quality_failure":
            for i in positive:
                x[i] = y[i] = None
                status[i] = "Bad Input"
            truth = {"quality": positive, "shared_quality_assessment": positive}
        elif name == "joint_excursion":
            for i in positive:
                x[i] += 10
                y[i] += 20
            truth = {"reference_range": positive, "isolation_forest": positive}
        current = [_row(tag, REFERENCE_POINTS+i, v, status[i])
                   for tag, values in (("A", x), ("B", y)) for i,v in enumerate(values)]
        yield Scenario(name, ref, current, truth, ("A", "B"))


# Scope is explicit: single-tag target B or exact group A/B.
METHODS = {
    "historical_baseline": ("HISTORICAL_BASELINE_DEVIATION", ("B",)),
    "adaptive_rate": ("ADAPTIVE_RATE_CHANGE", ("B",)),
    "sustained_deviation": ("SUSTAINED_SIGNAL_DEVIATION", ("B",)),
    "change_point": ("SIGNAL_CHANGE_POINT", ("B",)),
    "adaptive_flatline": ("ADAPTIVE_FLATLINE_CANDIDATE", ("B",)),
    "contextual_regression": ("CONTEXTUAL_SENSOR_DEVIATION", ("A", "B")),
    "pca": ("PCA_RECONSTRUCTION_ANOMALY", ("A", "B")),
    "isolation_forest": ("ISOLATION_FOREST_ANOMALY", ("A", "B")),
    "reference_range": ("MULTIVARIATE_REFERENCE_RANGE_EXCURSION", ("A", "B")),
    "temporal_pattern": ("TEMPORAL_PATTERN_ANOMALY", ("B",)),
    "quality": ("SIMULTANEOUS_PERSISTENT_QUALITY_FAILURE", ("A", "B")),
}
ASSESSMENTS = {
    "suspected_frozen": ("SUSPECTED_FROZEN_SENSOR", ("B",)),
    "multivariate_assessment": ("CORROBORATED_MULTIVARIATE_ANOMALY", ("A", "B")),
    "shared_quality_assessment": ("SHARED_DATA_QUALITY_INVESTIGATION", ("A", "B")),
}


def score_samples(actual, predicted, n):
    """Sample-level overlap; undefined ratios are None rather than invented zeros."""
    universe = set(range(n))
    if not actual <= universe or not predicted <= universe:
        raise ValueError("Labels must fall within the scoring universe")
    tp, fp, fn = len(actual & predicted), len(predicted-actual), len(actual-predicted)
    tn = n-tp-fp-fn
    def ratio(a, b):
        return a/b if b else None
    return dict(tp=tp, fp=fp, fn=fn, tn=tn, precision=ratio(tp, tp+fp),
                recall=ratio(tp, tp+fn), f1=ratio(2*tp, 2*tp+fp+fn),
                false_positive_rate=ratio(fp, fp+tn))


def _indices(first, last):
    origin = START+timedelta(hours=REFERENCE_POINTS)
    lo = max(0, math.ceil((first-origin).total_seconds()/CADENCE))
    hi = min(CURRENT_POINTS-1, math.floor((last-origin).total_seconds()/CADENCE))
    return set(range(lo, hi+1))


def predictions(report, method, profile="baseline", boundary=False):
    result = set()
    if method in METHODS:
        kind, scope = METHODS[method]
        if method == "historical_baseline" and profile == "hybrid":
            kind = "SEASONAL_BASELINE_DEVIATION"
        for f in report.findings:
            if f.diagnostic_type != kind or tuple(sorted(f.affected_tags)) != scope:
                continue
            if method == "contextual_regression" and f.evidence.get("target") != "B":
                continue
            result |= _indices(f.last_observed if boundary else f.first_observed, f.last_observed)
    else:
        kind, scope = ASSESSMENTS[method]
        for a in report.summary["sensor_health_assessments"]["assessments"]:
            if a["classification"] == kind and tuple(sorted(a["affected_tags"])) == scope:
                if a["status"] != "EVIDENCE_CONFLICT":
                    result |= _indices(datetime.fromisoformat(a["first_observed"]),
                                       datetime.fromisoformat(a["last_observed"]))
    return result


def _engine_options(full, profile="baseline"):
    if profile not in ("baseline", "calibrated", "hybrid"):
        raise ValueError("Unknown benchmark profile")
    tuned = profile != "baseline"
    hybrid = profile == "hybrid"
    sampling = AdaptiveConfig(change_backend="pelt" if full else "none",
                              seasonal_period_samples=12 if tuned else 0,
                              scale_floor=0.05 if tuned else 0.0,
                              change_penalty=30.0 if tuned else 10.0,
                              seasonal_baseline_enabled=hybrid,
                              seasonal_rate_enabled=hybrid,
                              seasonal_rate_floor=0.1/CADENCE if hybrid else 0.0)
    options = dict(sensor_health=SensorHealthConfig(), adaptive=sampling,
                   contextual=ContextualConfig(sampling=sampling,
                       relationships=(("B", ("A",)),) if full else (),
                       flatline_range_fraction=0.25 if tuned else 1.0,
                       flatline_min_windows=3 if tuned else 1,
                       flatline_sliding_reference=tuned),
                   assessment=AssessmentConfig())
    if full:
        options.update(multivariate=MultivariateConfig(sampling=sampling, groups=(("A", "B"),),
                       forest_features="principal_coordinates" if profile == "calibrated" else "raw"),
                       patterns=PatternConfig(sampling=sampling, tags=("B",),
                       distance_multiplier=1.5 if tuned else 1.0,
                       min_consecutive=3 if tuned else 2,
                       report_window_centers=tuned))
    return options


def run_benchmark(seed=42, repeats=1, full=False, profile="baseline"):
    if type(repeats) is not int or repeats < 1:
        raise ValueError("repeats must be positive")
    if tracemalloc.is_tracing():
        raise RuntimeError("Run benchmark without an existing tracemalloc session")
    options = _engine_options(full, profile)
    methods = list(METHODS)+list(ASSESSMENTS)
    if not full:
        methods = [m for m in methods if m not in {
            "change_point", "contextual_regression", "pca", "isolation_forest",
            "reference_range", "temporal_pattern", "suspected_frozen", "multivariate_assessment"}]
    results = []
    for scenario in scenarios(seed):
        durations = []
        engine = DiagnosticEngine(DiagnosticConfig())
        for _ in range(repeats):
            start = perf_counter()
            report = engine.analyze(scenario.current, baseline_data=scenario.reference, **options)
            durations.append(perf_counter()-start)
        # Separate execution to avoid tracing overhead contaminating runtime.
        tracemalloc.start()
        try:
            engine.analyze(scenario.current, baseline_data=scenario.reference, **options)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        metrics = {}
        for method in methods:
            # Other injected fault types are not assumed negatives for this method.
            # Only score explicitly labelled positive cases and healthy controls.
            if scenario.name != "healthy" and method not in scenario.truth:
                continue
            actual = scenario.truth.get(method, set())
            pred = predictions(report, method, profile)
            metric = score_samples(actual, pred, CURRENT_POINTS)
            hit = actual & pred
            metric["first_overlap_offset_seconds"] = (min(hit)-min(actual))*CADENCE if hit else None
            boundary = method in ("adaptive_rate", "change_point")
            event_pred = predictions(report, method, profile, boundary=True) if boundary else pred
            metric["event"] = score_events(actual, event_pred, boundary=boundary)
            metrics[method] = metric
        results.append(dict(scenario=scenario.name, metrics=metrics,
                            runtime_seconds=durations, median_runtime_seconds=median(durations),
                            peak_traced_python_bytes=peak, findings=len(report.findings),
                            assessments=len(report.summary["sensor_health_assessments"]["assessments"])))
    aggregate = {}
    for method in methods:
        metrics = [r["metrics"][method] for r in results if method in r["metrics"]]
        counts = {k: sum(m[k] for m in metrics) for k in ("tp", "fp", "fn", "tn")}
        tp, fp, fn, tn = (counts[k] for k in ("tp", "fp", "fn", "tn"))
        def ratio(a,b):
            return a/b if b else None
        aggregate[method] = dict(counts, precision=ratio(tp,tp+fp), recall=ratio(tp,tp+fn),
            f1=ratio(2*tp,2*tp+fp+fn), false_positive_rate=ratio(fp,fp+tn),
            evaluated_scenarios=len(metrics))
        events = {k: sum(m["event"][k] for m in metrics) for k in ("tp","fp","fn")}
        et, ep, en = (events[k] for k in ("tp","fp","fn"))
        aggregate[method]["event"] = dict(events, precision=ratio(et,et+ep), recall=ratio(et,et+en), f1=ratio(2*et,2*et+ep+en))
    packages = {}
    for name in ("historecon", "numpy", "scikit-learn", "ruptures", "stumpy", "numba"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    return {"schema_version": 1, "profile": profile, "seed": seed, "full": full, "repeats": repeats,
            "reference_points_per_tag": REFERENCE_POINTS, "current_points_per_tag": CURRENT_POINTS,
            "cadence_seconds": CADENCE, "python": platform.python_version(),
            "platform": platform.platform(), "packages": packages, "scenarios": results,
            "aggregate": aggregate,
            "limitations": ["Synthetic labels only; not production accuracy.",
                "Sample-level coverage and separately matched events; samples are not independent observations.",
                "Boundary events use the later sample of each finding with one-sample tolerance; intervals use IoU >= 0.1.",
                "Hybrid historical_baseline evaluates the separate seasonal detector, not legacy baseline findings.",
                "First overlap offset is retrospective localization, not online detection latency.",
                "Runtime is end-to-end, includes refitting and possible cold JIT, not per-algorithm timing.",
                "Tracemalloc does not measure full native allocation or process RSS.",
                "Unlabelled method/fault combinations are excluded, not counted as negatives."]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--profile", choices=("baseline", "calibrated", "hybrid"), default="baseline")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    payload = json.dumps(run_benchmark(args.seed, args.repeats, args.full, args.profile), indent=2, allow_nan=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload+"\n", encoding="utf-8")
    else:
        print(payload)


if __name__ == "__main__":
    main()
