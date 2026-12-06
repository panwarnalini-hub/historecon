"""Explainable diagnostics for industrial time-series data."""

from .config import DiagnosticConfig, StatusProfile
from .engine import DiagnosticEngine
from .models import Finding, DiagnosticReport, StatusCategory

__all__ = [
    "DiagnosticConfig",
    "StatusProfile",
    "DiagnosticEngine",
    "Finding",
    "DiagnosticReport",
    "StatusCategory",
]
__version__ = "0.2.0"
