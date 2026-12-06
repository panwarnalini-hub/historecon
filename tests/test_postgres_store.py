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
