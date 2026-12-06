# Synthetic algorithm benchmarking

The development checkout includes a reproducible offline benchmark harness:

```bash
python -m historecon.benchmark --output benchmark-core.json
pip install -e ".[statistics,ml,patterns]"
python -m historecon.benchmark --full --seed 42 --repeats 2 --output benchmark-results.json
```

The full benchmark executes the public DiagnosticEngine API, not a substitute implementation. Eight scenarios use two synthetic sensors, 360 historical and 120 current hourly samples per tag: healthy, frozen, gradual drift, step, relationship break, waveform change, shared bad quality and joint range excursion. Injection starts at current sample 48 and ends at sample 95; step/rate boundary labels include recovery at 96. Reference and monitoring samples are generated separately using a fixed seeded random generator. Detectors receive no truth labels. Each method is evaluated on explicit target/group scope and selected injected cases plus the healthy control; other injected cases are not automatically negatives because multiple legitimate diagnostic interpretations may coexist.

## Metrics

- Sample-level precision, recall, F1, false-positive rate and confusion counts. Findings are expanded to the sampled timestamps covered by their reported intervals and deduplicated within method and scope.
- Undefined ratios are JSON null, not zero or one. Aggregate metrics are micro-averaged over labelled scenarios only.
- First overlap offset measures retrospective localization relative to injected onset. It is NOT online detection latency: PELT, overlapping pattern windows and batch processing may use future samples. No event-level precision is claimed.
- End-to-end wall time includes all enabled algorithms, reference fitting and any first-run JIT overhead. Individual repeat times are retained. This does not isolate per-method compute cost.
- Peak traced Python allocation is measured in a separate execution using tracemalloc, not full native memory or process RSS. It may omit substantial NumPy/Numba allocations.
- Environment, seed and installed package versions are included.

The CI benchmark workflow runs the full suite and publishes measured metrics to its job summary and JSON artifact. No synthetic accuracy thresholds gate this workflow; its success only confirms execution. Do not treat green CI as high detection accuracy. Review missed detections and false alarms rather than tuning thresholds to this single seed. The synthetic data, labels, durations and parameters are illustrative, not industry-calibrated. Real historian data, independent fault labels, multiple seeds and operational regimes, event-based/online evaluation and production-scale profiling remain necessary.

No proprietary datasets, identifiers, or employer-owned code are used.
