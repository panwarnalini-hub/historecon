# Worker deployment

Historecon keeps deployment dependencies optional. The core diagnostic package does not require PostgreSQL, Docker, or a metrics exporter. Install the PostgreSQL extra only when using the shared event store:

```bash
pip install "historecon[postgres]"
```

## Environment

| Variable | Default | Purpose |
|---|---:|---|
| `HISTORECON_DATABASE_URL` | empty | PostgreSQL DSN; do not commit credentials |
| `HISTORECON_DELIVERY_PATH` | `monitoring/notification-deliveries.jsonl` | Local JSONL ledger path |
| `HISTORECON_POLL_INTERVAL_SECONDS` | `30` | Continuous worker polling interval |
| `HISTORECON_BASE_RETRY_SECONDS` | `30` | First retry delay |
| `HISTORECON_MAX_RETRY_SECONDS` | `3600` | Retry delay ceiling |
| `HISTORECON_MAX_ATTEMPTS` | `8` | Maximum delivery attempts |
| `HISTORECON_LOG_LEVEL` | `INFO` | Structured log severity |
| `HISTORECON_METRICS_PATH` | empty | Optional JSON metrics snapshot path |

Use `HistoreconSettings.from_env()` to load and validate these values in an application entry point. Never log the database URL or webhook URLs.

## PostgreSQL

`PostgresEventStore` is an optional persistence adapter for alert lifecycle events and notification delivery records. Call `initialize()` during deployment/migration setup, not on every request. It creates the required tables and indexes. Use a least-privilege database role and TLS when connecting across hosts.

The adapter provides durable event append/read and delivery upsert/read operations. The application must use the same database for all workers that share delivery state. PostgreSQL transactions make individual writes durable but do not atomically claim deliveries or coordinate alert lifecycle decisions. Use exactly one active dispatcher per delivery ledger and one alert writer per stream. Webhook delivery remains at-least-once, so receivers should honour the event idempotency key. A crash after remote acceptance but before recording success can cause a retry.

The existing JSONL implementations remain suitable for local, single-process use. Do not share JSONL files between multiple worker processes or hosts.

## Docker

Set `POSTGRES_PASSWORD` through your deployment secret manager, then:

```bash
docker compose up -d postgres
# Build the worker after adding your application factory to the image.
docker compose build worker
```

The worker requires an application factory installed in its image and HISTORECON_APP_FACTORY set to its import path; the example does not run a complete pipeline by itself. The Compose file demonstrates PostgreSQL health checks and worker restart policy. The generic package worker entry point is intentionally not a self-configuring alert source: applications must construct their diagnostic pipeline, configure webhook adapters, and supply the alert event source. Use the `NotificationRetryWorker` API from that application entry point.

## Continuous and scheduled execution

For a continuous worker, run `NotificationRetryWorker.run_forever(stop_event=...)` under a process supervisor (Docker, systemd, Kubernetes). Handle SIGTERM by setting a threading event and allow the current cycle to finish.

For scheduled execution, invoke `run_once()` from cron, a platform scheduler, or an orchestrator task. Ensure only one scheduled invocation overlaps when using JSONL. With PostgreSQL, processes can read shared persisted state, but competing dispatchers are not supported. Use one active dispatcher and ensure scheduled executions do not overlap.

## Operational signals

Use `configure_logging()` for JSON logs and `WorkerMetrics` for counters and duration aggregates. Export snapshots to a file or bridge them into your monitoring stack. The package does not impose Prometheus, OpenTelemetry, or a vendor-specific monitoring dependency.

This deployment layer is an integration foundation, not a claim that every application is production-ready. Configure secrets, backups, retention, TLS, alerting on worker failures, and database migration procedures for your environment.
