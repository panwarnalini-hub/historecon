# Diagnostic incident lifecycle

Diagnostic incidents are separate from existing model-health notification alerts. The lifecycle extends reconciliation without changing finding IDs or model alert APIs.

```python
from historecon.lifecycle import IncidentService, SQLiteIncidentStore, IncidentDecision

service = IncidentService(SQLiteIncidentStore("incidents.db"), "asset-scope", "policy-v1")
revision, state = service.ingest(report.findings, run_id="snapshot-1", complete=True)
revision, state = service.decide(IncidentDecision(
    event_id="review-1", incident_id=state["incidents"][0]["incident_id"],
    target_status="ACKNOWLEDGED", actor="engineer-id",
    occurred_at="2025-01-02T12:00:00Z", reason="Assigned for investigation"))
```

Only pass complete=True after verifying source coverage and relevant detector eligibility. Empty or incomplete snapshots never establish recovery. OPEN can be acknowledged, reviewed, confirmed or dismissed. ACKNOWLEDGED and UNDER_REVIEW can be adjudicated; CONFIRMED can be recovered or reviewed again. Closed incidents can only return to UNDER_REVIEW by explicit decision. Confirmation, dismissal and recovery require evidence references, not raw evidence or credentials. Recovery requires a timezone-aware observation time strictly later than the last supported finding and no later than the decision time. The caller is responsible for verifying evidence, permissions and actor identity. Decisions are auditable statements, not independently verified physical truth. New supporting findings on closed incidents generate review flags rather than silently reopening them. Disjoint recurrence remains a separate incident under the reconciliation rules; automatic recurrence linkage is not provided.

The SQLite store persists the reconciliation state and decision events atomically with optimistic revision checks, checksum validation and restart support. The append-only decision history is a logical API contract, not a tamper-proof external audit ledger. A caller with database access can modify it. Handle ConcurrentUpdate by reloading and reconsidering the intended operation; do not overwrite blindly. A custom distributed store must implement load(scope) returning (revision,state) and transactional save(scope,expected_revision,state) returning the new revision. SQLite is a local reference store, not a distributed service; the existing PostgreSQL model-alert store is unchanged. Full-state persistence has linear state-size costs and no retention policy yet. Protect incident metadata with access controls, backups and storage encryption as appropriate. No production authorization, notifications or automatic equipment actions are provided by this module.
