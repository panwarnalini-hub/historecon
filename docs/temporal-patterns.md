# Temporal pattern intelligence (development)

Install a development checkout with `pip install -e ".[patterns]"`. The published 0.3.0 package does not include this feature.

```python
from historecon import DiagnosticEngine, AdaptiveConfig, PatternConfig

report = DiagnosticEngine().analyze(
    current_observations,
    baseline_data=historical_observations,
    patterns=PatternConfig(
        tags=("SYNTHETIC_PUMP_VIBRATION",),
        sampling=AdaptiveConfig(expected_interval_seconds=3600),
        window_samples=12,
    ),
)
print(report.summary["temporal_pattern_intelligence"])
```

STUMPY AB joins compare each current subsequence with its closest historical reference subsequence using z-normalized Euclidean distance. A disjoint later historical calibration subset supplies an empirical distance quantile, with a configurable distance floor. Consecutive flagged window starts are grouped into TEMPORAL_PATTERN_ANOMALY findings. Evidence records the peak window and nearest historical match timestamps.

Use representative healthy reference data strictly earlier than the current window. Only explicitly good numeric values, unique timestamps and matching operating context and provenance are eligible. Interpolated data and unknown operating modes need separate opt-ins. Gaps, quality failures, context changes and irregular cadence split runs. No artificial interpolation is performed. Near-constant windows (standard deviation <= 1e-8 in source units) are excluded from shape analysis; use flatline diagnostics separately.

Window length is a caller-selected sample count, not an automatically learned equipment cycle. Shape normalization intentionally ignores level and positive amplitude scaling; use other diagnostics for those changes. A nearest match is not proof of correct operation. Calibration quantiles are descriptive, not guaranteed false-alarm probabilities; overlapping windows are dependent. The backend is univariate and retrospective, does not classify specific failure modes or discover motifs automatically, and does not establish physical faults.

The per-context point and join-comparison budgets cause explicit abstention rather than silently truncating data. STUMPY uses CPU/Numba and may incur compilation overhead. Runtime and memory vary with input and fragmentation; the budgets are not runtime guarantees. No GPU, LLM or external API is required. Do not publish employer-owned data.
