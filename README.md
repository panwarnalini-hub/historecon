# Historecon

> **1.0.0rc1 is a release candidate for validation, not a stable production release.**
> Interpolated flatlines alone cannot confirm sensor freeze. See the
> [release evidence gates](docs/1.0-release-evidence.md).


**Explainable diagnostics for industrial time-series data.**

Historecon analyses historian-style observations and produces evidence-backed findings for data-quality events, stale/frozen/noisy signals, engineering-limit violations, unusual rates of change, time-correlated failures and deviations from an independent historical reference.

It is historian- and platform-neutral. The core package has no mandatory third-party dependencies and accepts Python dictionaries/records. Version 0.4.0 is an early-development release; API and persistence formats may evolve. Pandas support is optional.

> **Important:** Historecon identifies patterns that warrant investigation. It does not prove physical root cause, instrument failure, or process safety conditions. Validate findings with domain experts and source-system semantics.

## Install

Supported Python versions: 3.9–3.12 (tested on Linux). Install the published package from PyPI, or install a development checkout using `python -m pip install .`.

```bash
pip install historecon
```

For Pandas input:

```bash
pip install "historecon[pandas]"
```

## Quick start

The following synthetic example detects a reading outside its configured engineering limits, without requiring a historian connection or historical training data.

```python
from historecon import DiagnosticEngine

observations = [
    {
        "tag": "PUMP_101",
        "timestamp": "2026-12-01T06:00:00Z",
        "value": 15.2,
        "status": "Good",
        "engineering_min": 0,
        "engineering_max": 12,
    },
]

report = DiagnosticEngine().analyze(observations)
for finding in report.findings:
    print(finding.diagnostic_type, finding.affected_tags)
    print(finding.evidence, finding.recommended_action)

assert any(
    finding.diagnostic_type == "ENGINEERING_RANGE_VIOLATION"
    for finding in report.findings
)
```

A finding indicates a pattern to investigate; it does not establish physical root cause.

### Compare against historical data

```python
from datetime import datetime, timedelta, timezone
from historecon import DiagnosticConfig, DiagnosticEngine

reference_time = datetime(2026, 11, 30, tzinfo=timezone.utc)
historical = [
    {
        "tag": "PUMP_101",
        "timestamp": reference_time + timedelta(minutes=i),
        "value": 10 + (i % 5) * 0.1,
        "status": "Good",
    }
    for i in range(30)
]
current = [{
    "tag": "PUMP_101",
    "timestamp": "2026-12-01T06:00:00Z",
    "value": 15.2,
    "status": "Good",
}]
config = DiagnosticConfig(baseline_min_points=20, baseline_z_threshold=3.5)
report = DiagnosticEngine(config).analyze(current, baseline_data=historical)
for finding in report.findings:
    print(finding.diagnostic_type, finding.affected_tags)
```

These are synthetic examples. For a real analysis, supply representative historical observations independently of the current diagnostic window, with consistent units and operating context.

## Source-aware investigation guidance

Version 0.3.0 introduces optional investigation profiles. The AVEVA PI profile
enriches existing findings with ranked troubleshooting hypotheses; it does not
connect to PI or change the detection results. See [source-aware intelligence](docs/source-intelligence.md)
for examples and limitations.

## Sensor health screening

Opt-in cadence-aware incident consolidation, data eligibility and interpolated flatline screening are described in [sensor health guidance](docs/sensor-health.md).

## Adaptive statistical intelligence

Optional historical rate thresholds, EWMA/CUSUM, PELT and paired sensor relationship screening are described in [adaptive statistics guidance](docs/adaptive-statistics.md).

## Contextual sensor models

Learned low-variability screening and optional calibrated regression are described in [contextual models](docs/contextual-models.md).

## Multivariate intelligence

Optional static and dynamic PCA, Isolation Forest and calibrated range screening are described in [multivariate diagnostics](docs/multivariate.md).

## Temporal pattern intelligence

Optional STUMPY historical waveform comparison is described in [temporal pattern diagnostics](docs/temporal-patterns.md).

## Combined sensor-health assessments

Optional evidence fusion and conflict-aware investigation priorities are described in [sensor-health assessments](docs/sensor-health-assessments.md).

## Algorithm benchmarking

Run reproducible synthetic detector benchmarks using the [benchmarking guide](docs/benchmarking.md). CI publishes measured JSON and summary results; synthetic performance is not production accuracy.

## Algorithm calibration and reliability

Opt-in calibration alternatives and paired multi-seed evaluation are described in [reliability guidance](docs/reliability.md).

## Industrial-style scenario validation

Optional incident envelopes and synthetic operating-regime stress tests are described in [industrial validation guidance](docs/industrial-validation.md).

## External dataset validation

See [external validation](docs/external-validation.md) for the Tennessee Eastman and UCI hydraulic benchmark protocols.

## Industrial sensor intelligence architecture

```mermaid
flowchart TD
    A[Historian exports or Python observations] --> B[Quality and provenance normalization]
    B --> C[Rule-based and statistical diagnostics]
    B --> D[Optional contextual and multivariate models]
    B --> E[Optional temporal pattern screening]
    C --> F[Evidence-backed findings]
    D --> F
    E --> F
    F --> G[Optional source-aware guidance and evidence assessments]
    F --> H[Optional incident envelopes]
    G --> I[Engineer investigation]
    H --> I
    C --> J[Separate regression model monitoring]
    J --> K[Alert lifecycle and notification worker]
```

Install optional numerical backends together with `pip install "historecon[statistics,ml,patterns]"`. The core remains dependency-free. New diagnostics are explicitly enabled; supply good-quality observations, representative earlier references, known context and engineering-validated groups. Consolidated incidents are investigation envelopes, not persistent alert episodes.

See [release validation](docs/validation-v0.4.0.md) for measured benchmark evidence and its limitations.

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
| `operating_mode` | no | Optional categorical operating state, e.g. `RUNNING` or `RECIRCULATION_ON` |
| `operating_load` | no | Optional numeric load/context value used for load bands and regression conditioning (keep units consistent per tag) |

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
- Historical baseline deviation segmented by tag, operating mode and configurable continuous-load bands, using median and robust spread (MAD, with IQR fallback).
- Optional load-conditioned linear regression baselines with robust residual screening.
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

The robust score is a screening statistic, not a probability or proof of abnormal equipment. When `operating_load` is provided, the default `baseline_load_band_width=5.0` groups numeric loads into half-open bands such as [40, 45) and [45, 50). Load units are defined by your input data; use consistent units for a given tag in current and historical data. Each comparison requires the same tag, categorical mode and load band. Historecon does not fall back to neighbouring or pooled load bands when history is insufficient. Set `baseline_load_band_width=None` to disable load segmentation. If `operating_mode` is supplied, each tag is compared only with historical observations carrying the same mode label (matching is case-insensitive). Historecon deliberately does not fall back to a pooled tag baseline when a mode has insufficient history; it skips that comparison instead of mixing unlike operating states.

Example: derive a stable mode label from process context (such as a validated load band or equipment state) and include it on both current and historical rows:

```python
current_data = [
    {"tag": "PUMP_101_FLOW", "timestamp": "2026-12-01T06:00:00Z", "value": 120.0,
     "status": "Good", "operating_mode": "HIGH_LOAD"},
]
historical_data = [
    {"tag": "PUMP_101_FLOW", "timestamp": "2026-11-30T06:00:00Z", "value": 118.5,
     "status": "Good", "operating_mode": "HIGH_LOAD"},
    # Include enough representative HIGH_LOAD points for this tag.
]
report = DiagnosticEngine(config).analyze(current_data, baseline_data=historical_data)
```

You can use a composite label when several dimensions define a state, for example `HIGH_LOAD|RECIRCULATION_ON`. Historecon does not infer operating modes from raw process values: derive and validate those labels in your data preparation layer. Load bands approximate continuous conditioning; they do not interpolate between load values or model trends within a band. Narrower bands increase specificity but require more history. Wider bands provide more samples but may mix different operating behaviour. A regression-based conditional baseline is a possible later extension.


### Load-conditioned regression (optional)

Enable a separate regression diagnostic when the expected signal value changes continuously with operating load. The existing median/MAD load-band baseline remains available and unchanged; regression is opt-in and emits a distinct finding type.

```python
config = DiagnosticConfig(
    baseline_regression_enabled=True,
    baseline_regression_min_points=30,
    baseline_regression_z_threshold=3.5,
    baseline_regression_min_deviation=0.0,
)
report = DiagnosticEngine(config).analyze(
    current_data,
    baseline_data=historical_data,
)
```

Both historical and current rows need a numeric `operating_load`. Historecon fits a per-tag, per-operating-mode ordinary least-squares line from eligible historical observations, then screens current residuals using robust residual spread (MAD, with IQR fallback). Bad-quality, unknown-status and interpolated observations are excluded. It requires enough historical points and load variation, and does not extrapolate beyond the historical load range. The report summary also exposes a `regression_model_validation` entry for each tag/mode group, even when no anomaly finding is emitted. Each entry includes `model_reliability_status` so downstream systems can gate or qualify use of the diagnostic. Validation uses expanding-window walk-forward predictions: each validation segment is predicted only from earlier historical observations. Missing operating modes are grouped only with other missing-mode observations.

Regression findings use the distinct type `LOAD_CONDITIONAL_REGRESSION_DEVIATION` and include the fitted intercept/slope, historical load range, predicted values, residuals, robust scale and thresholds. The method is a screening diagnostic, not a physical model: validate linearity, residual patterns, operating-state coverage and process context before relying on it. It does not currently model nonlinear load relationships, interactions between multiple process variables, time dependence or uncertainty in the fitted prediction.

The regression diagnostic is disabled by default. Its default minimum history is 30 points. It can run alongside the existing band-based diagnostic; set `baseline_load_band_width=None` if you want to disable band comparisons independently.
 
Validation uses expanding-window walk-forward predictions. It reports out-of-sample RMSE and R-squared, compares linear and quadratic candidate RMSE, and selects the quadratic model only when its holdout RMSE improves by at least `baseline_regression_nonlinear_improvement` (default 15%). The default minimum R-squared for an acceptable fit is 0.5. Residual robust scale is compared between lower- and higher-load halves; a ratio at or above `baseline_regression_variance_ratio_threshold` (default 3.0) marks possible load-dependent variance. This is a transparent screening heuristic, not a formal statistical test.

Walk-forward absolute prediction errors are used to calculate a finite-sample, conformal-style prediction interval conditioned on operating load. For each current load, Historecon selects a neighbourhood of calibration errors at nearby loads and calculates a local upper quantile, allowing intervals to widen where historical errors are larger. The default target coverage is 95%, configurable with `baseline_regression_prediction_interval_coverage`; the minimum local neighbourhood defaults to 20 and is configurable with `baseline_regression_interval_min_points`. Current prediction intervals are exposed in `regression_model_validation` under `current_prediction_intervals`. A current point must fall outside its load-local interval and meet the existing robust residual and minimum-deviation criteria before a regression anomaly is emitted. If there are too few chronological holdout predictions to calibrate an interval, Historecon reports insufficient calibration and does not emit regression anomaly findings for that group. This deliberately favours withholding a claim over treating model uncertainty as an equipment anomaly. The interval is an empirical screening interval, not a guaranteed coverage promise under serial dependence or distribution shift. Local calibration can fall back to the full available calibration set when too few nearby errors are available; if the sample cannot support the requested upper quantile, the interval is withheld rather than fabricated. This is a simple nearest-load calibration strategy, not a formal conditional-conformal guarantee.

Model reliability is reported independently from individual anomaly findings:

| Status | Meaning |
|---|---|
| `TRUSTWORTHY` | Walk-forward fit meets the configured quality threshold and a prediction interval is available; no current-window residual shift was detected. |
| `WEAK_FIT` | Walk-forward fit quality is below the configured R-squared threshold, or validation is insufficient to establish a reliable fit. |
| `INSUFFICIENT_CALIBRATION` | There are not enough walk-forward errors to support the requested prediction interval. |
| `DISTRIBUTION_SHIFT_SUSPECTED` | A sufficiently large current window has a median signed residual materially different from the walk-forward calibration residuals. |

The reliability precedence is `INSUFFICIENT_CALIBRATION`, then `DISTRIBUTION_SHIFT_SUSPECTED`, then `WEAK_FIT`, then `TRUSTWORTHY`. Distribution-shift screening requires at least `baseline_regression_shift_min_points` current observations (default 5) and compares the current median residual with the walk-forward residual centre using a robust scale. It is an exploratory screening heuristic, not a formal drift test; a small current window cannot establish absence of drift. A `TRUSTWORTHY` status does not prove a physical model or equipment health, and downstream consumers should still inspect validation metrics and process context.

Relevant settings:
- `baseline_regression_nonlinear_improvement`: minimum relative holdout RMSE improvement required to select quadratic (default `0.15`).
- `baseline_regression_min_r_squared`: minimum holdout R-squared used to label fit quality (default `0.5`).
- `baseline_regression_variance_ratio_threshold`: high/low load residual robust-scale ratio that flags suspected heteroscedasticity (default `3.0`).
- `baseline_regression_prediction_interval_coverage`: target empirical prediction interval coverage (default `0.95`, must be between 0.5 and 1).
- `baseline_regression_interval_min_points`: minimum nearby calibration errors for local interval estimation (default `20`, at least `5`).
- `baseline_regression_shift_min_points`: minimum current observations required for residual-shift screening (default `5`, at least `3`).
- `baseline_regression_shift_z_threshold`: robust residual-shift score that marks suspected distribution shift (default `3.5`).

The current quadratic candidate is intentionally modest: it detects a simple curved relationship, not arbitrary nonlinear dynamics. Holdout quality depends on historical coverage and operating conditions; walk-forward validation better respects chronology, but serial dependence, changing operating regimes and distribution shift can still weaken calibration. Prediction intervals are not formal guarantees under those conditions. Validate model diagnostics with domain knowledge before using them operationally.


### Longitudinal model monitoring

Use `ModelMonitor` to track model reliability transitions, validation metrics and observed prediction-interval calibration across successive calls to `analyze`. Monitoring is separate from the diagnostic engine: it does not retrain models, alter findings or persist data unless you explicitly provide a history path.

```python
from historecon import DiagnosticConfig, DiagnosticEngine, ModelMonitor

engine = DiagnosticEngine(DiagnosticConfig(baseline_regression_enabled=True))
monitor = ModelMonitor("monitoring/model-history.jsonl")

report = engine.analyze(current_data, baseline_data=historical_data)
snapshots = monitor.record(report, run_id="daily-2026-12-06")

for snapshot in snapshots:
    print(snapshot["tag"], snapshot["reliability_transition"])
    print(snapshot["validation_metrics"])

latest = monitor.latest("PUMP_101", "RUNNING")
history = monitor.history(tag="PUMP_101")
```

The JSON Lines history file is append-only and can be reused by a new `ModelMonitor` instance on a later process run. If no path is supplied, records are kept only in memory for that monitor instance. Model identity is the tag plus operating-mode key; separate operating modes are tracked independently.

Each snapshot records:
- Previous and current reliability status, whether it changed, and a transition label such as `TRUSTWORTHY -> WEAK_FIT`.
- Walk-forward RMSE, R-squared, prediction count and low/high-load residual robust scales.
- Prediction-interval target coverage and calibration status.
- Empirical interval coverage and mean interval width calculated from current observations for which an interval and observed value are both available.

Empirical coverage is measured on the current analysis window, not on the walk-forward calibration sample. It is descriptive and can be noisy for small windows; it is not a guarantee of future coverage. Missing interval evidence remains `None`, not zero. Persistent alert lifecycle is available through a separate append-only event log. Configure the alert path and the number of consecutive distinct runs required to open a distribution-shift alert:

```python
monitor = ModelMonitor(
    "monitoring/model-history.jsonl",
    alert_path="monitoring/model-alert-events.jsonl",
    distribution_shift_runs=3,
)

# Call after each analysis report has been recorded.
monitor.record(report, run_id="daily-2026-12-06")

for alert in monitor.alerts(status="OPEN"):
    print(alert["alert_id"], alert["tag"], alert["rule"])

# Acknowledge without deleting the alert or its event history.
monitor.acknowledge_alert(
    alert_id,
    acknowledged_by="on-call-engineer",
    note="Investigating process change",
)

# Current state and complete lifecycle history:
monitor.alerts()
monitor.alert_events(alert_id=alert_id)
```

The initial rule opens one `PERSISTENT_DISTRIBUTION_SHIFT` alert per tag/operating-mode model after the configured number of consecutive distinct run IDs report `DISTRIBUTION_SHIFT_SUSPECTED`. Repeated evaluations of the same run ID do not advance the streak. An alert remains open until a subsequent recorded run for that model leaves the suspected-shift state; it then transitions to `RECOVERED`. Acknowledgement changes `OPEN` to `ACKNOWLEDGED` but does not suppress recovery tracking. A new shift after recovery opens a new alert episode.

The alert event log stores `OPENED`, `ACKNOWLEDGED` and `RECOVERED` events, while `alerts()` exposes the latest state. Acknowledgement returns `None` for unknown, recovered or already acknowledged alert IDs. Persistence is opt-in. This layer records alert events independently of delivery. Optional webhook adapters and a separate retry worker are documented below; detection itself never sends notifications.

### Notification adapters and retry worker

Detection and alert lifecycle management never perform network requests. Configure vendor-specific adapters separately:

```python
from historecon import (
    ModelMonitor, NotificationDispatcher, NotificationRetryWorker,
    SlackWebhookAdapter, TeamsWebhookAdapter,
)

monitor = ModelMonitor(
    "monitoring/model-history.jsonl",
    alert_path="monitoring/model-alert-events.jsonl",
    distribution_shift_runs=3,
)
dispatcher = NotificationDispatcher(
    adapters=[
        SlackWebhookAdapter("https://hooks.slack.com/services/WORKSPACE/CHANNEL/TOKEN"),
        TeamsWebhookAdapter("https://example.webhook.office.com/workflows/WORKFLOW/trigger"),
    ],
    delivery_path="monitoring/notification-deliveries.jsonl",
    base_retry_seconds=30,
    max_retry_seconds=3600,
    max_attempts=8,
)
worker = NotificationRetryWorker(
    dispatcher,
    event_source=monitor.alert_events,
    poll_interval_seconds=30,
)

# Detection records lifecycle events. It does not send messages.
monitor.record(report, run_id="daily-2026-12-06")

# Run once from a scheduler, or use run_forever in a dedicated worker process.
results = worker.run_once()
# worker.run_forever(stop_event=threading.Event())
```

`SlackWebhookAdapter` formats events as Slack Block Kit messages. `TeamsWebhookAdapter` sends an Adaptive Card payload to a Microsoft Teams Workflows webhook endpoint configured to accept Adaptive Cards. `WebhookAdapter` remains available for generic JSON HTTP endpoints. All adapters use the event ID as an `Idempotency-Key`.

The dispatcher persists delivery attempts, failures, next-attempt timestamps and successful delivery state when `delivery_path` is supplied. Failed requests are retried with exponential backoff, capped by `max_retry_seconds`. `max_attempts` optionally moves exhausted deliveries to `GAVE_UP`; leave it as `None` for unbounded retries. `NotificationRetryWorker.run_once()` is scheduler-friendly; `run_forever()` provides a simple polling loop that can be stopped with a threading.Event-like object.

Delivery is at-least-once, not exactly-once. A receiver should deduplicate by idempotency key because a sender crash after remote acceptance but before local persistence can result in a retry. The retry ledger is append-only JSONL, but does not provide concurrent multi-process coordination, jitter, a dead-letter queue or exactly-once guarantees. Secure webhook URLs and credentials as secrets; do not commit them to source control.

### Delivery health in the dashboard

Pass the dispatcher to the dashboard renderer to include current delivery states, adapter, attempt count, next retry time and last error:

```python
monitor.render_dashboard(
    "reports/model-health.html",
    notification_dispatcher=dispatcher,
)
```

The dashboard reports delivered, failed/retry-scheduled and exhausted deliveries. It is a snapshot of the dispatcher's current ledger, not a live view.

Alert JSONL persistence is append-only but is not safe for concurrent multi-process writers. Retention policies, distributed locking/coordination, scheduled notification delivery and automated remediation are not implemented. For concurrent notification delivery use the optional PostgreSQL store and its claim protocol; never share local JSONL files between writers.

### Model Health Dashboard

Generate a dependency-free, self-contained HTML snapshot from the monitoring history:

```python
from historecon import DashboardConfig, ModelMonitor

monitor = ModelMonitor("monitoring/model-history.jsonl")

# After recording one or more DiagnosticReport objects:
monitor.render_dashboard("reports/model-health.html")

# Or customise screening thresholds:
monitor.render_dashboard(
    "reports/model-health.html",
    config=DashboardConfig(
        calibration_coverage_tolerance=0.05,
        rmse_degradation_ratio=1.5,
        distribution_shift_runs=3,
        recent_runs=10,
    ),
)
```

The dashboard displays model reliability states, recent state transitions, walk-forward RMSE and R-squared trends, empirical prediction-interval coverage versus its target, interval width, and health warnings. It flags low or unavailable calibration, deteriorating RMSE relative to the first run in the displayed history window, and distribution shift that persists across a configurable number of consecutive runs. It also highlights coverage that is approaching the configured lower tolerance boundary.

`render_dashboard(records, output_path=None, config=None)` is also available as a standalone function. The renderer returns the HTML string and optionally writes it to disk. It uses only the Python standard library and embeds its CSS and SVG sparklines; it does not require a web server or JavaScript runtime. The dashboard is a point-in-time report, not a live application. Warning thresholds are screening heuristics and should be tuned to the model's operating context.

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
- Mode-specific baselines require reliable `operating_mode` labels on both current and historical observations; labels are not inferred.
- Load-band baselines require a numeric `operating_load` value with consistent units on both current and historical observations. Missing load is treated as its own unsegmented group; it is never mixed with a numeric load band.
- Load bands do not model within-band trends, time-of-day seasonality or all process transitions.
- Stale detection needs a meaningful expected sampling interval.
- Cross-tag correlation indicates temporal coincidence, not causation.
- Source-specific status mappings must be configured by the user.
- Processing is currently in-memory. Large-scale Spark/Polars adapters and persistence integrations are future work.

## Deployment boundary

PostgreSQL-backed notification dispatchers coordinate competing workers through per-delivery transaction locks and fresh database state. Configure stable adapter IDs and use the database event source directly. Delivery remains at-least-once; use receiver-side idempotency. Alert lifecycle writes still require one writer per stream. Local JSONL persistence is single-process only. See [deployment guide](docs/deployment.md).

## Development

```bash
python -m pip install -e ".[dev,pandas]"
pytest
```

## License

MIT. See [LICENSE](LICENSE).


## Integration and deployment layer

The optional runtime layer adds environment-backed settings, JSON logs, lightweight
worker metrics, a Docker entry point, and PostgreSQL persistence. The core package
still has no mandatory runtime dependencies.

Install PostgreSQL support with:

```bash
pip install "historecon[postgres]"
```

The environment loader validates namespaced `HISTORECON_*` settings:

```python
from historecon import HistoreconSettings, PostgresEventStore

settings = HistoreconSettings.from_env()
if settings.database_url:
    event_store = PostgresEventStore(settings.database_url)
    event_store.initialize()  # run as a deployment migration step
```

Pass the shared store to `AlertManager(event_store=event_store)` and
`NotificationDispatcher(..., delivery_store=event_store)` to persist alert
lifecycle events and notification delivery state in PostgreSQL. Existing JSONL
paths and constructor behaviour remain the default for local deployments.

For container deployments, configure
`HISTORECON_APP_FACTORY=your_package.worker:create_worker`. The factory receives
`HistoreconSettings` and must return a configured `NotificationRetryWorker`.
This keeps application-specific event sources and webhook secrets outside the
generic package. See [the deployment guide](docs/deployment.md) for Docker,
scheduled execution, configuration, and operational considerations.

PostgreSQL integration tests run against a PostgreSQL 16 service in GitHub Actions.
For aggregate metrics on diagnostic runs and incident writes, see the
[operational observability guide](docs/operational-observability.md).

See the [1.0 API compatibility contract](docs/api-compatibility.md) for the
planned supported imports, outputs and storage boundaries.
