from datetime import datetime, timezone
from typing import Any, Iterable, List, Mapping
from .models import NormalizedObservation


def _timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        dt = datetime.fromtimestamp(value, tz=timezone.utc)
    elif isinstance(value, str):
        text = value.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
    else:
        raise TypeError(f"Unsupported timestamp type: {type(value).__name__}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_observations(data: Any, *, require_explicit_provenance: bool = False) -> List[NormalizedObservation]:
    if hasattr(data, "to_dict") and data.__class__.__module__.startswith("pandas"):
        records = data.to_dict(orient="records")
    else:
        records = data
    if not isinstance(records, Iterable):
        raise TypeError("Input must be an iterable of mappings or a Pandas DataFrame")
    result = []
    for index, row in enumerate(records):
        if not isinstance(row, Mapping):
            if hasattr(row, "__dict__"):
                row = vars(row)
            else:
                raise TypeError(f"Observation at index {index} must be a mapping or record")
        if "tag" not in row or "timestamp" not in row:
            raise ValueError(f"Observation at index {index} requires 'tag' and 'timestamp'")
        mode = row.get("operating_mode")
        result.append(NormalizedObservation(
            tag=str(row["tag"]),
            timestamp=_timestamp(row["timestamp"]),
            value=row.get("value"),
            status=None if row.get("status") is None else str(row.get("status")),
            sampling_interval_seconds=_optional_float(row.get("sampling_interval_seconds")),
            engineering_min=_optional_float(row.get("engineering_min")),
            engineering_max=_optional_float(row.get("engineering_max")),
            source=None if row.get("source") is None else str(row.get("source")),
            is_recorded=_recorded(row, index, require_explicit_provenance),
            operating_mode=None if mode is None or str(mode).strip() == "" else str(mode).strip(),
            operating_load=_optional_float(row.get("operating_load")),
        ))
    result.sort(key=lambda x: (x.tag, x.timestamp))
    return result


def _optional_float(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _recorded(row, index, required):
    if "is_recorded" not in row:
        if required:
            raise ValueError(f"Observation at index {index} requires explicit is_recorded")
        return True  # Legacy compatibility; strict mode requires explicit provenance.
    value = row["is_recorded"]
    if type(value) is not bool:
        raise ValueError(f"Observation at index {index}: is_recorded must be a boolean")
    return value
