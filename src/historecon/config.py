from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Optional

from .models import StatusCategory


@dataclass
class StatusProfile:
    """Named, explicit mapping of source labels to Historecon status categories."""

    name: str
    mappings: Dict[str, StatusCategory] = field(default_factory=dict)
    owner_overrides: Dict[str, str] = field(default_factory=dict)
    action_overrides: Dict[str, str] = field(default_factory=dict)
    severity_overrides: Dict[str, str] = field(default_factory=dict)

    def __post_init__(self):
        if not self.name or not self.name.strip():
            raise ValueError("StatusProfile name cannot be empty")
        normalized = {}
        for label, category in self.mappings.items():
            key = str(label).strip().casefold()
            if not key:
                raise ValueError("Status profile labels cannot be empty")
            try:
                normalized[key] = category if isinstance(category, StatusCategory) else StatusCategory(str(category).upper())
            except ValueError as exc:
                raise ValueError("Unsupported status category for {!r}".format(label)) from exc
        self.mappings = normalized
        self.owner_overrides = {str(k).strip().upper(): str(v) for k, v in self.owner_overrides.items()}
        self.action_overrides = {str(k).strip().upper(): str(v) for k, v in self.action_overrides.items()}
        self.severity_overrides = {str(k).strip().upper(): str(v) for k, v in self.severity_overrides.items()}


@dataclass
class DiagnosticConfig:
    """Configuration for source-specific status semantics and diagnostic thresholds."""

    good_statuses: FrozenSet[str] = field(default_factory=lambda: frozenset({"good"}))
    bad_statuses: FrozenSet[str] = field(
        default_factory=lambda: frozenset({"bad", "bad input", "bad quality", "bad_quality"})
    )
    questionable_statuses: FrozenSet[str] = field(
        default_factory=lambda: frozenset({"doubtful", "questionable"})
    )
    communication_statuses: FrozenSet[str] = field(
        default_factory=lambda: frozenset({"comm fail", "not connect", "i/o timeout"})
    )
    equipment_statuses: FrozenSet[str] = field(default_factory=lambda: frozenset({"equip fail"}))
    access_statuses: FrozenSet[str] = field(
        default_factory=lambda: frozenset({"accessdenied", "access denied"})
    )
    status_profile: Optional[StatusProfile] = None
    incident_gap_seconds: float = 300.0
    stale_after_seconds: Optional[float] = None
    frozen_after_seconds: Optional[float] = None
    frozen_min_points: int = 4
    frozen_tolerance: float = 0.0
    noisy_min_points: int = 5
    noisy_stddev_threshold: Optional[float] = None
    rate_of_change_threshold: Optional[float] = None
    correlation_window_seconds: float = 300.0
    baseline_min_points: int = 20
    baseline_z_threshold: float = 3.5
    baseline_min_deviation: float = 0.0
    baseline_zero_spread_tolerance: float = 0.0
    baseline_incident_gap_seconds: float = 300.0
    baseline_load_band_width: Optional[float] = 5.0
    baseline_regression_enabled: bool = False
    baseline_regression_min_points: int = 30
    baseline_regression_z_threshold: float = 3.5
    baseline_regression_min_deviation: float = 0.0
    baseline_regression_zero_spread_tolerance: float = 0.0
    baseline_regression_nonlinear_improvement: float = 0.15
    baseline_regression_min_r_squared: float = 0.5
    baseline_regression_variance_ratio_threshold: float = 3.0
    baseline_regression_prediction_interval_coverage: float = 0.95
    baseline_regression_interval_min_points: int = 20
    baseline_regression_shift_min_points: int = 5
    baseline_regression_shift_z_threshold: float = 3.5
    range_violation_severity: str = "high"

    require_explicit_provenance: bool = False
    require_good_status: bool = False

    def __post_init__(self):
        for name in (
            "good_statuses", "bad_statuses", "questionable_statuses",
            "communication_statuses", "equipment_statuses", "access_statuses"
        ):
            values = getattr(self, name)
            setattr(self, name, frozenset(str(v).strip().casefold() for v in values))
        if self.frozen_min_points < 2:
            raise ValueError("frozen_min_points must be at least 2")
        if self.noisy_min_points < 2:
            raise ValueError("noisy_min_points must be at least 2")
        if self.incident_gap_seconds < 0:
            raise ValueError("incident_gap_seconds cannot be negative")
        if self.correlation_window_seconds < 0:
            raise ValueError("correlation_window_seconds cannot be negative")
        if self.baseline_min_points < 2:
            raise ValueError("baseline_min_points must be at least 2")
        if self.baseline_z_threshold <= 0:
            raise ValueError("baseline_z_threshold must be positive")
        if self.baseline_min_deviation < 0 or self.baseline_zero_spread_tolerance < 0:
            raise ValueError("baseline deviation tolerances cannot be negative")
        if self.baseline_incident_gap_seconds < 0:
            raise ValueError("baseline_incident_gap_seconds cannot be negative")
        if self.baseline_load_band_width is not None and self.baseline_load_band_width <= 0:
            raise ValueError("baseline_load_band_width must be positive or None")
        if self.baseline_regression_min_points < 3:
            raise ValueError("baseline_regression_min_points must be at least 3")
        if self.baseline_regression_z_threshold <= 0:
            raise ValueError("baseline_regression_z_threshold must be positive")
        if self.baseline_regression_min_deviation < 0 or self.baseline_regression_zero_spread_tolerance < 0:
            raise ValueError("regression deviation tolerances cannot be negative")
        if not 0 <= self.baseline_regression_nonlinear_improvement < 1:
            raise ValueError("baseline_regression_nonlinear_improvement must be in [0, 1)")
        if not -1 <= self.baseline_regression_min_r_squared <= 1:
            raise ValueError("baseline_regression_min_r_squared must be in [-1, 1]")
        if self.baseline_regression_variance_ratio_threshold <= 1:
            raise ValueError("baseline_regression_variance_ratio_threshold must be greater than 1")
        if not 0.5 < self.baseline_regression_prediction_interval_coverage < 1:
            raise ValueError("baseline_regression_prediction_interval_coverage must be between 0.5 and 1")
        if self.baseline_regression_interval_min_points < 5:
            raise ValueError("baseline_regression_interval_min_points must be at least 5")
        if self.baseline_regression_shift_min_points < 3:
            raise ValueError("baseline_regression_shift_min_points must be at least 3")
        if self.baseline_regression_shift_z_threshold <= 0:
            raise ValueError("baseline_regression_shift_z_threshold must be positive")
