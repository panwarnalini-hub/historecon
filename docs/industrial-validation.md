# Industrial-style scenario validation and incident consolidation

This increment adds synthetic stress tests and an optional investigation-envelope layer. It is not validation on live plant data.

```python
from historecon import DiagnosticEngine, ConsolidationConfig

report = DiagnosticEngine().analyze(
    current_observations,
    baseline_data=historical_observations,
    contextual=contextual_config,
    multivariate=multivariate_config,
    consolidation=ConsolidationConfig(
        expected_interval_seconds=3600,
        max_unflagged_samples=1,
        max_incident_samples=120,
    ),
)
print(report.summary["consolidated_incidents"])
```

The original findings remain unchanged. Envelopes group only selected interval findings of the same diagnostic type, exact tag scope, target, operating mode, load band and recorded/interpolated provenance. Every affected tag must have unique good numeric samples on the configured cadence in a single matching context run. Missing samples, bad quality, duplicate timestamps, irregular cadence and context or provenance changes prevent bridging. Unknown context and oversized findings are skipped and remain visible in the raw report. Boundary and quality events retain their own existing semantics.

A one-sample unflagged gap can be grouped for investigation, but is explicitly listed and never included in supported intervals. A grouped incident does not prove continuous failure, or imply the gap is healthy. The work budget counts indexed observations and scanned findings; it is not a wall-time or memory guarantee. The envelope span is bounded. IDs derive from supporting finding IDs, not a persistent lifecycle identity. No automatic alert integration or cross-method/cross-scope merging occurs.

## Industrial-style benchmark

```bash
pip install -e ".[statistics,ml,patterns]"
python -m historecon.industrial_benchmark --full --output industrial-results.json
```

Eight synthetic cases: variable load, normal startup/shutdown, irregular sampling, interpolated flatlines, intermittent residual excursions, multiple faults with distinct scopes, changing cycle length and a 128-tag scaling smoke test. Each case uses independent seeded noise, 480 historical and 144 current hourly slots per tag before sampling omissions. Context is explicitly supplied, and the suite does not assume a known seasonal period. The large-population case exercises univariate screening, not all-pairs or full multivariate model scaling.

Only labelled method/scope combinations have sample/event metrics; other findings and eligibility are descriptive. Consolidation reports raw and envelope counts and verifies supported sample coverage, not inflated event F1 from filling gaps. Raw findings skipped by consolidation remain in the comparison. Irregular sampling and changing cycles have no physical-fault labels. The interpolation case is a synthetic acquisition artefact, not a faithful AVEVA PI compression simulator. Runtime includes cold backend overhead.

CI publishes measured JSON and a workflow summary. No synthetic accuracy gate or automatic default promotion is performed. Actual plant validation, real compression/exception semantics, multiple independent assets and production-scale memory/throughput tests remain outstanding.
