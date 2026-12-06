"""Longitudinal monitoring for Historecon regression-model validation."""

from datetime import datetime, timezone
import json
import os


class ModelMonitor:
    """Track reliability, validation and interval calibration across analysis runs.

    Persistence is opt-in: pass a JSONL path to retain records across processes.
    Without a path, records are retained in memory for this instance only.
    """

    def __init__(self, history_path=None, alert_path=None, distribution_shift_runs=3):
        self.history_path = os.fspath(history_path) if history_path is not None else None
        self._records = self._load_records()
        from .alerting import AlertManager
        self.alert_manager = AlertManager(
            alert_path, distribution_shift_runs=distribution_shift_runs
        )

    def record(self, diagnostic_report, run_id=None, recorded_at=None):
        """Record all model validation summaries from a DiagnosticReport."""
        timestamp = _timestamp(recorded_at)
        summaries = diagnostic_report.summary.get("regression_model_validation", [])
        snapshots = []
        for summary in summaries:
            tag = summary.get("tag")
            mode = summary.get("operating_mode_key")
            if not tag:
                continue
            key = _model_key(tag, mode)
            previous = self._latest(key)
            current_status = summary.get("model_reliability_status", "INSUFFICIENT_CALIBRATION")
            previous_status = previous.get("reliability_status") if previous else None
            intervals = summary.get("current_prediction_intervals", [])
            calibrated = [
                item for item in intervals
                if item.get("lower") is not None and item.get("upper") is not None
                and item.get("observed_value") is not None
            ]
            coverage = (
                sum(1 for item in calibrated if item["lower"] <= item["observed_value"] <= item["upper"]) / len(calibrated)
                if calibrated else None
            )
            widths = [item["upper"] - item["lower"] for item in calibrated]
            metrics = {
                "walk_forward_rmse": summary.get("selected_model_walk_forward_rmse"),
                "walk_forward_r_squared": summary.get("selected_model_walk_forward_r_squared"),
                "walk_forward_prediction_count": summary.get("walk_forward_prediction_count", 0),
                "low_load_residual_robust_scale": summary.get("low_load_residual_robust_scale"),
                "high_load_residual_robust_scale": summary.get("high_load_residual_robust_scale"),
                "prediction_interval_target_coverage": summary.get("prediction_interval_coverage"),
                "prediction_interval_status": summary.get("prediction_interval_status"),
                "calibration_observation_count": len(calibrated),
                "empirical_interval_coverage": coverage,
                "mean_interval_width": sum(widths) / len(widths) if widths else None,
            }
            snapshot = {
                "recorded_at": timestamp,
                "run_id": str(run_id) if run_id is not None else None,
                "tag": tag,
                "operating_mode_key": mode,
                "model_key": key,
                "reliability_status": current_status,
                "previous_reliability_status": previous_status,
                "reliability_transition": (
                    "{} -> {}".format(previous_status, current_status)
                    if previous_status and previous_status != current_status else None
                ),
                "reliability_changed": previous_status is not None and previous_status != current_status,
                "validation_metrics": metrics,
            }
            self._records.append(snapshot)
            snapshots.append(snapshot)
            if self.history_path:
                self._append(snapshot)
        self.alert_manager.evaluate(snapshots, self._records)
        return snapshots

    def alerts(self, status=None, tag=None, operating_mode_key=None):
        """Return current alert states, optionally filtered by model identity."""
        values = self.alert_manager.alerts(status=status)
        return [
            item for item in values
            if (tag is None or item.get("tag") == tag)
            and (operating_mode_key is None or item.get("operating_mode_key") == operating_mode_key)
        ]

    def alert_events(self, alert_id=None):
        """Return append-only alert lifecycle events."""
        return self.alert_manager.events(alert_id=alert_id)

    def acknowledge_alert(self, alert_id, acknowledged_by=None, note=None, acknowledged_at=None):
        """Acknowledge an open alert without deleting its event history."""
        return self.alert_manager.acknowledge(
            alert_id, acknowledged_by=acknowledged_by, note=note,
            acknowledged_at=acknowledged_at,
        )

    def render_dashboard(self, output_path=None, config=None, notification_dispatcher=None):
        """Render model health and, optionally, notification delivery health."""
        from .dashboard import render_dashboard
        deliveries = notification_dispatcher.deliveries() if notification_dispatcher else None
        return render_dashboard(
            self._records, output_path=output_path, config=config, deliveries=deliveries
        )

    def history(self, tag=None, operating_mode_key=None):
        """Return recorded snapshots, optionally filtered by model identity."""
        return [
            dict(item) for item in self._records
            if (tag is None or item["tag"] == tag)
            and (operating_mode_key is None or item.get("operating_mode_key") == operating_mode_key)
        ]

    def latest(self, tag, operating_mode_key=None):
        """Return the latest snapshot for a tag/mode model, if present."""
        key = _model_key(tag, operating_mode_key)
        item = self._latest(key)
        return dict(item) if item else None

    def _latest(self, key):
        for item in reversed(self._records):
            if item["model_key"] == key:
                return item
        return None

    def _load_records(self):
        if not self.history_path or not os.path.exists(self.history_path):
            return []
        records = []
        with open(self.history_path, "r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, start=1):
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        "Invalid model-monitor JSONL at line {}".format(line_number)
                    ) from exc
                if not isinstance(item, dict) or "model_key" not in item:
                    raise ValueError("Invalid model-monitor record at line {}".format(line_number))
                records.append(item)
        return records

    def _append(self, snapshot):
        directory = os.path.dirname(os.path.abspath(self.history_path))
        os.makedirs(directory, exist_ok=True)
        with open(self.history_path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(snapshot, sort_keys=True, allow_nan=False) + "\n")


def _model_key(tag, mode):
    return "{}|{}".format(tag, mode if mode is not None else "<NO_MODE>")


def _timestamp(value):
    if value is None:
        value = datetime.now(timezone.utc)
    elif isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        raise TypeError("recorded_at must be a datetime, ISO-8601 string, or None")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()
