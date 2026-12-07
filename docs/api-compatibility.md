# Historecon 1.0 API compatibility contract

This is the compatibility policy for Historecon 1.0. It applies to the documented
Python API and output contracts, not to diagnostic accuracy or production
suitability. Earlier 0.x and release-candidate builds do not carry this guarantee. No new runtime dependency is required for these imports.

## Supported Python entry points

| Path | Supported surface |
| --- | --- |
| `historecon` | The names listed in the package's `__all__`, plus `__version__`. |
| `historecon.batch` | `BatchPartition`, `BatchLimits`, `PartitionInput`, `PartitionRejected`, `JsonDirectoryCheckpoint`, `run_batch`. |
| `historecon.lifecycle` | `IncidentDecision`, `IncidentService`, `SQLiteIncidentStore`, `ConcurrentUpdate`, `apply_decision`, `reconcile_lifecycle`. |
| `historecon.validation` | `EvaluationWindow`, `LabelledIncident`, `evaluate_incidents`. |
| `historecon.playbooks` | `PlaybookRule`, `EquipmentContext`, `InvestigationPlaybook`, `apply_playbook`. |
| `historecon.operating_context` | `OperatingContextPolicy`, `annotate_operating_context`. |
| `historecon.observability` | `WorkerMetrics`, `JsonLogFormatter`, `configure_logging`. |

Documented legacy import paths remain available; this audit does not rename,
remove or move existing entry points. Underscore-prefixed helpers, internal
imports, benchmark fixture internals and unversioned metadata are not a frozen
contract. When adopting a non-listed extension, pin and test the exact version.

## Outputs and storage

- The versioned batch report distinguishes execution completeness from detector
  eligibility. Consumers must not reconcile a partial batch as a complete scan.
  See [batch execution](production-batch.md).
- The incident decision API and reconciliation snapshot are distinct from model
  alert notification storage. Implement the documented compare-and-swap contract
  for custom stores; do not depend on private SQLite tables. Back up persistent
  state and rehearse upgrades on a copy. See [incident lifecycle](incident-lifecycle.md).
- Consumers of `DiagnosticReport` and `Finding.to_dict()` should allow additive fields and
  unfamiliar diagnostic values; do not depend on dictionary key order, exception
  wording, workflow logs or exact detector scores across versions.
- Treat finding IDs, incident IDs, manifest hashes and source snapshot IDs as
  opaque values. Keep the engine policy version explicit when comparing two runs.
- Unknown persisted schema versions must not be silently coerced or overwritten.
  A breaking format change requires a new schema version with documented migration
  or explicit incompatibility; a library version and a schema version are not interchangeable.

After 1.0, removing a supported import, changing required parameters, or changing
a documented output incompatibly requires a major release. Additive optional
parameters and fields may ship in minor releases. Bug fixes may change diagnostic
results without changing API shape; validate representative data before adoption.
This is not a guarantee of operational accuracy, throughput or integration
approval for any installation.
