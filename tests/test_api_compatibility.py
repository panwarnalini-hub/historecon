"""Contract smoke tests for the proposed 1.0 import and integration surface."""
from importlib import import_module
from inspect import Parameter, signature

import historecon


ROOT_NAMES = frozenset("""
DiagnosticConfig StatusProfile DiagnosticEngine ModelMonitor AlertManager
NotificationDispatcher NotificationRetryWorker SlackWebhookAdapter
TeamsWebhookAdapter WebhookAdapter WebhookDeliveryError HistoreconSettings
JsonLogFormatter WorkerMetrics configure_logging PostgresEventStore
DashboardConfig render_dashboard AvevaPIProfile TagContext InvestigationHypothesis
InvestigationProfile SensorHealthConfig AdaptiveConfig ContextualConfig
MultivariateConfig PatternConfig AssessmentConfig ConsolidationConfig
reconcile_incidents Finding DiagnosticReport StatusCategory
""".split())

SUBMODULE_NAMES = {
    "batch": ("BatchPartition", "BatchLimits", "PartitionInput", "PartitionRejected",
              "JsonDirectoryCheckpoint", "run_batch"),
    "lifecycle": ("IncidentDecision", "IncidentService", "SQLiteIncidentStore",
                  "ConcurrentUpdate", "apply_decision", "reconcile_lifecycle"),
    "validation": ("EvaluationWindow", "LabelledIncident", "evaluate_incidents"),
    "playbooks": ("PlaybookRule", "EquipmentContext", "InvestigationPlaybook", "apply_playbook"),
    "operating_context": ("OperatingContextPolicy", "annotate_operating_context"),
    "observability": ("WorkerMetrics", "JsonLogFormatter", "configure_logging"),
}


def test_documented_names_can_be_imported_without_optional_dependencies():
    assert ROOT_NAMES <= set(historecon.__all__)
    names = {name: getattr(historecon, name) for name in ROOT_NAMES}
    assert all(callable(value) for value in names.values())
    for path, symbols in SUBMODULE_NAMES.items():
        module = import_module(f"historecon.{path}")
        assert all(callable(getattr(module, name)) for name in symbols)
    assert historecon.__version__


def test_existing_batch_and_lifecycle_call_forms_stay_compatible():
    from historecon.batch import run_batch
    from historecon.lifecycle import IncidentService

    batch = signature(run_batch)
    batch.bind([], object(), object(), run_id="snapshot", policy_version="v1")
    for key in ("run_id", "policy_version"):
        assert batch.parameters[key].kind == Parameter.KEYWORD_ONLY
        assert batch.parameters[key].default is Parameter.empty
    service = signature(IncidentService)
    service.bind(object(), "scope", "v1")
    assert service.parameters["metrics"].default is None
    signature(IncidentService.ingest).bind(object(), [], run_id="snapshot")
    signature(IncidentService.decide).bind(object(), object())


def test_core_report_preserves_the_public_fields():
    report = historecon.DiagnosticEngine().analyze([])
    assert report.observations_analyzed == report.tags_analyzed == 0
    assert report.findings == []
    assert isinstance(report.summary, dict)
