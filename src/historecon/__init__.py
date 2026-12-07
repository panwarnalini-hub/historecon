"""Explainable diagnostics for industrial time-series data."""

from .config import DiagnosticConfig, StatusProfile
from .engine import DiagnosticEngine
from .model_monitor import ModelMonitor
from .alerting import AlertManager
from .notifications import (
    NotificationDispatcher, NotificationRetryWorker,
    SlackWebhookAdapter, TeamsWebhookAdapter, WebhookAdapter, WebhookDeliveryError,
)
from .dashboard import DashboardConfig, render_dashboard
from .settings import HistoreconSettings
from .observability import JsonLogFormatter, WorkerMetrics, configure_logging
from .postgres_store import PostgresEventStore
from .intelligence import AvevaPIProfile, TagContext, InvestigationHypothesis, InvestigationProfile
from .sensor_health import SensorHealthConfig
from .adaptive import AdaptiveConfig
from .contextual import ContextualConfig
from .multivariate import MultivariateConfig
from .patterns import PatternConfig
from .assessment import AssessmentConfig
from .consolidation import ConsolidationConfig
from .reconciliation import reconcile_incidents
from .models import Finding, DiagnosticReport, StatusCategory

__all__ = [
    "DiagnosticConfig",
    "StatusProfile",
    "DiagnosticEngine",
    "ModelMonitor",
    "AlertManager",
    "NotificationDispatcher",
    "NotificationRetryWorker",
    "SlackWebhookAdapter",
    "TeamsWebhookAdapter",
    "WebhookAdapter",
    "WebhookDeliveryError",
    "HistoreconSettings",
    "JsonLogFormatter",
    "WorkerMetrics",
    "configure_logging",
    "PostgresEventStore",
    "DashboardConfig",
    "render_dashboard",
    "AvevaPIProfile",
    "TagContext",
    "InvestigationHypothesis",
    "InvestigationProfile",
    "SensorHealthConfig",
    "AdaptiveConfig",
    "ContextualConfig",
    "MultivariateConfig",
    "PatternConfig",
    "AssessmentConfig",
    "ConsolidationConfig",
    "reconcile_incidents",
    "Finding",
    "DiagnosticReport",
    "StatusCategory",
]
__version__ = "1.0.0rc1"
