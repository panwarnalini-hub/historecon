"""PostgreSQL integration tests. CI supplies HISTORECON_TEST_DATABASE_URL."""
import os
import uuid
import pytest

DSN = os.environ.get("HISTORECON_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="PostgreSQL integration DSN not configured")


def test_postgres_event_and_delivery_round_trip():
    pytest.importorskip("psycopg")
    from historecon.postgres_store import PostgresEventStore

    store = PostgresEventStore(DSN)
    store.initialize()
    suffix = uuid.uuid4().hex
    event = {
        "event_id": "evt-" + suffix, "alert_id": "alert-" + suffix,
        "event_type": "OPENED", "occurred_at": "2026-01-01T00:00:00+00:00",
        "alert_key": "model|rule|" + suffix, "model_key": "model|" + suffix,
    }
    store.append_alert_event(event)
    assert any(row["event_id"] == event["event_id"] for row in store.alert_events(event["alert_id"]))
    delivery = {
        "delivery_key": "delivery-" + suffix, "event_id": event["event_id"],
        "adapter": "test", "status": "FAILED", "next_attempt_at": None, "attempts": 1,
    }
    store.upsert_delivery(delivery)
    assert any(row["delivery_key"] == delivery["delivery_key"] for row in store.deliveries())


def _new_store():
    pytest.importorskip("psycopg")
    from historecon import PostgresEventStore
    store = PostgresEventStore(DSN)
    store.initialize()
    return store


def _event():
    return {"event_id": uuid.uuid4().hex}


class _Adapter:
    name = "test"

    def __init__(self, adapter_id, callback):
        self.adapter_id = adapter_id
        self.callback = callback

    def send(self, event):
        return self.callback(event)


def test_competing_dispatchers_only_send_once():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from historecon import NotificationDispatcher
    first_store, second_store = _new_store(), _new_store()
    event = _event()
    entered, release = Event(), Event()
    calls = []

    def send(item):
        calls.append(item["event_id"])
        entered.set()
        if not release.wait(15):
            raise RuntimeError("test timed out")
        return {"accepted": True}

    first = NotificationDispatcher([_Adapter("same", send)], delivery_store=first_store)
    second = NotificationDispatcher([_Adapter("same", send)], delivery_store=second_store)
    with ThreadPoolExecutor(max_workers=2) as pool:
        task = pool.submit(first.dispatch, [event])
        try:
            assert entered.wait(10)
            competitor = pool.submit(second.dispatch, [event])
            assert competitor.result(timeout=10) == []
        finally:
            release.set()
        assert task.result(timeout=10)[0]["status"] == "DELIVERED"
    assert second.dispatch([event]) == []
    assert calls == [event["event_id"]]
    assert any(row["event_id"] == event["event_id"] and row["status"] == "DELIVERED"
               for row in second.deliveries())


def test_other_delivery_can_progress_while_claim_held():
    from historecon import NotificationDispatcher
    first, second = _new_store(), _new_store()
    event = _event()
    import json
    key = json.dumps([event["event_id"], "locked"], separators=(",", ":"))
    with first.claim_delivery(key) as claim:
        assert claim is not None
        worker = NotificationDispatcher([_Adapter("other", lambda e: {})],
                                        delivery_store=second)
        assert worker.dispatch([event])[0]["status"] == "DELIVERED"


def test_abandoned_claim_rolls_back_and_can_be_retried():
    from historecon import NotificationDispatcher
    import json
    first, second = _new_store(), _new_store()
    event = _event()
    key = json.dumps([event["event_id"], "crashed"], separators=(",", ":"))
    with pytest.raises(SystemExit):
        with first.claim_delivery(key) as claim:
            assert claim is not None
            previous, persist = claim
            assert previous is None
            persist({"delivery_key": key, "event_id": event["event_id"],
                     "adapter": "test", "status": "DELIVERED", "attempts": 1})
            raise SystemExit("simulated interruption before commit")
    worker = NotificationDispatcher([_Adapter("crashed", lambda e: {})],
                                    delivery_store=second)
    result = worker.dispatch([event])
    assert result[0]["status"] == "DELIVERED"
    assert result[0]["attempts"] == 1


def test_retry_state_is_shared_by_already_running_workers():
    from historecon import NotificationDispatcher
    first, second = _new_store(), _new_store()
    event = _event()

    def fail(item):
        raise RuntimeError("temporary failure")

    one = NotificationDispatcher([_Adapter("retry", fail)], delivery_store=first,
                                 base_retry_seconds=10)
    two = NotificationDispatcher([_Adapter("retry", lambda e: {})], delivery_store=second,
                                 base_retry_seconds=10)
    assert one.dispatch([event], now="2026-01-01T00:00:00Z")[0]["status"] == "FAILED"
    assert two.dispatch([event], now="2026-01-01T00:00:09Z") == []
    result = two.dispatch([event], now="2026-01-01T00:00:10Z")
    assert result[0]["status"] == "DELIVERED"
    assert result[0]["attempts"] == 2
    assert one.dispatch([event], now="2026-01-01T00:01:00Z") == []


def test_adapter_order_does_not_change_shared_delivery_identity():
    from historecon import NotificationDispatcher
    first, second = _new_store(), _new_store()
    event = _event()
    calls = []
    a = _Adapter("a", lambda e: calls.append("a"))
    b = _Adapter("b", lambda e: calls.append("b"))
    one = NotificationDispatcher([a, b], delivery_store=first)
    two = NotificationDispatcher([b, a], delivery_store=second)
    assert len(one.dispatch([event])) == 2
    assert two.dispatch([event]) == []
    assert calls == ["a", "b"]
    with pytest.raises(ValueError, match="Duplicate adapter"):
        NotificationDispatcher([a, a], delivery_store=first)
