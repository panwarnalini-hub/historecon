# Combined sensor-health assessments (development)

This opt-in layer combines findings already produced by enabled detectors. It does not run detectors automatically, change their findings, or establish root cause.

```python
from historecon import (
    DiagnosticEngine, AdaptiveConfig, SensorHealthConfig,
    ContextualConfig, MultivariateConfig, PatternConfig, AssessmentConfig, TagContext,
)

sampling = AdaptiveConfig(expected_interval_seconds=3600)
report = DiagnosticEngine().analyze(
    current_observations,
    baseline_data=historical_observations,
    sensor_health=SensorHealthConfig(),
    adaptive=sampling,
    contextual=ContextualConfig(
        sampling=sampling,
        relationships=(("SYNTHETIC_TEMP", ("SYNTHETIC_CURRENT",)),),
    ),
    multivariate=MultivariateConfig(
        sampling=sampling,
        groups=(("SYNTHETIC_TEMP", "SYNTHETIC_CURRENT"),),
    ),
    patterns=PatternConfig(sampling=sampling, tags=("SYNTHETIC_TEMP",)),
    assessment=AssessmentConfig(),
    assessment_context={"SYNTHETIC_TEMP": TagContext(process_running=True)},
)
print(report.summary["sensor_health_assessments"])
```

The example assumes optional ML and patterns dependencies are installed. Add the statistics extra and set change_backend="pelt" on AdaptiveConfig for PELT findings. Only supply verified metadata; the example is synthetic. The separate assessment_context mapping is optional and defaults to the source-profile tag_context when provided.

## Rules

- SUSPECTED_FROZEN_SENSOR: overlapping low-variability and contextual residual findings for the same target.
- CORROBORATED_SUSTAINED_DEVIATION: overlapping sustained statistical deviation and contextual residual findings for the same target.
- CORROBORATED_MULTIVARIATE_ANOMALY: PCA and Isolation Forest findings for the same group.
- OPERATING_PATTERN_CHANGE: PELT and temporal pattern findings for the same tag.
- SHARED_DATA_QUALITY_INVESTIGATION: a correlated multi-tag quality finding; common interface metadata may provide an investigation lead.

The first four rules require matching provenance and context keys and direct overlap. Missing context qualifies the conclusion; it is not evidence of matched physical operating conditions. Legacy findings without explicit compatible context cannot be fused. Contextual predictors remain dependency tags, not presumed faulty sensors. Assessments retain raw finding IDs and use the actual intersection of finding windows, never a transitive union. Identical rule/scope/intersection/context assessments are deduplicated. Related methods such as EWMA and CUSUM count as one family. Families are not statistically independent.

The layer checks overlapping quality/staleness findings, bad or missing numeric measurements, duplicate timestamps, incompatible provenance and caller-supplied mapping/acquisition problems. A stopped process conflicts with a suspected frozen sensor; compression and missing running state qualify it. Metadata is caller-supplied and assumed applicable to the assessed window. It cannot establish continuous operating state. Conflicts lower investigation priority, and original findings remain available. Shared quality investigations have high triage priority, not high physical-fault confidence.

Assessment status is CORROBORATED, QUALIFIED_CORROBORATION, EVIDENCE_CONFLICT or INVESTIGATE_SOURCE_QUALITY. These are heuristic investigation labels, not probabilities, safety decisions, or confirmed diagnoses. No assessment does not mean healthy: the enabled detectors may lack evidence or matching support. Individual findings remain authoritative for their own eligibility and limitations.

Comparison and output budgets cause explicit WORK_BUDGET_EXCEEDED abstention with no partial assessments. This layer adds no mandatory dependency, does not automatically dispatch alerts, and does not persist assessment lifecycles. Live validation and algorithm benchmarking remain necessary.
