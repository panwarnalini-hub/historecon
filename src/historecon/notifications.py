"""Notification adapters for Historecon alert lifecycle events.

Delivery is intentionally separate from detection and alert-state persistence.
"""

from datetime import datetime, timezone
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class WebhookAdapter:
    """POST alert events as JSON to an HTTP(S) endpoint."""

    def __init__(self, url, headers=None, timeout=10):
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Webhook URL must be an absolute HTTP or HTTPS URL")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.url = url
        self.headers = dict(headers or {})
        self.timeout = float(timeout)

    def send(self, event):
        """Send one event; return response metadata or raise on delivery failure."""
        payload = json.dumps(event, sort_keys=True, allow_nan=False).encode("utf-8")
        headers = dict(self.headers)
        headers.setdefault("Content-Type", "application/json")
        headers.setdefault("Accept", "application/json")
        headers["Idempotency-Key"] = str(event["event_id"])
        request = Request(self.url, data=payload, headers=headers, method="POST")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                status = response.getcode()
                if status < 200 or status >= 300:
                    raise WebhookDeliveryError("Webhook returned HTTP {}".format(status))
                return {"http_status": status}
        except HTTPError as exc:
            raise WebhookDeliveryError("Webhook returned HTTP {}".format(exc.code)) from exc
        except URLError as exc:
            raise WebhookDeliveryError("Webhook transport failed: {}".format(exc.reason)) from exc


class WebhookDeliveryError(RuntimeError):
    """Raised when a webhook cannot accept an event."""


class NotificationDispatcher:
    """Deliver alert events through adapters with persistent deduplication.

    Successful event/adapter pairs are never sent again. Failed deliveries are
    eligible for retry on a later dispatch call. Delivery is at-least-once:
    receivers should honour the Idempotency-Key header for crash-safe dedupe.
    """

    def __init__(self, adapters, delivery_path=None):
        self.adapters = list(adapters)
        if not self.adapters:
            raise ValueError("At least one notification adapter is required")
        self.delivery_path = os.fspath(delivery_path) if delivery_path is not None else None
        self._deliveries = self._load_deliveries()

    def dispatch(self, events):
        """Attempt delivery of each new event to each configured adapter.

        Returns one result per attempted event/adapter pair. Adapter identity is
        its stable name attribute when present, otherwise its class name.
        """
        results = []
        for event in events:
            event_id = event.get("event_id")
            if not event_id:
                raise ValueError("Every alert event must include event_id")
            for index, adapter in enumerate(self.adapters):
                adapter_name = getattr(adapter, "name", adapter.__class__.__name__)
                delivery_key = "{}|{}|{}".format(event_id, adapter_name, index)
                previous = self._deliveries.get(delivery_key)
                if previous and previous.get("status") == "DELIVERED":
                    continue
                attempt = (previous or {}).get("attempts", 0) + 1
                try:
                    metadata = adapter.send(dict(event))
                    result = {
                        "delivery_key": delivery_key,
                        "event_id": event_id,
                        "adapter": adapter_name,
                        "status": "DELIVERED",
                        "attempts": attempt,
                        "delivered_at": _now(),
                        "metadata": metadata or {},
                        "error": None,
                    }
                except Exception as exc:
                    result = {
                        "delivery_key": delivery_key,
                        "event_id": event_id,
                        "adapter": adapter_name,
                        "status": "FAILED",
                        "attempts": attempt,
                        "delivered_at": None,
                        "metadata": {},
                        "error": "{}: {}".format(exc.__class__.__name__, exc),
                    }
                self._deliveries[delivery_key] = result
                self._append(result)
                results.append(dict(result))
        return results

    def deliveries(self, status=None):
        """Return latest delivery state for each event/adapter pair."""
        values = list(self._deliveries.values())
        if status is not None:
            values = [item for item in values if item.get("status") == status]
        return [dict(item) for item in values]

    def _load_deliveries(self):
        if not self.delivery_path or not os.path.exists(self.delivery_path):
            return {}
        records = {}
        with open(self.delivery_path, "r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, start=1):
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError("Invalid notification delivery JSONL at line {}".format(line_number)) from exc
                if not isinstance(item, dict) or "delivery_key" not in item or "status" not in item:
                    raise ValueError("Invalid notification delivery at line {}".format(line_number))
                records[item["delivery_key"]] = item
        return records

    def _append(self, result):
        if not self.delivery_path:
            return
        directory = os.path.dirname(os.path.abspath(self.delivery_path))
        os.makedirs(directory, exist_ok=True)
        with open(self.delivery_path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(result, sort_keys=True, allow_nan=False) + "\\n")


def _now():
    return datetime.now(timezone.utc).isoformat()
