# Observe batch execution and incident persistence

Batch execution and incident persistence can share an optional, dependency-free
collector. This does not enable logging, install an exporter, change diagnostic
outputs or change whether a write is committed.

```python
from historecon.batch import run_batch
from historecon.lifecycle import IncidentService
from historecon.observability import WorkerMetrics

metrics = WorkerMetrics()
report = run_batch(
    partitions, loader, checkpoint,
    run_id="public-example", policy_version="v1", metrics=metrics,
)
service = IncidentService(store, "demo-scope", "v1", metrics=metrics)
# Only ingest as complete after verifying both coverage and detector eligibility.
# service.ingest(findings, run_id="public-example", complete=eligibility_verified)
snapshot = metrics.snapshot()
```

| Counter prefix | Outcomes |
| --- | --- |
| `batch.run` | `complete`, `incomplete`, `error` |
| `batch.partition` | `succeeded`, `resumed`, `failed` |
| `incident.ingest` | `committed`, `unchanged`, `incomplete`, `conflict`, `error` |
| `incident.decide` | `committed`, `unchanged`, `conflict`, `error` |

The three operation-level prefixes also expose count, total duration, and maximum
duration in seconds. Counters measure attempts, not unique runs or incidents.
In particular, a resumed partition increments `resumed`, not `succeeded`.
Missing counters mean that no such outcome was recorded by the collector.
These metrics carry no tags, run IDs, evidence, actor names, or exception text.
Treat the execution report and incident state separately as sensitive data.

Export snapshots from the hosting process at its own cadence. A collector is
in-memory and resets when the process restarts; it is neither a multi-process
aggregator nor an audit log. A collector failure does not change operation
results. Batch completeness does not tell you whether detectors were eligible
or equipment was healthy. A persistence conflict should trigger a state reload
and reconsideration, not an unconditional overwrite.
