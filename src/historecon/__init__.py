"""Explainable diagnostics for industrial time-series data."""

from .config import DiagnosticConfig
from .engine import DiagnosticEngine
from .models import Finding, DiagnosticReport, StatusCategory

__all__ = [
    "DiagnosticConfig",
    "DiagnosticEngine",
    "Finding",
    "DiagnosticReport",
    "StatusCategory",
]
__version__ = "0.1.0"
