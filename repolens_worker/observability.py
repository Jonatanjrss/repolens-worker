"""Prometheus metrics and JSON logging primitives."""

import json
import logging
import time

from prometheus_client import Counter, Gauge, Histogram

PROCESSING_SECONDS = Histogram("repolens_processing_seconds", "Job processing duration")
PROCESSING_TOTAL = Counter("repolens_processing_total", "Jobs by outcome", ["outcome"])
REPOSITORY_BYTES = Gauge("repolens_repository_bytes", "Last repository size in bytes")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)),
            "level": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
        }
        for key in ("job_id", "state", "attempt", "error", "retry_delay", "payload_size"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=True)


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
