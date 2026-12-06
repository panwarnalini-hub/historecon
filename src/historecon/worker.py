"""Container entry point for an application-provided retry worker."""
import importlib
import logging
import os
import signal
import threading

from .observability import configure_logging
from .settings import HistoreconSettings


def main():
    settings = HistoreconSettings.from_env()
    logger = configure_logging(settings.log_level)
    target = os.environ.get("HISTORECON_APP_FACTORY")
    if not target or ":" not in target:
        raise SystemExit(
            "Set HISTORECON_APP_FACTORY=package.module:factory; the factory must "
            "return a configured NotificationRetryWorker."
        )
    module_name, factory_name = target.split(":", 1)
    factory = getattr(importlib.import_module(module_name), factory_name)
    worker = factory(settings)
    if not hasattr(worker, "run_forever"):
        raise TypeError("Application factory must return a NotificationRetryWorker")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    logger.info("Historecon retry worker starting", extra={"event": "worker_start"})
    try:
        worker.run_forever(stop_event=stop)
    finally:
        logger.info("Historecon retry worker stopped", extra={"event": "worker_stop"})


if __name__ == "__main__":
    main()
