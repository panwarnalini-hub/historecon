"""Small dependency-free structured logging and worker metrics helpers."""
import json
import logging
import os
import threading
import time
from collections import Counter


class JsonLogFormatter(logging.Formatter):
    """Format standard LogRecord fields as one JSON object per line."""

    def format(self, record):
        payload = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("event", "worker", "duration_seconds", "attempt", "status"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, sort_keys=True)


def configure_logging(level="INFO"):
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root = logging.getLogger("historecon")
    root.handlers[:] = [handler]
    root.setLevel(getattr(logging, str(level).upper()))
    root.propagate = False
    return root


class WorkerMetrics:
    """Thread-safe counters and duration aggregates; intentionally no exporter dependency."""

    def __init__(self):
        self._lock = threading.Lock()
        self._counters = Counter()
        self._durations = {}

    def increment(self, name, amount=1):
        with self._lock:
            self._counters[str(name)] += amount

    def observe(self, name, seconds):
        value = max(0.0, float(seconds))
        with self._lock:
            item = self._durations.setdefault(str(name), {"count": 0, "sum_seconds": 0.0, "max_seconds": 0.0})
            item["count"] += 1
            item["sum_seconds"] += value
            item["max_seconds"] = max(item["max_seconds"], value)

    def snapshot(self):
        with self._lock:
            return {
                "counters": dict(self._counters),
                "durations": {key: dict(value) for key, value in self._durations.items()},
            }

    def write_json(self, path):
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)
        temporary = path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as stream:
            json.dump(self.snapshot(), stream, sort_keys=True, indent=2)
            stream.write("\n")
        os.replace(temporary, path)



def _record_operation(metrics, operation, outcome, duration, counts=None):
    """Record bounded, caller-independent measurements without changing business results."""
    if metrics is None:
        return
    try:
        metrics.increment(f"{operation}.{outcome}")
        metrics.observe(operation, duration)
        for key, value in (counts or {}).items():
            if value:
                metrics.increment(key, value)
    except Exception:
        # Exporter instrumentation must not mask a diagnostic or a committed write.
        # Do not log an arbitrary exporter exception: it can contain credentials.
        pass
