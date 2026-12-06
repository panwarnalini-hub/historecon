from .config import DiagnosticConfig
from .models import StatusCategory


def classify_status(status, config: DiagnosticConfig) -> StatusCategory:
    if status is None or not str(status).strip():
        return StatusCategory.NOT_PROVIDED
    raw = str(status).strip().casefold()
    if raw in config.good_statuses:
        return StatusCategory.GOOD
    if raw in config.bad_statuses:
        return StatusCategory.BAD_QUALITY
    if raw in config.questionable_statuses:
        return StatusCategory.QUESTIONABLE_QUALITY
    if raw in config.communication_statuses:
        return StatusCategory.COMMUNICATION_FAILURE
    if raw in config.equipment_statuses:
        return StatusCategory.EQUIPMENT_FAILURE
    if raw in config.access_statuses:
        return StatusCategory.ACCESS_OR_CONFIGURATION
    return StatusCategory.UNKNOWN
