"""Persistent, deduplicated model-health alert lifecycle."""

from datetime import datetime, timezone
import json
import os
import uuid


class AlertManager:
    """Maintain alert state and an append-only event log.

    Alerts are deduplicated by model identity and rule. Acknowledgement is a
    state transition, not a deletion; recovery closes an active or acknowledged
    alert while retaining its full event history.
    """

    def __init__(self, event_path=None, distribution_shift_runs=3, event_store=None):
        if distribution_shift_runs < 1:
            raise ValueError("distribution_shift_runs must be >= 1")
        self.event_path = os.fspath(event_path) if event_path is not None else None
        self.distribution_shift_runs = int(distribution_shift_runs)
        self.event_store = event_store
        self._events = self._load_events()
        self._alerts = {}
        self._rebuild()

    def evaluate(self, snapshots, history):
        """Evaluate current snapshots and append alert lifecycle events."""
        created = []
        current_keys = set()
        for snapshot in snapshots:
            key = snapshot.get("model_key")
            if not key:
                continue
            current_keys.add(key)
            model_history = [row for row in history if row.get("model_key") == key]
            streak = _consecutive_shift_runs(model_history)
            alert_key = _alert_key(key, "PERSISTENT_DISTRIBUTION_SHIFT")
            active = self._alerts.get(alert_key)
            if streak >= self.distribution_shift_runs:
                if active is None or active["status"] == "RECOVERED":
                    created.append(self._emit(
                        "OPENED", alert_key, key, snapshot,
                        details={
                            "rule": "PERSISTENT_DISTRIBUTION_SHIFT",
                            "consecutive_runs": streak,
                            "threshold_runs": self.distribution_shift_runs,
                            "reliability_status": snapshot.get("reliability_status"),
                        },
                    ))
            elif active is not None and active["status"] in ("OPEN", "ACKNOWLEDGED"):
                if snapshot.get("reliability_status") != "DISTRIBUTION_SHIFT_SUSPECTED":
                    created.append(self._emit(
                        "RECOVERED", alert_key, key, snapshot,
                        details={
                            "recovered_from": active["status"],
                            "reliability_status": snapshot.get("reliability_status"),
                        },
                    ))
        return created

    def acknowledge(self, alert_id, acknowledged_by=None, note=None, acknowledged_at=None):
        """Acknowledge an open alert. Returns the new event or None if not open."""
        alert = self._find_alert(alert_id)
        if alert is None or alert["status"] != "OPEN":
            return None
        return self._emit(
            "ACKNOWLEDGED", alert["alert_key"], alert["model_key"],
            {"tag": alert.get("tag"), "operating_mode_key": alert.get("operating_mode_key"),
             "run_id": alert.get("last_run_id"), "recorded_at": _timestamp(acknowledged_at)},
            details={"acknowledged_by": acknowledged_by, "note": note},
            event_time=_timestamp(acknowledged_at),
        )

    def alerts(self, status=None, model_key=None):
        """Return latest alert state, optionally filtered."""
        values = list(self._alerts.values())
        if status is not None:
            values = [item for item in values if item["status"] == status]
        if model_key is not None:
            values = [item for item in values if item["model_key"] == model_key]
        return [dict(item) for item in sorted(values, key=lambda x: x["created_at"])]

    def events(self, alert_id=None):
        """Return immutable lifecycle events in append order."""
        return [dict(item) for item in self._events
                if alert_id is None or item["alert_id"] == alert_id]

    def _find_alert(self, alert_id):
        for alert in self._alerts.values():
            if alert["alert_id"] == alert_id:
                return alert
        return None

    def _emit(self, event_type, alert_key, model_key, snapshot, details=None, event_time=None):
        previous = self._alerts.get(alert_key)
        if event_type == "OPENED":
            alert_id = str(uuid.uuid4())
            created_at = event_time or snapshot.get("recorded_at") or _timestamp(None)
            status = "OPEN"
        else:
            if previous is None:
                return None
            alert_id = previous["alert_id"]
            created_at = previous["created_at"]
            status = "ACKNOWLEDGED" if event_type == "ACKNOWLEDGED" else "RECOVERED"
        event = {
            "event_id": str(uuid.uuid4()),
            "alert_id": alert_id,
            "event_type": event_type,
            "alert_key": alert_key,
            "model_key": model_key,
            "tag": snapshot.get("tag"),
            "operating_mode_key": snapshot.get("operating_mode_key"),
            "run_id": snapshot.get("run_id"),
            "occurred_at": event_time or snapshot.get("recorded_at") or _timestamp(None),
            "details": details or {},
        }
        self._events.append(event)
        if status == "RECOVERED":
            state = dict(previous)
            state.update({
                "status": "RECOVERED",
                "recovered_at": event["occurred_at"],
                "last_event_id": event["event_id"],
                "last_run_id": snapshot.get("run_id"),
            })
        elif event_type == "ACKNOWLEDGED":
            state = dict(previous)
            state.update({
                "status": "ACKNOWLEDGED",
                "acknowledged_at": event["occurred_at"],
                "acknowledged_by": (details or {}).get("acknowledged_by"),
                "acknowledgement_note": (details or {}).get("note"),
                "last_event_id": event["event_id"],
            })
        else:
            state = {
                "alert_id": alert_id,
                "alert_key": alert_key,
                "model_key": model_key,
                "tag": snapshot.get("tag"),
                "operating_mode_key": snapshot.get("operating_mode_key"),
                "rule": (details or {}).get("rule"),
                "status": "OPEN",
                "created_at": created_at,
                "acknowledged_at": None,
                "acknowledged_by": None,
                "acknowledgement_note": None,
                "recovered_at": None,
                "last_run_id": snapshot.get("run_id"),
                "last_event_id": event["event_id"],
                "details": details or {},
            }
        self._alerts[alert_key] = state
        self._append(event)
        return dict(event)

    def _rebuild(self):
        for event in self._events:
            key = event["alert_key"]
            previous = self._alerts.get(key)
            kind = event["event_type"]
            if kind == "OPENED":
                details = event.get("details") or {}
                self._alerts[key] = {
                    "alert_id": event["alert_id"], "alert_key": key,
                    "model_key": event["model_key"], "tag": event.get("tag"),
                    "operating_mode_key": event.get("operating_mode_key"),
                    "rule": details.get("rule"), "status": "OPEN",
                    "created_at": event["occurred_at"], "acknowledged_at": None,
                    "acknowledged_by": None, "acknowledgement_note": None,
                    "recovered_at": None, "last_run_id": event.get("run_id"),
                    "last_event_id": event["event_id"], "details": details,
                }
            elif previous is not None:
                previous["last_event_id"] = event["event_id"]
                previous["last_run_id"] = event.get("run_id")
                if kind == "ACKNOWLEDGED":
                    previous["status"] = "ACKNOWLEDGED"
                    previous["acknowledged_at"] = event["occurred_at"]
                    previous["acknowledged_by"] = (event.get("details") or {}).get("acknowledged_by")
                    previous["acknowledgement_note"] = (event.get("details") or {}).get("note")
                elif kind == "RECOVERED":
                    previous["status"] = "RECOVERED"
                    previous["recovered_at"] = event["occurred_at"]

    def _load_events(self):
        if self.event_store is not None:
            return self.event_store.alert_events()
        if not self.event_path or not os.path.exists(self.event_path):
            return []
        events = []
        with open(self.event_path, "r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, start=1):
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError("Invalid alert event JSONL at line {}".format(line_number)) from exc
                required = ("event_id", "alert_id", "event_type", "alert_key", "model_key", "occurred_at")
                if not isinstance(item, dict) or any(name not in item for name in required):
                    raise ValueError("Invalid alert event at line {}".format(line_number))
                events.append(item)
        return events

    def _append(self, event):
        if self.event_store is not None:
            self.event_store.append_alert_event(event)
            return
        if not self.event_path:
            return
        directory = os.path.dirname(os.path.abspath(self.event_path))
        os.makedirs(directory, exist_ok=True)
        with open(self.event_path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, sort_keys=True, allow_nan=False) + "\n")


def _alert_key(model_key, rule):
    return "{}|{}".format(model_key, rule)


def _consecutive_shift_runs(history):
    """Count consecutive distinct run IDs ending in suspected shift."""
    ordered = sorted(history, key=lambda item: item.get("recorded_at", ""))
    count = 0
    seen = set()
    for row in reversed(ordered):
        if row.get("reliability_status") != "DISTRIBUTION_SHIFT_SUSPECTED":
            break
        run_id = row.get("run_id")
        identity = ("run", run_id) if run_id is not None else ("time", row.get("recorded_at"))
        if identity in seen:
            continue
        seen.add(identity)
        count += 1
    return count


def _timestamp(value):
    if value is None:
        value = datetime.now(timezone.utc)
    elif isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        raise TypeError("timestamp must be a datetime, ISO-8601 string, or None")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()
