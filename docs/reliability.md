# Algorithm calibration and reliability

The original benchmark identified excess flatline and waveform flags and weak Isolation Forest recall. This increment preserves detector defaults and introduces explicit alternatives:

- ContextualConfig: flatline_range_fraction, flatline_min_windows and flatline_sliding_reference. A lower range threshold and persistent windows reduce ordinary low-variability flags. Sliding historical windows match the query window construction but are dependent; minimum reference sufficiency still uses nonoverlapping window count.
- MultivariateConfig: forest_features="principal_coordinates". Full PCA rotation fitted only to training data exposes deviations from correlated sensor directions. It does not eliminate tree-score saturation and is not independent of PCA reconstruction evidence.
- PatternConfig: distance_multiplier and report_window_centers. Higher thresholds and persistent windows can reduce false flags. Center localization is a retrospective approximation; full supporting window bounds remain in evidence. Do not equate narrower reported coverage with earlier online detection.
- AdaptiveConfig: seasonal_period_samples. Caller supplies a known cycle length in samples and regular cadence. Historical phase medians are subtracted before EWMA/CUSUM and PELT; the optional scale floor prevents tiny residual spread from dominating. Off-grid data and incomplete phase coverage disable these sequential screens rather than silently reverting to raw values. This is not automatic seasonality discovery and assumes stable phase alignment. Rate and correlation screening remain unchanged.

## Paired comparison

Run from a checkout with all optional dependencies installed:

```bash
pip install -e ".[statistics,ml,patterns]"
python -m historecon.reliability --output reliability-results.json
```

The calibrated benchmark profile specifies the known 12-sample synthetic cycle, 0.05 residual scale floor, PELT penalty 30, flatline range fraction 0.25, three consecutive flatline windows, sliding reference ranges, principal-coordinate Isolation Forest, 1.5 pattern distance multiplier, three consecutive pattern windows and center localization.

These are proposed fixed parameters informed by the original seed 42 benchmark, not a fitted global optimizer. The comparison uses identical scenarios and labels for both profiles, separates development seed 42 from evaluation seeds 101, 202, 303, 404 and 505, and does not optimize on evaluation labels. Once inspected, those seeds should not be represented as fresh holdouts for subsequent tuning. The CI workflow publishes per-seed and pooled confusion metrics and deltas. No automatic accuracy gate or default promotion is performed.

All seeds share the same synthetic generator, fault magnitudes and operating regime. Generalization across industrial assets, event-level matching and real-time detection latency remain unvalidated. Historical baseline and adaptive rate algorithms are unchanged; their weak results require separate investigation. Evidence fusion rules remain unchanged and conservative. A comparison is not proof of production reliability.
