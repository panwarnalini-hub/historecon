# Historecon

**Explainable diagnostics for industrial time-series data.**

Historecon analyses historian-style observations and produces evidence-backed findings for data-quality events, stale/frozen/noisy signals, engineering-limit violations, unusual rates of change, time-correlated failures and deviations from an independent historical reference.

It is historian- and platform-neutral. The core package has no mandatory third-party dependencies and accepts Python dictionaries/records. Pandas support is optional.

> **Important:** Historecon identifies patterns that warrant investigation. It does not prove physical root cause, instrument failure, or process safety conditions. Validate findings with domain experts and source-system semantics.

## Install

```bash
pip install historecon
```

For Pandas input:

```bash
pip install "historecon[pandas]"
```

## Quick start

```python
from historecon import DiagnosticConfig, DiagnosticEngine

current = [
    {"tag": "PUMP_101", "timestamp": "2026-12-01T06:00:00Z", "value": 15.2, "status": "Good"},
]
historical = [
    {"tag": "PUMP_101", "timestamp": "2026-11-30T06:00:00Z", "value": 10.0, "status": "Good"},
    {"tag": "PUMP_101", "timestamp": "2026-11-29T06:00:00Z", "value": 10.1, "status": "Good"},
    # Supply enough representative historical points for each tag.
]
config = DiagnosticConfig(baseline_min_points=20, baseline_z_threshold=3.5)
report = DiagnosticEngine(config).analyze(current, baseline_data=historical)
for finding in report.findings:
    print(finding.diagnostic_type, finding.affected_tags)
    print(finding.evidence, finding.recommended_action)
```

The baseline is supplied separately from current observations. Historecon does not use the current diagnostic window to build its own reference.

## Input schema

Each observation is a mapping or record with:

| Field | Required | Meaning |
|---|---:|---|
| `tag` | yes | Stable tag/series identifier |
| `timestamp` | yes | ISO-8601 string, `datetime`, or Unix timestamp |
| `value` | no | Numeric or categorical measurement; null is retained |
| `status` | no | Original source quality/status label |
| `sampling_interval_seconds` | no | Expected update interval for this tag |
| `engineering_min` | no | Optional lower engineering limit |
| `engineering_max` | no | Optional upper engineering limit |
| `source` | no | Optional source/interface identifier |
| `is_recorded` | no | Whether value is recorded rather than interpolated; defaults to `True` |\n| `operating_mode` | no | Operating state label used to segment historical baselines, e.g. `LOW_LOAD` or `HIGH_LOAD` |

Additional fields are ignored. Original input status is retained in finding evidence.

## Capabilities

- Configurable known-good, bad, questionable, communication, equipment and access status labels.
- Named source-specific status profiles with explicit category and routing overrides.
- Bounded status incidents with per-tag timelines and event counts.
- Stale-series detection using per-observation sampling interval or global configuration.
- Frozen-value detection on recorded numeric observations only.
- Basic variability detection using configurable population standard deviation.
- Engineering range violations when limits are supplied.
- Rate-of-change detection when a threshold is configured.
- Cross-tag status correlation using anchored time windows.
- Historical baseline deviation using per-tag and per-operating-mode median and robust spread (MAD, with IQR fallback).
- Suggested investigation ownership and evidence attached to every finding.

Unrecognised status labels are `UNKNOWN`; users should supply source-specific mappings. Alarm labels are not automatically classified as bad quality.

## Source-specific status profiles

Use a named profile when a historian, gateway, or application has its own status vocabulary. Only labels explicitly mapped are classified by the profile; unlisted labels remain `UNKNOWN`.

```python
from historecon import DiagnosticConfig, DiagnosticEngine, StatusProfile
from historecon.models import StatusCategory

profile = StatusProfile(
    name="plant-historian",
    mappings={
        "Vendor Comm Lost": StatusCategory.COMMUNICATION_FAILURE,
        "Sensor Input Invalid": StatusCategory.BAD_QUALITY,
    },
    owner_overrides={"COMMUNICATION_FAILURE": "INTEGRATION_TEAM"},
)
config = DiagnosticConfig(status_profile=profile, incident_gap_seconds=300)
report = DiagnosticEngine(config).analyze(current)
```

Status events for each tag and category are split into incidents when the next event falls outside the configured window measured from the first event in that incident. This prevents a long chain of nearby events from stretching one incident indefinitely.

## Historical baselines

Call `analyze(current_data, baseline_data=historical_data)` to compare current values with an independent historical reference.

- Baselines are calculated independently per tag.
- The default minimum is 20 eligible historical points.
- The center is the historical median.
- Spread is estimated using median absolute deviation (MAD), with an interquartile-range fallback.
- If historical spread is zero, a non-zero deviation is flagged only when it meets the configured absolute-deviation tolerance.
- Only recorded numeric observations with `GOOD` or missing status are eligible for the baseline and current comparison. Known bad, questionable, unknown and interpolated observations are excluded.
- Consecutive deviations are grouped into bounded incidents.

Example configuration:

```python
config = DiagnosticConfig(
    baseline_min_points=20,
    baseline_z_threshold=3.5,
    baseline_min_deviation=0.5,
    baseline_zero_spread_tolerance=0.5,
    baseline_incident_gap_seconds=300,
)
report = DiagnosticEngine(config).analyze(current_data, baseline_data=historical_data)
```

The robust score is a screening statistic, not a probability or proof of abnormal equipment. If `operating_mode` is supplied, each tag is compared only with historical observations carrying the same mode label (matching is case-insensitive). Historecon deliberately does not fall back to a pooled tag baseline when a mode has insufficient history; it skips that comparison instead of mixing unlike operating states.\n\nExample: derive a stable mode label from process context (such as a validated load band or equipment state) and include it on both current and historical rows:\n\n```python\ncurrent_data = [\n    {\"tag\": \"PUMP_101_FLOW\", \"timestamp\": \"2026-12-01T06:00:00Z\", \"value\": 120.0,\n     \"status\": \"Good\", \"operating_mode\": \"HIGH_LOAD\"},\n]\nhistorical_data = [\n    {\"tag\": \"PUMP_101_FLOW\", \"timestamp\": \"2026-11-30T06:00:00Z\", \"value\": 118.5,\n     \"status\": \"Good\", \"operating_mode\": \"HIGH_LOAD\"},\n    # Include enough representative HIGH_LOAD points for this tag.\n]\nreport = DiagnosticEngine(config).analyze(current_data, baseline_data=historical_data)\n```\n\nYou can use a composite label when several dimensions define a state, for example `HIGH_LOAD|RECIRCULATION_ON`. Historecon does not infer operating modes from raw process values: derive and validate those labels in your data preparation layer. Separate mode baselines still do not account for time-of-day seasonality or continuous load variation within a mode.

## Pandas

```python
import pandas as pd
from historecon import DiagnosticEngine

current_df = pd.read_csv("current.csv")
history_df = pd.read_csv("history.csv")
report = DiagnosticEngine().analyze(current_df, baseline_data=history_df)
```

Pandas is imported only when a DataFrame is passed.

## Findings

Each `Finding` contains a deterministic `finding_id`, diagnostic type and severity, affected tags, time window, evidence, confidence label, suggested owner, and recommended action.

Confidence describes strength of the observed pattern, not certainty about root cause.

## Limitations

- Frozen detection needs suitable recorded values and enough observations. Interpolated data is excluded when `is_recorded=False`.
- A flat signal may be legitimate. Historecon reports a flatline pattern, not a confirmed failed sensor.
- Historical baseline quality depends on representative reference data and explicit quality labels.
- Mode-specific baselines require reliable `operating_mode` labels on both current and historical observations; labels are not inferred.\n- A categorical mode does not model continuous variation within a mode, time-of-day seasonality or all known process transitions.
- Stale detection needs a meaningful expected sampling interval.
- Cross-tag correlation indicates temporal coincidence, not causation.
- Source-specific status mappings must be configured by the user.
- Processing is currently in-memory. Large-scale Spark/Polars adapters and persistence integrations are future work.

## Development

```bash
python -m pip install -e ".[dev,pandas]"
pytest
```

## License

MIT. See [LICENSE](LICENSE).
