"""Optional PostgreSQL persistence for alert events and notification delivery state."""
import json
from contextlib import contextmanager


class PostgresEventStore:
    """Shared PostgreSQL event/delivery store.

    Requires the optional 'postgres' extra. Each operation uses a short transaction;
    delivery attempts use per-key transaction advisory locks. Competing alert
    lifecycle writers still require external coordination.
    """

    def __init__(self, dsn, connect_timeout=10):
        if not dsn:
            raise ValueError("A PostgreSQL DSN is required")
        try:
            import psycopg
        except ImportError as exc:
            raise ImportError("Install historecon[postgres] to use PostgresEventStore") from exc
        self._psycopg = psycopg
        self._dsn = dsn
        self._connect_timeout = int(connect_timeout)

    def initialize(self):
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS historecon_alert_events (
                    event_id TEXT PRIMARY KEY,
                    occurred_at TIMESTAMPTZ NOT NULL,
                    payload JSONB NOT NULL
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS historecon_alert_events_occurred_idx
                ON historecon_alert_events (occurred_at, event_id)
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS historecon_notification_deliveries (
                    delivery_key TEXT PRIMARY KEY,
                    event_id TEXT NOT NULL,
                    adapter TEXT NOT NULL,
                    status TEXT NOT NULL,
                    next_attempt_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    payload JSONB NOT NULL
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS historecon_delivery_due_idx
                ON historecon_notification_deliveries (status, next_attempt_at)
            """)

    def append_alert_event(self, event):
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO historecon_alert_events(event_id, occurred_at, payload)
                   VALUES (%s, %s, %s::jsonb) ON CONFLICT (event_id) DO NOTHING""",
                (event["event_id"], event["occurred_at"], json.dumps(event)),
            )

    def alert_events(self, alert_id=None):
        query = "SELECT payload FROM historecon_alert_events"
        params = ()
        if alert_id is not None:
            query += " WHERE payload->>'alert_id' = %s"
            params = (str(alert_id),)
        query += " ORDER BY occurred_at, event_id"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [row[0] for row in rows]

    def upsert_delivery(self, delivery):
        with self._connect() as conn:
            self._upsert_delivery(conn, delivery)

    @staticmethod
    def _upsert_delivery(conn, delivery):
        conn.execute(
            """INSERT INTO historecon_notification_deliveries
               (delivery_key, event_id, adapter, status, next_attempt_at, payload)
               VALUES (%s, %s, %s, %s, %s, %s::jsonb)
               ON CONFLICT (delivery_key) DO UPDATE SET
               status=EXCLUDED.status, next_attempt_at=EXCLUDED.next_attempt_at,
               updated_at=NOW(), payload=EXCLUDED.payload""",
            (delivery["delivery_key"], delivery["event_id"], delivery["adapter"],
             delivery["status"], delivery.get("next_attempt_at"), json.dumps(delivery)),
        )

    @contextmanager
    def claim_delivery(self, delivery_key):
        """Try a per-delivery transaction lock and read the latest committed state.

        Yields None if another worker owns the lock, otherwise a pair of
        (previous delivery or None, persist callback). A caller must finish
        the bounded network attempt and persist its outcome inside this context.
        PostgreSQL releases the lock on commit, rollback or connection loss.
        """
        with self._connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            acquired = conn.execute(
                "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))",
                ("historecon:delivery:" + delivery_key,),
            ).fetchone()[0]
            if not acquired:
                yield None
                return
            row = conn.execute(
                "SELECT payload FROM historecon_notification_deliveries WHERE delivery_key = %s",
                (delivery_key,),
            ).fetchone()
            def persist(delivery):
                if delivery["delivery_key"] != delivery_key:
                    raise ValueError("Cannot persist a different delivery under this claim")
                self._upsert_delivery(conn, delivery)
            yield (row[0] if row else None, persist)

    def deliveries(self):
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload FROM historecon_notification_deliveries ORDER BY updated_at, delivery_key"
            ).fetchall()
        return [row[0] for row in rows]

    def _connect(self):
        return self._psycopg.connect(self._dsn, connect_timeout=self._connect_timeout)
