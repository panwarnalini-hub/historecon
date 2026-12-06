import json
import logging
from historecon.observability import JsonLogFormatter, WorkerMetrics


def test_json_log_formatter_emits_structured_fields():
    record = logging.LogRecord("historecon.worker", logging.INFO, __file__, 1, "cycle complete", (), None)
    record.event = "worker_cycle"
    payload = json.loads(JsonLogFormatter().format(record))
    assert payload["message"] == "cycle complete"
    assert payload["event"] == "worker_cycle"


def test_worker_metrics_snapshot_and_export(tmp_path):
    metrics = WorkerMetrics()
    metrics.increment("delivery.failed")
    metrics.observe("worker.cycle_seconds", 1.25)
    assert metrics.snapshot()["counters"]["delivery.failed"] == 1
    path = tmp_path / "metrics" / "worker.json"
    metrics.write_json(str(path))
    assert json.loads(path.read_text())["durations"]["worker.cycle_seconds"]["count"] == 1
