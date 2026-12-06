from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


class StatusCategory(str, Enum):
    GOOD = "GOOD"
    BAD_QUALITY = "BAD_QUALITY"
    QUESTIONABLE_QUALITY = "QUESTIONABLE_QUALITY"
    COMMUNICATION_FAILURE = "COMMUNICATION_FAILURE"
    EQUIPMENT_FAILURE = "EQUIPMENT_FAILURE"
    ACCESS_OR_CONFIGURATION = "ACCESS_OR_CONFIGURATION"
    UNKNOWN = "UNKNOWN"
    NOT_PROVIDED = "NOT_PROVIDED"


@dataclass(frozen=True)
class NormalizedObservation:
    tag: str
    timestamp: datetime
    value: Any = None
    status: Optional[str] = None
    sampling_interval_seconds: Optional[float] = None
    engineering_min: Optional[float] = None
    engineering_max: Optional[float] = None
    source: Optional[str] = None
    is_recorded: bool = True
    operating_mode: Optional[str] = None
    operating_load: Optional[float] = None


@dataclass
class Finding:
    diagnostic_type: str
    severity: str
    affected_tags: Tuple[str, ...]
    first_observed: datetime
    last_observed: datetime
    evidence: Dict[str, Any]
    confidence: str
    suggested_owner: str
    recommended_action: str
    finding_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "diagnostic_type": self.diagnostic_type,
            "severity": self.severity,
            "affected_tags": list(self.affected_tags),
            "first_observed": self.first_observed.isoformat(),
            "last_observed": self.last_observed.isoformat(),
            "evidence": self.evidence,
            "confidence": self.confidence,
            "suggested_owner": self.suggested_owner,
            "recommended_action": self.recommended_action,
        }


@dataclass
class DiagnosticReport:
    findings: List[Finding] = field(default_factory=list)
    observations_analyzed: int = 0
    tags_analyzed: int = 0
    summary: Dict[str, Any] = field(default_factory=dict)
