# Incremental incident reconciliation

Finding IDs remain immutable evidence identifiers. Use the separate reconcile_incidents API to maintain stable investigation IDs across overlapping snapshots.

```python
from historecon import reconcile_incidents

state = reconcile_incidents(report.findings, previous_state,
    run_id="snapshot-001", namespace="asset-group-a",
    policy_version="detector-config-v1", complete=True)
```

Persist the returned JSON-compatible state atomically with a single writer or external compare-and-swap. Only mark complete after verifying all requested partitions and detector execution. Incomplete runs leave state unchanged and can be retried. Replaying an identical completed run is idempotent; reusing its ID with different content is rejected. Same-signature overlapping findings retain identity when matching is one-to-one. Ambiguous splits and merges are retained for review rather than silently rewriting history. Disjoint findings receive separate IDs. Earlier late evidence can extend an incident without changing its ID. Supported intervals remain separate; no continuous fault is inferred. Absence never proves recovery, even in a complete run. Explicit recovery, retention/compaction, distributed transactions and workflow integration are caller responsibilities. Policy version must change when detector configuration or source semantics change. State grows with processed runs and evidence; this is a bounded-comparison reference implementation, not a fleet database.
