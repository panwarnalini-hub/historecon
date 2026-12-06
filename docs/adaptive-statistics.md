# Adaptive statistical intelligence (development)

This optional increment is not included in 0.3.0. The default engine remains unchanged. Supply a reference period strictly earlier than the current window; the caller must verify representative operation and correct units. Explicit good status, finite values, unique timestamps, matching mode/load band and matching recorded/interpolated provenance are required. Unknown operating mode and interpolated samples require separate explicit opt-ins. Missing load is not proof of matched load.

```python
from historecon import DiagnosticEngine, AdaptiveConfig, SensorHealthConfig

report = DiagnosticEngine().analyze(
    current_observations,
    baseline_data=historical_observations,
    sensor_health=SensorHealthConfig(expected_interval_seconds=3600),
    adaptive=AdaptiveConfig(
        expected_interval_seconds=3600,
        allow_interpolated=True,
        allow_unknown_mode=True,  # exploratory only, if mode is unavailable
        relationship_pairs=(("SYNTHETIC_TEMP", "SYNTHETIC_CURRENT"),),
        change_backend="pelt",
    ),
)
print(report.summary["adaptive_statistics"])
```

Install the development checkout with `pip install -e ".[statistics]"` for optional Ruptures PELT. Core screening uses the Python standard library.

- Adaptive rate-of-change limit: historical absolute rate quantile multiplied by a configured factor; zero or insufficient historical rates disable this screen.
- Sustained deviation: robust median/MAD or IQR standardization, followed by two-sided CUSUM and EWMA thresholds; consecutive flagged samples form a finding. Zero scale disables these screens unless a positive caller-supplied scale floor is configured.
- PELT: retrospective mean-shift segmentation on standardized current values with an L2 cost, configurable penalty and minimum segment size. Report the sampled boundary, not exact physical onset.
- Relationship comparison: Pearson correlation in reference and current periods for explicitly supplied pairs, using exact timestamp alignment and matched context/provenance. Constant signals and insufficient pairs are ineligible. This is a descriptive comparison, not a causal or significance test.

Duplicate timestamps, quality failures, context changes and excessive gaps break sequential screens. Pair comparisons pool matched samples within context, so autocorrelation, uneven sample coverage and operational changes can affect results. No automatic dependency discovery or multivariate causal inference is performed.

Eligibility counts and limits are reported in the summary; SCREENED means the minimum reference/current counts passed, not that every algorithm ran. Inspect the per-method flags. Thresholds are exploratory, not calibrated engineering or safety limits. Interpolated signals cannot establish physical sensor failure. No LLM, external API or GPU is required.

PCA, Isolation Forest, Matrix Profile, learned flatline tolerance/duration and model-residual relationship detection remain separate future increments. Do not publish real company identifiers or data in public examples.
