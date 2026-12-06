# Adaptive sensor health: initial screening

Development feature; not included in v0.3.0. No extra dependencies.

```python
from historecon import DiagnosticEngine, SensorHealthConfig, AvevaPIProfile

report = DiagnosticEngine().analyze(
    observations,
    sensor_health=SensorHealthConfig(
        expected_interval_seconds=3600,
        flatline_seconds=86400,
        flatline_tolerance=0.0,
    ),
    investigation_profile=AvevaPIProfile(),
)
print(report.summary["sensor_health_eligibility"])
for finding in report.findings:
    print(finding.to_dict())
```

Mark interpolated observations explicitly with `is_recorded=False`. The legacy input API defaults this field to True; do not omit it for sampled historian data.

The opt-in mode replaces legacy bounded status findings and overlapping correlation windows with cadence-aware sampled runs. It retains other legacy diagnostics. A run splits on a good/unknown status, ambiguous duplicate timestamp, or interval exceeding expected cadence times the gap factor. Persistent means at least the configured number of bad samples, not uninterrupted physical failure. Onset and recovery are reported as sampled brackets where available. Last-good numeric recorded values are from supplied current-window data only.

Cross-tag incidents group identical bad timestamp sequences, not partial overlaps. Individual tag findings are retained for traceability. Shared cause is unverified. The implementation does not yet infer dependency graphs.

Interpolated flatlines require explicitly good finite numeric values, minimum duration and sample count, sufficient estimated numeric coverage, and a configured tolerance. Flatline is an investigation candidate, never a physical sensor diagnosis. Coverage is a cadence-based estimate within each tag's observed window, not completeness relative to a requested query window. Mixed provenance and missing or ambiguous samples break flatline runs. The recorded-flatline eligibility flag is a preliminary count/configuration check, not proof that a valid run exists.

Defaults are exploratory screening settings, not approved process limits. Use the actual sampling cadence and engineering context. Existing recorded-value and baseline methods retain their previous semantics. Adaptive historical thresholds, change-point detection, drift detection and verified cross-sensor modelling are planned separately; this increment does not implement them.

Use synthetic data for public examples. No external services or LLMs are involved.
