# Historecon

**Explainable diagnostics for industrial time-series data.**

Historecon analyses historian-style observations and produces evidence-backed findings for data-quality events, stale/frozen/noisy signals, engineering-limit violations, unusual rates of change, and time-correlated failures across tags.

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

observations = [
    {"tag": "PUMP_101", "timestamp": "2026-12-01T06:00:00Z", "value": None, "status": "Bad Input"},
    {"tag": "PUMP_101", "timestamp": "2026-12-01T06:05:00Z", "value": None, "status": "Bad Input"},
    {"tag": "PUMP_102", "timestamp": "2026-12-01T06:00:00Z", "value": None, "status": "Bad Input"},
]
config = DiagnosticConfig(
    bad_statuses={"bad input", "bad", "bad quality"},
    stale_after_seconds=900,
    frozen_after_seconds=1800,
    frozen_min_points=4,
    correlation_window_seconds=300,
)
report = DiagnosticEngine(config).analyze(observations)
for finding in report.findings:
    print(finding.diagnostic_type, finding.affected_tags)
    print(finding.evidence, finding.recommended_action)
```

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
| `is_recorded` | no | Whether value is recorded rather than interpolated; defaults to `True` |

Additional fields are ignored. Original input status is retained in finding evidence.

## Capabilities in 0.1.0

- Configurable known-good, bad, questionable, communication, equipment and access status labels.
- Bad-quality event and recurrence summaries.
- Stale-series detection using per-observation sampling interval or global configuration.
- Frozen-value detection on recorded numeric observations only.
- Basic noise detection using configurable population standard deviation.
- Engineering range violations when limits are supplied.
- Rate-of-change detection when a threshold is configured.
- Cross-tag bad-quality correlation using a configurable time window.
- Suggested investigation ownership and evidence attached to every finding.

The initial status catalogue is intentionally conservative. Unrecognised labels are `UNKNOWN`; users should supply source-specific mappings. Alarm labels are not automatically classified as bad quality.

## Pandas

```python
import pandas as pd
from historecon import DiagnosticEngine

df = pd.read_csv("historian_export.csv")
report = DiagnosticEngine().analyze(df)
```

Pandas is imported only when a DataFrame is passed.

## Configuration

```python
from historecon import DiagnosticConfig

config = DiagnosticConfig(
    good_statuses={"good", "no alarm"},
    bad_statuses={"bad", "bad input", "bad quality", "comm fail"},
    questionable_statuses={"doubtful", "questionable"},
    stale_after_seconds=3600,
    frozen_after_seconds=7200,
    frozen_min_points=5,
    frozen_tolerance=0.0,
    noisy_min_points=5,
    noisy_stddev_threshold=10.0,
    rate_of_change_threshold=50.0,
    correlation_window_seconds=300,
)
```

Status labels are case-insensitive for matching, but raw labels are preserved. Avoid placing unlike source states into one category without checking historian/vendor semantics.

## Findings

Each `Finding` contains a deterministic `finding_id`, diagnostic type and severity, affected tags, time window, evidence, confidence label, suggested owner, and recommended action.

Confidence describes strength of the observed pattern, not certainty about root cause.

## Limitations

- Frozen detection needs suitable recorded values and enough observations. Interpolated data is excluded when `is_recorded=False`.
- A flat signal may be legitimate. Historecon reports a flatline pattern, not a confirmed failed sensor.
- Stale detection needs a meaningful expected sampling interval.
- Cross-tag correlation indicates temporal coincidence, not causation.
- Source-specific status mappings must be configured by the user.
- The first release uses in-memory processing. Large-scale Spark/Polars adapters and persistence integrations are future work.

## Development

```bash
python -m pip install -e ".[dev,pandas]"
pytest
```

## License

MIT. See [LICENSE](LICENSE).
