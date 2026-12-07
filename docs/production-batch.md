# Production batch execution

The sequential reference runner isolates complete independent tag groups, with explicit half-open current/reference windows and immutable snapshot IDs. It is intentionally vendor-neutral. Do not split a dependency group across partitions: no cross-partition correlation, multivariate modelling or incident consolidation is performed. Repeated time windows for the same tags use separate run IDs, not separate partitions in one run.

```python
from historecon.batch import BatchPartition, PartitionInput, BatchLimits, JsonDirectoryCheckpoint, run_batch

def loader(partition):
    # Your approved source adapter must exhaust pages, verify completeness,
    # and return immutable snapshot identifiers; no silent truncation.
    return PartitionInput(fetch_rows(partition), True, partition.snapshot_id)

result = run_batch(partitions, loader, JsonDirectoryCheckpoint("checkpoints"),
                   run_id="snapshot-001", policy_version="engine-and-config-v1",
                   limits=BatchLimits())
```

Supply explicit boolean is_recorded on every row. Input limits are enforced during iterable consumption; missing tags, out-of-window observations, incomplete extraction and unexpected reference data fail the partition. Reference windows must precede current windows. All requested tags must have at least one observation in each declared window; this conservative runner does not evaluate absent-tag freshness. Use direct engine APIs for that case. Successful partitions are persisted individually, with a manifest and payload checksum. Reuse the same run ID, exact manifest, limits and policy version to resume; failed partitions retry, successful ones are read from checkpoints. Policy version is caller-controlled and must identify code, detector options and configuration. Snapshot IDs must identify immutable source content. Neither is independently verified by the runner. Supply engine_factory/options_factory per partition if needed; keep all model dependencies in that group.

The runner returns compact partition outcomes instead of collecting all findings on the driver. Read partition results from the checkpoint store when needed. Check execution_complete and each detector's eligibility before any incident reconciliation; completion does not mean every requested detector ran successfully or that no incident exists. Counts and serialized output limits are not hard memory or CPU limits, and model execution can still exhaust resources before output checks. For untrusted workloads use isolated processes and platform quotas. The built-in JSON checkpoint uses atomic file replacement with a single writer; it is not a distributed transaction store, authenticated storage or a crash-durable directory journal. Use external locking and approved durable storage for multiple workers. Custom checkpoint implementations must provide load(run_id, partition_id) and atomic save(run_id, partition_id, record). No source credentials or raw exceptions are persisted. Parallel execution, distributed orchestration, global group dependency validation, source pagination and process resource limits are integration responsibilities. No actual industrial capacity claim is made.
