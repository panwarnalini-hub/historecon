# Model input quality safeguards

Opt in with:

```python
from historecon.model_quality import ModelQualityPolicy
report = engine.analyze(current, baseline_data=historical,
    model_quality=ModelQualityPolicy())
```

The gate requires explicit boolean provenance during normalization (invalid or missing provenance raises an input error). It checks all supplied tags in both windows, unique timestamps, explicit good numeric observations, minimum sample counts, known mode, finite supplied load and strictly earlier reference timestamps. By default all rows must be good and recorded; all supplied tags must pass. The gate abstains from historical baseline, load regression, adaptive, contextual, multivariate and temporal pattern analysis if any tag fails. Core and quality findings remain available. No rows are silently removed or reconnected. See report.summary["model_quality"] for reasons. A lower good fraction is an explicit exploratory choice; missing status and duplicates always block. Interpolated opt-in does not override individual detector settings. The fraction measures supplied rows, not completeness or expected cadence. Model-specific eligibility, reference representativeness, calibration, and independent validation remain necessary. Scope the input batch to a verified model group to avoid unrelated tags causing abstention. Default behavior is unchanged without the policy.
