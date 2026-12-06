# Contextual sensor models (development)

Not available in published v0.3.0. Learned flatline screening has no new mandatory dependencies. Install the development checkout with `pip install -e ".[ml]"` for contextual regression.

```python
from historecon import DiagnosticEngine, AdaptiveConfig, ContextualConfig

report = DiagnosticEngine().analyze(
    current_observations,
    baseline_data=historical_observations,
    contextual=ContextualConfig(
        sampling=AdaptiveConfig(expected_interval_seconds=3600),
        relationships=(("SYNTHETIC_TEMPERATURE", ("SYNTHETIC_CURRENT",)),),
        residual_floor=0.1,
    ),
)
print(report.summary["contextual_sensor_models"])
```

Reference observations must strictly precede the entire current window. Supply representative healthy history; preserve units, quality labels, cadence, provenance, operating mode and load. Unknown mode and interpolation require separate explicit opt-ins via sampling. Missing load is not proof of comparable operating conditions.

## Learned flatlines

Nonoverlapping reference windows estimate a lower quantile of observed value ranges. Consecutive overlapping current windows with smaller ranges are consolidated into ADAPTIVE_FLATLINE_CANDIDATE findings. Reference ranges of zero at the selected quantile disable the screen rather than declaring normally constant signals faulty. This learns a variability threshold, not a physical sensor resolution or adaptive duration. Window length is configured. Gaps, bad quality, duplicates and context changes break windows.

## Contextual regression

Explicit target and predictor mappings are required. Exact timestamps, matched operating context and provenance are used to align samples. Ordinary least squares is fitted on the earlier reference subset and checked on the later calibration subset. Minimum calibration size, held-out R2 and an empirical absolute residual quantile gate scoring. The calibration quantile is not a guaranteed prediction interval. Constant predictors and constant calibration targets are rejected. Predictions outside the training predictor min/max ranges are skipped; these marginal bounds do not guarantee joint-domain support. Consecutive large residuals become CONTEXTUAL_SENSOR_DEVIATION findings. The evidence includes actual/expected values, validation R2 and residual threshold.

These are two separate screens, not a fused diagnosis of physical freezing. A flat target that deviates from its expected behaviour warrants investigation, not a confirmed sensor fault. Predictor failures, process transitions, unmodelled dynamics, autocorrelation and changing units may produce the same pattern. Validate engineering relationships and thresholds before operational deployment. No LLM, cloud endpoint or GPU required.

PCA, Isolation Forest, Matrix Profile and systematic benchmarking are subsequent increments.
