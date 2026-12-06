import json

import pytest

from historecon import (
    NotificationDispatcher,
    WebhookAdapter,
    WebhookDeliveryError,
)


class _Adapter:
    name = "test-adapter"

    def __init__(self, fail_first=False):
        self.calls = []
        self.fail_first = fail_first

    def send(self, event):
        self.calls.append(event)
        if self.fail_first and len(self.calls) == 1:
            raise RuntimeError("temporary failure")
        return {"accepted": True}


def _event(event_id="event-1"):
    return {
        "event_id": event_id,
        "alert_id": "alert-1",
        "event_type": "OPENED",
        "model_key": "PUMP-101|RUNNING",
        "tag": "PUMP-101",
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "details": {"rule": "PERSISTENT_DISTRIBUTION_SHIFT"},
    }


def test_dispatcher_deduplicates_successful_delivery(tmp_path):
    adapter = _Adapter()
    path = tmp_path / "delivery" / "ledger.jsonl"
    dispatcher = NotificationDispatcher([adapter], path)

    first = dispatcher.dispatch([_event()])
    second = dispatcher.dispatch([_event()])
    assert len(first) == 1
    assert first[0]["status"] == "DELIVERED"
    assert second == []
    assert len(adapter.calls) == 1


def test_failed_delivery_is_retryable_and_success_survives_restart(tmp_path):
    path = tmp_path / "ledger.jsonl"
    adapter = _Adapter(fail_first=True)
    dispatcher = NotificationDispatcher([adapter], path)

    first = dispatcher.dispatch([_event()])
    assert first[0]["status"] == "FAILED"
    assert first[0]["attempts"] == 1

    second = dispatcher.dispatch([_event()])
    assert second[0]["status"] == "DELIVERED"
    assert second[0]["attempts"] == 2

    restarted = NotificationDispatcher([_Adapter()], path)
    assert restarted.dispatch([_event()]) == []
    assert len(restarted.deliveries(status="DELIVERED")) == 1


def test_dispatcher_requires_event_id_and_adapter():
    with pytest.raises(ValueError):
        NotificationDispatcher([])
    dispatcher = NotificationDispatcher([_Adapter()])
    with pytest.raises(ValueError):
        dispatcher.dispatch([{"event_type": "OPENED"}])


def test_webhook_rejects_non_http_urls_and_bad_timeout():
    with pytest.raises(ValueError):
        WebhookAdapter("file:///etc/passwd")
    with pytest.raises(ValueError):
        WebhookAdapter("https://example.test/hook", timeout=0)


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
        captured["url"] = request.full_url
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


def test_webhook_http_error_is_reported(monkeypatch):
    def fake_urlopen(request, timeout):
        raise WebhookDeliveryError("remote rejected")

    monkeypatch.setattr("historecon.notifications.urlopen", fake_urlopen)
    adapter = WebhookAdapter("https://example.test/hook")
    with pytest.raises(WebhookDeliveryError):
        adapter.send(_event())
