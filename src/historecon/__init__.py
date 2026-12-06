"""Explainable diagnostics for industrial time-series data."""

from .config import DiagnosticConfig, StatusProfile
from .engine import DiagnosticEngine
from .model_monitor import ModelMonitor
from .alerting import AlertManager
from .notifications import (\n    NotificationDispatcher, NotificationRetryWorker,\n    SlackWebhookAdapter, TeamsWebhookAdapter, WebhookAdapter, WebhookDeliveryError,\n)
from .dashboard import DashboardConfig, render_dashboard
from .models import Finding, DiagnosticReport, StatusCategory

__all__ = [
    "DiagnosticConfig",
    "StatusProfile",
    "DiagnosticEngine",
    "ModelMonitor",
    "AlertManager",
    "NotificationDispatcher",\n    "NotificationRetryWorker",\n    "SlackWebhookAdapter",\n    "TeamsWebhookAdapter",
    "WebhookAdapter",
    "WebhookDeliveryError",
    "DashboardConfig",
    "render_dashboard",
    "Finding",
    "DiagnosticReport",
    "StatusCategory",
]
__version__ = "0.2.0"
