# Multivariate intelligence

Available in v0.4.0. Install with `pip install "historecon[ml]"`. The lightweight core has no new mandatory dependencies.

```python
from historecon import DiagnosticEngine, AdaptiveConfig, MultivariateConfig

report = DiagnosticEngine().analyze(
    current_observations,
    baseline_data=historical_observations,
    multivariate=MultivariateConfig(
        sampling=AdaptiveConfig(expected_interval_seconds=3600),
        groups=(("SYNTHETIC_TEMPERATURE", "SYNTHETIC_CURRENT", "SYNTHETIC_FLOW"),),
    ),
)
print(report.summary["multivariate_intelligence"])
```

Supply engineering-validated groups and representative healthy history strictly preceding the current window. Exact timestamp alignment, explicitly good finite values, unique timestamps, matching mode/load band and matching provenance are required. Interpolated observations and unknown modes require explicit opt-ins through AdaptiveConfig. Missing load is not proof of comparable load.

Both algorithms fit on the earlier reference portion and calibrate an empirical upper score quantile on the later portion. Standardization is fitted on training observations only. Minimum counts and variable training features are required. Scores exceeding the calibration threshold for consecutive aligned samples produce grouped findings; gaps exceeding the configured cadence factor break incidents.

- PCA_RECONSTRUCTION_ANOMALY: squared standardized reconstruction residual (Q/SPE), with at least one residual dimension retained. Reports mean squared residual contributions by tag, which are not causal attribution. Does not implement Hotelling T-squared.
- MULTIVARIATE_REFERENCE_RANGE_EXCURSION: sustained excursions outside observed historical marginal ranges, reported separately because tree-based scores can saturate outside training split ranges. This is a reference coverage warning, not an engineering-limit violation or forest detection.
- ISOLATION_FOREST_ANOMALY: negative scikit-learn score_samples, so higher means more unusual. Random seed and number of trees are configurable. Does not guarantee that all joint anomalies are detectable.

Calibration exceedance fractions are descriptive, not independent validation or guaranteed false-alarm probabilities. Neither algorithm proves equipment failure, predicts time to failure, or establishes a causal sensor relationship. Correlated sampling, unrepresented operating modes, faulty reference data, and process changes can cause false positives. Both methods are separate findings, not fused confidence scores. See the temporal pattern, sensor-health assessment and benchmark guides for separate opt-in capabilities.

Experimental options: `methods=("pca", "isolation_forest", "dynamic_pca")`, `dynamic_lags=2` and `range_mode="calibrated"`. Dynamic PCA uses past and present grid-aligned measurements with separate fit/calibration/current windows; it does not score initial lag positions. Calibrated range screening uses maximum standardized excess beyond training extrema and a held-out normal reference quantile. The original range mode remains the default. Both alternatives require domain validation.

No cloud API, LLM or GPU is required. Do not publish employer-owned data or identifiers.

## Optional triage for noisy screens

After running the engine, use `historecon.triage.triage_multivariate_findings(report.findings)`
to separate Forest intervals with overlapping PCA or historical-range evidence into
a priority review queue. It requires the same tag group, declared operating mode,
load band (including unknown matching unknown), and recorded samples. Support
is limited to the exact overlap; nearby non-overlapping intervals are not joined.
A missing load band is not evidence of comparable load. PCA and range alone
do not qualify. All input findings stay intact and unprioritized findings remain
available for review. Use this as a ranking view, not an automatic dismissal,
a confirmed fault, or proof of equipment health. Compare both alert burden
and missed-event risk on independently labelled data before operational use.

For a noisy group, set `reference_shift_scale_limit` explicitly to compare each
tag's median in the historical fit block with its median in the historical
calibration block, in units of the fit block's standard deviation. The opt-in
`reference_shift` summary flags tags over your review limit. No current data
or test labels enter the check, and the check does not suppress findings.
A flagged reference should be inspected for mixed regimes, sensor changes,
or drift before treating its scores as dependable. No flag is not proof
that the baseline is representative. The right review limit depends on the
system and intended alert burden.
