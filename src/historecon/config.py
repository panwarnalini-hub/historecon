from dataclasses import dataclass, field
from typing import FrozenSet, Optional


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
    stale_after_seconds: Optional[float] = None
    frozen_after_seconds: Optional[float] = None
    frozen_min_points: int = 4
    frozen_tolerance: float = 0.0
    noisy_min_points: int = 5
    noisy_stddev_threshold: Optional[float] = None
    rate_of_change_threshold: Optional[float] = None
    correlation_window_seconds: float = 300.0
    range_violation_severity: str = "high"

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
        if self.correlation_window_seconds < 0:
            raise ValueError("correlation_window_seconds cannot be negative")
