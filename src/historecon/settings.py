"""Environment-backed settings for the optional Historecon worker runtime."""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class HistoreconSettings:
    """Validated runtime settings. Secrets are never included in repr output."""

    database_url: str = ""
    notification_delivery_path: str = "monitoring/notification-deliveries.jsonl"
    poll_interval_seconds: float = 30.0
    base_retry_seconds: float = 30.0
    max_retry_seconds: float = 3600.0
    max_attempts: int = 8
    log_level: str = "INFO"
    metrics_path: str = ""

    @classmethod
    def from_env(cls, environ=None):
        env = os.environ if environ is None else environ
        settings = cls(
            database_url=env.get("HISTORECON_DATABASE_URL", ""),
            notification_delivery_path=env.get(
                "HISTORECON_DELIVERY_PATH", "monitoring/notification-deliveries.jsonl"
            ),
            poll_interval_seconds=_number(env, "HISTORECON_POLL_INTERVAL_SECONDS", 30.0),
            base_retry_seconds=_number(env, "HISTORECON_BASE_RETRY_SECONDS", 30.0),
            max_retry_seconds=_number(env, "HISTORECON_MAX_RETRY_SECONDS", 3600.0),
            max_attempts=_integer(env, "HISTORECON_MAX_ATTEMPTS", 8),
            log_level=env.get("HISTORECON_LOG_LEVEL", "INFO").upper(),
            metrics_path=env.get("HISTORECON_METRICS_PATH", ""),
        )
        if settings.poll_interval_seconds <= 0:
            raise ValueError("HISTORECON_POLL_INTERVAL_SECONDS must be positive")
        if settings.base_retry_seconds <= 0 or settings.max_retry_seconds < settings.base_retry_seconds:
            raise ValueError("Retry settings must be positive and max >= base")
        if settings.max_attempts < 1:
            raise ValueError("HISTORECON_MAX_ATTEMPTS must be >= 1")
        if settings.log_level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            raise ValueError("HISTORECON_LOG_LEVEL is not a supported logging level")
        return settings


def _number(env, key, default):
    try:
        return float(env.get(key, default))
    except (TypeError, ValueError) as exc:
        raise ValueError("{} must be numeric".format(key)) from exc


def _integer(env, key, default):
    try:
        return int(env.get(key, default))
    except (TypeError, ValueError) as exc:
        raise ValueError("{} must be an integer".format(key)) from exc
