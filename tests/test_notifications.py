import json

import pytest

from historecon import (
    NotificationDispatcher,
    NotificationRetryWorker,
    SlackWebhookAdapter,
    TeamsWebhookAdapter,
    WebhookAdapter,
    WebhookDeliveryError,
)


class _Adapter:
    name = "test-adapter"

    def __init__(self, failures=0):
        self.calls = []
        self.failures = failures

    def send(self, event):
        self.calls.append(event)
        if len(self.calls) <= self.failures:
            raise RuntimeError("temporary failure")
        return {"accepted": True}


def _event(event_id="event-1"):
    return {
        "event_id": event_id,
        "alert_id": "alert-1",
        "event_type": "OPENED",
        "model_key": "PUMP-101|RUNNING",
        "tag": "PUMP-101",
        "operating_mode_key": "RUNNING",
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "details": {"rule": "PERSISTENT_DISTRIBUTION_SHIFT"},
    }


def test_dispatcher_deduplicates_successful_delivery(tmp_path):
    adapter = _Adapter()
    path = tmp_path / "delivery" / "ledger.jsonl"
    dispatcher = NotificationDispatcher([adapter], path)

    first = dispatcher.dispatch([_event()], now="2026-01-01T00:00:00Z")
    second = dispatcher.dispatch([_event()], now="2026-01-01T00:00:01Z")
    assert first[0]["status"] == "DELIVERED"
    assert second == []
    assert len(adapter.calls) == 1


def test_exponential_backoff_and_persistent_retry_state(tmp_path):
    path = tmp_path / "ledger.jsonl"
    adapter = _Adapter(failures=1)
    dispatcher = NotificationDispatcher(
        [adapter], path, base_retry_seconds=10, max_retry_seconds=40
    )
    first = dispatcher.dispatch([_event()], now="2026-01-01T00:00:00Z")
    assert first[0]["status"] == "FAILED"
    assert first[0]["next_attempt_at"] == "2026-01-01T00:00:10+00:00"

    # Too early: no delivery attempt is made.
    assert dispatcher.dispatch([_event()], now="2026-01-01T00:00:09Z") == []
    assert len(adapter.calls) == 1

    restarted = NotificationDispatcher(
        [_Adapter()], path, base_retry_seconds=10, max_retry_seconds=40
    )
    # Due retry is persisted and retried after process restart.
    result = restarted.dispatch([_event()], now="2026-01-01T00:00:10Z")
    assert result[0]["status"] == "DELIVERED"
    assert result[0]["attempts"] == 2


def test_retry_worker_polls_event_source_and_dispatches():
    adapter = _Adapter(failures=1)
    dispatcher = NotificationDispatcher([adapter], base_retry_seconds=5)
    events = [_event()]
    worker = NotificationRetryWorker(dispatcher, lambda: events, poll_interval_seconds=1)

    failed = worker.run_once(now="2026-01-01T00:00:00Z")
    assert failed[0]["status"] == "FAILED"
    early = worker.run_once(now="2026-01-01T00:00:04Z")
    assert early == []
    retried = worker.run_once(now="2026-01-01T00:00:05Z")
    assert retried[0]["status"] == "DELIVERED"


def test_max_attempts_moves_delivery_to_gave_up():
    adapter = _Adapter(failures=10)
    dispatcher = NotificationDispatcher(
        [adapter], base_retry_seconds=1, max_attempts=2
    )
    first = dispatcher.dispatch([_event()], now="2026-01-01T00:00:00Z")
    assert first[0]["status"] == "FAILED"
    second = dispatcher.dispatch([_event()], now="2026-01-01T00:00:01Z")
    assert second[0]["status"] == "GAVE_UP"
    assert dispatcher.dispatch([_event()], now="2026-01-01T00:01:00Z") == []


def test_chat_adapters_format_vendor_payloads(monkeypatch):
    captured = []

    def fake_post(url, payload, headers, timeout, event_id):
        captured.append((url, payload, event_id))
        return {"http_status": 200}

    monkeypatch.setattr("historecon.notifications._post_json", fake_post)
    event = _event()
    SlackWebhookAdapter("https://hooks.slack.test/services/example").send(event)
    TeamsWebhookAdapter("https://teams.test/workflows/example").send(event)

    slack = captured[0][1]
    assert "blocks" in slack
    assert "PUMP-101" in slack["text"]

    teams = captured[1][1]
    card = teams["attachments"][0]["content"]
    assert card["type"] == "AdaptiveCard"
    assert any(fact["title"] == "Tag" and fact["value"] == "PUMP-101"
               for fact in card["body"][1]["facts"])


def test_webhook_posts_json_with_idempotency_key(monkeypatch):
    captured = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def getcode(self):
            return 202

    def fake_urlopen(request, timeout):
        captured["method"] = request.get_method()
        captured["headers"] = request.headers
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr("historecon.notifications.urlopen", fake_urlopen)
    adapter = WebhookAdapter(
        "https://example.test/hook",
        headers={"Authorization": "Bearer test-token"},
        timeout=4,
    )
    result = adapter.send(_event())
    assert result == {"http_status": 202}
    assert captured["method"] == "POST"
    assert captured["payload"]["event_id"] == "event-1"
    assert captured["headers"]["Idempotency-key"] == "event-1"
    assert captured["timeout"] == 4


def test_webhook_rejects_invalid_urls():
    with pytest.raises(ValueError):
        WebhookAdapter("file:///etc/passwd")
    with pytest.raises(ValueError):
        SlackWebhookAdapter("not-a-url")
    with pytest.raises(ValueError):
        TeamsWebhookAdapter("https://teams.test/hook", timeout=0)


def test_webhook_http_error_is_reported(monkeypatch):
    def fake_urlopen(request, timeout):
        raise WebhookDeliveryError("remote rejected")

    monkeypatch.setattr("historecon.notifications.urlopen", fake_urlopen)
    with pytest.raises(WebhookDeliveryError):
        WebhookAdapter("https://example.test/hook").send(_event())
