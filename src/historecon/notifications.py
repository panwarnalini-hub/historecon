"""Vendor-neutral notification adapters and retry delivery for Historecon."""

from datetime import datetime, timedelta, timezone
import json
import math
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class WebhookDeliveryError(RuntimeError):
    """Raised when a webhook cannot accept an event."""


class WebhookAdapter:
    """POST the original alert event as JSON to an HTTP(S) endpoint."""

    name = "webhook"

    def __init__(self, url, headers=None, timeout=10, adapter_id=None):
        _validate_url_timeout(url, timeout)
        self.url = url
        self.adapter_id = adapter_id
        self.headers = dict(headers or {})
        self.timeout = float(timeout)

    def send(self, event):
        return _post_json(self.url, event, self.headers, self.timeout, event["event_id"])


class SlackWebhookAdapter:
    """Send Historecon alert events to a Slack incoming webhook."""

    name = "slack"

    def __init__(self, url, timeout=10, username="Historecon", adapter_id=None):
        _validate_url_timeout(url, timeout)
        self.url = url
        self.adapter_id = adapter_id
        self.timeout = float(timeout)
        self.username = username

    def send(self, event):
        details = event.get("details") or {}
        text = (
            "*Historecon · {}*\nTag: {}\nMode: {}\nRule: {}\nEvent: {}"
        ).format(
            _safe_text(event.get("event_type")),
            _safe_text(event.get("tag")),
            _safe_text(event.get("operating_mode_key") or "Not specified"),
            _safe_text(details.get("rule") or event.get("event_type")),
            _safe_text(event.get("event_id")),
        )
        payload = {
            "username": self.username,
            "text": text,
            "blocks": [
                {"type": "header", "text": {"type": "plain_text", "text": "Historecon · {}".format(event.get("event_type", "Alert"))}},
                {"type": "section", "fields": [
                    {"type": "mrkdwn", "text": "*Tag*\n{}".format(_safe_text(event.get("tag")))},
                    {"type": "mrkdwn", "text": "*Mode*\n{}".format(_safe_text(event.get("operating_mode_key") or "Not specified"))},
                    {"type": "mrkdwn", "text": "*Rule*\n{}".format(_safe_text(details.get("rule") or "—"))},
                    {"type": "mrkdwn", "text": "*Event ID*\n{}".format(_safe_text(event.get("event_id")))},
                ]},
            ],
        }
        return _post_json(self.url, payload, {}, self.timeout, event["event_id"])


class TeamsWebhookAdapter:
    """Send Historecon alert events as Microsoft Teams Adaptive Card messages."""

    name = "microsoft-teams"

    def __init__(self, url, timeout=10, adapter_id=None):
        _validate_url_timeout(url, timeout)
        self.url = url
        self.adapter_id = adapter_id
        self.timeout = float(timeout)

    def send(self, event):
        details = event.get("details") or {}
        facts = [
            {"title": "Tag", "value": _safe_text(event.get("tag"))},
            {"title": "Operating mode", "value": _safe_text(event.get("operating_mode_key") or "Not specified")},
            {"title": "Rule", "value": _safe_text(details.get("rule") or event.get("event_type"))},
            {"title": "Event ID", "value": _safe_text(event.get("event_id"))},
            {"title": "Occurred at", "value": _safe_text(event.get("occurred_at"))},
        ]
        payload = {
            "type": "message",
            "attachments": [{
                "contentType": "application/vnd.microsoft.card.adaptive",
                "contentUrl": None,
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "body": [
                        {"type": "TextBlock", "text": "Historecon · {}".format(event.get("event_type", "Alert")), "weight": "Bolder", "size": "Medium"},
                        {"type": "FactSet", "facts": facts},
                    ],
                },
            }],
        }
        return _post_json(self.url, payload, {}, self.timeout, event["event_id"])


class NotificationDispatcher:
    """Deliver events with persistent deduplication and exponential retry delay."""

    def __init__(self, adapters, delivery_path=None, base_retry_seconds=30,
                 max_retry_seconds=3600, max_attempts=None, delivery_store=None):
        self.adapters = list(adapters)
        if not self.adapters:
            raise ValueError("At least one notification adapter is required")
        if (not math.isfinite(base_retry_seconds) or not math.isfinite(max_retry_seconds)
                or base_retry_seconds <= 0 or max_retry_seconds < base_retry_seconds):
            raise ValueError("Retry delays must be positive and max >= base")
        if max_attempts is not None and max_attempts < 1:
            raise ValueError("max_attempts must be >= 1 or None")
        self.delivery_path = os.fspath(delivery_path) if delivery_path is not None else None
        self.delivery_store = delivery_store
        self._claim_delivery = getattr(delivery_store, "claim_delivery", None)
        if self.delivery_path is not None and delivery_store is not None:
            raise ValueError("Choose delivery_path or delivery_store, not both")
        self._adapter_ids = []
        for index, adapter in enumerate(self.adapters):
            name = getattr(adapter, "name", adapter.__class__.__name__)
            identity = getattr(adapter, "adapter_id", None)
            if identity is not None and (not isinstance(identity, str) or not identity.strip()):
                raise ValueError("adapter_id must be a non-empty string")
            if self._claim_delivery is not None or identity is not None:
                key = ("stable", identity if identity is not None else name)
            else:
                key = ("legacy", name, index)
            if key in self._adapter_ids:
                raise ValueError("Duplicate adapter identity; configure distinct adapter_id values")
            self._adapter_ids.append(key)
        self.base_retry_seconds = float(base_retry_seconds)
        self.max_retry_seconds = float(max_retry_seconds)
        self.max_attempts = max_attempts
        self._deliveries = self._load_deliveries()

    def dispatch(self, events, now=None):
        """Attempt due event/adapter pairs; successful pairs are never resent."""
        current_time = _as_datetime(now)
        results = []
        for event in events:
            event_id = event.get("event_id")
            if not event_id:
                raise ValueError("Every alert event must include event_id")
            for index, adapter in enumerate(self.adapters):
                adapter_name = getattr(adapter, "name", adapter.__class__.__name__)
                identity = self._adapter_ids[index]
                if identity[0] == "legacy":
                    delivery_key = "{}|{}|{}".format(event_id, adapter_name, index)
                else:
                    delivery_key = json.dumps([event_id, identity[1]], separators=(",", ":"))
                if self._claim_delivery is not None:
                    # No local-cache decisions are allowed for shared delivery state.
                    with self._claim_delivery(delivery_key) as claim:
                        if claim is None:
                            continue
                        previous, persist = claim
                        result = self._attempt(event, adapter, adapter_name, delivery_key,
                                               previous, current_time)
                        if result is None:
                            continue
                        persist(result)
                    # The transaction has committed before publishing the result locally.
                else:
                    previous = self._deliveries.get(delivery_key)
                    result = self._attempt(event, adapter, adapter_name, delivery_key,
                                           previous, current_time)
                    if result is None:
                        continue
                    self._append(result)
                self._deliveries[delivery_key] = result
                results.append(dict(result))
        return results

    def _attempt(self, event, adapter, adapter_name, delivery_key, previous, current_time):
        if previous and previous.get("status") in ("DELIVERED", "GAVE_UP"):
            return None
        if previous and previous.get("next_attempt_at"):
            if _parse_time(previous["next_attempt_at"]) > current_time:
                return None
        attempt = (previous or {}).get("attempts", 0) + 1
        event_id = event["event_id"]
        try:
            metadata = adapter.send(dict(event))
            return {
                "delivery_key": delivery_key, "event_id": event_id,
                "adapter": adapter_name, "status": "DELIVERED",
                "attempts": attempt, "delivered_at": current_time.isoformat(),
                "next_attempt_at": None, "metadata": metadata or {}, "error": None,
            }
        except Exception as exc:
            gave_up = self.max_attempts is not None and attempt >= self.max_attempts
            # Cap the exponent before exponentiation, even after prolonged outages.
            exponent = min(attempt - 1, max(0, math.ceil(
                math.log2(self.max_retry_seconds) - math.log2(self.base_retry_seconds)
            )))
            delay = min(self.base_retry_seconds * (2 ** exponent), self.max_retry_seconds)
            return {
                "delivery_key": delivery_key, "event_id": event_id,
                "adapter": adapter_name, "status": "GAVE_UP" if gave_up else "FAILED",
                "attempts": attempt, "delivered_at": None,
                "next_attempt_at": None if gave_up else (
                    current_time + timedelta(seconds=delay)
                ).isoformat(),
                "metadata": {}, "error": type(exc).__name__,
            }

    def deliveries(self, status=None):
        if self._claim_delivery is not None:
            self._deliveries = self._load_deliveries()
        values = list(self._deliveries.values())
        if status is not None:
            values = [item for item in values if item.get("status") == status]
        return [dict(item) for item in values]

    def _load_deliveries(self):
        if self.delivery_store is not None:
            return {item["delivery_key"]: item for item in self.delivery_store.deliveries()}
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
        if self.delivery_store is not None:
            self.delivery_store.upsert_delivery(result)
            return
        if not self.delivery_path:
            return
        directory = os.path.dirname(os.path.abspath(self.delivery_path))
        os.makedirs(directory, exist_ok=True)
        with open(self.delivery_path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(result, sort_keys=True, allow_nan=False) + "\n")


class NotificationRetryWorker:
    """Poll an event source and retry due notifications."""

    def __init__(self, dispatcher, event_source, poll_interval_seconds=30):
        if poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be positive")
        if not callable(event_source):
            raise TypeError("event_source must be callable")
        self.dispatcher = dispatcher
        self.event_source = event_source
        self.poll_interval_seconds = float(poll_interval_seconds)

    def run_once(self, now=None):
        """Fetch current events and dispatch those whose retry time has arrived."""
        return self.dispatcher.dispatch(self.event_source(), now=now)

    def run_forever(self, stop_event=None):
        """Poll until an optional threading.Event-like stop signal is set."""
        while stop_event is None or not stop_event.is_set():
            self.run_once()
            if stop_event is None:
                time.sleep(self.poll_interval_seconds)
            elif stop_event.wait(self.poll_interval_seconds):
                break


def _post_json(url, payload, headers, timeout, event_id):
    body = json.dumps(payload, sort_keys=True, allow_nan=False).encode("utf-8")
    request_headers = dict(headers)
    request_headers.setdefault("Content-Type", "application/json")
    request_headers.setdefault("Accept", "application/json")
    request_headers["Idempotency-Key"] = str(event_id)
    request = Request(url, data=body, headers=request_headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            status = response.getcode()
            if status < 200 or status >= 300:
                raise WebhookDeliveryError("Webhook returned HTTP {}".format(status))
            return {"http_status": status}
    except HTTPError as exc:
        raise WebhookDeliveryError("Webhook returned HTTP {}".format(exc.code)) from exc
    except URLError as exc:
        raise WebhookDeliveryError("Webhook transport failed: {}".format(exc.reason)) from exc


def _validate_url_timeout(url, timeout):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Webhook URL must be an absolute HTTP or HTTPS URL")
    if not math.isfinite(float(timeout)) or timeout <= 0:
        raise ValueError("timeout must be positive")


def _safe_text(value):
    return str(value if value is not None else "—").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _as_datetime(value):
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, str):
        value = _parse_time(value)
    if not isinstance(value, datetime):
        raise TypeError("now must be a datetime, ISO-8601 string, or None")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
