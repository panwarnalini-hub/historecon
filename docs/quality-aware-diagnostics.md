# Quality-aware core diagnostics

Core numeric rules now exclude explicitly bad, questionable and unknown status values. Invalid numeric values, duplicate timestamps and changes between recorded and non-recorded provenance break numeric segments. Duplicate timestamps are conservatively excluded from core numeric analysis rather than arbitrarily choosing a record. Status-event and stale-gap diagnostics retain the original observations.

Pass actual boolean `is_recorded` values. Compatibility mode preserves the legacy recorded=True default for missing provenance; this is an assumption, not verified source evidence. Ambiguous supplied values are rejected. Strict provenance mode rejects missing provenance in both current and baseline inputs. To require explicit provenance and verified good status for core numeric diagnostics, use:

```python
from historecon import DiagnosticConfig, DiagnosticEngine
engine = DiagnosticEngine(DiagnosticConfig(
    require_explicit_provenance=True,
    require_good_status=True,
))
```

Missing status remains accepted by core numeric diagnostics in compatibility mode. This change addresses core rules only; optional models and sampled-health analysis have their own eligibility policies and require separate review. Explicitly label source provenance, configure status mappings and validate findings with domain experts. A possible frozen signal is not proof of instrument failure.
